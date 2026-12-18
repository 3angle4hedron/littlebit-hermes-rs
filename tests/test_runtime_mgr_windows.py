"""The console's Start/Stop path on Windows: binary lookup and the pid probe.

On Windows the console zip keeps the server at llama\\llama-server.exe beside
app\\ and there is no dist/linux-x86_64. Also, os.kill(pid, 0) is not a probe
there - it calls TerminateProcess - so `_pid_alive` must not be reached by the
Linux branch on Windows. These tests pin the lookup order and the guard.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HUB = str(ROOT / "hub")
if HUB not in sys.path:
    sys.path.insert(0, HUB)

import runtime_mgr  # noqa: E402


class TestWindowsServerBinary(unittest.TestCase):
    def test_finds_llama_beside_app_on_windows(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            app = root / "app"
            (root / "llama").mkdir(parents=True)
            app.mkdir()
            exe = root / "llama" / "llama-server.exe"
            exe.write_bytes(b"MZ")
            with mock.patch.object(runtime_mgr, "IS_WINDOWS", True), \
                 mock.patch.object(runtime_mgr, "PROJECT_ROOT", app), \
                 mock.patch.dict("os.environ", {"LITTLEBIT_BIN": ""}):
                self.assertEqual(runtime_mgr.server_binary(), exe)

    def test_falls_back_to_linux_layout_off_windows(self):
        with mock.patch.object(runtime_mgr, "IS_WINDOWS", False), \
             mock.patch.dict("os.environ", {"LITTLEBIT_BIN": ""}):
            self.assertEqual(runtime_mgr.server_binary().name, "llama-server")

    def test_littlebit_bin_wins(self):
        with mock.patch.object(runtime_mgr, "IS_WINDOWS", True), \
             mock.patch.dict("os.environ", {"LITTLEBIT_BIN": "/opt/lb/llama-server.exe"}):
            self.assertEqual(str(runtime_mgr.server_binary()), "/opt/lb/llama-server.exe")

    def test_reap_port_is_a_noop_on_windows(self):
        with mock.patch.object(runtime_mgr, "IS_WINDOWS", True), \
             mock.patch.object(runtime_mgr.subprocess, "run", side_effect=AssertionError("pgrep on Windows")):
            self.assertFalse(runtime_mgr._reap_port(18500))


if __name__ == "__main__":
    unittest.main()
