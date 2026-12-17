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
from reflex import (
    CompetenceLedger,
    crystallize_workflow,
    evaluate_reflex,
    hotload_status,
    install_business_pack,
    list_business_packs,
    record_mastery_example,
    sync_existing_skills_and_history,
)
from runtime_mgr import android_deploy, get_server_status, rea_verify_artifact, start_server, stop_server
import trainer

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


HUB_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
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
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <div class="brand-row"><span class="brand-mark"></span><h1>A LittleBit Of Hermes</h1></div>
      <div class="tagline">Build it once, make it a skill, do it forever for free · Abstain-First Local Reflex Runtime</div>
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
      <h2>Live Activity &amp; Cloud Capture</h2>
      <div id="actBox" class="mono">Idle</div>
      <div id="toast"></div>
    </div>
  </div>

  <div class="tabs">
    <button class="tab active" onclick="showTab('reflex', this)">Reflex Gate &amp; Skills</button>
    <button class="tab" onclick="showTab('models', this)">Models &amp; Downloads</button>
    <button class="tab" onclick="showTab('train', this)">GPU Training</button>
    <button class="tab" onclick="showTab('chat', this)">Local Chat</button>
    <button class="tab" onclick="showTab('s25', this)">S25 Ultra Edge</button>
  </div>

  <div id="tab-reflex" class="panel active">
    <div class="grid-2">
      <div class="card">
        <h2>Abstain-First Reflex Gate Tester</h2>
        <div class="sub" style="margin-bottom:10px">Test any task right now. If local muscle memory isn't trained &amp; verified, it refuses to guess and tells you honestly to escalate.</div>
        <div class="row" style="margin-bottom:10px">
          <input id="rxPrompt" placeholder="e.g. Build a landing page for Acme Dental, or Delete /var/lib/postgres" onkeydown="if(event.key==='Enter') testReflex()" />
          <button class="primary" onclick="testReflex()">Test Gate</button>
        </div>
        <div id="rxResult" class="card-sub sub">Enter a prompt above to see all 4 Abstain-First gates live.</div>
      </div>

      <div class="card">
        <h2>Crystallize Workflow → Multi-Client Skill</h2>
        <div class="sub" style="margin-bottom:10px">Turn something you built once with a cloud model into a reusable multi-client skill with bounded &lt;plan&gt; editing for LittleBit-3.5 training.</div>
        <div class="row" style="margin-bottom:8px">
          <input id="crId" placeholder="skill-id (e.g. client-website-builder)" />
          <input id="crTitle" placeholder="Title (e.g. Client Website Builder)" />
        </div>
        <div class="row">
          <input id="crGoal" placeholder="Goal: Build & edit responsive client websites end-to-end" />
          <button class="good" onclick="crystallizeNow()">Crystallize Skill</button>
        </div>
        <div id="crOut" class="mono" style="margin-top:8px; color:var(--muted)"></div>
      </div>
    </div>

    <div class="card" style="margin-bottom:16px">
      <div class="row" style="justify-content:space-between; margin-bottom:10px">
        <h2 style="margin:0">Turnkey Business Skill Packs</h2>
        <span class="sub">Install starter schemas &amp; examples · Skills strictly ABSTAIN until trained &amp; verified</span>
      </div>
      <div id="packsGrid" class="grid" style="margin-bottom:0">Loading business packs...</div>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between; margin-bottom:10px">
        <h2 style="margin:0">Skill Muscle-Memory Ledger (<span id="ledgerCounts">...</span>)</h2>
        <button onclick="hotloadSync()">↻ Scan ~/.agents/skills &amp; Hermes History</button>
      </div>
      <div style="overflow-x:auto; max-height:420px; overflow-y:auto">
        <table>
          <thead><tr><th>Skill</th><th>Domain</th><th>Muscle Memory</th><th>Eval Pass</th><th>Allowed Tools</th><th>Action</th></tr></thead>
          <tbody id="ledgerBody"></tbody>
        </table>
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

function showTab(name, btn) {
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
  $('tab-' + name).classList.add('active');
  if (btn) btn.classList.add('active');
  if (name === 'reflex') refreshReflex();
  if (name === 'train') pollLive();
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
    const lbl = s.status === 'mastered' ? 'MASTERED' : (s.status === 'learning' ? 'LEARNING (ABSTAINS)' : 'UNTRAINED (ABSTAINS)');
    return `<tr>
      <td><b>${s.title}</b><div class="mono" style="color:var(--dim)">${s.skill_id}</div></td>
      <td class="mono">${s.domain}</td>
      <td><span class="pill ${cls}">${lbl}</span><div class="mono" style="color:var(--dim); margin-top:3px">${s.examples_trained} trained / ${s.examples_collected} collected</div></td>
      <td class="mono">${Math.round((s.eval_pass_rate || 0)*100)}%</td>
      <td class="mono" style="color:var(--muted)">${(s.allowed_tools||[]).join(', ') || 'text'}</td>
      <td>${s.status !== 'mastered' && s.examples_collected >= s.min_examples_required ? `<button onclick='verifySkill("${s.skill_id}", ${s.examples_collected})'>Mark Verified</button>` : '<span class="sub">—</span>'}</td>
    </tr>`;
  }).join('') || '<tr><td colspan="6" class="sub">No skills registered yet. Click "Hot-Load Hermes Skills" or install a Business Pack above.</td></tr>';
}

