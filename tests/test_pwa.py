"""Mission Control installs as an app: manifest, icons, service worker.

The three routes an install prompt needs, tested against a live console on a
free port — a manifest that 404s or an icon whose declared size is not the PNG's
size leaves the browser offering a plain bookmark instead of an app.
"""
from __future__ import annotations

import json
import socket
import struct
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PWA_DIR = ROOT / "packaging" / "pwa"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    return struct.unpack(">II", data[16:24])


class TestPwaShell(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = _free_port()
        env = dict(__import__("os").environ)
        env.update({"LITTLEBIT_HUB_PORT": str(cls.port), "LITTLEBIT_HOST": "127.0.0.1"})
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "hub" / "web_server.py")],
            cwd=str(ROOT), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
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
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
            cls.proc.wait(timeout=10)
        if cls.proc.stderr is not None:
            cls.proc.stderr.close()

    def _get(self, path: str) -> tuple[int, dict, bytes]:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}")
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()

    def test_manifest_is_served_and_names_installable_fields(self):
        status, headers, body = self._get("/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertIn("manifest+json", headers.get("Content-Type", ""))
        m = json.loads(body)
        self.assertEqual(m["start_url"], "/")
        self.assertEqual(m["display"], "standalone")
        self.assertTrue(m["name"] and m["short_name"])
        self.assertGreaterEqual(len(m["icons"]), 2)
        sizes = {i["sizes"] for i in m["icons"]}
        self.assertIn("192x192", sizes)
        self.assertIn("512x512", sizes)

    def test_every_manifest_icon_serves_a_png_of_the_declared_size(self):
        _, _, body = self._get("/manifest.webmanifest")
        for icon in json.loads(body)["icons"]:
            status, headers, data = self._get(icon["src"])
            self.assertEqual(status, 200, icon["src"])
            self.assertEqual(headers.get("Content-Type"), "image/png")
            want = icon["sizes"].split("x")
            self.assertEqual(_png_size(data), (int(want[0]), int(want[1])),
                             f"{icon['src']} is not {icon['sizes']}")

    def test_icons_on_disk_exist_for_the_generator(self):
        for name in ("icon-192.png", "icon-512.png"):
            p = PWA_DIR / name
            self.assertTrue(p.is_file(), f"missing {p}; run scripts/make_pwa_icons.py")
            self.assertGreater(p.stat().st_size, 2000)

    def test_service_worker_is_served_and_never_caches_the_api(self):
        status, headers, body = self._get("/sw.js")
        text = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers.get("Content-Type", ""))
        self.assertIn("addEventListener('fetch'", text)
        self.assertIn("startsWith('/api/')", text, "the worker must leave live API paths alone")
        self.assertIn("req.method !== 'GET'", text, "the worker must not touch writes")
        self.assertNotIn("cache.put", text, "nothing is written to the cache after install")

    def test_console_html_declares_the_manifest_and_registers_the_worker(self):
        status, _, body = self._get("/")
        html = body.decode()
        self.assertEqual(status, 200)
        self.assertIn('rel="manifest" href="/manifest.webmanifest"', html)
        self.assertIn("serviceWorker.register('/sw.js')", html)
        self.assertIn('name="theme-color"', html)
        self.assertIn('rel="apple-touch-icon"', html)

    def test_api_is_still_json(self):
        status, headers, body = self._get("/api/status")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("Content-Type", ""))
        self.assertIn("linux", json.loads(body))


if __name__ == "__main__":
    unittest.main()
