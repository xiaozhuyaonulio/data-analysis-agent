"""生成并输出一份短中文报告，供人工核对结论、数字、图表和 EvidenceRef。"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from data_analysis_agent.domain import ExecutionStep
from data_analysis_agent.executor import DeterministicExecutor
from data_analysis_agent.session import AnalysisSession


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep-root", type=Path)
    args = parser.parse_args()
    if args.keep_root is None:
        context = tempfile.TemporaryDirectory()
    else:
        args.keep_root.mkdir(parents=False, exist_ok=False)
        context = nullcontext(str(args.keep_root))
    with context as temp:
        root = Path(temp)
        source = root / "中文销售.csv"
        source.write_text(
            "类别,金额\n甲,10\n乙,20\n甲,30\n",
            encoding="utf-8",
        )
        session = AnalysisSession.for_work_dir(root)
        catalog = session.bind_inputs([source.name])
        dataset_id = catalog.refs[0].dataset_id
        session.start_run("human-report-review")
        outcome = DeterministicExecutor(session).execute(
            [
                ExecutionStep("profile", "profile", (dataset_id,), {}),
                ExecutionStep(
                    "aggregate",
                    "aggregate",
                    (dataset_id,),
                    {
                        "group_by": ["类别"],
                        "metrics": [
                            {"column": "金额", "function": "sum", "alias": "合计"}
                        ],
                    },
                ),
                ExecutionStep(
                    "chart",
                    "chart",
                    (dataset_id,),
                    {
                        "chart_type": "bar",
                        "x": "类别",
                        "y": "合计",
                        "title": "分类金额合计",
                    },
                    input_step_ids=("aggregate",),
                ),
            ],
            assumptions=("金额字段按输入文件中的数值直接求和。",),
        )
        report = outcome.artifacts["report"].read_text(encoding="utf-8")
        print(report)
        if args.keep_root is not None:
            print(f"CHART_PATH={outcome.run_dir / 'charts' / 'chart.png'}")
        expected = (
            outcome.status == "completed"
            and '"类别": "甲"' in report
            and '"合计": 40' in report
            and "ev-aggregate" in report
            and "charts/chart.png" in report
            and "产物 SHA-256" in report
        )
        return 0 if expected else 1


if __name__ == "__main__":
    raise SystemExit(main())
