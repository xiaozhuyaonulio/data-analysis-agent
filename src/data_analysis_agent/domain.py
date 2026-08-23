"""跨组件共享的、可序列化的领域类型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


@dataclass(frozen=True)
class ColumnProfile:
    name: str
    dtype: str
    missing_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "dtype": self.dtype,
            "missing_count": self.missing_count,
        }


@dataclass(frozen=True)
class DatasetRef:
    dataset_id: str
    source_path: Path = field(repr=False)
    relative_path: str
    file_format: Literal["csv", "xlsx"]
    size_bytes: int
    modified_ns: int
    sha256: str
    row_count: int
    column_count: int
    columns: tuple[ColumnProfile, ...]
    duplicate_row_count: int

    def to_manifest_dict(self) -> dict[str, Any]:
        """本地产物可保存相对路径；绝对路径只保留在当前进程。"""
        return {
            "dataset_id": self.dataset_id,
            "relative_path": self.relative_path,
            "file_format": self.file_format,
            "size_bytes": self.size_bytes,
            "modified_ns": self.modified_ns,
            "sha256": self.sha256,
            "row_count": self.row_count,
            "column_count": self.column_count,
            "columns": [column.to_dict() for column in self.columns],
            "duplicate_row_count": self.duplicate_row_count,
        }

    def to_safe_payload_dict(self) -> dict[str, Any]:
        """默认云端载荷不包含路径、文件名、哈希或原始值。"""
        return {
            "dataset_id": self.dataset_id,
            "file_format": self.file_format,
            "row_count": self.row_count,
            "column_count": self.column_count,
            "columns": [column.to_dict() for column in self.columns],
            "duplicate_row_count": self.duplicate_row_count,
        }


RunStatus = Literal["pending", "running", "completed", "partial", "failed", "cancelled"]


@dataclass(frozen=True)
class ExecutionStep:
    step_id: str
    operation: str
    dataset_ids: tuple[str, ...]
    params: dict[str, Any]
    input_step_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "operation": self.operation,
            "dataset_ids": list(self.dataset_ids),
            "input_step_ids": list(self.input_step_ids),
            "params": self.params,
        }


EvidenceStatus = Literal["completed", "failed", "not_run"]


@dataclass(frozen=True)
class EvidenceRef:
    evidence_id: str
    step_id: str
    operation: str
    dataset_ids: tuple[str, ...]
    parameters: dict[str, Any]
    status: EvidenceStatus
    facts: dict[str, Any]
    artifact_path: str | None = None
    artifact_sha256: str | None = None
    error_code: str | None = None
    message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "step_id": self.step_id,
            "operation": self.operation,
            "dataset_ids": list(self.dataset_ids),
            "parameters": self.parameters,
            "status": self.status,
            "facts": self.facts,
            "artifact_path": self.artifact_path,
            "artifact_sha256": self.artifact_sha256,
            "error_code": self.error_code,
            "message": self.message,
        }


@dataclass(frozen=True)
class AnalysisPlan:
    version: str
    task_summary: str
    assumptions: tuple[str, ...]
    steps: tuple[ExecutionStep, ...]
    raw_output_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "task_summary": self.task_summary,
            "assumptions": list(self.assumptions),
            "steps": [step.to_dict() for step in self.steps],
            "raw_output_sha256": self.raw_output_sha256,
        }
