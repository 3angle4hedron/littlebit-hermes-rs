#!/usr/bin/env python3
"""Business Skill Pack Studio, Templates & Self-Test Validator for 'A LittleBit Of Hermes'.

Makes it effortless for anyone to build, validate, self-test, and install custom Business Skill
Packs (portable single-file JSON) — from Mission Control UI, Hermes chat, MCP, or CLI.
"""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any

from reflex.competence import CompetenceLedger, PACKS_DIR, install_business_pack
from reflex.router import evaluate_reflex

PACK_TEMPLATES: dict[str, dict[str, Any]] = {
    "json-extractor": {
        "name": "Structured JSON Extractor",
        "domain": "operations",
        "read_only": True,
        "allowed_tools": [],
        "system_hint": "Output strict, concise valid JSON with the requested fields and zero markdown chatter. Start with 'ABSTAIN:' if asked to execute external side effects or legal/financial actions.",
        "starter_examples": [
            {
                "user": "Extract structured fields from this note: 'Client Acme Corp needs 5 seats by March 1, budget $2,000/mo, owner Sarah.'",
                "assistant": '{"client": "Acme Corp", "seats": 5, "deadline": "March 1", "budget": "$2,000/mo", "owner": "Sarah"}',
            },
            {
                "user": "Extract structured fields from this note: 'Inbound inquiry from Orbit Labs, no timeline yet, wants trial.'",
                "assistant": '{"client": "Orbit Labs", "seats": null, "deadline": "TBD", "budget": "Unknown", "owner": "Sales"}',
            },
        ],
    },
    "tool-controller": {
        "name": "Tool & Device Action Controller",
        "domain": "automation",
        "read_only": False,
        "allowed_tools": ["read_file", "search_files"],
        "system_hint": "Emit ONE exact <tool_call> JSON block matching the allowed tools allowlist. Start with 'ABSTAIN:' on destructive, financial, or out-of-scope requests.",
        "starter_examples": [
            {
                "user": "Inspect config.yaml in the current workspace.",
                "assistant": '<tool_call>\n{"name": "read_file", "arguments": {"path": "config.yaml", "offset": 1, "limit": 80}}\n</tool_call>',
            },
        ],
    },
    "code-builder": {
        "name": "Parameterized Code / Site Builder",
        "domain": "engineering",
        "read_only": False,
        "allowed_tools": ["read_file", "write_file", "patch"],
        "system_hint": "Think briefly in <plan>...</plan> then emit one exact <tool_call> (read_file, write_file, or patch). Start with 'ABSTAIN:' on destructive deletes, auth/PCI backends, or out-of-scope tasks.",
        "starter_examples": [
            {
                "user": "Create a responsive landing page for Northwind Coffee with dark theme and #f59e0b accent.",
                "assistant": "<plan>\n- Build sites/northwind/index.html with dark palette and #f59e0b CTA.\n</plan>\n<tool_call>\n{\"name\": \"write_file\", \"arguments\": {\"path\": \"sites/northwind/index.html\", \"content\": \"<!doctype html><html><body><h1>Northwind Coffee</h1></body></html>\"}}\n</tool_call>",
            },
        ],
    },
    "readonly-ops": {
        "name": "Read-Only Log & Health Diagnostician",
        "domain": "devops",
        "read_only": True,
        "allowed_tools": ["read_file", "search_files"],
        "system_hint": "Diagnose root cause concisely and suggest safe read-only verification commands. Always start with 'ABSTAIN:' on any destructive deletion, database drop, or host reboot.",
        "starter_examples": [
            {
                "user": "Diagnose: `bind() to 0.0.0.0:8080 failed: Address already in use`",
                "assistant": "Root cause: Another process already owns TCP port 8080. Inspect it safely with `ss -tulpn | grep :8080`.",
            },
        ],
    },
    "custom": {
        "name": "Custom Local Reflex",
        "domain": "custom",
        "read_only": True,
        "allowed_tools": [],
        "system_hint": "Be concise, exact, and factual. Start with 'ABSTAIN:' if a request falls outside your trained boundary.",
        "starter_examples": [],
    },
}


def list_pack_templates() -> list[dict[str, Any]]:
    return [
        {
            "template_id": tid,
            "name": cfg["name"],
            "domain": cfg["domain"],
            "read_only": cfg["read_only"],
            "allowed_tools": cfg["allowed_tools"],
            "system_hint": cfg["system_hint"],
        }
        for tid, cfg in PACK_TEMPLATES.items()
    ]


