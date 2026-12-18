"""scripts/android-smoke.sh refuses to guess when there is no usable device."""
from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "android-smoke.sh"


def _run(adb_body: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        adb = td / "adb"
        adb.write_text("#!/bin/sh\n" + adb_body)
        adb.chmod(adb.stat().st_mode | stat.S_IEXEC)
        apk = td / "x.apk"
        apk.write_bytes(b"not-a-real-apk")
        env = dict(os.environ, PATH=f"{td}:{os.environ['PATH']}")
        return subprocess.run(["bash", str(SCRIPT), str(apk)], capture_output=True, text=True, env=env, timeout=60)


class TestAndroidSmoke(unittest.TestCase):
    def test_script_parses(self) -> None:
        r = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_script_is_executable(self) -> None:
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_no_device_exits_2(self) -> None:
        r = _run('echo "List of devices attached"\n')
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no device attached", r.stderr)

    def test_unauthorized_device_exits_2_and_says_so(self) -> None:
        r = _run('printf "List of devices attached\\nR5CY425BGGX\\tunauthorized\\n"\n')
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("unauthorized", r.stderr)



    def test_script_probes_a_completion_after_health(self) -> None:
        src = SCRIPT.read_text()
        self.assertIn("/v1/chat/completions", src)
        self.assertIn("chat probe", src)


if __name__ == "__main__":
    unittest.main()
