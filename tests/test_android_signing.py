"""The APK build takes a real keystore instead of the debug key when told to.

The shipped v0.1.3 APK is debug-signed (CN=Android Debug), which is fine to
sideload but not a release key. build-apk.sh must accept ANDROID_KEYSTORE /
ANDROID_KEYSTORE_PASS rather than hardcoding the debug key, and still parse.
"""
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "android-app" / "build-apk.sh"


class TestAndroidSigning(unittest.TestCase):
    def test_script_parses(self):
        r = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_release_keystore_env_is_supported(self):
        text = SCRIPT.read_text()
        self.assertIn("ANDROID_KEYSTORE:-", text)
        self.assertIn("ANDROID_KEYSTORE_PASS", text)
        self.assertIn("ANDROID_KEY_ALIAS", text)

    def test_debug_key_is_still_the_default(self):
        text = SCRIPT.read_text()
        self.assertIn("ANDROID_DEBUG_KEYSTORE:-$HOME/.android/debug.keystore", text)


if __name__ == "__main__":
    unittest.main()