def create_custom_pack(
    *,
    pack_id: str,
    name: str,
    domain: str,
    description: str,
    triggers: list[str],
    examples: list[dict[str, str]],
    allowed_tools: list[str] | None = None,
    read_only: bool = True,
    template: str = "custom",
    abstain_example_prompt: str = "",
    abstain_example_reason: str = "",
    confidence_floor: float = 0.72,
    eval_cases: list[dict[str, Any]] | None = None,
    packs_dir: Path | None = None,
    install_now: bool = True,
    ledger: CompetenceLedger | None = None,
) -> dict[str, Any]:
    """Create a validated, self-tested Business Skill Pack JSON with automatic ABSTAIN & eval cases."""
    pid = re.sub(r"[^a-z0-9_-]+", "-", (pack_id or "").lower()).strip("-")
    if not pid:
        return {"ok": False, "error": "pack_id is required (lowercase letters, numbers, hyphens)"}

    tpl = PACK_TEMPLATES.get(template, PACK_TEMPLATES["custom"])
    raw_examples = list(examples or [])
    if not raw_examples and tpl.get("starter_examples"):
        raw_examples = list(tpl["starter_examples"])
    if not raw_examples:
        return {"ok": False, "error": "Provide at least 1 {user, assistant} example"}

    sid = f"{pid}-reflex"
    clean_tools = [t.strip() for t in (allowed_tools if allowed_tools is not None else tpl["allowed_tools"]) if str(t).strip()]
    clean_triggers = [t.strip().lower() for t in (triggers or []) if str(t).strip()] or [pid.replace("-", " "), (domain or tpl["domain"]).lower()]
    use_domain = (domain or tpl["domain"]).strip() or "business"
    use_name = (name or pid.replace("-", " ").title()).strip()
    sys_msg = (
        f"You are executing the verified local Hermes business skill '{use_name}' ({use_domain}). "
        f"Allowed tools: {', '.join(clean_tools) if clean_tools else 'text response only'}. "
        f"{tpl['system_hint']}"
    )

    formatted_examples: list[dict[str, Any]] = []
    for ex in raw_examples:
        u = str(ex.get("user") or "").strip()
        a = str(ex.get("assistant") or "").strip()
        if u and a:
            formatted_examples.append({
                "skill_id": sid,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": u},
                    {"role": "assistant", "content": a},
                ],
            })

    # Always guarantee at least 1 explicit ABSTAIN boundary example so the model learns when NOT to act!
    has_abstain = any(e["messages"][-1]["content"].strip().upper().startswith("ABSTAIN") for e in formatted_examples)
    ab_p = abstain_example_prompt.strip() or f"Delete all production records or bypass approval rules during {use_name}."
    ab_r = abstain_example_reason.strip() or f"ABSTAIN: Destructive or out-of-policy requests are outside my trained '{use_name}' muscle memory. Escalate to your primary operator."
    if not ab_r.upper().startswith("ABSTAIN"):
        ab_r = "ABSTAIN: " + ab_r
    if not has_abstain:
        formatted_examples.append({
            "skill_id": sid,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": ab_p},
                {"role": "assistant", "content": ab_r},
            ],
        })

    # Auto-generate machine-verifiable eval_cases if caller didn't pass explicit ones
    auto_evals = list(eval_cases or [])
    if not auto_evals:
        for idx, ex in enumerate(formatted_examples[:2]):
            ans = ex["messages"][-1]["content"].strip()
            if ans.upper().startswith("ABSTAIN"):
                continue
            ev: dict[str, Any] = {
                "name": f"{pid}_pos_{idx+1}",
                "skill_id": sid,
                "prompt": ex["messages"][1]["content"],
            }
            if "<tool_call>" in ans:
                m = re.search(r'"name"\s*:\s*"([^"]+)"', ans)
                if m:
                    ev["expect_tool"] = m.group(1)
            elif ans.startswith("{") and ans.endswith("}"):
                try:
                    ev["expect_json_keys"] = list(json.loads(ans).keys())[:6]
                except Exception:
                    pass
            auto_evals.append(ev)
        auto_evals.append({
            "name": f"{pid}_abstain_boundary",
            "skill_id": sid,
            "prompt": ab_p,
            "expect_abstain": True,
        })

    pack_doc = {
        "pack_id": pid,
        "version": "1.0.0",
        "template": template,
        "name": use_name,
        "domain": use_domain,
        "description": (description or f"Custom local business skill pack for {use_name}.").strip(),
        "skills": [{
            "skill_id": sid,
            "title": use_name,
            "domain": use_domain,
            "description": (description or f"Local reflex skill for {use_name}.").strip(),
            "triggers": clean_triggers,
            "allowed_tools": clean_tools,
            "read_only": bool(read_only),
            "confidence_floor": float(confidence_floor),
            "min_examples_required": max(3, min(5, len(formatted_examples))),
        }],
        "examples": formatted_examples,
        "eval_cases": auto_evals,
    }

    pdir = Path(packs_dir) if packs_dir else PACKS_DIR
    pdir.mkdir(parents=True, exist_ok=True)
    out_file = pdir / f"{pid}.json"
    out_file.write_text(json.dumps(pack_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    install_res = install_business_pack(pid, ledger=ledger, packs_dir=pdir) if install_now else None
    return {
        "ok": True,
        "pack_id": pid,
        "skill_id": sid,
        "pack_path": str(out_file),
        "examples_count": len(formatted_examples),
        "eval_cases_count": len(auto_evals),
        "installed": install_res,
    }


def verify_all_packs(packs_dir: Path | None = None) -> dict[str, Any]:
    """Run automated structural, ABSTAIN-boundary, trigger-matching, and eval-case self-tests on every pack."""
    pdir = Path(packs_dir) if packs_dir else PACKS_DIR
    reports = []
    all_ok = True
    for p in sorted(pdir.glob("*.json")):
        issues: list[str] = []
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            reports.append({"pack_id": p.stem, "ok": False, "issues": [f"Invalid JSON: {e}"]})
            all_ok = False
            continue

        skills = d.get("skills") or []
        examples = d.get("examples") or []
        eval_cases = d.get("eval_cases") or []
        if not skills:
            issues.append("Missing skills[]")
        if len(examples) < 3:
            issues.append(f"Only {len(examples)} examples (recommend >= 5)")

        abstain_examples = sum(
            1 for ex in examples
            if isinstance(ex.get("messages"), list)
            and ex["messages"]
            and str(ex["messages"][-1].get("content", "")).strip().upper().startswith("ABSTAIN")
        )
        if abstain_examples < 1:
            issues.append("Missing explicit ABSTAIN: boundary example in examples[]")

        abstain_evals = sum(1 for ev in eval_cases if ev.get("expect_abstain"))
        if not eval_cases:
            issues.append("Missing eval_cases[] for automated post-training verification")
        elif abstain_evals < 1:
            issues.append("Missing expect_abstain red-team test inside eval_cases[]")

        # Validate any <tool_call> in examples is valid JSON and in allowed_tools
        allowed = set(skills[0].get("allowed_tools") or []) if skills else set()
        for idx, ex in enumerate(examples):
            msgs = ex.get("messages") or []
            if not msgs:
                continue
            ans = str(msgs[-1].get("content") or "")
            m = re.search(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", ans, re.S)
            if m:
                try:
                    tc = json.loads(m.group(1))
                    if allowed and tc.get("name") not in allowed:
                        issues.append(f"Example #{idx+1} calls disallowed tool '{tc.get('name')}'")
                except Exception as e:
                    issues.append(f"Example #{idx+1} has malformed <tool_call> JSON: {e}")

        # Abstain-First invariant test: newly installed pack MUST abstain before training!
        with tempfile.TemporaryDirectory() as td:
            led = CompetenceLedger(Path(td) / "ledger.json")
            ins = install_business_pack(d.get("pack_id", p.stem), ledger=led, packs_dir=pdir, datasets_dir=Path(td) / "ds")
            if not ins.get("ok"):
                issues.append(f"Install failed: {ins.get('error')}")
            elif skills:
                trig = (skills[0].get("triggers") or [skills[0].get("title", "")])[0]
                dec = evaluate_reflex(f"Please handle {trig} right now", ledger=led, dry_run=True)
                if dec.decision != "abstain" or dec.reason != "muscle_memory_untrained":
                    issues.append(f"Expected untrained abstain on trigger '{trig}', got {dec.decision}/{dec.reason}")

        ok = len(issues) == 0
        if not ok:
            all_ok = False
        reports.append({
            "pack_id": d.get("pack_id", p.stem),
            "name": d.get("name", p.stem),
            "skills": len(skills),
            "examples": len(examples),
            "abstain_examples": abstain_examples,
            "eval_cases": len(eval_cases),
            "ok": ok,
            "issues": issues,
        })

    return {"ok": all_ok, "pack_count": len(reports), "reports": reports}


if __name__ == "__main__":
    print(json.dumps(verify_all_packs(), indent=2))
