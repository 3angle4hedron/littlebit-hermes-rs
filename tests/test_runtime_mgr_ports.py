"""The lifecycle manager must read its ports when it is asked, not when it was imported.

`hub/runtime_mgr.py` held `DEFAULT_LINUX_PORT = int(os.environ.get(...))` at module
level. Every other module in the repo reads `LITTLEBIT_API_PORT` at call time
(router.local_api_port, web_server.local_api_base, the plugin's tools.py), so a
console or a test that sets the variable after the import kept asking runtime_mgr
about the old port. `get_server_status()` reported on :11435 while the server it
started was on :11535.
"""
from __future__ import annotations

import os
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


class TestPortsAreReadAtCallTime(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.pop(k, None)
                       for k in ("LITTLEBIT_API_PORT", "LITTLEBIT_ANDROID_PORT")}
        tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        tmp.close()
        self.state = Path(tmp.name)
        self.addCleanup(lambda: self.state.exists() and self.state.unlink())
        patcher = mock.patch.object(runtime_mgr, "STATE_FILE", self.state)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        for k in ("LITTLEBIT_API_PORT", "LITTLEBIT_ANDROID_PORT"):
            os.environ.pop(k, None)
            if self._saved[k] is not None:
                os.environ[k] = self._saved[k]

    def test_default_ports_follow_the_environment_after_import(self):
        self.assertEqual(runtime_mgr.default_linux_port(), 11435)
        self.assertEqual(runtime_mgr.default_android_port(), 11436)
        os.environ["LITTLEBIT_API_PORT"] = "11535"
        os.environ["LITTLEBIT_ANDROID_PORT"] = "11536"
        self.assertEqual(runtime_mgr.default_linux_port(), 11535)
        self.assertEqual(runtime_mgr.default_android_port(), 11536)

    def test_a_bad_port_value_falls_back_instead_of_raising(self):
        os.environ["LITTLEBIT_API_PORT"] = "not-a-port"
        os.environ["LITTLEBIT_ANDROID_PORT"] = ""
        self.assertEqual(runtime_mgr.default_linux_port(), 11435)
        self.assertEqual(runtime_mgr.default_android_port(), 11436)

    def test_get_server_status_probes_the_port_in_the_environment(self):
        os.environ["LITTLEBIT_API_PORT"] = "11535"
        os.environ["LITTLEBIT_ANDROID_PORT"] = "11536"
        seen: list[str] = []

        def probe(url: str, timeout: float = 2.0):
            seen.append(url)
            return None

        with mock.patch.object(runtime_mgr, "_probe_http", probe):
            st = runtime_mgr.get_server_status()
        self.assertIn("http://127.0.0.1:11535/health", seen)
        self.assertEqual(st["linux"]["port"], 11535)
        self.assertEqual(st["linux"]["base_url"], "http://127.0.0.1:11535/v1")
        self.assertTrue(any("11536" in u for u in seen),
                        f"the Android probe ignored LITTLEBIT_ANDROID_PORT: {seen}")

    def test_no_module_level_port_constants_are_back(self):
        for name in ("DEFAULT_LINUX_PORT", "DEFAULT_ANDROID_PORT"):
            self.assertFalse(hasattr(runtime_mgr, name),
                             f"{name} is a frozen import-time value again")


if __name__ == "__main__":
    unittest.main()
