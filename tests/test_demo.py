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

class TestDemoRuntimeFetch(unittest.TestCase):
    """`--fetch` also brings the prebuilt llama-server: a clean clone has no dist/."""

    def _tar(self, td: Path) -> tuple[Path, str]:
        import hashlib, io, tarfile

        body = b"#!/bin/sh\necho fake llama-server\n"
        sums = hashlib.sha256(body).hexdigest() + "  llama-server\n"
        tar_path = td / "llama-server-linux-x86_64.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tf:
            for name, data in (("llama-server", body), ("SHA256SUMS", sums.encode())):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mode = 0o755
                tf.addfile(info, io.BytesIO(data))
        sha = hashlib.sha256(tar_path.read_bytes()).hexdigest()
        return tar_path, sha

    def test_fetch_runtime_unpacks_and_verifies(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("demo_mod", DEMO)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            tar_path, sha = self._tar(td)
            out = td / "dist"
            got = mod.fetch_runtime(out, url=tar_path.as_uri(), sha=sha)
            self.assertEqual(got, out / "llama-server")
            self.assertIn(b"fake llama-server", got.read_bytes())
            self.assertTrue((out / "SHA256SUMS").is_file())
            self.assertFalse((out / (mod.RUNTIME_NAME + ".part")).exists())

    def test_fetch_runtime_rejects_a_bad_digest(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("demo_mod", DEMO)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            tar_path, _ = self._tar(td)
            with self.assertRaises(SystemExit):
                mod.fetch_runtime(td / "dist", url=tar_path.as_uri(), sha="0" * 64)
            self.assertFalse((td / "dist" / "llama-server").exists())
            self.assertFalse((td / "dist" / "llama-server-linux-x86_64.tar.gz.part").exists())

    def test_pinned_runtime_digest_is_64_hex(self) -> None:
        import importlib.util, re

        spec = importlib.util.spec_from_file_location("demo_mod", DEMO)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertRegex(mod.RUNTIME_SHA, r"^[0-9a-f]{64}$")
        self.assertEqual(mod.RUNTIME_SHA, mod.RUNTIME_SHA.lower())


if __name__ == "__main__":
    unittest.main()
