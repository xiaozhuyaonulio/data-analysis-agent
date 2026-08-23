"""本地中文交互式命令行入口。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .config import LLMConfig
from .domain import AnalysisPlan, RunStatus
from .errors import AgentError, ClarificationRequired, InputChanged, LLMServiceError
from .evidence import AuditLog, EvidenceStore
from .executor import DeterministicExecutor
from .llm_adapter import OpenAICompatibleAdapter, validate_evidence_explanation
from .payload_policy import PayloadPolicy
from .plan_validator import PlanValidator
from .reporting import write_run_artifacts
from .session import AnalysisSession


InputFunction = Callable[[str], str]
OutputFunction = Callable[[str], Any]
EVIDENCE_ID_PATTERN = re.compile(r"\bev-[A-Za-z][A-Za-z0-9_-]{0,63}\b")


@dataclass(frozen=True)
class CLIResult:
    status: RunStatus
    run_dir: Path | None
    message: str
    artifacts: dict[str, Path] | None = None


class CLIApplication:
    def __init__(
        self,
        *,
        adapter: Any | None = None,
        input_func: InputFunction = input,
        output_func: OutputFunction = print,
        max_clarification_rounds: int = 3,
    ) -> None:
        self.adapter = adapter
        self.input = input_func
        self.output = output_func
        self.max_clarification_rounds = max_clarification_rounds
        self.policy = PayloadPolicy()

    def run(self) -> CLIResult:
        try:
            work_dir_text = self.input("工作目录：").strip()
            file_text = self.input("选择 CSV/XLSX（多个用英文逗号分隔）：").strip()
            task = self.input("请用中文描述分析或基础建模任务：").strip()
            selected = [item.strip() for item in file_text.split(",") if item.strip()]
            session = AnalysisSession.for_work_dir(work_dir_text)
            catalog = session.bind_inputs(selected)
        except AgentError as exc:
            self.output(f"输入检查失败 [{exc.code}]：{exc.message}")
            return CLIResult("failed", None, exc.message)
        except (EOFError, KeyboardInterrupt):
            self.output("用户已取消，尚未创建运行目录。")
            return CLIResult("cancelled", None, "用户取消")

        self.output("数据清单（本地只读）：")
        for ref in catalog.refs:
            fields = "、".join(column.name for column in ref.columns)
            self.output(
                f"- {ref.dataset_id}：{ref.relative_path}，"
                f"{ref.row_count} 行 × {ref.column_count} 列；字段：{fields}"
            )

        try:
            session.start_run()
        except AgentError as exc:
            self.output(f"运行目录创建失败 [{exc.code}]：{exc.message}")
            return CLIResult("failed", None, exc.message)
        assert session.run_dir is not None
        audit = AuditLog()
        audit.record(
            "catalog_bound",
            session_id=session.session_id,
            dataset_ids=sorted(catalog.dataset_ids),
        )

        try:
            adapter = self.adapter or self._default_adapter(session.guard.root)
            plan = self._obtain_valid_plan(adapter, task, catalog, audit)
        except ClarificationRequired as exc:
            self.output(exc.message)
            for question in exc.details.get("questions", []):
                self.output(f"- {question}")
            return self._terminal_result(
                session,
                audit,
                "cancelled",
                error_code=exc.code,
                message="澄清轮次已用尽或用户未继续。",
            )
        except AgentError as exc:
            self.output(f"规划失败 [{exc.code}]：{exc.message}")
            return self._terminal_result(
                session,
                audit,
                "failed",
                error_code=exc.code,
                message=exc.message,
            )
        except (EOFError, KeyboardInterrupt):
            return self._terminal_result(
                session,
                audit,
                "cancelled",
                error_code="user_cancelled",
                message="用户在规划阶段取消。",
            )

        self.output("已验证的结构化分析计划：")
        self.output(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2))
        try:
            confirmation = self.input("执行以上计划？输入“确认”继续：").strip().lower()
        except (EOFError, KeyboardInterrupt):
            confirmation = ""
        if confirmation not in {"确认", "是", "y", "yes"}:
            audit.record("execution_cancelled_by_user")
            self.output("用户未确认执行；没有运行任何分析工具。")
            return self._terminal_result(
                session,
                audit,
                "cancelled",
                error_code="user_cancelled",
                message="用户未确认执行计划。",
                plan=plan,
            )

        audit.record("execution_confirmed_by_user")
        try:
            outcome = DeterministicExecutor(session).execute_plan(plan, audit=audit)
        except AgentError as exc:
            self.output(f"执行停止 [{exc.code}]：{exc.message}")
            return CLIResult("failed", session.run_dir, exc.message)
        self.output(f"运行状态：{outcome.status}")
        self.output(f"报告：{outcome.artifacts['report']}")
        self._follow_up_loop(session, outcome.evidence, adapter)
        return CLIResult(
            outcome.status,
            outcome.run_dir,
            f"运行状态：{outcome.status}",
            outcome.artifacts,
        )

    def _default_adapter(self, work_dir: Path) -> OpenAICompatibleAdapter:
        config = LLMConfig.load(work_dir / ".env")
        self.output(
            f"模型配置：{config.model} @ {config.base_url}；"
            f"API Key 已配置：{bool(config.api_key)}"
        )
        return OpenAICompatibleAdapter(config)

    def _obtain_valid_plan(
        self,
        adapter: Any,
        original_task: str,
        catalog,
        audit: AuditLog,
    ) -> AnalysisPlan:
        task = original_task
        last_clarification: ClarificationRequired | None = None
        for round_number in range(self.max_clarification_rounds + 1):
            payload = self.policy.for_plan(task, catalog)
            audit.record("llm_payload_allowed", **payload.audit)
            raw_plan = adapter.generate_plan(payload)
            audit.record("llm_plan_received", byte_count=len(raw_plan.encode("utf-8")))
            try:
                plan = PlanValidator(catalog).parse(raw_plan)
                audit.record(
                    "plan_validated",
                    raw_output_sha256=plan.raw_output_sha256,
                    step_ids=[step.step_id for step in plan.steps],
                )
                return plan
            except ClarificationRequired as exc:
                last_clarification = exc
                audit.record(
                    "clarification_required",
                    question_count=len(exc.details.get("questions", [])),
                    round=round_number,
                )
                if round_number >= self.max_clarification_rounds:
                    break
                self.output("需要先确认以下高影响信息：")
                for question in exc.details.get("questions", []):
                    self.output(f"- {question}")
                answer = self.input("请补充；直接回车表示取消：").strip()
                if not answer:
                    break
                task = original_task + "\n用户对高影响问题的补充：" + answer
        assert last_clarification is not None
        raise last_clarification

    def _terminal_result(
        self,
        session: AnalysisSession,
        audit: AuditLog,
        status: RunStatus,
        *,
        error_code: str,
        message: str,
        plan: AnalysisPlan | None = None,
    ) -> CLIResult:
        assert session.catalog is not None and session.run_dir is not None
        evidence = EvidenceStore(session.run_dir, session.catalog.dataset_ids)
        steps = list(plan.steps) if plan else []
        if plan:
            for step in plan.steps:
                evidence.add(
                    step_id=step.step_id,
                    operation=step.operation,
                    dataset_ids=step.dataset_ids,
                    parameters=step.params,
                    status="not_run",
                    facts={},
                    error_code=error_code,
                    message=message,
                )
        else:
            evidence.add(
                step_id="planning",
                operation="llm_plan",
                dataset_ids=tuple(sorted(session.catalog.dataset_ids)),
                parameters={},
                status="failed" if status == "failed" else "not_run",
                facts={},
                error_code=error_code,
                message=message,
            )
        audit.record("run_finished", status=status, error_code=error_code)
        try:
            artifacts = write_run_artifacts(
                session=session,
                steps=steps,
                evidence=evidence,
                audit=audit,
                status=status,
                assumptions=plan.assumptions if plan else (),
                plan_origin="llm_validated_json" if plan else "planning_failed",
                raw_plan_sha256=plan.raw_output_sha256 if plan else None,
            )
        except InputChanged:
            audit.record("input_identity_invalidated")
            artifacts = write_run_artifacts(
                session=session,
                steps=steps,
                evidence=evidence,
                audit=audit,
                status="failed" if status != "cancelled" else "cancelled",
                assumptions=plan.assumptions if plan else (),
                plan_origin="llm_validated_json" if plan else "planning_failed",
                raw_plan_sha256=plan.raw_output_sha256 if plan else None,
                verify_inputs=False,
            )
            self.output("原始文件已变化，旧证据失效；已写入失败状态而非完成报告。")
            return CLIResult("failed", session.run_dir, "原始输入变化", artifacts)
        self.output(f"运行状态：{status}；记录目录：{session.run_dir}")
        return CLIResult(status, session.run_dir, message, artifacts)

    def _follow_up_loop(
        self,
        session: AnalysisSession,
        evidence: EvidenceStore,
        adapter: Any,
    ) -> None:
        completed = [item for item in evidence.items if item.status == "completed"]
        if not completed:
            return
        allowed_ids = {item.evidence_id for item in completed}
        while True:
            try:
                question = self.input("追问（回车结束；可引用 EvidenceRef）：").strip()
            except (EOFError, KeyboardInterrupt):
                return
            if not question:
                return
            try:
                session.assert_current()
            except InputChanged as exc:
                self.output(f"无法继续追问 [{exc.code}]：{exc.message}")
                return
            requested_ids = EVIDENCE_ID_PATTERN.findall(question)
            selected_ids = requested_ids or sorted(allowed_ids)
            if set(selected_ids) - allowed_ids:
                self.output("证据不足：追问引用了其他运行或不存在的 EvidenceRef。")
                continue
            deterministic = evidence.answer_follow_up(question, selected_ids)
            try:
                selected = [evidence.by_id(item) for item in selected_ids]
                payload = self.policy.for_evidence_explanation(question, selected)
                raw = adapter.explain_evidence(payload)
                explanation, cited_ids = validate_evidence_explanation(raw, set(selected_ids))
                self.output(f"模型解释（仅限已有证据）：{explanation}")
                self.output("引用：" + "、".join(cited_ids))
            except AgentError as exc:
                self.output(f"模型解释不可用 [{exc.code}]，改用确定性证据。")
            self.output(deterministic)


def main() -> int:
    result = CLIApplication().run()
    return 0 if result.status == "completed" else 2 if result.status == "cancelled" else 1


if __name__ == "__main__":
    raise SystemExit(main())
