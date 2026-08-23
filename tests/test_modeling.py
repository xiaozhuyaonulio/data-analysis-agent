from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from data_analysis_agent.executor import DeterministicExecutor
from data_analysis_agent.paths import sha256_file
from data_analysis_agent.plan_validator import PlanValidator
from data_analysis_agent.session import AnalysisSession


def model_plan(
    dataset_id: str,
    *,
    target: str,
    task_type: str,
    features: list[str],
) -> str:
    return json.dumps({
        "version": "1.0",
        "task_summary": "执行受控基础建模",
        "assumptions": ["缺失目标行不参与建模，特征缺失仅用训练集拟合的管线处理。"],
        "questions": [],
        "steps": [{
            "step_id": "model",
            "operation": "model",
            "dataset_ids": [dataset_id],
            "input_step_ids": [],
            "params": {
                "target": target,
                "task_type": task_type,
                "features": features,
                "validation_fraction": 0.2,
                "random_state": 42,
            },
        }],
    }, ensure_ascii=False)


class ModelingTests(unittest.TestCase):
    def test_classification_has_baseline_split_metrics_and_no_target_leakage(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "classification.csv"
            rows = ["x,category,target"]
            for index in range(100):
                rows.append(f"{index % 10},{'A' if index % 3 else 'B'},{index % 2}")
            source.write_text("\n".join(rows) + "\n", encoding="utf-8")
            before = sha256_file(source)
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs([source.name])
            plan = PlanValidator(catalog).parse(
                model_plan(
                    catalog.refs[0].dataset_id,
                    target="target",
                    task_type="classification",
                    features=["x", "category"],
                )
            )
            session.start_run("classification-run")
            outcome = DeterministicExecutor(session).execute_plan(plan)

            self.assertEqual(outcome.status, "completed")
            self.assertEqual(before, sha256_file(source))
            record = json.loads(
                (outcome.run_dir / "model" / "model_run.json").read_text(encoding="utf-8")
            )
            self.assertTrue(record["target_excluded_from_features"])
            self.assertEqual(record["preprocessing_fit_scope"], "training_only")
            self.assertFalse(record["hyperparameter_search_performed"])
            self.assertEqual(record["train_rows"] + record["validation_rows"], 100)
            self.assertIn("accuracy", record["baseline_metrics"])
            self.assertIn("accuracy", record["model_metrics"])

    def test_regression_is_reproducible_with_fixed_split(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "regression.csv"
            rows = ["x,group,target"]
            for index in range(80):
                rows.append(f"{index},{'even' if index % 2 == 0 else 'odd'},{2 * index + 1}")
            source.write_text("\n".join(rows) + "\n", encoding="utf-8")

            records = []
            for run_name in ("regression-one", "regression-two"):
                session = AnalysisSession.for_work_dir(root)
                catalog = session.bind_inputs([source.name])
                plan = PlanValidator(catalog).parse(
                    model_plan(
                        catalog.refs[0].dataset_id,
                        target="target",
                        task_type="regression",
                        features=["x", "group"],
                    )
                )
                session.start_run(run_name)
                outcome = DeterministicExecutor(session).execute_plan(plan)
                self.assertEqual(outcome.status, "completed")
                records.append(json.loads(
                    (outcome.run_dir / "model" / "model_run.json").read_text(
                        encoding="utf-8"
                    )
                ))
            self.assertEqual(records[0]["model_metrics"], records[1]["model_metrics"])
            self.assertEqual(records[0]["baseline_metrics"], records[1]["baseline_metrics"])

    def test_single_class_is_failed_not_reported_completed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "one_class.csv"
            rows = ["x,target"] + [f"{index},same" for index in range(20)]
            source.write_text("\n".join(rows) + "\n", encoding="utf-8")
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs([source.name])
            plan = PlanValidator(catalog).parse(
                model_plan(
                    catalog.refs[0].dataset_id,
                    target="target",
                    task_type="classification",
                    features=["x"],
                )
            )
            session.start_run("one-class")
            outcome = DeterministicExecutor(session).execute_plan(plan)
            self.assertEqual(outcome.status, "failed")
            self.assertEqual(outcome.evidence.items[0].status, "failed")
            self.assertFalse((outcome.run_dir / "model").exists())


if __name__ == "__main__":
    unittest.main()
