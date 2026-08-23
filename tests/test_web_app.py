from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from data_analysis_agent.paths import sha256_file
from data_analysis_agent.web_app import (
    APIRequestError,
    AgentWebApplication,
    create_server,
)


class _DynamicAdapter:
    def __init__(self) -> None:
        self.plan_payloads = []
        self.explanation_payloads = []

    def generate_plan(self, payload) -> str:
        self.plan_payloads.append(payload.content)
        dataset_id = payload.content["datasets"][0]["dataset_id"]
        return json.dumps(
            {
                "version": "1.0",
                "task_summary": "执行只读数据概览",
                "assumptions": [],
                "questions": [],
                "steps": [
                    {
                        "step_id": "profile",
                        "operation": "profile",
                        "dataset_ids": [dataset_id],
                        "input_step_ids": [],
                        "params": {},
                    }
                ],
            },
            ensure_ascii=False,
        )

    def explain_evidence(self, payload) -> str:
        self.explanation_payloads.append(payload.content)
        evidence_id = payload.content["evidence"][0]["evidence_id"]
        return json.dumps(
            {
                "answer": "这份数据共有 2 行、1 列，可以继续进行后续分析。",
                "evidence_ids": [evidence_id],
            },
            ensure_ascii=False,
        )


class _OverplanningAdapter(_DynamicAdapter):
    def generate_plan(self, payload) -> str:
        self.plan_payloads.append(payload.content)
        dataset_id = payload.content["datasets"][0]["dataset_id"]
        return json.dumps(
            {
                "version": "1.0",
                "task_summary": "概览数据并绘图",
                "assumptions": [],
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
                        "step_id": "extra_chart",
                        "operation": "chart",
                        "dataset_ids": [dataset_id],
                        "input_step_ids": [],
                        "params": {
                            "chart_type": "histogram",
                            "x": "value",
                            "y": None,
                            "title": "额外图表",
                        },
                    },
                ],
            },
            ensure_ascii=False,
        )


class _InvalidExplanationAdapter(_DynamicAdapter):
    def explain_evidence(self, payload) -> str:
        self.explanation_payloads.append(payload.content)
        return '{"answer":"没有有效引用","evidence_ids":[]}'


class _AdapterFactory:
    def __init__(self, adapter_type=_DynamicAdapter) -> None:
        self.adapter_type = adapter_type
        self.adapters: list[_DynamicAdapter] = []

    def __call__(self, _config) -> _DynamicAdapter:
        adapter = self.adapter_type()
        self.adapters.append(adapter)
        return adapter


