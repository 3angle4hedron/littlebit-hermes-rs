"""Durable media jobs: one JSON file and one log per job, one output file per run.

The console, the CLI and `media.runner` all agree on the files on disk, so a job
survives the console restarting and the runner never calls back into it. Job
records are rewritten atomically (temp file + os.replace) because the submitter
and the runner both write the same file.

`LITTLEBIT_MEDIA_DIR` and `LITTLEBIT_MEDIA_PYTHON` are read per call, not at
import: a test that points the store at a temp dir after importing must land in
the temp dir.
"""
from __future__ import annotations

import atexit
import contextlib
import json
import os
import re
import signal
import subprocess
import time
import uuid
from pathlib import Path

try:  # POSIX: flock serialises check-then-write. Windows console: one process, no fcntl.
    import fcntl
except ImportError:  # pragma: no cover - the import branch is Windows-only
    fcntl = None

from . import catalog

ROOT = Path(__file__).resolve().parents[1]
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
# A queued job reserves its VRAM for this long. Past that the runner never started
# (dead console, reboot) and the reservation would block the card forever.
QUEUED_STALE_S = 600
# Running children are kept here until reaped: a Popen dropped on the floor warns
# "subprocess N is still running" when it is garbage-collected mid-run.
_CHILDREN: dict[str, subprocess.Popen] = {}


def _reap_children() -> None:
    for job_id in [k for k, proc in _CHILDREN.items() if proc.poll() is not None]:
        _CHILDREN.pop(job_id, None)


def _wait_children(grace_s: float = 1.0) -> None:
    """At interpreter exit: give each finished-or-nearly-finished child a moment
    so the Popen is waited on instead of raising 'still running' at collection."""
    for proc in list(_CHILDREN.values()):
        try:
            proc.wait(timeout=grace_s)
        except Exception:
            pass
    _CHILDREN.clear()


atexit.register(_wait_children)


