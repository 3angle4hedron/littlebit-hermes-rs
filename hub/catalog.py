#!/usr/bin/env python3
"""Live, auto-updating, hardware-aware Model Hub for LittleBit & Massive Local LLMs.

Pulls fresh models continuously from HuggingFace across 4 live discovery streams:
  1. LittleBit / LittleBit-2 sub-1-bit GGUFs and convertible Samsung checkpoints
  2. Samsung NanoQuant (ICML 2026, Apache-2.0) 1-bit / sub-1-bit models
  3. PrismML / Q1_0 / BitNet 1-bit GGUFs
  4. Curated + live-refreshed massive IQ1/IQ2/MoE GGUFs (Qwen3-30B-A3B, Gemma-3-27B,
     Llama-3.3-70B, Qwen3-14B/32B, DeepSeek-R1-Distill, etc.)

Also lets the user download ANY HuggingFace repo/file or direct URL, auto-converts
Samsung LittleBit safetensors checkpoints into GGUF, quantizes dense heads, and
verifies artifacts with REA.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from hardware import DeviceProfile, assess_model_fit, detect_linux_host, detect_s25_ultra

# Repository root: $LITTLEBIT_ROOT wins, otherwise this file's parent's parent.
# No absolute paths, so a fresh clone runs wherever it is unpacked.
PROJECT_ROOT = Path(os.environ.get("LITTLEBIT_ROOT") or Path(__file__).resolve().parents[1])


def _models_dir() -> Path:
    """Local weights directory: LITTLEBIT_MODELS_DIR, then the checkout's models/."""
    env = os.environ.get("LITTLEBIT_MODELS_DIR")
    if env:
        p = Path(env).expanduser()
        return p / "models" if (p / "models").is_dir() else p
    return PROJECT_ROOT / "models"


MODELS_DIR = _models_dir()
CATALOG_CACHE = PROJECT_ROOT / "hub" / "catalog_cache.json"


def gpu_python() -> str:
    """Interpreter that has the optional training stack installed."""
    for cand in (os.environ.get("LITTLEBIT_TRAIN_PYTHON"),
                 str(PROJECT_ROOT / ".venv" / "bin" / "python")):
        if cand and Path(cand).is_file():
            return cand
    return sys.executable


DEFAULT_TTL_S = 6 * 3600  # 6 hours auto-refresh

