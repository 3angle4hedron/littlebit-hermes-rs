"""Docs stay true to the tree they describe.

Two failure modes this locks down, both seen in this repo:

- a relative link in a doc whose target was renamed or moved (markdown renders it
  as dead text, nothing fails);
- a constant quoted in prose — a gate reason string, a port, the fold ceiling —
  that the code no longer uses, so the doc describes a program that does not exist.

Both checks run on a naked clone: no database, no network, no third-party packages.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "SECURITY.md"]
DOCS += sorted((ROOT / "docs").glob("*.md"))

LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
SKIP_PREFIX = ("http://", "https://", "mailto:", "#")


class TestDocsConsistency(unittest.TestCase):
    def test_relative_links_in_project_docs_resolve(self) -> None:
        broken: list[str] = []
        checked = 0
        for doc in DOCS:
            text = doc.read_text(encoding="utf-8")
            with_link = re.sub(r"```.*?```", "", text, flags=re.S)  # ignore code blocks
            for target in LINK.findall(with_link):
                if target.startswith(SKIP_PREFIX):
                    continue
                path_part = target.split("#", 1)[0]
                if not path_part:
                    continue
                checked += 1
                if not (doc.parent / path_part).resolve().exists():
                    broken.append(f"{doc.relative_to(ROOT)} -> {target}")
        self.assertGreaterEqual(checked, 5, "link scan found almost nothing to check")
        self.assertEqual(broken, [], f"broken relative links: {broken}")

    def test_every_gate_reason_string_in_the_architecture_doc_exists_in_the_router(self) -> None:
        router = (ROOT / "reflex" / "router.py").read_text(encoding="utf-8")
        arch = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
        reasons = [
            "muscle_memory_untrained",
            "invalid_tool_schema",
            "blocked_destructive_action",
            "lsp_verification_failed",
            "degenerate_output",
            "model_self_abstained",
        ]
        for reason in reasons:
            self.assertIn(reason, router, f"{reason} is gone from reflex/router.py")
            self.assertIn(reason, arch, f"{reason} is documented but no longer quoted")

    def test_documented_ports_match_the_code(self) -> None:
        web = (ROOT / "hub" / "web_server.py").read_text(encoding="utf-8")
        mgr = (ROOT / "hub" / "runtime_mgr.py").read_text(encoding="utf-8")
        self.assertIn("11437", web, "console port 11437 is documented but not the default")
        self.assertIn("11435", mgr, "API port 11435 is documented but not the default")
        for doc in DOCS:
            for port in ("11437", "11435"):
                if port in doc.read_text(encoding="utf-8"):
                    self.assertTrue(port in web or port in mgr)

    def test_fold_ceiling_is_the_same_number_in_ci_and_the_doc_that_mentions_it(self) -> None:
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        m = re.search(r"fold_wordcount\.py\s+--max\s+(\d+)", ci)
        self.assertIsNotNone(m, "CI no longer runs the fold counter with an explicit --max")
        ceiling = m.group(1)
        contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
        self.assertIn(f"--max {ceiling}", contributing,
                      "CONTRIBUTING quotes a fold ceiling that CI no longer enforces")


if __name__ == "__main__":
    unittest.main()
