"""The Android app builds into a signed, installable APK with no Gradle.

Runs only where an Android SDK and the arm64 llama-server exist; CI has
neither, so it skips there. On a build box it proves the artefact the user
would install: signed manifest, INTERNET permission, aarch64 native library,
and a launcher activity.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _sdk() -> Path:
    return Path(
        os.environ.get("ANDROID_HOME")
        or os.environ.get("ANDROID_SDK_ROOT")
        or Path.home() / "Android" / "Sdk"
    )


def _tool(name: str):
    bt_root = _sdk() / "build-tools"
    if not bt_root.is_dir():
        return None
    for d in sorted(bt_root.iterdir(), reverse=True):
        p = d / name
        if p.is_file() and os.access(p, os.X_OK):
            return p
    return None


SDK = _sdk()
BIN = ROOT / "dist" / "android-s25-ultra" / "llama-server"
AAPT2 = _tool("aapt2")
APKSIGNER = _tool("apksigner")
READY = bool(AAPT2 and APKSIGNER and BIN.is_file() and shutil.which("javac"))
SKIP = "no Android SDK build-tools, javac, or dist/android-s25-ultra/llama-server"


@unittest.skipUnless(READY, SKIP)
class TestAndroidApk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls._tmp.name)
        cls.apk = tmp / "littlebit-hermes.apk"
        env = dict(os.environ, BUILD_DIR=str(tmp / "build"), OUT=str(cls.apk))
        cls.build = subprocess.run(
            ["bash", str(ROOT / "android-app" / "build-apk.sh")],
            env=env, capture_output=True, text=True, timeout=300,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_build_succeeds(self):
        self.assertEqual(self.build.returncode, 0, self.build.stdout + self.build.stderr)
        self.assertTrue(self.apk.is_file())

    def test_apk_contains_dex_and_aarch64_library(self):
        self.assertEqual(self.build.returncode, 0, self.build.stderr)
        with zipfile.ZipFile(self.apk) as z:
            names = set(z.namelist())
            self.assertIn("classes.dex", names)
            self.assertIn("AndroidManifest.xml", names)
            self.assertIn("resources.arsc", names)
            self.assertIn("assets/chat.html", names)
            chat = z.read("assets/chat.html").decode("utf-8")
            self.assertIn("/v1/chat/completions", chat)
            self.assertIn("enable_thinking", chat)
            lib = "lib/arm64-v8a/libllamaserver.so"
            self.assertIn(lib, names)
            elf = z.read(lib)
        self.assertEqual(elf[:4], b"\x7fELF")
        self.assertEqual(int.from_bytes(elf[18:20], "little"), 183, "not aarch64")

    def test_badging_and_signature(self):
        self.assertEqual(self.build.returncode, 0, self.build.stderr)
        badging = subprocess.run(
            [str(AAPT2), "dump", "badging", str(self.apk)],
            capture_output=True, text=True,
        )
        self.assertEqual(badging.returncode, 0, badging.stderr)
        self.assertIn("package: name='com.littlebit.hermes'", badging.stdout)
        self.assertIn("application-label:'LittleBit Hermes'", badging.stdout)
        self.assertIn("android.permission.INTERNET", badging.stdout)
        self.assertIn("native-code: 'arm64-v8a'", badging.stdout)
        self.assertIn("minSdkVersion:'28'", badging.stdout)
        self.assertIn("targetSdkVersion:'33'", badging.stdout)
        self.assertIn("launchable-activity: name='com.littlebit.hermes.MainActivity'", badging.stdout)

        verify = subprocess.run(
            [str(APKSIGNER), "verify", "--print-certs", str(self.apk)],
            capture_output=True, text=True,
        )
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)

    def test_model_identity_matches_the_model_fetcher(self):
        """The APK downloads its own copy; it must be the same file get-model.sh fetches."""
        java = (ROOT / "android-app" / "src" / "com" / "littlebit" / "hermes" / "MainActivity.java").read_text()
        matcher = (ROOT / "scripts" / "get-model.sh").read_text()
        self.assertIn("ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a", java)
        self.assertIn("ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a", matcher)
        self.assertIn("https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/main/Qwen3-0.6B-Q4_K_M.gguf", java)
        self.assertIn("https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/resolve/main/", matcher)


if __name__ == "__main__":
    unittest.main()