# Curated high-utility massive & edge GGUF repos whose exact file lists & timestamps
# are refreshed LIVE from the HuggingFace API on every sync so they never go stale.
CURATED_LIVE_REPOS: list[dict[str, Any]] = [
    {
        "repo": "DaddyDevam/littlebit-qwen3-0.6b",
        "category": "littlebit_sub1bit",
        "family": "qwen3",
        "params_b": 0.6,
        "quant_hint": "LittleBit-2 0.55bpw (Q1_0) — great 125MB draft model for speculative decoding",
        "prefer_files": ["littlebit-qwen3-0.6b-q4_k.gguf"],
        "is_littlebit": True,
        "draft_capable": True,
    },
    {
        "repo": "LittleBitLLM/littlebit-qwen3-8b-0.55bpw",
        "category": "littlebit_sub1bit",
        "family": "qwen3",
        "params_b": 8.0,
        "quant_hint": "LittleBit-2 0.55bpw safetensors (~1.4GB after auto GGUF conversion + Q4_K/Q6_K heads)",
        "is_littlebit": True,
        "needs_convert": True,
    },
    {
        "repo": "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF",
        "category": "massive_moe",
        "family": "qwen4",
        "params_b": 35.0,
        "quant_hint": "UNCENSORED Qwen4 35B MoE (3B active, AtomicChat Dynamic Dec 2026) — AD-IQ2_XXS (21.55GiB) / AD-IQ2_XS (22.57GiB) hybrid RTX 3060 Ti + 31GB RAM!",
        "prefer_patterns": [r"AD-IQ2_XXS", r"AD-IQ2_XS", r"AD-IQ3_S"],
    },
    {
        "repo": "synthetic0x/Qwen4-35B-A3B-Heretic-GGUF",
        "category": "massive_moe",
        "family": "qwen4",
        "params_b": 35.0,
        "quant_hint": "UNCENSORED Qwen4 35B MoE Heretic (4.7M dl, Dec 2026) — single-file IQ1_M (19.25GiB) hybrid RTX 3060 Ti + 31GB RAM!",
        "prefer_patterns": [r"Heretic-IQ1_M", r"Heretic-IQ2"],
    },
    {
        "repo": "mradermacher/DeepSeek-V4-Pro-Qwen3.5-9B-UNCENSORED-heretic-GGUF",
        "category": "fast_local_agent",
        "family": "qwen35",
        "params_b": 9.0,
        "quant_hint": "UNCENSORED DeepSeek-V4-Pro distilled into Qwen3.5-9B Heretic (1.47M dl, Nov 2026) — IQ4_XS (4.99GiB) fits 100% in RTX 3060 Ti VRAM & S25 Ultra!",
        "prefer_patterns": [r"IQ4_XS", r"Q3_K_M", r"Q2_K"],
    },
    {
        "repo": "mradermacher/Huihui-Qwen3-Coder-30B-A3B-Instruct-abliterated-i1-GGUF",
        "category": "massive_moe",
        "family": "qwen3",
        "params_b": 30.0,
        "quant_hint": "UNCENSORED 30B Coder MoE (3B active) — i1-IQ1_S (5.98GiB, fits S25 Ultra!) / i1-IQ2_XXS (7.62GiB, fits RTX 3060 Ti VRAM!)",
        "prefer_patterns": [r"i1-IQ1_S", r"i1-IQ1_M", r"i1-IQ2_XXS"],
    },
    {
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
        "category": "massive_moe",
        "family": "qwen4",
        "params_b": 35.0,
        "quant_hint": "NEW Qwen4 35B MoE (3B active, Dec 2026) — UD-IQ1_S (19.8GiB) / UD-IQ2_XXS (21.8GiB) runs hybrid on RTX 3060 Ti + 31GB RAM! Supported natively by our runtime (qwen4exp).",
        "prefer_patterns": [r"UD-IQ1_S", r"UD-IQ1_M", r"UD-IQ2_XXS", r"UD-Q2_K_XL"],
    },
    {
        "repo": "unsloth/Qwen3-30B-A3B-GGUF",
        "category": "massive_moe",
        "family": "qwen3",
        "params_b": 30.0,
        "quant_hint": "30B MoE (only 3B active!) — IQ2_XXS/UD-IQ1_S fits S25 Ultra & RTX 3060 Ti",
        "prefer_patterns": [r"UD-IQ1_S", r"UD-IQ1_M", r"IQ2_XXS", r"UD-IQ2_XXS", r"Q2_K_L", r"Q4_K_M"],
    },
    {
        "repo": "unsloth/Qwen3-14B-GGUF",
        "category": "massive_dense",
        "family": "qwen3",
        "params_b": 14.0,
        "quant_hint": "14B dense reasoning/coding — IQ2_XXS (~4.5GB) fits S25 Ultra; Q3_K/Q4_K fits RTX 3060 Ti",
        "prefer_patterns": [r"UD-IQ1_M", r"IQ2_XXS", r"UD-IQ2_XXS", r"Q2_K", r"Q3_K_M", r"Q4_K_M"],
    },
    {
        "repo": "unsloth/Qwen3-32B-GGUF",
        "category": "massive_dense",
        "family": "qwen3",
        "params_b": 32.0,
        "quant_hint": "32B flagship dense — UD-IQ1_S/IQ2_XXS (~9-11GB) runs hybrid RTX 3060 Ti + RAM or S25 UFS stream",
        "prefer_patterns": [r"UD-IQ1_S", r"UD-IQ1_M", r"IQ2_XXS", r"Q2_K"],
    },
    {
        "repo": "unsloth/gemma-3-27b-it-GGUF",
        "category": "massive_dense",
        "family": "gemma3",
        "params_b": 27.0,
        "quant_hint": "Gemma 3 27B IT — UD-IQ1_S/IQ2_XXS (~8-10GB) hybrid GPU+RAM or S25 Ultra UFS stream",
        "prefer_patterns": [r"UD-IQ1_S", r"UD-IQ1_M", r"IQ2_XXS", r"Q2_K"],
    },
    {
        "repo": "unsloth/gemma-3-12b-it-GGUF",
        "category": "massive_dense",
        "family": "gemma3",
        "params_b": 12.0,
        "quant_hint": "Gemma 3 12B IT — IQ2_XXS/Q3_K (~4-6GB) fits both RTX 3060 Ti VRAM and S25 Ultra RAM",
        "prefer_patterns": [r"UD-IQ2_XXS", r"IQ2_XXS", r"Q3_K_M", r"Q4_K_M"],
    },
    {
        "repo": "unsloth/Llama-3.3-70B-Instruct-GGUF",
        "category": "massive_70b",
        "family": "llama",
        "params_b": 70.0,
        "quant_hint": "70B Instruct — IQ1_S/IQ1_M (~17-20GB) runs hybrid RTX 3060 Ti + 31GB Linux RAM",
        "prefer_patterns": [r"IQ1_S", r"IQ1_M", r"IQ2_XXS"],
    },
    {
        "repo": "unsloth/Qwen3-8B-GGUF",
        "category": "fast_local_agent",
        "family": "qwen3",
        "params_b": 8.0,
        "quant_hint": "8B fast tool-calling agent — Q4_K_M (~5GB) fits 100% in RTX 3060 Ti VRAM & S25 Ultra RAM",
        "prefer_patterns": [r"Q4_K_M", r"Q3_K_M", r"IQ2_XXS"],
    },
    {
        "repo": "unsloth/Qwen3-4B-GGUF",
        "category": "fast_local_agent",
        "family": "qwen3",
        "params_b": 4.0,
        "quant_hint": "4B ultra-snappy agent — Q4_K_M (~2.5GB) flies on both RTX 3060 Ti and S25 Ultra",
        "prefer_patterns": [r"Q4_K_M", r"Q5_K_M", r"Q8_0"],
    },
    {
        "repo": "unsloth/Qwen3-0.6B-GGUF",
        "category": "draft_edge",
        "family": "qwen3",
        "params_b": 0.6,
        "quant_hint": "0.6B dense Q4_K_M (~400MB) — ultra-fast speculative draft for Qwen3-8B/14B/32B",
        "prefer_patterns": [r"Q4_K_M", r"Q8_0"],
        "draft_capable": True,
    },
]


