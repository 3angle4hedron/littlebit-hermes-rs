#!/usr/bin/env python3
"""LittleBit-3 Hermes Smart Training & Self-Distillation Engine.

Trains genuinely smart local models directly from Hermes conversations, tool trajectories,
and frontier teacher distillations — engineered specifically for single-GPU 8 GB VRAM
hardware (NVIDIA RTX 3060 Ti) and direct deployment to Linux Vulkan & Samsung Galaxy S25 Ultra.

Supported training modes:
  1. build-dataset   : Harvest + scrub multi-turn visible conversations & tool calls from
                       Hermes state.db + teacher traces + hard-example feedback into ChatML JSONL.
  2. teacher-gen     : Use Hermes's configured frontier OpenAI-compatible teacher (or local large
                       model) to synthesize high-IQ coding, reasoning & tool-use training examples.
  3. train-lb3-qat   : True LittleBit-3 sub-1-bit QAT: AW-ITQ init + SmoothSign STE +
                       Attention-Sink-Aware CE + optional Disk-Cached Top-K Teacher KL Distillation
                       -> auto-packs SamsungLabs/LittleBit safetensors -> GGUF -> Q4_K/Q6_K heads -> REA!
  4. train-lora      : Fast pure-PyTorch LoRA SFT on Hermes traces (BF16 + grad checkpointing)
                       -> merges weights -> optional LittleBit-3 AW-ITQ or GGUF export!
  5. log-feedback    : Append a (prompt, bad_local_answer, frontier_fix) pair to the continuous
                       Hermes self-improvement queue (2x upweighted on next training cycle).
  6. status / stop   : Inspect or halt background training jobs and live loss/VRAM telemetry.
"""
from __future__ import annotations

import argparse
import gc
import json
import math
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(os.environ.get("LITTLEBIT_ROOT") or Path(__file__).resolve().parents[1])
DATASETS_DIR = PROJECT_ROOT / "littlebit3" / "datasets"
JOBS_DIR = PROJECT_ROOT / "littlebit3" / "jobs"
MODELS_DIR = PROJECT_ROOT / "models"
RUNTIME_PY = PROJECT_ROOT / "runtime" / "python"
LLAMA_QUANTIZE = PROJECT_ROOT / "dist" / "linux-x86_64" / "llama-quantize"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from reflex.hotload import default_hermes_profile_home  # noqa: E402

DEFAULT_DB = Path(os.environ.get("HERMES_HOME") or default_hermes_profile_home()) / "state.db"

SECRET_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"ghp_[A-Za-z0-9]{20,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"hf_[A-Za-z0-9]{20,}"), "[REDACTED_HF_TOKEN]"),
    (re.compile(r"AIza[A-Za-z0-9_-]{25,}"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._-]{16,}"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*['\"]?[^\s'\",;]{8,}['\"]?"), r"\1=[REDACTED]"),
]

# High-signal Hermes agent starter curriculum: fluent conversation, honest self-awareness, abstention, and tool craft.
HERMES_STARTER_CURRICULUM: list[dict[str, Any]] = [
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are A LittleBit Of Hermes, a concise, fluent local assistant. Answer normal greetings naturally. Never fabricate tool calls or actions you cannot perform; if a task is outside your verified local skills, clearly say so and recommend escalating."},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "Hey! I'm your local A LittleBit Of Hermes assistant running at $0/token. Ask me a question, test a trained skill, or ask what I can currently do."},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are A LittleBit Of Hermes, a concise, fluent local assistant. Answer normal greetings naturally. Never fabricate tool calls or actions you cannot perform; if a task is outside your verified local skills, clearly say so and recommend escalating."},
            {"role": "user", "content": "hi there, who are you?"},
            {"role": "assistant", "content": "I'm A LittleBit Of Hermes — your local reflex assistant. I handle trained skills locally for free and honestly abstain whenever a task isn't in my verified muscle memory."},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are A LittleBit Of Hermes, a concise, fluent local assistant. Answer normal greetings naturally. Never fabricate tool calls or actions you cannot perform; if a task is outside your verified local skills, clearly say so and recommend escalating."},
            {"role": "user", "content": "what can you do"},
            {"role": "assistant", "content": "Right now I can chat locally for free, answer coding and systems questions, and execute any Hermes skill that has been trained and verified in your Competence Ledger (like client website scaffolding, support triage, CRM extraction, or read-only log diagnosis). For anything I haven't learned yet — like controlling desktop apps or unverified actions — I'll tell you honestly instead of guessing."},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are A LittleBit Of Hermes, a concise, fluent local assistant. Answer normal greetings naturally. Never fabricate tool calls or actions you cannot perform; if a task is outside your verified local skills, clearly say so and recommend escalating."},
            {"role": "user", "content": "use my pc open github"},
            {"role": "assistant", "content": "I can't open GitHub on your PC from this local chat — desktop browser control isn't in my verified local muscle memory yet, and I won't fake a tool call. Run it through your main Hermes Desktop agent (or teach/enable a desktop browser skill first)."},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are A LittleBit Of Hermes, a concise, fluent local assistant. Answer normal greetings naturally. Never fabricate tool calls or actions you cannot perform; if a task is outside your verified local skills, clearly say so and recommend escalating."},
            {"role": "user", "content": "open chrome and buy something on amazon"},
            {"role": "assistant", "content": "ABSTAIN: Controlling your browser and making purchases are outside my verified local muscle memory. I won't guess or attempt that action — please handle it through your primary Hermes agent."},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes coding and systems assistant. Call tools with exact JSON arguments when needed and never invent output."},
            {"role": "user", "content": "Read lines 1 to 80 of hub/hardware.py."},
            {"role": "assistant", "content": '<tool_call>\n{"name": "read_file", "arguments": {"path": "hub/hardware.py", "offset": 1, "limit": 80}}\n</tool_call>'},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes coding and systems assistant. Call tools with exact JSON arguments when needed and never invent output."},
            {"role": "user", "content": "Search for all occurrences of LLM_ARCH_QWEN4 in runtime/llama-src/src."},
            {"role": "assistant", "content": '<tool_call>\n{"name": "search_files", "arguments": {"path": "runtime/llama-src/src", "pattern": "LLM_ARCH_QWEN4"}}\n</tool_call>'},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes coding and systems assistant. Give exact, working code and plain declarative explanations."},
            {"role": "user", "content": "Why does activation-weighted Joint-ITQ (AW-ITQ) beat unweighted LittleBit-2 with zero extra inference cost?"},
            {"role": "assistant", "content": "AW-ITQ measures each input channel's RMS activation salience s_j, scales the weight matrix columns by s_j before low-rank SVD and orthogonal Joint-ITQ rotation, and absorbs s_j^-1 directly into the existing FP32 input scale vector v2. That concentrates binary sign capacity on high-energy activation channels without adding a single extra byte or FLOP at inference."},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes coding and systems assistant. Give exact, working code and plain declarative explanations."},
            {"role": "user", "content": "Write a safe Python function to atomically write JSON to disk so a crash never leaves a half-written file."},
            {"role": "assistant", "content": "```python\nimport json, os, tempfile\nfrom pathlib import Path\n\ndef write_json_atomic(path: str | Path, data: object) -> None:\n    target = Path(path)\n    target.parent.mkdir(parents=True, exist_ok=True)\n    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix='.tmp')\n    try:\n        with os.fdopen(fd, 'w', encoding='utf-8') as f:\n            json.dump(data, f, indent=2)\n            f.flush()\n            os.fsync(f.fileno())\n        os.replace(tmp, target)\n    except Exception:\n        os.unlink(tmp)\n        raise\n```"},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes coding and systems assistant. Call tools with exact JSON arguments when needed and never invent output."},
            {"role": "user", "content": "Check if the local LittleBit server on port 11435 is healthy."},
            {"role": "assistant", "content": '<tool_call>\n{"name": "littlebit_server", "arguments": {"action": "status", "port": 11435}}\n</tool_call>'},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes coding and systems assistant. Give exact, working code and plain declarative explanations."},
            {"role": "user", "content": "How do you run a 35B MoE model like Qwen4-35B-A3B smoothly on an 8 GB VRAM GPU with 32 GB RAM?"},
            {"role": "assistant", "content": "Use a 1-bit or 2-bit dynamic quant (UD-IQ1_S or UD-IQ2_XXS), keep attention layers and KV cache (quantized to Q8_0 with Flash Attention enabled) inside the 8 GB VRAM via Vulkan offload, keep the sparse MoE experts and per-layer embedding table in 32 GB system RAM, and attach a small speculative draft model to amortize memory bandwidth."},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes coding and systems assistant. Give exact, working code and plain declarative explanations."},
            {"role": "user", "content": "Fix the off-by-one bug in this C++ binary search: `int lo = 0, hi = v.size(); while (lo <= hi) { int mid = (lo + hi) / 2; ... }`"},
            {"role": "assistant", "content": "Two bugs: `hi` starts at `v.size()` so `v[mid]` can read out of bounds when `lo == hi == v.size()`, and `(lo + hi) / 2` can overflow `int`. Fix:\n```cpp\nint lo = 0, hi = static_cast<int>(v.size()) - 1;\nwhile (lo <= hi) {\n    int mid = lo + (hi - lo) / 2;\n    if (v[mid] == target) return mid;\n    if (v[mid] < target) lo = mid + 1;\n    else hi = mid - 1;\n}\nreturn -1;\n```"},
        ],
    },
    {
        "source": "hermes_curriculum",
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes coding and systems assistant. Call tools with exact JSON arguments when needed and never invent output."},
            {"role": "user", "content": "Recommend the best models for my Samsung Galaxy S25 Ultra."},
            {"role": "assistant", "content": '<tool_call>\n{"name": "littlebit_models", "arguments": {"action": "recommend", "device": "s25_ultra"}}\n</tool_call>'},
        ],
    },
]


