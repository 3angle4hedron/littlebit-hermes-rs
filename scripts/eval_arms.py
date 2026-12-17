#!/usr/bin/env python3
"""Run every pack's eval cases against its trained arm and print one total.

    python3 scripts/eval_arms.py [--packs support-triage,mimic-s25-phone] [--max-tokens 400]

For each pack it starts `llama-server` on the smallest free port it can find with
that pack's arm (models/<arm>/*.gguf), calls the same grading as
`eval_skills.py`, stops the server, and sums the result:

    total pass rate, median wall time per case, tokens in/out and the cloud cost
    of those tokens at $0.15/$0.60 per M.

An arm that is not on disk is reported as `no arm` and left out of the total —
never counted as a pass. Packs with an arm are the measurement; the rest of the
packs have no trained model in this checkout.
"""
from __future__ import annotations

import argparse
import json
import socket
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import eval_skills  # noqa: E402

# pack stem -> model directory under models/
ARMS = {
    "support-triage": "fast-local-customer-suppor-qwen3-06b",
    "mimic-s25-phone": "mimic-s25-tool",
    "sec-code-audit": "swarm-security-ops-sec-code-audit",
    "sec-log-watch": "swarm-security-ops-sec-log-watch",
    "sec-recon": "swarm-security-ops-sec-recon",
    "website-builder": "swarm-agency-dev-web-builder",
}

# packs whose cases expect a long generated page
BIG_TOKEN_PACKS = {"website-builder"}


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _arm_path(models_dir: Path, pack: str) -> Path | None:
    arm = ARMS.get(pack)
    if not arm:
        return None
    d = models_dir / arm
    if not d.is_dir():
        return None
    # prefer the small quantisation, fall back to any gguf that is not a LoRA
    cands = sorted(p for p in d.glob("*.gguf") if "lora" not in p.name)
    for p in cands:
        if "q4" in p.name:
            return p
    return cands[0] if cands else None


def _wait_health(port: int, timeout: float = 120.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
                if json.loads(r.read()).get("status") == "ok":
                    return True
        except Exception:
            time.sleep(0.5)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--packs-dir", default=str(ROOT / "packs"))
    ap.add_argument("--models-dir", default=str(ROOT / "models"))
    ap.add_argument("--packs", default="", help="comma-separated stems; default all with an arm")
    ap.add_argument("--max-tokens", type=int, default=400)
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()

    packs_dir = Path(args.packs_dir)
    models_dir = Path(args.models_dir)
    stems = [s.strip() for s in args.packs.split(",") if s.strip()] or sorted(ARMS)
    server_bin = ROOT / "dist" / "linux-x86_64" / "llama-server"
    if not server_bin.exists():
        print(f"missing {server_bin} — run `bash scripts/install.sh` or make runtime", file=sys.stderr)
        return 2

    total_n = total_pass = 0
    all_times: list[float] = []
    tin = tout = 0
    rows: list[tuple[str, int, int, float]] = []

    for stem in stems:
        pfile = packs_dir / f"{stem}.json"
        if not pfile.exists():
            print(f"  {stem:<20} no pack file")
            continue
        arm = _arm_path(models_dir, stem)
        if arm is None:
            print(f"  {stem:<20} no arm on disk — skipped")
            continue

        port = _free_port()
        log = open(f"/tmp/eval_arms_{stem}.log", "wb")
        proc = subprocess.Popen(
            [str(server_bin), "-m", str(arm), "--alias", "eval", "--host", "127.0.0.1",
             "--port", str(port), "-ngl", "99", "-t", str(args.threads), "-c", "4096", "--jinja"],
            stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            if not _wait_health(port):
                print(f"  {stem:<20} server did not come up — skipped")
                continue
            pack = json.loads(pfile.read_text(encoding="utf-8"))
            cases = pack.get("eval_cases") or []
            max_tok = 2600 if stem in BIG_TOKEN_PACKS else args.max_tokens
            passed = 0
            times: list[float] = []
            for case in cases:
                skill = case.get("skill_id") or (pack.get("skills") or [{}])[0].get("skill_id", "")
                system = eval_skills._system_prompt(pack, skill)
                resp, dt = eval_skills._post(f"http://127.0.0.1:{port}", "eval", system,
                                             case["prompt"], max_tok)
                choice = resp["choices"][0]
                reply = choice["message"].get("content") or ""
                usage = resp.get("usage") or {}
                tin += usage.get("prompt_tokens", 0)
                tout += usage.get("completion_tokens", 0)
                times.append(dt)
                all_times.append(dt)
                if choice.get("finish_reason") == "length" and not reply.strip():
                    ok, why = False, "truncated"
                else:
                    ok, why = eval_skills._grade(case, reply)
                passed += 1 if ok else 0
                print(f"  {'PASS' if ok else 'FAIL'}  {stem:<18} {case.get('name','?'):<26} {dt:5.2f}s  {why}")
            total_n += len(cases)
            total_pass += passed
            rows.append((stem, passed, len(cases), statistics.median(times) if times else 0.0))
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()
            log.close()

    cloud = tin / 1e6 * 0.15 + tout / 1e6 * 0.60
    print("\n== per skill")
    for stem, p, n, med in rows:
        print(f"   {stem:<20} {p}/{n}   median {med:.2f}s")
    print(f"\n== total: {total_pass}/{total_n} passed across {len(rows)} skills  |  "
          f"median {statistics.median(all_times) if all_times else 0:.2f}s  |  "
          f"tokens in {tin} out {tout}  |  cloud at $0.15/$0.60 per M: ${cloud:.5f}")
    return 0 if total_pass == total_n else 1


if __name__ == "__main__":
    sys.exit(main())
