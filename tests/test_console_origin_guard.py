"""The console has no login, so loopback is the access control — and loopback alone
does not stop a web page the user has open from POSTing to 127.0.0.1:11437.

A browser sends `Origin` on cross-site POSTs and a foreign `Host` on DNS rebinding.
Both must be refused with 403 while curl and the console's own page still work, and
no response may carry `Access-Control-Allow-Origin: *`.
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _request(port: int, method: str, path: str, headers: dict | None = None, body: bytes = b""):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    hdrs = {"Host": f"127.0.0.1:{port}"}
    hdrs.update(headers or {})
    for k, v in hdrs.items():
        conn.putheader(k, v)
    if body:
        conn.putheader("Content-Length", str(len(body)))
    conn.endheaders()
    if body:
        conn.send(body)
    resp = conn.getresponse()
    data = resp.read()
    out = (resp.status, dict(resp.getheaders()), data)
    conn.close()
    return out


class TestConsoleOriginGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.port = _free_port()
        env = dict(os.environ)
        env.update({"LITTLEBIT_HUB_PORT": str(cls.port), "LITTLEBIT_HOST": "127.0.0.1"})
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "hub" / "web_server.py")],
            cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        deadline = time.time() + 45
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                raise RuntimeError(f"server exited: {cls.proc.stderr.read()[-400:]!r}")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/api/status", timeout=2).read()
                break
            except Exception:
                time.sleep(0.3)
        else:
            cls.proc.terminate()
            raise RuntimeError("console did not answer in 45 s")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=10)
        except Exception:
            cls.proc.kill()

    def test_loopback_request_is_served(self) -> None:
        status, _, body = _request(self.port, "GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body))

    def test_no_wildcard_cors_header(self) -> None:
        _, headers, _ = _request(self.port, "GET", "/api/status")
        self.assertNotIn("Access-Control-Allow-Origin", headers)

    def test_foreign_origin_post_is_refused(self) -> None:
        body = json.dumps({}).encode()
        status, _, data = _request(self.port, "POST", "/api/stop",
                                   {"Origin": "http://evil.example", "Content-Type": "application/json"}, body)
        self.assertEqual(status, 403, data)
        # the console must still be alive after the refused POST
        self.assertEqual(_request(self.port, "GET", "/api/status")[0], 200)

    def test_foreign_host_is_refused(self) -> None:
        # DNS rebinding: the socket is loopback, the Host header is not.
        status, _, _ = _request(self.port, "GET", "/api/status", {"Host": "attacker.test:11437"})
        self.assertEqual(status, 403)

    def test_same_origin_post_is_not_refused_by_the_guard(self) -> None:
        body = json.dumps({}).encode()
        status, _, _ = _request(self.port, "POST", "/api/status",
                                {"Origin": f"http://127.0.0.1:{self.port}",
                                 "Content-Type": "application/json"}, body)
        self.assertNotEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
