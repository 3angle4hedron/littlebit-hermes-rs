#!/usr/bin/env python3
"""make demo — the claim twice: what it refuses, and what it executes.

Half one needs nothing installed: three work-shaped prompts go through the real
Abstain-First router and come back refused, with the reason and the escalation
(scripts/abstain_evidence.py, the same run the README's terminal clip shows).

Half two needs a trained arm on disk. When one is found, a throwaway
llama-server is started on a free port, scripts/eval_skills.py grades the
support-triage pack's own three cases against it, and the server is stopped
again. The eval cases are the skill's own — three of them is a smoke test, not
a benchmark — and the output says so.

    python3 scripts/demo.py                    # both halves if a model is present
    python3 scripts/demo.py --no-execute       # refusals only
    python3 scripts/demo.py --model <gguf>     # name the trained arm yourself

Exit codes: 0 the refusal half passed (and the execute half, if run, passed),
1 either half failed, 2 usage error.
"""
from __future__ import annotations

import argparse
import glob
import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ABSTAIN = ROOT / "scripts" / "abstain_evidence.py"
EVAL = ROOT / "scripts" / "eval_skills.py"
RUNTIME_MGR = ROOT / "hub" / "runtime_mgr.py"
PACK = ROOT / "packs" / "support-triage.json"

# A trained arm, not the base model: the base Qwen3 GGUF answers but has no
# mastered skill, so the gate would abstain on every prompt and the half would
# show nothing. These are the names a trained support-triage arm lands under.
DEMO_MODEL_GLOBS = (
    "models/*customer-suppor*/*-q4_k_m.gguf",
    "models/*support-triage*/*-q4_k_m.gguf",
    "models/demo/*.gguf",
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def find_demo_model(explicit: str | None = None) -> Path | None:
    """A trained GGUF to execute against, or None. Explicit path wins, then env, then layout."""
    for candidate in (explicit, os.environ.get("LITTLEBIT_DEMO_MODEL")):
        if candidate:
            p = Path(candidate).expanduser()
            return p if p.is_file() else None
    for pattern in DEMO_MODEL_GLOBS:
        hits = sorted(glob.glob(str(ROOT / pattern)))
        if hits:
            return Path(hits[0])
    return None


def run_abstain() -> int:
    print("== 1/2 what it refuses — no model, no weights, no server", flush=True)
    proc = subprocess.run([sys.executable, str(ABSTAIN)], cwd=str(ROOT))
    return proc.returncode


def run_execute(model: Path, port: int) -> int:
    print(f"== 2/2 what it executes — trained arm: {model.relative_to(ROOT) if model.is_relative_to(ROOT) else model}", flush=True)
    start = subprocess.run(
        [sys.executable, str(RUNTIME_MGR), "start", str(model), "--port", str(port), "--wait", "90"],
        cwd=str(ROOT), capture_output=True, text=True,
    )
    try:
        if start.returncode != 0:
            print(f"  could not start llama-server on :{port}: {(start.stderr or start.stdout).strip()[-300:]}")
            return 1
        ev = subprocess.run(
            [sys.executable, str(EVAL), "--pack", str(PACK), "--server", f"http://127.0.0.1:{port}"],
            cwd=str(ROOT), capture_output=True, text=True,
        )
        print(ev.stdout.rstrip())
        if ev.stderr.strip():
            print(ev.stderr.rstrip(), file=sys.stderr)
        return ev.returncode
    finally:
        subprocess.run([sys.executable, str(RUNTIME_MGR), "stop", "--port", str(port)],
                       cwd=str(ROOT), capture_output=True, text=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Watch the abstain gate refuse, then watch a trained skill execute.")
    ap.add_argument("--model", default=None, help="trained GGUF to execute against")
    ap.add_argument("--no-execute", action="store_true", help="refusal half only (no model needed)")
    ap.add_argument("--port", type=int, default=None, help="port for the throwaway llama-server")
    args = ap.parse_args(argv)

    rc = run_abstain()
    if rc != 0:
        print("  refusal half FAILED — the gate did not refuse every prompt", file=sys.stderr)
        return 1
    if args.no_execute:
        return 0

    model = find_demo_model(args.model)
    if model is None:
        print("== 2/2 what it executes — skipped: no trained arm on this machine")
        print("  Fetch a base model and train one:  make model   (then the trainer in the console)")
        print("  Or point the demo at an existing arm:  make demo LITTLEBIT_DEMO_MODEL=/path/to/arm.gguf")
        print("  The three abstain prompts above needed no model because the gate is not a model call.")
        return 0

    ev = run_execute(model, args.port or _free_port())
    if ev != 0:
        print("  execute half FAILED — see the per-case lines above", file=sys.stderr)
        return 1
    print("== demo: refused what it was not trained on, executed what it was")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
