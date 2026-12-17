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
    python3 scripts/demo.py --fetch            # download the demo arm (378 MiB) first

Exit codes: 0 the refusal half passed (and the execute half, if run, passed),
1 either half failed, 2 usage error.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import os
import socket
import subprocess
import sys
import tarfile
import urllib.request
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


# The trained support-triage arm, published as a release asset so a stranger can
# see the executing half without training one first. 378 MiB, sha256 pinned: the
# same file the demo key printed in the README was measured against.
ARM_NAME = "fast-local-customer-suppor-qwen3-06b-q4_k_m.gguf"
ARM_URL = ("https://github.com/hunterlaidlawwork/littlebit-hermes/releases/download/"
           "v0.1.3/" + ARM_NAME)
ARM_SHA = "6033c7db7b65e60dc2fdbcd781aa757514078beb7c202d806cda60a93049619a"
ARM_BYTES = 396704608
ARM_DEST = ROOT / "models" / "demo" / ARM_NAME


def fetch_arm(dest: Path = ARM_DEST, url: str = ARM_URL, sha: str = ARM_SHA) -> Path:
    """Download the demo arm to dest after checking its sha256. Returns dest."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    print(f"  downloading {url}", flush=True)
    h = hashlib.sha256()
    got = 0
    with urllib.request.urlopen(url) as r, open(part, "wb") as out:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if got % (32 << 20) < (1 << 20):
                print(f"    {got / 1048576:.0f} MiB", flush=True)
    if h.hexdigest() != sha:
        part.unlink(missing_ok=True)
        raise SystemExit(f"  sha256 mismatch: got {h.hexdigest()}, expected {sha}")
    os.replace(part, dest)
    print(f"  sha256 verified: {sha}  ({got} bytes)", flush=True)
    return dest


# The Linux x86_64 llama-server prebuilt (with the LittleBit patch), same asset
# scripts/install.sh uses. Fetched by `make demo --fetch` when it is missing, so a
# clean clone can go from `git clone` to a passing executing half in one command.
RUNTIME_NAME = "llama-server-linux-x86_64.tar.gz"
RUNTIME_URL = ("https://github.com/hunterlaidlawwork/littlebit-hermes/releases/download/"
               "v0.1.3/" + RUNTIME_NAME)
RUNTIME_SHA = "596acc7713ac7ac26dc495a27c1e011094d5f2709a0a97b96b64f7f3a8ee9f34"
RUNTIME_DIR = ROOT / "dist" / "linux-x86_64"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_runtime(dest_dir: Path = RUNTIME_DIR, url: str = RUNTIME_URL,
                  sha: str = RUNTIME_SHA) -> Path:
    """Download the prebuilt llama-server, verify the tarball, unpack only the two files.

    `dist/` is gitignored, so a fresh clone has no binary and the executing half
    cannot start a server. Only `llama-server` and `SHA256SUMS` are taken out of the
    archive, and the binary is re-hashed against the checksum file before it is used.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    binpath = dest_dir / "llama-server"
    if binpath.is_file():
        return binpath
    tmp = dest_dir / (RUNTIME_NAME + ".part")
    print(f"  downloading {url}", flush=True)
    h = hashlib.sha256()
    with urllib.request.urlopen(url) as r, open(tmp, "wb") as out:
        for chunk in iter(lambda: r.read(1 << 20), b""):
            out.write(chunk)
            h.update(chunk)
    if h.hexdigest() != sha:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"  sha256 mismatch for runtime: got {h.hexdigest()}, expected {sha}")
    sums_text = ""
    try:
        with tarfile.open(tmp) as tf:
            for member in tf.getmembers():
                name = os.path.basename(member.name)
                if not member.isfile() or name not in ("llama-server", "SHA256SUMS"):
                    continue
                data = tf.extractfile(member).read()
                if name == "llama-server":
                    binpath.write_bytes(data)
                else:
                    sums_text = data.decode("utf-8", "replace")
    finally:
        tmp.unlink(missing_ok=True)
    expected = ""
    for line in sums_text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == "llama-server":
            expected = parts[0]
    if not binpath.is_file() or (expected and _sha256_file(binpath) != expected):
        binpath.unlink(missing_ok=True)
        raise SystemExit("  unpacked llama-server does not match SHA256SUMS in the tarball")
    binpath.chmod(0o755)
    if sums_text:
        (dest_dir / "SHA256SUMS").write_text(sums_text, encoding="utf-8")
    print(f"  runtime verified: {sha}  -> {binpath}", flush=True)
    return binpath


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
    ap.add_argument("--fetch", action="store_true",
                    help="download the 378 MiB demo arm and, if missing, the 15 MB llama-server from the v0.1.3 release")
    args = ap.parse_args(argv)

    rc = run_abstain()
    if rc != 0:
        print("  refusal half FAILED — the gate did not refuse every prompt", file=sys.stderr)
        return 1
    if args.no_execute:
        return 0

    model = find_demo_model(args.model)
    if model is None and args.fetch:
        print("== no trained arm on disk — fetching the demo arm", flush=True)
        model = fetch_arm()
    if model is None:
        print("== 2/2 what it executes — skipped: no trained arm on this machine")
        print("  Fetch a base model and train one:  make model   (then the trainer in the console)")
        print("  Or point the demo at an existing arm:  make demo LITTLEBIT_DEMO_MODEL=/path/to/arm.gguf")
        print("  Or let it fetch the 378 MiB support-triage arm:  make demo --fetch")
        print("  The three abstain prompts above needed no model because the gate is not a model call.")
        return 0

    if not (RUNTIME_DIR / "llama-server").is_file():
        if args.fetch:
            print("== no llama-server binary on disk — fetching the Linux x86_64 prebuilt", flush=True)
            fetch_runtime()
        else:
            print("== 2/2 what it executes — skipped: llama-server is not built or downloaded")
            print("  One command sets up runtime + base model:  bash scripts/install.sh")
            print("  Or let the demo fetch the 15 MB prebuilt:   make demo --fetch")
            return 0

    ev = run_execute(model, args.port or _free_port())
    if ev != 0:
        print("  execute half FAILED — see the per-case lines above", file=sys.stderr)
        return 1
    print("== demo: refused what it was not trained on, executed what it was")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
