"""证据引用、审计事件和引用完整性检查。"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

from .domain import EvidenceRef
from .errors import ExecutionError
from .paths import sha256_file


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if hasattr(value, "item"):
        return _json_value(value.item())
    raise ExecutionError("证据中出现不可序列化的值。")


class EvidenceStore:
    def __init__(self, run_dir: Path, allowed_dataset_ids: frozenset[str]) -> None:
        self.run_dir = run_dir.resolve(strict=True)
        self.allowed_dataset_ids = allowed_dataset_ids
        self._items: list[EvidenceRef] = []
        self._evidence_ids: set[str] = set()
        self._step_ids: set[str] = set()

    @property
    def items(self) -> tuple[EvidenceRef, ...]:
        return tuple(self._items)

    def add(
        self,
        *,
        step_id: str,
        operation: str,
        dataset_ids: tuple[str, ...],
        parameters: dict[str, Any],
        status: str,
        facts: dict[str, Any] | None = None,
        artifact_path: str | None = None,
        error_code: str | None = None,
        message: str | None = None,
    ) -> EvidenceRef:
        evidence_id = "ev-" + step_id
        if evidence_id in self._evidence_ids or step_id in self._step_ids:
            raise ExecutionError("同一步骤不能重复登记证据。")
        unknown = set(dataset_ids) - self.allowed_dataset_ids
        if unknown:
            raise ExecutionError("证据引用了当前运行以外的数据集。")
        if status not in {"completed", "failed", "not_run"}:
            raise ExecutionError("证据状态无效。")
        if status == "completed" and not facts:
            raise ExecutionError("完成状态必须包含已计算事实。")
        if status != "completed" and artifact_path is not None:
            raise ExecutionError("失败或未运行步骤不能声明成功产物。")
        artifact_sha256: str | None = None
        if artifact_path is not None:
            artifact = (self.run_dir / artifact_path).resolve(strict=True)
            try:
                artifact.relative_to(self.run_dir)
            except ValueError as exc:
                raise ExecutionError("证据产物越出本次运行目录。") from exc
            if not artifact.is_file():
                raise ExecutionError("证据引用的产物不存在。")
            artifact_sha256 = sha256_file(artifact)

        item = EvidenceRef(
            evidence_id=evidence_id,
            step_id=step_id,
            operation=operation,
            dataset_ids=dataset_ids,
            parameters=_json_value(parameters),
            status=status,  # type: ignore[arg-type]
            facts=_json_value(facts or {}),
            artifact_path=artifact_path,
            artifact_sha256=artifact_sha256,
            error_code=error_code,
            message=message,
        )
        self._items.append(item)
        self._evidence_ids.add(evidence_id)
        self._step_ids.add(step_id)
        return item

    def by_id(self, evidence_id: str) -> EvidenceRef:
        for item in self._items:
            if item.evidence_id == evidence_id:
                return item
        raise ExecutionError("追问引用了本次会话中不存在的证据。")

    def as_dicts(self) -> list[dict[str, Any]]:
        return [item.to_dict() for item in self._items]

    def invalidate_completed(self, message: str) -> None:
        """源身份变化后，先前完成步骤不再能作为正式事实。"""
        self._items = [
            replace(
                item,
                status="failed",
                facts={},
                artifact_path=None,
                artifact_sha256=None,
                error_code="input_changed",
                message=message,
            )
            if item.status == "completed"
            else item
            for item in self._items
        ]

    def answer_follow_up(self, question: str, evidence_ids: list[str]) -> str:
        if not question.strip():
            return "问题为空，无法基于证据回答。"
        if not evidence_ids:
            return "证据不足：请明确引用本次报告中的 EvidenceRef。"
        completed = [self.by_id(item_id) for item_id in evidence_ids]
        if any(item.status != "completed" for item in completed):
            return "证据不足：所引用步骤未成功完成。"
        lines = ["仅依据本次运行的确定性证据："]
        for item in completed:
            facts = json.dumps(item.facts, ensure_ascii=False, sort_keys=True)
            lines.append(
                f"- {item.evidence_id}（步骤 {item.step_id}，数据集 "
                f"{', '.join(item.dataset_ids)}）：{facts}"
            )
        lines.append("以上未加入其他运行或模型常识。")
        return "\n".join(lines)


class AuditLog:
    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []

    @property
    def events(self) -> tuple[dict[str, Any], ...]:
        return tuple(self._events)

    def record(self, event: str, **metadata: Any) -> None:
        self._events.append({"event": event, **_json_value(metadata)})

    def to_jsonl(self) -> str:
        return "".join(
            json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n"
            for event in self._events
        )
