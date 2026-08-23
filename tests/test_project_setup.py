from __future__ import annotations

import os
import unittest
from pathlib import Path

from data_analysis_agent import __version__


ROOT = Path(__file__).resolve().parents[1]


class ProjectSetupTests(unittest.TestCase):
    def test_package_imports(self) -> None:
        self.assertEqual(__version__, "0.1.0")

    def test_secret_and_data_patterns_are_ignored(self) -> None:
        ignore_text = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for required in (".env", "*.csv", "*.xlsx", ".data_analysis_agent_runs/"):
            self.assertIn(required, ignore_text)

    def test_example_env_contains_no_real_secret(self) -> None:
        env_text = (ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("LLM_API_KEY=", env_text)
        key_line = next(
            line for line in env_text.splitlines() if line.startswith("LLM_API_KEY=")
        )
        self.assertEqual(key_line, "LLM_API_KEY=")
        self.assertNotIn("sk-", env_text)
        self.assertNotIn("ark-", env_text)
        real_secret = os.environ.get("LLM_API_KEY")
        if real_secret:
            self.assertNotIn(real_secret, env_text)


if __name__ == "__main__":
    unittest.main()
