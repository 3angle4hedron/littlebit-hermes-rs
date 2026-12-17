"""LITTLEBIT_MODELS_DIR points the console, preflight and start check at outside storage."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestModelsDirEnv(unittest.TestCase):
    def _env(self, **updates: str) -> dict[str, str]:
        env = dict(os.environ)
        for var in ("LITTLEBIT_MODEL", "LITTLEBIT_MODEL_DIR", "LITTLEBIT_BIN",
                    "LITTLEBIT_MODELS_DIR", "LITTLEBIT_PYTHON"):
            env.pop(var, None)
        env.update(updates)
        return env

    def test_doctor_reads_models_from_littlebit_models_dir(self):
        with tempfile.TemporaryDirectory() as d:
            models = Path(d)
            (models / "tiny.gguf").write_bytes(b"GGUF")
            out = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "doctor.py")],
                env=self._env(LITTLEBIT_MODELS_DIR=str(models)),
                capture_output=True, text=True, timeout=90,
            )
        self.assertIn("tiny.gguf", out.stdout)
        self.assertNotIn("no .gguf under models/", out.stdout)

    def test_start_check_finds_a_model_in_littlebit_models_dir(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            models = tmp / "weights"
            models.mkdir()
            (models / "tiny.gguf").write_bytes(b"GGUF")
            binary = tmp / "llama-server"
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o755)
            out = subprocess.run(
                ["bash", str(ROOT / "start.sh"), "--check"],
                env=self._env(
                    LITTLEBIT_MODELS_DIR=str(models),
                    LITTLEBIT_BIN=str(binary),
                    LITTLEBIT_PYTHON=sys.executable,
                ),
                capture_output=True, text=True, timeout=60,
            )
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("tiny.gguf", out.stdout)

    def test_catalog_scan_reads_littlebit_models_dir(self):
        with tempfile.TemporaryDirectory() as d:
            models = Path(d)
            (models / "tiny.gguf").write_bytes(b"GGUF")
            code = (
                "import json, sys; sys.path[:0] = [%r, %r]; "
                "from hub import catalog; print(json.dumps(catalog.scan_local_models()))"
                % (str(ROOT), str(ROOT / "hub"))
            )
            out = subprocess.run(
                [sys.executable, "-c", code],
                env=self._env(LITTLEBIT_MODELS_DIR=str(models)),
                capture_output=True, text=True, timeout=60,
            )
        self.assertEqual(out.returncode, 0, out.stderr)
        names = [m["filename"] for m in json.loads(out.stdout)]
        self.assertIn("tiny.gguf", names)

    def test_models_dir_parent_with_a_models_child_is_resolved(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            models = root / "models"
            models.mkdir()
            (models / "nested.gguf").write_bytes(b"GGUF")
            out = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "doctor.py")],
                env=self._env(LITTLEBIT_MODELS_DIR=str(root)),
                capture_output=True, text=True, timeout=90,
            )
        self.assertIn("nested.gguf", out.stdout)


if __name__ == "__main__":
    unittest.main()
