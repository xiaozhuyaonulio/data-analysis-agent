from __future__ import annotations

import ast
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from data_analysis_agent.domain import ExecutionStep
from data_analysis_agent.errors import InputChanged, PathViolation, RunDirectoryError
from data_analysis_agent.executor import DeterministicExecutor
from data_analysis_agent.paths import PathGuard, sha256_file
from data_analysis_agent.plan_validator import PlanValidator
from data_analysis_agent.session import AnalysisSession


ROOT = Path(__file__).resolve().parents[1]


class SecurityRegressionTests(unittest.TestCase):
    def _create_junction(self, link: Path, target: Path) -> bool:
        completed = subprocess.run(
            ["cmd.exe", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            check=False,
        )
        return completed.returncode == 0 and link.exists()

    def test_windows_junction_input_is_rejected_without_touching_target(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows junction 专项测试")
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            work = base / "work"
            outside = base / "outside"
            work.mkdir()
            outside.mkdir()
            target = outside / "private.csv"
            target.write_text("secret\nkeep\n", encoding="utf-8")
            before = sha256_file(target)
            junction = work / "linked"
            if not self._create_junction(junction, outside):
                self.skipTest("当前环境无法创建 Windows junction")
            try:
                with self.assertRaises(PathViolation):
                    PathGuard(work).select_input(junction / "private.csv")
                self.assertEqual(before, sha256_file(target))
            finally:
                os.rmdir(junction)

    def test_replaced_run_directory_junction_cannot_redirect_write(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows junction 专项测试")
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            work = base / "work"
            outside = base / "outside"
            work.mkdir()
            outside.mkdir()
            guard = PathGuard(work)
            run_dir = guard.create_run_directory("race-run")
            saved = run_dir.with_name("race-run-saved")
            run_dir.rename(saved)
            if not self._create_junction(run_dir, outside):
                saved.rename(run_dir)
                self.skipTest("当前环境无法创建 Windows junction")
            try:
                with self.assertRaises(PathViolation):
                    guard.write_new_text(run_dir, "escaped.txt", "blocked")
                self.assertFalse((outside / "escaped.txt").exists())
            finally:
                os.rmdir(run_dir)
                saved.rename(run_dir)

    def test_changed_source_between_validation_and_execution_invalidates_plan(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs([source.name])
            dataset_id = catalog.refs[0].dataset_id
            raw = json.dumps({
                "version": "1.0",
                "task_summary": "概览",
                "assumptions": [],
                "questions": [],
                "steps": [{
                    "step_id": "profile",
                    "operation": "profile",
                    "dataset_ids": [dataset_id],
                    "input_step_ids": [],
                    "params": {},
                }],
            })
            PlanValidator(catalog).parse(raw)
            source.write_text("value\n999\n", encoding="utf-8")
            with self.assertRaises(InputChanged):
                session.start_run()
            self.assertFalse((root / ".data_analysis_agent_runs").exists())

    def test_source_change_during_execution_writes_failed_not_stale_completed_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs([source.name])
            dataset_id = catalog.refs[0].dataset_id
            session.start_run("change-during-run")
            original_assert = session.assert_current
            calls = 0

            def change_before_second_check():
                nonlocal calls
                calls += 1
                if calls == 2:
                    source.write_text("value\n999\n", encoding="utf-8")
                return original_assert()

            with patch.object(session, "assert_current", side_effect=change_before_second_check):
                outcome = DeterministicExecutor(session).execute([
                    ExecutionStep("profile", "profile", (dataset_id,), {})
                ])
            self.assertEqual(outcome.status, "failed")
            self.assertEqual(outcome.evidence.items[0].status, "failed")
            status = json.loads(outcome.artifacts["status"].read_text(encoding="utf-8"))
            self.assertFalse(status["input_identity_verified_at_finalize"])
            report = outcome.artifacts["report"].read_text(encoding="utf-8")
            self.assertIn("输入身份失效", report)
            self.assertNotIn("已计算事实与结论\n\n- **ev-profile**", report)

    def test_formula_like_cells_are_escaped_in_csv_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "formula.csv"
            source.write_text(
                'name,value\n"=2+3",1\n"@SUM(1,2)",2\nsafe,3\n',
                encoding="utf-8",
            )
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs([source.name])
            dataset_id = catalog.refs[0].dataset_id
            session.start_run("formula-output")
            outcome = DeterministicExecutor(session).execute([
                ExecutionStep(
                    "filter",
                    "filter",
                    (dataset_id,),
                    {"column": "value", "operator": "ge", "value": 1},
                )
            ])
            artifact = (outcome.run_dir / "tables" / "filter.csv").read_text(
                encoding="utf-8-sig"
            )
            self.assertIn("'=2+3", artifact)
            self.assertIn("'@SUM", artifact)

    def test_injected_table_write_failure_is_failed_and_source_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            before = sha256_file(source)
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs([source.name])
            dataset_id = catalog.refs[0].dataset_id
            session.start_run("write-failure")
            original = session.guard.write_new_bytes

            def fail_table_once(run_dir, relative_path, data):
                if str(relative_path).replace("\\", "/").startswith("tables/"):
                    raise RunDirectoryError("注入的表格写入失败。")
                return original(run_dir, relative_path, data)

            with patch.object(session.guard, "write_new_bytes", side_effect=fail_table_once):
                outcome = DeterministicExecutor(session).execute([
                    ExecutionStep("profile", "profile", (dataset_id,), {})
                ])
            self.assertEqual(outcome.status, "failed")
            self.assertEqual(before, sha256_file(source))
            self.assertEqual(outcome.evidence.items[0].error_code, "run_directory_error")

    def test_production_source_has_no_eval_exec_or_subprocess_import(self) -> None:
        violations = []
        for source_path in (ROOT / "src").rglob("*.py"):
            tree = ast.parse(source_path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = (
                        [alias.name for alias in node.names]
                        if isinstance(node, ast.Import)
                        else [node.module or ""]
                    )
                    if any(name == "subprocess" or name.startswith("subprocess.") for name in names):
                        violations.append(f"{source_path}: subprocess import")
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in {"eval", "exec"}:
                        violations.append(f"{source_path}: {node.func.id} call")
        self.assertEqual(violations, [])

    def test_secret_values_do_not_enter_report_manifest_evidence_or_audit(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            canary = "sk-local-canary-123456789"
            email = "private.person@example.com"
            source = root / "sensitive.csv"
            source.write_text(
                f"name,email,score\n{canary},{email},10\n",
                encoding="utf-8",
            )
            session = AnalysisSession.for_work_dir(root)
            catalog = session.bind_inputs([source.name])
            dataset_id = catalog.refs[0].dataset_id
            session.start_run("secret-scan")
            outcome = DeterministicExecutor(session).execute([
                ExecutionStep("profile", "profile", (dataset_id,), {})
            ])
            for artifact in outcome.run_dir.iterdir():
                if artifact.suffix in {".json", ".jsonl", ".md"}:
                    text = artifact.read_text(encoding="utf-8")
                    self.assertNotIn(canary, text, artifact.name)
                    self.assertNotIn(email, text, artifact.name)


if __name__ == "__main__":
    unittest.main()
