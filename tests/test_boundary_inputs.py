from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from data_analysis_agent.catalog import CatalogBuilder
from data_analysis_agent.domain import ExecutionStep
from data_analysis_agent.errors import UnsupportedInput
from data_analysis_agent.executor import DeterministicExecutor
from data_analysis_agent.paths import PathGuard
from data_analysis_agent.session import AnalysisSession


class BoundaryInputTests(unittest.TestCase):
    def test_empty_and_corrupt_inputs_fail_explicitly(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "empty.csv").write_bytes(b"")
            (root / "corrupt.xlsx").write_bytes(b"not-a-workbook")
            builder = CatalogBuilder(PathGuard(root))
            for name in ("empty.csv", "corrupt.xlsx"):
                with self.subTest(name=name):
                    with self.assertRaises(UnsupportedInput):
                        builder.build([name])

    def test_gb18030_csv_non_ascii_path_and_mixed_types(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "中文 文件.csv"
            source.write_text(
                "类别,混合列,数值\n甲,1,10\n乙,文本,20\n",
                encoding="gb18030",
            )
            catalog = CatalogBuilder(PathGuard(root)).build([source.name])
            self.assertEqual(catalog.refs[0].row_count, 2)
            self.assertEqual(catalog.refs[0].columns[1].dtype, "object")

    def test_csv_and_xlsx_can_join_with_explicit_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "left.csv").write_text("id,value\n1,10\n2,20\n", encoding="utf-8")
            pd.DataFrame({"key": [1, 2], "label": ["A", "B"]}).to_excel(
                root / "right.xlsx",
                index=False,
            )
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs(["left.csv", "right.xlsx"])
            left, right = [ref.dataset_id for ref in catalog.refs]
            session.start_run("csv-xlsx-join")
            outcome = DeterministicExecutor(session).execute([
                ExecutionStep(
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
            ])
            self.assertEqual(outcome.status, "completed")
            self.assertEqual(outcome.evidence.items[0].facts["output_rows"], 2)

    def test_aggregate_without_group_supports_multiple_metrics_same_column(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "data.csv").write_text("value\n1\n2\n3\n", encoding="utf-8")
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs(["data.csv"])
            dataset_id = catalog.refs[0].dataset_id
            session.start_run("global-aggregate")
            outcome = DeterministicExecutor(session).execute([
                ExecutionStep(
                    "aggregate",
                    "aggregate",
                    (dataset_id,),
                    {
                        "group_by": [],
                        "metrics": [
                            {"column": "value", "function": "mean", "alias": "mean_value"},
                            {"column": "value", "function": "max", "alias": "max_value"},
                        ],
                    },
                )
            ])
            self.assertEqual(outcome.status, "completed")
            table = pd.read_csv(outcome.run_dir / "tables" / "aggregate.csv")
            self.assertEqual(float(table.loc[0, "mean_value"]), 2.0)
            self.assertEqual(float(table.loc[0, "max_value"]), 3.0)


if __name__ == "__main__":
    unittest.main()