def _hf_get_json(url: str, timeout: float = 12.0) -> Any:
    headers = {"User-Agent": "LittleBit-Hermes-Hub/1.0"}
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _infer_params_b(text: str) -> float:
    m = re.search(r"(?:^|[-_/])(\d+(?:\.\d+)?)\s*b(?:$|[-_.])", text.lower())
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            pass
    m2 = re.search(r"(\d+)m(?:$|[-_.])", text.lower())
    if m2:
        return round(int(m2.group(1)) / 1000.0, 2)
    return 0.0


def _inspect_hf_repo_files(repo_id: str) -> tuple[list[dict[str, Any]], bool]:
    """Return (gguf_files, is_safetensors_littlebit), grouping multi-shard GGUF subdirs automatically."""
    try:
        tree = _hf_get_json(f"https://huggingface.co/api/models/{repo_id}/tree/main?recursive=true", timeout=12.0)
    except Exception:
        return [], False
    ggufs = []
    shard_groups: dict[str, list[dict[str, Any]]] = {}
    has_lb_cfg = False
    st_bytes = 0
    for item in tree:
        if item.get("type") != "file":
            continue
        path = item.get("path", "")
        size = int(item.get("size") or (item.get("lfs") or {}).get("size") or 0)
        if path.lower().endswith(".gguf") and "mmproj" not in path.lower():
            m_shard = re.match(r"(.+)-(\d{5})-of-(\d{5})\.gguf$", path, re.IGNORECASE)
            if m_shard:
                base_key = m_shard.group(1)
                shard_groups.setdefault(base_key, []).append({
                    "path": path,
                    "size": size,
                    "url": f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(path)}",
                })
            else:
                ggufs.append({
                    "filename": path,
                    "size_bytes": size,
                    "sha": (item.get("lfs") or {}).get("oid") or item.get("oid") or "",
                    "download_url": f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(path)}",
                })
        elif path == "littlebit_config.json":
            has_lb_cfg = True
        elif path.endswith(".safetensors"):
            st_bytes += size
    for base_key, shards in shard_groups.items():
        shards_sorted = sorted(shards, key=lambda s: s["path"])
        total_sz = sum(s["size"] for s in shards_sorted)
        ggufs.append({
            "filename": shards_sorted[0]["path"],
            "size_bytes": total_sz,
            "sha": "",
            "download_url": shards_sorted[0]["url"],
            "shard_urls": [s["url"] for s in shards_sorted],
            "shard_count": len(shards_sorted),
        })
    if has_lb_cfg and not ggufs:
        ggufs.append({
            "filename": "littlebit_checkpoint (auto-convert to GGUF)",
            "size_bytes": max(st_bytes, 100 * 1024 * 1024),
            "sha": "",
            "download_url": f"hf://{repo_id}",
            "needs_convert": True,
        })
    return ggufs, has_lb_cfg


