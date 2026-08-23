from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AcceptanceManifestTests(unittest.TestCase):
    def test_all_prd_acceptance_cases_have_test_evidence(self) -> None:
        value = json.loads((ROOT / "evals" / "cases.json").read_text(encoding="utf-8"))
        cases = value["acceptance_cases"]
        self.assertEqual(
            {case["id"] for case in cases},
            {f"AC-{index:03d}" for index in range(1, 13)},
        )
        self.assertTrue(all(case["evidence"] for case in cases))
        self.assertTrue(
            all(
                selector.startswith("tests.")
                for case in cases
                for selector in case["evidence"]
            )
        )


if __name__ == "__main__":
    unittest.main()