class WebApplicationTests(unittest.TestCase):
    def _application(
        self,
        root: Path,
        *,
        adapter_type=_DynamicAdapter,
    ) -> tuple[AgentWebApplication, _AdapterFactory, str]:
        secret = "sk-web-test-canary-never-display"
        env_path = root / "web-test.env"
        env_path.write_text(
            "\n".join(
                [
                    f"LLM_API_KEY={secret}",
                    "LLM_BASE_URL=https://example.invalid/v1",
                    "LLM_MODEL=test-model",
                    "LLM_TIMEOUT_SECONDS=10",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        factory = _AdapterFactory(adapter_type)
        return (
            AgentWebApplication(env_path=env_path, adapter_factory=factory),
            factory,
            secret,
        )

    def test_health_and_model_check_hide_secret_and_send_no_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            app, factory, secret = self._application(Path(temp))
            health = app.health()
            self.assertEqual(health["status"], "ready")
            self.assertTrue(health["config"]["api_key_configured"])
            self.assertNotIn(secret, json.dumps(health, ensure_ascii=False))

            result = app.model_check()
            self.assertEqual(result["status"], "connected")
            self.assertEqual(result["validated_plan"]["steps"][0]["operation"], "profile")
            captured = factory.adapters[-1].plan_payloads[0]
            encoded = json.dumps(captured, ensure_ascii=False)
            self.assertNotIn("A,10", encoded)
            self.assertNotIn("B,12", encoded)
            self.assertFalse(result["payload_audit"]["contains_raw_rows"])
            self.assertNotIn(secret, json.dumps(result, ensure_ascii=False))

    def test_safe_plan_executes_without_confirmation_and_follow_up_is_separate(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            before = sha256_file(source)
            app, factory, _secret = self._application(root)

            planned = app.create_plan(
                {
                    "work_dir": str(root),
                    "files": [source.name],
                    "task": "做数据概览",
                }
            )
            self.assertEqual(planned["status"], "planned")
            self.assertFalse(planned["execution_requires_confirmation"])
            self.assertFalse((root / ".data_analysis_agent_runs").exists())
            captured = json.dumps(factory.adapters[-1].plan_payloads[0], ensure_ascii=False)
            self.assertNotIn("\"1\"", captured)
            self.assertNotIn("\"2\"", captured)

            executed = app.execute(
                {
                    "session_token": planned["session_token"],
                    "confirmed": False,
                }
            )
            self.assertEqual(executed["status"], "completed")
            self.assertIn("ev-profile", executed["report"])
            self.assertTrue(executed["direct_answer"]["model_used"])
            self.assertEqual(
                executed["direct_answer"]["answer"],
                "这份数据共有 2 行、1 列，可以继续进行后续分析。",
            )
            self.assertEqual(
                executed["direct_answer"]["evidence_ids"],
                ["ev-profile"],
            )
            direct_text = json.dumps(executed["direct_answer"], ensure_ascii=False)
            self.assertIn("2 行、1 列", direct_text)
            self.assertIn("字段：value", direct_text)
            self.assertEqual(before, sha256_file(source))
            self.assertTrue(Path(executed["run_dir"]).is_dir())

            with self.assertRaises(APIRequestError):
                app.execute(
                    {
                        "session_token": planned["session_token"],
                        "confirmed": True,
                    }
                )

            answer = app.follow_up(
                {
                    "session_token": planned["session_token"],
                    "question": "这张表的概览说明了什么？",
                    "evidence_ids": ["ev-profile"],
                }
            )
            self.assertTrue(answer["model_used"])
            self.assertEqual(answer["evidence_ids"], ["ev-profile"])

    def test_direct_answer_falls_back_to_deterministic_chinese(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            app, _factory, _secret = self._application(
                root,
                adapter_type=_InvalidExplanationAdapter,
            )
            planned = app.create_plan(
                {
                    "work_dir": str(root),
                    "files": [source.name],
                    "task": "数据有几列？",
                }
            )

            executed = app.execute(
                {
                    "session_token": planned["session_token"],
                    "confirmed": False,
                }
            )

            self.assertFalse(executed["direct_answer"]["model_used"])
            self.assertIn("data.csv 共有 2 行、1 列", executed["direct_answer"]["answer"])
            self.assertEqual(
                executed["direct_answer"]["evidence_ids"],
                ["ev-profile"],
            )

    def test_background_only_waits_and_sensitive_text_is_redacted_not_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            app, factory, _secret = self._application(root)

            waiting = app.create_plan(
                {
                    "background": "这是季度复盘背景。",
                    "task": "",
                }
            )
            self.assertEqual(waiting["status"], "needs_task")
            self.assertTrue(waiting["background_received"])
            self.assertEqual(factory.adapters, [])

            planned = app.create_plan(
                {
                    "work_dir": str(root),
                    "files": [source.name],
                    "background": "联系人 alice@example.com，电话 13800138000。",
                    "task": "数据有几列？",
                }
            )
            self.assertEqual(planned["status"], "planned")
            self.assertEqual(planned["privacy"]["redacted_text_fragments"], 2)
            captured = json.dumps(factory.adapters[-1].plan_payloads[0], ensure_ascii=False)
            self.assertNotIn("alice@example.com", captured)
            self.assertNotIn("13800138000", captured)
            self.assertIn("[REDACTED]", captured)

    def test_unsolicited_chart_is_removed_but_explicit_chart_is_kept(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data.csv"
            source.write_text("value\n1\n2\n", encoding="utf-8")
            app, _factory, _secret = self._application(
                root,
                adapter_type=_OverplanningAdapter,
            )
            overview = app.create_plan(
                {
                    "work_dir": str(root),
                    "files": [source.name],
                    "task": "数据有几列？",
                }
            )
            self.assertEqual(
                [step["operation"] for step in overview["plan"]["steps"]],
                ["profile"],
            )
            self.assertEqual(
                overview["plan_adjustments"]["removed_unsolicited_chart_steps"],
                ["extra_chart"],
            )

            explicit = app.create_plan(
                {
                    "work_dir": str(root),
                    "files": [source.name],
                    "task": "请画 value 的直方图。",
                }
            )
            self.assertEqual(
                [step["operation"] for step in explicit["plan"]["steps"]],
                ["profile", "chart"],
            )

    def test_frontend_uses_safe_dom_rendering_and_is_packaged(self) -> None:
        root = Path(__file__).resolve().parents[1]
        script = (root / "src" / "data_analysis_agent" / "web_static" / "app.js").read_text(
            encoding="utf-8"
        )
        html = (root / "src" / "data_analysis_agent" / "web_static" / "index.html").read_text(
            encoding="utf-8"
        )
        styles = (root / "src" / "data_analysis_agent" / "web_static" / "styles.css").read_text(
            encoding="utf-8"
        )
        project = (root / "pyproject.toml").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", script)
        self.assertNotIn("setStage", script)
        self.assertIn('id="direct-answer"', html)
        self.assertIn('id="background"', html)
        self.assertIn("本地数据分析台", html)
        self.assertIn("分析结果", html)
        self.assertIn("对你问题的直接回答", html)
        self.assertIn("查看数据清单、计划和计算依据", html)
        self.assertIn("查看完整 Markdown 报告", html)
        self.assertNotIn('class="report-details" open', html)
        self.assertNotIn("核查工作区", html)
        self.assertNotIn("evidence-rail", html)
        self.assertNotIn(".evidence-rail", styles)
        self.assertIn(".answer-natural", styles)
        self.assertIn("execution_requires_confirmation", script)
        self.assertIn("executeCurrentPlan(false)", script)
        self.assertIn("answer.answer", script)
        self.assertIn("这一步包含危险动作，需要你确认", html)
        self.assertIn("web_static/*.html", project)
        self.assertIn("data-analysis-agent-web", project)


class WebHTTPTests(unittest.TestCase):
    def test_server_is_loopback_only_and_serves_static_health(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            app, _factory, secret = WebApplicationTests()._application(root)
            server = create_server(port=0, application=app)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                host, port = server.server_address[:2]
                self.assertEqual(host, "127.0.0.1")
                with urllib.request.urlopen(f"http://{host}:{port}/", timeout=5) as response:
                    html = response.read().decode("utf-8")
                    self.assertIn("本地数据分析台", html)
                    self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
                with urllib.request.urlopen(
                    f"http://{host}:{port}/api/health", timeout=5
                ) as response:
                    health_text = response.read().decode("utf-8")
                    self.assertNotIn(secret, health_text)
                    self.assertEqual(json.loads(health_text)["status"], "ready")

                request = urllib.request.Request(
                    f"http://{host}:{port}/api/plan",
                    data=b"not-json",
                    headers={"Content-Type": "text/plain"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(raised.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
