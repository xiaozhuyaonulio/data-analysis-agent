"""单次会话状态；不使用模块级缓存或跨任务长期记忆。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import CatalogBuilder, DataCatalog
from .errors import InputChanged
from .paths import PathGuard


@dataclass
class AnalysisSession:
    guard: PathGuard
    session_id: str = field(default_factory=lambda: "session-" + uuid.uuid4().hex)
    catalog: DataCatalog | None = None
    run_id: str | None = None
    run_dir: Path | None = None
    invalidated_reason: str | None = None

    @classmethod
    def for_work_dir(cls, work_dir: str | Path) -> "AnalysisSession":
        return cls(guard=PathGuard(work_dir))

    def bind_inputs(self, selected_files: list[str | Path]) -> DataCatalog:
        if self.catalog is not None:
            raise RuntimeError("当前会话已经绑定数据；新任务必须创建新会话。")
        self.catalog = CatalogBuilder(self.guard).build(selected_files)
        return self.catalog

    def assert_current(self) -> None:
        if self.invalidated_reason:
            raise InputChanged(self.invalidated_reason)
        if self.catalog is None:
            raise RuntimeError("当前会话尚未绑定数据。")
        try:
            self.catalog.verify_unchanged()
        except InputChanged as exc:
            self.invalidated_reason = exc.message
            raise

    def start_run(self, run_id: str | None = None) -> Path:
        if self.catalog is None:
            raise RuntimeError("建立运行目录前必须先绑定数据。")
        self.assert_current()
        self.run_dir = self.guard.create_run_directory(run_id)
        self.run_id = self.run_dir.name
        return self.run_dir

    def snapshot(self) -> dict[str, object]:
        self.assert_current()
        assert self.catalog is not None
        return {
            "session_id": self.session_id,
            "run_id": self.run_id,
            "datasets": self.catalog.manifest(),
        }
