"""Checks the built Windows zip when it exists (CI has no Windows artifact)."""
import hashlib
import os
import re
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "dist", "windows-x86_64")
ZIP = os.path.join(BUILD, "littlebit-hermes-windows-x86_64.zip")
SUMS = os.path.join(BUILD, "SHA256SUMS")


def _model_sha():
    text = open(os.path.join(ROOT, "scripts", "get-model.sh"), encoding="utf-8").read()
    # the script carries hashes for both quantisations; the launcher uses Q4_K_M
    m = re.search(r'Qwen3-0\.6B-Q4_K_M\.gguf"\s*\n\s*SHA="([0-9a-f]{64})"', text)
    return m.group(1)


@unittest.skipUnless(os.path.exists(ZIP), "windows zip not built here")
class WindowsZip(unittest.TestCase):
    def test_contents(self):
        with zipfile.ZipFile(ZIP) as z:
            names = set(z.namelist())
            patched = "ui/index.html" in names
            common = ("llama-server.exe", "start-littlebit.bat", "open-browser.bat",
                      "README.txt")
            if patched:
                # Static LittleBit-patched runtime build + bundled chat page.
                for need in common + ("ui/index.html", "LICENSE-llama.cpp"):
                    self.assertIn(need, names)
                self.assertFalse(any(n.endswith(".dll") for n in names),
                                 "the patched build is static; no DLLs should ship")
                readme = z.read("README.txt").decode("utf-8")
                self.assertIn("LittleBit-patched", readme)
                self.assertIn("ui/index.html", readme)
            else:
                for need in common + ("llama-server-impl.dll", "llama.dll",
                                      "llama-common.dll", "ggml.dll", "ggml-base.dll",
                                      "libomp.dll", "mtmd.dll"):
                    self.assertIn(need, names)
                self.assertTrue(any(n.startswith("ggml-cpu-") and n.endswith(".dll")
                                    for n in names))
            self.assertFalse(any(n.startswith(("llama-bench", "llama-quantize"))
                                 for n in names), "dev tools should not ship")
            for bat in ("start-littlebit.bat", "open-browser.bat"):
                raw = z.read(bat)
                self.assertIn(b"\r\n", raw)
                self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), bat)
            starter = z.read("start-littlebit.bat").decode("utf-8")
            self.assertIn(_model_sha(), starter)
            self.assertIn("huggingface.co/unsloth/Qwen3-0.6B-GGUF", starter)
            self.assertIn("certutil -hashfile", starter)
            self.assertEqual(z.read("llama-server.exe")[:2], b"MZ")
            self.assertGreater(z.getinfo("llama-server.exe").file_size, 1024)
            if patched:
                self.assertIn("--path", starter)
                self.assertIn("ui\\index.html", starter)
            else:
                self.assertEqual(z.read("llama-server-impl.dll")[:2], b"MZ")

    def test_no_python_or_linux_binaries(self):
        with zipfile.ZipFile(ZIP) as z:
            for n in z.namelist():
                self.assertFalse(n.endswith((".py", ".so", ".sh")), n)

    def test_sums(self):
        expected = open(SUMS, encoding="utf-8").read().split()[0]
        got = hashlib.sha256(open(ZIP, "rb").read()).hexdigest()
        self.assertEqual(expected, got)

    def test_upstream_zip_pin_matches_build_script(self):
        script = open(os.path.join(ROOT, "packaging", "windows",
                                   "build-windows-zip.sh"), encoding="utf-8").read()
        self.assertIn("9dbb472a6a47cba710bc8a84df921312720e84d08af870df4398884f3d022aef",
                      script)
        self.assertIn("llama-b12257-bin-win-cpu-x64.zip", script)


if __name__ == "__main__":
    unittest.main()
