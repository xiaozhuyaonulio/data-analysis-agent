from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_analysis_agent.errors import InputChanged
from data_analysis_agent.session import AnalysisSession


class SessionIsolationTests(unittest.TestCase):
    def test_sessions_do_not_share_catalog_or_run_id(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "first.csv").write_text("value\n1\n", encoding="utf-8")
            (root / "second.csv").write_text("value\n999\n", encoding="utf-8")

            first = AnalysisSession.for_work_dir(root)
            second = AnalysisSession.for_work_dir(root)
            first.bind_inputs(["first.csv"])
            second.bind_inputs(["second.csv"])
            first.start_run()
            second.start_run()

            self.assertNotEqual(first.session_id, second.session_id)
            self.assertNotEqual(first.run_id, second.run_id)
            self.assertNotEqual(
                first.catalog.refs[0].dataset_id,
                second.catalog.refs[0].dataset_id,
            )

    def test_file_change_permanently_invalidates_session(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n", encoding="utf-8")
            session = AnalysisSession.for_work_dir(root)
            session.bind_inputs(["data.csv"])
            source.write_text("value\n2\n", encoding="utf-8")

            with self.assertRaises(InputChanged):
                session.assert_current()
            source.write_text("value\n1\n", encoding="utf-8")
            with self.assertRaises(InputChanged):
                session.assert_current()


if __name__ == "__main__":
    unittest.main()
