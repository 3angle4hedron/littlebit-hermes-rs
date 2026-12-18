#!/usr/bin/env python3
"""Runtime lifecycle manager for Linux (Vulkan + AVX2) & Galaxy S25 Ultra (ARMv8.6-i8mm + Vulkan/ADB),
plus REA static verification for compiled binaries and GGUF models.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any

from hardware import assess_model_fit, detect_linux_host, detect_s25_ultra
from catalog import PROJECT_ROOT, scan_local_models, verify_gguf_with_rea

LINUX_BIN_DIR = PROJECT_ROOT / "dist" / "linux-x86_64"
ANDROID_CPU_DIR = PROJECT_ROOT / "dist" / "android-s25-ultra"
ANDROID_VK_DIR = PROJECT_ROOT / "dist" / "android-s25-ultra-vulkan"
STATE_FILE = PROJECT_ROOT / "hub" / "runtime_state.json"
LOG_DIR = PROJECT_ROOT / "hub" / "logs"

# LITTLEBIT_BIN points at a llama-server built anywhere; its directory wins.
_env_bin = os.environ.get("LITTLEBIT_BIN", "").strip()
LINUX_BIN_DIR = Path(_env_bin).expanduser().parent if _env_bin else PROJECT_ROOT / "dist" / "linux-x86_64"
IS_WINDOWS = os.name == "nt"


def server_binary() -> Path:
    """The llama-server this installation should launch.

    On Windows the console zip keeps the server beside app/ as llama\llama-server.exe
    and ships no dist/linux-x86_64, so those locations are checked before the Linux one.
    """
    env_bin = os.environ.get("LITTLEBIT_BIN", "").strip()
    if env_bin:
        return Path(env_bin).expanduser()
    if IS_WINDOWS:
        for cand in (PROJECT_ROOT.parent / "llama" / "llama-server.exe",
                     PROJECT_ROOT / "llama" / "llama-server.exe",
                     PROJECT_ROOT / "dist" / "windows-x86_64" / "llama-server.exe"):
            if cand.is_file():
                return cand
    return LINUX_BIN_DIR / "llama-server"

def default_linux_port() -> int:
    """The local API port, read at call time ($LITTLEBIT_API_PORT, else 11435).

    As a module constant this froze whatever the environment said at import;
    a console or a test that sets the variable afterwards kept probing the old
    port, which is the drift every other module in this repo already avoids.
    """
    try:
        return int(os.environ.get("LITTLEBIT_API_PORT") or "11435")
    except ValueError:
        return 11435


def default_android_port() -> int:
    """The ADB-forwarded Android port, read at call time ($LITTLEBIT_ANDROID_PORT, else 11436)."""
    try:
        return int(os.environ.get("LITTLEBIT_ANDROID_PORT") or "11436")
    except ValueError:
        return 11436


def _load_state() -> dict[str, Any]:
    if STATE_FILE.is_file():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            pass
    return {}


def _save_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(STATE_FILE)


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if IS_WINDOWS:
        # os.kill(pid, 0) is NOT a probe on Windows: it calls TerminateProcess and
        # would kill the very server /api/status was asked about.
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _probe_http(url: str, timeout: float = 2.0) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            raw = r.read().decode("utf-8", errors="replace")
            try:
                return json.loads(raw)
            except Exception:
                return {"status": "ok", "body": raw[:200]}
    except Exception:
        return None


def resolve_model_path(model_spec: str) -> Path | None:
    p = Path(model_spec).expanduser()
    if p.is_file():
        return p.resolve()
    for m in scan_local_models():
        if model_spec in (m["name"], m["filename"], m["path"]) or model_spec.lower() in m["filename"].lower():
            return Path(m["path"])
    return None


def _owns_port(port: int) -> bool:
    """True only when a server we recorded is alive on this port."""
    srv = _load_state().get("linux_server") or {}
    return _pid_alive(srv.get("pid")) and srv.get("port") in (None, port)


def _reap_port(port: int) -> bool:
    """Kill processes named llama-server that match this port. Returns True if one died.

    Identity is checked against the resolved executable path, never against the
    raw command line, so an unrelated shell is not collateral damage.
    """
    if IS_WINDOWS:
        return False  # no pgrep, no /proc; stop_server terminates the recorded pid
    try:
        out = subprocess.run(["pgrep", "-f", "--", f"--port {port}"],
                             capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return False
    killed = False
    for token in out.split():
        if not token.isdigit():
            continue
        pid = int(token)
        try:
            if Path(f"/proc/{pid}/exe").resolve().name != "llama-server":
                continue
            os.kill(pid, signal.SIGTERM)
        except OSError:
            continue
        for _ in range(25):
            if not _pid_alive(pid):
                break
            time.sleep(0.1)
        if _pid_alive(pid):
            try:
                os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            except OSError:
                pass
        killed = True
    return killed


def get_server_status(port: int | None = None) -> dict[str, Any]:
    """Report what this installation started, and separately what is merely listening.

    A healthy endpoint on the port is not proof of ownership: another tool, a
    second checkout, or a colleague's server answers the same way. So `running`
    means "a process we recorded is alive", and anything else that answers is
    reported as `foreign` with its model id, never adopted as ours.
    """
    port = default_linux_port() if port is None else port
    st = _load_state()
    srv = st.get("linux_server") or {}
    pid = srv.get("pid")
    alive = _pid_alive(pid)
    owns_port = _owns_port(port)
    p = srv.get("port") or port
    health = _probe_http(f"http://127.0.0.1:{p}/health")
    models = _probe_http(f"http://127.0.0.1:{p}/v1/models")
    loaded = [m.get("id") for m in (models or {}).get("data", [])] if isinstance(models, dict) else []

    foreign = False
    foreign_alias = ""
    if health and not owns_port:
        foreign = True
        foreign_alias = loaded[0] if loaded else ""
        health = None  # do not present another process's health as ours

    android_srv = st.get("android_server") or {}
    ap = android_srv.get("port") or default_android_port()
    android_health = _probe_http(f"http://127.0.0.1:{ap}/health")
    android_alive = _pid_alive(android_srv.get("pid"))
    return {
        "linux": {
            "running": bool(owns_port),
            "foreign": foreign,
            "foreign_alias": foreign_alias,
            "pid": pid if alive else None,
            "port": p,
            "base_url": f"http://127.0.0.1:{p}/v1",
            "model_path": srv.get("model_path", ""),
            "draft_model_path": srv.get("draft_model_path", ""),
            "alias": srv.get("alias", ""),
            "flags": srv.get("flags", {}),
            "health": health,
            "loaded_models": loaded if owns_port else [],
            "log_file": srv.get("log_file", ""),
        },
        "s25_ultra_bridge": {
            "running": bool(android_alive),
            "foreign": bool(android_health and not android_alive),
            "port": ap,
            "base_url": f"http://127.0.0.1:{ap}/v1",
            "model_name": android_srv.get("model_name", ""),
            "health": android_health if android_alive else None,
        },
    }


def stop_server(port: int | None = None) -> dict[str, Any]:
    port = default_linux_port() if port is None else port
    st = _load_state()
    srv = st.get("linux_server") or {}
    pid = srv.get("pid")
    stopped = False
    # Only touch the recorded process when it is the one on this port; a second
    # server on another port must never be collateral.
    same_port = srv.get("port") in (None, port)
    if same_port and _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
            for _ in range(25):
                if not _pid_alive(pid):
                    break
                time.sleep(0.1)
            if _pid_alive(pid):
                os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            stopped = True
        except Exception as e:
            return {"ok": False, "error": str(e)}
    # Reap an orphaned llama-server still bound to this port, so model swaps do
    # not hit EADDRINUSE. The match is verified against /proc/<pid>/exe: a
    # `pkill -f` pattern would also kill any shell whose command line happens to
    # mention the binary and the port.
    if _reap_port(port):
        stopped = True
        time.sleep(0.4)
    st["linux_server"] = {} if same_port else srv
    _save_state(st)
    return {"ok": True, "stopped": stopped, "pid": pid}


def start_server(
    model: str,
    *,
    port: int | None = None,
    host: str = "127.0.0.1",
    alias: str | None = None,
    ngl: int | None = None,
    threads: int | None = None,
    ctx: int | None = None,
    cache_type: str | None = None,
    draft_model: str | None = None,
    wait_ready_s: float = 30.0,
    force: bool = False,
) -> dict[str, Any]:
    """Start the LittleBit-patched llama-server with auto-tuned RTX 3060 Ti Vulkan + AVX2 flags.

    Refuses to displace a server this installation did not start unless
    `force=True` — killing a colleague's or another checkout's process because
    it happens to hold the port is not something to do silently.
    """
    port = default_linux_port() if port is None else port
    model_path = resolve_model_path(model)
    if not model_path:
        return {"ok": False, "error": f"Model not found locally: {model}. Download it first with littlebit_download."}

    server_bin = server_binary()
    if not server_bin.is_file():
        return {"ok": False, "error": f"Runtime binary missing: {server_bin}"}

    if not force and _probe_http(f"http://127.0.0.1:{port}/health") and not _owns_port(port):
        other = get_server_status(port)["linux"].get("foreign_alias") or "an unidentified process"
        return {
            "ok": False,
            "error": f"Port {port} is already served by {other}, which this installation did not start.",
            "hint": f"Stop it first, choose another port (--port), or pass --force to replace it.",
            "port": port,
        }

    # Stop any previous instance on THIS port cleanly (other ports untouched)
    stop_server(port)

    linux_dev = detect_linux_host()
    # Account for multi-shard GGUFs (e.g. *-00001-of-00002.gguf) so sizing reflects total bytes
    total_bytes = model_path.stat().st_size
    if "-00001-of-" in model_path.name:
        prefix = model_path.name.split("-00001-of-")[0]
        total_bytes = sum(p.stat().st_size for p in model_path.parent.glob(f"{prefix}-*-of-*.gguf"))
    fit = assess_model_fit(total_bytes, linux_dev, is_littlebit="littlebit" in model_path.name.lower())
    rec = fit["recommended_flags"]

    lname = model_path.name.lower()
    is_massive_moe = any(k in lname for k in ("qwen4", "a3b", "a4b", "a10b", "moe")) and (total_bytes > linux_dev.vram_free_mib * 1024 * 1024)

    use_ngl = (99 if is_massive_moe else rec["ngl"]) if ngl is None else ngl
    use_threads = rec["threads"] if threads is None else threads
    if use_threads < 1:  # Windows: the /proc-based host probe reports 0 cores
        use_threads = os.cpu_count() or 4
    use_ctx = rec["ctx"] if ctx is None else ctx
    use_kv = cache_type or rec["cache_type_k"]
    model_alias = alias or model_path.stem
    if total_bytes > 10 * 1024 * 1024 * 1024 and wait_ready_s < 120.0:
        wait_ready_s = 120.0

    cmd = [
        str(server_bin),
        "-m", str(model_path),
        "--alias", model_alias,
        "--host", host,
        "--port", str(port),
        "-ngl", str(use_ngl),
        "-t", str(use_threads),
        "-c", str(use_ctx),
        "-ctk", use_kv,
        "-ctv", use_kv,
        "-fa", "on",
        "--jinja",
        "--metrics",
    ]
    if is_massive_moe:
        # Keep attention + KV cache + 2GiB hot MoE cache in RTX 3060 Ti 8GB VRAM, sparse experts/PLE in 31GB RAM!
        cmd.extend(["--cpu-moe", "--moe-cache-mib", "2048", "--fit", "on"])
    if not rec["repack"]:
        cmd.append("--no-repack")

    draft_path_str = ""
    if draft_model:
        dp = resolve_model_path(draft_model)
        if dp:
            draft_path_str = str(dp)
            cmd.extend(["--model-draft", draft_path_str, "--draft-max", "8", "-ngld", str(use_ngl)])

    if IS_WINDOWS:
        # CPU-only portable build: the Vulkan/KV-cache/repack flags above are
        # Linux-only. Keep the command to what the Windows server accepts.
        cmd = [
            str(server_bin), "-m", str(model_path), "--alias", model_alias,
            "--host", host, "--port", str(port),
            "-t", str(use_threads), "-c", str(use_ctx),
        ]

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"llama-server-{port}.log"
    fh = open(log_file, "wb")
    popen_kwargs: dict[str, Any] = {"stdout": fh, "stderr": subprocess.STDOUT}
    if IS_WINDOWS:
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **popen_kwargs)
    fh.close()

    st = _load_state()
    st["linux_server"] = {
        "pid": proc.pid,
        "port": port,
        "host": host,
        "model_path": str(model_path),
        "draft_model_path": draft_path_str,
        "alias": model_alias,
        "cmd": cmd,
        "flags": {
            "ngl": use_ngl, "threads": use_threads, "ctx": use_ctx,
            "kv_cache": use_kv, "flash_attn": True, "repack": rec["repack"],
        },
        "fit_tier": fit["tier"],
        "log_file": str(log_file),
        "started_at": int(time.time()),
    }
    _save_state(st)

    deadline = time.time() + wait_ready_s
    health = None
    while time.time() < deadline:
        if not _pid_alive(proc.pid):
            tail = log_file.read_text(errors="replace")[-1200:]
            return {"ok": False, "error": "llama-server exited early", "log_tail": tail}
        health = _probe_http(f"http://127.0.0.1:{port}/health", timeout=1.5)
        if isinstance(health, dict) and health.get("status") == "ok":
            break
        time.sleep(0.4)

    # Never report success on a timeout: a process that is alive but never
    # answered /health is not a running server.
    if not (isinstance(health, dict) and health.get("status") == "ok"):
        tail = log_file.read_text(errors="replace")[-1200:]
        return {
            "ok": False,
            "error": f"llama-server did not answer /health within {wait_ready_s:.0f}s",
            "pid": proc.pid,
            "port": port,
            "log_tail": tail,
        }

    return {
        "ok": True,
        "pid": proc.pid,
        "base_url": f"http://127.0.0.1:{port}/v1",
        "alias": model_alias,
        "model_path": str(model_path),
        "draft_model_path": draft_path_str,
        "fit": fit,
        "health": health,
        "log_file": str(log_file),
    }


def benchmark_model(model: str, *, ngl: int | None = None, threads: int | None = None) -> dict[str, Any]:
    model_path = resolve_model_path(model)
    if not model_path:
        return {"ok": False, "error": f"Model not found: {model}"}
    lb_bin = LINUX_BIN_DIR / "littlebit"
    linux_dev = detect_linux_host()
    fit = assess_model_fit(model_path.stat().st_size, linux_dev)
    use_ngl = fit["recommended_flags"]["ngl"] if ngl is None else ngl
    use_threads = fit["recommended_flags"]["threads"] if threads is None else threads
    cmd = [str(lb_bin), "bench", str(model_path), "-ngl", str(use_ngl), "-t", str(use_threads)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    return {
        "ok": r.returncode == 0,
        "cmd": " ".join(cmd),
        "stdout": r.stdout.strip(),
        "stderr": r.stderr.strip(),
        "ngl": use_ngl,
        "threads": use_threads,
    }


def _android_bin_dir(prefer_vulkan: bool = False) -> Path:
    if prefer_vulkan and (ANDROID_VK_DIR / "littlebit").is_file():
        return ANDROID_VK_DIR
    return ANDROID_CPU_DIR


def android_status() -> dict[str, Any]:
    dev = detect_s25_ultra(probe_adb=True)
    cpu_bins = sorted(p.name for p in ANDROID_CPU_DIR.iterdir()) if ANDROID_CPU_DIR.is_dir() else []
    vk_bins = sorted(p.name for p in ANDROID_VK_DIR.iterdir()) if ANDROID_VK_DIR.is_dir() else []
    return {
        "device": dev.to_dict(),
        "android_cpu_i8mm_bins": cpu_bins,
        "android_vulkan_bins": vk_bins,
        "cpu_dir": str(ANDROID_CPU_DIR),
        "vulkan_dir": str(ANDROID_VK_DIR),
    }


def android_deploy(model: str | None = None, *, action: str = "bench", port: int | None = None,
                   prefer_vulkan: bool = False, prompt: str = "Explain quantum computing in two sentences.") -> dict[str, Any]:
    port = default_android_port() if port is None else port
    dev = detect_s25_ultra(probe_adb=True)
    if not dev.adb_connected:
        return {
            "ok": False,
            "error": (
                "No Android device detected over adb. Connect your Samsung Galaxy S25 Ultra with USB Debugging "
                "(or Wireless Debugging via `adb pair` / `adb connect`), then retry — or copy "
                f"{ANDROID_CPU_DIR} directly into Termux on the S25 Ultra using android-bundle/s25_termux_install.sh."
            ),
            "offline_bundle": str(PROJECT_ROOT / "android-bundle"),
        }
    serial = dev.adb_serial
    bdir = _android_bin_dir(prefer_vulkan=prefer_vulkan)
    remote_dir = "/data/local/tmp/littlebit"
    subprocess.run(["adb", "-s", serial, "shell", f"mkdir -p {remote_dir}"], check=True)
    for fname in ("littlebit", "llama-server", "liblittlebit.so"):
        src = bdir / fname
        if src.is_file():
            subprocess.run(["adb", "-s", serial, "push", str(src), f"{remote_dir}/{fname}"], check=True, capture_output=True)
    subprocess.run(["adb", "-s", serial, "shell", f"chmod 755 {remote_dir}/littlebit {remote_dir}/llama-server"], check=True)

    remote_model = ""
    if model:
        mp = resolve_model_path(model)
        if not mp:
            return {"ok": False, "error": f"Local model not found: {model}"}
        remote_model = f"{remote_dir}/{mp.name}"
        local_sz = str(mp.stat().st_size)
        rem_sz = subprocess.run(
            ["adb", "-s", serial, "shell", f"stat -c %s '{remote_model}' 2>/dev/null || echo 0"],
            capture_output=True, text=True
        ).stdout.strip()
        if rem_sz != local_sz:
            subprocess.run(["adb", "-s", serial, "push", str(mp), remote_model], check=True, capture_output=True)

        fit = assess_model_fit(mp.stat().st_size, dev)
        rec = fit["recommended_flags"]
        repack_flag = "" if rec["repack"] else "--no-repack"
        if action == "bench":
            r = subprocess.run(
                ["adb", "-s", serial, "shell",
                 f"cd {remote_dir} && LD_LIBRARY_PATH=. ./littlebit bench '{mp.name}' -t {rec['threads']} {repack_flag}"],
                capture_output=True, text=True, timeout=300,
            )
            return {"ok": r.returncode == 0, "serial": serial, "fit": fit, "stdout": r.stdout, "stderr": r.stderr}
        if action == "run":
            safe_p = prompt.replace("'", "'\"'\"'")
            r = subprocess.run(
                ["adb", "-s", serial, "shell",
                 f"cd {remote_dir} && LD_LIBRARY_PATH=. ./littlebit run '{mp.name}' -t {rec['threads']} {repack_flag} -p '{safe_p}' -n 64"],
                capture_output=True, text=True, timeout=300,
            )
            return {"ok": r.returncode == 0, "serial": serial, "fit": fit, "stdout": r.stdout, "stderr": r.stderr}
        if action == "serve":
            subprocess.run(["adb", "-s", serial, "shell", "pkill -f llama-server || true"], capture_output=True)
            srv_cmd = (
                f"cd {remote_dir} && LD_LIBRARY_PATH=. ./llama-server "
                f"-m '{mp.name}' --host 127.0.0.1 --port {port} -t {rec['threads']} "
                f"-c {rec['ctx']} -ctk {rec['cache_type_k']} -ctv {rec['cache_type_v']} -fa on {repack_flag} --jinja "
                f"> {remote_dir}/server.log 2>&1 </dev/null"
            )
            subprocess.Popen(["adb", "-s", serial, "shell", "-T", srv_cmd],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            time.sleep(2.0)
            subprocess.run(["adb", "-s", serial, "forward", f"tcp:{port}", f"tcp:{port}"], check=True)
            st = _load_state()
            st["android_server"] = {"serial": serial, "port": port, "model_name": mp.name, "started_at": int(time.time())}
            _save_state(st)
            return {
                "ok": True,
                "serial": serial,
                "base_url": f"http://127.0.0.1:{port}/v1",
                "remote_model": remote_model,
                "fit": fit,
            }

    return {"ok": True, "serial": serial, "pushed_binaries_from": str(bdir), "remote_dir": remote_dir}


def rea_verify_artifact(target: str) -> dict[str, Any]:
    """Run REA static verification on a GGUF/safetensors model or Linux/Android ELF binary."""
    p = Path(target).expanduser()
    if not p.exists():
        # Allow short aliases: linux, android, or local model name
        if target in ("linux", "linux-x86_64"):
            p = LINUX_BIN_DIR / "liblittlebit.so.0.1.0"
        elif target in ("android", "s25", "s25-ultra"):
            p = ANDROID_CPU_DIR / "liblittlebit.so"
        else:
            mp = resolve_model_path(target)
            if mp:
                p = mp
    if not p.exists():
        return {"ok": False, "error": f"Target not found: {target}"}

    real_p = p.resolve()
    suf = real_p.suffix.lower()
    if suf in (".gguf", ".safetensors"):
        res = verify_gguf_with_rea(real_p)
        return {"ok": bool(res.get("verified")), "kind": "model", "path": str(real_p), **res}

    # ELF binary verification via REA inspect-elf-notes + inspect-native-exports
    out_summary: dict[str, Any] = {"ok": True, "kind": "elf_binary", "path": str(real_p)}
    for op, key in (("inspect-elf-notes", "elf_notes"), ("inspect-native-exports", "native_exports")):
        try:
            raw = subprocess.check_output(
                ["npx", "-y", "rea-agents@6.8.0", op, str(real_p), "--format", "json"],
                text=True, timeout=45, stderr=subprocess.DEVNULL,
            )
            data = json.loads(raw)
            norm = data.get("normalized_result") or {}
            art = norm.get("artifact") or {}
            entry: dict[str, Any] = {
                "evidence_id": data.get("evidence_id", ""),
                "sha256": art.get("sha256", ""),
                "bytes": art.get("bytes", 0),
                "format": norm.get("format", ""),
                "architecture": norm.get("architecture", ""),
                "bits": norm.get("bits"),
            }
            if "exports" in norm:
                entry["export_count"] = len(norm["exports"])
                entry["sample_exports"] = [e.get("name") for e in norm["exports"][:12]]
            if "notes" in norm:
                entry["note_count"] = len(norm["notes"])
            out_summary[key] = entry
        except Exception as e:
            out_summary[key] = {"error": str(e)}
    return out_summary


# ---------------------------------------------------------------------------
# Command line interface
#
#   python3 hub/runtime_mgr.py start <model> [--port 11435]
#   python3 hub/runtime_mgr.py stop  [--port 11435]
#   python3 hub/runtime_mgr.py status
#   python3 hub/runtime_mgr.py verify <artifact>
#
# Exits non-zero when the requested action did not succeed, so shell callers
# and CI can tell the difference between "started" and "quietly did nothing".
# ---------------------------------------------------------------------------
def _cli(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(
        prog="runtime_mgr.py",
        description="Lifecycle manager for the LittleBit llama-server runtime.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("start", help="start llama-server on a model")
    sp.add_argument("model", help="model path or name under models/")
    sp.add_argument("--port", type=int, default=default_linux_port(), help="listen port (default 11435)")
    sp.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    sp.add_argument("--alias", default=None, help="model name clients pass (default: model stem)")
    sp.add_argument("--ngl", type=int, default=None, help="GPU layers to offload (default: auto from VRAM)")
    sp.add_argument("--threads", type=int, default=None, help="CPU threads (default: auto from CPU)")
    sp.add_argument("--ctx", type=int, default=None, help="context window (default: auto from VRAM)")
    sp.add_argument("--draft-model", default=None, help="speculative-decoding draft GGUF")
    sp.add_argument("--wait", type=float, default=90.0, help="seconds to wait for /health")
    sp.add_argument("--force", action="store_true",
                    help="replace whatever is already serving on the port, even if we did not start it")

    tp = sub.add_parser("stop", help="stop the recorded server")
    tp.add_argument("--port", type=int, default=default_linux_port())

    sub.add_parser("status", help="print runtime state as JSON")

    vp = sub.add_parser("verify", help="REA-verify a GGUF or ELF artifact")
    vp.add_argument("path")

    args = ap.parse_args(argv)

    if args.cmd == "start":
        res = start_server(
            args.model, port=args.port, host=args.host, alias=args.alias,
            ngl=args.ngl, threads=args.threads, ctx=args.ctx,
            draft_model=args.draft_model, wait_ready_s=args.wait, force=args.force,
        )
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "stop":
        res = stop_server(args.port)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "status":
        print(json.dumps(get_server_status(), indent=2))
        return 0

    if args.cmd == "verify":
        res = rea_verify_artifact(args.path)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