def _pick_representative_files(files: list[dict[str, Any]], prefer_patterns: list[str] | None = None,
                               prefer_files: list[str] | None = None, max_files: int = 3) -> list[dict[str, Any]]:
    if not files:
        return []
    chosen: list[dict[str, Any]] = []
    seen: set[str] = set()
    if prefer_files:
        for pf in prefer_files:
            for f in files:
                if f["filename"] == pf and pf not in seen:
                    chosen.append(f)
                    seen.add(pf)
    if prefer_patterns:
        for pat in prefer_patterns:
            rx = re.compile(pat, re.IGNORECASE)
            for f in files:
                if rx.search(f["filename"]) and f["filename"] not in seen:
                    chosen.append(f)
                    seen.add(f["filename"])
                    if len(chosen) >= max_files:
                        return chosen
    for f in sorted(files, key=lambda x: x["size_bytes"]):
        if f["filename"] not in seen:
            chosen.append(f)
            seen.add(f["filename"])
            if len(chosen) >= max_files:
                break
    return chosen


def scan_local_models() -> list[dict[str, Any]]:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    found: list[dict[str, Any]] = []
    for p in sorted(MODELS_DIR.rglob("*.gguf")):
        if not p.is_file():
            continue
        st = p.stat()
        meta_p = p.with_suffix(".littlebit.json")
        meta = {}
        if meta_p.is_file():
            try:
                meta = json.loads(meta_p.read_text())
            except Exception:
                pass
        found.append({
            "name": p.stem,
            "filename": p.name,
            "path": str(p),
            "size_bytes": st.st_size,
            "size_mib": round(st.st_size / (1024 * 1024), 1),
            "modified_ts": int(st.st_mtime),
            "source_repo": meta.get("repo", ""),
            "is_littlebit": meta.get("is_littlebit", "littlebit" in p.name.lower()),
            "rea_evidence_id": meta.get("rea_evidence_id", ""),
        })
    return found


