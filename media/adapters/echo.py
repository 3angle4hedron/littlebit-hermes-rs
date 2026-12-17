"""No-model probe: proves a checkout can queue, run and collect a job with nothing installed.

Used by the tests and by `python3 -m media run --entry probe-echo --prompt hi` to
check the interpreter hand-off, the job record and the output file before any
weights exist. Writes a small text file, claims 0 MiB VRAM.
"""
from __future__ import annotations

from .. import jobs


def run(job: dict, report) -> None:
    report(phase="writing")
    out_dir = jobs.outputs_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (job["id"] + ".txt")
    out.write_text(
        "entry=%s\nprompt=%s\nparams=%s\n" % (job["entry"], job.get("prompt", ""), job.get("params", {})),
        encoding="utf-8",
    )
    report(phase="done", output=str(out), vram_peak_mib=0)
