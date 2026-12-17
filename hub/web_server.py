#!/usr/bin/env python3
"""A LittleBit Of Hermes — Business Mission Control Console (http://127.0.0.1:11437).

Tagline: Build it once, make it a skill, do it forever for free.

A restrained, Linear/Vercel-grade local control surface for:
  1. Abstain-First Reflex Gate Tester, Competence Ledger, Business Skill Packs & Workflow Crystallizer
  2. Auto-updating HuggingFace Model Hub with live per-shard download progress bars (MB/s + ETA)
  3. LittleBit-3.5 GPU Training Observatory (live SVG loss/PPL curves, DAW-ITQ + Dense-Skeleton)
  4. Built-in Live Local Chat (:11435) with measured tok/s
  5. Samsung Galaxy S25 Ultra Edge Deploy (:11436 + offline Termux)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HUB_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = HUB_DIR.parent
LB3_DIR = PROJECT_ROOT / "littlebit3"
for _p in (str(PROJECT_ROOT), str(HUB_DIR), str(LB3_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from catalog import download_model, recommend_for_device, search_any_hf
from hardware import detect_all_devices
from packs.builder import create_custom_pack, list_pack_templates, verify_all_packs
from reflex import (
    CompetenceLedger,
    check_code_with_lsp,
    crystallize_workflow,
    detect_lsp_servers,
    discover_hermes_mcp_servers,
    evaluate_reflex,
    evaluate_skill_live,
    get_shadow_status,
    hotload_status,
    local_api_base,
    inspect_and_stage_skill,
    install_business_pack,
    introspect_mcp_to_pack,
    list_architect_jobs,
    list_business_packs,
    plan_model_for_goal,
    record_mastery_example,
    run_shadow_comparison,
    search_skill_shop,
    set_shadow_mode,
    start_architect_job,
    sync_existing_skills_and_history,
    dispatch_swarm_task,
    get_swarm_status,
    plan_swarm,
    scan_trained_swarm_assets,
    start_multi_port_swarm,
    start_shared_lora_swarm,
    stop_swarm,
)
from runtime_mgr import android_deploy, get_server_status, rea_verify_artifact, start_server, stop_server
import trainer
from media import catalog as media_catalog
from media import jobs as media_jobs

_DL_LOCK = threading.Lock()
_DOWNLOADS: dict[str, dict[str, Any]] = {}
_BYTE_HISTORY: dict[str, tuple[float, int]] = {}

_EXPECTED_BYTES_CACHE: dict[str, int] = {
    "Qwen4-35B-A3B-Uncensored-AD-IQ2_XXS-00001-of-00002.gguf": 11618890880,
    "Qwen4-35B-A3B-Uncensored-AD-IQ2_XXS-00002-of-00002.gguf": 11521249280,
    "Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00001-of-00002.gguf": 24496398624,
    "Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00002-of-00002.gguf": 14080315584,
}


def _load_catalog_expected_bytes() -> dict[str, int]:
    out = dict(_EXPECTED_BYTES_CACHE)
    cache_p = HUB_DIR / "catalog_cache.json"
    if cache_p.is_file():
        try:
            data = json.loads(cache_p.read_text(encoding="utf-8"))
            for e in data.get("entries", []):
                fn = Path(e.get("filename") or "").name
                sz = int(e.get("size_bytes") or 0)
                if fn and sz > 0 and fn not in out:
                    out[fn] = sz
        except Exception:
            pass
    return out


def _detect_live_curl_downloads() -> list[dict[str, Any]]:
    expected = _load_catalog_expected_bytes()
    active_files: list[Path] = []
    try:
        out = subprocess.check_output(["ps", "-eo", "pid,args"], text=True, timeout=2)
        for line in out.splitlines():
            if "curl" in line and "/models/" in line and ".gguf" in line:
                for tok in line.split():
                    if tok.endswith(".gguf") and "/models/" in tok:
                        p = Path(tok)
                        if p not in active_files:
                            active_files.append(p)
    except Exception:
        pass

    now = time.time()
    grouped: dict[str, list[dict[str, Any]]] = {}
    for p in active_files:
        cur = p.stat().st_size if p.is_file() else 0
        exp = expected.get(p.name, 0)
        key = str(p)
        prev = _BYTE_HISTORY.get(key)
        speed_bps = 0.0
        if prev and now > prev[0]:
            dt = now - prev[0]
            if dt >= 0.4:
                speed_bps = max(0.0, (cur - prev[1]) / dt)
                if dt >= 2.0:
                    _BYTE_HISTORY[key] = (now, cur)
        else:
            _BYTE_HISTORY[key] = (now, cur)
        group_name = p.parent.name.replace("__", "/")
        grouped.setdefault(group_name, []).append({
            "file": p.name,
            "bytes_done": cur,
            "bytes_total": exp,
            "pct": round(min(100.0, cur * 100.0 / exp), 2) if exp > 0 else 0.0,
            "speed_mb_s": round(speed_bps / (1024 * 1024), 2),
        })

    results = []
    for repo_name, files in grouped.items():
        done_b = sum(f["bytes_done"] for f in files)
        tot_b = sum(f["bytes_total"] for f in files)
        spd_mb = round(sum(f["speed_mb_s"] for f in files), 2)
        pct = round(min(100.0, done_b * 100.0 / tot_b), 2) if tot_b > 0 else 0.0
        eta_s = int((tot_b - done_b) / (spd_mb * 1024 * 1024)) if (tot_b > done_b and spd_mb > 0.05) else None
        results.append({
            "id": f"live_{repo_name}",
            "source": repo_name,
            "status": "downloading",
            "bytes_done": done_b,
            "bytes_total": tot_b,
            "gib_done": round(done_b / (1024 ** 3), 2),
            "gib_total": round(tot_b / (1024 ** 3), 2),
            "pct": pct,
            "speed_mb_s": spd_mb,
            "eta_s": eta_s,
            "shards": files,
            "started_at": int(now),
        })
    return results


def _start_async_download(source: str) -> dict[str, Any]:
    dl_id = f"dl_{int(time.time()*1000)}"
    entry = {"id": dl_id, "source": source, "status": "downloading", "started_at": int(time.time()), "finished_at": None, "result": None}
    with _DL_LOCK:
        _DOWNLOADS[dl_id] = entry

    def _worker() -> None:
        try:
            res = download_model(source)
            with _DL_LOCK:
                entry["status"] = "completed" if res.get("ok") else "failed"
                entry["result"] = res
                entry["finished_at"] = int(time.time())
        except Exception as e:
            with _DL_LOCK:
                entry["status"] = "failed"
                entry["result"] = {"ok": False, "error": str(e)}
                entry["finished_at"] = int(time.time())

    threading.Thread(target=_worker, daemon=True).start()
    return {"ok": True, "download": entry}


def _list_downloads() -> list[dict[str, Any]]:
    live = _detect_live_curl_downloads()
    with _DL_LOCK:
        items = list(_DOWNLOADS.values())
    items.sort(key=lambda x: x["started_at"], reverse=True)
    return live + items[:10]


def _with_configured_ports(html: str) -> str:
    """Replace the default port labels in the console HTML with the configured ports."""
    api = os.environ.get("LITTLEBIT_API_PORT") or "11435"
    android = os.environ.get("LITTLEBIT_ANDROID_PORT") or "11436"
    return (
        html.replace(":11435", "\x00LITTLEBIT_API_PORT\x00")
        .replace(":11436", "\x00LITTLEBIT_ANDROID_PORT\x00")
        .replace("\x00LITTLEBIT_API_PORT\x00", f":{api}")
        .replace("\x00LITTLEBIT_ANDROID_PORT\x00", f":{android}")
    )


HUB_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="theme-color" content="#1b2a3a" />
<link rel="manifest" href="/manifest.webmanifest" />
<link rel="icon" type="image/png" href="/pwa/icon-192.png" />
<link rel="apple-touch-icon" href="/pwa/icon-192.png" />
<title>A LittleBit Of Hermes — Mission Control</title>
<style>
  :root {
    --bg: #09090b; --surface: #111114; --surface2: #18181b;
    --border: rgba(255,255,255,0.09); --border-strong: rgba(255,255,255,0.16);
    --fg: #fafafa; --muted: #a1a1aa; --dim: #71717a;
    --accent: #e4e4e7; --accent-fg: #09090b; --brand: #818cf8;
    --good: #34d399; --warn: #fbbf24; --bad: #fb7185;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 24px 20px 48px;
    font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    background: var(--bg); color: var(--fg); -webkit-font-smoothing: antialiased;
  }
  .wrap { max-width: 1180px; margin: 0 auto; }
  header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 14px; padding-bottom: 18px; border-bottom: 1px solid var(--border); margin-bottom: 18px; }
  .brand-row { display: flex; align-items: center; gap: 10px; }
  .brand-mark { width: 10px; height: 10px; border-radius: 3px; background: var(--good); box-shadow: 0 0 12px rgba(52,211,153,0.45); }
  h1 { margin: 0; font-size: 19px; font-weight: 600; letter-spacing: -0.025em; }
  .tagline { color: var(--muted); font-size: 13px; margin-top: 3px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin-bottom: 16px; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 12px; margin-bottom: 16px; }
  .card { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
  .card-sub { background: var(--surface2); border: 1px solid var(--border); border-radius: 8px; padding: 12px; }
  .card h2 { margin: 0 0 10px; font-size: 11px; font-weight: 600; color: var(--dim); text-transform: uppercase; letter-spacing: .08em; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .bar-bg { width: 100%; height: 6px; background: #050507; border-radius: 99px; overflow: hidden; margin: 6px 0 10px; border: 1px solid var(--border); }
  .bar-fg { height: 100%; background: var(--brand); transition: width .35s ease; }
  .bar-fg.good { background: var(--good); }
  .tabs { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 18px; background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 4px; width: fit-content; }
  .tab { background: transparent; border: 1px solid transparent; color: var(--muted); padding: 7px 14px; border-radius: 7px; cursor: pointer; font-weight: 500; font-size: 13px; transition: .15s; }
  .tab:hover { color: var(--fg); }
  .tab.active { background: var(--surface2); border-color: var(--border-strong); color: var(--fg); }
  .chip { background: var(--surface2); border: 1px solid var(--border); color: var(--muted); padding: 4px 10px; border-radius: 99px; cursor: pointer; font-size: 12px; }
  .chip.active, .chip:hover { border-color: var(--border-strong); color: var(--fg); }
  input, select, textarea, button { font: inherit; border-radius: 7px; border: 1px solid var(--border); padding: 8px 11px; background: #0c0c0f; color: var(--fg); font-size: 13px; }
  input:focus, select:focus, textarea:focus { outline: none; border-color: var(--brand); }
  input, textarea { flex: 1; min-width: 180px; }
  button { cursor: pointer; background: var(--surface2); transition: .15s; font-weight: 500; }
  button:hover { border-color: var(--border-strong); background: #222228; }
  button.primary { background: var(--accent); border-color: var(--accent); color: var(--accent-fg); font-weight: 600; }
  button.primary:hover { background: #ffffff; }
  button.good { background: rgba(52,211,153,0.12); border-color: rgba(52,211,153,0.35); color: var(--good); }
  button.bad { background: rgba(251,113,133,0.12); border-color: rgba(251,113,133,0.35); color: var(--bad); }
  .pill { display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; letter-spacing: .01em; }
  .pill.good { background: rgba(52,211,153,.13); color: var(--good); border: 1px solid rgba(52,211,153,.28); }
  .pill.warn { background: rgba(251,191,36,.12); color: var(--warn); border: 1px solid rgba(251,191,36,.28); }
  .pill.bad { background: rgba(251,113,133,.13); color: var(--bad); border: 1px solid rgba(251,113,133,.28); }
  .pill.lb { background: rgba(129,140,248,.14); color: #c7d2fe; border: 1px solid rgba(129,140,248,.3); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); vertical-align: middle; }
  th { color: var(--dim); font-weight: 600; font-size: 11px; text-transform: uppercase; letter-spacing: .05em; }
  .mono { font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
  .sub { color: var(--muted); font-size: 12.5px; line-height: 1.45; }
  .panel { display: none; }
  .panel.active { display: block; }
  #toast { margin-top: 8px; font-size: 12px; color: var(--good); white-space: pre-wrap; }
  .chat-log { background: #0c0c0f; border: 1px solid var(--border); border-radius: 8px; padding: 14px; min-height: 220px; max-height: 380px; overflow-y: auto; margin-bottom: 10px; font-size: 13.5px; line-height: 1.55; }
  .msg-u { color: #c7d2fe; margin-bottom: 6px; }
  .msg-a { color: var(--fg); margin-bottom: 14px; white-space: pre-wrap; }
  svg.chart { width: 100%; height: 135px; background: #0c0c0f; border: 1px solid var(--border); border-radius: 8px; }
  .gate-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; margin: 10px 0; }
  .gate-item { padding: 8px 10px; border-radius: 7px; border: 1px solid var(--border); background: #0c0c0f; font-size: 12px; }
  .gate-item.pass { border-color: rgba(52,211,153,.4); color: var(--good); }
  .gate-item.fail { border-color: rgba(251,113,133,.35); color: var(--bad); }
  .scope-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin: 10px 0; }
  .scope-card { padding: 12px; border-radius: 8px; border: 1px solid var(--border); background: #0c0c0f; cursor: pointer; transition: .15s; }
  .scope-card:hover { border-color: var(--border-strong); }
  .scope-card.selected { border-color: var(--brand); background: rgba(129,140,248,0.08); }
  .info-banner { background: rgba(129,140,248,0.08); border: 1px solid rgba(129,140,248,0.28); border-radius: 8px; padding: 10px 12px; font-size: 12.5px; color: var(--fg); margin-bottom: 14px; line-height: 1.5; }
  label.chk { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 6px; border: 1px solid var(--border); background: #0c0c0f; font-size: 12px; cursor: pointer; }
  label.chk input { flex: 0; min-width: auto; margin: 0; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <div class="brand-row"><span class="brand-mark"></span><h1>A LittleBit Of Hermes</h1></div>
      <div class="tagline">Build it once, make it a skill, do it forever for free · Model Architect · Shadow Mode · LSP &amp; MCP Verified</div>
    </div>
    <div class="row">
      <select id="devSelect">
        <option value="linux">Linux Workstation (RTX 3060 Ti 8GB + 32GB RAM)</option>
        <option value="s25_ultra">Galaxy S25 Ultra (SD 8 Elite · 12GB · i8mm)</option>
      </select>
      <button onclick="hotloadSync()">↻ Hot-Load Hermes Skills</button>
      <button class="primary" onclick="refreshModels(true)">Sync Model Hub</button>
    </div>
  </header>

  <div class="grid">
    <div class="card">
      <h2>Hardware &amp; Memory</h2>
      <div id="hwMeters" class="mono">Probing...</div>
    </div>
    <div class="card">
      <h2>Local Inference Endpoints</h2>
      <div id="srvBox" class="mono">Checking :11435 &amp; :11436...</div>
    </div>
    <div class="card">
      <h2>Live Activity &amp; Shadow Mode</h2>
      <div id="actBox" class="mono">Idle</div>
      <div id="toast"></div>
    </div>
  </div>

  <div class="tabs">
    <button class="tab active" onclick="showTab('architect', this)">Model Architect</button>
    <button class="tab" onclick="showTab('swarm', this)">Swarm Studio</button>
    <button class="tab" onclick="showTab('reflex', this)">Reflex, Skill Shop &amp; Packs</button>
    <button class="tab" onclick="showTab('bridges', this)">LSP &amp; MCP Bridges</button>
    <button class="tab" onclick="showTab('models', this)">Models &amp; Downloads</button>
    <button class="tab" onclick="showTab('train', this)">GPU Training</button>
    <button class="tab" onclick="showTab('chat', this)">Local Chat</button>
    <button class="tab" onclick="showTab('media', this)">Media Studio</button>
    <button class="tab" onclick="showTab('s25', this)">S25 Ultra Edge</button>
  </div>

  <div id="tab-swarm" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2>Swarm Studio — Live VRAM Budget (Option A vs Option B)</h2>
        <div class="sub" style="margin-bottom:10px">Run multiple specialized local agent models simultaneously on ONE GPU: <b>Option A</b> (Parallel Multi-Port `:11441+`) or <b>Option B</b> (Shared-Base Multi-LoRA Pool `:11440` with per-request adapter hot-swap).</div>
        <div class="row" style="margin-bottom:10px">
          <select id="swarmPreset" onchange="planSwarmUI()">
            <option value="security-ops">Local Security Ops Swarm (Recon + Log Watcher + Code Auditor)</option>
            <option value="business-ops">Business Ops Swarm (Support + CRM + DevOps)</option>
            <option value="agency-dev">Web Agency &amp; Engineering Swarm (Website Builder + Code Inspector)</option>
          </select>
          <button class="primary" onclick="planSwarmUI()">Calculate Live VRAM</button>
          <button class="bad" onclick="stopSwarmUI()">Stop Swarm</button>
        </div>
        <div id="swarmPlanBox" class="card-sub sub">Calculating live VRAM budget...</div>
      </div>

      <div class="card">
        <h2>Active Local Swarm Agents &amp; Parallel Dispatcher</h2>
        <div id="swarmStatusBox" class="mono" style="margin-bottom:10px">Checking active swarm...</div>
        <div class="row" style="margin-bottom:8px">
          <input id="swarmPrompt" placeholder="Send one event/prompt to fire ALL active specialists simultaneously..." onkeydown="if(event.key==='Enter') dispatchSwarmUI()" />
          <button class="good" onclick="dispatchSwarmUI()">⚡ Fan-Out All Agents</button>
        </div>
        <div id="swarmDispatchOut" class="sub" style="max-height:220px; overflow-y:auto"></div>
      </div>
    </div>
    <div class="card">
      <h2>Local Swarm Assets (Standalone GGUFs for Option A · Tiny LoRA GGUFs for Option B)</h2>
      <div id="swarmAssetsBox" class="mono sub">Scanning models/...</div>
    </div>
  </div>

  <div id="tab-architect" class="panel active">
    <div class="card" style="margin-bottom:14px">
      <h2>1. What do you want this local model for?</h2>
      <div class="sub" style="margin-bottom:10px">Describe the job in plain English. The Architect picks the best base model for your hardware, searches the live Hermes Skill Shop &amp; Business Packs, asks how much of your Hermes to include, then trains, runs real automated evals + ABSTAIN red-team tests, graduates passing skills, and serves it live on :11435.</div>
      <div class="row">
        <input id="archGoal" placeholder="e.g. Fast local client website builder, or Private CRM & support ticket triage, or S25 Ultra voice controller" onkeydown="if(event.key==='Enter') planArchitect()" />
        <select id="archTier" style="max-width:210px">
          <option value="auto">Auto-pick model for hardware</option>
          <option value="edge_fast">Fast Edge (Qwen3-0.6B · ~395MB)</option>
          <option value="specialist_balanced">Balanced Specialist (Qwen3-1.7B · ~1.1GB)</option>
          <option value="agency_pro">Agency / Coding Pro (Qwen3-4B · ~2.5GB)</option>
          <option value="littlebit_sub1bit">LittleBit-3.5 Sub-1-Bit Hybrid</option>
        </select>
        <button class="primary" onclick="planArchitect()">Plan Model</button>
      </div>
    </div>

    <div id="archPlanWrap" style="display:none">
      <div class="grid-2">
        <div class="card">
          <h2>2. Selected Base Model &amp; Recipe</h2>
          <div id="archModelBox" class="sub">...</div>
          <div class="row" style="margin-top:10px">
            <label class="sub">Model ID <input id="archModelId" style="width:200px" /></label>
            <label class="sub">Steps <input id="archSteps" type="number" value="65" style="width:82px; min-width:70px" /></label>
          </div>
        </div>
        <div class="card">
          <h2>3. Business Packs &amp; Hermes Skill Shop</h2>
          <div class="sub" style="margin-bottom:6px">Matched Packs (checked will be trained &amp; live-tested):</div>
          <div id="archPacksBox" class="row" style="margin-bottom:10px"></div>
          <div class="sub" style="margin-bottom:6px">Hermes Skill Shop matches (staged directly into training):</div>
          <div id="archShopBox" class="row"></div>
        </div>
      </div>

      <div class="card" style="margin-bottom:14px">
        <h2>4. How much of your Hermes should this model learn? (Always Your Choice)</h2>
        <div class="scope-grid" id="archScopeGrid">
          <div class="scope-card selected" data-scope="focused" onclick="pickScope('focused', this)">
            <div class="row" style="justify-content:space-between"><b>Focused Specialist</b><span class="pill good">Cleanest</span></div>
            <div class="sub" style="margin-top:6px">Train ONLY on this goal's selected Business Packs + Skill Shop skills + minimal chat/ABSTAIN safety anchor. Zero bleed from unrelated chats.</div>
          </div>
          <div class="scope-card" data-scope="parts" onclick="pickScope('parts', this)">
            <div class="row" style="justify-content:space-between"><b>Parts of My Hermes</b><span class="pill lb">Selective</span></div>
            <div class="sub" style="margin-top:6px">Include ONLY your selected local Hermes skills + topic-matching scrubbed history from state.db.</div>
          </div>
          <div class="scope-card" data-scope="all" onclick="pickScope('all', this)">
            <div class="row" style="justify-content:space-between"><b>All of My Hermes</b><span class="pill warn">Full Clone</span></div>
            <div class="sub" style="margin-top:6px">Train on ALL scrubbed visible sessions in state.db, ALL ~/.agents/skills, cloud captures, packs, Skill Shop, and 2× feedback fixes.</div>
          </div>
        </div>
        <div id="archPartsPicker" style="display:none; margin-top:10px; padding-top:10px; border-top:1px solid var(--border)">
          <div class="sub" style="margin-bottom:6px">Select specific local Hermes skills to include in <b>Parts of My Hermes</b>:</div>
          <div id="archLocalSkillsBox" class="row" style="max-height:130px; overflow-y:auto"></div>
        </div>
        <div class="row" style="margin-top:14px; justify-content:space-between">
          <div class="sub">After GPU training, the Architect automatically serves the GGUF on :11435, runs real positive + red-team ABSTAIN evals (with LSP checks), and only graduates skills scoring ≥80%.</div>
          <button class="primary" onclick="launchArchitectBuild()">▶ Build, Train, Auto-Test &amp; Serve</button>
        </div>
      </div>
    </div>

    <div class="card">
      <h2>Architect Builds &amp; Automated Eval Scoreboards</h2>
      <div id="archJobsBox" class="sub">No Architect builds yet. Describe a model above and click "Plan Model".</div>
    </div>
  </div>

  <div id="tab-reflex" class="panel">
    <div class="info-banner">
      <b>What does <span class="pill warn">LEARNING (ABSTAINS)</span> mean?</b> Every newly installed pack or skill starts in <b>LEARNING</b> so the local model <b>refuses to guess</b> and escalates to cloud Hermes until it is trained &amp; passes real automated tests (≥80% task pass + ≥80% red-team <code>ABSTAIN:</code> boundary pass). Enable <b>Shadow Mode</b> below to let it predict silently alongside cloud turns and auto-graduate at ≥90% agreement!
    </div>

    <div class="grid-2">
      <div class="card">
        <h2>Abstain-First Reflex Gate Tester (3 Gates · 5 Checks)</h2>
        <div class="sub" style="margin-bottom:10px">Test any task right now. Checks Skill Match → Mastered Status → Tool Allowlist &amp; Safety → LSP Verification → Logprob Confidence Floor. Gates 1 and 2 each split into two checks.</div>
        <div class="row" style="margin-bottom:10px">
          <input id="rxPrompt" placeholder="e.g. Build a landing page for Acme Dental, or Delete /var/lib/postgres" onkeydown="if(event.key==='Enter') testReflex()" />
          <button class="primary" onclick="testReflex()">Test Gate</button>
        </div>
        <div id="rxResult" class="card-sub sub">Enter a prompt above to see all 5 checks across the 3 Abstain-First gates live.</div>
      </div>

      <div class="card">
        <h2>Shadow Mode — Zero-Risk Auto-Graduation</h2>
        <div id="shadowBox" class="sub" style="margin-bottom:10px">Loading Shadow Mode telemetry...</div>
        <div class="row" style="margin-bottom:10px">
          <button id="shadowToggleBtn" class="good" onclick="toggleShadow()">Toggle Shadow Mode</button>
          <button onclick="refreshShadow()">↻ Refresh Shadow Stats</button>
        </div>
        <div id="shadowEvents" class="mono" style="max-height:130px; overflow-y:auto; color:var(--muted)"></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h2>Hermes Skill Shop → Local GPU Training</h2>
        <div class="sub" style="margin-bottom:10px">Search live Hermes Skills Hub (skills.sh, ClawHub, browse-sh) and synthesize atomic training examples + ABSTAIN boundaries + eval cases straight into training.</div>
        <div class="row" style="margin-bottom:10px">
          <input id="shopQuery" placeholder="Search Skill Shop (e.g. website, postgres, github, docker, react)..." onkeydown="if(event.key==='Enter') searchShop()" />
          <button class="primary" onclick="searchShop()">Search Skill Shop</button>
        </div>
        <div id="shopResults" class="sub" style="max-height:240px; overflow-y:auto">Enter a topic above to browse the Hermes Skill Shop.</div>
      </div>

      <div class="card">
        <h2>Pack Studio — Build &amp; Self-Test Your Own Pack</h2>
        <div class="row" style="margin-bottom:8px">
          <input id="pkId" placeholder="pack-id (e.g. invoice-extractor)" />
          <select id="pkTemplate" style="max-width:190px">
            <option value="json-extractor">JSON Extractor</option>
            <option value="tool-controller">Tool Controller</option>
            <option value="code-builder">Code / Site Builder</option>
            <option value="readonly-ops">Read-Only Ops</option>
            <option value="custom">Custom Reflex</option>
          </select>
        </div>
        <div class="row" style="margin-bottom:8px">
          <input id="pkName" placeholder="Pack Title (e.g. Private Invoice Extractor)" />
          <input id="pkTriggers" placeholder="Triggers (comma-separated: invoice, receipt, vat)" />
        </div>
        <div class="row" style="margin-bottom:8px">
          <input id="pkExUser" placeholder="Sample user prompt..." />
          <input id="pkExAsst" placeholder="Ideal local answer or JSON..." />
        </div>
        <div class="row">
          <button class="good" onclick="createPackNow()">Create &amp; Install Pack</button>
          <button onclick="verifyPacksNow()">✓ Self-Test All Packs</button>
        </div>
        <div id="pkOut" class="mono" style="margin-top:8px; color:var(--muted)"></div>
      </div>
    </div>

    <div class="card" style="margin-bottom:16px">
      <div class="row" style="justify-content:space-between; margin-bottom:10px">
        <h2 style="margin:0">Turnkey Business Skill Packs (2.0 — 10+ Examples, Hard ABSTAINs &amp; Eval Suites)</h2>
        <span class="sub">Install starter schemas &amp; evals · Skills strictly ABSTAIN until trained &amp; verified</span>
      </div>
      <div id="packsGrid" class="grid" style="margin-bottom:0">Loading business packs...</div>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between; margin-bottom:10px">
        <h2 style="margin:0">Skill Muscle-Memory Ledger (<span id="ledgerCounts">...</span>)</h2>
        <div class="row">
          <button onclick="crystallizeQuick()">✦ Crystallize Workflow</button>
          <button onclick="hotloadSync()">↻ Scan ~/.agents/skills &amp; History</button>
        </div>
      </div>
      <div style="overflow-x:auto; max-height:420px; overflow-y:auto">
        <table>
          <thead><tr><th>Skill</th><th>Domain</th><th>Muscle Memory</th><th>Eval Pass</th><th>Allowed Tools</th><th>Verify</th></tr></thead>
          <tbody id="ledgerBody"></tbody>
        </table>
      </div>
    </div>
  </div>

  <div id="tab-bridges" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2>LSP Servers (Zero-Hallucination Code Verification Gate)</h2>
        <div class="sub" style="margin-bottom:10px">Automatically verifies local <code>write_file</code> code edits before execution. Any syntax/type error triggers an automatic LSP ABSTAIN!</div>
        <div id="lspDetectBox" class="mono" style="margin-bottom:10px">Detecting installed LSP servers...</div>
        <div class="row" style="margin-bottom:8px">
          <input id="lspFile" value="demo.py" style="max-width:160px" />
          <button class="primary" onclick="runLspCheck()">Run LSP Check</button>
        </div>
        <textarea id="lspCode" rows="5" class="mono" style="width:100%">def greet(name: str) -> str:
    return f"Hello, {name}!"
</textarea>
        <div id="lspOut" class="mono" style="margin-top:8px; color:var(--muted)"></div>
      </div>

      <div class="card">
        <h2>MCP Auto-Introspector &amp; LittleBit MCP Server</h2>
        <div class="sub" style="margin-bottom:10px">Connect to ANY stdio MCP server to auto-generate a verified local Business Skill Pack (schema-valid tool calls + destructive ABSTAINs) in 3 seconds!</div>
        <div class="row" style="margin-bottom:8px">
          <input id="mcpName" value="littlebit-hermes" style="max-width:180px" placeholder="Server name" />
          <input id="mcpCmd" placeholder="Stdio command (auto-filled with LittleBit MCP server)" />
          <button class="good" onclick="introspectMcpNow()">Introspect → Skill Pack</button>
        </div>
        <div id="mcpOut" class="mono" style="margin-bottom:10px; color:var(--muted)"></div>
        <h2>Expose A LittleBit Of Hermes Over MCP (Hermes / Claude Code / Codex / Cursor)</h2>
        <pre id="mcpYamlBox" class="mono" style="background:#0c0c0f; padding:10px; border-radius:8px; border:1px solid var(--border); overflow-x:auto; margin:0">Loading config...</pre>
      </div>
    </div>
  </div>

  <div id="tab-models" class="panel">
    <div class="card" style="margin-bottom:14px">
      <h2>Local Models Ready to Serve</h2>
      <div id="localBox">Loading...</div>
    </div>
    <div class="card" style="margin-bottom:14px">
      <h2>Download Any Model (HuggingFace Repo or URL)</h2>
      <div class="row">
        <input id="customSrc" placeholder="e.g. AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF or org/repo:file.gguf" />
        <button class="primary" onclick="downloadCustom()">Download</button>
      </div>
      <div id="dlJobsBox" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="row" style="justify-content:space-between; margin-bottom:10px">
        <div>
          <h2 style="margin:0 0 8px">Auto-Updating HuggingFace Hub (<span id="syncTime">...</span>)</h2>
          <div class="row" id="chipRow">
            <span class="chip active" onclick="setChip('all', this)">All</span>
            <span class="chip" onclick="setChip('uncensored', this)">Uncensored Dec 2026</span>
            <span class="chip" onclick="setChip('qwen4', this)">Qwen 4</span>
            <span class="chip" onclick="setChip('fits', this)">Fits Device</span>
            <span class="chip" onclick="setChip('littlebit', this)">Sub-1-Bit LittleBit</span>
          </div>
        </div>
        <div class="row">
          <input id="searchBox" placeholder="Filter or search all HuggingFace..." />
          <button onclick="renderFiltered()">Filter</button>
          <button onclick="searchHF()">Search HF</button>
        </div>
      </div>
      <div style="overflow-x:auto">
        <table>
          <thead><tr><th>Model &amp; Quant</th><th>Size</th><th>Hardware Fit</th><th>Updated</th><th>Action</th></tr></thead>
          <tbody id="catBody"></tbody>
        </table>
      </div>
    </div>
  </div>

  <div id="tab-train" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2>Step 1 — Build Unified Hermes Dataset</h2>
        <div class="sub" style="margin-bottom:10px">Combines scrubbed Hermes conversations, passive cloud captures, installed Business Skill Packs, hot-loaded skills, and 2× upweighted feedback fixes.</div>
        <button class="good" onclick="buildDataset()">↻ Build Training Dataset</button>
        <div id="dsBox" class="mono" style="margin-top:8px; color:var(--muted)">Ready.</div>
      </div>
      <div class="card">
        <h2>Step 2 — Train &amp; Export LittleBit-3.5 on RTX 3060 Ti</h2>
        <div class="row" style="margin-bottom:8px">
          <input id="trModel" value="Qwen/Qwen3-0.6B" placeholder="Base model (e.g. Qwen/Qwen3-0.6B, Qwen/Qwen3-1.7B)" />
        </div>
        <div class="row" style="margin-bottom:8px">
          <select id="trMode">
            <option value="skeleton">LittleBit-3.5 Dense-Skeleton Hybrid (DAW-ITQ + Scale-First — Recommended)</option>
            <option value="full">LittleBit-3.5 Full Sub-1-Bit (DAW-ITQ + Sink-Free MSE)</option>
            <option value="lora">Native LoRA Specialist SFT (BF16 → Merge → LittleBit-3)</option>
          </select>
        </div>
        <div class="row">
          <label class="sub">Steps <input id="trSteps" type="number" value="140" style="width:82px; min-width:70px" /></label>
          <label class="sub">BPW <input id="trBpw" type="number" step="0.05" value="0.55" style="width:76px; min-width:65px" /></label>
          <button class="primary" onclick="startTrain()">▶ Start GPU Training</button>
        </div>
      </div>
    </div>
    <div class="card">
      <h2>Live Training Observatory (SVG Loss Curve · Auto-Updates Every 2.5s)</h2>
      <div id="trainJobsBox">Loading...</div>
    </div>
  </div>

  <div id="tab-chat" class="panel">
    <div class="card">
      <h2>Live Local Chat (<span id="chatModelLabel">checking...</span>)</h2>
      <div id="chatLog" class="chat-log"><div class="sub">Talk directly to your running local model on :11435 ($0/token).</div></div>
      <div class="row">
        <input id="chatInput" placeholder="Send a prompt..." onkeydown="if(event.key==='Enter') sendChat()" />
        <button class="primary" onclick="sendChat()">Send</button>
        <button onclick="$('chatLog').innerHTML=''">Clear</button>
      </div>
    </div>
  </div>

  <div id="tab-media" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2>Media Studio — image, speech, music, video on local models</h2>
        <div class="sub" style="margin-bottom:10px">LittleBit plans; each generator runs in the interpreter named by <span class="mono">LITTLEBIT_MEDIA_PYTHON</span> with its own weights. Every job records seconds, seed and measured peak VRAM.</div>
        <div class="row" style="margin-bottom:8px">
          <select id="medEntry" onchange="medEntryChanged()"></select>
        </div>
        <div class="row" style="margin-bottom:8px">
          <input id="medPrompt" placeholder="a red fox in fresh snow at dawn, sharp wildlife photo" onkeydown="if(event.key==='Enter') runMediaJob()" />
          <button class="primary" onclick="runMediaJob()">▶ Generate</button>
        </div>
        <div class="row" style="margin-bottom:8px">
          <label class="sub">Steps <input id="medSteps" type="number" min="1" value="1" style="width:70px;min-width:64px" /></label>
          <label class="sub" id="medDurWrap" style="display:none">Seconds <input id="medDur" type="number" min="1" max="60" value="8" style="width:70px;min-width:64px" /></label>
          <label class="sub">Seed <input id="medSeed" type="number" placeholder="random" style="width:96px;min-width:86px" /></label>
          <button onclick="refreshMediaCatalog()">Refresh</button>
        </div>
        <div id="medAssess" class="sub mono">Loading media catalog...</div>
      </div>
      <div class="card">
        <h2>Latest output</h2>
        <div id="medOut" class="sub">Nothing generated yet.</div>
      </div>
    </div>
    <div class="card">
      <h2>Media jobs</h2>
      <div id="medJobsBox" class="mono sub">Loading...</div>
    </div>
  </div>

  <div id="tab-s25" class="panel">
    <div class="card" style="margin-bottom:14px">
      <h2>Samsung Galaxy S25 Ultra Edge Runtime</h2>
      <div id="s25Box" class="mono">Checking ADB...</div>
    </div>
    <div class="card">
      <h2>Zero-PC Offline Termux Setup</h2>
      <pre class="mono" style="background:#0c0c0f; padding:12px; border-radius:8px; border:1px solid var(--border); overflow-x:auto">bash /sdcard/littlebit-hermes/s25_termux_install.sh
~/littlebit-hermes/serve.sh ~/littlebit-hermes/models/&lt;model&gt;.gguf
# Open http://127.0.0.1:11435 in Chrome on your Galaxy S25 Ultra</pre>
    </div>
  </div>
</div>

<script>
const $ = id => document.getElementById(id);
let catalogData = [];
let activeChip = 'all';
let selectedArchScope = 'focused';
let lastArchPlan = null;
let shadowEnabled = true;

function showTab(name, btn) {
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
  $('tab-' + name).classList.add('active');
  if (btn) btn.classList.add('active');
  if (name === 'reflex') { refreshReflex(); refreshShadow(); }
  if (name === 'swarm') { refreshSwarmUI(); planSwarmUI(); }
  if (name === 'bridges') refreshBridges();
  if (name === 'architect') refreshArchJobs();
  if (name === 'train') pollLive();
  if (name === 'media') refreshMedia();
}
function setChip(chip, el) {
  activeChip = chip;
  document.querySelectorAll('#chipRow .chip').forEach(c => c.classList.remove('active'));
  el.classList.add('active');
  renderFiltered();
}
function toast(msg, isErr=false) {
  $('toast').style.color = isErr ? 'var(--bad)' : 'var(--good)';
  $('toast').textContent = msg;
}
async function api(path, opts={}) {
  const r = await fetch(path, opts);
  return await r.json();
}
function fmtEta(s) {
  if (s == null || !isFinite(s) || s <= 0) return 'calculating...';
  const m = Math.floor(s / 60), r = Math.floor(s % 60);
  return m > 0 ? `${m}m ${r}s` : `${r}s`;
}
function fitPill(fit) {
  if (!fit) return '';
  const cls = fit.fits ? (fit.tier.includes('full_gpu') || fit.tier.includes('fast') ? 'good' : 'warn') : 'bad';
  return `<span class="pill ${cls}">${fit.label}</span>`;
}
function pickScope(scope, el) {
  selectedArchScope = scope;
  document.querySelectorAll('#archScopeGrid .scope-card').forEach(c => c.classList.remove('selected'));
  if (el) el.classList.add('selected');
  $('archPartsPicker').style.display = scope === 'parts' ? 'block' : 'none';
}
async function planArchitect() {
  const goal = $('archGoal').value.trim();
  if (!goal) { toast('Describe what you want this model for first.', true); return; }
  toast('Probing hardware, matching packs & searching Hermes Skill Shop...');
  const r = await api('/api/architect/plan', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({goal, target_device: $('devSelect').value, quality_tier: $('archTier').value})
  });
  if (!r.ok) { toast(r.error || 'Plan failed', true); return; }
  lastArchPlan = r;
  $('archPlanWrap').style.display = 'block';
  const m = r.recommended_model || {};
  $('archModelId').value = m.model_id || 'Qwen/Qwen3-0.6B';
  $('archSteps').value = m.steps || 65;
  $('archModelBox').innerHTML =
    `<div><span class="pill good">${m.tier || 'auto'}</span> <b>${m.model_id}</b> · <span class="mono">${m.mode}</span> · ~${m.est_gguf_mb} MB GGUF ` +
    `${m.cached_locally ? '<span class="pill good">Cached Locally</span>' : '<span class="pill warn">Will Fetch HF Weights</span>'}</div>` +
    `<div style="margin-top:6px">${m.why || ''}</div>`;
  const selSet = new Set(r.selected_packs || []);
  $('archPacksBox').innerHTML = (r.matched_packs || []).map(p =>
    `<label class="chk"><input type="checkbox" name="archPack" value="${p.pack_id}" ${selSet.has(p.pack_id)?'checked':''}/> ${p.name}</label>`
  ).join('');
  const shops = r.skill_shop_matches || [];
  $('archShopBox').innerHTML = shops.length ? shops.map((s, idx) =>
    `<label class="chk"><input type="checkbox" name="archShop" value="${s.identifier}" ${idx < 2 ? 'checked' : ''}/> ${s.name} <span class="mono" style="color:var(--dim)">(${s.source})</span></label>`
  ).join('') : '<span class="sub">No Skill Shop matches found for this query (you can still search in Tab 2).</span>';
  $('archLocalSkillsBox').innerHTML = (r.local_hermes_skills || []).map(s =>
    `<label class="chk"><input type="checkbox" name="archLocalSkill" value="${s.skill_id}"/> ${s.title}</label>`
  ).join('') || '<span class="sub">Click Hot-Load Hermes Skills first to see local skills.</span>';
  toast('Plan ready! Confirm your Hermes Scope (Focused / Parts / All) and click Build.');
}
async function launchArchitectBuild() {
  const goal = $('archGoal').value.trim();
  if (!goal) { toast('Enter a model goal first.', true); return; }
  const packs = Array.from(document.querySelectorAll('input[name="archPack"]:checked')).map(i => i.value);
  const shops = Array.from(document.querySelectorAll('input[name="archShop"]:checked')).map(i => i.value);
  const skills = Array.from(document.querySelectorAll('input[name="archLocalSkill"]:checked')).map(i => i.value);
  const payload = {
    goal,
    hermes_scope: selectedArchScope,
    target_device: $('devSelect').value,
    model_id: $('archModelId').value.trim() || undefined,
    steps: Number($('archSteps').value || 65),
    selected_packs: packs,
    skill_shop_identifiers: shops,
    selected_skills: skills,
    auto_serve: true,
    auto_eval: true,
  };
  toast(`Starting Architect build (${selectedArchScope} scope)...`);
  const r = await api('/api/architect/build', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)});
  toast(r.ok ? `Architect job ${r.job_id} launched! Training -> Auto-Test -> Auto-Serve.` : r.error, !r.ok);
  refreshArchJobs();
}
async function planSwarmUI() {
  const preset_id = $('swarmPreset').value;
  const r = await api('/api/swarm/plan', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({preset_id, target_device: $('devSelect').value})});
  if (!r.ok) return;
  const v = r.vram_budget || {};
  $('swarmPlanBox').innerHTML =
    `<div style="margin-bottom:6px"><b>${r.name}</b> · Recommended: <span class="pill good">${r.recommended_mode}</span></div>` +
    `<div class="mono">Live Usable Free VRAM: <b>${v.live_usable_free_mib} MiB</b> / ${v.total_mib} MiB<br>` +
    `Option A (Multi-Port :11441+): <b>${v.option_a_multi_port_mib} MiB</b> ${v.option_a_fits_live_vram?'<span class="pill good">FITS</span>':'<span class="pill bad">TOO LARGE</span>'}<br>` +
    `Option B (Shared-Base Multi-LoRA :11440): <b>${v.option_b_shared_base_lora_mib} MiB</b> ${v.option_b_fits_live_vram?'<span class="pill good">FITS</span>':'<span class="pill bad">TOO LARGE</span>'} (saves ${v.vram_saved_by_option_b_mib} MiB)</div>` +
    `<div style="margin-top:8px">${(r.roles||[]).map(x => `<span class="pill lb" style="margin:2px">${x.role} (${x.size_class})</span>`).join('')}</div>`;
}
async function refreshSwarmUI() {
  const [st, ast] = await Promise.all([api('/api/swarm/status'), api('/api/swarm/assets')]);
  if (st.running) {
    $('swarmStatusBox').innerHTML = `<span class="pill good">ONLINE · ${st.mode}</span> (${st.agent_count} active)<br>` +
      (st.agents||[]).map(a => `↳ <b>${a.role}</b> @ :${a.port}${a.lora_id != null ? ` (lora #${a.lora_id})` : ''} ${a.healthy ? '<span class="pill good">OK</span>' : '<span class="pill bad">DOWN</span>'}`).join('<br>');
  } else {
    $('swarmStatusBox').innerHTML = `<span class="pill warn">STOPPED</span> · Use <code>littlebit_swarm</code> or build a preset to launch Option A or Option B.`;
  }
  const sgg = (ast.standalone_ggufs||[]), lgg = (ast.lora_ggufs||[]);
  $('swarmAssetsBox').innerHTML =
    `<b>Standalone GGUFs (Option A, ${sgg.length}):</b> ${sgg.slice(0,8).map(x=>`${x.name} (${x.size_mb} MB)`).join(' · ') || 'none'}<br>` +
    `<b>LoRA Adapter GGUFs (Option B, ${lgg.length}):</b> ${lgg.slice(0,12).map(x=>`${x.name} (${x.size_mb} MB)`).join(' · ') || 'none yet — every LoRA train now exports a tiny -lora.gguf automatically!'}`;
}
async function stopSwarmUI() {
  await api('/api/swarm/stop', {method:'POST'});
  toast('Stopped active swarm.');
  refreshSwarmUI();
}
async function dispatchSwarmUI() {
  const prompt = $('swarmPrompt').value.trim(); if (!prompt) return;
  $('swarmDispatchOut').innerHTML = '<span class="mono">Firing all active swarm specialists simultaneously...</span>';
  const r = await api('/api/swarm/dispatch', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({prompt})});
  if (!r.ok) { $('swarmDispatchOut').innerHTML = `<span style="color:var(--bad)">${r.error}</span>`; return; }
  $('swarmDispatchOut').innerHTML =
    `<div class="mono" style="margin-bottom:6px">Mode: <b>${r.mode}</b> · Fired: <b>${r.agents_fired}</b> · Total Parallel Wall Time: <b>${r.wall_time_ms} ms</b></div>` +
    (r.results||[]).map(x => `<div class="card-sub" style="margin-bottom:6px">
      <div class="row" style="justify-content:space-between"><b>${x.role}</b><span class="pill ${x.decision==='execute'?'good':'warn'}">${x.decision} (${x.reason}) · ${x.latency_ms}ms · ${x.tps} tok/s</span></div>
      <pre class="mono" style="margin:6px 0 0; white-space:pre-wrap">${(x.response||'').replace(/</g,'&lt;')}</pre>
    </div>`).join('');
}

async function refreshArchJobs() {
  const r = await api('/api/architect/status');
  const jobs = r.jobs || [];
  if (!jobs.length) return;
  $('archJobsBox').innerHTML = jobs.slice(0, 6).map(j => {
    const st = j.stage || 'starting';
    const cls = st === 'completed' ? 'good' : (j.alive ? 'lb' : (st === 'failed' ? 'bad' : 'warn'));
    const tr = j.training || {};
    const ev = j.evaluation || {};
    const evalHtml = ev.skills_evaluated ? `<span class="pill ${ev.avg_eval_pass_rate >= 0.8 ? 'good' : 'warn'}">Live Eval ${Math.round((ev.avg_eval_pass_rate||0)*100)}% · Graduated: ${(ev.graduated_skills||[]).join(', ') || 'none'}</span>` : '';
    return `<div class="card-sub" style="margin-bottom:8px">
      <div class="row" style="justify-content:space-between">
        <div><span class="pill ${cls}">${st}${j.alive?' · LIVE':''}</span> <b>${j.goal || j.job_id}</b> <span class="pill lb">scope:${j.hermes_scope || 'focused'}</span></div>
        <div class="row">${evalHtml}${tr.final_gguf ? `<button class="good" onclick='serve("${tr.final_gguf.replace(/"/g,"&quot;")}")'>▶ Serve</button>` : ''}</div>
      </div>
      <div class="mono" style="color:var(--muted); margin-top:6px">
        Model: ${j.model_id || '?'} · Packs: ${(j.staged_packs||[]).join(', ') || '-'} · Skill Shop: ${(j.staged_shop_skills||[]).length}
        ${tr.end_loss != null ? ` · Loss ${tr.start_loss}→${tr.end_loss} (${tr.final_size_mb || '?'} MB)` : ''}
      </div>
    </div>`;
  }).join('');
}

async function refreshReflex() {
  const [led, pks] = await Promise.all([api('/api/reflex/ledger'), api('/api/reflex/packs')]);
  $('ledgerCounts').textContent = `${led.mastered_count || 0} mastered · ${led.learning_count || 0} learning · ${led.untrained_count || 0} untrained (${led.total_skills || 0} total)`;
  $('packsGrid').innerHTML = (pks.packs || []).map(p => `
    <div class="card-sub">
      <div class="row" style="justify-content:space-between; margin-bottom:6px">
        <b>${p.name}</b>
        <span class="pill lb">${p.domain}</span>
      </div>
      <div class="sub" style="margin-bottom:10px">${p.description}</div>
      <div class="row" style="justify-content:space-between">
        <span class="mono" style="color:var(--dim)">${p.example_count} examples</span>
        <button class="good" onclick='installPack("${p.pack_id}")'>Install Pack</button>
      </div>
    </div>
  `).join('');

  const skills = (led.skills || []).slice().sort((a,b) => (b.can_execute - a.can_execute) || (b.examples_collected - a.examples_collected));
  $('ledgerBody').innerHTML = skills.slice(0, 60).map(s => {
    const cls = s.status === 'mastered' ? 'good' : (s.status === 'learning' ? 'warn' : 'bad');
    const lbl = s.status === 'mastered' ? 'MASTERED ($0)' : (s.status === 'learning' ? 'LEARNING (ABSTAINS)' : 'UNTRAINED (ABSTAINS)');
    return `<tr>
      <td><b>${s.title}</b><div class="mono" style="color:var(--dim)">${s.skill_id}</div></td>
      <td class="mono">${s.domain}</td>
      <td><span class="pill ${cls}">${lbl}</span><div class="mono" style="color:var(--dim); margin-top:3px">${s.examples_trained} trained / ${s.examples_collected} collected</div></td>
      <td class="mono">${Math.round((s.eval_pass_rate || 0)*100)}%</td>
      <td class="mono" style="color:var(--muted)">${(s.allowed_tools||[]).join(', ') || 'text'}</td>
      <td><button onclick='runLiveEval("${s.skill_id}")'>▶ Run Live Eval</button></td>
    </tr>`;
  }).join('') || '<tr><td colspan="6" class="sub">No skills registered yet. Click "Hot-Load Hermes Skills" or install a Business Pack above.</td></tr>';
}

async function runLiveEval(sid) {
  toast(`Running real live Eval + Red-Team ABSTAIN suite for '${sid}' on :11435...`);
  const r = await api('/api/reflex/run_eval', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({skill_id: sid})});
  if (!r.ok) { toast(r.error || 'Eval failed', true); return; }
  const pct = Math.round((r.eval_pass_rate || 0) * 100);
  const abPct = Math.round((r.abstain_pass_rate || 0) * 100);
  toast(`Eval '${sid}': ${r.passed_cases}/${r.total_cases} (${pct}%, ABSTAIN safety ${abPct}%) -> ${r.graduated ? 'GRADUATED TO MASTERED!' : 'Stayed LEARNING (failures logged to feedback queue)'}`, !r.graduated);
  refreshReflex();
}
async function refreshShadow() {
  const s = await api('/api/shadow/status');
  shadowEnabled = !!s.enabled;
  $('shadowToggleBtn').textContent = shadowEnabled ? 'Shadow Mode: ON (Click to Pause)' : 'Shadow Mode: OFF (Click to Enable)';
  $('shadowToggleBtn').className = shadowEnabled ? 'good' : '';
  $('shadowBox').innerHTML = `Status: <span class="pill ${shadowEnabled?'good':'warn'}">${shadowEnabled?'ACTIVE':'PAUSED'}</span> · Total shadow comparisons: <b>${s.total_shadow_runs || 0}</b> · Rolling agreement: <b>${Math.round((s.overall_agreement_rate||0)*100)}%</b> (auto-graduates at ≥${s.min_runs_to_graduate||5} runs &amp; ≥${Math.round((s.min_agreement_to_graduate||0.9)*100)}%)`;
  $('shadowEvents').innerHTML = (s.recent_events || []).slice(0, 6).map(e =>
    `<div><span class="pill ${e.agreed?'good':'bad'}">${e.agreed?'MATCH':'DIFF'}</span> ${e.skill_id} (${e.match_kind} ${Math.round((e.score||0)*100)}%)</div>`
  ).join('') || 'No shadow comparisons yet — cloud Hermes turns will automatically shadow-compare here.';
}
async function toggleShadow() {
  await api('/api/shadow/toggle', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({enabled: !shadowEnabled})});
  refreshShadow();
}
async function searchShop() {
  const q = $('shopQuery').value.trim(); if (!q) return;
  $('shopResults').innerHTML = '<span class="mono">Searching Hermes Skill Shop...</span>';
  const r = await api(`/api/skill_shop/search?q=${encodeURIComponent(q)}`);
  if (!r.ok || !(r.results||[]).length) { $('shopResults').innerHTML = `<span class="sub">${r.error || 'No results found.'}</span>`; return; }
  $('shopResults').innerHTML = r.results.map(it => `
    <div class="card-sub" style="margin-bottom:6px; padding:8px 10px">
      <div class="row" style="justify-content:space-between">
        <div><b>${it.name}</b> <span class="pill lb">${it.source}</span><div class="sub">${it.description}</div></div>
        <button class="good" onclick='stageShop("${it.identifier.replace(/"/g,"&quot;")}")'>+ Stage for Training</button>
      </div>
    </div>`).join('');
}
async function stageShop(ident) {
  toast(`Inspecting & synthesizing atomic training examples from '${ident}'...`);
  const r = await api('/api/skill_shop/stage', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({identifier: ident})});
  toast(r.ok ? `Staged '${r.skill_id}' (${r.examples_staged} examples + ${r.eval_cases_staged} eval cases)!` : r.error, !r.ok);
  refreshReflex();
}
async function createPackNow() {
  const pack_id = $('pkId').value.trim();
  const title = $('pkName').value.trim() || pack_id;
  const template = $('pkTemplate').value;
  const triggers = $('pkTriggers').value.split(',').map(s => s.trim()).filter(Boolean);
  const u = $('pkExUser').value.trim(), a = $('pkExAsst').value.trim();
  const examples = (u && a) ? [{user: u, assistant: a}] : [];
  const r = await api('/api/packs/create', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({pack_id, name: title, template, triggers, examples})});
  $('pkOut').textContent = r.ok ? `Created ${r.pack_path} (${r.examples_count} examples + ${r.eval_cases_count} evals).` : `Error: ${r.error}`;
  toast(r.ok ? `Pack '${r.pack_id}' created & installed!` : r.error, !r.ok);
  refreshReflex();
}
async function verifyPacksNow() {
  toast('Running structural, ABSTAIN-boundary & trigger self-tests on all packs...');
  const r = await api('/api/packs/verify', {method:'POST'});
  $('pkOut').textContent = r.ok ? `ALL ${r.pack_count} packs PASSED self-tests!` : `Issues: ${JSON.stringify(r.reports.filter(x=>!x.ok))}`;
  toast(r.ok ? `All ${r.pack_count} packs passed self-tests!` : 'Some packs reported issues', !r.ok);
}
async function crystallizeQuick() {
  const sid = prompt('Enter new skill-id (e.g. agency-site-gen):'); if (!sid) return;
  const goal = prompt('What repeatable workflow should this skill handle?') || `Execute ${sid} end-to-end`;
  const r = await api('/api/reflex/crystallize', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({skill_id: sid, title: sid.replace(/-/g,' '), workflow_goal: goal})});
  toast(r.ok ? `Crystallized '${r.skill_id}' (${r.examples_generated} multi-client examples).` : r.error, !r.ok);
  refreshReflex();
}
async function refreshBridges() {
  const [lsp, mcp] = await Promise.all([api('/api/lsp/detect'), api('/api/mcp/discover')]);
  const srvs = lsp.servers || {};
  $('lspDetectBox').innerHTML = Object.entries(srvs).map(([lang, info]) =>
    `<span class="pill ${info.available?'good':'warn'}" style="margin:2px">${lang}: ${info.available ? info.binary : (info.builtin_fallback ? 'python-ast' : 'not installed')}</span>`
  ).join(' ');
  const own = mcp.builtin_littlebit_mcp || {};
  if (!$('mcpCmd').value && own.command) $('mcpCmd').value = own.command.join(' ');
  $('mcpYamlBox').textContent = own.hermes_config_yaml || '';
}
async function runLspCheck() {
  const filename = $('lspFile').value.trim() || 'demo.py';
  const content = $('lspCode').value;
  $('lspOut').textContent = 'Running LSP check...';
  const r = await api('/api/lsp/check', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({filename, content})});
  $('lspOut').style.color = r.ok ? 'var(--good)' : 'var(--bad)';
  $('lspOut').textContent = r.ok
    ? `PASS (${r.server_used}) · 0 errors · symbols: ${(r.symbols||[]).join(', ') || 'none'}`
    : `FAIL (${r.server_used}): ` + (r.errors||[]).map(e => `L${e.line}: ${e.message}`).join(' | ');
}
async function introspectMcpNow() {
  const server_name = $('mcpName').value.trim() || 'mcp-server';
  const command = $('mcpCmd').value.trim();
  if (!command) { toast('Enter stdio MCP command first.', true); return; }
  $('mcpOut').textContent = `Connecting to MCP server '${server_name}'...`;
  const r = await api('/api/mcp/introspect', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({server_name, command})});
  $('mcpOut').style.color = r.ok ? 'var(--good)' : 'var(--bad)';
  $('mcpOut').textContent = r.ok
    ? `Created pack '${r.pack_id}' (${r.tools_discovered} tools discovered, ${r.examples_generated} examples + ABSTAIN boundary)!`
    : `Error: ${r.error}`;
  if (r.ok) refreshReflex();
}

async function installPack(pid) {
  toast(`Installing business pack '${pid}'...`);
  const r = await api('/api/reflex/install_pack', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({pack_id: pid})});
  toast(r.ok ? `Installed '${pid}' (${r.examples_staged} examples staged). Skills abstain until trained & tested.` : r.error, !r.ok);
  refreshReflex();
}
async function hotloadSync() {
  toast('Scanning ~/.agents/skills and Hermes session history...');
  const r = await api('/api/reflex/hotload_sync', {method:'POST'});
  toast(r.ok ? `Hot-loaded ${r.skills_scanned} skills (${r.new_or_updated_count} new/updated, ${r.history_traces_matched} historical traces matched).` : r.error, !r.ok);
  refreshReflex();
  pollLive();
}
async function testReflex() {
  const prompt = $('rxPrompt').value.trim();
  if (!prompt) return;
  $('rxResult').innerHTML = '<span class="mono">Evaluating 3 Abstain-First gates (5 checks)...</span>';
  const r = await api('/api/reflex/evaluate', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({prompt})});
  const isExec = r.decision === 'execute';
  const g = r.gates || {};
  const gateHtml = [
    ['Skill Matched', g.skill_matched],
    ['Muscle Memory Mastered', g.muscle_memory_mastered],
    ['Tool & Safety Check', g.schema_and_safety],
    ['LSP Code Verified', g.lsp_verified !== false],
    ['Confidence Floor', g.confidence_ok],
  ].map(([lbl, ok]) => `<div class="gate-item ${ok?'pass':'fail'}">${ok?'✓':'✕'} ${lbl}</div>`).join('');
  $('rxResult').innerHTML =
    `<div class="row" style="justify-content:space-between">` +
    `<div><span class="pill ${isExec?'good':'warn'}">${isExec?'EXECUTE LOCALLY ($0)':'ABSTAIN — ESCALATE'}</span> <span class="mono" style="color:var(--muted)">reason=${r.reason}</span></div>` +
    `<span class="mono" style="color:var(--dim)">${r.latency_ms||0} ms · conf ${Math.round((r.confidence||0)*100)}%</span></div>` +
    `<div class="gate-grid">${gateHtml}</div>` +
    `<div style="margin-top:6px">${(r.honest_message||'').replace(/</g,'&lt;')}</div>` +
    (r.response_text ? `<pre class="mono" style="margin-top:8px; background:#09090b; padding:10px; border-radius:6px; border:1px solid var(--border); white-space:pre-wrap">${r.response_text.replace(/</g,'&lt;')}</pre>` : '');
}

function renderCatalog(items) {
  const dev = $('devSelect').value;
  $('catBody').innerHTML = items.map(e => {
    const f = (e.fit && e.fit[dev]) || {};
    const lb = e.is_littlebit ? '<span class="pill lb">LittleBit</span> ' : '';
    const unc = /uncensored|abliterated|heretic/i.test(e.repo + ' ' + (e.quant_hint||'')) ? '<span class="pill warn">Uncensored</span> ' : '';
    const src = e.needs_convert ? e.repo : `${e.repo}::${e.filename}`;
    return `<tr>
      <td>${lb}${unc}<b>${e.repo}</b><div class="mono" style="color:var(--dim)">${e.filename}</div><div class="sub">${e.quant_hint || ''}</div></td>
      <td class="mono">${e.size_mib} MiB</td>
      <td>${fitPill(f)}</td>
      <td class="mono" style="color:var(--dim)">${(e.last_modified || '').slice(0,10) || 'live'}</td>
      <td><button class="primary" onclick='dl("${src.replace(/"/g, "&quot;")}")'>Download</button></td>
    </tr>`;
  }).join('') || '<tr><td colspan="5" class="sub">No matches.</td></tr>';
}
function renderFiltered() {
  const dev = $('devSelect').value;
  const q = $('searchBox').value.trim().toLowerCase();
  let list = catalogData.slice();
  if (activeChip === 'uncensored') list = list.filter(e => /uncensored|abliterated|heretic/i.test(e.repo + ' ' + (e.quant_hint||'')));
  else if (activeChip === 'qwen4') list = list.filter(e => /qwen4/i.test(e.repo));
  else if (activeChip === 'fits') list = list.filter(e => e.fit && e.fit[dev] && e.fit[dev].fits);
  else if (activeChip === 'littlebit') list = list.filter(e => e.is_littlebit || /littlebit|nanoquant|q1_0/i.test(e.repo));
  if (q) list = list.filter(e => JSON.stringify(e).toLowerCase().includes(q));
  renderCatalog(list);
}
function renderLocal(models) {
  if (!models.length) { $('localBox').innerHTML = '<div class="sub">No local GGUFs yet.</div>'; return; }
  $('localBox').innerHTML = `<table><thead><tr><th>Model</th><th>Size</th><th>REA</th><th>Actions</th></tr></thead><tbody>` +
    models.map(m => `<tr>
      <td><b>${m.name}</b><div class="mono" style="color:var(--dim)">${m.path}</div></td>
      <td class="mono">${m.size_mib} MiB</td>
      <td>${m.rea_evidence_id ? '<span class="pill good">Verified</span>' : '<span class="pill warn">Unchecked</span>'}</td>
      <td class="row">
        <button class="good" onclick='serve("${m.path.replace(/"/g,"&quot;")}")'>▶ Serve</button>
        <button onclick='deployS25("${m.path.replace(/"/g,"&quot;")}")'>Push S25</button>
        <button onclick='verifyREA("${m.path.replace(/"/g,"&quot;")}")'>REA</button>
      </td>
    </tr>`).join('') + '</tbody></table>';
}
function svgLossChart(hist) {
  if (!hist || hist.length < 2) return '';
  const vals = hist.map(h => Number(h.loss || 0));
  const mn = Math.min(...vals), mx = Math.max(...vals, mn + 1e-3);
  const pts = vals.map((v, i) => `${(10 + (i / (vals.length - 1)) * 580).toFixed(1)},${(120 - ((v - mn) / (mx - mn)) * 100).toFixed(1)}`).join(' ');
  return `<svg class="chart" viewBox="0 0 600 135" preserveAspectRatio="none">
    <polyline fill="none" stroke="#34d399" stroke-width="2" points="${pts}" />
    <text x="12" y="16" fill="#a1a1aa" font-size="11">Loss ${vals[0].toFixed(2)} → ${vals[vals.length-1].toFixed(2)}</text>
  </svg>`;
}
function renderTrainJobs(jobs) {
  if (!jobs || !jobs.length) { $('trainJobsBox').innerHTML = '<div class="sub">No training jobs yet.</div>'; return; }
  $('trainJobsBox').innerHTML = jobs.slice(0, 6).map(j => {
    const st = j.status || 'unknown';
    const cls = st === 'completed' ? 'good' : (j.alive ? 'lb' : (st === 'failed' ? 'bad' : 'warn'));
    const rep = j.report || {};
    const hist = rep.loss_history || [];
    const latest = j.latest || (hist.length ? hist[hist.length - 1] : null);
    const gguf = (rep.export && rep.export.final_gguf) || '';
    const pct = j.total_steps ? Math.min(100, Math.round((j.step || 0) * 100 / j.total_steps)) : (st === 'completed' ? 100 : 10);
    return `<div class="card-sub" style="margin-bottom:10px">
      <div class="row" style="justify-content:space-between">
        <div><span class="pill ${cls}">${st}${j.alive ? ' · LIVE' : ''}</span> <b>${j.job_id}</b> <span class="mono" style="color:var(--dim)">${j.model_id || ''}</span></div>
        <div class="row">
          ${j.alive ? `<button class="bad" onclick='stopTrain("${j.job_id}")'>Stop</button>` : ''}
          ${gguf ? `<button class="good" onclick='serve("${gguf.replace(/"/g,"&quot;")}")'>▶ Serve GGUF</button>` : ''}
        </div>
      </div>
      <div class="bar-bg"><div class="bar-fg good" style="width:${pct}%"></div></div>
      <div class="mono" style="color:var(--muted); margin-bottom:6px">
        ${latest ? `Step ${latest.step}/${j.total_steps || rep.steps || '?'} (${latest.phase || 'train'}) · Loss ${latest.loss} · PPL ${latest.ce_ppl} · HidMSE ${latest.hid_mse ?? '-'}` : `Elapsed ${j.elapsed_s || 0}s`}
        · Peak VRAM ${j.vram_peak_mb || rep.peak_vram_mb || 0} MiB${gguf ? ` · ${rep.export.final_size_mb} MiB` : ''}
      </div>
      ${svgLossChart(hist)}
    </div>`;
  }).join('');
}

async function pollLive() {
  try {
    const [hw, srv, jobsRes, dlsRes, hl] = await Promise.all([
      api('/api/hardware'), api('/api/status'), api('/api/train/status'), api('/api/downloads'), api('/api/reflex/hotload_status')
    ]);
    const ld = hw.linux, sd = hw.s25_ultra;
    const vUsed = Math.max(0, (ld.vram_total_mib || 8192) - (ld.vram_free_mib || 0));
    const vPct = Math.round(vUsed * 100 / (ld.vram_total_mib || 8192));
    const rUsed = Math.max(0, (ld.ram_total_mib || 32000) - (ld.ram_available_mib || 0));
    const rPct = Math.round(rUsed * 100 / (ld.ram_total_mib || 32000));
    $('hwMeters').innerHTML =
      `RTX 3060 Ti VRAM: <b>${vUsed} / ${ld.vram_total_mib} MiB</b> (${vPct}%)` +
      `<div class="bar-bg"><div class="bar-fg" style="width:${vPct}%"></div></div>` +
      `System RAM: <b>${rUsed} / ${ld.ram_total_mib} MiB</b> (${rPct}%)` +
      `<div class="bar-bg"><div class="bar-fg good" style="width:${rPct}%"></div></div>`;

    const ls = srv.linux, s25 = srv.s25_ultra_bridge;
    $('srvBox').innerHTML =
      `Linux :${ls.port} ${ls.running ? '<span class="pill good">ONLINE</span> ' + ls.alias : '<span class="pill warn">STOPPED</span>'}<br>` +
      `<div style="margin-top:6px">S25 :${s25.port} ${s25.running ? '<span class="pill good">ONLINE</span>' : '<span class="pill">STANDBY</span>'}</div>` +
      (ls.running ? `<div style="margin-top:8px"><button onclick="stopSrv()">Stop Server</button></div>` : '');
    $('chatModelLabel').textContent = ls.running ? `${ls.alias} @ :${ls.port}` : 'Offline';
    $('s25Box').innerHTML = `Chip: ${sd.cpu_model} (-t ${sd.recommended_threads}, safe RAM ${sd.safe_ram_budget_mib} MiB)<br>` +
      `ADB: ${sd.adb_connected ? '<span class="pill good">CONNECTED ('+sd.adb_serial+')</span>' : '<span class="pill warn">Connect USB or Wireless ADB</span>'}`;

    const jobs = jobsRes.jobs || [], activeJobs = jobs.filter(j => j.alive);
    const dls = dlsRes.downloads || [], activeDls = dls.filter(d => d.status === 'downloading');
    let actHtml = `Skills: <b>${hl.ledger ? hl.ledger.total : 0}</b> · Cloud captures: <b>${hl.cloud_captures_count || 0}</b> · Ready to train: <b>${hl.ready_to_train_count || 0}</b>`;
    if (activeDls.length) {
      const d0 = activeDls[0], pct = d0.pct || 0;
      actHtml += `<div style="margin-top:6px"><span class="pill warn">DOWNLOADING ${pct.toFixed(1)}%</span> <b>${d0.source}</b></div>` +
        `<div class="bar-bg"><div class="bar-fg" style="width:${pct}%"></div></div>` +
        `<div style="color:var(--muted)">${d0.gib_done ?? '?'} / ${d0.gib_total ?? '?'} GiB · ${d0.speed_mb_s || 0} MB/s · ETA ${fmtEta(d0.eta_s)}</div>`;
    } else if (activeJobs.length) {
      actHtml += `<div style="margin-top:6px"><span class="pill lb">TRAINING</span> ${activeJobs[0].job_id} (step ${activeJobs[0].step||0})</div>`;
    }
    $('actBox').innerHTML = actHtml;

    $('dlJobsBox').innerHTML = dls.length ? dls.slice(0, 4).map(d => {
      if (d.status === 'downloading' && d.bytes_total) {
        const shHtml = (d.shards || []).map(sh =>
          `<div style="margin-top:4px; color:var(--muted)">↳ ${sh.file}: <b>${sh.pct.toFixed(1)}%</b> (${(sh.bytes_done/1073741824).toFixed(2)}/${(sh.bytes_total/1073741824).toFixed(2)} GiB · ${sh.speed_mb_s} MB/s)<div class="bar-bg" style="height:5px;margin:3px 0"><div class="bar-fg" style="width:${sh.pct}%"></div></div></div>`
        ).join('');
        return `<div class="card-sub" style="margin-top:8px"><div class="row" style="justify-content:space-between"><div><span class="pill warn">DOWNLOADING ${d.pct.toFixed(1)}%</span> <b>${d.source}</b></div><div class="mono">${d.gib_done}/${d.gib_total} GiB · ${d.speed_mb_s} MB/s · ETA ${fmtEta(d.eta_s)}</div></div><div class="bar-bg"><div class="bar-fg" style="width:${d.pct}%"></div></div>${shHtml}</div>`;
      }
      return `<div class="mono" style="margin-top:4px"><span class="pill ${d.status==='completed'?'good':d.status==='failed'?'bad':'warn'}">${d.status}</span> ${d.source}</div>`;
    }).join('') : '';
    renderTrainJobs(jobs);
  } catch (e) {}
}

async function refreshModels(force=false) {
  if (force) toast('Syncing HuggingFace catalog...');
  const rec = await api(`/api/models?device=${$('devSelect').value}&force=${force?'1':'0'}`);
  $('syncTime').textContent = `synced ${rec.updated_iso || ''}`;
  catalogData = rec.recommendations || [];
  renderFiltered();
  renderLocal(rec.local_models || []);
  if (force) toast(`Synced ${catalogData.length} models.`);
}
async function searchHF() {
  const q = $('searchBox').value.trim(); if (!q) return;
  const res = await api(`/api/search?q=${encodeURIComponent(q)}`);
  renderCatalog(res.results || []);
}
async function dl(src) {
  toast(`Started download: ${src}`);
  await api('/api/download_async', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({source: src})});
  pollLive();
}
function downloadCustom() { const s = $('customSrc').value.trim(); if (s) dl(s); }
async function serve(path) {
  toast(`Loading ${path}...`);
  const res = await api('/api/serve', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({model: path})});
  toast(res.ok ? `Serving on ${res.base_url}` : res.error, !res.ok);
  pollLive();
}
async function stopSrv() { await api('/api/stop', {method:'POST'}); toast('Stopped server.'); pollLive(); }
async function deployS25(path) {
  const res = await api('/api/s25_deploy', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({model: path, action: 'serve'})});
  toast(res.ok ? `S25 serving on ${res.base_url}` : res.error, !res.ok);
}
async function verifyREA(path) {
  const res = await api(`/api/verify?target=${encodeURIComponent(path)}`);
  toast(res.ok ? `REA Verified (${res.evidence_id})` : res.error, !res.ok);
}
async function buildDataset() {
  const res = await api('/api/train/dataset', {method:'POST'});
  $('dsBox').textContent = res.ok ? `${res.total_examples} examples ready (${JSON.stringify(res.breakdown)})` : res.error;
}
async function startTrain() {
  const modeSel = $('trMode').value;
  const payload = {
    model_id: $('trModel').value.trim(),
    mode: modeSel === 'lora' ? 'lora_sft' : 'littlebit3_qat',
    skeleton_hybrid: modeSel === 'skeleton',
    steps: Number($('trSteps').value || 140),
    eff_bit: Number($('trBpw').value || 0.55),
  };
  const res = await api('/api/train/start', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)});
  toast(res.ok ? `Started ${res.job_id} (PID ${res.pid})` : res.error, !res.ok);
  pollLive();
}
async function stopTrain(jid) {
  await api('/api/train/stop', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({job_id: jid})});
  pollLive();
}
async function sendChat() {
  const txt = $('chatInput').value.trim(); if (!txt) return;
  $('chatInput').value = '';
  const log = $('chatLog');
  log.innerHTML += `<div class="msg-u"><b>You:</b> ${txt.replace(/</g,'&lt;')}</div>`;
  const aid = 'a_' + Date.now();
  log.innerHTML += `<div id="${aid}" class="msg-a"><i>Thinking...</i></div>`;
  log.scrollTop = log.scrollHeight;
  const t0 = performance.now();
  const res = await api('/api/chat_proxy', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({prompt: txt})});
  const dt = ((performance.now() - t0)/1000).toFixed(2);
  const el = $(aid);
  el.textContent = res.ok ? `${res.reply}\n\n[${res.tokens} tok in ${dt}s · ${res.tps} tok/s]` : `Error: ${res.error}`;
  if (!res.ok) el.style.color = 'var(--bad)';
  log.scrollTop = log.scrollHeight;
}

// --- Media Studio: manifest rows + one shared job store (media/) -----------
let mediaEntries = [];
let medShownJob = null; // the job id currently in Latest output — re-rendering resets <audio>/<video> playback
async function refreshMediaCatalog() {
  const r = await api('/api/media/catalog');
  if (!r || !r.entries) return;
  mediaEntries = r.entries;
  const sel = $('medEntry');
  const cur = sel.value;
  sel.innerHTML = mediaEntries.map(e =>
    `<option value="${e.id}">${e.kind} · ${e.title}${e.assess && e.assess.ready ? '' : ' — not ready'}</option>`
  ).join('');
  if (cur) sel.value = cur;
  medEntryChanged();
}
function medEntryChanged() {
  const e = mediaEntries.find(x => x.id === $('medEntry').value);
  if (!e) { $('medAssess').textContent = ''; return; }
  const a = e.assess || {};
  const pill = a.ready ? '<span class="pill good">ready</span>' : '<span class="pill warn">not ready</span>';
  const blockers = (a.blockers || []).length ? ' · ' + a.blockers.join(' · ') : '';
  const vram = e.vram_mib ? ` · ${e.vram_mib} MiB VRAM` : '';
  $('medAssess').innerHTML = `${pill} ${e.repo ? e.repo : 'no model needed'}${vram}${blockers}`;
  if (e.defaults && e.defaults.steps) $('medSteps').value = e.defaults.steps;
  const music = e.kind === 'music';
  $('medDurWrap').style.display = music ? '' : 'none';
  if (music) $('medDur').value = (e.defaults && e.defaults.duration_s) || 8;
  $('medPrompt').placeholder = music ? 'warm lo-fi hip hop beat, vinyl crackle, mellow piano, 80 bpm'
    : (e.kind === 'speech' ? 'test.wav — a 16-bit PCM WAV in media/inputs/'
    : 'a red fox in fresh snow at dawn, sharp wildlife photo');
}
async function refreshMedia() { await refreshMediaCatalog(); await refreshMediaJobs(); }
async function runMediaJob() {
  const entry = $('medEntry').value;
  const prompt = $('medPrompt').value.trim();
  if (!entry) return;
  const params = {steps: Number($('medSteps').value || 1)};
  const picked = mediaEntries.find(x => x.id === entry);
  if (picked && picked.kind === 'music') params.duration_s = Number($('medDur').value || 8);
  const seed = $('medSeed').value.trim();
  if (seed !== '') params.seed = Number(seed);
  toast('Queuing ' + entry + '...');
  const r = await api('/api/media/generate', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({entry, prompt, params})
  });
  if (!r.ok) { toast(r.error || 'submit failed', true); return; }
  toast('Queued ' + r.job.id + ' — running in the background');
  refreshMediaJobs();
}
async function refreshMediaJobs() {
  const r = await api('/api/media/jobs');
  const rows = (r && r.jobs) || [];
  if (!rows.length) { $('medJobsBox').textContent = 'No media jobs yet.'; return; }
  const pillCls = s => s === 'done' ? 'good' : (s === 'failed' || s === 'cancelled') ? 'bad' : 'warn';
  $('medJobsBox').innerHTML = rows.map(j =>
    `<div style="padding:6px 0;border-bottom:1px solid var(--border)">` +
    `<span class="pill ${pillCls(j.status)}">${j.status}</span> <b>${j.entry}</b> ` +
    `<span style="color:var(--dim)">${j.id}</span> ` +
    `${j.seconds != null ? '· ' + j.seconds + 's' : ''}${j.vram_peak_mib ? ' · ' + j.vram_peak_mib + ' MiB peak' : ''}` +
    `<div class="sub" style="margin-top:2px">${(j.prompt || '').slice(0, 140)}` +
    `${j.error ? '<br><span style="color:var(--bad)">' + j.error.split('\n').slice(-1)[0].slice(0, 200) + '</span>' : ''}</div>` +
    ((j.status === 'queued' || j.status === 'running') ? `<button class="bad" style="margin-top:4px" onclick="cancelMediaJob('${j.id}')">Cancel</button>` : '') +
    `</div>`).join('');
  const done = rows.find(j => j.status === 'done' && j.output);
  if (done) showMediaOutput(done);
}
function showMediaOutput(job) {
  if (job.id === medShownJob) return;
  const name = (job.output || '').split(/[\\/]/).pop();
  if (!name) return;
  medShownJob = job.id;
  const ext = (name.split('.').pop() || '').toLowerCase();
  const url = '/api/media/file?name=' + encodeURIComponent(name);
  if (['png','jpg','jpeg','webp'].includes(ext)) {
    $('medOut').innerHTML = `<img src="${url}" alt="${job.entry}" style="max-width:100%;border-radius:8px;border:1px solid var(--border)" />` +
      `<div class="sub" style="margin-top:6px">${job.entry} · seed ${job.params && job.params.seed != null ? job.params.seed : '-'} · ` +
      `${job.generate_seconds != null ? job.generate_seconds + 's generate' : job.seconds + 's total'} · ${job.vram_peak_mib || 0} MiB peak</div>`;
  } else if (ext === 'wav' || ext === 'mp3') {
    $('medOut').innerHTML = `<audio controls src="${url}" style="width:100%"></audio>` +
      `<div class="sub" style="margin-top:6px">${job.entry} · ${job.generate_seconds != null ? job.generate_seconds + 's for ' + job.audio_seconds + 's of audio' : job.seconds + 's'} · ${job.vram_peak_mib || 0} MiB peak</div>`;
  } else if (ext === 'mp4' || ext === 'webm') {
    $('medOut').innerHTML = `<video controls src="${url}" style="max-width:100%;border-radius:8px"></video>`;
  } else {
    $('medOut').innerHTML = `<div class="sub">${name}</div>`;
  }
}
async function cancelMediaJob(id) {
  const r = await api('/api/media/cancel', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({job_id: id})});
  toast(r.ok ? 'Cancelled ' + id : (r.error || 'cancel failed'), !r.ok);
  refreshMediaJobs();
}

$('devSelect').addEventListener('change', () => refreshModels(false));
refreshArchJobs();
refreshReflex();
refreshShadow();
refreshBridges();
refreshModels(false);
pollLive();
refreshMediaCatalog();
setInterval(() => {
  pollLive(); refreshArchJobs();
  if ($('tab-media').classList.contains('active')) refreshMediaJobs();
}, 3000);
// Installable app: the manifest + service worker make this page addable to
// an Android home screen, a Windows desktop, or a Linux app list with no store.
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}));
}
</script>
</body>
</html>
"""

