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
