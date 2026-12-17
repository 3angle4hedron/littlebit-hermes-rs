#!/usr/bin/env python3
"""Preflight report for A LittleBit Of Hermes.

Prints what is present, what is missing, and the exact command that fixes each
gap. Every line is a measurement taken right now — nothing here is assumed.

Exit codes: 0 = ready (warnings allowed), 1 = a blocker for the default path.

Stdlib only, so it runs before anything is installed.
"""
from __future__ import annotations

import glob
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("LITTLEBIT_ROOT") or Path(__file__).resolve().parent.parent)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
MIN_PY = (3, 10)
HUB_PORT = int(os.environ.get("LITTLEBIT_HUB_PORT", "11437"))
API_PORT = int(os.environ.get("LITTLEBIT_API_PORT", "11435"))

OK, WARN, BAD, HEAD = "  ok  ", " warn ", " fail ", "------"
blockers: list[str] = []


def line(status: str, label: str, detail: str = "", fix: str = "") -> None:
    print(f"[{status}] {label:<22} {detail}")
    if fix:
        print(f"         {'':<22} fix: {fix}")


def heading(text: str) -> None:
    print(f"\n{text}")
    print("-" * 74)


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def find_binary() -> Path | None:
    env = os.environ.get("LITTLEBIT_BIN")
    if env and Path(env).is_file():
        return Path(env)
    for cand in (
        ROOT / "dist" / "linux-x86_64" / "llama-server",
        ROOT / "runtime" / "build-linux" / "bin" / "llama-server",
        ROOT / "runtime" / "build-linux-vk" / "bin" / "llama-server",
    ):
        if cand.is_file():
            return cand
    return None


def models_dir() -> Path:
    """Local weights directory: LITTLEBIT_MODELS_DIR, then the checkout's models/."""
    env = os.environ.get("LITTLEBIT_MODELS_DIR")
    if env:
        p = Path(env).expanduser()
        return p / "models" if (p / "models").is_dir() else p
    return ROOT / "models"


def find_models() -> list[Path]:
    base = models_dir()
    found = []
    for pat in ("**/*.gguf", "*.gguf"):
        found.extend(Path(p) for p in glob.glob(str(base / pat), recursive=True))
    return sorted({p for p in found if p.is_file()}, key=lambda p: p.stat().st_size)


