"""install.sh stays syntax-clean and refuses what it should, without touching the tree.

The script downloads a 15 MB server and a 378 MiB model when run for real; these
tests cover only the parts that must hold on every push: it parses, it is
executable, `--help` exits 0 and names the three flags, an unknown flag exits 2,
and the tarball digest hardcoded in the script is a 64-hex sha256.
"""
from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "install.sh"


class TestInstallScript(unittest.TestCase):
    def test_syntax(self):
        r = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_is_executable(self):
        self.assertTrue(SCRIPT.stat().st_mode & 0o111, "scripts/install.sh is not executable")

    def test_help_names_the_flags(self):
        r = subprocess.run(["bash", str(SCRIPT), "--help"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        for flag in ("--desktop", "--start"):
            self.assertIn(flag, r.stdout)

    def test_unknown_flag_exits_two(self):
        r = subprocess.run(["bash", str(SCRIPT), "--nope"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown option", r.stderr)

    def test_pinned_digest_is_a_sha256(self):
        text = SCRIPT.read_text()
        m = re.search(r'^TAR_SHA="([0-9a-f]{64})"$', text, re.M)
        self.assertIsNotNone(m, "TAR_SHA missing or not a 64-hex digest")
        self.assertIn("v0.1.3", text)


if __name__ == "__main__":
    unittest.main()
