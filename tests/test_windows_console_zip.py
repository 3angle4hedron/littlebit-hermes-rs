"""Checks the built Windows console zip when it exists (CI has no Windows artifact).

The console zip is CPython 3.12 embeddable + app/ (hub, reflex, packs, littlebit3)
+ either llama.cpp server build (upstream zip with its DLLs, or the
LittleBit-patched llama-server.exe plus llama/ui/index.html) + start-console.bat. Built by
packaging/windows/build-console-zip.sh; exercised under Wine 12 (docs/WINDOWS.md).
"""
import hashlib
import os
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "dist", "windows-x86_64")
ZIP = os.path.join(BUILD, "littlebit-hermes-console-windows-x86_64.zip")
SUMS = os.path.join(BUILD, "SHA256SUMS.console")

PY_SHA = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
LLAMA_SHA = "9dbb472a6a47cba710bc8a84df921312720e84d08af870df4398884f3d022aef"


@unittest.skipUnless(os.path.exists(ZIP), "windows console zip not built here")
class WindowsConsoleZip(unittest.TestCase):
    def test_contents(self):
        with zipfile.ZipFile(ZIP) as z:
            names = set(z.namelist())
            for need in ("python/python.exe", "python/python312.dll", "python/python312.zip",
                         "python/python312._pth",
                         "app/hub/web_server.py", "app/reflex/__init__.py",
                         "app/littlebit3/trainer.py", "app/littlebit_version.py",
                         "app/packs/builder.py",
                         "app/media/catalog.py", "app/media/entries.json",
                         "llama/llama-server.exe", "llama/start-littlebit.bat",
                         "start-console.bat", "open-console.bat", "README.txt"):
                self.assertIn(need, names)
            # Two server flavours can be bundled: the upstream zip with its DLLs,
            # or the LittleBit-patched exe with the chat page it serves via --path.
            if "llama/llama-server-impl.dll" in names:
                self.assertIn("llama/ggml.dll", names)
            else:
                self.assertIn("llama/ui/index.html", names,
                              "patched server has no built-in UI: llama/ui/index.html is required")
            packs = [n for n in names if n.startswith("app/packs/") and n.endswith(".json")]
            expected = len([f for f in os.listdir(os.path.join(ROOT, "packs"))
                            if f.endswith(".json")])
            self.assertEqual(len(packs), expected, "pack set differs from packs/*.json")
            self.assertFalse(any("__pycache__" in n or n.endswith(".pyc") for n in names))
            self.assertEqual(z.read("python/python.exe")[:2], b"MZ")
            self.assertEqual(z.read("llama/llama-server.exe")[:2], b"MZ")

    def test_batch_files_are_crlf_and_point_at_the_right_entry_points(self):
        with zipfile.ZipFile(ZIP) as z:
            for bat in ("start-console.bat", "open-console.bat",
                        "llama/start-littlebit.bat", "llama/open-browser.bat"):
                raw = z.read(bat)
                self.assertIn(b"\r\n", raw, bat)
                self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), bat)
            starter = z.read("start-console.bat").decode("utf-8")
            self.assertIn("python\\python.exe", starter)
            self.assertIn("app\\hub\\web_server.py", starter)
            self.assertIn("LITTLEBIT_HUB_PORT", starter)
            self.assertIn("LITTLEBIT_API_PORT", starter)
            self.assertIn("llama\\start-littlebit.bat", starter)
            self.assertIn("LITTLEBIT_NO_LLAMA", starter)
            self.assertNotIn("/home/", starter)

    def test_readme_names_ports_and_options(self):
        with zipfile.ZipFile(ZIP) as z:
            readme = z.read("README.txt").decode("utf-8")
        for token in ("11437", "11435", "LITTLEBIT_NO_LLAMA", "start-console.bat",
                      "embeddable"):
            self.assertIn(token, readme)

    def test_every_top_level_package_web_server_imports_is_present(self):
        # web_server.py imports `media` (Media Studio) and `packs.builder`; a new
        # top-level package it grows must be copied into the zip too.
        import re
        import sys
        local_to_hub = {"catalog", "hardware", "runtime_mgr", "trainer"}
        with zipfile.ZipFile(ZIP) as z:
            names = set(z.namelist())
            src = z.read("app/hub/web_server.py").decode("utf-8")
            for mod in set(re.findall(r"^from (\w+)", src, re.M)):
                if mod in sys.stdlib_module_names or mod in local_to_hub:
                    continue
                present = (f"app/{mod}.py" in names or
                           any(n.startswith(f"app/{mod}/") for n in names))
                self.assertTrue(present, f"web_server.py imports {mod} but app/{mod} is not in the zip")

    def test_no_linux_binaries_or_repo_checkout_leak(self):
        with zipfile.ZipFile(ZIP) as z:
            for n in z.namelist():
                self.assertFalse(n.endswith((".so", ".sh")), n)
                self.assertNotIn("..", n)
                self.assertFalse(n.startswith("/"), n)

    def test_sums(self):
        with open(SUMS, encoding="utf-8") as fh:
            expected = fh.read().split()[0]
        with open(ZIP, "rb") as fh:
            got = hashlib.sha256(fh.read()).hexdigest()
        self.assertEqual(expected, got)

    def test_build_script_pins_both_downloads(self):
        with open(os.path.join(ROOT, "packaging", "windows",
                               "build-console-zip.sh"), encoding="utf-8") as fh:
            script = fh.read()
        self.assertIn(PY_SHA, script)
        self.assertIn(LLAMA_SHA, script)
        self.assertIn("python-3.12.10-embed-amd64.zip", script)
