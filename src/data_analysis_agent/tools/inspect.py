"""数据概览和统计描述。"""

from __future__ import annotations

from typing import Any

import pandas as pd

from ..errors import ExecutionError


def profile(frame: pd.DataFrame, params: dict[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    if params:
        raise ExecutionError("profile 不接受参数。")
    table = pd.DataFrame(
        {
            "field": [str(column) for column in frame.columns],
            "dtype": [str(frame[column].dtype) for column in frame.columns],
            "missing_count": [int(frame[column].isna().sum()) for column in frame.columns],
            "unique_count": [int(frame[column].nunique(dropna=True)) for column in frame.columns],
        }
    )
    facts = {
        "row_count": int(len(frame)),
        "column_count": int(len(frame.columns)),
        "missing_cell_count": int(frame.isna().sum().sum()),
        "duplicate_row_count": int(frame.duplicated().sum()),
    }
    return table, facts


def describe(frame: pd.DataFrame, params: dict[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    columns = params.get("columns")
    if columns is None:
        columns = list(frame.select_dtypes(include="number").columns)
    if not isinstance(columns, list) or not columns:
        raise ExecutionError("describe 至少需要一个数值字段。")
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ExecutionError("describe 引用了不存在的字段。")
    if any(not pd.api.types.is_numeric_dtype(frame[column]) for column in columns):
        raise ExecutionError("describe 第一版只处理数值字段。")

    table = frame[columns].describe().transpose().reset_index(names="field")
    summaries: dict[str, dict[str, float | int | None]] = {}
    for column in columns:
        series = frame[column].dropna()
        summaries[column] = {
            "count": int(series.count()),
            "mean": None if series.empty else float(series.mean()),
            "min": None if series.empty else float(series.min()),
            "max": None if series.empty else float(series.max()),
        }
    return table, {"numeric_summaries": summaries}
