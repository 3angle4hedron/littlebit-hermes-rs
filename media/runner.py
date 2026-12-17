"""Runs one media job in the interpreter that has the model's packages.

`media.jobs.submit_job` starts this as `python -m media.runner <job_id>` with the
repo root as cwd. It imports the adapter module named in the job record, hands it
a `report` callback that writes straight back to the job JSON (phase, output,
measured VRAM), and records the verdict: done, or failed with the traceback.
"""
from __future__ import annotations

import importlib
import os
import sys
import time
import traceback

from . import jobs as job_store


class Reporter:
    """Adapter -> job record: every keyword lands in the JSON and on disk."""

    def __init__(self, job: dict):
        self.job = job

    def __call__(self, **fields) -> None:
        self.job.update(fields)
        job_store.write_job(self.job)


def run_job(job_id: str) -> int:
    job = job_store.get_job(job_id)
    if job is None:
        print("no such job: %s" % job_id, file=sys.stderr)
        return 2
    if job.get("status") == "cancelled":
        return 0
    started = time.time()
    job.update(status="running", started_at=started, pid=os.getpid())
    job_store.write_job(job)
    report = Reporter(job)
    try:
        adapter = importlib.import_module(job["adapter"])
        adapter.run(job, report)
    except Exception:
        job.update(status="failed", error=traceback.format_exc()[-4000:])
    else:
        job.update(status="done")
    job.update(ended_at=time.time(), seconds=round(time.time() - started, 2))
    job_store.write_job(job)
    return 0 if job["status"] == "done" else 1


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m media.runner <job_id>", file=sys.stderr)
        return 2
    return run_job(args[0])


if __name__ == "__main__":
    raise SystemExit(main())
