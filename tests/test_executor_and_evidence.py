from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from data_analysis_agent.domain import ExecutionStep
from data_analysis_agent.executor import DeterministicExecutor
from data_analysis_agent.paths import sha256_file
from data_analysis_agent.session import AnalysisSession


class ExecutorAndEvidenceTests(unittest.TestCase):
    def test_single_csv_analysis_chart_report_is_traceable(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sales.csv"
            source.write_text(
                "category,amount\nA,10\nB,20\nA,30\n",
                encoding="utf-8",
            )
            before = sha256_file(source)
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs(["sales.csv"])
            dataset_id = catalog.refs[0].dataset_id
            session.start_run("run-analysis")
            steps = [
                ExecutionStep("profile", "profile", (dataset_id,), {}),
                ExecutionStep(
                    "aggregate",
                    "aggregate",
                    (dataset_id,),
                    {
                        "group_by": ["category"],
                        "metrics": [
                            {"column": "amount", "function": "sum", "alias": "total"}
                        ],
                    },
                ),
                ExecutionStep(
                    "chart",
                    "chart",
                    (dataset_id,),
                    {
                        "chart_type": "bar",
                        "x": "category",
                        "y": "total",
                        "title": "分类合计",
                    },
                    input_step_ids=("aggregate",),
                ),
            ]

            outcome = DeterministicExecutor(session).execute(steps)

            self.assertEqual(outcome.status, "completed")
            self.assertEqual(before, sha256_file(source))
            report = outcome.artifacts["report"].read_text(encoding="utf-8")
            self.assertIn("ev-profile", report)
            self.assertIn("ev-aggregate", report)
            self.assertIn("charts/chart.png", report)
            self.assertIn('"category": "A"', report)
            self.assertIn('"total": 40', report)
            self.assertTrue((outcome.run_dir / "charts" / "chart.png").read_bytes().startswith(b"\x89PNG"))
            evidence = json.loads(outcome.artifacts["evidence"].read_text(encoding="utf-8"))
            self.assertEqual([item["status"] for item in evidence], ["completed"] * 3)
            self.assertTrue(all(item["dataset_ids"] == [dataset_id] for item in evidence))
            self.assertTrue(all(item["artifact_sha256"] for item in evidence))

    def test_transform_chain_is_local_and_source_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("a,b,group\n1,2,x\n3,,x\n5,10,y\n", encoding="utf-8")
            before = sha256_file(source)
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs(["data.csv"])
            dataset_id = catalog.refs[0].dataset_id
            session.start_run("run-transform")
            steps = [
                ExecutionStep(
                    "fill",
                    "fill_missing",
                    (dataset_id,),
                    {"columns": ["b"], "strategy": "mean"},
                ),
                ExecutionStep(
                    "derive",
                    "derive",
                    (dataset_id,),
                    {"method": "sum", "columns": ["a", "b"], "new_column": "total"},
                    input_step_ids=("fill",),
                ),
                ExecutionStep(
                    "filter",
                    "filter",
                    (dataset_id,),
                    {"column": "total", "operator": "gt", "value": 5},
                    input_step_ids=("derive",),
                ),
            ]
            outcome = DeterministicExecutor(session).execute(steps)
            self.assertEqual(outcome.status, "completed")
            self.assertEqual(before, sha256_file(source))

    def test_failure_is_partial_and_later_steps_are_not_run(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "data.csv").write_text("a,b\n1,x\n2,y\n", encoding="utf-8")
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs(["data.csv"])
            dataset_id = catalog.refs[0].dataset_id
            session.start_run("run-partial")
            steps = [
                ExecutionStep("profile", "profile", (dataset_id,), {}),
                ExecutionStep(
                    "bad-chart",
                    "chart",
                    (dataset_id,),
                    {"chart_type": "scatter", "x": "a", "y": "b"},
                ),
                ExecutionStep("later", "profile", (dataset_id,), {}),
            ]
            outcome = DeterministicExecutor(session).execute(steps)
            self.assertEqual(outcome.status, "partial")
            self.assertEqual(
                [item.status for item in outcome.evidence.items],
                ["completed", "failed", "not_run"],
            )
            status = json.loads(outcome.artifacts["status"].read_text(encoding="utf-8"))
            self.assertEqual(status["status"], "partial")

    def test_explicit_two_file_join(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "left.csv").write_text("id,value\n1,10\n2,20\n", encoding="utf-8")
            (root / "right.csv").write_text("key,label\n1,A\n2,B\n", encoding="utf-8")
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs(["left.csv", "right.csv"])
            left, right = (ref.dataset_id for ref in catalog.refs)
            session.start_run("run-join")
            step = ExecutionStep(
                "join",
                "join",
                (left, right),
                {
                    "left_on": ["id"],
                    "right_on": ["key"],
                    "how": "inner",
                    "validate": "one_to_one",
                },
            )
            outcome = DeterministicExecutor(session).execute([step])
            self.assertEqual(outcome.status, "completed")
            self.assertEqual(outcome.evidence.items[0].facts["output_rows"], 2)

    def test_follow_up_requires_current_evidence_id(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "data.csv").write_text("a\n1\n2\n", encoding="utf-8")
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs(["data.csv"])
            dataset_id = catalog.refs[0].dataset_id
            session.start_run("run-followup")
            outcome = DeterministicExecutor(session).execute(
                [ExecutionStep("profile", "profile", (dataset_id,), {})]
            )
            insufficient = outcome.evidence.answer_follow_up("有多少行？", [])
            answer = outcome.evidence.answer_follow_up("有多少行？", ["ev-profile"])
            self.assertIn("证据不足", insufficient)
            self.assertIn("ev-profile", answer)
            self.assertIn('"row_count": 2', answer)


if __name__ == "__main__":
    unittest.main()
