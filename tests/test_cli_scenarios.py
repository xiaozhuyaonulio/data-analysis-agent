from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from data_analysis_agent.approval import ApprovalPolicy
from data_analysis_agent.cli import CLIApplication
from data_analysis_agent.errors import LLMServiceError
from data_analysis_agent.llm_adapter import CapturingLLMAdapter
from data_analysis_agent.paths import sha256_file


def profile_plan(dataset_id: str, *, questions: list[str] | None = None) -> str:
    return json.dumps(
        {
            "version": "1.0",
            "task_summary": "数据概览",
            "assumptions": [],
            "questions": questions or [],
            "steps": [] if questions else [{
                "step_id": "profile",
                "operation": "profile",
                "dataset_ids": [dataset_id],
                "input_step_ids": [],
                "params": {},
            }],
        },
        ensure_ascii=False,
    )


class _SequenceAdapter:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.plan_payloads = []
        self.explanation_payloads = []

    def generate_plan(self, payload):
        self.plan_payloads.append(payload.content)
        return self.responses.pop(0)

    def explain_evidence(self, payload):
        self.explanation_payloads.append(payload.content)
        evidence_id = payload.content["evidence"][0]["evidence_id"]
        return json.dumps({
            "answer": "该表共有两行。",
            "evidence_ids": [evidence_id],
        }, ensure_ascii=False)


class _FailingAdapter:
    def generate_plan(self, payload):
        raise LLMServiceError("模拟网络失败。")


class CLIScenarioTests(unittest.TestCase):
    def _dataset_id(self, root: Path, source: Path) -> str:
        from data_analysis_agent.catalog import CatalogBuilder
        from data_analysis_agent.paths import PathGuard

        return CatalogBuilder(PathGuard(root)).build([source.name]).refs[0].dataset_id

    def test_end_to_end_cli_and_same_session_follow_up(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            dataset_id = self._dataset_id(root, source)
            adapter = _SequenceAdapter([profile_plan(dataset_id)])
            answers = iter([
                str(root),
                "data.csv",
                "做数据概览",
                "确认",
                "这张表有多少行？ ev-profile",
                "",
            ])
            output: list[str] = []
            result = CLIApplication(
                adapter=adapter,
                input_func=lambda _: next(answers),
                output_func=output.append,
            ).run()
            self.assertEqual(result.status, "completed")
            self.assertIsNotNone(result.artifacts)
            self.assertTrue(result.artifacts["report"].exists())
            rendered = "\n".join(output)
            self.assertIn("模型解释", rendered)
            self.assertIn("ev-profile", rendered)
            self.assertEqual(len(adapter.explanation_payloads), 1)

    def test_clarification_replans_before_any_tool(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            dataset_id = self._dataset_id(root, source)
            adapter = _SequenceAdapter([
                profile_plan(dataset_id, questions=["请确认统计范围。"]),
                profile_plan(dataset_id),
            ])
            answers = iter([
                str(root),
                "data.csv",
                "概览",
                "统计全部行",
                "确认",
                "",
            ])
            result = CLIApplication(
                adapter=adapter,
                input_func=lambda _: next(answers),
                output_func=lambda _: None,
            ).run()
            self.assertEqual(result.status, "completed")
            self.assertEqual(len(adapter.plan_payloads), 2)

    def test_user_cancellation_marks_all_steps_not_run(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            before = sha256_file(source)
            dataset_id = self._dataset_id(root, source)
            adapter = CapturingLLMAdapter(plan_response=profile_plan(dataset_id))
            answers = iter([str(root), "data.csv", "概览", "取消"])
            result = CLIApplication(
                adapter=adapter,
                input_func=lambda _: next(answers),
                output_func=lambda _: None,
            ).run()
            self.assertEqual(result.status, "cancelled")
            self.assertEqual(before, sha256_file(source))
            status = json.loads(result.artifacts["status"].read_text(encoding="utf-8"))
            self.assertEqual(status["not_run_steps"], ["profile"])
            self.assertFalse((result.run_dir / "tables").exists())

    def test_api_failure_is_recorded_without_fake_completion(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            before = sha256_file(source)
            answers = iter([str(root), "data.csv", "概览"])
            result = CLIApplication(
                adapter=_FailingAdapter(),
                input_func=lambda _: next(answers),
                output_func=lambda _: None,
            ).run()
            self.assertEqual(result.status, "failed")
            self.assertEqual(before, sha256_file(source))
            status = json.loads(result.artifacts["status"].read_text(encoding="utf-8"))
            self.assertEqual(status["status"], "failed")
            self.assertEqual(status["completed_steps"], [])

    def test_invalid_model_response_is_recorded_without_tool_calls(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            adapter = CapturingLLMAdapter(plan_response="not valid json")
            answers = iter([str(root), "data.csv", "概览"])
            result = CLIApplication(
                adapter=adapter,
                input_func=lambda _: next(answers),
                output_func=lambda _: None,
            ).run()
            self.assertEqual(result.status, "failed")
            self.assertEqual(adapter.call_count, 1)
            self.assertFalse((result.run_dir / "tables").exists())
            status = json.loads(result.artifacts["status"].read_text(encoding="utf-8"))
            self.assertEqual(status["completed_steps"], [])

    def test_unapproved_delete_overwrite_and_system_change_are_denied(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "keep.txt"
            target.write_text("keep", encoding="utf-8")
            policy = ApprovalPolicy()
            decisions = [
                policy.decide("delete_output"),
                policy.decide("overwrite_output"),
                policy.decide("modify_system_config"),
                policy.decide("execute_generated_code", explicit_approval=True),
            ]
            self.assertTrue(all(not decision.allowed for decision in decisions))
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")
            self.assertTrue(all("action" in item.audit_dict() for item in decisions))


if __name__ == "__main__":
    unittest.main()
