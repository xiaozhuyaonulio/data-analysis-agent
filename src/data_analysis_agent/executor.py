"""固定调度表执行本地工具；不接收或执行任何代码文本。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from .domain import AnalysisPlan, ExecutionStep, RunStatus
from .errors import AgentError, ExecutionError, InputChanged
from .evidence import AuditLog, EvidenceStore
from .reporting import write_run_artifacts
from .serialization import dataframe_to_safe_csv_bytes
from .paths import sha256_file
from .session import AnalysisSession
from .tools.charts import chart_png
from .tools.inspect import describe, profile
from .tools.modeling import run_baseline_model
from .tools.transform import aggregate, derive, fill_missing, filter_rows, join_frames


STEP_ID_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
TableTool = Callable[[pd.DataFrame, dict[str, Any]], tuple[pd.DataFrame, dict[str, Any]]]

TABLE_TOOLS: dict[str, TableTool] = {
    "profile": profile,
    "describe": describe,
    "filter": filter_rows,
    "aggregate": aggregate,
    "derive": derive,
    "fill_missing": fill_missing,
}


@dataclass(frozen=True)
class ExecutionOutcome:
    status: RunStatus
    run_dir: Path
    evidence: EvidenceStore
    artifacts: dict[str, Path]


class DeterministicExecutor:
    def __init__(self, session: AnalysisSession) -> None:
        if session.catalog is None or session.run_dir is None:
            raise RuntimeError("执行前必须绑定输入并启动运行目录。")
        self.session = session
        self.catalog = session.catalog
        self.guard = session.guard
        self.run_dir = session.run_dir

    def execute(
        self,
        steps: list[ExecutionStep],
        *,
        assumptions: tuple[str, ...] = (),
        plan_origin: str = "deterministic",
        raw_plan_sha256: str | None = None,
        audit: AuditLog | None = None,
    ) -> ExecutionOutcome:
        if not steps:
            raise ExecutionError("分析计划至少需要一个步骤。")
        self._validate_trusted_steps(steps)
        evidence = EvidenceStore(self.run_dir, self.catalog.dataset_ids)
        audit = audit or AuditLog()
        outputs: dict[str, pd.DataFrame] = {}
        failure_index: int | None = None
        input_invalidated = False

        for index, step in enumerate(steps):
            self.session.assert_current()
            audit.record(
                "step_started",
                step_id=step.step_id,
                operation=step.operation,
                dataset_ids=list(step.dataset_ids),
            )
            try:
                artifact, facts, output = self._execute_one(step, outputs)
                self.session.assert_current()
                evidence.add(
                    step_id=step.step_id,
                    operation=step.operation,
                    dataset_ids=step.dataset_ids,
                    parameters=step.params,
                    status="completed",
                    facts=facts,
                    artifact_path=artifact,
                )
                if output is not None:
                    outputs[step.step_id] = output
                audit.record("step_completed", step_id=step.step_id, artifact=artifact)
            except (AgentError, OSError, ValueError, TypeError) as exc:
                failure_index = index
                error_code = exc.code if isinstance(exc, AgentError) else "tool_failure"
                message = exc.message if isinstance(exc, AgentError) else "本地工具执行失败。"
                if isinstance(exc, InputChanged):
                    input_invalidated = True
                    evidence.invalidate_completed(exc.message)
                evidence.add(
                    step_id=step.step_id,
                    operation=step.operation,
                    dataset_ids=step.dataset_ids,
                    parameters=step.params,
                    status="failed",
                    facts={},
                    error_code=error_code,
                    message=message,
                )
                audit.record(
                    "step_failed",
                    step_id=step.step_id,
                    error_code=error_code,
                )
                if input_invalidated:
                    audit.record("input_identity_invalidated")
                break

        if failure_index is not None:
            for step in steps[failure_index + 1 :]:
                evidence.add(
                    step_id=step.step_id,
                    operation=step.operation,
                    dataset_ids=step.dataset_ids,
                    parameters=step.params,
                    status="not_run",
                    facts={},
                    error_code="blocked_by_previous_failure",
                    message="前置步骤失败，本步骤未运行。",
                )
                audit.record("step_not_run", step_id=step.step_id)

        completed_count = sum(item.status == "completed" for item in evidence.items)
        if input_invalidated:
            status = "failed"
        elif failure_index is None:
            status: RunStatus = "completed"
        elif completed_count:
            status = "partial"
        else:
            status = "failed"
        audit.record("run_finished", status=status)
        artifacts = write_run_artifacts(
            session=self.session,
            steps=steps,
            evidence=evidence,
            audit=audit,
            status=status,
            assumptions=assumptions,
            plan_origin=plan_origin,
            raw_plan_sha256=raw_plan_sha256,
            verify_inputs=not input_invalidated,
        )
        return ExecutionOutcome(status, self.run_dir, evidence, artifacts)

    def execute_plan(
        self,
        plan: AnalysisPlan,
        *,
        audit: AuditLog | None = None,
    ) -> ExecutionOutcome:
        return self.execute(
            list(plan.steps),
            assumptions=plan.assumptions,
            plan_origin="llm_validated_json",
            raw_plan_sha256=plan.raw_output_sha256,
            audit=audit,
        )

    def _validate_trusted_steps(self, steps: list[ExecutionStep]) -> None:
        seen: set[str] = set()
        available: set[str] = set()
        for step in steps:
            if not STEP_ID_PATTERN.fullmatch(step.step_id) or step.step_id in seen:
                raise ExecutionError("步骤 ID 无效或重复。")
            if step.operation not in {*TABLE_TOOLS, "join", "chart", "model"}:
                raise ExecutionError("执行器没有该白名单操作。")
            if not step.dataset_ids or set(step.dataset_ids) - self.catalog.dataset_ids:
                raise ExecutionError("步骤引用了当前会话以外的数据集。")
            if any(dependency not in available for dependency in step.input_step_ids):
                raise ExecutionError("步骤引用了尚未完成或不存在的前置输出。")
            seen.add(step.step_id)
            available.add(step.step_id)

    def _frames_for_step(
        self,
        step: ExecutionStep,
        outputs: dict[str, pd.DataFrame],
    ) -> list[pd.DataFrame]:
        if step.input_step_ids:
            return [outputs[item].copy(deep=True) for item in step.input_step_ids]
        return [self.catalog.frame(item) for item in step.dataset_ids]

    def _write_table(self, step_id: str, frame: pd.DataFrame) -> str:
        relative = f"tables/{step_id}.csv"
        data = dataframe_to_safe_csv_bytes(frame)
        self.guard.write_new_bytes(self.run_dir, relative, data)
        return relative

    def _execute_one(
        self,
        step: ExecutionStep,
        outputs: dict[str, pd.DataFrame],
    ) -> tuple[str | None, dict[str, Any], pd.DataFrame | None]:
        frames = self._frames_for_step(step, outputs)
        if step.operation in TABLE_TOOLS:
            if len(frames) != 1:
                raise ExecutionError("该操作只接受一个确定的数据输入。")
            output, facts = TABLE_TOOLS[step.operation](frames[0], step.params)
            return self._write_table(step.step_id, output), facts, output
        if step.operation == "join":
            if len(frames) != 2:
                raise ExecutionError("join 需要两个明确的数据输入。")
            output, facts = join_frames(frames[0], frames[1], step.params)
            return self._write_table(step.step_id, output), facts, output
        if step.operation == "chart":
            if len(frames) != 1:
                raise ExecutionError("chart 只接受一个确定的数据输入。")
            png, facts = chart_png(frames[0], step.params)
            relative = f"charts/{step.step_id}.png"
            self.guard.write_new_bytes(self.run_dir, relative, png)
            return relative, facts, frames[0]
        if step.operation == "model":
            if len(frames) != 1:
                raise ExecutionError("model 只接受一个确定的数据输入。")
            result = run_baseline_model(frames[0], step.params)
            metrics_relative = f"model/{step.step_id}_metrics.csv"
            metrics_path = self.guard.write_new_bytes(
                self.run_dir,
                metrics_relative,
                dataframe_to_safe_csv_bytes(result.metrics),
            )
            record_relative = f"model/{step.step_id}_run.json"
            metrics_sha256 = sha256_file(metrics_path)
            self.guard.write_new_json(
                self.run_dir,
                record_relative,
                {
                    **result.record,
                    "metrics_artifact": metrics_relative,
                    "metrics_artifact_sha256": metrics_sha256,
                },
            )
            facts = {
                **result.facts,
                "metrics_artifact": metrics_relative,
                "metrics_artifact_sha256": metrics_sha256,
                "model_record_artifact": record_relative,
            }
            return record_relative, facts, result.metrics
        raise ExecutionError("执行器没有该白名单操作。")