def main() -> int:
    print("A LittleBit Of Hermes — preflight")
    print(f"root: {ROOT}")

    heading("Interpreter")
    ver = sys.version_info[:3]
    if ver >= MIN_PY:
        line(OK, "python", f"{platform.python_version()} at {sys.executable}")
    else:
        line(BAD, "python", f"{platform.python_version()} is too old (need 3.10+)",
             "install Python 3.10+ or run: make setup")
        blockers.append("python")

    heading("Repository layout")
    required = ["hub/web_server.py", "hub/runtime_mgr.py", "hub/catalog.py",
                "reflex/__init__.py", "littlebit3/trainer.py", "packs", "start.sh"]
    missing = [r for r in required if not (ROOT / r).exists()]
    if missing:
        line(BAD, "source tree", f"missing {', '.join(missing)}", "re-clone the repository")
        blockers.append("layout")
    else:
        line(OK, "source tree", f"{len(required)} required paths present")

    try:
        from littlebit_version import __version__ as lb_version
        line(OK, "version", f"{lb_version} (littlebit_version.py; git tags must match)")
    except Exception:
        pass

    heading("Control plane")
    third_party = []
    for mod in ("numpy", "torch", "yaml", "requests"):
        try:
            __import__(mod)
            third_party.append(mod)
        except Exception:
            pass
    if third_party:
        line(OK, "stdlib runtime", f"console needs none; also importable: {', '.join(third_party)}")
    else:
        line(OK, "stdlib runtime", "console needs no third-party packages (none installed)")
    for label, port, env_name in (
        (f"port {HUB_PORT} (console)", HUB_PORT, "HUB"),
        (f"port {API_PORT} (API)", API_PORT, "API"),
    ):
        if port_free(port):
            line(OK, label, "free")
        else:
            line(WARN, label, "already in use — start.sh will reuse or replace it",
                 f"LITTLEBIT_{env_name}_PORT=11500 ./start.sh")
    try:
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:%d/api/status" % HUB_PORT, timeout=2) as r:
            line(OK, "console live", f"HTTP {r.status} at http://127.0.0.1:{HUB_PORT}")
    except Exception:
        line(WARN, "console live", "not running yet", "./start.sh")

    heading("Inference runtime")
    binary = find_binary()
    if binary:
        try:
            out = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=15)
            banner = (out.stdout + out.stderr).strip().splitlines()
            line(OK, "llama-server", f"{binary} ({banner[0][:48] if banner else 'no banner'})")
        except Exception as exc:  # noqa: BLE001
            line(WARN, "llama-server", f"{binary} exists but would not run: {exc}")
    else:
        line(BAD, "llama-server", "not built",
             "make runtime   (cmake + C++17 compiler, ~3 min cold)")
        blockers.append("runtime")

    heading("Models")
    models = find_models()
    env_model = os.environ.get("LITTLEBIT_MODEL")
    if env_model:
        ep = Path(env_model).expanduser()
        if ep.is_file():
            ep = ep.resolve()
            if all(m.resolve() != ep for m in models):
                models.insert(0, ep)
        else:
            line(WARN, "LITTLEBIT_MODEL", f"{env_model} does not exist")
    if models:
        for m in models[:6]:
            line(OK, m.parent.name, f"{m.name} — {m.stat().st_size / 2**20:.0f} MiB")
        if len(models) > 6:
            line(OK, "…", f"{len(models) - 6} more under models/")
    else:
        line(BAD, "weights", "no .gguf under models/",
             "make model   (Qwen3-0.6B Q4_K_M, 378 MiB, SHA-256 verified)")
        blockers.append("model")

    heading("Hardware")
    try:
        smi = shutil.which("nvidia-smi")
        if smi:
            q = subprocess.run([smi, "--query-gpu=name,memory.total", "--format=csv,noheader"],
                               capture_output=True, text=True, timeout=10)
            rows = [r for r in q.stdout.strip().splitlines() if r]
            line(OK, "nvidia GPU", rows[0] if rows else "nvidia-smi returned nothing")
        else:
            line(WARN, "nvidia GPU", "nvidia-smi not found — CPU or Vulkan path only")
    except Exception as exc:  # noqa: BLE001
        line(WARN, "nvidia GPU", f"probe failed: {exc}")
    if shutil.which("vulkaninfo"):
        line(OK, "vulkan", "vulkaninfo present")
    else:
        line(WARN, "vulkan", "vulkaninfo not found — GPU offload may still work via ggml",
             "apt install vulkan-tools")
    glslc = shutil.which("glslc") or next(
        (p for p in sorted(glob.glob(str(Path.home() / "Android/Sdk/ndk/*/shader-tools/linux-x86_64/glslc")))), None)
    if glslc:
        line(OK, "glslc", str(glslc))
    else:
        line(WARN, "glslc", "missing — Vulkan build will fail; CPU build still works",
             "apt install glslc, or GLSLC=/path/to/glslc make runtime")
    try:
        st = os.statvfs(str(ROOT))
        free_gb = st.f_bavail * st.f_frsize / 2**30
        line(OK if free_gb > 5 else WARN, "disk free", f"{free_gb:.0f} GiB at {ROOT}")
    except Exception:  # noqa: BLE001
        pass

    heading("Optional: GPU training stack")
    train_mods = {"torch": "torch", "transformers": "transformers", "datasets": "datasets",
                  "safetensors": "safetensors", "huggingface_hub": "huggingface_hub",
                  "numpy": "numpy", "yaml": "PyYAML", "accelerate": "accelerate"}
    have, absent = [], []
    for mod, pkg in train_mods.items():
        try:
            __import__(mod)
            have.append(mod)
        except Exception:
            absent.append(pkg)
    if not absent:
        line(OK, "training stack", f"all {len(train_mods)} modules import")
    else:
        line(WARN, "training stack", f"missing: {', '.join(absent)}",
             "pip install -r requirements-train.txt   (only needed to train, not to run)")

    heading("Summary")
    if blockers:
        print(f"  not ready: {', '.join(sorted(set(blockers)))}")
        print("  the console still runs stdlib-only via: ./start.sh --ui-only")
        return 1
    print("  ready: ./start.sh")
    print(f"  console: http://127.0.0.1:{HUB_PORT}   api: http://127.0.0.1:{API_PORT}/v1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
