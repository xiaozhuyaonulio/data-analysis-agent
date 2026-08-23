"""Windows 优先的路径边界、独占目录和只写新文件能力。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import PathViolation, RunDirectoryError


FILE_ATTRIBUTE_REPARSE_POINT = 0x400
SUPPORTED_INPUT_SUFFIXES = {".csv", ".xlsx"}
RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def _is_reparse_point(path: Path) -> bool:
    try:
        stat_result = path.lstat()
    except OSError:
        return False
    attributes = getattr(stat_result, "st_file_attributes", 0)
    return path.is_symlink() or bool(attributes & FILE_ATTRIBUTE_REPARSE_POINT)


def _existing_components(path: Path) -> list[Path]:
    absolute = Path(os.path.abspath(path))
    components: list[Path] = []
    current = Path(absolute.anchor)
    if current.anchor:
        components.append(current)
    for part in absolute.parts[1:]:
        current = current / part
        if os.path.lexists(current):
            components.append(current)
        else:
            break
    return components


def _assert_no_reparse_points(path: Path) -> None:
    for component in _existing_components(path):
        if _is_reparse_point(component):
            raise PathViolation("路径包含符号链接或 Windows 重解析点，已拒绝。")


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


class PathGuard:
    """把所有输入和输出限制在用户选定的真实工作目录内。"""

    def __init__(self, work_dir: str | os.PathLike[str]) -> None:
        lexical_root = Path(os.path.abspath(Path(work_dir).expanduser()))
        if not lexical_root.exists() or not lexical_root.is_dir():
            raise PathViolation("工作目录不存在或不是文件夹。")
        _assert_no_reparse_points(lexical_root)
        self.root = lexical_root.resolve(strict=True)
        self._root_identity = self._identity(self.root)

    @staticmethod
    def _identity(path: Path) -> tuple[int, int]:
        info = path.stat(follow_symlinks=False)
        return info.st_dev, info.st_ino

    def _assert_root_unchanged(self) -> None:
        try:
            resolved = self.root.resolve(strict=True)
            identity = self._identity(self.root)
        except OSError as exc:
            raise PathViolation("工作目录在运行期间不可用。") from exc
        if resolved != self.root or identity != self._root_identity:
            raise PathViolation("工作目录身份在运行期间发生变化。")
        _assert_no_reparse_points(self.root)

    def _assert_within_root(self, resolved: Path) -> None:
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise PathViolation("所选路径超出工作目录。") from exc

    def select_input(self, selected: str | os.PathLike[str]) -> Path:
        self._assert_root_unchanged()
        raw = Path(selected).expanduser()
        candidate = raw if raw.is_absolute() else self.root / raw
        lexical = Path(os.path.abspath(candidate))
        try:
            resolved = lexical.resolve(strict=True)
        except OSError as exc:
            raise PathViolation("所选输入文件不存在或无法读取。") from exc
        self._assert_within_root(resolved)
        _assert_no_reparse_points(lexical)
        _assert_no_reparse_points(resolved)
        if not resolved.is_file():
            raise PathViolation("所选输入不是普通文件。")
        if resolved.suffix.lower() not in SUPPORTED_INPUT_SUFFIXES:
            raise PathViolation("第一版只支持 CSV 和 XLSX 文件。")
        return resolved

    def create_run_directory(self, run_id: str | None = None) -> Path:
        self._assert_root_unchanged()
        actual_run_id = run_id or (
            "run-"
            + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            + "-"
            + uuid.uuid4().hex[:10]
        )
        if not RUN_ID_PATTERN.fullmatch(actual_run_id):
            raise RunDirectoryError("运行 ID 含有不安全字符。")

        base = self.root / ".data_analysis_agent_runs"
        try:
            base.mkdir(mode=0o700, exist_ok=False)
        except FileExistsError:
            pass
        except OSError as exc:
            raise RunDirectoryError("无法创建运行目录根路径。") from exc

        try:
            base_resolved = base.resolve(strict=True)
        except OSError as exc:
            raise RunDirectoryError("运行目录根路径不可用。") from exc
        self._assert_within_root(base_resolved)
        _assert_no_reparse_points(base)
        if not base_resolved.is_dir():
            raise RunDirectoryError("运行目录根路径不是文件夹。")

        run_dir = base_resolved / actual_run_id
        try:
            run_dir.mkdir(mode=0o700, exist_ok=False)
        except FileExistsError as exc:
            raise RunDirectoryError("运行目录已存在，拒绝覆盖。") from exc
        except OSError as exc:
            raise RunDirectoryError("无法独占创建运行目录。") from exc

        resolved = run_dir.resolve(strict=True)
        self._assert_within_root(resolved)
        _assert_no_reparse_points(resolved)
        return resolved

    def prepare_output_path(self, run_dir: Path, relative_path: str | Path) -> Path:
        self._assert_root_unchanged()
        resolved_run = run_dir.resolve(strict=True)
        self._assert_within_root(resolved_run)
        _assert_no_reparse_points(resolved_run)

        relative = Path(relative_path)
        if relative.is_absolute() or not relative.parts or ".." in relative.parts:
            raise PathViolation("产物路径必须是运行目录内的安全相对路径。")

        parent = resolved_run
        for part in relative.parts[:-1]:
            if part in ("", "."):
                continue
            parent = parent / part
            try:
                parent.mkdir(mode=0o700, exist_ok=False)
            except FileExistsError:
                pass
            except OSError as exc:
                raise RunDirectoryError("无法创建产物子目录。") from exc
            resolved_parent = parent.resolve(strict=True)
            try:
                resolved_parent.relative_to(resolved_run)
            except ValueError as exc:
                raise PathViolation("产物子目录越出本次运行目录。") from exc
            _assert_no_reparse_points(parent)

        target = parent / relative.name
        if os.path.lexists(target):
            raise RunDirectoryError("目标产物已存在，拒绝覆盖。")
        return target

    def write_new_bytes(self, run_dir: Path, relative_path: str | Path, data: bytes) -> Path:
        target = self.prepare_output_path(run_dir, relative_path)
        try:
            with target.open("xb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError as exc:
            raise RunDirectoryError("目标产物并发出现，拒绝覆盖。") from exc
        except OSError as exc:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            raise RunDirectoryError("写入新产物失败。") from exc
        return target

    def write_new_text(
        self,
        run_dir: Path,
        relative_path: str | Path,
        text: str,
    ) -> Path:
        return self.write_new_bytes(run_dir, relative_path, text.encode("utf-8"))

    def write_new_json(
        self,
        run_dir: Path,
        relative_path: str | Path,
        value: Any,
    ) -> Path:
        payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        return self.write_new_text(run_dir, relative_path, payload)
