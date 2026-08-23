"""固定、可复现的分类/回归基础模型；不调参、不部署。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    mean_absolute_error,
    r2_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ..errors import ExecutionError


@dataclass(frozen=True)
class ModelingResult:
    metrics: pd.DataFrame
    facts: dict[str, Any]
    record: dict[str, Any]


def _finite_float(value: float) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ExecutionError("模型指标不是有限数值，已拒绝声明完成。")
    return result


def _preprocessor(frame: pd.DataFrame) -> tuple[ColumnTransformer, list[str], list[str]]:
    numeric = [
        str(column)
        for column in frame.columns
        if pd.api.types.is_numeric_dtype(frame[column])
    ]
    categorical = [str(column) for column in frame.columns if str(column) not in numeric]
    transformers = []
    if numeric:
        transformers.append(
            (
                "numeric",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="median")),
                        ("scale", StandardScaler()),
                    ]
                ),
                numeric,
            )
        )
    if categorical:
        transformers.append(
            (
                "categorical",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="most_frequent")),
                        (
                            "one_hot",
                            OneHotEncoder(handle_unknown="ignore", sparse_output=True),
                        ),
                    ]
                ),
                categorical,
            )
        )
    if not transformers:
        raise ExecutionError("没有可用于建模的特征。")
    return ColumnTransformer(transformers=transformers), numeric, categorical


def _top_coefficients(pipeline: Pipeline, limit: int = 20) -> list[dict[str, Any]]:
    preprocess = pipeline.named_steps["preprocess"]
    estimator = pipeline.named_steps["model"]
    try:
        names = [str(item) for item in preprocess.get_feature_names_out()]
        coefficients = np.asarray(estimator.coef_)
        values = coefficients[0] if coefficients.ndim == 2 else coefficients
        if coefficients.ndim == 2 and coefficients.shape[0] > 1:
            values = np.mean(np.abs(coefficients), axis=0)
        order = np.argsort(np.abs(values))[::-1][:limit]
        return [
            {"feature": names[index], "coefficient": float(values[index])}
            for index in order
        ]
    except (AttributeError, IndexError, ValueError):
        return []


def run_baseline_model(frame: pd.DataFrame, params: dict[str, Any]) -> ModelingResult:
    target = params.get("target")
    task_type = params.get("task_type")
    validation_fraction = float(params.get("validation_fraction", 0.2))
    random_state = int(params.get("random_state", 42))
    if target not in frame.columns:
        raise ExecutionError("建模目标字段不存在。")
    if task_type not in {"classification", "regression"}:
        raise ExecutionError("建模任务类型必须明确为 classification 或 regression。")

    requested_features = params.get("features")
    if requested_features is None:
        features = [str(column) for column in frame.columns if column != target]
    else:
        if not isinstance(requested_features, list) or not requested_features:
            raise ExecutionError("模型 features 必须是非空字段列表。")
        features = [str(column) for column in requested_features]
    if target in features:
        raise ExecutionError("检测到目标泄漏：目标字段不能作为特征。")
    if len(set(features)) != len(features) or any(
        feature not in frame.columns for feature in features
    ):
        raise ExecutionError("模型特征重复或不存在。")

    usable = frame[[*features, target]].copy()
    before_rows = len(usable)
    usable = usable.loc[usable[target].notna()].copy()
    dropped_target_rows = before_rows - len(usable)
    if len(usable) < 10:
        raise ExecutionError("有效样本少于 10 行，无法建立可靠的训练/验证划分。")
    X = usable[features]
    y = usable[target]
    if task_type == "regression":
        try:
            y = pd.to_numeric(y, errors="raise")
        except (TypeError, ValueError) as exc:
            raise ExecutionError("回归目标必须是数值。") from exc
    else:
        class_counts = y.value_counts(dropna=False)
        if len(class_counts) < 2:
            raise ExecutionError("分类目标至少需要两个类别。")
        if int(class_counts.min()) < 2:
            raise ExecutionError("分类目标每个类别至少需要两个样本以完成分层划分。")
        expected_validation_rows = math.ceil(len(y) * validation_fraction)
        if expected_validation_rows < len(class_counts):
            raise ExecutionError("验证集太小，无法覆盖每个分类类别。")

    stratify = y if task_type == "classification" else None
    try:
        X_train, X_valid, y_train, y_valid = train_test_split(
            X,
            y,
            test_size=validation_fraction,
            random_state=random_state,
            stratify=stratify,
        )
    except ValueError as exc:
        raise ExecutionError("训练/验证划分失败。") from exc
    if task_type == "regression" and len(y_valid) < 2:
        raise ExecutionError("回归验证集至少需要两个样本。")

    preprocess, numeric_features, categorical_features = _preprocessor(X_train)
    if task_type == "classification":
        baseline = DummyClassifier(strategy="most_frequent")
        estimator = LogisticRegression(max_iter=1000, random_state=random_state)
        metric_names = ("accuracy", "balanced_accuracy")
    else:
        baseline = DummyRegressor(strategy="mean")
        estimator = Ridge(alpha=1.0)
        metric_names = ("mae", "r2")
    baseline_pipeline = Pipeline(
        [("preprocess", preprocess), ("model", baseline)]
    )
    model_preprocess, _, _ = _preprocessor(X_train)
    model_pipeline = Pipeline(
        [("preprocess", model_preprocess), ("model", estimator)]
    )
    try:
        baseline_pipeline.fit(X_train, y_train)
        model_pipeline.fit(X_train, y_train)
        baseline_prediction = baseline_pipeline.predict(X_valid)
        model_prediction = model_pipeline.predict(X_valid)
    except (TypeError, ValueError) as exc:
        raise ExecutionError("基础模型训练或预测失败。") from exc

    if task_type == "classification":
        baseline_values = {
            "accuracy": _finite_float(accuracy_score(y_valid, baseline_prediction)),
            "balanced_accuracy": _finite_float(
                balanced_accuracy_score(y_valid, baseline_prediction)
            ),
        }
        model_values = {
            "accuracy": _finite_float(accuracy_score(y_valid, model_prediction)),
            "balanced_accuracy": _finite_float(
                balanced_accuracy_score(y_valid, model_prediction)
            ),
        }
        algorithm = "LogisticRegression"
        baseline_algorithm = "DummyClassifier(most_frequent)"
    else:
        baseline_values = {
            "mae": _finite_float(mean_absolute_error(y_valid, baseline_prediction)),
            "r2": _finite_float(r2_score(y_valid, baseline_prediction)),
        }
        model_values = {
            "mae": _finite_float(mean_absolute_error(y_valid, model_prediction)),
            "r2": _finite_float(r2_score(y_valid, model_prediction)),
        }
        algorithm = "Ridge(alpha=1.0)"
        baseline_algorithm = "DummyRegressor(mean)"

    metrics = pd.DataFrame(
        [
            {"model": "baseline", "metric": name, "value": baseline_values[name]}
            for name in metric_names
        ]
        + [
            {"model": "model", "metric": name, "value": model_values[name]}
            for name in metric_names
        ]
    )
    facts = {
        "task_type": task_type,
        "target": target,
        "train_rows": int(len(X_train)),
        "validation_rows": int(len(X_valid)),
        "dropped_missing_target_rows": int(dropped_target_rows),
        "feature_count": len(features),
        "baseline_metrics": baseline_values,
        "model_metrics": model_values,
        "random_state": random_state,
        "validation_fraction": validation_fraction,
    }
    record = {
        **facts,
        "features": features,
        "numeric_features": numeric_features,
        "categorical_features": categorical_features,
        "algorithm": algorithm,
        "baseline_algorithm": baseline_algorithm,
        "preprocessing_fit_scope": "training_only",
        "target_excluded_from_features": target not in features,
        "hyperparameter_search_performed": False,
        "deployment_performed": False,
        "top_coefficients": _top_coefficients(model_pipeline),
    }
    return ModelingResult(metrics=metrics, facts=facts, record=record)
