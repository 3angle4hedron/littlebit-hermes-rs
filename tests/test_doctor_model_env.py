"""Doctor accepts the model LITTLEBIT_MODEL points at, not only models/ weights."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestDoctorModelEnv(unittest.TestCase):
    def _doctor(self, env: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "doctor.py")],
            env=env, capture_output=True, text=True, timeout=90,
        )

    def test_valid_littlebit_model_outside_models_is_counted(self):
        with tempfile.TemporaryDirectory() as d:
            model = Path(d) / "tiny.gguf"
            model.write_bytes(b"GGUF")
            env = dict(os.environ, LITTLEBIT_MODEL=str(model))
            out = self._doctor(env)
        self.assertIn("tiny.gguf", out.stdout)
        self.assertNotIn("no .gguf under models/", out.stdout)

    def test_missing_littlebit_model_warns(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, LITTLEBIT_MODEL=str(Path(d) / "missing.gguf"))
            out = self._doctor(env)
        self.assertIn("LITTLEBIT_MODEL", out.stdout)
        self.assertIn("does not exist", out.stdout)


if __name__ == "__main__":
    unittest.main()
