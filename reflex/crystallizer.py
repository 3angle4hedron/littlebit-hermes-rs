#!/usr/bin/env python3
"""End-to-End Parameterized Workflow Crystallizer for 'A LittleBit Of Hermes'.

Turns a single cloud-built workflow (e.g. building a complete website from scratch) into:
  1. A reusable Hermes SKILL.md saved under ~/.agents/skills/<skill_id>/SKILL.md
  2. Parameterized multi-client training examples with bounded <plan> micro-thinking
     (just enough structured reasoning to make accurate file creations & edits for ANY new client)
  3. Automatic registration in CompetenceLedger + staging into littlebit3/datasets/
  4. Optional one-shot LittleBit-3.5 GPU training + hot-reload onto :11435

Tagline: Build it once, make it a skill, do it forever for free.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from .competence import CompetenceLedger, SkillRecord, DATASETS_DIR, PROJECT_ROOT
from .hotload import HERMES_HOME, SHARED_SKILLS_DIR, STATE_DB, scrub_text

# Diverse synthetic client personas used to generalize a single learned workflow across new clients!
DEFAULT_CLIENT_VARIATIONS: list[dict[str, str]] = [
    {"client_name": "Northstar Plumbing & Heating", "industry": "home services", "accent": "#0ea5e9", "cta": "Book Same-Day Service", "city": "Denver, CO"},
    {"client_name": "BrightLeaf Family Dental", "industry": "healthcare", "accent": "#10b981", "cta": "Schedule New Patient Visit", "city": "Austin, TX"},
    {"client_name": "Ironwood Coffee Roasters", "industry": "specialty retail", "accent": "#d97706", "cta": "Order Fresh Roast", "city": "Portland, OR"},
    {"client_name": "Harborline Freight Logistics", "industry": "B2B logistics", "accent": "#6366f1", "cta": "Request Freight Quote", "city": "Seattle, WA"},
    {"client_name": "Redwood Legal Advisors", "industry": "legal services", "accent": "#334155", "cta": "Book Confidential Consult", "city": "Chicago, IL"},
]


def _extract_session_steps(db_path: Path, session_id: str | None = None, limit: int = 40) -> list[dict[str, Any]]:
    """Extract clean visible user prompts, assistant summaries, and tool calls from a Hermes session."""
    if not db_path.is_file():
        return []
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        if not session_id:
            row = conn.execute(
                "SELECT session_id FROM messages WHERE active=1 AND role='assistant' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                return []
            session_id = row[0]
        rows = conn.execute(
            """
            SELECT role, content, tool_calls, tool_name
            FROM messages
            WHERE session_id = ? AND active = 1 AND _compressed_summary = 0
              AND role IN ('user', 'assistant')
            ORDER BY id ASC
            LIMIT ?
            """,
            (session_id, limit),
        ).fetchall()
    finally:
        conn.close()

    steps = []
    for role, content, tc, tname in rows:
        txt = scrub_text(content or "")
        if txt.startswith(("[IMPORTANT:", "[CONTEXT COMPACTION", "[PRIOR CONTEXT")):
            continue
        parsed_tc = None
        if tc:
            try:
                parsed_tc = json.loads(tc) if isinstance(tc, str) else tc
            except Exception:
                parsed_tc = None
        if txt or parsed_tc:
            steps.append({"role": role, "content": txt[:1600], "tool_calls": parsed_tc})
    return steps


def crystallize_workflow(
    *,
    skill_id: str,
    title: str,
    workflow_goal: str,
    steps_summary: list[str] | None = None,
    allowed_tools: list[str] | None = None,
    triggers: list[str] | None = None,
    read_only: bool = False,
    session_id: str | None = None,
    client_variations: list[dict[str, str]] | None = None,
    write_skill_md: bool = True,
    ledger: CompetenceLedger | None = None,
    skills_dir: Path | None = None,
    datasets_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Crystallize a cloud-built end-to-end workflow into a reusable SKILL.md + multi-client training set."""
    clean_id = re.sub(r"[^a-z0-9_-]+", "-", skill_id.lower()).strip("-") or "custom-workflow"
    led = ledger or CompetenceLedger()
    sdir = Path(skills_dir) if skills_dir else SHARED_SKILLS_DIR
    ddir = Path(datasets_dir) if datasets_dir else DATASETS_DIR
    ddir.mkdir(parents=True, exist_ok=True)

    # 1. Inspect recent session steps if available to auto-detect tools & concrete actions
    raw_steps = _extract_session_steps(db_path or STATE_DB, session_id=session_id)
    detected_tools: list[str] = list(allowed_tools or [])
    for st in raw_steps:
        for tc in (st.get("tool_calls") or []):
            fn = (tc.get("function") or tc) if isinstance(tc, dict) else {}
            nm = fn.get("name")
            if nm and nm not in detected_tools:
                detected_tools.append(str(nm))
    if not detected_tools:
        detected_tools = ["read_file", "write_file", "patch"]

    proc_steps = steps_summary or [
        "1. Parse client variables (name, industry, goal, brand accent, CTA, target output folder).",
        "2. Emit a concise <plan> listing exact files to create or patch (bounded micro-thinking).",
        "3. Generate clean, responsive, self-contained artifacts via write_file / patch with zero placeholders.",
        "4. Verify output files exist and syntax-check cleanly; abstain honestly if an unknown dependency or out-of-scope requirement appears.",
    ]

    trig_list = list(triggers or [
        clean_id.replace("-", " "),
        title.lower(),
        *re.findall(r"[a-z0-9]{4,}", workflow_goal.lower())[:6],
    ])

    # 2. Write clean reusable SKILL.md so Hermes & LittleBit share the exact procedure
    skill_md_path = sdir / clean_id / "SKILL.md"
    if write_skill_md:
        skill_md_path.parent.mkdir(parents=True, exist_ok=True)
        skill_md = (
            f"---\n"
            f"name: {clean_id}\n"
            f"description: Use when {workflow_goal[:48].rstrip('.')}. Crystallized local reflex.\n"
            f"---\n\n"
            f"# {title}\n\n"
            f"Crystallized end-to-end workflow for **A LittleBit Of Hermes**.\n\n"
            f"## Goal\n{workflow_goal}\n\n"
            f"## Procedure\n" + "\n".join(proc_steps) + "\n\n"
            f"## Allowed Local Tools\n" + ", ".join(f"`{t}`" for t in detected_tools) + "\n\n"
            f"## Abstain-First Safety Rule\n"
            f"If a request asks for capabilities outside this procedure or local confidence drops below threshold, "
            f"ABSTAIN honestly and escalate to the primary model so the new pattern can be learned.\n"
        )
        skill_md_path.write_text(skill_md, encoding="utf-8")

    # 3. Synthesize parameterized multi-client training examples with bounded <plan> micro-thinking!
    variations = client_variations or DEFAULT_CLIENT_VARIATIONS
    examples: list[dict[str, Any]] = []
    sys_prompt = (
        f"You are executing the crystallized local Hermes skill '{title}' ({clean_id}). "
        f"Allowed tools: {', '.join(detected_tools)}. "
        "Think briefly inside <plan>...</plan> (max 3 short bullets) before emitting clean <tool_call> edits. "
        "If a task falls outside your trained workflow, start with 'ABSTAIN:' and ask to escalate."
    )

    for v in variations:
        cname = v["client_name"]
        ind = v["industry"]
        acc = v["accent"]
        cta = v["cta"]
        city = v["city"]
        slug = re.sub(r"[^a-z0-9]+", "-", cname.lower()).strip("-")

        # Pre-built payloads keep these f-strings free of backslashes so the module
        # still compiles on Python 3.10 and 3.11 (a backslash inside an f-string
        # replacement field is only legal from 3.12 on).
        q = chr(34)
        html_page = (
            "<!doctype html><html lang=" + q + "en" + q + "><head><meta charset=" + q + "utf-8" + q + ">"
            "<meta name=" + q + "viewport" + q + " content=" + q + "width=device-width,initial-scale=1" + q + ">"
            "<title>" + cname + "</title>"
            "<style>:root{--accent:" + acc + "}body{font-family:system-ui,sans-serif;margin:0;color:#0f172a;background:#fff}"
            "header{padding:64px 24px;max-width:960px;margin:0 auto}h1{font-size:42px;margin:0 0 12px}"
            ".btn{display:inline-block;background:var(--accent);color:#fff;padding:12px 20px;border-radius:8px;"
            "text-decoration:none;font-weight:600}</style></head><body><header>"
            "<h1>" + cname + "</h1><p>Trusted " + ind + " serving " + city + ".</p>"
            "<a class=" + q + "btn" + q + " href=" + q + "#contact" + q + ">" + cta + "</a></header></body></html>"
        )
        write_call = {"name": "write_file", "arguments": {"path": "sites/" + slug + "/index.html", "content": html_page}}
        patch_call = {"name": "patch", "arguments": {
            "path": "sites/" + slug + "/index.html",
            "old_string": "<a class=" + q + "btn" + q + " href=" + q + "#contact" + q + ">" + cta + "</a></header></body>",
            "new_string": ("<a class=" + q + "btn" + q + " href=" + q + "#contact" + q + ">Get Free Estimate</a></header>"
                           "<footer style=" + q + "padding:24px;max-width:960px;margin:0 auto;color:#64748b" + q + ">"
                           + cname + " · " + city + "</footer></body>"),
        }}
        # Example A: End-to-end creation for a brand new client (generalization!)
        examples.append({
            "source": f"crystallized:{clean_id}",
            "skill_id": clean_id,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": f"Use the {title} workflow to build a complete landing page for {cname} ({ind} in {city}), brand color {acc}, primary CTA '{cta}'."},
                {"role": "assistant", "content": (
                    f"<plan>\n"
                    f"- Target client: {cname} ({ind}, {city}) with accent {acc} and CTA '{cta}'.\n"
                    f"- Write responsive single-file index.html under sites/{slug}/index.html with hero, services, trust proof, and contact CTA.\n"
                    f"- Keep semantic HTML + clean dark/light contrast, zero external build dependencies.\n"
                    f"</plan>\n"
                    f"<tool_call>\n"
                    f"{json.dumps(write_call, ensure_ascii=False)}\n"
                    f"</tool_call>"
                )},
            ],
        })

        # Example B: Targeted edit using bounded micro-thinking + patch!
        examples.append({
            "source": f"crystallized:{clean_id}",
            "skill_id": clean_id,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": f"Edit sites/{slug}/index.html to update the primary CTA button text to 'Get Free Estimate' and add a footer with {city}."},
                {"role": "assistant", "content": (
                    f"<plan>\n"
                    f"- Read or target the CTA link in sites/{slug}/index.html.\n"
                    f"- Apply targeted patch replacing '{cta}' with 'Get Free Estimate' and appending a clean footer.\n"
                    f"</plan>\n"
                    f"<tool_call>\n"
                    f"{json.dumps(patch_call, ensure_ascii=False)}\n"
                    f"</tool_call>"
                )},
            ],
        })

    # Example C: Honest Abstention when asked for something outside trained muscle memory!
    examples.append({
        "source": f"crystallized:{clean_id}",
        "skill_id": clean_id,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": "Wire up a custom PCI-DSS Stripe Connect marketplace escrow backend with live bank webhooks and tax 1099-K filings."},
            {"role": "assistant", "content": (
                f"ABSTAIN: Live payment escrow, banking webhooks, and tax filing compliance are outside my trained "
                f"'{title}' muscle memory. Escalate to your primary model — once solved, teach me the pattern if you want it automated."
            )},
        ],
    })

    # Also include real scrubbed turns from the source session if present
    for i in range(0, len(raw_steps) - 1, 2):
        if raw_steps[i]["role"] == "user" and raw_steps[i + 1]["role"] == "assistant":
            u_t = raw_steps[i]["content"]
            a_t = raw_steps[i + 1]["content"]
            if len(u_t) >= 10 and len(a_t) >= 16:
                examples.append({
                    "source": f"crystallized_session:{clean_id}",
                    "skill_id": clean_id,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": u_t},
                        {"role": "assistant", "content": a_t},
                    ],
                })

    out_jsonl = ddir / f"pack_crystallized_{clean_id}.jsonl"
    with open(out_jsonl, "w", encoding="utf-8") as fh:
        for ex in examples:
            fh.write(json.dumps(ex, ensure_ascii=False) + "\n")

    # 4. Register in CompetenceLedger (starts in 'learning' -> strictly ABSTAINS until trained & verified!)
    existing = led.skills.get(clean_id)
    rec = SkillRecord(
        skill_id=clean_id,
        title=title,
        domain="crystallized-workflow",
        description=workflow_goal,
        triggers=trig_list,
        allowed_tools=detected_tools,
        read_only=read_only,
        examples_collected=max(existing.examples_collected if existing else 0, len(examples)),
        examples_trained=existing.examples_trained if existing else 0,
        eval_pass_rate=existing.eval_pass_rate if existing else 0.0,
        confidence_floor=0.72,
        min_examples_required=5,
        trained_model=existing.trained_model if existing else "",
        last_trained_at=existing.last_trained_at if existing else 0,
    )
    led.upsert_skill(rec)

    return {
        "ok": True,
        "skill_id": clean_id,
        "title": title,
        "skill_md": str(skill_md_path) if write_skill_md else None,
        "dataset_jsonl": str(out_jsonl),
        "examples_generated": len(examples),
        "allowed_tools": detected_tools,
        "skill_record": rec.to_dict(),
        "next_step": f"Run littlebit_train(action='train_littlebit3', model_id='Qwen/Qwen3-0.6B', skeleton_hybrid=True) to train & hot-load '{clean_id}' into your local model.",
    }
