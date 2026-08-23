"""把未信任模型 JSON 转为严格、可追踪的白名单 AnalysisPlan。"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

import pandas as pd

from .catalog import DataCatalog
from .domain import AnalysisPlan, ExecutionStep
from .errors import ClarificationRequired, PlanValidationError


TOP_LEVEL_KEYS = {"version", "task_summary", "assumptions", "questions", "steps"}
STEP_KEYS = {"step_id", "operation", "dataset_ids", "input_step_ids", "params"}
CODE_PATTERNS = (
    re.compile(r"\x60{3}"),
    re.compile(r"(?i)\b(?:__import__|eval|exec|subprocess|os\.system)\s*\("),
    re.compile(r"(?i)\b(?:powershell|cmd\.exe|bash)\b\s+[-/]"),
    re.compile(r"(?i)\b(?:drop|delete|insert|update)\s+(?:table|from|into|[A-Za-z_])"),
    re.compile(r"(?i)\bselect\b.+\bfrom\b"),
)
NAME_PATTERN = re.compile(r"^[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_\-\u4e00-\u9fff ]{0,63}$")
STEP_ID_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
ALLOWED_OPERATIONS = {
    "profile",
    "describe",
    "filter",
    "aggregate",
    "derive",
    "fill_missing",
    "join",
    "chart",
    "model",
}


def _pairs_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise PlanValidationError("模型 JSON 包含重复键，已拒绝。")
        result[key] = value
    return result


def _reject_non_json_constant(value: str) -> None:
    raise PlanValidationError(f"模型 JSON 包含非标准数值常量 {value}。")


def _strict_keys(value: dict[str, Any], allowed: set[str], context: str) -> None:
    unknown = set(value) - allowed
    if unknown:
        raise PlanValidationError(f"{context} 包含未知字段，已拒绝。")


def _string_list(value: Any, context: str, *, max_items: int = 20) -> list[str]:
    if not isinstance(value, list) or len(value) > max_items:
        raise PlanValidationError(f"{context} 必须是长度受限的字符串列表。")
    if any(not isinstance(item, str) or not item.strip() or len(item) > 500 for item in value):
        raise PlanValidationError(f"{context} 包含空值、非字符串或过长内容。")
    return [item.strip() for item in value]


def _column_names(ref) -> dict[str, bool]:
    return {
        column.name: bool(
            pd.api.types.is_numeric_dtype(pd.api.types.pandas_dtype(column.dtype))
        )
        for column in ref.columns
    }


@dataclass(frozen=True)
class _Schema:
    columns: dict[str, bool]
    lineage: frozenset[str]


class PlanValidator:
    def __init__(self, catalog: DataCatalog) -> None:
        self.catalog = catalog

    def parse(self, raw_output: str) -> AnalysisPlan:
        self.catalog.verify_unchanged()
        if not isinstance(raw_output, str) or not raw_output.strip():
            raise PlanValidationError("模型计划为空。")
        if len(raw_output.encode("utf-8")) > 64 * 1024:
            raise PlanValidationError("模型计划超过大小上限。")
        if any(pattern.search(raw_output) for pattern in CODE_PATTERNS):
            raise PlanValidationError("模型计划包含代码或 SQL/Shell 样式内容，已拒绝。")
        try:
            value = json.loads(
                raw_output,
                object_pairs_hook=_pairs_without_duplicates,
                parse_constant=_reject_non_json_constant,
            )
        except PlanValidationError:
            raise
        except (json.JSONDecodeError, TypeError) as exc:
            raise PlanValidationError("模型计划不是合法的单一 JSON 对象。") from exc
        if not isinstance(value, dict):
            raise PlanValidationError("模型计划顶层必须是 JSON 对象。")
        _strict_keys(value, TOP_LEVEL_KEYS, "模型计划")
        missing = TOP_LEVEL_KEYS - set(value)
        if missing:
            raise PlanValidationError("模型计划缺少必需字段。")
        if value["version"] != "1.0":
            raise PlanValidationError("模型计划版本不受支持。")
        if (
            not isinstance(value["task_summary"], str)
            or not value["task_summary"].strip()
            or len(value["task_summary"]) > 1000
        ):
            raise PlanValidationError("task_summary 必须是非空短文本。")
        assumptions = tuple(_string_list(value["assumptions"], "assumptions", max_items=10))
        questions = _string_list(value["questions"], "questions", max_items=10)
        if questions:
            raise ClarificationRequired(
                "分析计划存在高影响歧义，必须先由用户回答。",
                details={"questions": questions},
            )
        if not isinstance(value["steps"], list) or not value["steps"]:
            raise PlanValidationError("没有澄清问题时，计划必须包含至少一个步骤。")
        if len(value["steps"]) > 50:
            raise PlanValidationError("模型计划步骤过多。")

        schemas: dict[str, _Schema] = {}
        steps: list[ExecutionStep] = []
        seen: set[str] = set()
        for raw_step in value["steps"]:
            step, schema = self._parse_step(raw_step, schemas, seen)
            steps.append(step)
            schemas[step.step_id] = schema
            seen.add(step.step_id)
        return AnalysisPlan(
            version="1.0",
            task_summary=value["task_summary"].strip(),
            assumptions=assumptions,
            steps=tuple(steps),
            raw_output_sha256=hashlib.sha256(raw_output.encode("utf-8")).hexdigest(),
        )

    def _parse_step(
        self,
        raw_step: Any,
        schemas: dict[str, _Schema],
        seen: set[str],
    ) -> tuple[ExecutionStep, _Schema]:
        if not isinstance(raw_step, dict):
            raise PlanValidationError("每个步骤必须是 JSON 对象。")
        _strict_keys(raw_step, STEP_KEYS, "步骤")
        if set(raw_step) != STEP_KEYS:
            raise PlanValidationError("步骤缺少必需字段。")
        step_id = raw_step["step_id"]
        operation = raw_step["operation"]
        if (
            not isinstance(step_id, str)
            or not STEP_ID_PATTERN.fullmatch(step_id)
            or step_id in seen
        ):
            raise PlanValidationError("步骤 ID 无效或重复。")
        if operation not in ALLOWED_OPERATIONS:
            raise PlanValidationError("计划包含未知或不允许的操作。")
        dataset_ids = _string_list(raw_step["dataset_ids"], "dataset_ids", max_items=10)
        if not dataset_ids or len(set(dataset_ids)) != len(dataset_ids):
            raise PlanValidationError("dataset_ids 不能为空或重复。")
        if set(dataset_ids) - self.catalog.dataset_ids:
            raise PlanValidationError("计划引用了错误或陈旧的数据集 ID。")
        input_step_ids = _string_list(
            raw_step["input_step_ids"],
            "input_step_ids",
            max_items=2,
        )
        if len(set(input_step_ids)) != len(input_step_ids):
            raise PlanValidationError("input_step_ids 不能重复。")
        if any(item not in schemas for item in input_step_ids):
            raise PlanValidationError("步骤引用了未来、失败或不存在的前置步骤。")
        if not isinstance(raw_step["params"], dict):
            raise PlanValidationError("步骤 params 必须是 JSON 对象。")
        params = raw_step["params"]

        input_schemas = self._input_schemas(
            operation,
            tuple(dataset_ids),
            tuple(input_step_ids),
            schemas,
        )
        output_schema = self._validate_operation(operation, params, input_schemas)
        lineage = frozenset(dataset_ids)
        if input_schemas and frozenset().union(*(schema.lineage for schema in input_schemas)) != lineage:
            raise PlanValidationError("步骤的数据集引用与前置输出血缘不一致。")
        return (
            ExecutionStep(
                step_id=step_id,
                operation=operation,
                dataset_ids=tuple(dataset_ids),
                input_step_ids=tuple(input_step_ids),
                params=params,
            ),
            _Schema(columns=output_schema, lineage=lineage),
        )

    def _input_schemas(
        self,
        operation: str,
        dataset_ids: tuple[str, ...],
        input_step_ids: tuple[str, ...],
        schemas: dict[str, _Schema],
    ) -> list[_Schema]:
        if input_step_ids:
            if operation == "join" or len(input_step_ids) != 1:
                raise PlanValidationError("第一版只允许普通步骤消费一个前置输出。")
            return [schemas[input_step_ids[0]]]
        if operation == "join":
            if len(dataset_ids) != 2:
                raise ClarificationRequired(
                    "联合分析必须明确两个数据集及其关联字段。",
                    details={"questions": ["请确认左右数据集和对应关联字段。"]},
                )
            return [
                _Schema(_column_names(self.catalog.ref(item)), frozenset({item}))
                for item in dataset_ids
            ]
        if len(dataset_ids) != 1:
            raise ClarificationRequired(
                "多个文件的分析关系不明确。",
                details={"questions": ["请确认文件之间是否关联及字段映射。"]},
            )
        item = dataset_ids[0]
        return [_Schema(_column_names(self.catalog.ref(item)), frozenset({item}))]

    def _validate_operation(
        self,
        operation: str,
        params: dict[str, Any],
        inputs: list[_Schema],
    ) -> dict[str, bool]:
        if operation == "profile":
            _strict_keys(params, set(), "profile.params")
            return {
                "field": False,
                "dtype": False,
                "missing_count": True,
                "unique_count": True,
            }
        if operation == "describe":
            _strict_keys(params, {"columns"}, "describe.params")
            columns = self._columns(params.get("columns"), inputs[0], "describe")
            if not columns:
                columns = [name for name, numeric in inputs[0].columns.items() if numeric]
            if not columns or any(not inputs[0].columns[column] for column in columns):
                raise PlanValidationError("describe 只能引用至少一个数值字段。")
            return {
                "field": False,
                "count": True,
                "mean": True,
                "std": True,
                "min": True,
                "25%": True,
                "50%": True,
                "75%": True,
                "max": True,
            }
        if operation == "filter":
            _strict_keys(params, {"column", "operator", "value"}, "filter.params")
            self._one_column(params.get("column"), inputs[0], "filter")
            if params.get("operator") not in {"eq", "ne", "gt", "ge", "lt", "le"}:
                raise PlanValidationError("filter operator 不受支持。")
            if not (
                params.get("value") is None
                or isinstance(params.get("value"), (str, int, float, bool))
            ):
                raise PlanValidationError("filter value 必须是简单字面值。")
            return dict(inputs[0].columns)
        if operation == "aggregate":
            _strict_keys(params, {"group_by", "metrics"}, "aggregate.params")
            group_by = self._columns(params.get("group_by"), inputs[0], "aggregate.group_by")
            metrics = params.get("metrics")
            if not isinstance(metrics, list) or not metrics:
                raise PlanValidationError("aggregate 至少需要一个指标。")
            output = {column: inputs[0].columns[column] for column in group_by}
            for metric in metrics:
                if not isinstance(metric, dict):
                    raise PlanValidationError("aggregate metric 必须是对象。")
                _strict_keys(metric, {"column", "function", "alias"}, "aggregate.metric")
                if set(metric) != {"column", "function", "alias"}:
                    raise PlanValidationError("aggregate metric 缺少字段。")
                column = self._one_column(metric["column"], inputs[0], "aggregate")
                function = metric["function"]
                alias = metric["alias"]
                if function not in {"count", "sum", "mean", "min", "max", "median"}:
                    raise PlanValidationError("aggregate 函数不受支持。")
                if function != "count" and not inputs[0].columns[column]:
                    raise PlanValidationError("该 aggregate 函数要求数值字段。")
                if not isinstance(alias, str) or not NAME_PATTERN.fullmatch(alias) or alias in output:
                    raise PlanValidationError("aggregate alias 无效或重复。")
                output[alias] = True
            return output
        if operation == "derive":
            _strict_keys(params, {"method", "columns", "new_column"}, "derive.params")
            columns = self._columns(params.get("columns"), inputs[0], "derive")
            if len(columns) != 2 or any(not inputs[0].columns[item] for item in columns):
                raise PlanValidationError("derive 需要两个数值字段。")
            if params.get("method") not in {"sum", "difference", "product", "ratio"}:
                raise PlanValidationError("derive 方法不受支持。")
            new_column = params.get("new_column")
            if (
                not isinstance(new_column, str)
                or not NAME_PATTERN.fullmatch(new_column)
                or new_column in inputs[0].columns
            ):
                raise PlanValidationError("derive 新字段名无效或已存在。")
            return {**inputs[0].columns, new_column: True}
        if operation == "fill_missing":
            allowed = {"columns", "strategy", "value"}
            _strict_keys(params, allowed, "fill_missing.params")
            columns = self._columns(params.get("columns"), inputs[0], "fill_missing")
            if not columns:
                raise PlanValidationError("fill_missing 字段不能为空。")
            strategy = params.get("strategy")
            if strategy not in {"drop", "mean", "median", "mode", "constant"}:
                raise PlanValidationError("fill_missing 策略不受支持。")
            if strategy in {"mean", "median"} and any(
                not inputs[0].columns[item] for item in columns
            ):
                raise PlanValidationError("均值或中位数填补要求数值字段。")
            if strategy == "constant":
                if "value" not in params or not isinstance(
                    params["value"], (str, int, float, bool)
                ):
                    raise PlanValidationError("constant 填补需要简单 value。")
            elif "value" in params:
                raise PlanValidationError("非 constant 填补不能携带 value。")
            return dict(inputs[0].columns)
        if operation == "join":
            allowed = {"left_on", "right_on", "how", "validate"}
            _strict_keys(params, allowed, "join.params")
            if set(params) != allowed:
                raise ClarificationRequired(
                    "联合分析缺少明确关联映射。",
                    details={"questions": ["请确认左右关联字段、连接方式和基数关系。"]},
                )
            left_on = self._columns(params["left_on"], inputs[0], "join.left_on")
            right_on = self._columns(params["right_on"], inputs[1], "join.right_on")
            if not left_on or len(left_on) != len(right_on):
                raise ClarificationRequired(
                    "联合分析的左右关联字段不完整。",
                    details={"questions": ["请提供一一对应的左右关联字段。"]},
                )
            if params["how"] not in {"inner", "left"}:
                raise PlanValidationError("join how 不受支持。")
            if params["validate"] not in {
                "one_to_one",
                "one_to_many",
                "many_to_one",
                "many_to_many",
            }:
                raise PlanValidationError("join validate 不受支持。")
            output = dict(inputs[0].columns)
            for column, numeric in inputs[1].columns.items():
                if column in output and column not in right_on:
                    output[column + "_right"] = numeric
                elif column not in right_on:
                    output[column] = numeric
            return output
        if operation == "chart":
            allowed = {"chart_type", "x", "y", "title"}
            _strict_keys(params, allowed, "chart.params")
            if set(params) != allowed:
                raise PlanValidationError("chart.params 缺少必需字段。")
            chart_type = params.get("chart_type")
            if chart_type not in {"bar", "line", "scatter", "histogram"}:
                raise PlanValidationError("chart_type 不受支持。")
            x = self._one_column(params.get("x"), inputs[0], "chart")
            y = params.get("y")
            if chart_type == "histogram":
                if y is not None or not inputs[0].columns[x]:
                    raise PlanValidationError("histogram 只接受一个数值 x 字段和空 y。")
            else:
                y = self._one_column(y, inputs[0], "chart")
                if not inputs[0].columns[y]:
                    raise PlanValidationError("图表 y 字段必须是数值。")
                if chart_type == "scatter" and not inputs[0].columns[x]:
                    raise PlanValidationError("scatter x 字段必须是数值。")
            if not isinstance(params.get("title"), str) or len(params["title"]) > 200:
                raise PlanValidationError("图表标题无效。")
            return dict(inputs[0].columns)
        if operation == "model":
            allowed = {
                "target",
                "task_type",
                "features",
                "validation_fraction",
                "random_state",
            }
            _strict_keys(params, allowed, "model.params")
            if not params.get("target") or not params.get("task_type"):
                raise ClarificationRequired(
                    "基础建模缺少目标变量或任务类型。",
                    details={"questions": ["请明确目标变量以及分类或回归任务类型。"]},
                )
            target = self._one_column(params["target"], inputs[0], "model.target")
            if params["task_type"] not in {"classification", "regression"}:
                raise ClarificationRequired(
                    "基础建模任务类型不明确。",
                    details={"questions": ["请确认任务类型是 classification 还是 regression。"]},
                )
            features = params.get("features")
            if features is not None:
                feature_list = self._columns(features, inputs[0], "model.features")
                if target in feature_list:
                    raise PlanValidationError("目标字段不能同时作为模型特征。")
            fraction = params.get("validation_fraction", 0.2)
            if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
                raise PlanValidationError("validation_fraction 必须是数字。")
            if not 0.1 <= float(fraction) <= 0.4:
                raise PlanValidationError("validation_fraction 必须在 0.1 到 0.4 之间。")
            random_state = params.get("random_state", 42)
            if isinstance(random_state, bool) or not isinstance(random_state, int):
                raise PlanValidationError("random_state 必须是整数。")
            if not 0 <= random_state <= 2**32 - 1:
                raise PlanValidationError("random_state 超出可复现随机种子范围。")
            return {"model": False, "metric": False, "value": True}
        raise PlanValidationError("操作不受支持。")

    @staticmethod
    def _columns(value: Any, schema: _Schema, context: str) -> list[str]:
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise PlanValidationError(f"{context} 字段列表无效。")
        if len(set(value)) != len(value) or any(item not in schema.columns for item in value):
            raise PlanValidationError(f"{context} 引用了重复或不存在的字段。")
        return list(value)

    @staticmethod
    def _one_column(value: Any, schema: _Schema, context: str) -> str:
        if not isinstance(value, str) or value not in schema.columns:
            raise PlanValidationError(f"{context} 引用了不存在的字段。")
        return value
