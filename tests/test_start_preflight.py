"""`./start.sh --check` has to fail when a piece is missing.

The README fold says it "names every missing piece and the fix, exiting
non-zero".  The script printed the report and then exited 0 unconditionally, so
`./start.sh --check || make setup` would have sailed past a missing model and a
missing llama-server.  These two tests hold the exit code to the report's own
words: missing pieces -> exit 1, both present -> exit 0.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_check(tmp: Path) -> subprocess.CompletedProcess:
    script = tmp / "start.sh"
    if not script.exists():
        shutil.copy2(ROOT / "start.sh", script)
    env = dict(os.environ, LITTLEBIT_PYTHON=sys.executable)
    for var in ("LITTLEBIT_MODEL", "LITTLEBIT_MODEL_DIR", "LITTLEBIT_BIN",
                "LITTLEBIT_ROOT", "LITTLEBIT_PYTHON"):
        env.pop(var, None)
    env["LITTLEBIT_PYTHON"] = sys.executable
    return subprocess.run(
        ["bash", str(script), "--check"],
        cwd=tmp, env=env, capture_output=True, text=True, timeout=30,
    )


class TestStartCheckExitCode(unittest.TestCase):
    def test_missing_binary_and_model_exits_non_zero(self):
        with tempfile.TemporaryDirectory() as d:
            r = _run_check(Path(d))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("llama-server MISSING", r.stdout)
            self.assertIn("model       MISSING", r.stdout)

    def test_binary_and_model_present_exits_zero(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            binary = tmp / "dist" / "linux-x86_64" / "llama-server"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o755)
            model = tmp / "models" / "tiny.gguf"
            model.parent.mkdir(parents=True)
            model.write_bytes(b"GGUF")
            r = _run_check(tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("everything needed for a live chat server is present", r.stdout)


if __name__ == "__main__":
    unittest.main()
