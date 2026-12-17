"""The fold word count must not depend on where the horizontal rule sits.

Reported as 353 words one round after the page had been *re-cut* rather than
shortened: the 67-word limits paragraph was pushed below the `---`, which put it
outside the measured region while leaving the page a visitor reads unchanged. The
number moved; the fold did not.

`scripts/fold_wordcount.py` measures two definitions — above the first `---`, and
above the first `## ` heading. When they agree, the boundary sits at the end of
the fold's content and the count is stable. When they disagree, the rule is
inside the content and the number can be changed by moving one line.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location("fold_wordcount", ROOT / "scripts" / "fold_wordcount.py")
fold = importlib.util.module_from_spec(_spec)
sys.modules["fold_wordcount"] = fold
_spec.loader.exec_module(fold)

README = ROOT / "README.md"

# Ceiling for the above-the-fold count. Raise it deliberately when a claim is
# added, never to absorb a cut that only moved the boundary.
FOLD_BUDGET = 370


class TestFoldMeasurementIsStable(unittest.TestCase):
    def setUp(self):
        self.r = fold.measure(README)

    def test_boundary_sits_at_the_end_of_the_fold_content(self):
        self.assertTrue(
            self.r["agree"],
            f"the '---' on line {self.r['hr_line']} sits {self.r['delta']:+d} words before the first "
            f"section heading on line {self.r['first_h2_line']}; the fold count is boundary-dependent "
            f"({self.r['before_hr']} by '---' vs {self.r['before_h2']} by '## '). "
            "Move '---' to the end of the fold's content.",
        )

    def test_fold_is_within_budget(self):
        self.assertLessEqual(
            self.r["before_hr"], FOLD_BUDGET,
            f"fold is {self.r['before_hr']} words, budget {FOLD_BUDGET}. Cutting a claim is the "
            "fix; moving the '---' past a paragraph is not, and the test above will catch that.",
        )

    def test_counter_does_not_read_as_zero(self):
        self.assertGreater(self.r["before_hr"], 100, "measurement found no content above the fold")


class TestTheToolMeasuresTheFileItNames(unittest.TestCase):
    """The number is only useful if the output names the file it came from.

    A positional path used to be rejected by argparse, so `tool somefile || tool`
    fell through to the default and printed a plausible count for the wrong file.
    The invocation now works, and the printed path is pinned to the file measured.
    """

    def _run(self, *argv):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "fold_wordcount.py"), *argv],
            capture_output=True, text=True, timeout=60,
        )

    def test_positional_path_is_measured_and_named(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "OTHER.md"
            # "T" is the title's single word, then 40 "alpha"
            p.write_text("# T\n\n" + ("alpha " * 40) + "\n\n---\n\n## S\n\nbody\n")
            out = self._run(str(p))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(str(p), out.stdout, "output must name the file it measured")
        self.assertIn("41 words", out.stdout)

    def test_readme_flag_still_works(self):
        out = self._run("--readme", str(README))
        self.assertIn(str(README), out.stdout)

    def test_missing_path_fails_loudly_instead_of_falling_back(self):
        out = self._run("/nonexistent/definitely-not-a-readme.md")
        self.assertEqual(out.returncode, 2)
        self.assertIn("no such file", out.stderr)
        self.assertNotIn("words", out.stdout, "a missing path must not print a count")


class TestTheToolDetectsTheOriginalBug(unittest.TestCase):
    """Regression: the tool must call out the exact re-cut that produced '353'."""

    def test_flags_a_rule_placed_inside_the_content(self):
        import tempfile
        md = (
            "# Title\n\n" + ("word " * 100) + "\n\n---\n\n"
            + "A paragraph that belongs above the fold. " * 20 + "\n\n## First Section\n"
        )
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "README.md"
            p.write_text(md)
            r = fold.measure(p)
        self.assertFalse(r["agree"], "a rule inside the content must be reported as divergent")
        self.assertGreater(r["delta"], fold.TOLERANCE)

    def test_agrees_when_the_rule_sits_at_the_section_boundary(self):
        import tempfile
        md = "# Title\n\n" + ("word " * 50) + "\n\n---\n\n## First Section\n\nbody\n"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "README.md"
            p.write_text(md)
            r = fold.measure(p)
        self.assertTrue(r["agree"])
        self.assertEqual(r["delta"], 0)


if __name__ == "__main__":
    unittest.main()
