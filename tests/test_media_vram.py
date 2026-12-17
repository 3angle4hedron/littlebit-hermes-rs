"""VRAM admission control for media jobs.

`catalog.assess()` reported "needs 3257 MiB VRAM, 1000 MiB free" to the panel, but
`submit_job()` queued the job anyway: the only guard was advice in the UI, so a POST
to `/api/media/generate` while llama-server held the card would OOM the job. The
submit path now refuses a row whose pinned VRAM exceeds the free number the caller
passes, and `force=True` (CLI `--force`, API `"force": true`) queues it anyway with
`vram_forced` recorded on the job. No probe (CI box, no nvidia-smi) means None and
the check is skipped, never guessed.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from media import jobs  # noqa: E402


class TestVramAdmission(unittest.TestCase):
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

    def _job_files(self):
        d = Path(self._tmp.name) / "jobs"
        return sorted(d.glob("*.json")) if d.is_dir() else []

    def test_refuses_when_the_pinned_need_exceeds_free_vram(self):
        res = jobs.submit_job("image-sd15", "a fox", vram_free_mib=1000)
        self.assertFalse(res["ok"])
        self.assertIn("needs 3257 MiB VRAM, 1000 MiB free", res["error"])
        self.assertEqual(res["vram_mib"], 3257)
        self.assertEqual(res["vram_free_mib"], 1000)
        self.assertEqual(self._job_files(), [], "a refused submit must not write a job file")

    def test_allows_when_free_vram_covers_the_pin(self):
        with mock.patch.object(jobs.subprocess, "Popen") as popen:
            res = jobs.submit_job("image-sd15", "a fox", vram_free_mib=8000)
        self.assertTrue(res["ok"], res)
        self.assertFalse(res["job"]["vram_forced"])
        popen.assert_called_once()

    def test_force_queues_anyway_and_records_it_on_the_job(self):
        with mock.patch.object(jobs.subprocess, "Popen"):
            res = jobs.submit_job("image-sd15", "a fox", vram_free_mib=1000, force=True)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["job"]["vram_forced"])
        on_disk = json.loads(
            (Path(self._tmp.name) / "jobs" / (res["job"]["id"] + ".json")).read_text(encoding="utf-8"))
        self.assertTrue(on_disk["vram_forced"])

    def test_no_probe_means_no_check(self):
        with mock.patch.object(jobs.subprocess, "Popen"):
            res = jobs.submit_job("image-sd15", "a fox", vram_free_mib=None)
        self.assertTrue(res["ok"], res)
        self.assertFalse(res["job"]["vram_forced"])

    def test_a_row_without_a_vram_pin_never_blocks(self):
        with mock.patch.object(jobs.subprocess, "Popen"):
            res = jobs.submit_job("probe-echo", "x", vram_free_mib=0)
        self.assertTrue(res["ok"], res)

    def test_the_unknown_entry_error_still_wins(self):
        res = jobs.submit_job("no-such-entry", "x", vram_free_mib=0)
        self.assertFalse(res["ok"])
        self.assertIn("unknown media entry", res["error"])

    def test_console_submit_uses_live_free_vram_and_honours_force(self):
        from hub import web_server

        with mock.patch.object(web_server, "_media_vram_free_mib", return_value=1000):
            refused = web_server.media_submit("image-sd15", "a fox")
            self.assertFalse(refused["ok"])
            self.assertIn("1000 MiB free", refused["error"])
            with mock.patch.object(jobs.subprocess, "Popen"):
                forced = web_server.media_submit("image-sd15", "a fox", force=True)
            self.assertTrue(forced["ok"], forced)
            self.assertTrue(forced["job"]["vram_forced"])

    def test_cli_exposes_force_and_probes_nvidia_smi(self):
        from media import __main__ as cli

        src = (ROOT / "media" / "__main__.py").read_text(encoding="utf-8")
        self.assertIn('"--force"', src)
        self.assertIn("memory.free", src)
        with mock.patch.object(cli.subprocess, "check_output", return_value="5553\n"):
            self.assertEqual(cli._free_vram_mib(), 5553)
        with mock.patch.object(cli.subprocess, "check_output", side_effect=OSError("no nvidia-smi")):
            self.assertIsNone(cli._free_vram_mib())


if __name__ == "__main__":
    unittest.main()
