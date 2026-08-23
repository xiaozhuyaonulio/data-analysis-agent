"""使用内存缓冲生成 PNG，随后由 PathGuard 独占写入。"""

from __future__ import annotations

from io import BytesIO
from typing import Any

import matplotlib

matplotlib.use("Agg")
matplotlib.rcParams["font.sans-serif"] = [
    "Microsoft YaHei",
    "Noto Sans SC",
    "SimHei",
    "DejaVu Sans",
]
matplotlib.rcParams["axes.unicode_minus"] = False

from matplotlib.figure import Figure
import pandas as pd

from ..errors import ExecutionError


def chart_png(frame: pd.DataFrame, params: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    chart_type = params.get("chart_type")
    x = params.get("x")
    y = params.get("y")
    if chart_type not in {"bar", "line", "scatter", "histogram"}:
        raise ExecutionError("图表类型不受支持。")
    required = [x] if chart_type == "histogram" else [x, y]
    if any(not isinstance(column, str) or column not in frame.columns for column in required):
        raise ExecutionError("图表引用了不存在的字段。")

    figure = Figure(figsize=(7.2, 4.5), layout="constrained")
    axis = figure.subplots()
    try:
        if chart_type == "bar":
            axis.bar(frame[x].astype(str), pd.to_numeric(frame[y], errors="raise"))
        elif chart_type == "line":
            axis.plot(frame[x], pd.to_numeric(frame[y], errors="raise"), marker="o")
        elif chart_type == "scatter":
            axis.scatter(
                pd.to_numeric(frame[x], errors="raise"),
                pd.to_numeric(frame[y], errors="raise"),
            )
        else:
            axis.hist(pd.to_numeric(frame[x], errors="raise").dropna(), bins=10)
    except (TypeError, ValueError) as exc:
        raise ExecutionError("图表字段类型不满足所选图形。") from exc
    axis.set_title(str(params.get("title", "数据图表")))
    axis.set_xlabel(str(x))
    if y:
        axis.set_ylabel(str(y))
    buffer = BytesIO()
    figure.savefig(buffer, format="png", dpi=150)
    return buffer.getvalue(), {
        "chart_type": chart_type,
        "x": x,
        "y": y,
        "point_count": int(len(frame)),
    }
