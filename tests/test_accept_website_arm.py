"""The acceptance gate a trained website-builder arm has to clear.

Measured before training, so the verdict on the LoRA is a number: 16 markers, a
closing </html>, and a page inside the 5,500-char ceiling the 2,560-token window
was sized for. The deterministic generator's held-out pages are the ceiling.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "hub"), str(ROOT / "littlebit3")):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


accept = _load("accept_website_arm", "scripts/accept_website_arm.py")
gen = _load("make_website_builder_pack", "scripts/make_website_builder_pack.py")
checker = _load("check_site_markers_test_copy", "scripts/check_site_markers.py")


class TestAcceptanceGate(unittest.TestCase):
    def _briefs(self):
        return json.loads((ROOT / "scripts" / "heldout_website_briefs.json").read_text(encoding="utf-8"))

    def test_the_deterministic_generator_clears_its_own_bar_on_the_heldout_briefs(self):
        # The ceiling on the held-out set is known before any LoRA sees it.
        for brief in self._briefs():
            html = gen.render(brief)
            v = accept.verdict(html)
            with self.subTest(brief=brief.get("slug")):
                self.assertTrue(v["ok"], v["reasons"])
                self.assertEqual(v["score"], 16)
                self.assertTrue(v["closed"])
                self.assertLessEqual(v["chars"], accept.CEILING_CHARS_DEFAULT)

    def test_a_page_that_never_closes_fails(self):
        html = gen.render(self._briefs()[0])[:4000]
        v = accept.verdict(html)
        self.assertFalse(v["ok"])
        self.assertIn("no closing </html>", v["reasons"])

    def test_a_page_over_the_ceiling_fails_even_at_16_of_16(self):
        html = gen.render(self._briefs()[0])
        padded = html.replace("</body>", "<!--" + ("x" * 600) + "--></body>")
        v = accept.verdict(padded)
        self.assertEqual(v["score"], 16)
        self.assertFalse(v["ok"])
        self.assertTrue(any("chars" in r for r in v["reasons"]))

    def test_the_marker_floor_is_the_default_14_and_is_configurable(self):
        html = gen.render(self._briefs()[0]).replace("<svg", "<canvas").replace("</svg>", "</canvas>")
        n = checker.score(html)["score"]
        self.assertLess(n, 16)
        self.assertEqual(accept.verdict(html, min_markers=14)["ok"], n >= 14)
        self.assertFalse(accept.verdict(html, min_markers=16)["ok"])
        self.assertFalse(accept.verdict(html, min_markers=n + 1)["ok"])

    def test_empty_input_scores_zero_and_fails(self):
        v = accept.verdict("")
        self.assertEqual(v["score"], 0)
        self.assertFalse(v["ok"])
        self.assertFalse(v["closed"])

    def test_cli_exit_codes(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            good = Path(td) / "good.html"
            bad = Path(td) / "bad.html"
            good.write_text(gen.render(self._briefs()[0]), encoding="utf-8")
            bad.write_text("<html>no", encoding="utf-8")
            self.assertEqual(accept.main([str(good)]), 0)
            self.assertEqual(accept.main([str(bad)]), 1)
            self.assertEqual(accept.main([str(Path(td) / "missing.html")]), 2)


if __name__ == "__main__":
    unittest.main()