def refresh_catalog(force: bool = False, ttl_s: int = DEFAULT_TTL_S) -> dict[str, Any]:
    """Fetch fresh LittleBit, NanoQuant, 1-bit, and massive GGUF catalogs from HuggingFace."""
    prev_cache: dict[str, Any] = {}
    if CATALOG_CACHE.is_file():
        try:
            prev_cache = json.loads(CATALOG_CACHE.read_text())
            age = time.time() - prev_cache.get("updated_at", 0)
            if not force and age < ttl_s and prev_cache.get("entries"):
                prev_cache["from_cache"] = True
                prev_cache["cache_age_s"] = int(age)
                return prev_cache
        except Exception:
            prev_cache = {}

    prev_lastmod = {e["id"]: e.get("last_modified", "") for e in prev_cache.get("entries", [])}
    entries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    errors: list[str] = []

    linux_dev = detect_linux_host()
    s25_dev = detect_s25_ultra(probe_adb=False)

    def add_entry(repo_id: str, category: str, fobj: dict[str, Any], *, downloads: int = 0, likes: int = 0,
                  last_mod: str = "", tags: list[str] | None = None, params_b: float = 0.0,
                  quant_hint: str = "", is_littlebit: bool = False, draft_capable: bool = False):
        eid = f"{repo_id}::{fobj['filename']}"
        if eid in seen_ids:
            return
        seen_ids.add(eid)
        sz = int(fobj.get("size_bytes", 0))
        pb = params_b or _infer_params_b(repo_id + " " + fobj["filename"])
        fit_linux = assess_model_fit(sz, linux_dev, is_littlebit=is_littlebit, params_b=pb)
        fit_s25 = assess_model_fit(sz, s25_dev, is_littlebit=is_littlebit, params_b=pb)
        was_mod = prev_lastmod.get(eid)
        status_flag = "new" if (prev_lastmod and eid not in prev_lastmod) else (
            "updated" if (was_mod and last_mod and was_mod != last_mod) else "current"
        )
        entries.append({
            "id": eid,
            "repo": repo_id,
            "filename": fobj["filename"],
            "download_url": fobj["download_url"],
            "needs_convert": bool(fobj.get("needs_convert", False)),
            "category": category,
            "params_b": pb,
            "size_bytes": sz,
            "size_mib": round(sz / (1024 * 1024), 1),
            "downloads": downloads,
            "likes": likes,
            "last_modified": last_mod,
            "tags": (tags or [])[:8],
            "quant_hint": quant_hint,
            "is_littlebit": is_littlebit,
            "draft_capable": draft_capable,
            "update_status": status_flag,
            "fit": {
                "linux": fit_linux,
                "s25_ultra": fit_s25,
            },
        })

    # 1. Live refresh of curated massive + LittleBit flagship repos
    for spec in CURATED_LIVE_REPOS:
        repo_id = spec["repo"]
        try:
            info = _hf_get_json(f"https://huggingface.co/api/models/{repo_id}", timeout=10.0)
            files, has_lb = _inspect_hf_repo_files(repo_id)
            picked = _pick_representative_files(
                files,
                prefer_patterns=spec.get("prefer_patterns"),
                prefer_files=spec.get("prefer_files"),
                max_files=3,
            )
            for fobj in picked:
                add_entry(
                    repo_id,
                    spec["category"],
                    fobj,
                    downloads=int(info.get("downloads", 0)),
                    likes=int(info.get("likes", 0)),
                    last_mod=str(info.get("lastModified", "")),
                    tags=info.get("tags", []),
                    params_b=float(spec.get("params_b", 0.0)),
                    quant_hint=spec.get("quant_hint", ""),
                    is_littlebit=bool(spec.get("is_littlebit") or has_lb),
                    draft_capable=bool(spec.get("draft_capable", False)),
                )
        except Exception as e:
            errors.append(f"{repo_id}: {e}")

    # 2. Live HuggingFace dynamic discovery for newly released LittleBit, NanoQuant & Q1_0 models
    live_queries = [
        ("littlebit_sub1bit", "https://huggingface.co/api/models?search=littlebit&sort=lastModified&direction=-1&limit=12"),
        ("nanoquant_sub1bit", "https://huggingface.co/api/models?search=nanoquant&sort=lastModified&direction=-1&limit=8"),
        ("q1_0_1bit", "https://huggingface.co/api/models?search=Q1_0&sort=lastModified&direction=-1&limit=8"),
    ]
    for cat, qurl in live_queries:
        try:
            models = _hf_get_json(qurl, timeout=10.0)
            for m in models:
                repo_id = m.get("id", "")
                if not repo_id or "little-bitch" in repo_id.lower():
                    continue
                tags = [t.lower() for t in m.get("tags", [])]
                if not any(k in tags or k in repo_id.lower() for k in ("gguf", "littlebit", "nanoquant", "q1_0", "sub-1-bit")):
                    continue
                files, has_lb = _inspect_hf_repo_files(repo_id)
                picked = _pick_representative_files(files, max_files=2)
                for fobj in picked:
                    add_entry(
                        repo_id,
                        cat,
                        fobj,
                        downloads=int(m.get("downloads", 0)),
                        likes=int(m.get("likes", 0)),
                        last_mod=str(m.get("lastModified", "")),
                        tags=m.get("tags", []),
                        quant_hint="Live HuggingFace discovery",
                        is_littlebit=(cat == "littlebit_sub1bit" or has_lb or "littlebit" in repo_id.lower()),
                    )
        except Exception as e:
            errors.append(f"query {cat}: {e}")

    catalog = {
        "updated_at": int(time.time()),
        "updated_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ttl_s": ttl_s,
        "from_cache": False,
        "entry_count": len(entries),
        "new_count": sum(1 for e in entries if e["update_status"] == "new"),
        "updated_count": sum(1 for e in entries if e["update_status"] == "updated"),
        "devices": {
            "linux": linux_dev.to_dict(),
            "s25_ultra": s25_dev.to_dict(),
        },
        "entries": entries,
        "errors": errors,
    }
    CATALOG_CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CATALOG_CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(catalog, indent=2))
    tmp.replace(CATALOG_CACHE)
    return catalog


