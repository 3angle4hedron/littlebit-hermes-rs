"""The media layer: manifest rows, install state, and a job that really runs.

Nothing here needs a GPU, torch or any weights: the `probe-echo` row and its
adapter exercise the whole path — submit, interpreter hand-off, runner, job
record, output file — with the console's own python. The live console test
drives the same path through HTTP.
"""
from __future__ import annotations

import importlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from media import catalog, jobs  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for(job_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = jobs.get_job(job_id)
        if job and job.get("status") in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("job %s did not finish in %ss" % (job_id, timeout))


class TestManifest(unittest.TestCase):
    def test_every_row_carries_the_required_fields(self):
        rows = catalog.list_entries()
        self.assertGreaterEqual(len(rows), 2)
        for row in rows:
            for field in catalog.REQUIRED_FIELDS:
                self.assertIn(field, row, "%s misses %s" % (row.get("id"), field))
            self.assertIsInstance(row["weights_bytes"], int)
            self.assertGreaterEqual(row["weights_bytes"], 0)
            self.assertTrue(row["license"], "%s has no licence" % row["id"])
            self.assertIsInstance(row["kind"], str)

    def test_ids_are_unique(self):
        ids = [r["id"] for r in catalog.list_entries()]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_adapter_imports_without_torch(self):
        """The console's python has no torch; an adapter that imports it at module level breaks the hub."""
        self.assertNotIn("torch", sys.modules)
        for row in catalog.list_entries():
            if not row["adapter"]:
                continue
            mod = importlib.import_module(row["adapter"])
            self.assertTrue(callable(getattr(mod, "run", None)), row["id"])
        self.assertNotIn("torch", sys.modules)

    def test_manifest_only_rows_are_marked(self):
        rows = {r["id"]: r for r in catalog.list_entries()}
        self.assertIsNone(rows["image-flux-schnell"]["adapter"])
        self.assertIsNone(rows["video-wan21-1.3b"]["adapter"])
        self.assertIsNotNone(rows["probe-echo"]["adapter"])
        self.assertIsNotNone(rows["image-sd-turbo"]["adapter"])
        self.assertIsNotNone(rows["speech-kokoro"]["adapter"])


class TestWeights(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _repo_dir(self, repo: str) -> Path:
        d = self.cache / ("models--" + repo.replace("/", "--"))
        (d / "snapshots" / "abc").mkdir(parents=True)
        return d

    def test_counts_a_blob_linked_from_snapshots_once(self):
        d = self._repo_dir("acme/widget")
        blob = d / "blobs" / "aaa"
        blob.parent.mkdir(parents=True)
        blob.write_bytes(b"x" * 1000)
        try:
            os.symlink(os.path.relpath(blob, d / "snapshots" / "abc"), d / "snapshots" / "abc" / "model.bin")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not permitted here")
        entry = {"repo": "acme/widget", "weights_bytes": 1000}
        w = catalog.weights_status(entry, cache_dir=self.cache)
        self.assertTrue(w["present"])
        self.assertEqual(w["bytes"], 1000)

    def test_a_config_only_cache_dir_is_not_weights(self):
        d = self._repo_dir("acme/widget")
        (d / "snapshots" / "abc" / "config.json").write_text("{}", encoding="utf-8")
        entry = {"repo": "acme/widget", "weights_bytes": 2_000_000_000}
        w = catalog.weights_status(entry, cache_dir=self.cache)
        self.assertFalse(w["present"])
        self.assertLess(w["bytes"], 100)

    def test_missing_repo_dir_is_zero_bytes(self):
        w = catalog.weights_status({"repo": "nope/none", "weights_bytes": 10}, cache_dir=self.cache)
        self.assertEqual(w["bytes"], 0)
        self.assertFalse(w["present"])

    def test_echo_entry_needs_nothing(self):
        w = catalog.weights_status({"repo": None, "weights_bytes": 0})
        self.assertTrue(w["present"])
        self.assertEqual(w["bytes"], 0)


class TestEnvIsReadPerCall(unittest.TestCase):
    def test_python_is_looked_up_at_call_time(self):
        old = os.environ.get("LITTLEBIT_MEDIA_PYTHON")
        try:
            os.environ["LITTLEBIT_MEDIA_PYTHON"] = ""
            self.assertIsNone(catalog.resolve_python())
            os.environ["LITTLEBIT_MEDIA_PYTHON"] = sys.executable
            self.assertEqual(catalog.resolve_python(), sys.executable)
        finally:
            if old is None:
                os.environ.pop("LITTLEBIT_MEDIA_PYTHON", None)
            else:
                os.environ["LITTLEBIT_MEDIA_PYTHON"] = old

    def test_media_dir_is_looked_up_at_call_time(self):
        old = os.environ.get("LITTLEBIT_MEDIA_DIR")
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.environ["LITTLEBIT_MEDIA_DIR"] = tmp
                self.assertEqual(jobs.jobs_dir(), Path(tmp) / "jobs")
                self.assertEqual(jobs.outputs_dir(), Path(tmp) / "outputs")
            finally:
                if old is None:
                    os.environ.pop("LITTLEBIT_MEDIA_DIR", None)
                else:
                    os.environ["LITTLEBIT_MEDIA_DIR"] = old

    def test_assess_names_each_blocker(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = {"id": "x", "kind": "image", "title": "x", "license": "x", "adapter": None,
                     "weights_bytes": 10**12, "vram_mib": 9000, "repo": "acme/widget"}
            a = catalog.assess(entry, vram_free_mib=4000, env={}, cache_dir=tmp)
            joined = "; ".join(a["blockers"])
            self.assertFalse(a["ready"])
            self.assertIn("no adapter", joined)
            self.assertIn("LITTLEBIT_MEDIA_PYTHON", joined)
            self.assertIn("weights not in the HF cache", joined)
            self.assertIn("9000 MiB", joined)


class TestJobs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._saved = {k: os.environ.get(k) for k in ("LITTLEBIT_MEDIA_DIR", "LITTLEBIT_MEDIA_PYTHON")}
        os.environ["LITTLEBIT_MEDIA_DIR"] = self._tmp.name
        os.environ["LITTLEBIT_MEDIA_PYTHON"] = sys.executable

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def test_probe_entry_runs_end_to_end(self):
        res = jobs.submit_job("probe-echo", "hello media", {"note": "t"})
        self.assertTrue(res["ok"], res)
        job = _wait_for(res["job"]["id"])
        self.assertEqual(job["status"], "done", job.get("error"))
        self.assertIsNotNone(job["seconds"])
        self.assertIsNotNone(job["started_at"])
        self.assertGreaterEqual(job["ended_at"], job["started_at"])
        out = Path(job["output"])
        self.assertTrue(out.is_file())
        self.assertEqual(out.parent, Path(self._tmp.name) / "outputs")
        self.assertIn("hello media", out.read_text(encoding="utf-8"))
        # the record on disk, not just the returned dict
        on_disk = json.loads((Path(self._tmp.name) / "jobs" / (job["id"] + ".json")).read_text(encoding="utf-8"))
        self.assertEqual(on_disk["status"], "done")
        self.assertTrue((Path(self._tmp.name) / "jobs" / job["log"]).is_file())

    def test_unknown_entry_is_refused(self):
        res = jobs.submit_job("no-such-entry", "x")
        self.assertFalse(res["ok"])
        self.assertIn("unknown media entry", res["error"])

    def test_manifest_row_without_adapter_is_refused(self):
        res = jobs.submit_job("video-wan21-1.3b", "x")
        self.assertFalse(res["ok"])
        self.assertIn("manifest row only", res["error"])

    def test_missing_interpreter_is_refused_before_any_job_file(self):
        os.environ.pop("LITTLEBIT_MEDIA_PYTHON", None)
        res = jobs.submit_job("probe-echo", "x")
        self.assertFalse(res["ok"])
        self.assertIn("LITTLEBIT_MEDIA_PYTHON", res["error"])
        self.assertFalse((Path(self._tmp.name) / "jobs").exists())

    def test_a_failing_adapter_is_recorded_with_its_traceback(self):
        res = jobs.submit_job("probe-echo", "x", adapter="media.runner")
        self.assertTrue(res["ok"], res)
        job = _wait_for(res["job"]["id"])
        self.assertEqual(job["status"], "failed")
        self.assertIn("has no attribute 'run'", job["error"])

    def test_cancel_marks_a_queued_job_and_the_runner_skips_it(self):
        job = {"id": "queued-1", "entry": "probe-echo", "kind": "probe", "adapter": "media.adapters.echo",
               "prompt": "x", "params": {}, "status": "queued", "created_at": time.time(),
               "started_at": None, "ended_at": None, "seconds": None, "phase": None, "pid": None,
               "output": None, "vram_peak_mib": None, "error": None, "log": "queued-1.log"}
        jobs.write_job(job)
        res = jobs.cancel_job("queued-1")
        self.assertTrue(res["ok"])
        self.assertEqual(jobs.get_job("queued-1")["status"], "cancelled")
        proc = subprocess.run([sys.executable, "-m", "media.runner", "queued-1"], cwd=str(ROOT),
                              env=dict(os.environ), capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(jobs.get_job("queued-1")["status"], "cancelled")

    def test_cancel_on_a_done_job_leaves_it_alone(self):
        res = jobs.submit_job("probe-echo", "x")
        job = _wait_for(res["job"]["id"])
        self.assertEqual(job["status"], "done")
        again = jobs.cancel_job(job["id"])
        self.assertTrue(again["ok"])
        self.assertEqual(jobs.get_job(job["id"])["status"], "done")

    def test_cancel_unknown_job_reports_it(self):
        self.assertFalse(jobs.cancel_job("nope")["ok"])

    def test_bad_job_ids_do_not_escape_the_jobs_dir(self):
        self.assertIsNone(jobs.get_job("../../etc/passwd"))
        with self.assertRaises(ValueError):
            jobs.job_path("../x")

    def test_list_jobs_is_newest_first(self):
        first = jobs.submit_job("probe-echo", "one")["job"]["id"]
        _wait_for(first)
        time.sleep(0.01)
        second = jobs.submit_job("probe-echo", "two")["job"]["id"]
        _wait_for(second)
        ids = [j["id"] for j in jobs.list_jobs()]
        self.assertLess(ids.index(second), ids.index(first))


class TestMediaConsole(unittest.TestCase):
    """The console routes, against a live server on a free port."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.port = _free_port()
        env = dict(os.environ)
        env.update({
            "LITTLEBIT_HUB_PORT": str(cls.port),
            "LITTLEBIT_HOST": "127.0.0.1",
            "LITTLEBIT_MEDIA_DIR": cls._tmp.name,
            "LITTLEBIT_MEDIA_PYTHON": sys.executable,
            "LITTLEBIT_NO_BROWSER": "1",
        })
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "hub" / "web_server.py")],
            cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        deadline = time.time() + 45
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                raise RuntimeError("server exited: %r" % cls.proc.stderr.read()[-400:])
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/api/status" % cls.port, timeout=2).read()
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
        cls._tmp.cleanup()

    def _url(self, path: str) -> str:
        return "http://127.0.0.1:%d%s" % (self.port, path)

    def _json(self, path: str, payload: dict | None = None) -> dict:
        if payload is None:
            req = urllib.request.Request(self._url(path))
        else:
            req = urllib.request.Request(self._url(path), data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())

    def test_catalog_lists_entries_with_their_verdict(self):
        cat = self._json("/api/media/catalog")
        self.assertTrue(cat["ok"])
        by_id = {e["id"]: e for e in cat["entries"]}
        self.assertIn("probe-echo", by_id)
        self.assertIn("image-sd-turbo", by_id)
        self.assertTrue(by_id["probe-echo"]["assess"]["ready"])
        self.assertIn("vram_mib", by_id["image-sd-turbo"])

    def test_generate_runs_a_job_and_serves_the_output(self):
        res = self._json("/api/media/generate", {"entry": "probe-echo", "prompt": "through the console"})
        self.assertTrue(res["ok"], res)
        job_id = res["job"]["id"]
        deadline = time.time() + 30
        job = None
        while time.time() < deadline:
            listed = self._json("/api/media/jobs")["jobs"]
            job = next((j for j in listed if j["id"] == job_id), None)
            if job and job["status"] == "done":
                break
            time.sleep(0.1)
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "done", job.get("error"))
        name = Path(job["output"]).name
        with urllib.request.urlopen(self._url("/api/media/file?name=" + name), timeout=10) as r:
            self.assertEqual(r.status, 200)
            self.assertIn("through the console", r.read().decode("utf-8"))

    def test_file_route_refuses_paths(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(self._url("/api/media/file?name=../jobs/x.json"), timeout=10)
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

    def test_generate_refuses_an_unknown_entry(self):
        res = self._json("/api/media/generate", {"entry": "nope", "prompt": "x"})
        self.assertFalse(res["ok"])

    def test_console_html_has_the_media_tab(self):
        with urllib.request.urlopen(self._url("/"), timeout=10) as r:
            html = r.read().decode("utf-8")
        self.assertIn("showTab('media'", html)
        self.assertIn("id=\"tab-media\"", html)
        self.assertIn("/api/media/generate", html)


if __name__ == "__main__":
    unittest.main()
