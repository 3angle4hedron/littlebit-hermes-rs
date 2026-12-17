"""docs/LICENSE-MAP.md quotes four measured numbers; they drifted once.

`littlebit3/` grew from 51 to 52 `def`/`class` names and its shared 40-character
lines moved from 7 of 799 to 6 of 800 while the doc still printed the old pair.
The numbers need the `upstream/` checkouts (gitignored, not part of a clone), so
these tests skip loudly when they are absent and fail on this box when the doc
stops matching the tree. Re-run the snippet in LICENSE-MAP.md to re-measure.
"""
from __future__ import annotations

import hashlib
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "upstream"
SAMSUNG_TREES = [UPSTREAM / "SamsungLabs-LittleBit", UPSTREAM / "SamsungLabs-NanoQuant"]
GRITHAT = UPSTREAM / "GritHat-littlebit-runtime"
DOC = (ROOT / "docs" / "LICENSE-MAP.md").read_text(encoding="utf-8")


def _have_samsung() -> bool:
    return all(p.is_dir() for p in SAMSUNG_TREES)


def _syms(paths) -> set[str]:
    out: set[str] = set()
    for p in paths:
        for line in p.read_text(errors="ignore").splitlines():
            s = line.strip()
            if s.startswith(("class ", "def ")):
                out.add(s.split()[1].split("(")[0].split(":")[0])
    return out


def _long_lines(paths) -> set[str]:
    out: set[str] = set()
    for p in paths:
        for line in p.read_text(errors="ignore").splitlines():
            s = line.strip()
            if len(s) >= 40:
                out.add(s)
    return out


@unittest.skipUnless(_have_samsung(), "upstream/ SamsungLabs checkouts absent — cannot re-measure")
class TestSamsungOverlapNumbers(unittest.TestCase):
    def test_symbol_counts_in_the_doc_match_the_tree(self):
        up = _syms([*SAMSUNG_TREES[0].rglob("*.py"), *SAMSUNG_TREES[1].rglob("*.py")])
        ours = _syms((ROOT / "littlebit3").glob("*.py"))
        shared = up & ours
        self.assertIn(f"{len(up)} SamsungLabs names against {len(ours)} here", DOC,
                      f"doc no longer says {len(up)} against {len(ours)}")
        self.assertIn(f"| Shared `class`/`def` names | {len(shared)} —", DOC,
                      f"doc no longer says {len(shared)} shared names: {sorted(shared)}")

    def test_shared_long_line_count_matches_the_tree(self):
        up = _long_lines([*SAMSUNG_TREES[0].rglob("*.py"), *SAMSUNG_TREES[1].rglob("*.py")])
        ours = _long_lines((ROOT / "littlebit3").glob("*.py"))
        shared = up & ours
        self.assertIn(f"{len(shared)} of {len(ours)} unique stripped lines", DOC,
                      f"doc no longer says {len(shared)} of {len(ours)}")


@unittest.skipUnless(GRITHAT.is_dir() and (ROOT / ".git").exists(),
                     "needs the GritHat checkout and a git tree — cannot re-measure")
class TestRuntimeForkNumbers(unittest.TestCase):
    def test_identical_and_modified_file_counts(self):
        tracked = subprocess.check_output(
            ["git", "ls-files", "runtime"], cwd=ROOT, text=True
        ).split()
        same, diff = 0, []
        for t in tracked:
            rel = Path(t).relative_to("runtime")
            theirs = GRITHAT / rel
            if not theirs.is_file():
                self.fail(f"{t} is not in the upstream checkout")
            mine = hashlib.sha256((ROOT / t).read_bytes()).hexdigest()
            theirs_h = hashlib.sha256(theirs.read_bytes()).hexdigest()
            if mine == theirs_h:
                same += 1
            else:
                diff.append(str(rel))
        self.assertIn(f"`runtime/` — {len(tracked)} tracked files", DOC)
        self.assertIn(f"**{same} byte-identical**, {len(diff)} modified", DOC,
                      f"measured {same} identical, {len(diff)} modified: {sorted(diff)}")
        for rel in diff:
            self.assertIn(rel, DOC, f"modified file {rel} is not named in LICENSE-MAP.md")


if __name__ == "__main__":
    unittest.main()
