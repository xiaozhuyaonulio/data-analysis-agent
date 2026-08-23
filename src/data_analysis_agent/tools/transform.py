"""受限筛选、聚合、派生、缺失处理和显式关联。"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd

from ..errors import ExecutionError


FILTER_OPERATORS = {
    "eq": lambda series, value: series == value,
    "ne": lambda series, value: series != value,
    "gt": lambda series, value: series > value,
    "ge": lambda series, value: series >= value,
    "lt": lambda series, value: series < value,
    "le": lambda series, value: series <= value,
}


def filter_rows(frame: pd.DataFrame, params: dict[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    column = params.get("column")
    operator = params.get("operator")
    if column not in frame.columns:
        raise ExecutionError("filter 引用了不存在的字段。")
    if operator not in FILTER_OPERATORS:
        raise ExecutionError("filter 使用了不支持的比较操作。")
    try:
        mask = FILTER_OPERATORS[operator](frame[column], params.get("value"))
        result = frame.loc[mask].copy()
    except (TypeError, ValueError) as exc:
        raise ExecutionError("filter 的字段类型与比较值不兼容。") from exc
    return result, {"input_rows": int(len(frame)), "output_rows": int(len(result))}


def aggregate(frame: pd.DataFrame, params: dict[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    group_by = params.get("group_by", [])
    metrics = params.get("metrics")
    if not isinstance(group_by, list) or not isinstance(metrics, list) or not metrics:
        raise ExecutionError("aggregate 需要 group_by 列表和至少一个指标。")
    missing = [column for column in group_by if column not in frame.columns]
    if missing:
        raise ExecutionError("aggregate 分组字段不存在。")
    named: dict[str, pd.NamedAgg] = {}
    for metric in metrics:
        if not isinstance(metric, dict):
            raise ExecutionError("aggregate 指标结构无效。")
        column = metric.get("column")
        function = metric.get("function")
        alias = metric.get("alias")
        if column not in frame.columns or function not in {"count", "sum", "mean", "min", "max", "median"}:
            raise ExecutionError("aggregate 指标字段或函数不受支持。")
        if not isinstance(alias, str) or not alias or alias in named:
            raise ExecutionError("aggregate 指标别名无效或重复。")
        named[alias] = pd.NamedAgg(column=column, aggfunc=function)
    try:
        if group_by:
            result = frame.groupby(group_by, dropna=False).agg(**named).reset_index()
        else:
            row = {}
            for metric in metrics:
                series = frame[metric["column"]]
                function = metric["function"]
                if function == "count":
                    value = series.count()
                else:
                    value = getattr(series, function)()
                row[metric["alias"]] = value
            result = pd.DataFrame([row])
    except (TypeError, ValueError) as exc:
        raise ExecutionError("aggregate 无法对所选字段执行指定函数。") from exc
    facts: dict[str, Any] = {
        "group_count": int(len(result)),
        "metric_count": len(metrics),
        "result_columns": [str(column) for column in result.columns],
        "result_complete_in_evidence": len(result) <= 20,
    }
    if len(result) <= 20:
        facts["result_records"] = json.loads(
            result.to_json(orient="records", date_format="iso", force_ascii=False)
        )
    else:
        facts["metric_summaries"] = {
            metric["alias"]: {
                "min": float(pd.to_numeric(result[metric["alias"]], errors="raise").min()),
                "max": float(pd.to_numeric(result[metric["alias"]], errors="raise").max()),
                "mean": float(pd.to_numeric(result[metric["alias"]], errors="raise").mean()),
            }
            for metric in metrics
        }
    return result, facts


def derive(frame: pd.DataFrame, params: dict[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    method = params.get("method")
    columns = params.get("columns")
    new_column = params.get("new_column")
    if method not in {"sum", "difference", "product", "ratio"}:
        raise ExecutionError("derive 方法不受支持。")
    if not isinstance(columns, list) or len(columns) != 2:
        raise ExecutionError("derive 第一版需要恰好两个输入字段。")
    if any(column not in frame.columns for column in columns):
        raise ExecutionError("derive 引用了不存在的字段。")
    if not isinstance(new_column, str) or not new_column or new_column in frame.columns:
        raise ExecutionError("derive 的新字段名无效或已存在。")
    left, right = (pd.to_numeric(frame[column], errors="raise") for column in columns)
    result = frame.copy()
    if method == "sum":
        result[new_column] = left + right
    elif method == "difference":
        result[new_column] = left - right
    elif method == "product":
        result[new_column] = left * right
    else:
        denominator = right.replace(0, pd.NA)
        result[new_column] = left / denominator
    return result, {
        "new_column": new_column,
        "method": method,
        "missing_result_count": int(result[new_column].isna().sum()),
    }


def fill_missing(frame: pd.DataFrame, params: dict[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    columns = params.get("columns")
    strategy = params.get("strategy")
    if not isinstance(columns, list) or not columns:
        raise ExecutionError("fill_missing 需要字段列表。")
    if any(column not in frame.columns for column in columns):
        raise ExecutionError("fill_missing 引用了不存在的字段。")
    if strategy not in {"drop", "mean", "median", "mode", "constant"}:
        raise ExecutionError("fill_missing 策略不受支持。")
    before = int(frame[columns].isna().sum().sum())
    result = frame.copy()
    if strategy == "drop":
        result = result.dropna(subset=columns)
    else:
        for column in columns:
            if strategy == "mean":
                value = pd.to_numeric(result[column], errors="raise").mean()
            elif strategy == "median":
                value = pd.to_numeric(result[column], errors="raise").median()
            elif strategy == "mode":
                modes = result[column].mode(dropna=True)
                if modes.empty:
                    raise ExecutionError("fill_missing 无法从全缺失字段计算众数。")
                value = modes.iloc[0]
            else:
                value = params.get("value")
            result[column] = result[column].fillna(value)
    after = int(result[columns].isna().sum().sum())
    return result, {
        "strategy": strategy,
        "missing_before": before,
        "missing_after": after,
        "output_rows": int(len(result)),
    }


def join_frames(
    left: pd.DataFrame,
    right: pd.DataFrame,
    params: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    left_on = params.get("left_on")
    right_on = params.get("right_on")
    how = params.get("how")
    if not isinstance(left_on, list) or not left_on or not isinstance(right_on, list):
        raise ExecutionError("join 必须显式提供左右关联字段。")
    if len(left_on) != len(right_on):
        raise ExecutionError("join 左右关联字段数量不一致。")
    if any(column not in left.columns for column in left_on):
        raise ExecutionError("join 左侧关联字段不存在。")
    if any(column not in right.columns for column in right_on):
        raise ExecutionError("join 右侧关联字段不存在。")
    if how not in {"inner", "left"}:
        raise ExecutionError("join 第一版只支持 inner 或 left。")
    try:
        result = left.merge(
            right,
            how=how,
            left_on=left_on,
            right_on=right_on,
            suffixes=("_left", "_right"),
            validate=params.get("validate", "many_to_many"),
        )
    except (ValueError, KeyError) as exc:
        raise ExecutionError("join 关联关系校验失败。") from exc
    return result, {
        "left_rows": int(len(left)),
        "right_rows": int(len(right)),
        "output_rows": int(len(result)),
        "left_on": left_on,
        "right_on": right_on,
        "how": how,
    }