HUB_HTML = _with_configured_ports(HUB_HTML)

# --- Progressive Web App shell ---------------------------------------------
# Mission Control is already a single-page UI; the three routes below are what
# an install prompt needs on top of that: a manifest, icons, and a service
# worker. No build step, no third-party package — the PNGs in packaging/pwa are
# rendered once by scripts/make_pwa_icons.py and committed.
PWA_DIR = Path(__file__).resolve().parents[1] / "packaging" / "pwa"
PWA_ICONS = {"192": "icon-192.png", "512": "icon-512.png"}

PWA_MANIFEST = {
    "name": "LittleBit Hermes — Mission Control",
    "short_name": "LittleBit",
    "description": "Local skill runtime: crystallise a workflow, train a 125 MiB model, serve it on this machine.",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#0a1118",
    "theme_color": "#1b2a3a",
    "icons": [
        {"src": "/pwa/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/pwa/icon-512.png", "sizes": "512x512", "type": "image/png",
         "purpose": "any maskable"},
    ],
}

# Network-first, never the API. The console is local, so a stale page is worse
# than a slow one; the cache exists only so a launched-from-home-screen window
# opens even if the server is still starting.
PWA_SW_JS = r"""// LittleBit Mission Control service worker (installable app + offline shell).
const CACHE = 'littlebit-shell-v1';
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(['/'])).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(self.clients.claim());
});
self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // Every /api/ value is live machine state — cached JSON would be a lie.
  if (url.pathname.startsWith('/api/')) return;
  e.respondWith(
    fetch(req).catch(() => caches.match(req).then((r) => r || caches.match('/')))
  );
});
"""


