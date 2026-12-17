"""One version, and an entrypoint that honours the port it is told to use.

Two failures these lock down:

* `pyproject.toml` carried 0.1.0, an early commit message said v1.2.0 and the MCP
  handshakes announced 1.3.0 — three numbers for one release. The version now
  lives in `littlebit_version.py` and everything else reads it.
* `LITTLEBIT_HUB_PORT=11513 python3 hub/web_server.py` silently bound 11437,
  because the entrypoint took `--port` with a literal default while `start.sh`
  and `scripts/doctor.py` both read the environment. Preflight could check one
  port and the server bind another.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import littlebit_version  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestSingleVersion(unittest.TestCase):
    def test_pyproject_reads_the_version_from_one_module(self):
        config = (ROOT / "pyproject.toml").read_text()
        self.assertIn('dynamic = ["version"]', config)
        self.assertIsNone(re.search(r'^version\s*=\s*"', config, re.MULTILINE),
                          "pyproject must not hardcode a version")
        self.assertIn('version = { attr = "littlebit_version.__version__" }', config)

    def test_version_is_semver_and_pre_release(self):
        parts = littlebit_version.__version__.split(".")
        self.assertEqual(len(parts), 3, littlebit_version.__version__)
        self.assertTrue(all(p.isdigit() for p in parts))
        # Pre-1.0 is a promise, not a style choice: the plugin API can still move.
        self.assertLess(int(parts[0]), 1, "release policy is pre-1.0 until the API is frozen")

    def test_mcp_handshakes_announce_the_same_version(self):
        for rel, module_name in (("hub/mcp_server.py", "hub.mcp_server"),
                                 ("reflex/mcp_bridge.py", "reflex.mcp_bridge")):
            source = (ROOT / rel).read_text()
            self.assertIn("LITTLEBIT_VERSION", source, f"{rel} must import the version")
            self.assertIsNone(
                re.search(r'"(?:serverInfo|clientInfo)".*"version":\s*"\d', source),
                f"{rel} still hardcodes a version string",
            )
            # Import it too: a stray literal in the try/except fallback only shows
            # up when the module is actually loaded, not when the file is grepped.
            module = importlib.import_module(module_name)
            self.assertEqual(module.LITTLEBIT_VERSION, littlebit_version.__version__,
                             f"{module_name} announces a different version than it ships")

    def test_doctor_reports_the_version(self):
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "doctor.py")],
                             capture_output=True, text=True, timeout=90)
        self.assertIn(littlebit_version.__version__, out.stdout,
                      "doctor output should name the shipped version")

    def test_doctor_labels_the_configured_ports(self):
        hub, api = _free_port(), _free_port()
        env = dict(os.environ)
        env.update({"LITTLEBIT_HUB_PORT": str(hub), "LITTLEBIT_API_PORT": str(api)})
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "doctor.py")],
                             env=env, capture_output=True, text=True, timeout=90)
        self.assertIn(f"port {hub} (console)", out.stdout)
        self.assertIn(f"port {api} (API)", out.stdout)


class TestHubPortFromEnvironment(unittest.TestCase):
    """The entrypoint must bind the port the environment names."""

    def test_web_server_binds_littlebit_hub_port(self):
        port = _free_port()
        env = dict(os.environ)
        env.update({
            "LITTLEBIT_HUB_PORT": str(port),
            "LITTLEBIT_HOST": "127.0.0.1",
            "LITTLEBIT_API_PORT": str(_free_port()),
            "LITTLEBIT_ROOT": str(ROOT),
        })
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "hub" / "web_server.py")],
            cwd=str(ROOT), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        try:
            url = f"http://127.0.0.1:{port}/api/status"
            deadline = time.time() + 45
            body = None
            while time.time() < deadline:
                if proc.poll() is not None:
                    self.fail(f"web_server exited before binding: {proc.stderr.read()[-400:]!r}")
                try:
                    with urllib.request.urlopen(url, timeout=2) as resp:
                        body = json.loads(resp.read().decode())
                    break
                except Exception:
                    time.sleep(0.4)
            self.assertIsNotNone(body, f"nothing answered on the requested port {port}")
            self.assertIn("linux", body)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
            # stderr was piped for the failure message; leaving it open leaks a
            # pipe handle and warns on GC in -W error::ResourceWarning runs.
            if proc.stderr is not None:
                proc.stderr.close()


if __name__ == "__main__":
    unittest.main()
