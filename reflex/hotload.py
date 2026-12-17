#!/usr/bin/env python3
"""Hot-Load & Automatic Cloud-Teacher Capture Engine ("Build It Once, Make It a Skill, Do It Forever for Free").

1. Retroactively discovers ALL existing Hermes skills (`~/.agents/skills/*/SKILL.md` + active profile skills)
   and matches them against historical cloud-model solutions in `$HERMES_HOME/state.db`
   (default: the single profile under `~/.hermes/profiles`, else `~/.hermes`).
2. Watches for ANY newly created or updated SKILL.md (by mtime/sha256) and hot-loads it straight into
   the CompetenceLedger — starting strictly in 'learning' (ABSTAIN) until enough examples are collected
   and trained + verified above threshold!
3. Captures high-signal cloud-model turns passively from the Hermes `post_llm_call` plugin hook into
   `littlebit3/datasets/cloud_captures.jsonl` (strictly secret-scrubbed, visible text/tool calls only).
4. Once a skill hits `min_examples_required`, triggers incremental LittleBit-3.5 GPU training + auto-GGUF
   export + zero-downtime hot-reload onto `:11435`!
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from .competence import CompetenceLedger, SkillRecord, DATASETS_DIR, PROJECT_ROOT

SHARED_SKILLS_DIR = Path.home() / ".agents" / "skills"


def default_hermes_profile_home() -> Path:
    """Profile directory to read when $HERMES_HOME is unset.

    One profile under ~/.hermes/profiles is unambiguous and is used; zero or
    several fall back to ~/.hermes itself, where the paths simply do not exist
    and every caller degrades to "nothing to import". The old default named one
    developer's profile, so a clean install looked inside a directory that only
    exists on that machine.
    """
    root = Path.home() / ".hermes"
    try:
        found = sorted(p for p in (root / "profiles").iterdir() if p.is_dir())
    except OSError:
        found = []
    return found[0] if len(found) == 1 else root


HERMES_HOME = Path(os.environ.get("HERMES_HOME") or default_hermes_profile_home())
PROFILE_SKILLS_DIR = HERMES_HOME / "skills"
STATE_DB = HERMES_HOME / "state.db"
HOTLOAD_STATE_FILE = PROJECT_ROOT / "reflex" / "hotload_state.json"
CLOUD_CAPTURES_FILE = DATASETS_DIR / "cloud_captures.jsonl"
HOTLOAD_SKILLS_FILE = DATASETS_DIR / "hotload_skills.jsonl"

SECRET_PATTERNS = (
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"ghp_[A-Za-z0-9]{20,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"hf_[A-Za-z0-9]{20,}"), "[REDACTED_HF_TOKEN]"),
    (re.compile(r"AIza[A-Za-z0-9_-]{25,}"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._-]{16,}"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*['\"]?[^\s'\",;]{8,}['\"]?"), r"\1=[REDACTED]"),
)


def scrub_text(text: str) -> str:
    out = text or ""
    for pat, repl in SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out.strip()


def _parse_skill_frontmatter(skill_md: Path) -> dict[str, str]:
    """Parse name, description, and body snippet from a SKILL.md file."""
    txt = skill_md.read_text(encoding="utf-8", errors="ignore")
    name = skill_md.parent.name
    desc = ""
    if txt.startswith("---"):
        parts = txt.split("---", 2)
        if len(parts) >= 3:
            fm = parts[1]
            m_n = re.search(r"^name:\s*(.+)$", fm, re.M)
            m_d = re.search(r"^description:\s*(.+)$", fm, re.M)
            if m_n:
                name = m_n.group(1).strip().strip("'\"")
            if m_d:
                desc = m_d.group(1).strip().strip("'\"")
    if not desc:
        for line in txt.splitlines():
            s = line.strip().lstrip("#").strip()
            if s and not s.startswith("---"):
                desc = s[:180]
                break
    return {"name": name, "description": desc, "body": txt[:2000]}


def _extract_triggers(name: str, desc: str = "") -> list[str]:
    """Triggers come from the skill's own name, never from description prose.

    Harvesting the description put "write", "all", "help", "resources", "kinds"
    on the trigger list of every hot-loaded skill. Any one of those appearing in
    a prompt scored a phrase hit (0.45) and cleared the 0.22 match threshold —
    which is how "Write a Python script that scrapes example.com" was reported
    as skill internal-comms. The description still contributes to match_skill's
    token overlap; it just no longer mints trigger phrases.
    """
    phrases = {
        name.replace("-", " ").replace("_", " ").strip(),
        name.strip(),
    }
    return [p for p in sorted(phrases) if p]


def _load_hotload_state() -> dict[str, Any]:
    if HOTLOAD_STATE_FILE.is_file():
        try:
            return json.loads(HOTLOAD_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"skill_hashes": {}, "last_sync_at": 0, "cloud_captures_total": 0}


def _save_hotload_state(st: dict[str, Any]) -> None:
    HOTLOAD_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = HOTLOAD_STATE_FILE.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(st, indent=2), encoding="utf-8")
    tmp.replace(HOTLOAD_STATE_FILE)


def sync_existing_skills_and_history(
    *,
    ledger: CompetenceLedger | None = None,
    skill_dirs: list[Path] | None = None,
    db_path: Path | None = None,
    max_history_pairs: int = 250,
) -> dict[str, Any]:
    """Scan all existing Hermes skills + past cloud sessions and hot-load them into muscle-memory queues.

    Skills start in 'learning' / 'untrained' state (strictly ABSTAINING) until trained & eval-verified!
    """
    led = ledger or CompetenceLedger()
    st = _load_hotload_state()
    hashes: dict[str, str] = st.get("skill_hashes") or {}

    dirs = skill_dirs or [SHARED_SKILLS_DIR, PROFILE_SKILLS_DIR]
    discovered = 0
    new_or_updated: list[str] = []
    skill_examples: list[dict[str, Any]] = []

    for root in dirs:
        if not root.is_dir():
            continue
        for smd in sorted(root.rglob("SKILL.md")):
            # Skip hidden evolution dirs
            if any(part.startswith(".") for part in smd.relative_to(root).parts):
                continue
            discovered += 1
            raw_bytes = smd.read_bytes()
            digest = hashlib.sha256(raw_bytes).hexdigest()[:16]
            meta = _parse_skill_frontmatter(smd)
            sid = re.sub(r"[^a-z0-9_-]+", "-", meta["name"].lower()).strip("-") or smd.parent.name
            triggers = _extract_triggers(sid, meta["description"])

            existing = led.skills.get(sid)
            if existing is None:
                led.upsert_skill(SkillRecord(
                    skill_id=sid,
                    title=meta["name"],
                    domain="hermes-skill",
                    description=meta["description"] or f"Auto-discovered Hermes skill from {smd.parent.name}",
                    triggers=triggers,
                    allowed_tools=[],
                    read_only=True,
                    examples_collected=1,  # SKILL.md procedural spec itself is seed example #1
                ))
                new_or_updated.append(sid)
            elif hashes.get(str(smd)) != digest:
                existing.description = meta["description"] or existing.description
                existing.triggers = triggers
                led.upsert_skill(existing)
                new_or_updated.append(sid)

            hashes[str(smd)] = digest

            # Convert SKILL.md procedural rule into a clean seed demonstration for distillation
            if meta["description"]:
                skill_examples.append({
                    "source": f"hotload_skill:{sid}",
                    "skill_id": sid,
                    "messages": [
                        {"role": "system", "content": f"You are executing the local Hermes skill '{meta['name']}'. Follow its exact workflow or ABSTAIN if untrained."},
                        {"role": "user", "content": f"When and how should I use the '{meta['name']}' skill?"},
                        {"role": "assistant", "content": scrub_text(f"{meta['description']}\n\nKey workflow:\n{meta['body'][:900]}")},
                    ],
                })

    # Retroactively match past visible cloud-model solutions in Hermes state.db to registered skills
    matched_history = 0
    db = db_path or STATE_DB
    if db.is_file() and led.skills:
        try:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            rows = conn.execute(
                """
                SELECT session_id, role, content, tool_calls
                FROM messages
                WHERE active = 1 AND _compressed_summary = 0 AND role IN ('user', 'assistant')
                ORDER BY session_id, id ASC
                """
            ).fetchall()
            conn.close()

            by_sess: dict[str, list[tuple[str, str, str | None]]] = {}
            for sess_id, role, content, tc in rows:
                by_sess.setdefault(sess_id, []).append((role, content or "", tc))

            skill_hits: dict[str, int] = {}
            for turns in by_sess.values():
                if matched_history >= max_history_pairs:
                    break
                i = 0
                while i < len(turns) - 1 and matched_history < max_history_pairs:
                    r0, u_txt, _ = turns[i]
                    r1, a_txt, a_tc = turns[i + 1]
                    if r0 != "user" or r1 != "assistant":
                        i += 1
                        continue
                    u_c = scrub_text(u_txt)
                    a_c = scrub_text(a_txt)
                    if (
                        len(u_c) < 8 or len(a_c) < 16
                        or u_c.startswith("[IMPORTANT:")
                        or u_c.startswith("[CONTEXT COMPACTION")
                        or "[PRIOR CONTEXT" in a_c
                    ):
                        i += 2
                        continue
                    rec, score = led.match_skill(u_c)
                    if rec is not None and score >= 0.30:
                        skill_hits[rec.skill_id] = skill_hits.get(rec.skill_id, 0) + 1
                        skill_examples.append({
                            "source": f"history:{rec.skill_id}",
                            "skill_id": rec.skill_id,
                            "messages": [
                                {"role": "system", "content": f"You are executing the local Hermes skill '{rec.title}' ({rec.domain})."},
                                {"role": "user", "content": u_c[:1800]},
                                {"role": "assistant", "content": a_c[:1800]},
                            ],
                        })
                        matched_history += 1
                    i += 2

            for sid, cnt in skill_hits.items():
                rec = led.skills.get(sid)
                if rec and cnt > rec.examples_collected:
                    rec.examples_collected = cnt
                    led.upsert_skill(rec)
        except Exception:
            pass

    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    with open(HOTLOAD_SKILLS_FILE, "w", encoding="utf-8") as fh:
        for ex in skill_examples:
            fh.write(json.dumps(ex, ensure_ascii=False) + "\n")

    st["skill_hashes"] = hashes
    st["last_sync_at"] = int(time.time())
    _save_hotload_state(st)

    ready_to_train = [
        r.skill_id for r in led.skills.values()
        if r.status == "learning" and r.examples_collected >= r.min_examples_required
    ]

    return {
        "ok": True,
        "skills_scanned": discovered,
        "new_or_updated_skills": new_or_updated[:25],
        "new_or_updated_count": len(new_or_updated),
        "history_traces_matched": matched_history,
        "staged_examples_total": len(skill_examples),
        "hotload_dataset": str(HOTLOAD_SKILLS_FILE),
        "ready_to_train_skills": ready_to_train[:20],
        "ledger_total_skills": len(led.skills),
    }


def capture_cloud_turn(
    *,
    prompt: str,
    response: str,
    provider: str = "",
    model: str = "",
    tool_calls: list[dict[str, Any]] | None = None,
    ledger: CompetenceLedger | None = None,
) -> dict[str, Any]:
    """Passively capture a high-signal cloud-model turn from Hermes `post_llm_call` hook!

    Skips local LittleBit turns (we only distill FROM stronger cloud/primary teachers INTO LittleBit).
    Never stores secrets or internal reasoning blocks.
    """
    prov_low = (provider or "").lower()
    if prov_low in ("littlebit", "littlebit-local", "lb"):
        return {"ok": True, "captured": False, "reason": "skip_local_student"}

    u_c = scrub_text(prompt)
    a_c = scrub_text(response)
    if tool_calls and not a_c:
        try:
            tc0 = tool_calls[0]
            fn = tc0.get("function") or tc0
            a_c = f'<tool_call>\n{json.dumps({"name": fn.get("name"), "arguments": fn.get("arguments")}, ensure_ascii=False)}\n</tool_call>'
        except Exception:
            pass
    if len(u_c) < 10 or len(a_c) < 16 or u_c.startswith("[IMPORTANT:") or u_c.startswith("[CONTEXT COMPACTION"):
        return {"ok": True, "captured": False, "reason": "low_signal_or_internal"}

    led = ledger or CompetenceLedger()
    rec, score = led.match_skill(u_c)
    matched_sid = rec.skill_id if (rec and score >= 0.25) else "general-hermes"
    if rec:
        led.increment_collected(rec.skill_id, 1)

    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": int(time.time()),
        "source": f"cloud_capture:{provider or 'cloud'}:{model or 'unknown'}",
        "skill_id": matched_sid,
        "messages": [
            {"role": "system", "content": "You are a sharp, concise local Hermes assistant distilled from verified cloud turns."},
            {"role": "user", "content": u_c[:2000]},
            {"role": "assistant", "content": a_c[:2000]},
        ],
    }
    with open(CLOUD_CAPTURES_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    st = _load_hotload_state()
    st["cloud_captures_total"] = int(st.get("cloud_captures_total", 0)) + 1
    _save_hotload_state(st)

    return {
        "ok": True,
        "captured": True,
        "matched_skill": matched_sid,
        "cloud_captures_total": st["cloud_captures_total"],
    }


def hotload_status() -> dict[str, Any]:
    st = _load_hotload_state()
    led = CompetenceLedger()
    captures = 0
    if CLOUD_CAPTURES_FILE.is_file():
        captures = sum(1 for _ in open(CLOUD_CAPTURES_FILE, encoding="utf-8", errors="ignore"))
    ready = [
        r.skill_id for r in led.skills.values()
        if r.status == "learning" and r.examples_collected >= r.min_examples_required
    ]
    return {
        "ok": True,
        "tracked_skill_files": len(st.get("skill_hashes") or {}),
        "last_sync_at": st.get("last_sync_at", 0),
        "cloud_captures_count": captures,
        "ready_to_train_count": len(ready),
        "ready_to_train_skills": ready[:20],
        "ledger": {
            "total": len(led.skills),
            "mastered": sum(1 for r in led.skills.values() if r.status == "mastered"),
            "learning": sum(1 for r in led.skills.values() if r.status == "learning"),
            "untrained": sum(1 for r in led.skills.values() if r.status == "untrained"),
        },
    }


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="LittleBit-Hermes Skill Hot-Loader")
    ap.add_argument("cmd", choices=["sync", "status"], default="sync", nargs="?")
    args = ap.parse_args()
    if args.cmd == "sync":
        print(json.dumps(sync_existing_skills_and_history(), indent=2))
    else:
        print(json.dumps(hotload_status(), indent=2))
