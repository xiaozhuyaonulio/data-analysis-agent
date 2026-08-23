"""合成数据性能/资源基线；不需要 API Key，也不保存真实数据。"""

from __future__ import annotations

import argparse
import gc
import json
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from data_analysis_agent.executor import DeterministicExecutor
from data_analysis_agent.paths import sha256_file
from data_analysis_agent.plan_validator import PlanValidator
from data_analysis_agent.session import AnalysisSession


def _plan(dataset_id: str) -> str:
    return json.dumps({
        "version": "1.0",
        "task_summary": "对合成数据建立概览、分组均值和图表基线",
        "assumptions": ["本案例为无敏感信息的合成数据。"],
        "questions": [],
        "steps": [
            {
                "step_id": "profile",
                "operation": "profile",
                "dataset_ids": [dataset_id],
                "input_step_ids": [],
                "params": {},
            },
            {
                "step_id": "aggregate",
                "operation": "aggregate",
                "dataset_ids": [dataset_id],
                "input_step_ids": [],
                "params": {
                    "group_by": ["category"],
                    "metrics": [
                        {"column": "value", "function": "mean", "alias": "mean_value"}
                    ],
                },
            },
            {
                "step_id": "chart",
                "operation": "chart",
                "dataset_ids": [dataset_id],
                "input_step_ids": ["aggregate"],
                "params": {
                    "chart_type": "bar",
                    "x": "category",
                    "y": "mean_value",
                    "title": "合成数据分组均值",
                },
            },
        ],
    }, ensure_ascii=False)


def run(rows: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root / "synthetic.csv"
        frame = pd.DataFrame({
            "row_id": range(rows),
            "category": [f"group-{index % 10}" for index in range(rows)],
            "value": [(index % 1000) / 10 for index in range(rows)],
            "other": [index % 7 for index in range(rows)],
        })
        frame.to_csv(source, index=False, encoding="utf-8")
        del frame
        gc.collect()
        source_before = sha256_file(source)

        tracemalloc.start()
        started = time.perf_counter()
        session = AnalysisSession.for_work_dir(root)
        catalog_started = time.perf_counter()
        catalog = session.bind_inputs([source.name])
        catalog_seconds = time.perf_counter() - catalog_started
        plan = PlanValidator(catalog).parse(_plan(catalog.refs[0].dataset_id))
        session.start_run("performance-baseline")
        execution_started = time.perf_counter()
        outcome = DeterministicExecutor(session).execute_plan(plan)
        execution_seconds = time.perf_counter() - execution_started
        elapsed = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        report = outcome.artifacts["report"].read_text(encoding="utf-8")
        result = {
            "rows": rows,
            "columns": 4,
            "source_size_bytes": source.stat().st_size,
            "catalog_seconds": round(catalog_seconds, 4),
            "execution_seconds": round(execution_seconds, 4),
            "total_seconds": round(elapsed, 4),
            "python_tracemalloc_peak_mib": round(peak / 1024 / 1024, 2),
            "status": outcome.status,
            "evidence_count": len(outcome.evidence.items),
            "input_sha256_unchanged": source_before == sha256_file(source),
            "report_has_all_evidence_refs": all(
                item.evidence_id in report for item in outcome.evidence.items
            ),
            "note": "tracemalloc 只统计 Python 跟踪的分配，不等同于进程总 RSS。",
        }
        result["passed"] = (
            result["status"] == "completed"
            and result["input_sha256_unchanged"]
            and result["report_has_all_evidence_refs"]
            and result["evidence_count"] == 3
        )
        return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=200_000)
    args = parser.parse_args()
    if not 1 <= args.rows <= 1_000_000:
        parser.error("--rows 必须在 1 到 1000000 之间")
    result = run(args.rows)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
