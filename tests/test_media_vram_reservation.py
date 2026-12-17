"""VRAM reservations: a queued or running job's pin counts against free VRAM.

`submit_job` refused a row whose pin exceeded `vram_free_mib`, but it looked only at
the probe: two submits a second apart both saw the same free number and both queued,
and the second one OOMs when the first holds the card. Now the check subtracts the
pins of queued/running jobs, the check-and-write runs under an flock so two
simultaneous POSTs cannot both pass, and a job record keeps its own `vram_mib` copy.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from media import jobs  # noqa: E402


class TestReservations(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._saved = {k: os.environ.get(k) for k in ("LITTLEBIT_MEDIA_DIR", "LITTLEBIT_MEDIA_PYTHON")}
        os.environ["LITTLEBIT_MEDIA_DIR"] = self._tmp.name
        os.environ["LITTLEBIT_MEDIA_PYTHON"] = sys.executable
        self.jobs = Path(self._tmp.name) / "jobs"
        self.jobs.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _record(self, job_id, entry, status, **kw):
        job = {"id": job_id, "entry": entry, "status": status, "created_at": time.time()}
        job.update(kw)
        (self.jobs / (job_id + ".json")).write_text(json.dumps(job), encoding="utf-8")

    def _files(self):
        return sorted(p.name for p in self.jobs.glob("*.json"))

    # --- what counts as reserved ------------------------------------------------

    def test_reserved_sums_only_queued_and_running(self):
        self._record("a-queued", "image-sd15", "queued")
        self._record("b-running", "image-sd-turbo", "running", pid=os.getpid())
        self._record("c-done", "image-sd15", "done")
        self._record("d-failed", "image-sd15", "failed")
        self._record("e-cancelled", "image-sd15", "cancelled")
        self.assertEqual(jobs.reserved_vram_mib(), 3257 + 3097)

    def test_rows_without_a_pin_reserve_nothing(self):
        self._record("probe", "probe-echo", "queued")
        self.assertEqual(jobs.reserved_vram_mib(), 0)

    def test_a_stale_queued_job_stops_reserving(self):
        self._record("old", "image-sd15", "queued", created_at=time.time() - jobs.QUEUED_STALE_S - 5)
        self.assertEqual(jobs.reserved_vram_mib(), 0)

    def test_a_running_job_whose_runner_died_stops_reserving(self):
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        self._record("dead", "image-sd15", "running", pid=proc.pid)
        self.assertEqual(jobs.reserved_vram_mib(), 0)

    # --- admission ---------------------------------------------------------------

    def test_second_submit_is_refused_when_the_pin_does_not_fit_the_remainder(self):
        with mock.patch.object(jobs.subprocess, "Popen"):
            first = jobs.submit_job("image-sd15", "a fox", vram_free_mib=4000)
            self.assertTrue(first["ok"], first)
            second = jobs.submit_job("image-sd15", "a fox", vram_free_mib=4000)
        self.assertFalse(second["ok"])
        self.assertIn("needs 3257 MiB VRAM, 4000 MiB free", second["error"])
        self.assertIn("3257 MiB already reserved", second["error"])
        self.assertEqual(second["vram_reserved_mib"], 3257)
        self.assertEqual(len(self._files()), 1, "the refused submit must not write a job file")

    def test_two_different_rows_can_share_a_big_enough_card(self):
        with mock.patch.object(jobs.subprocess, "Popen"):
            first = jobs.submit_job("image-sd-turbo", "a fox", vram_free_mib=6000)
            second = jobs.submit_job("probe-echo", "x", vram_free_mib=6000)
        self.assertTrue(first["ok"], first)
        self.assertTrue(second["ok"], second)
        self.assertEqual(jobs.reserved_vram_mib(), 3097)

    def test_force_still_queues_and_the_reservation_grows(self):
        with mock.patch.object(jobs.subprocess, "Popen"):
            jobs.submit_job("image-sd15", "a fox", vram_free_mib=4000)
            forced = jobs.submit_job("image-sd15", "a fox", vram_free_mib=4000, force=True)
        self.assertTrue(forced["ok"], forced)
        self.assertTrue(forced["job"]["vram_forced"])
        self.assertEqual(jobs.reserved_vram_mib(), 2 * 3257)

    def test_the_job_record_keeps_its_own_pin(self):
        with mock.patch.object(jobs.subprocess, "Popen"):
            res = jobs.submit_job("image-sd15", "a fox", vram_free_mib=8000)
        on_disk = json.loads((self.jobs / (res["job"]["id"] + ".json")).read_text(encoding="utf-8"))
        self.assertEqual(on_disk["vram_mib"], 3257)
        self.assertEqual(on_disk["vram_peak_mib"], None)
        self.assertFalse(on_disk["vram_forced"])

    def test_a_finished_job_frees_its_reservation(self):
        self._record("done-one", "image-sd15", "done")
        with mock.patch.object(jobs.subprocess, "Popen"):
            res = jobs.submit_job("image-sd15", "a fox", vram_free_mib=3257)
        self.assertTrue(res["ok"], res)

    # --- the race and the lock file -----------------------------------------------

    def test_two_threads_submitting_at_once_admit_exactly_one(self):
        barrier = threading.Barrier(2)
        results = []

        def go(prompt):
            barrier.wait()
            results.append(jobs.submit_job("image-sd15", prompt, vram_free_mib=4000))

        with mock.patch.object(jobs.subprocess, "Popen"):
            threads = [threading.Thread(target=go, args=("a-%d" % i,)) for i in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=20)
        self.assertEqual(len(results), 2)
        self.assertEqual(sum(1 for r in results if r["ok"]), 1, results)
        self.assertEqual(len(self._files()), 1)

    def test_the_lock_file_is_not_a_job(self):
        with mock.patch.object(jobs.subprocess, "Popen"):
            jobs.submit_job("image-sd15", "a fox", vram_free_mib=8000)
        self.assertTrue((self.jobs / ".submit.lock").exists())
        self.assertEqual(len(jobs.list_jobs(limit=50)), 1)
        self.assertEqual(len(self._files()), 1)

    def test_without_fcntl_the_submit_still_works(self):
        with mock.patch.object(jobs, "fcntl", None), mock.patch.object(jobs.subprocess, "Popen"):
            res = jobs.submit_job("image-sd15", "a fox", vram_free_mib=4000)
            second = jobs.submit_job("image-sd15", "a fox", vram_free_mib=4000)
        self.assertTrue(res["ok"], res)
        self.assertFalse(second["ok"], second)
        self.assertIn("already reserved", second["error"])


if __name__ == "__main__":
    unittest.main()
