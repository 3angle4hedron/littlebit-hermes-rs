#!/usr/bin/env python3
"""Shadow Mode Recorder & Auto-Graduator for 'A LittleBit Of Hermes'.

Zero-risk production promotion:
  - Runs silently alongside cloud Hermes on `learning` skills whenever Shadow Mode is enabled.
  - Sends the same prompt to the local model on :11435 (non-blocking, bounded timeout) and
    scores agreement against the real cloud answer (tool-call match, JSON keys, ABSTAIN parity,
    and semantic overlap).
  - Disagreements are automatically appended to `hermes_feedback.jsonl` (2x upweighted on next run!).
  - Once a skill reaches `shadow_runs >= 5` AND `shadow_agreement_rate >= 0.90`, it automatically
    graduates from `LEARNING (ABSTAINS)` -> `MASTERED ($0 LOCAL)`!
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .competence import CompetenceLedger, DATASETS_DIR, PROJECT_ROOT
from .hotload import scrub_text
from .router import _extract_tool_call, _is_degenerate, local_api_base

SHADOW_STATE_PATH = PROJECT_ROOT / "reflex" / "shadow_state.json"
SHADOW_LOG_PATH = PROJECT_ROOT / "reflex" / "shadow_ledger.jsonl"

DEFAULT_MIN_SHADOW_RUNS = 5
DEFAULT_MIN_SHADOW_AGREEMENT = 0.90


def _load_shadow_state(path: Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else SHADOW_STATE_PATH
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "enabled": True,
        "min_runs_to_graduate": DEFAULT_MIN_SHADOW_RUNS,
        "min_agreement_to_graduate": DEFAULT_MIN_SHADOW_AGREEMENT,
        "skills": {},
    }


def _save_shadow_state(state: dict[str, Any], path: Path | None = None) -> None:
    p = Path(path) if path else SHADOW_STATE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(p)


def set_shadow_mode(
    enabled: bool,
    *,
    min_runs: int | None = None,
    min_agreement: float | None = None,
    state_path: Path | None = None,
) -> dict[str, Any]:
    st = _load_shadow_state(state_path)
    st["enabled"] = bool(enabled)
    if min_runs is not None:
        st["min_runs_to_graduate"] = max(2, int(min_runs))
    if min_agreement is not None:
        st["min_agreement_to_graduate"] = max(0.5, min(1.0, float(min_agreement)))
    _save_shadow_state(st, state_path)
    return {"ok": True, **st}


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]+", (s or "").lower()) if len(t) >= 2}


def score_shadow_agreement(local_reply: str, cloud_reply: str) -> tuple[bool, float, str]:
    """Compare local shadow prediction against the authoritative cloud reply."""
    loc = (local_reply or "").strip()
    cld = (cloud_reply or "").strip()
    if _is_degenerate(loc):
        return False, 0.0, "local_degenerate"

    loc_ab = loc.upper().startswith("ABSTAIN")
    cld_ab = cld.upper().startswith("ABSTAIN")
    if loc_ab and cld_ab:
        return True, 1.0, "abstain_agreement"
    if loc_ab != cld_ab:
        return False, 0.0, "abstain_mismatch"

    loc_tc, loc_err = _extract_tool_call(loc)
    cld_tc, _ = _extract_tool_call(cld)
    if loc_err:
        return False, 0.0, f"local_tool_error:{loc_err}"
    if cld_tc is not None:
        if loc_tc is None:
            return False, 0.0, "local_missing_tool_call"
        if loc_tc.get("name") == cld_tc.get("name"):
            return True, 0.95, "tool_name_match"
        return False, 0.1, f"tool_mismatch:{loc_tc.get('name')}!={cld_tc.get('name')}"

    # JSON structural comparison when cloud emitted JSON
    if cld.startswith("{") and cld.endswith("}"):
        try:
            c_obj = json.loads(cld)
            m = re.search(r"\{.*\}", loc, re.S)
            l_obj = json.loads(m.group(0) if m else loc)
            if isinstance(c_obj, dict) and isinstance(l_obj, dict) and c_obj:
                overlap = len(set(c_obj.keys()) & set(l_obj.keys())) / len(c_obj.keys())
                return overlap >= 0.75, round(overlap, 3), "json_key_match"
        except Exception:
            return False, 0.0, "local_invalid_json"

    # Semantic Jaccard + recall overlap on content tokens
    lt = _tokens(loc)
    ct = _tokens(cld)
    if not lt or not ct:
        return False, 0.0, "empty_tokens"
    inter = len(lt & ct)
    jacc = inter / max(len(lt | ct), 1)
    recall = inter / max(min(len(ct), 40), 1)
    score = round(max(jacc, 0.65 * recall), 3)
    return score >= 0.35, score, "token_overlap"


def _call_shadow_local(
    prompt: str,
    skill_title: str,
    *,
    skill_id: str = "",
    base_url: str | None = None,
    timeout: float = 8.0,
) -> str:
    base_url = base_url or local_api_base()
    sys_prompt = ""
    if skill_id:
        from .evaluator import load_eval_cases_for_skill
        _, sys_prompt = load_eval_cases_for_skill(skill_id)
    if not sys_prompt:
        sys_prompt = f"You are shadowing Hermes skill '{skill_title}' locally. Be concise and exact; start with 'ABSTAIN:' if unsure."
    body = json.dumps({
        "model": "local",
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": prompt[:1200]},
        ],
        "max_tokens": 180,
        "temperature": 0.1,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        resp = json.loads(r.read().decode("utf-8"))
    return str(((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()


def run_shadow_comparison(
    prompt: str,
    cloud_response: str,
    *,
    skill_id: str | None = None,
    ledger: CompetenceLedger | None = None,
    base_url: str | None = None,
    local_completion_fn: Callable[[str, str], str] | None = None,
    state_path: Path | None = None,
    log_path: Path | None = None,
    datasets_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Compare a local shadow prediction against a cloud turn, log disagreements, and auto-graduate."""
    st = _load_shadow_state(state_path)
    if not st.get("enabled", True) and not force:
        return {"ok": True, "shadowed": False, "reason": "shadow_mode_disabled"}

    led = ledger or CompetenceLedger()
    rec = led.skills.get(skill_id) if skill_id else None
    if rec is None:
        rec, _ = led.match_skill(prompt)
    if rec is None:
        return {"ok": True, "shadowed": False, "reason": "no_matching_skill"}

    try:
        local_reply = local_completion_fn(prompt, rec.title) if local_completion_fn else _call_shadow_local(
            prompt, rec.title, skill_id=rec.skill_id, base_url=base_url
        )
    except Exception as e:
        return {"ok": True, "shadowed": False, "reason": f"local_server_unavailable:{e}", "skill_id": rec.skill_id}

    agreed, score, match_kind = score_shadow_agreement(local_reply, cloud_response)

    # Update rolling skill shadow stats
    sk_map = st.setdefault("skills", {})
    sk_stat = sk_map.setdefault(rec.skill_id, {"runs": 0, "agreements": 0, "agreement_rate": 0.0, "last_ts": 0})
    sk_stat["runs"] = int(sk_stat.get("runs", 0)) + 1
    if agreed:
        sk_stat["agreements"] = int(sk_stat.get("agreements", 0)) + 1
    sk_stat["agreement_rate"] = round(sk_stat["agreements"] / max(sk_stat["runs"], 1), 4)
    sk_stat["last_ts"] = int(time.time())
    _save_shadow_state(st, state_path)

    # Append scrubbed audit event
    lp = Path(log_path) if log_path else SHADOW_LOG_PATH
    lp.parent.mkdir(parents=True, exist_ok=True)
    with open(lp, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "ts": int(time.time()),
            "skill_id": rec.skill_id,
            "agreed": agreed,
            "score": score,
            "match_kind": match_kind,
            "prompt": scrub_text(prompt)[:240],
            "local_preview": scrub_text(local_reply)[:240],
            "cloud_preview": scrub_text(cloud_response)[:240],
        }, ensure_ascii=False) + "\n")

    # On disagreement, auto-log to hermes_feedback.jsonl (2x upweighted on next training!)
    feedback_logged = False
    if not agreed:
        ddir = Path(datasets_dir) if datasets_dir else DATASETS_DIR
        ddir.mkdir(parents=True, exist_ok=True)
        with open(ddir / "hermes_feedback.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "ts": int(time.time()),
                "tag": f"shadow_disagreement:{rec.skill_id}",
                "prompt": scrub_text(prompt)[:1600],
                "bad_local_response": scrub_text(local_reply)[:800],
                "better_response": scrub_text(cloud_response)[:1600],
            }, ensure_ascii=False) + "\n")
        feedback_logged = True

    # Auto-graduate when rolling shadow agreement clears threshold!
    graduated = False
    min_runs = int(st.get("min_runs_to_graduate", DEFAULT_MIN_SHADOW_RUNS))
    min_agree = float(st.get("min_agreement_to_graduate", DEFAULT_MIN_SHADOW_AGREEMENT))
    if (
        rec.status != "mastered"
        and sk_stat["runs"] >= min_runs
        and sk_stat["agreement_rate"] >= min_agree
    ):
        led.register_training_result(
            rec.skill_id,
            examples_trained=max(rec.examples_trained, rec.min_examples_required, sk_stat["runs"]),
            eval_pass_rate=sk_stat["agreement_rate"],
            trained_model="shadow-verified-local",
        )
        graduated = True

    return {
        "ok": True,
        "shadowed": True,
        "skill_id": rec.skill_id,
        "agreed": agreed,
        "score": score,
        "match_kind": match_kind,
        "shadow_stats": sk_stat,
        "feedback_logged": feedback_logged,
        "auto_graduated": graduated,
        "local_preview": local_reply[:240],
    }


def get_shadow_status(state_path: Path | None = None, log_path: Path | None = None) -> dict[str, Any]:
    st = _load_shadow_state(state_path)
    lp = Path(log_path) if log_path else SHADOW_LOG_PATH
    recent: list[dict[str, Any]] = []
    if lp.is_file():
        lines = lp.read_text(encoding="utf-8", errors="ignore").splitlines()
        for ln in lines[-12:]:
            try:
                recent.append(json.loads(ln))
            except Exception:
                continue
    skills = st.get("skills") or {}
    total_runs = sum(int(v.get("runs", 0)) for v in skills.values())
    total_agree = sum(int(v.get("agreements", 0)) for v in skills.values())
    return {
        "ok": True,
        "enabled": bool(st.get("enabled", True)),
        "min_runs_to_graduate": int(st.get("min_runs_to_graduate", DEFAULT_MIN_SHADOW_RUNS)),
        "min_agreement_to_graduate": float(st.get("min_agreement_to_graduate", DEFAULT_MIN_SHADOW_AGREEMENT)),
        "total_shadow_runs": total_runs,
        "overall_agreement_rate": round(total_agree / max(total_runs, 1), 4) if total_runs else 0.0,
        "skills": skills,
        "recent_events": list(reversed(recent)),
    }