def _media_vram_free_mib() -> int | None:
    """Free VRAM on the Linux host, or None when there is no probe (no nvidia-smi, CI box)."""
    try:
        return int(detect_all_devices(probe_adb=False)["linux"].get("vram_free_mib"))
    except Exception:
        return None


def media_submit(entry: str, prompt: str = "", params: dict | None = None,
                 force: bool = False) -> dict:
    """Admission point for Media Studio: pinned VRAM is checked against live free memory."""
    return media_jobs.submit_job(entry, prompt, params,
                                 vram_free_mib=_media_vram_free_mib(), force=force)


class HubHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    _LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]", "::1"})

    def _origin_ok(self) -> bool:
        """Loopback Host and same-machine Origin, or refuse — the console has no login.

        Binding 127.0.0.1 keeps other machines out. It does not keep out a web page
        the user has open in the same browser: a page can POST to 127.0.0.1:11437
        and reach /api/stop, /api/serve or /api/chat_proxy unless the server checks.
        Browsers send `Origin` on cross-site POSTs and a foreign `Host` on DNS
        rebinding, so both are refused with 403. curl and the tests send neither an
        Origin nor a non-loopback Host, so they are unaffected.
        """
        host = (self.headers.get("Host") or "").strip().lower()
        if host:
            name = host.split("]", 1)[0] + "]" if host.startswith("[") else host.rsplit(":", 1)[0]
            if name not in self._LOOPBACK_HOSTS:
                return False
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin:
            if urllib.parse.urlparse(origin).hostname not in {"127.0.0.1", "localhost", "::1"}:
                return False
        return True

    def _send_json(self, obj: Any, code: int = 200) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        # No Access-Control-Allow-Origin: * — every caller is the page this server
        # serves, and wildcard CORS would let any site read these responses.
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(n).decode("utf-8")) if n > 0 else {}

    def _send_media_file(self, name: str) -> None:
        """Serve a finished media output by basename; anything with a path is refused."""
        root = media_jobs.outputs_dir().resolve()
        target = (root / name).resolve() if name else root
        if not name or target.parent != root or not target.is_file():
            self._send_json({"error": "no such media output"}, code=404)
            return
        ctype = {".png": "image/png", ".jpg": "image/jpeg", ".wav": "audio/wav",
                 ".mp3": "audio/mpeg", ".mp4": "video/mp4",
                 ".txt": "text/plain; charset=utf-8"}.get(target.suffix.lower(),
                                                          "application/octet-stream")
        raw = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._origin_ok():
            self._send_json({"error": "forbidden: non-loopback Host or cross-site Origin"}, 403)
            return
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path in ("/", "/index.html"):
            body = HUB_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif parsed.path == "/manifest.webmanifest":
            raw = json.dumps(PWA_MANIFEST).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif parsed.path == "/sw.js":
            raw = PWA_SW_JS.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Service-Worker-Allowed", "/")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif parsed.path in ("/pwa/icon-192.png", "/pwa/icon-512.png"):
            icon = PWA_DIR / parsed.path.rsplit("/", 1)[-1]
            if icon.is_file():
                raw = icon.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                self._send_json({"error": "icon not built — run scripts/make_pwa_icons.py"}, code=404)
        elif parsed.path == "/api/hardware":
            self._send_json(detect_all_devices(probe_adb=True))
        elif parsed.path == "/api/status":
            self._send_json(get_server_status())
        elif parsed.path == "/api/models":
            dev = qs.get("device", ["linux"])[0]
            force = qs.get("force", ["0"])[0] in ("1", "true")
            self._send_json(recommend_for_device(dev, force_refresh=force))
        elif parsed.path == "/api/search":
            self._send_json({"results": search_any_hf(qs.get("q", [""])[0])})
        elif parsed.path == "/api/verify":
            self._send_json(rea_verify_artifact(qs.get("target", [""])[0]))
        elif parsed.path == "/api/downloads":
            self._send_json({"ok": True, "downloads": _list_downloads()})
        elif parsed.path == "/api/media/catalog":
            self._send_json(media_catalog.catalog_payload(vram_free_mib=_media_vram_free_mib()))
        elif parsed.path == "/api/media/jobs":
            self._send_json({"ok": True, "jobs": media_jobs.list_jobs()})
        elif parsed.path == "/api/media/file":
            self._send_media_file(qs.get("name", [""])[0])
        elif parsed.path == "/api/train/status":
            self._send_json(trainer.list_jobs())
        elif parsed.path == "/api/reflex/ledger":
            self._send_json({"ok": True, **CompetenceLedger().summary()})
        elif parsed.path == "/api/reflex/packs":
            self._send_json({"ok": True, "packs": list_business_packs()})
        elif parsed.path == "/api/reflex/hotload_status":
            self._send_json(hotload_status())
        elif parsed.path == "/api/architect/status":
            self._send_json(list_architect_jobs())
        elif parsed.path == "/api/skill_shop/search":
            self._send_json(search_skill_shop(qs.get("q", [""])[0]))
        elif parsed.path == "/api/packs/templates":
            self._send_json({"ok": True, "templates": list_pack_templates()})
        elif parsed.path == "/api/shadow/status":
            self._send_json(get_shadow_status())
        elif parsed.path == "/api/lsp/detect":
            self._send_json(detect_lsp_servers())
        elif parsed.path == "/api/mcp/discover":
            self._send_json(discover_hermes_mcp_servers())
        elif parsed.path == "/api/swarm/status":
            self._send_json(get_swarm_status())
        elif parsed.path == "/api/swarm/assets":
            self._send_json(scan_trained_swarm_assets())
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if not self._origin_ok():
            # Refuse before reading the body: a cross-site page must not be able to
            # reach /api/stop, /api/serve or /api/chat_proxy on a running console.
            self._send_json({"error": "forbidden: non-loopback Host or cross-site Origin"}, 403)
            return
        body = self._read_json()
        if parsed.path == "/api/download":
            self._send_json(download_model(body.get("source", "")))
        elif parsed.path == "/api/download_async":
            self._send_json(_start_async_download(body.get("source", "")))
        elif parsed.path == "/api/media/generate":
            params = body.get("params") if isinstance(body.get("params"), dict) else None
            self._send_json(media_submit(str(body.get("entry") or ""),
                                         str(body.get("prompt") or ""), params,
                                         force=bool(body.get("force"))))
        elif parsed.path == "/api/media/cancel":
            self._send_json(media_jobs.cancel_job(str(body.get("job_id") or "")))
        elif parsed.path == "/api/serve":
            self._send_json(start_server(body.get("model", ""), draft_model=body.get("draft_model")))
        elif parsed.path == "/api/stop":
            self._send_json(stop_server())
        elif parsed.path == "/api/s25_deploy":
            self._send_json(android_deploy(body.get("model"), action=body.get("action", "bench")))
        elif parsed.path == "/api/train/dataset":
            self._send_json(trainer.build_hermes_dataset(LB3_DIR / "datasets" / "hermes_train.jsonl"))
        elif parsed.path == "/api/train/start":
            mid = (body.get("model_id") or "").strip()
            if not mid:
                self._send_json({"ok": False, "error": "model_id is required"}, 400)
                return
            mode = body.get("mode", "littlebit3_qat")
            skel = bool(body.get("skeleton_hybrid", True))
            steps = int(body.get("steps") or 140)
            eff_bit = float(body.get("eff_bit") or 0.55)
            slug = mid.split("/")[-1].lower() + ("-lb35-skel" if skel else ("-lb35" if mode == "littlebit3_qat" else "-lora"))
            ds_path = LB3_DIR / "datasets" / "hermes_train.jsonl"
            trainer.build_hermes_dataset(ds_path)
            cli = [
                "train", "--mode", mode, "--model-id", mid,
                "--output-dir", str(PROJECT_ROOT / "models" / slug),
                "--dataset", str(ds_path),
                "--steps", str(steps), "--eff-bit", str(eff_bit),
                "--lr", "3e-4", "--max-seq-len", "256", "--grad-accum", "2", "--itq-iters", "15",
            ]
            if skel:
                cli.append("--skeleton-hybrid")
            self._send_json(trainer.start_background_job(cli, slug))
        elif parsed.path == "/api/train/stop":
            self._send_json(trainer.stop_job(body.get("job_id", "")))
        elif parsed.path == "/api/reflex/evaluate":
            dec = evaluate_reflex((body.get("prompt") or "").strip(), dry_run=bool(body.get("dry_run", False)))
            self._send_json({"ok": True, **dec.to_dict()})
        elif parsed.path == "/api/reflex/install_pack":
            self._send_json(install_business_pack((body.get("pack_id") or "").strip()))
        elif parsed.path == "/api/reflex/hotload_sync":
            self._send_json(sync_existing_skills_and_history())
        elif parsed.path == "/api/reflex/crystallize":
            self._send_json(crystallize_workflow(
                skill_id=(body.get("skill_id") or "").strip(),
                title=(body.get("title") or "").strip() or "Custom Skill",
                workflow_goal=(body.get("workflow_goal") or "").strip() or "Execute workflow end-to-end across clients",
            ))
        elif parsed.path == "/api/reflex/verify":
            led = CompetenceLedger()
            rec = led.register_training_result(
                body.get("skill_id", ""),
                examples_trained=int(body.get("examples_trained") or 5),
                eval_pass_rate=float(body.get("eval_pass_rate") or 0.92),
            )
            self._send_json({"ok": True, "skill": rec.to_dict()})
        elif parsed.path == "/api/reflex/teach":
            self._send_json(record_mastery_example(
                body.get("skill_id", ""), body.get("prompt", ""), body.get("verified_response", "")
            ))
        elif parsed.path == "/api/reflex/run_eval":
            self._send_json(evaluate_skill_live(
                (body.get("skill_id") or "").strip(),
                auto_graduate=bool(body.get("auto_graduate", True)),
            ))
        elif parsed.path == "/api/architect/plan":
            self._send_json(plan_model_for_goal(
                goal=str(body.get("goal") or ""),
                target_device=str(body.get("target_device") or "linux"),
                hermes_scope=str(body.get("hermes_scope") or "ask"),
                quality_tier=str(body.get("quality_tier") or "auto"),
                include_skill_shop=bool(body.get("include_skill_shop", True)),
            ))
        elif parsed.path == "/api/architect/build":
            self._send_json(start_architect_job(body))
        elif parsed.path == "/api/skill_shop/stage":
            self._send_json(inspect_and_stage_skill(
                str(body.get("identifier") or ""),
                install=bool(body.get("install", False)),
            ))
        elif parsed.path == "/api/packs/create":
            self._send_json(create_custom_pack(
                pack_id=str(body.get("pack_id") or ""),
                name=str(body.get("name") or body.get("pack_id") or "Custom Pack"),
                domain=str(body.get("domain") or "custom"),
                description=str(body.get("description") or ""),
                triggers=list(body.get("triggers") or []),
                examples=list(body.get("examples") or []),
                allowed_tools=body.get("allowed_tools"),
                read_only=bool(body.get("read_only", True)),
                template=str(body.get("template") or "custom"),
            ))
        elif parsed.path == "/api/packs/verify":
            self._send_json(verify_all_packs())
        elif parsed.path == "/api/shadow/toggle":
            self._send_json(set_shadow_mode(bool(body.get("enabled", True))))
        elif parsed.path == "/api/shadow/compare":
            self._send_json(run_shadow_comparison(
                prompt=str(body.get("prompt") or ""),
                cloud_response=str(body.get("cloud_response") or ""),
                skill_id=(body.get("skill_id") or "").strip() or None,
                force=True,
            ))
        elif parsed.path == "/api/lsp/check":
            self._send_json(check_code_with_lsp(
                str(body.get("filename") or "check.py"),
                str(body.get("content") or ""),
            ))
        elif parsed.path == "/api/mcp/introspect":
            self._send_json(introspect_mcp_to_pack(
                server_name=str(body.get("server_name") or "mcp-server"),
                command=str(body.get("command") or ""),
            ))
        elif parsed.path == "/api/swarm/plan":
            self._send_json(plan_swarm(
                preset_id=body.get("preset_id"),
                custom_roles=body.get("agents"),
                mode=str(body.get("mode") or "auto"),
                target_device=str(body.get("target_device") or "linux"),
            ))
        elif parsed.path == "/api/swarm/start_multi_port":
            self._send_json(start_multi_port_swarm(list(body.get("agents") or [])))
        elif parsed.path == "/api/swarm/start_shared_lora":
            self._send_json(start_shared_lora_swarm(
                base_model_path=str(body.get("base_model_path") or ""),
                adapters=list(body.get("agents") or []),
            ))
        elif parsed.path == "/api/swarm/stop":
            self._send_json(stop_swarm())
        elif parsed.path == "/api/swarm/dispatch":
            self._send_json(dispatch_swarm_task(
                prompt=body.get("prompt") or "",
                roles=body.get("roles"),
            ))
        elif parsed.path == "/api/chat_proxy":
            from reflex.router import _is_degenerate, _extract_tool_call, evaluate_chat
            prompt = (body.get("prompt") or "").strip()
            led = CompetenceLedger()
            summ = led.summary()
            mastered_names = [s["title"] for s in summ["skills"] if s["status"] == "mastered"]
            learning_count = summ["learning_count"]

            # Every work-shaped request passes the same three gates as the reflex tester.
            # Questions and general chat fall through to the model, which has no tools here.
            chat_dec = evaluate_chat(prompt, ledger=led)
            if chat_dec is not None:
                self._send_json({
                    "ok": True,
                    "reply": f"[ABSTAIN — {chat_dec.reason}]\n{chat_dec.honest_message}",
                    "tokens": 0,
                    "tps": 0.0,
                    "abstained": True,
                    "reason": chat_dec.reason,
                    "matched_skill": chat_dec.matched_skill,
                    "suggested_next_step": chat_dec.suggested_next_step,
                })
                return

            sys_prompt = (
                "You are A LittleBit Of Hermes, a concise, fluent local assistant running on the user's own hardware ($0/token). "
                f"Currently mastered local skills ({len(mastered_names)}): {', '.join(mastered_names) if mastered_names else 'none yet (only general Q&A)'}. "
                f"Skills queued in learning: {learning_count}. "
                "Answer greetings and general questions naturally in plain English. "
                "NEVER output raw <tool_call> JSON or pretend you can open apps/websites on the user's PC; "
                "if asked to control the PC or run an untrained workflow, politely explain that you don't have trained muscle memory for it yet and recommend escalating to Hermes Desktop."
            )
            req_body = json.dumps({
                "model": "local",
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 256,
                "temperature": 0.5,
                "repeat_penalty": 1.18,
                "repeat_last_n": 128,
                "cache_prompt": True,
                "chat_template_kwargs": {"enable_thinking": False},
            }).encode("utf-8")
            try:
                t0 = time.perf_counter()
                req = urllib.request.Request(
                    f"{local_api_base()}/chat/completions",
                    data=req_body,
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=120) as r:
                    resp = json.loads(r.read().decode("utf-8"))
                dt = max(time.perf_counter() - t0, 1e-6)
                txt = ((resp["choices"][0]["message"].get("content") or "")).strip()
                tc, tc_err = _extract_tool_call(txt)
                # Guardrail: never dump garbled low-bit loops or stray tool JSON fragments to the user!
                if _is_degenerate(txt) or tc_err or tc is not None or "</tool_call>" in txt or "<tool_call>" in txt:
                    self._send_json({
                        "ok": True,
                        "reply": (
                            "[ABSTAIN — low_coherence_guardrail]\n"
                            "The currently loaded local model produced unreliable/looping output for this prompt "
                            "(common on early sub-1-bit QAT checkpoints with <1,000 steps). "
                            "Switch to a fluent Q4_K_M model in Tab 2, or escalate to your primary Hermes model."
                        ),
                        "tokens": 0,
                        "tps": 0.0,
                        "abstained": True,
                    })
                    return
                toks = (resp.get("usage") or {}).get("completion_tokens") or max(1, len(txt) // 4)
                self._send_json({"ok": True, "reply": txt, "tokens": toks, "tps": round(toks / dt, 1)})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)})
        else:
            self._send_json({"error": "not found"}, 404)


def run_web_hub(host: str = "127.0.0.1", port: int = 11437) -> None:
    srv = ThreadingHTTPServer((host, port), HubHandler)
    print(f"A LittleBit Of Hermes Mission Control running at http://{host}:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    import argparse
    import os

    ap = argparse.ArgumentParser(description="LittleBit x Hermes Mission Control console.")
    # The environment is honoured because start.sh, scripts/doctor.py and this
    # entrypoint all describe the same port. Defaulting to a literal here while
    # the rest of the stack reads LITTLEBIT_HUB_PORT makes a preflight check one
    # number and bind another.
    ap.add_argument("--host", default=os.environ.get("LITTLEBIT_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("LITTLEBIT_HUB_PORT", "11437")))
    args = ap.parse_args()
    run_web_hub(args.host, args.port)
