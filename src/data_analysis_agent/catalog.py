"""只读加载 CSV/XLSX，并建立可复核的数据身份和结构目录。"""

from __future__ import annotations

import csv
import hashlib
from zipfile import BadZipFile
from collections.abc import Iterable
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from .domain import ColumnProfile, DatasetRef
from .errors import InputChanged, UnsupportedInput
from .paths import PathGuard, sha256_file


CSV_ENCODINGS = ("utf-8-sig", "gb18030")


def _csv_header_and_encoding(path: Path) -> tuple[list[object], str]:
    last_error: Exception | None = None
    for encoding in CSV_ENCODINGS:
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                header = next(csv.reader(handle))
            return list(header), encoding
        except (UnicodeDecodeError, StopIteration, csv.Error) as exc:
            last_error = exc
    raise UnsupportedInput("CSV 为空、编码不受支持或表头损坏。") from last_error


def _xlsx_header(path: Path) -> list[object]:
    try:
        workbook = load_workbook(
            filename=path,
            read_only=True,
            data_only=True,
            keep_links=False,
        )
        try:
            sheet = workbook.worksheets[0]
            row = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True))
            return list(row)
        finally:
            workbook.close()
    except (BadZipFile, IndexError, StopIteration, OSError, ValueError) as exc:
        raise UnsupportedInput("XLSX 为空或工作簿结构不受支持。") from exc


def _validate_header(header: list[object]) -> list[str]:
    if not header:
        raise UnsupportedInput("输入文件没有字段。")
    names = ["" if value is None else str(value).strip() for value in header]
    if any(not name for name in names):
        raise UnsupportedInput("输入文件存在空字段名，第一版拒绝猜测字段。")
    if len(set(names)) != len(names):
        raise UnsupportedInput("输入文件存在重复字段名，第一版拒绝自动重命名。")
    return names


class DataCatalog:
    """当前会话的数据引用；DataFrame 仅存在于本进程内。"""

    def __init__(self, refs: Iterable[DatasetRef], frames: dict[str, pd.DataFrame]) -> None:
        self._refs = {ref.dataset_id: ref for ref in refs}
        self._frames = frames

    @property
    def refs(self) -> tuple[DatasetRef, ...]:
        return tuple(self._refs.values())

    @property
    def dataset_ids(self) -> frozenset[str]:
        return frozenset(self._refs)

    def ref(self, dataset_id: str) -> DatasetRef:
        try:
            return self._refs[dataset_id]
        except KeyError as exc:
            raise UnsupportedInput("计划引用了本次会话中不存在的数据集。") from exc

    def frame(self, dataset_id: str) -> pd.DataFrame:
        self.verify_unchanged(dataset_id)
        try:
            return self._frames[dataset_id].copy(deep=True)
        except KeyError as exc:
            raise UnsupportedInput("数据集未绑定到当前会话。") from exc

    def safe_payload_summary(self) -> list[dict[str, object]]:
        return [ref.to_safe_payload_dict() for ref in self.refs]

    def manifest(self) -> list[dict[str, object]]:
        return [ref.to_manifest_dict() for ref in self.refs]

    def verify_unchanged(self, dataset_id: str | None = None) -> None:
        refs = (self.ref(dataset_id),) if dataset_id else self.refs
        for ref in refs:
            try:
                info = ref.source_path.stat()
                current_hash = sha256_file(ref.source_path)
            except OSError as exc:
                raise InputChanged("原始输入在运行期间不可用。") from exc
            if (
                info.st_size != ref.size_bytes
                or info.st_mtime_ns != ref.modified_ns
                or current_hash != ref.sha256
            ):
                raise InputChanged("原始输入内容或身份在运行期间发生变化，旧计划和证据已失效。")


class CatalogBuilder:
    def __init__(self, guard: PathGuard) -> None:
        self.guard = guard

    def build(self, selected_files: Iterable[str | Path]) -> DataCatalog:
        selected = list(selected_files)
        if not selected:
            raise UnsupportedInput("至少需要明确选择一个 CSV 或 XLSX 文件。")

        refs: list[DatasetRef] = []
        frames: dict[str, pd.DataFrame] = {}
        seen_paths: set[Path] = set()
        for selected_file in selected:
            path = self.guard.select_input(selected_file)
            if path in seen_paths:
                raise UnsupportedInput("同一输入文件不能重复选择。")
            seen_paths.add(path)
            ref, frame = self._inspect_one(path)
            refs.append(ref)
            frames[ref.dataset_id] = frame
        return DataCatalog(refs, frames)

    def _inspect_one(self, path: Path) -> tuple[DatasetRef, pd.DataFrame]:
        before = path.stat()
        before_hash = sha256_file(path)
        suffix = path.suffix.lower()
        try:
            if suffix == ".csv":
                raw_header, encoding = _csv_header_and_encoding(path)
                names = _validate_header(raw_header)
                frame = pd.read_csv(path, encoding=encoding)
            elif suffix == ".xlsx":
                names = _validate_header(_xlsx_header(path))
                frame = pd.read_excel(path, engine="openpyxl")
            else:
                raise UnsupportedInput("第一版只支持 CSV 和 XLSX 文件。")
        except UnsupportedInput:
            raise
        except (OSError, ValueError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
            raise UnsupportedInput("输入文件无法按结构化表格读取。") from exc

        actual_names = [str(column).strip() for column in frame.columns]
        if actual_names != names:
            raise UnsupportedInput("读取后的字段与原始表头不一致，已停止以避免错误引用。")
        frame.columns = actual_names

        after = path.stat()
        after_hash = sha256_file(path)
        if (
            before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
            or before_hash != after_hash
        ):
            raise InputChanged("原始输入在建立目录期间发生变化。")

        relative = path.relative_to(self.guard.root).as_posix()
        dataset_id = "ds-" + hashlib.sha256(
            (relative + "\0" + after_hash).encode("utf-8")
        ).hexdigest()[:16]
        columns = tuple(
            ColumnProfile(
                name=name,
                dtype=str(frame[name].dtype),
                missing_count=int(frame[name].isna().sum()),
            )
            for name in actual_names
        )
        ref = DatasetRef(
            dataset_id=dataset_id,
            source_path=path,
            relative_path=relative,
            file_format="csv" if suffix == ".csv" else "xlsx",
            size_bytes=after.st_size,
            modified_ns=after.st_mtime_ns,
            sha256=after_hash,
            row_count=int(len(frame)),
            column_count=int(len(frame.columns)),
            columns=columns,
            duplicate_row_count=int(frame.duplicated().sum()),
        )
        return ref, frame