async function installPack(pid) {
  toast(`Installing business pack '${pid}'...`);
  const r = await api('/api/reflex/install_pack', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({pack_id: pid})});
  toast(r.ok ? `Installed '${pid}' (${r.examples_staged} examples staged). Skills abstain until trained.` : r.error, !r.ok);
  refreshReflex();
}
async function hotloadSync() {
  toast('Scanning ~/.agents/skills and Hermes session history...');
  const r = await api('/api/reflex/hotload_sync', {method:'POST'});
  toast(r.ok ? `Hot-loaded ${r.skills_scanned} skills (${r.new_or_updated_count} new/updated, ${r.history_traces_matched} historical traces matched).` : r.error, !r.ok);
  refreshReflex();
  pollLive();
}
async function verifySkill(sid, n) {
  const r = await api('/api/reflex/verify', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({skill_id: sid, examples_trained: n, eval_pass_rate: 0.92})});
  toast(r.ok ? `Graduated '${sid}' to MASTERED.` : r.error, !r.ok);
  refreshReflex();
}
async function crystallizeNow() {
  const skill_id = $('crId').value.trim(), title = $('crTitle').value.trim(), workflow_goal = $('crGoal').value.trim();
  if (!skill_id) { toast('Enter a skill-id first.', true); return; }
  const r = await api('/api/reflex/crystallize', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({skill_id, title, workflow_goal})});
  $('crOut').textContent = r.ok ? `Created ${r.skill_md} + ${r.examples_generated} multi-client examples. Ready to train!` : `Error: ${r.error}`;
  toast(r.ok ? `Crystallized '${r.skill_id}' with ${r.examples_generated} generalized client examples.` : r.error, !r.ok);
  refreshReflex();
}
async function testReflex() {
  const prompt = $('rxPrompt').value.trim();
  if (!prompt) return;
  $('rxResult').innerHTML = '<span class="mono">Evaluating Abstain-First gates...</span>';
  const r = await api('/api/reflex/evaluate', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({prompt})});
  const isExec = r.decision === 'execute';
  const g = r.gates || {};
  const gateHtml = [
    ['Skill Matched', g.skill_matched],
    ['Muscle Memory Mastered', g.muscle_memory_mastered],
    ['Tool & Safety Check', g.schema_and_safety],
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

$('devSelect').addEventListener('change', () => refreshModels(false));
refreshReflex();
refreshModels(false);
pollLive();
setInterval(pollLive, 2500);
</script>
</body>
</html>
"""


class HubHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _send_json(self, obj: Any, code: int = 200) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(n).decode("utf-8")) if n > 0 else {}

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path in ("/", "/index.html"):
            body = HUB_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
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
        elif parsed.path == "/api/train/status":
            self._send_json(trainer.list_jobs())
        elif parsed.path == "/api/reflex/ledger":
            self._send_json({"ok": True, **CompetenceLedger().summary()})
        elif parsed.path == "/api/reflex/packs":
            self._send_json({"ok": True, "packs": list_business_packs()})
        elif parsed.path == "/api/reflex/hotload_status":
            self._send_json(hotload_status())
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        body = self._read_json()
        if parsed.path == "/api/download":
            self._send_json(download_model(body.get("source", "")))
        elif parsed.path == "/api/download_async":
            self._send_json(_start_async_download(body.get("source", "")))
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
        elif parsed.path == "/api/chat_proxy":
            from reflex.router import _is_degenerate, _extract_tool_call
            prompt = (body.get("prompt") or "").strip()
            led = CompetenceLedger()
            summ = led.summary()
            mastered_names = [s["title"] for s in summ["skills"] if s["status"] == "mastered"]
            learning_count = summ["learning_count"]

            # Detect PC/browser/system action requests when no mastered local skill exists -> honest ABSTAIN!
            action_pat = (
                "open ", "launch ", "use my pc", "click ", "browse ", "run ", "delete ",
                "install ", "send email", "deploy ", "buy ", "execute ", "terminal",
            )
            p_low = prompt.lower()
            is_action_req = any(k in p_low for k in action_pat)
            if is_action_req:
                dec = evaluate_reflex(prompt, ledger=led, dry_run=True)
                if dec.decision == "abstain":
                    self._send_json({
                        "ok": True,
                        "reply": f"[ABSTAIN — {dec.reason}]\n{dec.honest_message}",
                        "tokens": 0,
                        "tps": 0.0,
                        "abstained": True,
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
                    "http://127.0.0.1:11435/v1/chat/completions",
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
                            "Switch to `Qwen4-35B-A3B-Uncensored-AD-Q4_K_M` or a fluent LoRA Q4_K_M model in Tab 2, or escalate to your primary Hermes model."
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=11437)
    args = ap.parse_args()
    run_web_hub(args.host, args.port)
