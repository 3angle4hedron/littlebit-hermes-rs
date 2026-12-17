"""make demo — the refusal half must work with no model, no weights and no network.

The executing half needs a trained arm, so the tests pin the two behaviours a
stranger hits: `--no-execute` prints 3/3 refusals and exits 0 on a clean tree,
and a missing model degrades to a named skip instead of a crash or a hang.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "scripts" / "demo.py"


class TestDemo(unittest.TestCase):
    def test_refusal_half_runs_without_a_model(self) -> None:
        env = {k: v for k, v in __import__("os").environ.items() if "LITTLEBIT" not in k}
        proc = subprocess.run([sys.executable, str(DEMO), "--no-execute"],
                              cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        self.assertIn("3/3 prompts refused and escalated", proc.stdout + proc.stderr)
        self.assertNotIn("what it executes", proc.stdout)

    def test_missing_model_skips_loudly_instead_of_failing(self) -> None:
        proc = subprocess.run([sys.executable, str(DEMO), "--model", str(ROOT / "nope.gguf")],
                              cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        self.assertIn("skipped", proc.stdout)
        self.assertIn("no trained arm", proc.stdout)

    def test_find_demo_model_honours_an_explicit_file(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("demo_mod", DEMO)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "arm.gguf"
            f.write_bytes(b"GGUF")
            self.assertEqual(mod.find_demo_model(str(f)), f)
        self.assertIsNone(mod.find_demo_model(str(Path(td) / "missing.gguf")))


if __name__ == "__main__":
    unittest.main()