def recommend_for_device(device_key: str = "linux", category: str | None = None,
                         query: str | None = None, force_refresh: bool = False) -> dict[str, Any]:
    cat = refresh_catalog(force=force_refresh)
    entries = cat.get("entries", [])
    if category:
        entries = [e for e in entries if e.get("category") == category]
    if query:
        q = query.lower()
        entries = [
            e for e in entries
            if q in e["repo"].lower() or q in e["filename"].lower() or q in e.get("quant_hint", "").lower()
            or any(q in t.lower() for t in e.get("tags", []))
        ]

    tier_rank = {
        "full_gpu": 0, "phone_fast": 0,
        "hybrid_gpu_cpu": 1, "phone_fit": 1,
        "cpu_ram": 2, "phone_ufs_stream": 2,
        "mmap_stream": 3,
        "too_large": 9,
    }

    def sort_key(e: dict[str, Any]):
        f = e["fit"].get(device_key, {})
        tr = tier_rank.get(f.get("tier", "too_large"), 9)
        is_lb = 0 if e.get("is_littlebit") else 1
        return (tr, is_lb, -float(e.get("params_b", 0.0)), -int(e.get("downloads", 0)))

    ranked = sorted(entries, key=sort_key)
    return {
        "device": device_key,
        "updated_iso": cat.get("updated_iso"),
        "from_cache": cat.get("from_cache", False),
        "total_matched": len(ranked),
        "local_models": scan_local_models(),
        "recommendations": ranked,
    }


def search_any_hf(query: str, limit: int = 12) -> list[dict[str, Any]]:
    """Search ANY HuggingFace GGUF or LittleBit repo live."""
    q = urllib.parse.quote(query)
    url = f"https://huggingface.co/api/models?search={q}&sort=downloads&direction=-1&limit={limit}"
    models = _hf_get_json(url, timeout=12.0)
    linux_dev = detect_linux_host()
    s25_dev = detect_s25_ultra(probe_adb=False)
    results = []
    for m in models:
        repo_id = m.get("id", "")
        files, has_lb = _inspect_hf_repo_files(repo_id)
        if not files:
            continue
        pb = _infer_params_b(repo_id)
        picked = _pick_representative_files(files, max_files=3)
        for fobj in picked:
            sz = fobj["size_bytes"]
            results.append({
                "repo": repo_id,
                "filename": fobj["filename"],
                "download_url": fobj["download_url"],
                "needs_convert": bool(fobj.get("needs_convert", False)),
                "size_mib": round(sz / (1024 * 1024), 1),
                "downloads": int(m.get("downloads", 0)),
                "last_modified": m.get("lastModified", ""),
                "is_littlebit": has_lb or "littlebit" in repo_id.lower(),
                "fit": {
                    "linux": assess_model_fit(sz, linux_dev, is_littlebit=has_lb, params_b=pb),
                    "s25_ultra": assess_model_fit(sz, s25_dev, is_littlebit=has_lb, params_b=pb),
                },
            })
    return results