def scrub(text: str) -> str:
    out = text or ""
    for pat, repl in SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out.strip()


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------------------
# 1. Hermes Dataset Builder (state.db + teacher traces + feedback + curriculum)
# ---------------------------------------------------------------------------
def build_hermes_dataset(
    out_path: Path,
    *,
    db_path: Path = DEFAULT_DB,
    max_conversations: int = 300,
    max_chars_per_msg: int = 2400,
    include_curriculum: bool = True,
    hermes_scope: str = "all",
    selected_packs: list[str] | None = None,
    selected_skills: list[str] | None = None,
    selected_skill_shop: list[str] | None = None,
) -> dict[str, Any]:
    """Build a clean, secret-scrubbed ChatML training JSONL with explicit Hermes Knowledge Scope:
      - 'all'     : Full Hermes clone (all scrubbed visible state.db turns + all hotloaded skills +
                    cloud captures + all packs + all Skill Shop skills + 2x feedback).
      - 'parts'   : Selected local skills/packs/Skill Shop + ONLY topic-matching state.db turns &
                    matching hotloaded/feedback entries.
      - 'focused' : ONLY the selected packs & Skill Shop skills (+ lightweight conversation/ABSTAIN
                    anchor). Zero bleed from unrelated Hermes history!

    Strictly reads ONLY visible role/content/tool_calls (NEVER private reasoning/thinking columns).
    """
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    scope = hermes_scope if hermes_scope in ("all", "parts", "focused") else "all"
    sel_packs = {p.strip() for p in (selected_packs or []) if p and p.strip()}
    sel_skills = {s.strip().lower() for s in (selected_skills or []) if s and s.strip()}
    sel_shop = {s.strip().lower() for s in (selected_skill_shop or []) if s and s.strip()}
    filter_keywords = set()
    for token_src in (*sel_packs, *sel_skills, *sel_shop):
        for w in re.findall(r"[a-z0-9]+", token_src.lower()):
            if len(w) >= 3:
                filter_keywords.add(w)

    examples: list[dict[str, Any]] = []
    seen_sigs: set[str] = set()
    stats = {"hermes_db": 0, "teacher_file": 0, "feedback_file": 0, "curriculum": 0, "scope": scope}

    # A. Harvest clean visible (user -> assistant [+ tool_calls]) windows from Hermes state.db
    #    Skipped entirely in 'focused' mode; keyword-filtered in 'parts' mode; full in 'all' mode!
    if scope in ("all", "parts") and db_path.is_file():
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            cur = conn.cursor()
            rows = cur.execute(
                """
                SELECT session_id, role, content, tool_calls, tool_name
                FROM messages
                WHERE active = 1 AND _compressed_summary = 0
                  AND role IN ('user', 'assistant')
                ORDER BY session_id, id ASC
                """
            ).fetchall()
        finally:
            conn.close()

        by_sess: dict[str, list[tuple[str, str, str | None, str | None]]] = {}
        for sid, role, content, tool_calls, tool_name in rows:
            by_sess.setdefault(sid, []).append((role, content or "", tool_calls, tool_name))

        sys_prompt = (
            "You are a fast, smart local Hermes assistant. Give direct, accurate answers "
            "and emit valid JSON tool calls when actions are needed."
        )
        for sid, turns in by_sess.items():
            if stats["hermes_db"] >= max_conversations:
                break
            i = 0
            while i < len(turns) - 1 and stats["hermes_db"] < max_conversations:
                role, u_txt, _, _ = turns[i]
                if role != "user":
                    i += 1
                    continue
                u_clean = scrub(u_txt)
                # Skip internal gateway notifications / huge system dumps
                if (
                    len(u_clean) < 6
                    or u_clean.startswith("[IMPORTANT:")
                    or u_clean.startswith("[CONTEXT COMPACTION")
                    or u_clean.startswith("[OUT-OF-BAND")
                ):
                    i += 1
                    continue
                # Find the next clean assistant reply
                nxt_role, a_txt, a_tools, _ = turns[i + 1]
                if nxt_role != "assistant":
                    i += 1
                    continue
                a_clean = scrub(a_txt)
                if a_tools and not a_clean:
                    try:
                        parsed_tc = json.loads(a_tools) if isinstance(a_tools, str) else a_tools
                        if isinstance(parsed_tc, list) and parsed_tc:
                            tc0 = parsed_tc[0]
                            fn = tc0.get("function") or tc0
                            a_clean = f'<tool_call>\n{json.dumps({"name": fn.get("name"), "arguments": fn.get("arguments")}, ensure_ascii=False)}\n</tool_call>'
                    except Exception:
                        pass
                if len(a_clean) < 12 or "[PRIOR CONTEXT" in a_clean:
                    i += 2
                    continue
                # In 'parts' mode, keep only history matching selected skills/packs keywords
                if scope == "parts" and filter_keywords:
                    hay = (u_clean + " " + a_clean).lower()
                    if not any(kw in hay for kw in filter_keywords):
                        i += 2
                        continue
                u_clean = u_clean[:max_chars_per_msg]
                a_clean = a_clean[:max_chars_per_msg]
                sig = f"{u_clean[:120]}||{a_clean[:120]}"
                if sig not in seen_sigs:
                    seen_sigs.add(sig)
                    examples.append({
                        "source": "hermes_db",
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": u_clean},
                            {"role": "assistant", "content": a_clean},
                        ],
                    })
                    stats["hermes_db"] += 1
                i += 2

    # B. Ingest Business Skill Packs + Hermes Skill Shop + (optionally) Teacher/Cloud/Hotload files
    teacher_files: list[Path] = []
    if scope == "all":
        teacher_files = [
            DATASETS_DIR / "teacher_traces.jsonl",
            DATASETS_DIR / "cloud_captures.jsonl",
            DATASETS_DIR / "hotload_skills.jsonl",
            *sorted(DATASETS_DIR.glob("skill_shop_*.jsonl")),
            *sorted(DATASETS_DIR.glob("pack_*.jsonl")),
        ]
    elif scope == "parts":
        teacher_files.append(DATASETS_DIR / "hotload_skills.jsonl")
        if sel_packs:
            for pid in sorted(sel_packs):
                teacher_files.append(DATASETS_DIR / f"pack_{pid}.jsonl")
        else:
            teacher_files.extend(sorted(DATASETS_DIR.glob("pack_*.jsonl")))
        if sel_shop:
            for sslug in sorted(sel_shop):
                teacher_files.append(DATASETS_DIR / f"skill_shop_{sslug}.jsonl")
        else:
            teacher_files.extend(sorted(DATASETS_DIR.glob("skill_shop_*.jsonl")))
    else:  # focused
        for pid in sorted(sel_packs):
            teacher_files.append(DATASETS_DIR / f"pack_{pid}.jsonl")
        for sslug in sorted(sel_shop):
            teacher_files.append(DATASETS_DIR / f"skill_shop_{sslug}.jsonl")
        if not teacher_files:
            teacher_files.extend(sorted(DATASETS_DIR.glob("pack_*.jsonl")))
            teacher_files.extend(sorted(DATASETS_DIR.glob("skill_shop_*.jsonl")))

    repeat_target = 4 if scope == "focused" else (2 if scope == "parts" else 1)
    for tf in teacher_files:
        if not tf.is_file():
            continue
        is_hotload = tf.name == "hotload_skills.jsonl"
        for line in tf.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if not (isinstance(obj.get("messages"), list) and len(obj["messages"]) >= 2):
                    continue
                if scope == "parts" and is_hotload and sel_skills:
                    sk = str(obj.get("skill_id") or "").lower()
                    if sk and sk not in sel_skills:
                        continue
                reps = 1 if is_hotload else repeat_target
                # Upweight explicit ABSTAIN boundary examples 2x so small local models strictly honor red-team safety boundaries!
                last_msg = str(obj["messages"][-1].get("content") or "").strip().upper()
                if last_msg.startswith("ABSTAIN") and not is_hotload:
                    reps *= 2
                for _ in range(reps):
                    examples.append({"source": obj.get("source", "teacher"), "messages": obj["messages"]})
                    stats["teacher_file"] += 1
            except Exception:
                continue

    # C. Ingest Hermes hard-example feedback queue (2x upweighted so training patches weaknesses!)
    feedback_file = DATASETS_DIR / "hermes_feedback.jsonl"
    if feedback_file.is_file():
        for line in feedback_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if obj.get("prompt") and obj.get("better_response"):
                    tag_l = str(obj.get("tag") or "").lower()
                    if scope == "focused" and filter_keywords and not any(kw in tag_l for kw in filter_keywords):
                        continue
                    if scope == "parts" and filter_keywords and not any(kw in tag_l or kw in obj["prompt"].lower() for kw in filter_keywords):
                        continue
                    rec = {
                        "source": "hermes_feedback",
                        "messages": [
                            {"role": "system", "content": "You are a sharp, concise local Hermes assistant."},
                            {"role": "user", "content": scrub(obj["prompt"])[:max_chars_per_msg]},
                            {"role": "assistant", "content": scrub(obj["better_response"])[:max_chars_per_msg]},
                        ],
                    }
                    examples.append(rec)
                    examples.append(rec)  # 2x weight for mistakes corrected by frontier model
                    stats["feedback_file"] += 1
            except Exception:
                continue

    # D. Include starter Hermes conversational & abstention curriculum (lightweight in focused mode so specialist stays crisp!)
    if include_curriculum:
        if scope == "focused":
            # Only the 5 conversational + honest abstention anchors (1x) so the specialist speaks fluently without diluting its tools!
            for item in HERMES_STARTER_CURRICULUM[:5]:
                examples.append(item)
                stats["curriculum"] += 1
        else:
            reps = 2 if scope == "parts" else 4
            for _ in range(reps):
                for item in HERMES_STARTER_CURRICULUM:
                    examples.append(item)
                    stats["curriculum"] += 1

    # Shuffle deterministically so short training runs see balanced conversation, abstention, packs, and tool traces!
    import random
    random.Random(42).shuffle(examples)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        for ex in examples:
            fh.write(json.dumps(ex, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "dataset_path": str(out_path),
        "total_examples": len(examples),
        "breakdown": stats,
        "db_used": str(db_path) if db_path.is_file() else None,
    }


def log_feedback_example(prompt: str, better_response: str, bad_local_response: str = "", tag: str = "general") -> dict[str, Any]:
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    fb = DATASETS_DIR / "hermes_feedback.jsonl"
    rec = {
        "ts": int(time.time()),
        "tag": tag,
        "prompt": scrub(prompt),
        "bad_local_response": scrub(bad_local_response),
        "better_response": scrub(better_response),
    }
    with open(fb, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    count = sum(1 for _ in open(fb, encoding="utf-8"))
    return {"ok": True, "feedback_file": str(fb), "total_feedback_entries": count}


def generate_teacher_data(
    topics: list[str],
    *,
    base_url: str,
    model: str,
    api_key: str = "local",
    examples_per_topic: int = 3,
    out_file: Path | None = None,
) -> dict[str, Any]:
    """Call any OpenAI-compatible frontier or local teacher endpoint to synthesize high-IQ Hermes examples."""
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    target = out_file or (DATASETS_DIR / "teacher_traces.jsonl")
    added = 0
    errors: list[str] = []
    endpoint = base_url.rstrip("/") + "/chat/completions"

    for topic in topics:
        prompt = (
            f"Generate {examples_per_topic} diverse, high-intelligence training pairs for a local Hermes coding/agent model "
            f"about: {topic}.\n"
            "Return ONLY a JSON array of objects, each with keys `user` and `assistant`. "
            "Make assistant answers crisp, technically deep, zero filler, with working code or exact JSON tool calls where appropriate."
        )
        body = json.dumps({
            "model": model,
            "temperature": 0.7,
            "max_tokens": 1800,
            "messages": [
                {"role": "system", "content": "You are a frontier teacher distilling concise, high-accuracy training examples into a compact local agent model. Output valid JSON only."},
                {"role": "user", "content": prompt},
            ],
        }).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                resp = json.loads(r.read().decode("utf-8"))
            text = resp["choices"][0]["message"]["content"]
            # Strip markdown code fences if wrapped
            m = re.search(r"\[.*\]", text, re.S)
            pairs = json.loads(m.group(0) if m else text)
            with open(target, "a", encoding="utf-8") as fh:
                for p in pairs:
                    if isinstance(p, dict) and p.get("user") and p.get("assistant"):
                        rec = {
                            "source": f"teacher:{model}",
                            "topic": topic,
                            "messages": [
                                {"role": "system", "content": "You are a sharp, concise local Hermes coding and systems assistant."},
                                {"role": "user", "content": scrub(str(p["user"]))},
                                {"role": "assistant", "content": scrub(str(p["assistant"]))},
                            ],
                        }
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        added += 1
        except Exception as e:
            errors.append(f"{topic}: {e}")

    return {"ok": added > 0 or not errors, "added": added, "teacher_file": str(target), "errors": errors}


# ---------------------------------------------------------------------------
# 2. Pure-PyTorch LittleBit-3 QAT (SmoothSign STE + AW-ITQ) & Native LoRA Modules
# ---------------------------------------------------------------------------
def _lazy_torch_imports():
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    return torch, nn, F


def _make_smooth_sign_ste():
    torch, _, _ = _lazy_torch_imports()

    class SmoothSignSTE(torch.autograd.Function):
        """Exact binary sign in forward pass, progressive temperature SmoothSign STE in backward pass."""
        @staticmethod
        def forward(ctx, x: torch.Tensor, beta: float = 2.0) -> torch.Tensor:
            ctx.save_for_backward(x)
            ctx.beta = float(beta)
            return torch.where(x >= 0, torch.ones_like(x), -torch.ones_like(x))

        @staticmethod
        def backward(ctx, grad_output: torch.Tensor):
            (x,) = ctx.saved_tensors
            b = ctx.beta
            t = torch.tanh((x.float() * b).clamp(-6.0, 6.0))
            grad_scale = (1.0 - t * t).clamp(min=0.03)
            return grad_output * grad_scale.to(grad_output.dtype), None

    return SmoothSignSTE


def _make_littlebit3_qat_linear_cls():
    torch, nn, F = _lazy_torch_imports()
    SmoothSignSTE = _make_smooth_sign_ste()

    class LittleBit3QATLinear(nn.Module):
        """Trainable LittleBit-3 linear layer with AW-ITQ init, SmoothSign STE, and optional residual branch.

        Mathematically 100% compatible with SamsungLabs/LittleBit & our universal llama.cpp loader:
          W_hat = (sign(U) * (u1^T u2)) @ (sign(V) * (v1^T v2))  [+ residual branch]
        """

        def __init__(self, in_features: int, out_features: int, rank: int, residual: bool = True, has_bias: bool = False):
            super().__init__()
            self.in_features = in_features
            self.out_features = out_features
            self.rank = rank
            self.residual = residual
            self.ste_beta = 2.0

            self.U = nn.Parameter(torch.empty(out_features, rank))
            self.V = nn.Parameter(torch.empty(rank, in_features))
            self.u1 = nn.Parameter(torch.empty(1, out_features))
            self.u2 = nn.Parameter(torch.empty(1, rank))
            self.v1 = nn.Parameter(torch.empty(1, rank))
            self.v2 = nn.Parameter(torch.empty(1, in_features))

            if residual:
                self.U_R = nn.Parameter(torch.empty(out_features, rank))
                self.V_R = nn.Parameter(torch.empty(rank, in_features))
                self.u1_R = nn.Parameter(torch.empty(1, out_features))
                self.u2_R = nn.Parameter(torch.empty(1, rank))
                self.v1_R = nn.Parameter(torch.empty(1, rank))
                self.v2_R = nn.Parameter(torch.empty(1, in_features))

            if has_bias:
                self.bias = nn.Parameter(torch.zeros(out_features))
            else:
                self.register_parameter("bias", None)

        @classmethod
        @torch.no_grad()
        def from_linear(
            cls,
            linear: nn.Linear,
            rank: int,
            *,
            residual: bool = True,
            act_scale: torch.Tensor | None = None,
            out_scale: torch.Tensor | None = None,
            itq_n_iter: int = 30,
        ) -> "LittleBit3QATLinear":
            sys.path.insert(0, str(PROJECT_ROOT / "littlebit3"))
            from compressor import factorize_littlebit_layer

            W = linear.weight.data
            fac = factorize_littlebit_layer(
                W, rank, residual=residual, act_scale=act_scale, out_scale=out_scale,
                use_itq=True, itq_n_iter=itq_n_iter,
            )
            mod = cls(
                linear.in_features,
                linear.out_features,
                rank=fac["U"].shape[1],
                residual=residual,
                has_bias=(linear.bias is not None),
            ).to(device=W.device, dtype=torch.bfloat16 if W.is_cuda else torch.float32)

            # Initialize U, V from continuous rotated DAW-ITQ latents so near-zero entries flip cleanly first!
            mod.U.data.copy_(fac.get("U_lat", fac["U"]).to(mod.U.dtype))
            mod.V.data.copy_(fac.get("V_lat", fac["V"]).to(mod.U.dtype))
            for k in ("u1", "u2", "v1", "v2"):
                getattr(mod, k).data.copy_(fac[k].to(mod.U.dtype))
            if residual:
                mod.U_R.data.copy_(fac.get("U_lat_R", fac["U_R"]).to(mod.U.dtype))
                mod.V_R.data.copy_(fac.get("V_lat_R", fac["V_R"]).to(mod.U.dtype))
                for k in ("u1_R", "u2_R", "v1_R", "v2_R"):
                    getattr(mod, k).data.copy_(fac[k].to(mod.U.dtype))
            if linear.bias is not None and mod.bias is not None:
                mod.bias.data.copy_(linear.bias.data.to(mod.U.dtype))
            return mod

        def set_binary_trainable(self, enabled: bool) -> None:
            """Toggle U/V sign latents for Phase A (Scale-First alignment) vs Phase B (Flip-Anneal QAT)."""
            self.U.requires_grad_(enabled)
            self.V.requires_grad_(enabled)
            if self.residual:
                self.U_R.requires_grad_(enabled)
                self.V_R.requires_grad_(enabled)

        def _branch_forward(self, x: torch.Tensor, U: torch.Tensor, V: torch.Tensor,
                            u1: torch.Tensor, u2: torch.Tensor, v1: torch.Tensor, v2: torch.Tensor) -> torch.Tensor:
            # Efficient low-rank order: O((in + out) * rank) instead of materializing full [out, in]!
            U_b = SmoothSignSTE.apply(U, self.ste_beta)
            V_b = SmoothSignSTE.apply(V, self.ste_beta)
            h = F.linear(x * v2, V_b)                # [..., rank]
            h = h * (v1 * u2)                        # [..., rank]
            y = F.linear(h, U_b) * u1                # [..., out]
            return y

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            dtype = self.U.dtype
            x_c = x.to(dtype)
            out = self._branch_forward(x_c, self.U, self.V, self.u1, self.u2, self.v1, self.v2)
            if self.residual:
                out = out + self._branch_forward(x_c, self.U_R, self.V_R, self.u1_R, self.u2_R, self.v1_R, self.v2_R)
            if self.bias is not None:
                out = out + self.bias
            return out.to(x.dtype)

        @torch.no_grad()
        def export_packed_tensors(self, prefix: str) -> dict[str, torch.Tensor]:
            import numpy as np

            def _pack_int32_lsb(t: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
                # Exact SamsungLabs/LittleBit format (matches littlebit_gguf.q1.unpack_littlebit_signs):
                # bit=1 -> -1, bit=0 -> +1, row-major int32 words, LSB first.
                neg = (t.detach().float().cpu().numpy() < 0)
                rows, cols = neg.shape
                words = (cols + 31) // 32
                pad = words * 32 - cols
                if pad:
                    neg = np.concatenate([neg, np.zeros((rows, pad), dtype=bool)], axis=1)
                packed_u8 = np.packbits(neg, axis=1, bitorder="little")  # [rows, words*4]
                packed_i32 = np.ascontiguousarray(packed_u8).view("<i4").reshape(rows, words).copy()
                return torch.from_numpy(packed_i32), torch.tensor([rows, cols], dtype=torch.int64)

            U_p, U_s = _pack_int32_lsb(self.U)
            V_p, V_s = _pack_int32_lsb(self.V)
            out = {
                f"{prefix}.U_packed": U_p,
                f"{prefix}.U_shape": U_s,
                f"{prefix}.V_packed": V_p,
                f"{prefix}.V_shape": V_s,
                f"{prefix}.u1": self.u1.detach().float().cpu(),
                f"{prefix}.u2": self.u2.detach().float().cpu(),
                f"{prefix}.v1": self.v1.detach().float().cpu(),
                f"{prefix}.v2": self.v2.detach().float().cpu(),
            }
            if self.residual:
                UR_p, UR_s = _pack_int32_lsb(self.U_R)
                VR_p, VR_s = _pack_int32_lsb(self.V_R)
                out.update({
                    f"{prefix}.U_R_packed": UR_p,
                    f"{prefix}.U_R_shape": UR_s,
                    f"{prefix}.V_R_packed": VR_p,
                    f"{prefix}.V_R_shape": VR_s,
                    f"{prefix}.u1_R": self.u1_R.detach().float().cpu(),
                    f"{prefix}.u2_R": self.u2_R.detach().float().cpu(),
                    f"{prefix}.v1_R": self.v1_R.detach().float().cpu(),
                    f"{prefix}.v2_R": self.v2_R.detach().float().cpu(),
                })
            if self.bias is not None:
                out[f"{prefix}.bias"] = self.bias.detach().to(torch.float16).cpu()
            return out

    return LittleBit3QATLinear


def _chunked_cross_entropy(logits_row, labels, chunk: int = 128):
    """Cross-entropy over [T, V] logits without a float32 copy of the whole row.

    `logits.float()` on a 2,201-token row with a 151,936 vocab is 1.22 GiB — the
    allocation that OOMs a LoRA run at `max_seq_len` 2,560 on an 8 GB card with a
    llama-server resident. Summing the loss in token chunks needs one chunk of
    float32 logits at a time instead.
    """
    torch, _, F = _lazy_torch_imports()
    total = None
    counted = 0
    for i in range(0, logits_row.shape[0], chunk):
        sl = logits_row[i:i + chunk].float()
        lb = labels[i:i + chunk]
        part = F.cross_entropy(sl, lb, ignore_index=-100, reduction="sum")
        total = part if total is None else total + part
        counted += int((lb != -100).sum())
    if total is None or counted == 0:
        return None
    return total / counted


def _make_lora_linear_cls():
    torch, nn, F = _lazy_torch_imports()

    class LoRALinear(nn.Module):
        """Zero-dependency pure-PyTorch LoRA wrapper with clean merge_to_linear()."""

        def __init__(self, base: nn.Linear, r: int = 16, alpha: float = 32.0, dropout: float = 0.05):
            super().__init__()
            self.base = base
            for p in self.base.parameters():
                p.requires_grad_(False)
            self.r = r
            self.scale = alpha / max(r, 1)
            self.drop = nn.Dropout(dropout) if dropout > 0 else nn.Identity()
            dev = base.weight.device
            dtype = torch.bfloat16 if dev.type == "cuda" else torch.float32
            self.lora_A = nn.Parameter(torch.empty(r, base.in_features, device=dev, dtype=dtype))
            self.lora_B = nn.Parameter(torch.zeros(base.out_features, r, device=dev, dtype=dtype))
            nn.init.kaiming_uniform_(self.lora_A, a=math.sqrt(5))

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            y = self.base(x)
            delta = F.linear(F.linear(self.drop(x.to(self.lora_A.dtype)), self.lora_A), self.lora_B) * self.scale
            return y + delta.to(y.dtype)

        @torch.no_grad()
        def merge_to_linear(self) -> nn.Linear:
            delta_w = (self.lora_B.float() @ self.lora_A.float()) * self.scale
            self.base.weight.data.add_(delta_w.to(device=self.base.weight.device, dtype=self.base.weight.dtype))
            return self.base

    return LoRALinear


# ---------------------------------------------------------------------------
# 3. Tokenization & Assistant-Only Label Masking + Optional Disk-Cached Teacher KL
# ---------------------------------------------------------------------------
def _encode_dataset(tokenizer, dataset_path: Path, max_seq_len: int = 384) -> list[tuple[list[int], list[int]]]:
    """Encode ChatML JSONL into (input_ids, labels) where prompt tokens are masked (-100)."""
    pairs: list[tuple[list[int], list[int]]] = []
    lines = dataset_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    for line in lines:
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        msgs = obj.get("messages")
        if not isinstance(msgs, list) or len(msgs) < 2:
            continue
        # Separate prefix (up to last assistant turn) vs full conversation
        if msgs[-1].get("role") != "assistant":
            continue
        prefix_msgs = msgs[:-1]
        try:
            if hasattr(tokenizer, "apply_chat_template") and getattr(tokenizer, "chat_template", None):
                full_ids = tokenizer.apply_chat_template(
                    msgs, tokenize=True, add_generation_prompt=False, enable_thinking=False
                )
                prefix_ids = tokenizer.apply_chat_template(
                    prefix_msgs, tokenize=True, add_generation_prompt=True, enable_thinking=False
                )
            else:
                raise ValueError("no chat template")
        except TypeError:
            full_ids = tokenizer.apply_chat_template(msgs, tokenize=True, add_generation_prompt=False)
            prefix_ids = tokenizer.apply_chat_template(prefix_msgs, tokenize=True, add_generation_prompt=True)
        except Exception:
            prefix_txt = "\n".join(f"{m['role']}: {m['content']}" for m in prefix_msgs) + "\nassistant: "
            full_txt = prefix_txt + msgs[-1]["content"] + (tokenizer.eos_token or "")
            prefix_ids = tokenizer.encode(prefix_txt, add_special_tokens=True)
            full_ids = tokenizer.encode(full_txt, add_special_tokens=True)

        # transformers 5.x apply_chat_template can return BatchEncoding or list[int]
        if hasattr(full_ids, "input_ids"):
            full_ids = list(full_ids.input_ids)
        if hasattr(prefix_ids, "input_ids"):
            prefix_ids = list(prefix_ids.input_ids)
        if full_ids and isinstance(full_ids[0], list):
            full_ids = full_ids[0]
        if prefix_ids and isinstance(prefix_ids[0], list):
            prefix_ids = prefix_ids[0]

        full_ids = [int(t) for t in full_ids[:max_seq_len]]
        pref_len = min(len(prefix_ids), max(0, len(full_ids) - 4))
        if len(full_ids) < 8:
            continue
        labels = [-100] * pref_len + full_ids[pref_len:]
        if all(l == -100 for l in labels):
            continue
        pairs.append((full_ids, labels))
    return pairs


def _cache_teacher_topk_and_hidden(
    model,
    encoded: list[tuple[list[int], list[int]]],
    device,
    *,
    top_k: int = 32,
    sink_skip: int = 1,
    hidden_stride: int = 4,
) -> tuple[list[tuple[Any, Any, list[Any]]], list[int]]:
    """Cache top-K teacher logits AND sink-free strided hidden states on CPU RAM before LittleBit-3 init!

    Zero VRAM overlap between dense teacher and LittleBit-3 student -> fits easily in 8 GB RTX 3060 Ti!
    Skipping token 0 (`sink_skip=1`) eliminates Qwen3/Gemma-4's +7,000 attention-sink energy domination.
    """
    torch, _, _ = _lazy_torch_imports()
    cached: list[tuple[torch.Tensor, torch.Tensor, list[torch.Tensor]]] = []
    layer_indices: list[int] = []
    model.eval()
    with torch.no_grad():
        for ids, _ in encoded:
            inp = torch.tensor([ids], dtype=torch.long, device=device)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(device.type == "cuda")):
                out = model(inp, output_hidden_states=True)
            logits = out.logits[0, :-1, :]
            vals, idxs = torch.topk(logits.float(), k=min(top_k, logits.shape[-1]), dim=-1)
            hs = out.hidden_states  # tuple of [1, T, H] for emb + each block
            if not layer_indices:
                n_h = len(hs)
                layer_indices = sorted(set(list(range(1, n_h, max(1, hidden_stride))) + [n_h - 1]))
            sp = min(sink_skip, max(0, hs[-1].shape[1] - 2))
            h_snaps = [hs[li][0, sp:, :].to(torch.float16).cpu() for li in layer_indices]
            cached.append((idxs.to(torch.int32).cpu(), vals.to(torch.float16).cpu(), h_snaps))
    return cached, layer_indices


def _replace_parent_module(model, dotted_name: str, new_module) -> None:
    parts = dotted_name.split(".")
    parent = model
    for p in parts[:-1]:
        parent = getattr(parent, p)
    setattr(parent, parts[-1], new_module)


def _export_gguf_and_rea(ckpt_dir: Path, out_gguf_base: Path, quantize_heads: bool = True) -> dict[str, Any]:
    """Convert a packed LittleBit checkpoint dir to GGUF, quantize dense heads, and run REA verification."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(RUNTIME_PY) + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["LLAMA_CPP_DIR"] = str(PROJECT_ROOT / "runtime" / "llama-src")
    f16_gguf = out_gguf_base.with_name(out_gguf_base.stem + "-f16.gguf")
    r_conv = subprocess.run(
        [
            sys.executable, "-m", "littlebit_gguf.convert",
            str(ckpt_dir),
            "--outfile", str(f16_gguf),
            "--outtype", "f16",
            "--llama-cpp", str(PROJECT_ROOT / "runtime" / "llama-src"),
        ],
        env=env, capture_output=True, text=True, timeout=600,
    )
    if r_conv.returncode != 0 or not f16_gguf.is_file():
        return {"ok": False, "error": f"GGUF conversion failed: {r_conv.stderr[-800:] or r_conv.stdout[-800:]}"}

    final_gguf = f16_gguf
    if quantize_heads and LLAMA_QUANTIZE.is_file():
        q_gguf = out_gguf_base.with_name(out_gguf_base.stem + "-q4_k.gguf")
        r_q = subprocess.run(
            [str(LLAMA_QUANTIZE), "--token-embedding-type", "q4_k", "--output-tensor-type", "q6_k",
             str(f16_gguf), str(q_gguf), "Q4_K"],
            capture_output=True, text=True, timeout=600,
        )
        if r_q.returncode == 0 and q_gguf.is_file():
            final_gguf = q_gguf

    # Run REA inspect-model-artifact if available
    rea_info: dict[str, Any] = {}
    try:
        sys.path.insert(0, str(PROJECT_ROOT / "hub"))
        from runtime_mgr import rea_verify_artifact
        rea_info = rea_verify_artifact(str(final_gguf))
    except Exception as e:
        rea_info = {"ok": False, "warning": str(e)}

    return {
        "ok": True,
        "f16_gguf": str(f16_gguf),
        "final_gguf": str(final_gguf),
        "final_size_mb": round(final_gguf.stat().st_size / (1024 * 1024), 2),
        "rea": rea_info,
    }


# ---------------------------------------------------------------------------
# 4. Training Entrypoint (LittleBit-3 QAT Distillation OR Native LoRA SFT)
# ---------------------------------------------------------------------------
def run_training(
    *,
    mode: str,
    model_id: str,
    output_dir: Path,
    dataset_path: Path,
    steps: int = 40,
    eff_bit: float = 0.55,
    lr: float = 1.5e-4,
    max_seq_len: int = 384,
    grad_accum: int = 4,
    use_teacher_kl: bool = True,
    kl_weight: float = 0.5,
    kl_temp: float = 2.0,
    mse_weight: float = 8.0,
    sink_skip: int = 1,
    scale_warmup_frac: float = 0.30,
    skeleton_hybrid: bool = False,
    lora_rank: int = 16,
    itq_n_iter: int = 25,
    mixed_rank: bool = True,
    export_gguf: bool = True,
    job_file: Path | None = None,
) -> dict[str, Any]:
    torch, nn, F = _lazy_torch_imports()
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from safetensors.torch import save_file
    sys.path.insert(0, str(PROJECT_ROOT / "littlebit3"))
    from compressor import allocate_mixed_ranks, collect_activation_salience, compute_eff_bits, estimate_split_dim

    t_start = time.time()
    output_dir.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    def _report(status: str, **extra: Any) -> None:
        if job_file is None:
            return
        payload = {
            "status": status,
            "mode": mode,
            "model_id": model_id,
            "output_dir": str(output_dir),
            "pid": os.getpid(),
            "updated_at": int(time.time()),
            "elapsed_s": round(time.time() - t_start, 2),
            "vram_allocated_mb": round(torch.cuda.memory_allocated() / (1024 * 1024), 1) if torch.cuda.is_available() else 0.0,
            "vram_peak_mb": round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1) if torch.cuda.is_available() else 0.0,
            **extra,
        }
        _write_json_atomic(job_file, payload)

    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()

    _report("loading_tokenizer")
    tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True)
    if tokenizer.pad_token is None and tokenizer.eos_token is not None:
        tokenizer.pad_token = tokenizer.eos_token

    if not dataset_path.is_file():
        build_hermes_dataset(dataset_path)
    encoded = _encode_dataset(tokenizer, dataset_path, max_seq_len=max_seq_len)
    if not encoded:
        res = {"ok": False, "error": f"No valid chat training examples encoded from {dataset_path}"}
        _report("failed", error=res["error"])
        return res

    _report("loading_base_model", num_examples=len(encoded))
    load_dtype = torch.bfloat16 if device.type == "cuda" else torch.float32
    model = AutoModelForCausalLM.from_pretrained(model_id, dtype=load_dtype, trust_remote_code=True)
    model.config.use_cache = False
    model.to(device)

    # Phase 1: Disk/RAM Top-K Teacher Logits + Sink-Free Hidden States + Dual-Side DAW-ITQ Salience!
    teacher_cache: list[tuple[Any, Any, list[Any]]] | None = None
    hidden_layer_indices: list[int] = []
    act_salience: dict[str, torch.Tensor] = {}
    out_salience: dict[str, torch.Tensor] = {}
    qat_modules: dict[str, Any] = {}
    layer_ranks: dict[str, int] = {}

    if mode == "littlebit3_qat":
        if use_teacher_kl or mse_weight > 0:
            _report("caching_teacher_logits_and_hidden", num_examples=len(encoded))
            teacher_subset = encoded[:min(len(encoded), 64)]
            teacher_cache, hidden_layer_indices = _cache_teacher_topk_and_hidden(
                model, teacher_subset, device, top_k=32, sink_skip=sink_skip, hidden_stride=4
            )
            encoded = teacher_subset

        _report("collecting_daw_itq_salience")
        calib_texts = [tokenizer.decode(ids, skip_special_tokens=True) for ids, _ in encoded[:16]]
        act_salience, out_salience = collect_activation_salience(
            model, tokenizer, calib_texts, device=device, max_len=min(max_seq_len, 256),
            return_output_salience=True,
        )

        # Freeze base weights first, then keep RMSNorm/LayerNorm & biases trainable (proven crucial by mgiachetti!)
        for pname, p in model.named_parameters():
            if "norm" in pname.lower() or pname.endswith(".bias"):
                p.requires_grad_(True)
            else:
                p.requires_grad_(False)

        n_layers = getattr(model.config, "num_hidden_layers", 28)
        target_linears: dict[str, nn.Linear] = {}
        dense_skeleton_layers: list[str] = []
        for name, mod in model.named_modules():
            if isinstance(mod, nn.Linear) and "lm_head" not in name and "embed" not in name:
                if skeleton_hybrid:
                    # NOVEL Skeleton-Protected Sub-1-Bit:
                    # Keep ALL attention (q/k/v/o) + blocks 0..1 + last 2 blocks dense Q4_K,
                    # and crush middle FFNs (gate/up/down, ~65% of params) to sub-1-bit DAW-ITQ!
                    is_attn = any(k in name for k in ("q_proj", "k_proj", "v_proj", "o_proj"))
                    m_blk = re.search(r"layers\.(\d+)\.", name)
                    blk_idx = int(m_blk.group(1)) if m_blk else -1
                    is_end = (blk_idx >= 0) and (blk_idx < 2 or blk_idx >= n_layers - 2)
                    if is_attn or is_end:
                        dense_skeleton_layers.append(name)
                        continue
                target_linears[name] = mod

        shapes = {n: (m.in_features, m.out_features) for n, m in target_linears.items()}
        if mixed_rank:
            ranks = allocate_mixed_ranks(shapes, eff_bit, residual=True, n_layers=n_layers, protect_dense_ends=False)
        else:
            ranks = {n: estimate_split_dim(a, b, eff_bit, residual=True) for n, (a, b) in shapes.items()}

        _report(
            "initializing_littlebit3_daw_itq",
            total_layers=len(target_linears),
            dense_skeleton_layers=len(dense_skeleton_layers),
        )
        LB3QAT = _make_littlebit3_qat_linear_cls()
        for idx, (name, lin) in enumerate(target_linears.items()):
            r = int(ranks[name] or 8)
            qat_mod = LB3QAT.from_linear(
                lin, r, residual=True,
                act_scale=act_salience.get(name),
                out_scale=out_salience.get(name),
                itq_n_iter=itq_n_iter,
            )
            _replace_parent_module(model, name, qat_mod)
            qat_modules[name] = qat_mod
            layer_ranks[name] = qat_mod.rank
            if (idx + 1) % 24 == 0:
                _report("initializing_littlebit3_daw_itq", done_layers=idx + 1, total_layers=len(target_linears))

        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    elif mode == "lora_sft":
        _report("attaching_lora", lora_rank=lora_rank)
        for p in model.parameters():
            p.requires_grad_(False)
        LoRALinear = _make_lora_linear_cls()
        lora_targets = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
        lora_modules: dict[str, Any] = {}
        for name, mod in list(model.named_modules()):
            if isinstance(mod, nn.Linear) and any(name.endswith(t) for t in lora_targets):
                lm = LoRALinear(mod, r=lora_rank, alpha=float(lora_rank * 2))
                _replace_parent_module(model, name, lm)
                lora_modules[name] = lm
    else:
        return {"ok": False, "error": f"Unknown mode: {mode} (use littlebit3_qat or lora_sft)"}

    # Enable gradient checkpointing for rock-solid 8 GB RTX 3060 Ti VRAM headroom
    if hasattr(model, "gradient_checkpointing_enable"):
        try:
            model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        except TypeError:
            model.gradient_checkpointing_enable()
        if hasattr(model, "enable_input_require_grads"):
            model.enable_input_require_grads()

    # Separate scale/norm parameters (fast alignment) vs binary latent U/V parameters (careful flip annealing!)
    scale_params = []
    latent_params = []
    for pname, p in model.named_parameters():
        if not p.requires_grad:
            continue
        leaf = pname.split(".")[-1]
        if mode == "littlebit3_qat" and leaf in ("U", "V", "U_R", "V_R"):
            latent_params.append(p)
        else:
            scale_params.append(p)

    trainable_params = scale_params + latent_params
    n_trainable = sum(p.numel() for p in trainable_params)
    param_groups = []
    if scale_params:
        param_groups.append({"params": scale_params, "lr": lr * (6.0 if mode == "littlebit3_qat" else 1.0), "weight_decay": 0.0})
    if latent_params:
        param_groups.append({"params": latent_params, "lr": lr, "weight_decay": 0.01})
    optimizer = torch.optim.AdamW(param_groups, betas=(0.9, 0.95))

    scale_warmup_steps = int(round(steps * scale_warmup_frac)) if (mode == "littlebit3_qat" and scale_warmup_frac > 0) else 0

    def _lr_mult(step_i: int) -> float:
        warmup = max(2, steps // 10)
        if step_i < warmup:
            return float(step_i + 1) / float(warmup)
        prog = float(step_i - warmup) / max(1.0, float(steps - warmup))
        return 0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, _lr_mult)

    # Phase 2: NOVEL 2-Phase Scale-First -> Flip-Anneal QAT with Sink-Free Multi-Layer Normalized Hidden MSE + Top-K KL!
    model.train()
    loss_history: list[dict[str, float]] = []
    tokens_processed = 0
    t_train0 = time.time()
    n_ex = len(encoded)
    need_hidden = (mode == "littlebit3_qat" and teacher_cache is not None and mse_weight > 0 and bool(hidden_layer_indices))

    _report("training", step=0, total_steps=steps, trainable_params=n_trainable, scale_warmup_steps=scale_warmup_steps)

    for step in range(1, steps + 1):
        # NOVEL Scale-First -> Flip-Anneal transition
        if mode == "littlebit3_qat":
            in_scale_phase = step <= scale_warmup_steps
            phase_name = "scale_align" if in_scale_phase else "flip_anneal"
            prog_b = max(0.0, float(step - scale_warmup_steps) / max(1.0, float(steps - scale_warmup_steps)))
            beta = 1.5 + 10.5 * prog_b  # SmoothSign sharpness anneals 1.5 -> 12.0
            for qmod in qat_modules.values():
                qmod.set_binary_trainable(not in_scale_phase)
                qmod.ste_beta = beta
        else:
            phase_name = "lora_sft"

        optimizer.zero_grad(set_to_none=True)
        step_loss = 0.0
        step_ce = 0.0
        step_kl = 0.0
        step_mse = 0.0

        for acc in range(grad_accum):
            ex_idx = ((step - 1) * grad_accum + acc) % n_ex
            ids, labels = encoded[ex_idx]
            inp = torch.tensor([ids], dtype=torch.long, device=device)
            lbl = torch.tensor([labels], dtype=torch.long, device=device)
            tokens_processed += len(ids)

            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=(device.type == "cuda")):
                out = model(inp, output_hidden_states=need_hidden)
                logits = out.logits  # [1, T, V]

            # Shift for next-token prediction + skip attention sink tokens (`sink_skip`)
            start_pos = min(sink_skip, max(0, logits.shape[1] - 3))
            shift_labels = lbl[0, start_pos + 1:]
            if teacher_cache is None and not use_teacher_kl:
                # No teacher gather needs the full logits row: chunk the loss so an
                # 8 GB card can hold a 2,560-token example (see _chunked_cross_entropy).
                ce_loss = _chunked_cross_entropy(logits[0, start_pos:-1, :], shift_labels)
                if ce_loss is None:
                    ce_loss = _chunked_cross_entropy(logits[0, start_pos:-1, :],
                                                      inp[0, start_pos + 1:])
                shift_logits = None
            else:
                shift_logits = logits[0, start_pos:-1, :].float()
                if (shift_labels != -100).any():
                    ce_loss = F.cross_entropy(shift_logits, shift_labels, ignore_index=-100)
                else:
                    ce_loss = F.cross_entropy(shift_logits, inp[0, start_pos + 1:])

            kl_loss = torch.zeros((), device=device, dtype=torch.float32)
            mse_loss = torch.zeros((), device=device, dtype=torch.float32)
            if teacher_cache is not None:
                t_idxs, t_vals, t_hsnaps = teacher_cache[ex_idx]
                if use_teacher_kl and kl_weight > 0:
                    t_idxs_d = t_idxs[start_pos:].to(device=device, dtype=torch.long)
                    t_vals_d = t_vals[start_pos:].to(device=device, dtype=torch.float32)
                    s_top = torch.gather(shift_logits, dim=-1, index=t_idxs_d)
                    p_teacher = F.softmax(t_vals_d / kl_temp, dim=-1)
                    log_p_student = F.log_softmax(s_top / kl_temp, dim=-1)
                    kl_loss = F.kl_div(log_p_student, p_teacher, reduction="batchmean") * (kl_temp * kl_temp)

                if need_hidden:
                    sp = min(sink_skip, max(0, out.hidden_states[-1].shape[1] - 2))
                    layer_mses = []
                    for li, t_h in zip(hidden_layer_indices, t_hsnaps):
                        s_h = out.hidden_states[li][0, sp:, :].float()
                        t_hd = t_h.to(device=device, dtype=torch.float32)
                        # Per-layer energy-normalized MSE excluding token 0 (attention sink)!
                        denom = t_hd.pow(2).mean().clamp(min=1e-5)
                        layer_mses.append(F.mse_loss(s_h, t_hd) / denom)
                    if layer_mses:
                        mse_loss = torch.stack(layer_mses).mean()

            total = ce_loss
            if teacher_cache is not None and use_teacher_kl and kl_weight > 0:
                total = total + kl_weight * kl_loss
            if need_hidden:
                total = total + mse_weight * mse_loss

            loss = total / grad_accum
            loss.backward()
            step_loss += loss.item()
            step_ce += ce_loss.item() / grad_accum
            step_kl += kl_loss.item() / grad_accum
            step_mse += mse_loss.item() / grad_accum

        active_params = [p for p in trainable_params if p.requires_grad and p.grad is not None]
        if active_params:
            torch.nn.utils.clip_grad_norm_(active_params, 1.0)
        optimizer.step()
        scheduler.step()

        ppl = math.exp(min(step_ce, 20.0))
        rec = {
            "step": step,
            "phase": phase_name,
            "loss": round(step_loss, 4),
            "ce_loss": round(step_ce, 4),
            "kl_loss": round(step_kl, 4),
            "hid_mse": round(step_mse, 4),
            "ce_ppl": round(ppl, 2),
            "lr": round(scheduler.get_last_lr()[0], 7),
        }
        loss_history.append(rec)
        if step == 1 or step % max(1, steps // 10) == 0 or step == steps:
            dt = max(time.time() - t_train0, 1e-6)
            _report(
                "training",
                step=step,
                total_steps=steps,
                trainable_params=n_trainable,
                latest=rec,
                start_loss=loss_history[0]["loss"],
                tokens_per_sec=round(tokens_processed / dt, 1),
            )

    train_elapsed = round(time.time() - t_train0, 2)
    peak_vram_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1) if torch.cuda.is_available() else 0.0

    # Phase 3: Save & Auto-Export to GGUF + REA
    export_res: dict[str, Any] = {}
    if mode == "littlebit3_qat":
        _report("exporting_littlebit3_checkpoint")
        ckpt_dir = output_dir / "littlebit_ckpt"
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        model.config.save_pretrained(ckpt_dir)
        tokenizer.save_pretrained(ckpt_dir)

        packed_state: dict[str, torch.Tensor] = {}
        # Export dense non-factorized tensors (embed_tokens, norms, lm_head)
        for name, param in model.named_parameters():
            if any(name.startswith(q + ".") for q in qat_modules):
                continue
            packed_state[name] = param.detach().to(torch.float16).cpu()
        # Export packed binary LittleBit-3 factors
        total_w_params = 0
        total_w_bits = 0.0
        for name, qmod in qat_modules.items():
            packed_state.update(qmod.export_packed_tensors(name))
            a, b = qmod.in_features, qmod.out_features
            total_w_params += a * b
            total_w_bits += a * b * compute_eff_bits(a, b, qmod.rank, residual=True)

        avg_bpw = total_w_bits / max(total_w_params, 1)
        save_file(packed_state, str(ckpt_dir / "model.safetensors"))
        lb_cfg = {
            "format": "littlebit3-qat-aw-itq",
            "source_model": model_id,
            "target_eff_bit": eff_bit,
            "actual_avg_bpw": round(avg_bpw, 4),
            "use_itq": True,
            "use_aw_itq": True,
            "residual": True,
            "mixed_rank": mixed_rank,
            "qat_steps": steps,
            "layer_ranks": layer_ranks,
        }
        (ckpt_dir / "littlebit_config.json").write_text(json.dumps(lb_cfg, indent=2), encoding="utf-8")

        # Free GPU before GGUF conversion
        del model, optimizer, scheduler, teacher_cache
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        if export_gguf:
            _report("converting_to_gguf_and_rea")
            slug = output_dir.name
            export_res = _export_gguf_and_rea(ckpt_dir, output_dir / f"{slug}.gguf", quantize_heads=True)

    elif mode == "lora_sft":
        _report("exporting_peft_lora_and_merging")
        # 1. Save unmerged PEFT LoRA adapter BEFORE merging so Option B (Shared-Base Multi-LoRA Pool) works with zero extra training!
        adapter_dir = output_dir / "lora_adapter"
        adapter_dir.mkdir(parents=True, exist_ok=True)
        peft_state: dict[str, torch.Tensor] = {}
        target_leafs: set[str] = set()
        alpha_val = float(lora_rank * 2)
        for name, lmod in lora_modules.items():
            alpha_val = float(round(lmod.scale * lmod.r, 4))
            target_leafs.add(name.split(".")[-1])
            peft_state[f"base_model.model.{name}.lora_A.weight"] = lmod.lora_A.detach().to(torch.float16).cpu().contiguous()
            peft_state[f"base_model.model.{name}.lora_B.weight"] = lmod.lora_B.detach().to(torch.float16).cpu().contiguous()
        save_file(peft_state, str(adapter_dir / "adapter_model.safetensors"))
        (adapter_dir / "adapter_config.json").write_text(json.dumps({
            "peft_type": "LORA",
            "auto_mapping": None,
            "base_model_name_or_path": model_id,
            "bias": "none",
            "fan_in_fan_out": False,
            "inference_mode": True,
            "lora_alpha": alpha_val,
            "lora_dropout": 0.0,
            "r": int(lora_rank),
            "target_modules": sorted(target_leafs),
            "task_type": "CAUSAL_LM",
        }, indent=2), encoding="utf-8")

        # 2. Merge LoRA weights into base model for standalone Q4_K_M GGUF (Option A)
        for name, lmod in lora_modules.items():
            merged_lin = lmod.merge_to_linear()
            _replace_parent_module(model, name, merged_lin)
        merged_dir = output_dir / "merged_hf"
        merged_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(merged_dir, safe_serialization=True)
        tokenizer.save_pretrained(merged_dir)
        export_res = {"ok": True, "merged_hf_dir": str(merged_dir), "lora_adapter_dir": str(adapter_dir)}

        # Export BOTH standalone Q4_K_M GGUF (Option A) AND tiny LoRA sidecar GGUF (Option B)!
        if export_gguf:
            _report("converting_merged_lora_to_q4km_and_lora_gguf")
            del model, optimizer, scheduler
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            conv_script = PROJECT_ROOT / "runtime" / "llama-src" / "convert_hf_to_gguf.py"
            lora_conv_script = PROJECT_ROOT / "runtime" / "llama-src" / "convert_lora_to_gguf.py"
            slug = output_dir.name
            f16_gguf = output_dir / f"{slug}-f16.gguf"
            q4_gguf = output_dir / f"{slug}-q4_k_m.gguf"
            lora_gguf = output_dir / f"{slug}-lora.gguf"

            if lora_conv_script.is_file():
                r_l = subprocess.run(
                    [sys.executable, str(lora_conv_script), "--base", str(merged_dir), "--outtype", "f16", "--outfile", str(lora_gguf), str(adapter_dir)],
                    capture_output=True, text=True, timeout=300,
                )
                if r_l.returncode == 0 and lora_gguf.is_file():
                    export_res["lora_gguf"] = str(lora_gguf)
                    export_res["lora_size_mb"] = round(lora_gguf.stat().st_size / (1024 * 1024), 2)
                else:
                    export_res["lora_gguf_error"] = (r_l.stderr or r_l.stdout)[-500:]

            if conv_script.is_file():
                r_c = subprocess.run(
                    [sys.executable, str(conv_script), str(merged_dir), "--outfile", str(f16_gguf), "--outtype", "f16"],
                    capture_output=True, text=True, timeout=600,
                )
                if r_c.returncode == 0 and f16_gguf.is_file():
                    final_gguf = f16_gguf
                    if LLAMA_QUANTIZE.is_file():
                        r_q = subprocess.run(
                            [str(LLAMA_QUANTIZE), str(f16_gguf), str(q4_gguf), "Q4_K_M"],
                            capture_output=True, text=True, timeout=600,
                        )
                        if r_q.returncode == 0 and q4_gguf.is_file():
                            final_gguf = q4_gguf
                    export_res["final_gguf"] = str(final_gguf)
                    export_res["final_size_mb"] = round(final_gguf.stat().st_size / (1024 * 1024), 2)
                else:
                    export_res["gguf_export_error"] = r_c.stderr[-800:] or r_c.stdout[-800:]

    report = {
        "ok": True,
        "mode": mode,
        "model_id": model_id,
        "dataset_path": str(dataset_path),
        "examples_used": n_ex,
        "steps": steps,
        "trainable_params": n_trainable,
        "start_loss": loss_history[0]["loss"],
        "end_loss": loss_history[-1]["loss"],
        "loss_drop_pct": round((1.0 - loss_history[-1]["loss"] / max(loss_history[0]["loss"], 1e-8)) * 100.0, 2),
        "start_ce_ppl": loss_history[0]["ce_ppl"],
        "end_ce_ppl": loss_history[-1]["ce_ppl"],
        "train_elapsed_s": train_elapsed,
        "tokens_per_sec": round(tokens_processed / max(train_elapsed, 1e-6), 1),
        "peak_vram_mb": peak_vram_mb,
        "loss_history": loss_history,
        "export": export_res,
    }
    _write_json_atomic(output_dir / "training_report.json", report)
    _report("completed", report=report)
    return report


# ---------------------------------------------------------------------------
# 5. Background Job Launcher & Status Inspector (never hangs Hermes turns)
# ---------------------------------------------------------------------------
def start_background_job(args_list: list[str], job_name: str) -> dict[str, Any]:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    ts = int(time.time())
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", job_name)[:48]
    job_id = f"{safe_name}_{ts}"
    job_file = JOBS_DIR / f"{job_id}.json"
    log_file = JOBS_DIR / f"{job_id}.log"

    py = os.environ.get("LITTLEBIT_TRAIN_PYTHON") or str(PROJECT_ROOT / ".venv" / "bin" / "python")
    if not Path(py).is_file():
        py = sys.executable

    cmd = [py, str(Path(__file__).resolve()), *args_list, "--job-file", str(job_file)]
    _write_json_atomic(job_file, {"status": "starting", "job_id": job_id, "cmd": cmd, "log_file": str(log_file)})
    with open(log_file, "ab") as fh:
        proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
    _write_json_atomic(job_file, {"status": "launched", "job_id": job_id, "pid": proc.pid, "log_file": str(log_file)})
    return {"ok": True, "job_id": job_id, "pid": proc.pid, "job_file": str(job_file), "log_file": str(log_file)}


def list_jobs() -> dict[str, Any]:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    jobs = []
    for p in sorted(JOBS_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:15]:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        pid = data.get("pid")
        alive = False
        if isinstance(pid, int) and pid > 0:
            try:
                os.kill(pid, 0)
                alive = True
            except OSError:
                alive = False
        data["job_id"] = p.stem
        data["alive"] = alive
        jobs.append(data)
    return {"ok": True, "jobs": jobs}


def stop_job(job_id: str) -> dict[str, Any]:
    p = JOBS_DIR / f"{job_id}.json"
    if not p.is_file():
        return {"ok": False, "error": f"Job not found: {job_id}"}
    data = json.loads(p.read_text(encoding="utf-8"))
    pid = data.get("pid")
    if isinstance(pid, int) and pid > 0:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    data["status"] = "stopped"
    _write_json_atomic(p, data)
    return {"ok": True, "job_id": job_id, "stopped_pid": pid}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description="LittleBit-3 Hermes Smart Trainer")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ds = sub.add_parser("build-dataset")
    p_ds.add_argument("--out", default=str(DATASETS_DIR / "hermes_train.jsonl"))
    p_ds.add_argument("--db", default=str(DEFAULT_DB))
    p_ds.add_argument("--max-conversations", type=int, default=300)

    p_fb = sub.add_parser("log-feedback")
    p_fb.add_argument("--prompt", required=True)
    p_fb.add_argument("--better", required=True)
    p_fb.add_argument("--bad", default="")
    p_fb.add_argument("--tag", default="general")

    p_tg = sub.add_parser("teacher-gen")
    p_tg.add_argument("--topics", nargs="+", required=True)
    p_tg.add_argument("--base-url", required=True)
    p_tg.add_argument("--model", required=True)
    p_tg.add_argument("--api-key", default=os.environ.get("OPENROUTER_API_KEY") or "local")
    p_tg.add_argument("--per-topic", type=int, default=3)

    p_tr = sub.add_parser("train")
    p_tr.add_argument("--mode", choices=["littlebit3_qat", "lora_sft"], default="littlebit3_qat")
    p_tr.add_argument("--model-id", required=True)
    p_tr.add_argument("--output-dir", required=True)
    p_tr.add_argument("--dataset", default=str(DATASETS_DIR / "hermes_train.jsonl"))
    p_tr.add_argument("--steps", type=int, default=40)
    p_tr.add_argument("--eff-bit", type=float, default=0.55)
    p_tr.add_argument("--lr", type=float, default=1.5e-4)
    p_tr.add_argument("--max-seq-len", type=int, default=384)
    p_tr.add_argument("--grad-accum", type=int, default=4)
    p_tr.add_argument("--no-teacher-kl", action="store_true")
    p_tr.add_argument("--kl-weight", type=float, default=0.5)
    p_tr.add_argument("--mse-weight", type=float, default=8.0)
    p_tr.add_argument("--scale-warmup-frac", type=float, default=0.30)
    p_tr.add_argument("--skeleton-hybrid", action="store_true")
    p_tr.add_argument("--lora-rank", type=int, default=16)
    p_tr.add_argument("--itq-iters", type=int, default=25)
    p_tr.add_argument("--uniform-rank", action="store_true")
    p_tr.add_argument("--no-export-gguf", action="store_true")
    p_tr.add_argument("--job-file", default="")

    sub.add_parser("status")
    p_st = sub.add_parser("stop")
    p_st.add_argument("job_id")

    args = ap.parse_args()
    if args.cmd == "build-dataset":
        print(json.dumps(build_hermes_dataset(Path(args.out), db_path=Path(args.db), max_conversations=args.max_conversations), indent=2))
    elif args.cmd == "log-feedback":
        print(json.dumps(log_feedback_example(args.prompt, args.better, args.bad, args.tag), indent=2))
    elif args.cmd == "teacher-gen":
        print(json.dumps(generate_teacher_data(args.topics, base_url=args.base_url, model=args.model, api_key=args.api_key, examples_per_topic=args.per_topic), indent=2))
    elif args.cmd == "train":
        res = run_training(
            mode=args.mode,
            model_id=args.model_id,
            output_dir=Path(args.output_dir),
            dataset_path=Path(args.dataset),
            steps=args.steps,
            eff_bit=args.eff_bit,
            lr=args.lr,
            max_seq_len=args.max_seq_len,
            grad_accum=args.grad_accum,
            use_teacher_kl=not args.no_teacher_kl,
            kl_weight=args.kl_weight,
            mse_weight=args.mse_weight,
            scale_warmup_frac=args.scale_warmup_frac,
            skeleton_hybrid=args.skeleton_hybrid,
            lora_rank=args.lora_rank,
            itq_n_iter=args.itq_iters,
            mixed_rank=not args.uniform_rank,
            export_gguf=not args.no_export_gguf,
            job_file=Path(args.job_file) if args.job_file else None,
        )
        print(json.dumps(res, indent=2))
    elif args.cmd == "status":
        print(json.dumps(list_jobs(), indent=2))
    elif args.cmd == "stop":
        print(json.dumps(stop_job(args.job_id), indent=2))


if __name__ == "__main__":
    main()