def media_root(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    d = (env.get("LITTLEBIT_MEDIA_DIR") or "").strip()
    return Path(d) if d else Path(__file__).resolve().parent


def jobs_dir(env: dict | None = None) -> Path:
    return media_root(env) / "jobs"


def outputs_dir(env: dict | None = None) -> Path:
    return media_root(env) / "outputs"


def _valid_id(job_id: str) -> bool:
    return bool(job_id) and bool(_ID_RE.match(job_id))


def job_path(job_id: str) -> Path:
    if not _valid_id(job_id):
        raise ValueError("bad job id: %r" % (job_id,))
    return jobs_dir() / (job_id + ".json")


def write_job(job: dict) -> Path:
    path = job_path(job["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".%d.tmp" % os.getpid())
    tmp.write_text(json.dumps(job, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


def get_job(job_id: str) -> dict | None:
    if not _valid_id(job_id):
        return None
    path = jobs_dir() / (job_id + ".json")
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def list_jobs(limit: int = 30) -> list[dict]:
    """Newest first. Skips half-written or unreadable records instead of raising."""
    d = jobs_dir()
    if not d.is_dir():
        return []
    out: list[dict] = []
    for path in d.glob("*.json"):
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(job, dict) and job.get("id"):
            out.append(job)
    out.sort(key=lambda j: j.get("created_at") or 0, reverse=True)
    return out[:limit]


def new_job_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:6]


def _pid_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _holds_vram(job: dict, now: float | None = None) -> bool:
    """Does this job still have a claim on the card?

    running: while the runner pid answers. queued: for QUEUED_STALE_S — after that
    no runner came, so the claim is stale. Everything else holds nothing.
    """
    status = job.get("status")
    if status == "running":
        pid = job.get("pid")
        return True if not pid else _pid_alive(pid)
    if status == "queued":
        created = float(job.get("created_at") or 0)
        return ((time.time() if now is None else now) - created) < QUEUED_STALE_S
    return False


def reserved_vram_mib(now: float | None = None) -> int:
    """MiB pinned by jobs queued or running right now (manifest pin, else the record's copy)."""
    total = 0
    for job in list_jobs(limit=100000):
        if not _holds_vram(job, now):
            continue
        need = job.get("vram_mib")
        if need is None:
            need = (catalog.get_entry(job.get("entry") or "") or {}).get("vram_mib")
        total += int(need or 0)
    return total


@contextlib.contextmanager
def _submit_lock():
    """Serialise admission + job write so two simultaneous submits cannot both pass."""
    d = jobs_dir()
    d.mkdir(parents=True, exist_ok=True)
    if fcntl is None:
        yield
        return
    with open(d / ".submit.lock", "a+") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def submit_job(entry_id: str, prompt: str = "", params: dict | None = None,
               *, adapter: str | None = None, vram_free_mib: int | None = None,
               force: bool = False) -> dict:
    """Write a queued job and start `media.runner` in the entry's interpreter.

    Returns {"ok": True, "job": ...} — the runner updates the record from
    "queued" to "running" to "done"/"failed". A missing interpreter, an entry
    without an adapter, or a pinned VRAM need larger than `vram_free_mib` fails
    here, before a job file is written; `force=True` queues it anyway and records
    `vram_forced` on the job. Callers that have no probe pass None and skip the
    VRAM check.
    """
    entry = catalog.get_entry(entry_id)
    if entry is None:
        return {"ok": False, "error": "unknown media entry: %s" % entry_id}
    adapter = adapter or entry.get("adapter")
    if not adapter:
        return {"ok": False, "error": "%s is a manifest row only — no adapter written yet" % entry_id}
    python = catalog.resolve_python()
    if python is None:
        return {"ok": False,
                "error": "no interpreter: set LITTLEBIT_MEDIA_PYTHON to a python with the entry's packages"}
    need = entry.get("vram_mib")
    vram_forced = False
    with _submit_lock():
        # Jobs already queued or running hold their pin too: free VRAM is what is
        # left after the probe, and the reservation is what earlier jobs took.
        reserved = reserved_vram_mib() if (need and vram_free_mib is not None) else 0
        if need and vram_free_mib is not None and need > vram_free_mib - reserved:
            if not force:
                msg = "%s needs %d MiB VRAM, %d MiB free" % (entry_id, need, vram_free_mib)
                if reserved:
                    msg += ", %d MiB already reserved by queued/running jobs" % reserved
                return {"ok": False,
                        "error": msg + " — free the card or pass force",
                        "vram_mib": need, "vram_free_mib": vram_free_mib,
                        "vram_reserved_mib": reserved}
            vram_forced = True
        merged = dict(entry.get("defaults") or {})
        merged.update(params or {})
        job_id = new_job_id()
        log = jobs_dir() / (job_id + ".log")
        log.parent.mkdir(parents=True, exist_ok=True)
        job = {
            "id": job_id,
            "entry": entry["id"],
            "kind": entry["kind"],
            "title": entry["title"],
            "adapter": adapter,
            "repo": entry.get("repo"),
            "prompt": prompt,
            "params": merged,
            "status": "queued",
            "created_at": time.time(),
            "started_at": None,
            "ended_at": None,
            "seconds": None,
            "phase": None,
            "pid": None,
            "output": None,
            "vram_peak_mib": None,
            "vram_mib": need,
            "vram_forced": vram_forced,
            "error": None,
            "log": log.name,
        }
        write_job(job)
        _reap_children()
        with open(log, "ab") as lf:
            _CHILDREN[job_id] = subprocess.Popen(
                [python, "-m", "media.runner", job_id],
                cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=lf, stderr=lf,
                start_new_session=True,
            )
    return {"ok": True, "job": job}


def cancel_job(job_id: str) -> dict:
    job = get_job(job_id)
    if job is None:
        return {"ok": False, "error": "no such job: %s" % job_id}
    if job.get("status") in ("done", "failed", "cancelled"):
        return {"ok": True, "job": job, "note": "already %s" % job.get("status")}
    pid = job.get("pid")
    if pid:
        try:
            os.kill(int(pid), signal.SIGTERM)
        except OSError:
            pass
    job["status"] = "cancelled"
    job["ended_at"] = time.time()
    write_job(job)
    return {"ok": True, "job": job}
