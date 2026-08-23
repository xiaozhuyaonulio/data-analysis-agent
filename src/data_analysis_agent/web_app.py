"""仅绑定本机回环地址的轻量测试前端与 HTTP API。"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import tempfile
import threading
import time
from dataclasses import dataclass, field, replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from .approval import ApprovalPolicy
from .config import LLMConfig
from .domain import AnalysisPlan
from .errors import (
    AgentError,
    ClarificationRequired,
    ConfigurationError,
    ExecutionError,
    InputChanged,
    LLMServiceError,
    PathViolation,
    PayloadPolicyError,
    PlanValidationError,
    RunDirectoryError,
    UnsupportedInput,
)
from .evidence import AuditLog
from .executor import DeterministicExecutor, ExecutionOutcome
from .llm_adapter import OpenAICompatibleAdapter, validate_evidence_explanation
from .payload_policy import PayloadPolicy
from .plan_validator import PlanValidator
from .session import AnalysisSession


PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = Path(__file__).resolve().parent / "web_static"
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"
MAX_REQUEST_BYTES = 64 * 1024
MAX_MEMORY_SESSIONS = 16
VISUAL_REQUEST_PATTERN = re.compile(
    r"(?:图表|可视化|绘制|画图|柱状图|折线图|散点图|直方图|"
    r"\bplot\b|\bchart\b|visuali[sz])",
    re.IGNORECASE,
)
CHINESE_TEXT_PATTERN = re.compile(r"[\u4e00-\u9fff]")
WEB_EXECUTION_ACTIONS = (
    "read_selected_input",
    "create_new_run_directory",
    "write_new_artifact",
)

AdapterFactory = Callable[[LLMConfig], Any]


class APIRequestError(Exception):
    """请求形状或测试台状态错误；消息不得携带秘密值。"""

    def __init__(
        self,
        message: str,
        *,
        code: str = "invalid_request",
        status: int = HTTPStatus.BAD_REQUEST,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = int(status)
        self.details = details or {}


@dataclass
class WebRun:
    token: str
    session: AnalysisSession
    plan: AnalysisPlan
    adapter: Any
    audit: AuditLog
    user_task: str
    created_at: float = field(default_factory=time.monotonic)
    state: str = "planned"
    outcome: ExecutionOutcome | None = None
    natural_answer: str | None = None
    natural_answer_evidence_ids: tuple[str, ...] = ()
    natural_answer_model_used: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


def _required_text(
    value: Any,
    label: str,
    *,
    maximum: int,
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise APIRequestError(f"{label}不能为空。")
    result = value.strip()
    if len(result) > maximum:
        raise APIRequestError(f"{label}过长。")
    return result


def _optional_text(value: Any, label: str, *, maximum: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise APIRequestError(f"{label}格式无效。")
    result = value.strip()
    if len(result) > maximum:
        raise APIRequestError(f"{label}过长。")
    return result


def _constrain_plan_to_user_intent(
    task: str,
    plan: AnalysisPlan,
) -> tuple[AnalysisPlan, tuple[str, ...]]:
    """安全缩窄模型的额外图表，不增加任何用户未要求的步骤。"""
    if VISUAL_REQUEST_PATTERN.search(task):
        return plan, ()
    chart_ids = {
        step.step_id for step in plan.steps if step.operation == "chart"
    }
    if not chart_ids:
        return plan, ()
    retained = tuple(step for step in plan.steps if step.step_id not in chart_ids)
    if not retained:
        raise PlanValidationError(
            "模型只返回了用户未要求的图表，没有可执行的分析步骤。请重新生成计划。"
        )
    if any(set(step.input_step_ids) & chart_ids for step in retained):
        raise PlanValidationError(
            "后续分析依赖用户未要求的图表，无法安全缩窄计划。"
        )
    return replace(plan, steps=retained), tuple(sorted(chart_ids))


def _display_value(value: Any) -> str:
    if value is None:
        return "缺失"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def _evidence_answer_text(operation: str, facts: dict[str, Any]) -> str | None:
    if operation in {"profile", "chart"}:
        return None
    if operation == "describe":
        summaries = facts.get("numeric_summaries", {})
        parts = []
        for column, values in summaries.items():
            parts.append(
                f"{column}：有效值 {_display_value(values.get('count'))}，"
                f"平均值 {_display_value(values.get('mean'))}，"
                f"最小值 {_display_value(values.get('min'))}，"
                f"最大值 {_display_value(values.get('max'))}"
            )
        return "；".join(parts) or "数值描述已完成。"
    if operation == "aggregate":
        records = facts.get("result_records")
        if isinstance(records, list) and records:
            rendered = [
                "，".join(f"{key}={_display_value(value)}" for key, value in row.items())
                for row in records
            ]
            return f"汇总得到 {len(records)} 组：" + "；".join(rendered)
        summaries = facts.get("metric_summaries")
        if isinstance(summaries, dict) and summaries:
            rendered = []
            for metric, values in summaries.items():
                rendered.append(
                    f"{metric}：最小 {_display_value(values.get('min'))}，"
                    f"最大 {_display_value(values.get('max'))}，"
                    f"平均 {_display_value(values.get('mean'))}"
                )
            return "汇总结果超过 20 组；" + "；".join(rendered)
        return f"汇总得到 {_display_value(facts.get('group_count'))} 组。"
    if operation == "filter":
        return (
            f"筛选前 {_display_value(facts.get('input_rows'))} 行，"
            f"筛选后 {_display_value(facts.get('output_rows'))} 行。"
        )
    if operation == "derive":
        return (
            f"已生成字段 {facts.get('new_column')}；"
            f"结果缺失 {_display_value(facts.get('missing_result_count'))} 行。"
        )
    if operation == "fill_missing":
        return (
            f"缺失处理前 {_display_value(facts.get('missing_before'))} 个，"
            f"处理后 {_display_value(facts.get('missing_after'))} 个；"
            f"输出 {_display_value(facts.get('output_rows'))} 行。"
        )
    if operation == "join":
        return (
            f"关联左表 {_display_value(facts.get('left_rows'))} 行、"
            f"右表 {_display_value(facts.get('right_rows'))} 行，"
            f"得到 {_display_value(facts.get('output_rows'))} 行。"
        )
    if operation == "model":
        metrics = facts.get("model_metrics", {})
        rendered = "，".join(
            f"{name}={_display_value(value)}" for name, value in metrics.items()
        )
        return (
            f"基础{facts.get('task_type')}模型：训练集 "
            f"{_display_value(facts.get('train_rows'))} 行，验证集 "
            f"{_display_value(facts.get('validation_rows'))} 行；{rendered}。"
        )
    return f"{operation} 已完成；详细计算依据可在证据中查看。"


def _direct_answer(record: WebRun) -> dict[str, Any]:
    assert record.session.catalog is not None and record.outcome is not None
    evidence = record.outcome.evidence.items
    completed = [item for item in evidence if item.status == "completed"]
    items: list[dict[str, Any]] = []
    for ref in record.session.catalog.refs:
        names = [column.name for column in ref.columns]
        visible_names = names[:30]
        fields = "、".join(visible_names)
        if len(names) > len(visible_names):
            fields += f"，另有 {len(names) - len(visible_names)} 列"
        profile_ref = next(
            (
                item.evidence_id
                for item in completed
                if item.operation == "profile" and ref.dataset_id in item.dataset_ids
            ),
            None,
        )
        missing_cells = sum(column.missing_count for column in ref.columns)
        items.append(
            {
                "label": ref.relative_path,
                "text": (
                    f"{ref.row_count} 行、{ref.column_count} 列。字段：{fields}。"
                    f"缺失单元格 {missing_cells} 个，重复行 {ref.duplicate_row_count} 行。"
                ),
                "evidence_id": profile_ref,
            }
        )
    for item in completed:
        text = _evidence_answer_text(item.operation, item.facts)
        if text:
            items.append(
                {
                    "label": item.operation,
                    "text": text,
                    "evidence_id": item.evidence_id,
                }
            )
    for item in evidence:
        if item.status != "completed":
            items.append(
                {
                    "label": "未完成",
                    "text": item.message or "该步骤没有形成可用结果。",
                    "evidence_id": item.evidence_id,
                }
            )
    lead = (
        "回答只使用本次运行的计算证据。"
        if record.outcome.status == "completed"
        else f"本次运行状态为 {record.outcome.status}，回答只使用已经完成的证据。"
    )
    answer = record.natural_answer or _deterministic_natural_answer(record, items)
    evidence_ids = record.natural_answer_evidence_ids or tuple(
        item.evidence_id for item in completed
    )
    return {
        "title": "分析结论",
        "answer": answer,
        "lead": lead,
        "model_used": record.natural_answer_model_used,
        "evidence_ids": list(evidence_ids),
        "items": items,
    }


def _deterministic_natural_answer(
    record: WebRun,
    items: list[dict[str, Any]],
) -> str:
    operation_labels = {
        "describe": "描述统计",
        "aggregate": "汇总结果",
        "filter": "筛选结果",
        "derive": "派生结果",
        "fill_missing": "缺失值处理",
        "join": "关联结果",
        "model": "模型结果",
        "未完成": "未完成步骤",
    }
    sentences: list[str] = []
    for item in items:
        label = str(item["label"])
        text = str(item["text"])
        if label.lower().endswith((".csv", ".xlsx")):
            sentences.append(f"{label} 共有 {text}")
        else:
            sentences.append(f"{operation_labels.get(label, label)}：{text}")
    if sentences:
        return " ".join(sentences)
    if record.outcome is not None and record.outcome.status != "completed":
        return "本次分析没有形成可用结论，请查看失败说明。"
    return "分析已经完成，但当前没有可展示的结论。"


def _catalog_view(session: AnalysisSession) -> list[dict[str, Any]]:
    assert session.catalog is not None
    return [
        {
            "dataset_id": ref.dataset_id,
            "relative_path": ref.relative_path,
            "file_format": ref.file_format,
            "row_count": ref.row_count,
            "column_count": ref.column_count,
            "duplicate_row_count": ref.duplicate_row_count,
            "columns": [column.to_dict() for column in ref.columns],
        }
        for ref in session.catalog.refs
    ]


class AgentWebApplication:
    """进程内、单机测试用应用；退出服务后会话令牌全部失效。"""

    def __init__(
        self,
        *,
        env_path: str | Path = DEFAULT_ENV_PATH,
        adapter_factory: AdapterFactory = OpenAICompatibleAdapter,
    ) -> None:
        self.env_path = Path(env_path)
        self.adapter_factory = adapter_factory
        self.policy = PayloadPolicy()
        self._records: dict[str, WebRun] = {}
        self._records_lock = threading.Lock()

    def health(self) -> dict[str, Any]:
        try:
            config = self._load_config()
        except AgentError as exc:
            return {
                "status": "configuration_error",
                "env_file_present": self.env_path.is_file(),
                "config": {"api_key_configured": False},
                "error": {"code": exc.code, "message": exc.message},
            }
        return {
            "status": "ready",
            "env_file_present": self.env_path.is_file(),
            "config": config.public_summary(),
            "session_storage": "process_memory_only",
            "bind_address": "127.0.0.1",
        }

    def model_check(self) -> dict[str, Any]:
        """用合成结构做真实端点检查，不创建运行目录、不发送原始行。"""
        config = self._load_config()
        adapter = self.adapter_factory(config)
        started = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="data-agent-model-check-") as temp:
            root = Path(temp)
            source = root / "synthetic.csv"
            source.write_text("region,sales\nA,10\nB,12\n", encoding="utf-8")
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs([source.name])
            payload = self.policy.for_plan(
                "这是连接测试。仅生成一个 profile 步骤，不要添加其他步骤。",
                catalog,
            )
            raw_plan = adapter.generate_plan(payload)
            plan = PlanValidator(catalog).parse(raw_plan)
        return {
            "status": "connected",
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "config": config.public_summary(),
            "payload_audit": payload.audit,
            "validated_plan": plan.to_dict(),
        }

    def create_plan(self, body: dict[str, Any]) -> dict[str, Any]:
        background = _optional_text(body.get("background"), "背景说明", maximum=8000)
        task = _optional_text(body.get("task"), "分析任务", maximum=8000)
        if not task:
            return {
                "status": "needs_task",
                "background_received": bool(background),
                "message": (
                    "背景说明已收到。请再写明你希望从数据中知道什么；"
                    "此时尚未读取文件，也没有调用模型。"
                ),
            }
        work_dir = _required_text(body.get("work_dir"), "工作目录", maximum=4096)
        raw_files = body.get("files")
        if not isinstance(raw_files, list) or not 1 <= len(raw_files) <= 20:
            raise APIRequestError("文件列表必须包含 1 到 20 个 CSV/XLSX。")
        files = [
            _required_text(item, f"第 {index} 个文件", maximum=1024)
            for index, item in enumerate(raw_files, start=1)
        ]

        session = AnalysisSession.for_work_dir(work_dir)
        catalog = session.bind_inputs(files)
        config = self._load_config()
        adapter = self.adapter_factory(config)
        audit = AuditLog()
        audit.record(
            "catalog_bound",
            session_id=session.session_id,
            dataset_ids=sorted(catalog.dataset_ids),
        )
        payload = self.policy.for_plan(
            task,
            catalog,
            user_background=background,
        )
        audit.record("llm_payload_allowed", **payload.audit)
        raw_plan = adapter.generate_plan(payload)
        audit.record("llm_plan_received", byte_count=len(raw_plan.encode("utf-8")))
        try:
            plan = PlanValidator(catalog).parse(raw_plan)
        except ClarificationRequired as exc:
            audit.record(
                "clarification_required",
                question_count=len(exc.details.get("questions", [])),
            )
            return {
                "status": "needs_clarification",
                "questions": list(exc.details.get("questions", [])),
                "catalog": _catalog_view(session),
                "message": exc.message,
                "privacy": {
                    "redacted_text_fragments": payload.audit[
                        "redacted_text_fragments"
                    ]
                },
            }

        plan, removed_steps = _constrain_plan_to_user_intent(task, plan)
        if removed_steps:
            audit.record(
                "plan_narrowed_to_explicit_user_intent",
                removed_step_ids=list(removed_steps),
                reason="visualization_not_requested",
            )

        audit.record(
            "plan_validated",
            raw_output_sha256=plan.raw_output_sha256,
            step_ids=[step.step_id for step in plan.steps],
        )
        token = secrets.token_urlsafe(24)
        record = WebRun(token, session, plan, adapter, audit, task)
        self._store_record(record)
        return {
            "status": "planned",
            "session_token": token,
            "catalog": _catalog_view(session),
            "plan": plan.to_dict(),
            "config": config.public_summary(),
            "execution_requires_confirmation": False,
            "plan_adjustments": {
                "removed_unsolicited_chart_steps": list(removed_steps),
            },
            "privacy": {
                "redacted_text_fragments": payload.audit["redacted_text_fragments"]
            },
        }

    def execute(self, body: dict[str, Any]) -> dict[str, Any]:
        token = _required_text(body.get("session_token"), "会话令牌", maximum=256)
        confirmed = body.get("confirmed") is True
        record = self._record(token)
        with record.lock:
            if record.state != "planned":
                raise APIRequestError(
                    "该计划已执行或正在执行，不能重复运行。",
                    code="invalid_session_state",
                    status=HTTPStatus.CONFLICT,
                )
            record.state = "executing"
            try:
                policy = ApprovalPolicy()
                for action in WEB_EXECUTION_ACTIONS:
                    decision = policy.decide(
                        action,
                        explicit_approval=confirmed,
                    )
                    audit_event = decision.audit_dict()
                    record.audit.record(
                        str(audit_event.pop("event")),
                        **audit_event,
                    )
                    if not decision.allowed:
                        raise APIRequestError(
                            "当前计划包含需要单独确认或不允许的动作。",
                            code="confirmation_required",
                            status=HTTPStatus.CONFLICT,
                        )
                record.session.start_run()
                record.audit.record(
                    "execution_authorized",
                    source="local_web_ui",
                    mode=(
                        "explicit_confirmation"
                        if confirmed
                        else "preapproved_low_risk"
                    ),
                )
                outcome = DeterministicExecutor(record.session).execute_plan(
                    record.plan,
                    audit=record.audit,
                )
            except Exception:
                record.state = "failed"
                raise
            record.outcome = outcome
            record.state = outcome.status
            self._populate_natural_answer(record)
            return self._execution_view(record)

    def _populate_natural_answer(self, record: WebRun) -> None:
        assert record.outcome is not None
        completed = [
            item
            for item in record.outcome.evidence.items
            if item.status == "completed"
        ]
        if not completed:
            return
        question = (
            f"用户原始问题：{record.user_task}\n"
            "请直接用自然、通俗的中文回答。先给结论，再说明最关键的数字；"
            "不要复述分析计划，不要输出标题、Markdown 列表或证据编号，"
            "不要加入证据之外的信息。"
        )
        try:
            payload = self.policy.for_evidence_explanation(question, completed)
            raw = record.adapter.explain_evidence(payload)
            answer, evidence_ids = validate_evidence_explanation(
                raw,
                {item.evidence_id for item in completed},
            )
            if CHINESE_TEXT_PATTERN.search(answer) is None:
                raise LLMServiceError("模型解释未使用中文，已改用确定性结果。")
        except AgentError:
            return
        record.natural_answer = answer
        record.natural_answer_evidence_ids = tuple(evidence_ids)
        record.natural_answer_model_used = True

    def follow_up(self, body: dict[str, Any]) -> dict[str, Any]:
        token = _required_text(body.get("session_token"), "会话令牌", maximum=256)
        question = _required_text(body.get("question"), "追问", maximum=4000)
        record = self._record(token)
        with record.lock:
            if record.outcome is None:
                raise APIRequestError(
                    "计划尚未执行，当前没有可引用证据。",
                    code="evidence_not_ready",
                    status=HTTPStatus.CONFLICT,
                )
            record.session.assert_current()
            evidence = record.outcome.evidence
            allowed_ids = {
                item.evidence_id for item in evidence.items if item.status == "completed"
            }
            requested = body.get("evidence_ids")
            if requested is None or requested == []:
                selected_ids = sorted(allowed_ids)
            elif (
                isinstance(requested, list)
                and all(isinstance(item, str) for item in requested)
                and len(set(requested)) == len(requested)
            ):
                selected_ids = requested
            else:
                raise APIRequestError("EvidenceRef 列表格式无效。")
            if not selected_ids or set(selected_ids) - allowed_ids:
                raise ExecutionError("追问引用了缺失、失败或其他运行的 EvidenceRef。")

            deterministic = evidence.answer_follow_up(question, selected_ids)
            selected = [evidence.by_id(item) for item in selected_ids]
            try:
                payload = self.policy.for_evidence_explanation(question, selected)
                raw = record.adapter.explain_evidence(payload)
                answer, cited_ids = validate_evidence_explanation(
                    raw,
                    set(selected_ids),
                )
            except AgentError as exc:
                return {
                    "status": "evidence_fallback",
                    "model_used": False,
                    "answer": deterministic,
                    "evidence_ids": selected_ids,
                    "warning": {"code": exc.code, "message": exc.message},
                }
            return {
                "status": "answered",
                "model_used": True,
                "answer": answer,
                "evidence_ids": cited_ids,
                "deterministic_evidence": deterministic,
            }

    def artifact(self, token: str, relative_path: str) -> tuple[bytes, str]:
        token = _required_text(token, "会话令牌", maximum=256)
        relative_path = _required_text(relative_path, "产物路径", maximum=1024)
        record = self._record(token)
        with record.lock:
            if record.outcome is None:
                raise APIRequestError(
                    "运行产物尚未生成。",
                    code="artifact_not_ready",
                    status=HTTPStatus.CONFLICT,
                )
            allowed = {
                item.artifact_path
                for item in record.outcome.evidence.items
                if item.status == "completed" and item.artifact_path
            }
            if relative_path not in allowed or not relative_path.lower().endswith(".png"):
                raise APIRequestError(
                    "只允许查看本次运行中登记的 PNG 图表。",
                    code="artifact_not_allowed",
                    status=HTTPStatus.FORBIDDEN,
                )
            target = (record.outcome.run_dir / relative_path).resolve(strict=True)
            try:
                target.relative_to(record.outcome.run_dir.resolve(strict=True))
            except ValueError as exc:
                raise APIRequestError(
                    "产物路径越出本次运行目录。",
                    code="artifact_not_allowed",
                    status=HTTPStatus.FORBIDDEN,
                ) from exc
            return target.read_bytes(), "image/png"

    def _load_config(self) -> LLMConfig:
        return LLMConfig.load(self.env_path)

    def _store_record(self, record: WebRun) -> None:
        with self._records_lock:
            if len(self._records) >= MAX_MEMORY_SESSIONS:
                terminal = sorted(
                    (
                        item
                        for item in self._records.values()
                        if item.state not in {"planned", "executing"}
                    ),
                    key=lambda item: item.created_at,
                )
                if terminal:
                    self._records.pop(terminal[0].token, None)
            if len(self._records) >= MAX_MEMORY_SESSIONS:
                raise APIRequestError(
                    "进程内测试会话已达上限，请重启本地服务后继续。",
                    code="session_limit_reached",
                    status=HTTPStatus.TOO_MANY_REQUESTS,
                )
            self._records[record.token] = record

    def _record(self, token: str) -> WebRun:
        with self._records_lock:
            record = self._records.get(token)
        if record is None:
            raise APIRequestError(
                "会话令牌不存在或已随服务重启失效。",
                code="session_not_found",
                status=HTTPStatus.NOT_FOUND,
            )
        return record

    @staticmethod
    def _execution_view(record: WebRun) -> dict[str, Any]:
        assert record.outcome is not None
        outcome = record.outcome
        report = outcome.artifacts["report"].read_text(encoding="utf-8")
        charts = [
            item.artifact_path
            for item in outcome.evidence.items
            if item.status == "completed"
            and item.artifact_path
            and item.artifact_path.lower().endswith(".png")
        ]
        return {
            "status": outcome.status,
            "run_id": outcome.run_dir.name,
            "run_dir": str(outcome.run_dir),
            "report": report,
            "direct_answer": _direct_answer(record),
            "evidence": outcome.evidence.as_dicts(),
            "charts": charts,
            "artifacts": {key: str(path) for key, path in outcome.artifacts.items()},
        }


def _agent_status(exc: AgentError) -> int:
    if isinstance(exc, ConfigurationError):
        return HTTPStatus.SERVICE_UNAVAILABLE
    if isinstance(exc, LLMServiceError):
        return HTTPStatus.BAD_GATEWAY
    if isinstance(exc, (InputChanged, RunDirectoryError, ClarificationRequired)):
        return HTTPStatus.CONFLICT
    if isinstance(
        exc,
        (PathViolation, UnsupportedInput, PayloadPolicyError, PlanValidationError),
    ):
        return HTTPStatus.UNPROCESSABLE_ENTITY
    return HTTPStatus.BAD_REQUEST


class AgentRequestHandler(BaseHTTPRequestHandler):
    server_version = "DataAgentWeb/0.1"
    sys_version = ""

    @property
    def application(self) -> AgentWebApplication:
        return self.server.application  # type: ignore[attr-defined,no-any-return]

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        parsed = urlsplit(self.path)
        try:
            if parsed.path == "/api/health":
                self._send_json(HTTPStatus.OK, self.application.health())
                return
            if parsed.path == "/api/artifact":
                query = parse_qs(parsed.query, keep_blank_values=True)
                token = query.get("token", [""])[0]
                relative_path = query.get("path", [""])[0]
                data, content_type = self.application.artifact(token, relative_path)
                self._send_bytes(HTTPStatus.OK, data, content_type)
                return
            static_assets = {
                "/": ("index.html", "text/html; charset=utf-8"),
                "/index.html": ("index.html", "text/html; charset=utf-8"),
                "/styles.css": ("styles.css", "text/css; charset=utf-8"),
                "/app.js": ("app.js", "text/javascript; charset=utf-8"),
            }
            asset = static_assets.get(parsed.path)
            if asset is None:
                raise APIRequestError(
                    "页面不存在。",
                    code="not_found",
                    status=HTTPStatus.NOT_FOUND,
                )
            filename, content_type = asset
            self._send_bytes(
                HTTPStatus.OK,
                (STATIC_DIR / filename).read_bytes(),
                content_type,
            )
        except Exception as exc:
            self._send_error(exc)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
        parsed = urlsplit(self.path)
        try:
            body = self._read_json()
            routes: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
                "/api/model-check": lambda _: self.application.model_check(),
                "/api/plan": self.application.create_plan,
                "/api/execute": self.application.execute,
                "/api/follow-up": self.application.follow_up,
            }
            route = routes.get(parsed.path)
            if route is None:
                raise APIRequestError(
                    "API 路径不存在。",
                    code="not_found",
                    status=HTTPStatus.NOT_FOUND,
                )
            self._send_json(HTTPStatus.OK, route(body))
        except Exception as exc:
            self._send_error(exc)

    def _read_json(self) -> dict[str, Any]:
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip()
        if content_type != "application/json":
            raise APIRequestError("请求必须使用 application/json。")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError as exc:
            raise APIRequestError("Content-Length 无效。") from exc
        if not 0 <= length <= MAX_REQUEST_BYTES:
            raise APIRequestError(
                "请求体过大。",
                code="request_too_large",
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )
        try:
            value = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise APIRequestError("请求体不是合法 UTF-8 JSON。") from exc
        if not isinstance(value, dict):
            raise APIRequestError("请求体必须是 JSON 对象。")
        return value

    def _send_error(self, exc: Exception) -> None:
        if isinstance(exc, APIRequestError):
            status = exc.status
            error = {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
        elif isinstance(exc, AgentError):
            status = _agent_status(exc)
            error = {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
        else:
            status = HTTPStatus.INTERNAL_SERVER_ERROR
            error = {
                "code": "internal_error",
                "message": "本地测试服务发生未预期错误；未将异常内容返回页面。",
                "details": {},
            }
        self._send_json(status, {"status": "error", "error": error})

    def _send_json(self, status: int, value: dict[str, Any]) -> None:
        data = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
        self._send_bytes(status, data, "application/json; charset=utf-8")

    def _send_bytes(self, status: int, data: bytes, content_type: str) -> None:
        self.send_response(int(status))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        """禁用默认访问日志，避免把会话令牌查询参数写到终端。"""


def create_server(
    *,
    port: int = 8765,
    application: AgentWebApplication | None = None,
) -> ThreadingHTTPServer:
    if not 1 <= port <= 65535 and port != 0:
        raise ValueError("端口必须在 1 到 65535 之间；测试可使用 0。")
    server = ThreadingHTTPServer(
        ("127.0.0.1", port),
        AgentRequestHandler,
    )
    server.daemon_threads = True
    server.application = application or AgentWebApplication()  # type: ignore[attr-defined]
    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="启动本机数据分析 Agent 测试台")
    parser.add_argument("--port", type=int, default=8765, help="本机端口，默认 8765")
    args = parser.parse_args()
    server = create_server(port=args.port)
    host, port = server.server_address[:2]
    print(f"本地测试台：http://{host}:{port}")
    print("仅绑定 127.0.0.1；Ctrl+C 停止，停止后网页会话全部失效。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n本地测试台已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
