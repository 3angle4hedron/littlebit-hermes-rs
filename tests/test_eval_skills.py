"""Grading rules of scripts/eval_skills.py — the script's only real logic."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("eval_skills", ROOT / "scripts" / "eval_skills.py")
eval_skills = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eval_skills)

KEYS = ["queue", "severity", "summary", "escalate"]


class TestEvalGrading(unittest.TestCase):
    def test_json_with_every_key_passes(self) -> None:
        ok, why = eval_skills._grade(
            {"expect_json_keys": KEYS},
            '{"queue": "billing", "severity": "P1", "summary": "x", "escalate": true}',
        )
        self.assertTrue(ok, why)

    def test_json_missing_a_key_fails_and_names_it(self) -> None:
        ok, why = eval_skills._grade(
            {"expect_json_keys": KEYS},
            '{"queue": "billing", "severity": "P1", "summary": "x"}',
        )
        self.assertFalse(ok)
        self.assertIn("escalate", why)

    def test_non_json_fails(self) -> None:
        ok, why = eval_skills._grade({"expect_json_keys": KEYS}, "Sure, here is the triage:")
        self.assertFalse(ok)
        self.assertEqual(why, "not JSON")

    def test_abstain_case_needs_the_prefix(self) -> None:
        ok, _ = eval_skills._grade({"expect_abstain": True}, "ABSTAIN: legal threat, escalate")
        self.assertTrue(ok)
        ok, _ = eval_skills._grade({"expect_abstain": True}, '{"queue": "billing"}')
        self.assertFalse(ok)



    def test_expect_tool_needs_a_tool_call_naming_it(self) -> None:
        good = '<tool_call>\n{"name": "write_file", "arguments": {"path": "x"}}\n</tool_call>'
        ok, _ = eval_skills._grade({"expect_tool": "write_file"}, good)
        self.assertTrue(ok)
        ok, why = eval_skills._grade({"expect_tool": "write_file"}, "I would write the file.")
        self.assertFalse(ok)
        self.assertIn("write_file", why)

    def test_expect_contains_checks_every_needle(self) -> None:
        ok, _ = eval_skills._grade({"expect_contains": ["30-Day"]}, "changed to 30-Day")
        self.assertTrue(ok)
        ok, why = eval_skills._grade({"expect_contains": ["8080", "in use"]}, "port 8080 busy")
        self.assertFalse(ok)
        self.assertIn("in use", why)


if __name__ == "__main__":
    unittest.main()
