"""--fetch downloads the demo arm and refuses a file whose sha256 does not match.

Network-independent: fetch_arm is given a file:// URL of a small local file and
the digest it should expect. The real 378 MiB asset is not touched here.
"""
from __future__ import annotations

import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "scripts" / "demo.py"

spec = importlib.util.spec_from_file_location("littlebit_demo", DEMO)
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)  # type: ignore[union-attr]


class TestDemoFetch(unittest.TestCase):
    def test_correct_digest_lands_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "arm.bin"
            src.write_bytes(b"littlebit demo arm stand-in" * 1024)
            want = hashlib.sha256(src.read_bytes()).hexdigest()
            dest = Path(d) / "models" / "demo" / "arm.gguf"
            got = demo.fetch_arm(dest=dest, url=src.as_uri(), sha=want)
            self.assertEqual(got, dest)
            self.assertEqual(dest.read_bytes(), src.read_bytes())
            self.assertFalse(dest.with_suffix(dest.suffix + ".part").exists())

    def test_wrong_digest_leaves_nothing_behind(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "arm.bin"
            src.write_bytes(b"not the released file")
            dest = Path(d) / "models" / "demo" / "arm.gguf"
            with self.assertRaises(SystemExit) as ctx:
                demo.fetch_arm(dest=dest, url=src.as_uri(), sha="0" * 64)
            self.assertIn("sha256 mismatch", str(ctx.exception))
            self.assertFalse(dest.exists())
            self.assertFalse(dest.with_suffix(dest.suffix + ".part").exists())

    def test_pinned_constants(self) -> None:
        self.assertRegex(demo.ARM_SHA, r"^[0-9a-f]{64}$")
        self.assertEqual(demo.ARM_BYTES, 396704608)
        self.assertTrue(demo.ARM_URL.endswith(demo.ARM_NAME))
        self.assertIn("/v0.1.3/", demo.ARM_URL)


if __name__ == "__main__":
    unittest.main()