def download_model(source: str, filename: str | None = None, *, quantize_heads: bool = True,
                   verify_rea: bool = True) -> dict[str, Any]:
    """Download ANY model from HuggingFace ('org/repo' or 'org/repo:file.gguf') or direct URL.

    If the HuggingFace repo is a SamsungLabs/LittleBit safetensors checkpoint (has littlebit_config.json),
    downloads the checkpoint and automatically converts it to GGUF + optionally quantizes dense
    embedding/lm_head tensors to Q4_K/Q6_K.
    """
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    repo_id = ""
    url = ""
    out_dir: Path
    needs_convert = False

    if source.startswith(("http://", "https://")):
        url = source
        fname = filename or Path(urllib.parse.urlparse(url).path).name or "downloaded-model.gguf"
        out_dir = MODELS_DIR / Path(fname).stem
    else:
        if "::" in source:
            repo_id, filename = source.split("::", 1)
        elif ":" in source:
            repo_id, filename = source.split(":", 1)
        else:
            repo_id = source.strip()
        files, has_lb = _inspect_hf_repo_files(repo_id)
        if not files:
            return {"ok": False, "error": f"No GGUF or LittleBit checkpoint files found in HuggingFace repo '{repo_id}'"}
        chosen = None
        if filename:
            for f in files:
                if f["filename"] == filename or f["filename"].endswith(filename):
                    chosen = f
                    break
        if chosen is None:
            # Prefer smallest good GGUF or Q4_K / IQ2_XXS
            chosen = _pick_representative_files(
                files, prefer_patterns=[r"q4_k", r"iq2_xxs", r"ud-iq1", r"\.gguf$"], max_files=1
            )[0]
        needs_convert = bool(chosen.get("needs_convert", False)) or (has_lb and not chosen["filename"].endswith(".gguf"))
        fname = chosen["filename"]
        url = chosen["download_url"]
        out_dir = MODELS_DIR / repo_id.replace("/", "__")

    out_dir.mkdir(parents=True, exist_ok=True)

    if needs_convert:
        # Download full HF LittleBit safetensors repo and convert to GGUF via littlebit_gguf!
        ckpt_dir = out_dir / "checkpoint"
        py = gpu_python()
        dl_code = (
            "from huggingface_hub import snapshot_download; "
            f"snapshot_download(repo_id={repo_id!r}, local_dir={str(ckpt_dir)!r})"
        )
        r = subprocess.run([py, "-c", dl_code], capture_output=True, text=True)
        if r.returncode != 0:
            return {"ok": False, "error": f"HF snapshot_download failed: {r.stderr[-600:]}"}
        raw_gguf = out_dir / f"{repo_id.split('/')[-1]}-bf16.gguf"
        env = os.environ.copy()
        env["LLAMA_CPP_DIR"] = str(PROJECT_ROOT / "runtime" / "llama-src")
        env["PYTHONPATH"] = str(PROJECT_ROOT / "runtime" / "python") + ":" + env.get("PYTHONPATH", "")
        conv = subprocess.run(
            [py, "-m", "littlebit_gguf.convert", str(ckpt_dir), "--outtype", "bf16", "--outfile", str(raw_gguf)],
            env=env, capture_output=True, text=True,
        )
        if conv.returncode != 0:
            return {"ok": False, "error": f"LittleBit GGUF conversion failed: {conv.stderr[-800:]}"}
        final_gguf = raw_gguf
        if quantize_heads:
            qbin = PROJECT_ROOT / "dist" / "linux-x86_64" / "llama-quantize"
            q_gguf = out_dir / f"{repo_id.split('/')[-1]}-q4k_q6k.gguf"
            if qbin.exists():
                qr = subprocess.run(
                    [str(qbin), "--token-embedding-type", "q4_k", "--output-tensor-type", "q6_k",
                     str(raw_gguf), str(q_gguf), "COPY"],
                    capture_output=True, text=True,
                )
                if qr.returncode == 0 and q_gguf.exists():
                    final_gguf = q_gguf
    else:
        shard_urls = chosen.get("shard_urls") if (not source.startswith(("http://", "https://")) and chosen) else None
        if shard_urls:
            final_gguf = out_dir / Path(shard_urls[0]).name
            for su in shard_urls:
                dest = out_dir / Path(urllib.parse.urlparse(su).path).name
                cmd = ["curl", "-L", "-C", "-", "--fail", "--silent", "--show-error", "-o", str(dest), su]
                token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
                if token and "huggingface.co" in su:
                    cmd = ["curl", "-H", f"Authorization: Bearer {token}"] + cmd[1:]
                r = subprocess.run(cmd, capture_output=True, text=True)
                if r.returncode != 0:
                    return {"ok": False, "error": f"Shard download failed ({su}): {r.stderr[-600:]}"}
        else:
            final_gguf = out_dir / Path(fname).name
            cmd = ["curl", "-L", "-C", "-", "--fail", "--silent", "--show-error", "-o", str(final_gguf), url]
            token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
            if token and "huggingface.co" in url:
                cmd = ["curl", "-H", f"Authorization: Bearer {token}"] + cmd[1:]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                return {"ok": False, "error": f"Download failed: {r.stderr[-600:]}"}

    rea_info: dict[str, Any] = {}
    if verify_rea:
        rea_info = verify_gguf_with_rea(final_gguf)

    sidecar = {
        "repo": repo_id or url,
        "filename": final_gguf.name,
        "downloaded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "is_littlebit": bool(rea_info.get("is_littlebit", "littlebit" in final_gguf.name.lower())),
        "rea_evidence_id": rea_info.get("evidence_id", ""),
        "header_sha256": rea_info.get("header_sha256", ""),
    }
    final_gguf.with_suffix(".littlebit.json").write_text(json.dumps(sidecar, indent=2))
    return {
        "ok": True,
        "path": str(final_gguf),
        "size_mib": round(final_gguf.stat().st_size / (1024 * 1024), 1),
        "converted_from_safetensors": needs_convert,
        "rea": rea_info,
    }


