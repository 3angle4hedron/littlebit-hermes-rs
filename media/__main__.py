"""`python3 -m media list | run | jobs | show` — the CLI over the same job store as the console.

    python3 -m media list
    python3 -m media run --entry probe-echo --prompt hello --wait
    python3 -m media run --entry image-sd-turbo --prompt "a red fox" --wait
    python3 -m media jobs
    python3 -m media show 20261217-041502-a1b2
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time

from . import catalog, jobs


def _cmd_list() -> int:
    for entry in catalog.list_entries():
        a = catalog.assess(entry)
        state = "ready" if a["ready"] else "; ".join(a["blockers"])
        gb = (entry.get("weights_bytes") or 0) / 1e9
        vram = entry.get("vram_mib")
        print("%-20s %-6s %5.2f GB  %s  %s" % (
            entry["id"], entry["kind"], gb, ("%4d MiB" % vram) if vram else "   ? MiB", state))
    return 0


def _cmd_jobs(limit: int) -> int:
    rows = jobs.list_jobs(limit=limit)
    if not rows:
        print("no media jobs yet")
        return 0
    for job in rows:
        print("%s  %-8s %-18s %6s  %s" % (
            job.get("id"), job.get("status"), job.get("entry"),
            ("%.1fs" % job["seconds"]) if job.get("seconds") is not None else "-",
            job.get("output") or job.get("error") or ""))
    return 0


def _free_vram_mib() -> int | None:
    """Free VRAM from `nvidia-smi`, or None when the probe is unavailable."""
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            text=True, stderr=subprocess.DEVNULL, timeout=5)
    except Exception:
        return None
    for line in out.splitlines():
        line = line.strip()
        if line.isdigit():
            return int(line)
    return None


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        params = json.loads(args.params) if args.params else None
    except ValueError as exc:
        print("--params is not JSON: %s" % exc, file=sys.stderr)
        return 2
    res = jobs.submit_job(args.entry, args.prompt, params,
                          vram_free_mib=_free_vram_mib(), force=bool(args.force))
    if not res.get("ok"):
        print("error: %s" % res.get("error"), file=sys.stderr)
        return 1
    job = res["job"]
    print("queued %s (%s)" % (job["id"], job["entry"]))
    if not args.wait:
        return 0
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        cur = jobs.get_job(job["id"]) or {}
        if cur.get("status") in ("done", "failed", "cancelled"):
            print("status: %s%s" % (cur["status"], (" — " + cur["output"]) if cur.get("output") else ""))
            if cur.get("error"):
                print(cur["error"], file=sys.stderr)
            return 0 if cur["status"] == "done" else 1
        time.sleep(0.5)
    print("still running after %ss — `python3 -m media show %s`" % (args.timeout, job["id"]))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m media", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="manifest rows with install state")
    p_jobs = sub.add_parser("jobs", help="recent jobs")
    p_jobs.add_argument("--limit", type=int, default=30)
    p_show = sub.add_parser("show", help="one job record")
    p_show.add_argument("job_id")
    p_run = sub.add_parser("run", help="queue a job")
    p_run.add_argument("--entry", required=True)
    p_run.add_argument("--prompt", default="")
    p_run.add_argument("--params", default="", help="JSON object merged over the entry defaults")
    p_run.add_argument("--force", action="store_true",
                       help="queue even when the row's pinned VRAM exceeds free memory")
    p_run.add_argument("--wait", action="store_true")
    p_run.add_argument("--timeout", type=float, default=3600)
    args = ap.parse_args(argv)
    if args.cmd == "list":
        return _cmd_list()
    if args.cmd == "jobs":
        return _cmd_jobs(args.limit)
    if args.cmd == "show":
        job = jobs.get_job(args.job_id)
        if job is None:
            print("no such job: %s" % args.job_id, file=sys.stderr)
            return 1
        print(json.dumps(job, indent=2))
        return 0
    return _cmd_run(args)


if __name__ == "__main__":
    raise SystemExit(main())
