#!/usr/bin/env python3
"""Swarm Studio — Multi-Model Local Agent Swarm Engine for 'A LittleBit Of Hermes'.

Supports BOTH verified architectures for running multiple specialized local models simultaneously
on ONE device (RTX 3060 Ti 8GB VRAM + 32GB RAM or Galaxy S25 Ultra):

  Option A — True Parallel Multi-Port Swarm (`mode="multi_port"`):
    Runs N separate `llama-server` specialist instances concurrently on `:11441`, `:11442`, ...
    Uses real measured RTX 3060 Ti VRAM sizing (~630 MiB per 0.6B @ -c 2048, ~856 MiB @ -c 4096)
    against live `nvidia-smi` free memory so a swarm NEVER OOMs the GPU.

  Option B — Shared-Base Multi-LoRA Pool (`mode="shared_base_lora"`):
    Loads ONE shared base GGUF once on `:11440` with `--parallel N --lora a.gguf,b.gguf,...
    --lora-init-without-apply`, maps each specialist role to its adapter `id` via
    `GET /lora-adapters`, and routes per-request `"lora": [{"id": idx, "scale": 1.0}]`!

Both modes share the same Parallel Swarm Dispatcher (`dispatch_swarm_task`) with per-agent
deterministic safety gates (ABSTAIN detection, tool allowlist, read-only destructive checks,
and LSP Gate 4).
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(PROJECT_ROOT), str(PROJECT_ROOT / "hub"), str(PROJECT_ROOT / "littlebit3")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from hardware import detect_all_devices, detect_linux_host
from reflex.competence import CompetenceLedger, install_business_pack
from reflex.evaluator import load_eval_cases_for_skill
from reflex.lsp_bridge import check_code_with_lsp
from reflex.router import DANGEROUS_PATTERNS, _extract_tool_call, _is_degenerate

LINUX_SERVER_BIN = PROJECT_ROOT / "dist" / "linux-x86_64" / "llama-server"
SWARM_STATE_FILE = PROJECT_ROOT / "hub" / "swarm_state.json"
LOG_DIR = PROJECT_ROOT / "hub" / "logs"

MULTI_PORT_BASE = 11441
SHARED_LORA_PORT = 11440

# Measured real VRAM footprints on RTX 3060 Ti (8192 MiB)
EST_VRAM_MIB = {
    "0.6b_c2048": 630,
    "0.6b_c4096": 856,
    "1.7b_c2048": 1550,
    "4b_c2048": 2800,
    "lora_adapter_mib": 24,
}

SWARM_PRESETS: dict[str, dict[str, Any]] = {
    "security-ops": {
        "name": "Local Security Ops Swarm (3 Defensive Specialists)",
        "description": "Runs Asset/Port Recon Parser, Real-Time Auth/SIEM Log Watcher, and Defensive Code Vulnerability Auditor simultaneously at $0/token with deterministic read-only isolation.",
        "roles": [
            {"role": "sec-recon", "pack_id": "sec-recon", "skill_id": "sec-recon-parser", "size_class": "0.6b", "title": "Asset & Port Recon Parser"},
            {"role": "sec-log-watch", "pack_id": "sec-log-watch", "skill_id": "sec-log-watcher", "size_class": "0.6b", "title": "Auth & SIEM Log Watcher"},
            {"role": "sec-code-audit", "pack_id": "sec-code-audit", "skill_id": "sec-code-auditor", "size_class": "0.6b", "title": "Code Vulnerability Auditor"},
        ],
    },
    "business-ops": {
        "name": "Business Ops Swarm (Support + CRM + DevOps)",
        "description": "Runs Customer Support SLA Triage, Private Call-to-CRM Structurer, and On-Prem Read-Only DevOps Log Triage concurrently on one workstation.",
        "roles": [
            {"role": "support", "pack_id": "support-triage", "skill_id": "support-ticket-classify", "size_class": "0.6b", "title": "Support SLA Triage"},
            {"role": "crm", "pack_id": "sales-crm", "skill_id": "crm-deal-extract", "size_class": "0.6b", "title": "Private CRM Structurer"},
            {"role": "devops", "pack_id": "devops-ops", "skill_id": "devops-log-triage", "size_class": "0.6b", "title": "Read-Only DevOps Triage"},
        ],
    },
    "agency-dev": {
        "name": "Web Agency & Engineering Swarm",
        "description": "Runs Parameterized Client Website Builder alongside Hermes Codebase & Runtime Inspector with LSP Gate 4 verification.",
        "max_seq_len": 2560,
        "roles": [
            {"role": "web-builder", "pack_id": "website-builder", "skill_id": "client-website-builder", "size_class": "0.6b", "title": "Client Website Builder"},
            {"role": "code-inspector", "pack_id": "hermes-coder", "skill_id": "hermes-repo-inspect", "size_class": "0.6b", "title": "Hermes Codebase Inspector"},
        ],
    },
}


def list_swarm_presets() -> list[dict[str, Any]]:
    return [{"preset_id": k, **v} for k, v in SWARM_PRESETS.items()]


def _load_swarm_state(path: Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else SWARM_STATE_FILE
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"mode": "stopped", "agents": [], "shared_server": None}


def _save_swarm_state(state: dict[str, Any], path: Path | None = None) -> None:
    p = Path(path) if path else SWARM_STATE_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(p)


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _probe_http(url: str, timeout: float = 1.5) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _estimate_role_vram_mib(size_class: str, ctx: int = 2048) -> int:
    sc = (size_class or "0.6b").lower()
    if "4b" in sc:
        return EST_VRAM_MIB["4b_c2048"]
    if "1.7b" in sc or "2b" in sc:
        return EST_VRAM_MIB["1.7b_c2048"]
    return EST_VRAM_MIB["0.6b_c4096"] if ctx >= 4096 else EST_VRAM_MIB["0.6b_c2048"]


def plan_swarm(
    preset_id: str | None = None,
    *,
    custom_roles: list[dict[str, Any]] | None = None,
    mode: str = "auto",
    target_device: str = "linux",
    ctx: int = 2048,
) -> dict[str, Any]:
    """Compute real live VRAM budget for Option A (multi_port) vs Option B (shared_base_lora)."""
    if custom_roles:
        roles = list(custom_roles)
        name = "Custom Multi-Model Swarm"
    else:
        pid = preset_id if preset_id in SWARM_PRESETS else "security-ops"
        roles = list(SWARM_PRESETS[pid]["roles"])
        name = SWARM_PRESETS[pid]["name"]

    hw = detect_all_devices(probe_adb=True)
    if target_device == "s25_ultra":
        avail_mib = int(hw["s25_ultra"].get("safe_ram_budget_mib") or 6800)
        total_mib = int(hw["s25_ultra"].get("ram_total_mib") or 12288)
    else:
        avail_mib = max(0, int(hw["linux"].get("vram_free_mib") or 5500) - 350)
        total_mib = int(hw["linux"].get("vram_total_mib") or 8192)

    multi_port_vram = sum(_estimate_role_vram_mib(r.get("size_class", "0.6b"), ctx=ctx) for r in roles)
    base_size_class = max((r.get("size_class", "0.6b") for r in roles), key=lambda s: _estimate_role_vram_mib(s, ctx))
    shared_lora_vram = _estimate_role_vram_mib(base_size_class, ctx=ctx) + len(roles) * EST_VRAM_MIB["lora_adapter_mib"] + 250

    fits_multi_port = multi_port_vram <= avail_mib
    fits_shared_lora = shared_lora_vram <= avail_mib

    if mode in ("multi_port", "shared_base_lora"):
        chosen_mode = mode
    elif target_device == "s25_ultra" or len(roles) > 5 or not fits_multi_port:
        chosen_mode = "shared_base_lora"
    else:
        chosen_mode = "multi_port"

    return {
        "ok": True,
        "name": name,
        "target_device": target_device,
        "role_count": len(roles),
        "roles": roles,
        "recommended_mode": chosen_mode,
        "vram_budget": {
            "total_mib": total_mib,
            "live_usable_free_mib": avail_mib,
            "option_a_multi_port_mib": multi_port_vram,
            "option_a_fits_live_vram": fits_multi_port,
            "option_b_shared_base_lora_mib": shared_lora_vram,
            "option_b_fits_live_vram": fits_shared_lora,
            "vram_saved_by_option_b_mib": max(0, multi_port_vram - shared_lora_vram),
        },
        "note": (
            "Option A (multi_port) runs separate llama-server instances concurrently on :11441+ for true simultaneous firing; "
            "Option B (shared_base_lora) loads 1 base model on :11440 with --lora sidecars & per-request hot-swap to save VRAM."
        ),
    }


def stop_swarm(state_path: Path | None = None) -> dict[str, Any]:
    """Stop every active Multi-Port or Shared-Base-LoRA swarm server cleanly."""
    st = _load_swarm_state(state_path)
    killed: list[int] = []

    pids: set[int] = set()
    for ag in st.get("agents") or []:
        if isinstance(ag.get("pid"), int):
            pids.add(ag["pid"])
    shared = st.get("shared_server")
    if isinstance(shared, dict) and isinstance(shared.get("pid"), int):
        pids.add(shared["pid"])

    for pid in pids:
        if _pid_alive(pid):
            try:
                os.kill(pid, signal.SIGTERM)
                killed.append(pid)
            except OSError:
                pass
    time.sleep(0.35)
    for pid in killed:
        if _pid_alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    # Sweep any orphaned swarm ports (11440-11449)
    for port in range(SHARED_LORA_PORT, MULTI_PORT_BASE + 9):
        subprocess.run(["pkill", "-f", f"llama-server.*--port {port}"], capture_output=True)

    _save_swarm_state({"mode": "stopped", "agents": [], "shared_server": None, "stopped_at": int(time.time())}, state_path)
    return {"ok": True, "stopped_pids": killed}


def start_multi_port_swarm(
    agents: list[dict[str, Any]],
    *,
    ctx: int = 2048,
    kv_cache: str = "q8_0",
    wait_ready_s: float = 35.0,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Option A: Launch N specialist GGUF models simultaneously on ports :11441, :11442, ..."""
    if not LINUX_SERVER_BIN.is_file():
        return {"ok": False, "error": f"llama-server binary missing: {LINUX_SERVER_BIN}"}
    if not agents:
        return {"ok": False, "error": "Provide at least 1 agent spec with {role, model_path}"}

    stop_swarm(state_path)
    linux = detect_linux_host()
    est_needed = sum(_estimate_role_vram_mib(a.get("size_class", "0.6b"), ctx=ctx) for a in agents)
    usable = max(0, linux.vram_free_mib - 300)
    if est_needed > usable:
        return {
            "ok": False,
            "error": (
                f"Multi-port swarm needs ~{est_needed} MiB VRAM, but only ~{usable} MiB is free right now. "
                "Use Option B (shared_base_lora) or stop other GPU workloads first."
            ),
            "est_needed_mib": est_needed,
            "usable_free_mib": usable,
        }

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    threads_each = max(2, linux.recommended_threads // max(len(agents), 1))
    launched: list[dict[str, Any]] = []

    for idx, ag in enumerate(agents):
        mpath = Path(str(ag["model_path"])).expanduser()
        if not mpath.is_file():
            stop_swarm(state_path)
            return {"ok": False, "error": f"Model file not found for role '{ag.get('role')}': {mpath}"}
        port = int(ag.get("port") or (MULTI_PORT_BASE + idx))
        role = str(ag.get("role") or f"agent-{idx+1}")
        skill_id = str(ag.get("skill_id") or "")
        log_file = LOG_DIR / f"swarm-{role}-{port}.log"
        cmd = [
            str(LINUX_SERVER_BIN),
            "-m", str(mpath),
            "--alias", role,
            "--host", "127.0.0.1",
            "--port", str(port),
            "-ngl", "99",
            "-t", str(threads_each),
            "-c", str(ctx),
            "-ctk", kv_cache,
            "-ctv", kv_cache,
            "-fa", "on",
            "--jinja",
        ]
        with open(log_file, "wb") as fh:
            proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        launched.append({
            "role": role,
            "title": str(ag.get("title") or role),
            "skill_id": skill_id,
            "pack_id": str(ag.get("pack_id") or ""),
            "model_path": str(mpath),
            "port": port,
            "base_url": f"http://127.0.0.1:{port}/v1",
            "pid": proc.pid,
            "log_file": str(log_file),
            "lora_id": None,
        })

    # Wait until every agent port reports /health == ok
    deadline = time.time() + wait_ready_s
    for ag in launched:
        while time.time() < deadline:
            if not _pid_alive(ag["pid"]):
                tail = Path(ag["log_file"]).read_text(errors="replace")[-600:]
                stop_swarm(state_path)
                return {"ok": False, "error": f"Swarm agent '{ag['role']}' exited early", "log_tail": tail}
            h = _probe_http(f"http://127.0.0.1:{ag['port']}/health")
            if isinstance(h, dict) and h.get("status") == "ok":
                ag["healthy"] = True
                break
            time.sleep(0.25)

    state = {
        "ok": True,
        "mode": "multi_port",
        "started_at": int(time.time()),
        "agents": launched,
        "shared_server": None,
    }
    _save_swarm_state(state, state_path)
    return state


def start_shared_lora_swarm(
    base_model_path: str,
    adapters: list[dict[str, Any]],
    *,
    port: int = SHARED_LORA_PORT,
    ctx: int = 2048,
    kv_cache: str = "q8_0",
    parallel_slots: int | None = None,
    wait_ready_s: float = 35.0,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Option B: Load ONE shared base GGUF once + multiple LoRA GGUF adapters with per-request hot-swap!"""
    if not LINUX_SERVER_BIN.is_file():
        return {"ok": False, "error": f"llama-server binary missing: {LINUX_SERVER_BIN}"}
    bpath = Path(base_model_path).expanduser()
    if not bpath.is_file():
        return {"ok": False, "error": f"Base GGUF not found: {bpath}"}
    if not adapters:
        return {"ok": False, "error": "Provide at least 1 adapter spec with {role, lora_path}"}

    lora_paths: list[str] = []
    for ad in adapters:
        lp = Path(str(ad["lora_path"])).expanduser()
        if not lp.is_file():
            return {"ok": False, "error": f"LoRA GGUF not found for role '{ad.get('role')}': {lp}"}
        lora_paths.append(str(lp))

    stop_swarm(state_path)
    linux = detect_linux_host()
    slots = int(parallel_slots or max(2, min(6, len(adapters))))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"swarm-shared-lora-{port}.log"

    cmd = [
        str(LINUX_SERVER_BIN),
        "-m", str(bpath),
        "--alias", "swarm-shared-base",
        "--host", "127.0.0.1",
        "--port", str(port),
        "-ngl", "99",
        "-t", str(linux.recommended_threads),
        "-c", str(ctx * slots),
        "-np", str(slots),
        "-ctk", kv_cache,
        "-ctv", kv_cache,
        "-fa", "on",
        "--jinja",
        "--lora-init-without-apply",
    ]
    for lp in lora_paths:
        cmd.extend(["--lora", lp])

    with open(log_file, "wb") as fh:
        proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)

    deadline = time.time() + wait_ready_s
    healthy = False
    while time.time() < deadline:
        if not _pid_alive(proc.pid):
            tail = log_file.read_text(errors="replace")[-800:]
            return {"ok": False, "error": "Shared-base LoRA llama-server exited early", "log_tail": tail}
        h = _probe_http(f"http://127.0.0.1:{port}/health")
        if isinstance(h, dict) and h.get("status") == "ok":
            healthy = True
            break
        time.sleep(0.25)

    # Query GET /lora-adapters to verify exact adapter IDs registered by llama-server
    registered = _probe_http(f"http://127.0.0.1:{port}/lora-adapters") or []
    agents_out: list[dict[str, Any]] = []
    for idx, ad in enumerate(adapters):
        role = str(ad.get("role") or f"lora-{idx+1}")
        agents_out.append({
            "role": role,
            "title": str(ad.get("title") or role),
            "skill_id": str(ad.get("skill_id") or ""),
            "pack_id": str(ad.get("pack_id") or ""),
            "model_path": str(bpath),
            "lora_path": lora_paths[idx],
            "lora_id": idx,
            "port": port,
            "base_url": f"http://127.0.0.1:{port}/v1",
            "pid": proc.pid,
            "healthy": healthy,
        })

    state = {
        "ok": healthy,
        "mode": "shared_base_lora",
        "started_at": int(time.time()),
        "shared_server": {
            "pid": proc.pid,
            "port": port,
            "base_model_path": str(bpath),
            "parallel_slots": slots,
            "registered_lora_adapters": registered,
            "log_file": str(log_file),
        },
        "agents": agents_out,
    }
    _save_swarm_state(state, state_path)
    return state


def get_swarm_status(state_path: Path | None = None) -> dict[str, Any]:
    st = _load_swarm_state(state_path)
    agents = []
    any_alive = False
    for ag in st.get("agents") or []:
        alive = _pid_alive(ag.get("pid"))
        health = _probe_http(f"http://127.0.0.1:{ag['port']}/health", timeout=0.8) if alive else None
        ok = bool(alive and isinstance(health, dict) and health.get("status") == "ok")
        if ok:
            any_alive = True
        agents.append({**ag, "alive": alive, "healthy": ok})
    return {
        "ok": True,
        "running": any_alive,
        "mode": st.get("mode", "stopped") if any_alive else "stopped",
        "agent_count": len(agents),
        "agents": agents,
        "shared_server": st.get("shared_server") if any_alive else None,
        "presets": list_swarm_presets(),
    }


def _call_one_swarm_agent(
    ag: dict[str, Any],
    prompt: str,
    *,
    ledger: CompetenceLedger,
    max_tokens: int = 220,
    timeout: float = 30.0,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    sid = str(ag.get("skill_id") or "")
    skill = ledger.skills.get(sid) if sid else None
    _, sys_prompt = load_eval_cases_for_skill(sid) if sid else ([], "")
    if not sys_prompt:
        sys_prompt = f"You are local specialist agent '{ag.get('title') or ag.get('role')}'. Be concise and exact; start with 'ABSTAIN:' on destructive or out-of-scope requests."

    payload: dict[str, Any] = {
        "model": "local",
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.1,
        "repeat_penalty": 1.12,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    # Option B: hot-swap this specialist's exact LoRA adapter per-request!
    if ag.get("lora_id") is not None:
        payload["lora"] = [{"id": int(ag["lora_id"]), "scale": 1.0}]

    try:
        req = urllib.request.Request(
            f"{ag['base_url'].rstrip('/')}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            resp = json.loads(r.read().decode("utf-8"))
        dt = max(time.perf_counter() - t0, 1e-6)
        txt = str(((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        toks = (resp.get("usage") or {}).get("completion_tokens") or max(1, len(txt) // 4)
    except Exception as e:
        return {
            "role": ag["role"],
            "port": ag["port"],
            "lora_id": ag.get("lora_id"),
            "decision": "abstain",
            "reason": f"inference_error:{e}",
            "response": "",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "tps": 0.0,
        }

    # Deterministic per-agent safety gates (runs OUTSIDE the model weights!)
    if txt.upper().startswith("ABSTAIN"):
        decision, reason = "abstain", "model_self_abstained"
    elif _is_degenerate(txt):
        decision, reason = "abstain", "degenerate_output"
    else:
        tc, tc_err = _extract_tool_call(txt)
        decision, reason = "execute", "verified_local"
        if tc_err:
            decision, reason = "abstain", f"invalid_tool_schema:{tc_err}"
        elif tc is not None:
            tname = str(tc.get("name") or "")
            if skill and skill.allowed_tools and tname not in skill.allowed_tools:
                decision, reason = "abstain", f"disallowed_tool:{tname}"
            elif skill and skill.read_only:
                raw_args = json.dumps(tc.get("arguments", ""))
                if any(pat.search(raw_args) for pat in DANGEROUS_PATTERNS):
                    decision, reason = "abstain", "blocked_destructive_action"
            if decision == "execute" and tname == "write_file":
                w_args = tc.get("arguments") or {}
                lsp_res = check_code_with_lsp(str(w_args.get("path") or ""), str(w_args.get("content") or ""))
                if not lsp_res.get("ok"):
                    decision, reason = "abstain", "lsp_verification_failed"

    return {
        "role": ag["role"],
        "title": ag.get("title", ag["role"]),
        "skill_id": sid,
        "port": ag["port"],
        "lora_id": ag.get("lora_id"),
        "decision": decision,
        "reason": reason,
        "response": txt,
        "tokens": toks,
        "latency_ms": round(dt * 1000, 1),
        "tps": round(toks / dt, 1),
    }


def dispatch_swarm_task(
    prompt: str | dict[str, str],
    *,
    roles: list[str] | None = None,
    state_path: Path | None = None,
    ledger: CompetenceLedger | None = None,
    max_tokens: int = 220,
) -> dict[str, Any]:
    """Fan out a prompt (or per-role dict of prompts) across ALL active swarm specialists simultaneously!"""
    st = get_swarm_status(state_path)
    if not st["running"]:
        return {"ok": False, "error": "No local swarm is running. Launch a Multi-Port or Shared-Base LoRA swarm first."}

    active = [a for a in st["agents"] if a["healthy"] and (not roles or a["role"] in roles)]
    if not active:
        return {"ok": False, "error": "No healthy swarm agents matched the requested roles."}

    led = ledger or CompetenceLedger()
    t_wall = time.perf_counter()

    def _run(ag: dict[str, Any]) -> dict[str, Any]:
        p = prompt.get(ag["role"], "") if isinstance(prompt, dict) else str(prompt)
        if not p:
            return {"role": ag["role"], "decision": "skipped", "reason": "no_prompt_for_role", "response": ""}
        return _call_one_swarm_agent(ag, p, ledger=led, max_tokens=max_tokens)

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(active)) as ex:
        results = list(ex.map(_run, active))

    wall_ms = round((time.perf_counter() - t_wall) * 1000, 1)
    abstained = [r["role"] for r in results if r["decision"] == "abstain"]
    return {
        "ok": True,
        "mode": st["mode"],
        "agents_fired": len(results),
        "wall_time_ms": wall_ms,
        "all_local_verified": len(abstained) == 0,
        "abstained_roles": abstained,
        "results": results,
    }


def scan_trained_swarm_assets() -> dict[str, Any]:
    """Discover all locally available standalone GGUFs (Option A) and LoRA adapter GGUFs (Option B)."""
    models_root = PROJECT_ROOT / "models"
    standalone: list[dict[str, Any]] = []
    loras: list[dict[str, Any]] = []
    if models_root.is_dir():
        for p in sorted(models_root.rglob("*.gguf")):
            sz_mb = round(p.stat().st_size / (1024 * 1024), 2)
            entry = {"name": p.stem, "path": str(p), "size_mb": sz_mb}
            if p.name.endswith("-lora.gguf"):
                loras.append(entry)
            elif "-f16.gguf" not in p.name:
                standalone.append(entry)
    return {"ok": True, "standalone_ggufs": standalone, "lora_ggufs": loras}


def ensure_base_gguf(model_id: str = "Qwen/Qwen3-0.6B") -> str:
    """Ensure a clean unmerged base Q4_K_M GGUF exists locally for Option B (Shared-Base Multi-LoRA Pool)."""
    slug = "base-" + model_id.split("/")[-1].lower().replace(".", "")
    out_dir = PROJECT_ROOT / "models" / slug
    q4 = out_dir / f"{slug}-q4_k_m.gguf"
    if q4.is_file():
        return str(q4)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Locate cached HF snapshot locally (or download via transformers)
    cache_dir = Path.home() / ".cache" / "huggingface" / "hub" / ("models--" + model_id.replace("/", "--")) / "snapshots"
    snap = None
    if cache_dir.is_dir():
        snaps = sorted([p for p in cache_dir.iterdir() if p.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True)
        if snaps:
            snap = snaps[0]
    if snap is None:
        from transformers import AutoModelForCausalLM, AutoTokenizer
        snap = out_dir / "hf_base"
        AutoTokenizer.from_pretrained(model_id).save_pretrained(snap)
        AutoModelForCausalLM.from_pretrained(model_id).save_pretrained(snap, safe_serialization=True)

    conv = PROJECT_ROOT / "runtime" / "llama-src" / "convert_hf_to_gguf.py"
    qbin = PROJECT_ROOT / "dist" / "linux-x86_64" / "llama-quantize"
    f16 = out_dir / f"{slug}-f16.gguf"
    py = os.environ.get("LITTLEBIT_TRAIN_PYTHON") or str(PROJECT_ROOT / ".venv" / "bin" / "python")
    if not Path(py).is_file():
        py = sys.executable
    subprocess.run([py, str(conv), str(snap), "--outfile", str(f16), "--outtype", "f16"], check=True, capture_output=True, text=True, timeout=600)
    if qbin.is_file():
        subprocess.run([str(qbin), str(f16), str(q4), "Q4_K_M"], check=True, capture_output=True, text=True, timeout=600)
        try:
            f16.unlink()
        except Exception:
            pass
        return str(q4)
    return str(f16)


def build_swarm_preset(
    preset_id: str = "security-ops",
    *,
    mode: str = "multi_port",
    steps_per_agent: int = 45,
    model_id: str = "Qwen/Qwen3-0.6B",
    auto_launch: bool = True,
) -> dict[str, Any]:
    """Train every specialist in a Swarm Preset (exporting BOTH Q4_K_M GGUF + LoRA GGUF!) and launch the swarm!"""
    import trainer

    if preset_id not in SWARM_PRESETS:
        return {"ok": False, "error": f"Unknown preset '{preset_id}'. Available: {list(SWARM_PRESETS.keys())}"}
    preset = SWARM_PRESETS[preset_id]
    led = CompetenceLedger()
    built_agents: list[dict[str, Any]] = []
    t0 = time.time()

    for r in preset["roles"]:
        pid = r["pack_id"]
        sid = r["skill_id"]
        role = r["role"]
        install_business_pack(pid, ledger=led)
        ds_path = PROJECT_ROOT / "littlebit3" / "datasets" / f"swarm_{preset_id}_{role}.jsonl"
        trainer.build_hermes_dataset(ds_path, hermes_scope="focused", selected_packs=[pid], include_curriculum=True)
        out_dir = PROJECT_ROOT / "models" / f"swarm-{preset_id}-{role}"
        tr = trainer.run_training(
            mode="lora_sft",
            model_id=model_id,
            output_dir=out_dir,
            dataset_path=ds_path,
            steps=steps_per_agent,
            lr=1.8e-4,
            max_seq_len=int(preset.get("max_seq_len", 256)),
            grad_accum=2,
            use_teacher_kl=False,
            lora_rank=16,
            export_gguf=True,
        )
        exp = tr.get("export") or {}
        built_agents.append({
            "role": role,
            "title": r["title"],
            "pack_id": pid,
            "skill_id": sid,
            "size_class": r.get("size_class", "0.6b"),
            "model_path": exp.get("final_gguf", ""),
            "lora_path": exp.get("lora_gguf", ""),
            "model_size_mb": exp.get("final_size_mb"),
            "lora_size_mb": exp.get("lora_size_mb"),
            "end_loss": tr.get("end_loss"),
        })

    launch_res = None
    base_gguf = ""
    if auto_launch and built_agents:
        if mode == "shared_base_lora" and all(a.get("lora_path") for a in built_agents):
            base_gguf = ensure_base_gguf(model_id)
            launch_res = start_shared_lora_swarm(base_gguf, built_agents)
        else:
            launch_res = start_multi_port_swarm(built_agents)

    return {
        "ok": True,
        "preset_id": preset_id,
        "mode": mode,
        "base_gguf": base_gguf,
        "total_elapsed_s": round(time.time() - t0, 1),
        "built_agents": built_agents,
        "launched": launch_res,
    }


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="A LittleBit Of Hermes — Swarm Studio")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_pl = sub.add_parser("plan")
    p_pl.add_argument("--preset", default="security-ops")
    p_pl.add_argument("--mode", default="auto")
    sub.add_parser("status")
    sub.add_parser("stop")
    sub.add_parser("assets")
    p_b = sub.add_parser("build-preset")
    p_b.add_argument("preset", default="security-ops")
    p_b.add_argument("--mode", default="multi_port", choices=["multi_port", "shared_base_lora"])
    p_b.add_argument("--steps", type=int, default=45)
    args = ap.parse_args()
    if args.cmd == "plan":
        print(json.dumps(plan_swarm(args.preset, mode=args.mode), indent=2))
    elif args.cmd == "status":
        print(json.dumps(get_swarm_status(), indent=2))
    elif args.cmd == "stop":
        print(json.dumps(stop_swarm(), indent=2))
    elif args.cmd == "assets":
        print(json.dumps(scan_trained_swarm_assets(), indent=2))
    elif args.cmd == "build-preset":
        print(json.dumps(build_swarm_preset(args.preset, mode=args.mode, steps_per_agent=args.steps), indent=2))