def verify_gguf_with_rea(gguf_path: Path) -> dict[str, Any]:
    real_path = str(Path(gguf_path).resolve())
    try:
        out = subprocess.check_output(
            ["npx", "-y", "rea-agents@6.8.0", "inspect-model-artifact", real_path, "--format", "json"],
            text=True, timeout=45, stderr=subprocess.DEVNULL,
        )
        data = json.loads(out)
        norm = data.get("normalized_result") or {}
        meta = {m.get("key"): m.get("value") for m in (norm.get("metadata") or [])}
        is_lb = any(k.startswith("littlebit.") for k in meta)
        return {
            "verified": True,
            "evidence_id": data.get("evidence_id", ""),
            "format": norm.get("format", ""),
            "gguf_version": norm.get("version"),
            "header_sha256": (norm.get("artifact") or {}).get("header_sha256", ""),
            "file_size": (norm.get("artifact") or {}).get("file_size", 0),
            "architecture": meta.get("general.architecture", ""),
            "model_name": meta.get("general.name", ""),
            "is_littlebit": is_lb,
            "littlebit_version": meta.get("littlebit.version") or meta.get("littlebit.format_version"),
            "littlebit_eff_bits": meta.get("littlebit.eff_bit") or meta.get("littlebit.eff_bits"),
            "littlebit_use_itq": meta.get("littlebit.itq") if "littlebit.itq" in meta else meta.get("littlebit.use_itq"),
            "littlebit_residual": meta.get("littlebit.residual"),
        }
    except Exception as e:
        return {"verified": False, "error": str(e)}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["refresh", "recommend", "search", "download", "local"])
    ap.add_argument("arg", nargs="?", default="")
    ap.add_argument("--device", default="linux", choices=["linux", "s25_ultra"])
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if args.cmd == "refresh":
        res = refresh_catalog(force=True)
        print(json.dumps({k: v for k, v in res.items() if k != "entries"}, indent=2))
        print(f"Total entries: {res['entry_count']}")
    elif args.cmd == "recommend":
        res = recommend_for_device(args.device, query=args.arg or None, force_refresh=args.force)
        print(json.dumps(res, indent=2)[:4000])
    elif args.cmd == "search":
        print(json.dumps(search_any_hf(args.arg), indent=2)[:4000])
    elif args.cmd == "download":
        print(json.dumps(download_model(args.arg), indent=2))
    elif args.cmd == "local":
        print(json.dumps(scan_local_models(), indent=2))
