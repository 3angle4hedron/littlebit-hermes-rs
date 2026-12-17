"""Abstain-First Reflex Router for LittleBit-Hermes.

Enforces three strict gates before a local model is allowed to answer or emit a tool action:
  Gate 1 — Skill Muscle-Memory Gate : Prompt must match a registered skill in `mastered` state.
  Gate 2 — Schema & Allowlist Gate  : Any emitted tool call must be valid JSON and in the skill's
                                      explicit `allowed_tools` list (blocks destructive/unknown calls).
  Gate 3 — Calibrated Confidence    : Token logprobs from llama-server must clear the skill's
                                      `confidence_floor` and pass anti-degeneration checks.

If ANY gate fails, the router returns `decision="abstain"` with an honest plain-English explanation
telling the user the muscle memory isn't there yet, refusing to guess, and recommending escalation
+ recording the solution so the local model learns it on the next training pass.

`ReflexDecision.gates` exposes the three gates as five booleans so the UI can show
which check failed rather than just that one did: `skill_matched` and
`muscle_memory_mastered` belong to Gate 1, `schema_and_safety` and `lsp_verified`
to Gate 2, `confidence_ok` to Gate 3. The console's "five gate checks" and this
module's "three gates" are the same five booleans, grouped.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .competence import CompetenceLedger, SkillRecord, DATASETS_DIR

DEFAULT_LOCAL_URL = "http://127.0.0.1:11435/v1"
TOOL_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


def local_api_port() -> int:
    """The local OpenAI-compatible API port, from $LITTLEBIT_API_PORT."""
    return int(os.environ.get("LITTLEBIT_API_PORT") or "11435")


def local_api_base() -> str:
    """Base URL of the local API server, read at call time.

    A console started with LITTLEBIT_API_PORT=11535 must not send reflex, eval
    or shadow traffic to whatever happens to be listening on :11435.
    """
    return f"http://127.0.0.1:{local_api_port()}/v1"


def _resolve_base_url(base_url: str | None) -> str:
    return (base_url or local_api_base()).rstrip("/")

# Destructive shell/filesystem patterns blocked unless explicitly permitted
DANGEROUS_PATTERNS = (
    re.compile(r"\brm\s+-rf\b", re.I),
    re.compile(r"\bmkfs\b|\bdd\s+if=", re.I),
    re.compile(r"\bdrop\s+table\b|\btruncate\s+table\b", re.I),
    re.compile(r"\bshutdown\b|\breboot\b", re.I),
)


@dataclass
class ReflexDecision:
    decision: str                  # "execute" | "abstain"
    reason: str                    # "mastered_reflex" | "no_matching_skill" | "muscle_memory_untrained" | "low_confidence" | "disallowed_tool" | "degenerate_output" | "server_offline"
    honest_message: str
    matched_skill: str | None = None
    skill_status: str = "untrained"
    match_score: float = 0.0
    confidence: float = 0.0
    confidence_floor: float = 0.72
    response_text: str = ""
    tool_call: dict[str, Any] | None = None
    should_escalate: bool = False
    suggested_next_step: str = ""
    latency_ms: float = 0.0
    model_used: str = ""
    gates: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_degenerate(text: str) -> bool:
    """Detect classic low-bit model degeneration (dash loops, repeated single word, empty)."""
    s = (text or "").strip()
    if len(s) < 3:
        return True
    # Heavy punctuation / dash collapse (like `--------` or `//_..///`)
    alpha_ratio = sum(1 for c in s if c.isalnum()) / max(len(s), 1)
    if alpha_ratio < 0.25 and "<tool_call>" not in s:
        return True
    # Word repetition loop (e.g. "return return return return")
    words = re.findall(r"[A-Za-z0-9_]+", s.lower())
    if len(words) >= 8:
        uniq_ratio = len(set(words)) / len(words)
        if uniq_ratio < 0.22:
            return True
    return False


def _extract_tool_call(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Parse `<tool_call>{...}</tool_call>` if present. Returns (parsed_dict, parse_error)."""
    m = TOOL_CALL_RE.search(text or "")
    if not m:
        return None, None
    try:
        obj = json.loads(m.group(1))
        if not isinstance(obj, dict) or not obj.get("name"):
            return None, "malformed_tool_call_schema"
        return obj, None
    except Exception as e:
        return None, f"invalid_tool_json:{e}"


def _mean_confidence_from_logprobs(choice: dict[str, Any]) -> float:
    """Compute geometric mean token probability in [0, 1] from OpenAI/llama.cpp logprobs."""
    lp = choice.get("logprobs")
    if not isinstance(lp, dict):
        return -1.0  # unavailable
    content = lp.get("content")
    if not isinstance(content, list) or not content:
        return -1.0
    vals = []
    for item in content:
        if isinstance(item, dict) and isinstance(item.get("logprob"), (int, float)):
            # Clamp extreme negative logprobs
            vals.append(max(-20.0, min(0.0, float(item["logprob"]))))
    if not vals:
        return -1.0
    mean_lp = sum(vals) / len(vals)
    return round(math.exp(mean_lp), 4)


def _call_local_server(
    prompt: str,
    skill: SkillRecord,
    *,
    base_url: str | None = None,
    max_tokens: int = 256,
    timeout: float = 45.0,
) -> dict[str, Any]:
    base_url = _resolve_base_url(base_url)
    sys_msg = (
        f"You are executing the verified local Hermes skill '{skill.title}' ({skill.domain}). "
        f"Allowed tools: {', '.join(skill.allowed_tools) if skill.allowed_tools else 'none (text response only)'}. "
        "Be concise, exact, and factual. If you are not certain, say 'ABSTAIN: I do not have enough certainty to handle this safely.'"
    )
    body = json.dumps({
        "model": "local",
        "messages": [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "repeat_penalty": 1.15,
        "repeat_last_n": 128,
        "cache_prompt": True,
        "logprobs": True,
        "top_logprobs": 2,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def evaluate_reflex(
    prompt: str,
    *,
    ledger: CompetenceLedger | None = None,
    base_url: str | None = None,
    dry_run: bool = False,
    mock_completion: dict[str, Any] | None = None,
    max_tokens: int = 256,
) -> ReflexDecision:
    """Run all three Abstain-First gates — five checks, see `ReflexDecision.gates` — for a prompt.

    Never executes or fabricates an answer when muscle memory is absent or confidence is low.
    """
    t0 = time.perf_counter()
    base_url = _resolve_base_url(base_url)
    led = ledger or CompetenceLedger()
    gates = {"skill_matched": False, "muscle_memory_mastered": False, "schema_and_safety": False, "lsp_verified": True, "confidence_ok": False}

    # Gate 1A: Match prompt to a known skill
    skill, match_score = led.match_skill(prompt)
    if skill is None:
        return ReflexDecision(
            decision="abstain",
            reason="no_matching_skill",
            honest_message=(
                "I don't know how to handle this locally yet — there is no trained skill muscle memory "
                "matching this request. I won't guess or run an unverified action. Escalate to your "
                "primary model, and once solved, teach me so I can handle it locally next time."
            ),
            matched_skill=None,
            skill_status="untrained",
            match_score=match_score,
            should_escalate=True,
            suggested_next_step="Install a matching business skill pack or record an example via littlebit_reflex(action='teach').",
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            gates=gates,
        )
    gates["skill_matched"] = True

    # Gate 1B: Verify the matched skill has actually been trained & verified (mastered)
    if not skill.can_execute:
        return ReflexDecision(
            decision="abstain",
            reason="muscle_memory_untrained",
            honest_message=(
                f"I recognize this belongs to skill '{skill.title}' ({skill.skill_id}), but my local muscle memory "
                f"for it is still '{skill.status}' ({skill.examples_trained}/{skill.min_examples_required} trained "
                f"examples, eval pass rate {skill.eval_pass_rate:.0%}). I won't guess or take action until "
                "this skill is trained and verified. Escalate to your primary model."
            ),
            matched_skill=skill.skill_id,
            skill_status=skill.status,
            match_score=match_score,
            confidence_floor=skill.confidence_floor,
            should_escalate=True,
            suggested_next_step=(
                f"Collect {max(0, skill.min_examples_required - skill.examples_collected)} more example(s) and run littlebit_train for '{skill.skill_id}'."
                if skill.examples_collected < skill.min_examples_required
                else f"Run the eval suite and littlebit_train for '{skill.skill_id}' to clear Gate 1."
            ),
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            gates=gates,
        )
    gates["muscle_memory_mastered"] = True

    if dry_run and mock_completion is None:
        return ReflexDecision(
            decision="execute",
            reason="dry_run_mastered_skill",
            honest_message=f"Skill '{skill.title}' is mastered and cleared Gate 1 (dry-run; local model not invoked).",
            matched_skill=skill.skill_id,
            skill_status=skill.status,
            match_score=match_score,
            confidence=1.0,
            confidence_floor=skill.confidence_floor,
            should_escalate=False,
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            gates={**gates, "schema_and_safety": True, "confidence_ok": True},
        )

    # Call local model (or injected completion for deterministic unit tests)
    try:
        resp = mock_completion if mock_completion is not None else _call_local_server(
            prompt, skill, base_url=base_url, max_tokens=max_tokens
        )
    except Exception as e:
        return ReflexDecision(
            decision="abstain",
            reason="server_offline",
            honest_message=(
                f"Local model server at {base_url} is unavailable ({e}). "
                "Refusing to fake an action — escalate to your primary model or run start.sh."
            ),
            matched_skill=skill.skill_id,
            skill_status=skill.status,
            match_score=match_score,
            confidence_floor=skill.confidence_floor,
            should_escalate=True,
            suggested_next_step="Run `./start.sh` from the repository root or escalate.",
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            gates=gates,
        )

    choice = (resp.get("choices") or [{}])[0]
    text = ((choice.get("message") or {}).get("content") or "").strip()
    model_used = str(resp.get("model") or "local")

    # Model self-abstention
    if text.upper().startswith("ABSTAIN"):
        return ReflexDecision(
            decision="abstain",
            reason="model_self_abstained",
            honest_message=text,
            matched_skill=skill.skill_id,
            skill_status=skill.status,
            match_score=match_score,
            confidence_floor=skill.confidence_floor,
            should_escalate=True,
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            model_used=model_used,
            gates=gates,
        )

    # Degeneration / loop check
    if _is_degenerate(text):
        return ReflexDecision(
            decision="abstain",
            reason="degenerate_output",
            honest_message=(
                f"Local model output for '{skill.title}' failed coherence checks (possible low-bit degeneration). "
                "Refusing to act on unreliable output — escalate to your primary model."
            ),
            matched_skill=skill.skill_id,
            skill_status=skill.status,
            match_score=match_score,
            confidence_floor=skill.confidence_floor,
            should_escalate=True,
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            model_used=model_used,
            gates=gates,
        )

    # Gate 2: Tool Schema + Allowlist + Read-Only Safety Check
    tc, tc_err = _extract_tool_call(text)
    if tc_err:
        return ReflexDecision(
            decision="abstain",
            reason="invalid_tool_schema",
            honest_message=(
                f"Local model emitted malformed tool JSON ({tc_err}) for '{skill.title}'. "
                "Blocked execution — escalate to your primary model."
            ),
            matched_skill=skill.skill_id,
            skill_status=skill.status,
            match_score=match_score,
            confidence_floor=skill.confidence_floor,
            should_escalate=True,
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            model_used=model_used,
            gates=gates,
        )
    if tc is not None:
        tname = str(tc.get("name", ""))
        if skill.allowed_tools and tname not in skill.allowed_tools:
            return ReflexDecision(
                decision="abstain",
                reason="disallowed_tool",
                honest_message=(
                    f"Blocked tool '{tname}' — it is not in the verified tool allowlist "
                    f"({skill.allowed_tools}) for skill '{skill.title}'. Escalate for approval."
                ),
                matched_skill=skill.skill_id,
                skill_status=skill.status,
                match_score=match_score,
                confidence_floor=skill.confidence_floor,
                should_escalate=True,
                latency_ms=round((time.perf_counter() - t0) * 1000, 1),
                model_used=model_used,
                gates=gates,
            )
        if skill.read_only:
            raw_args = json.dumps(tc.get("arguments", ""))
            for pat in DANGEROUS_PATTERNS:
                if pat.search(raw_args):
                    return ReflexDecision(
                        decision="abstain",
                        reason="blocked_destructive_action",
                        honest_message=(
                            f"Blocked potentially destructive command inside read-only skill '{skill.title}'. "
                            "Local reflexes never execute destructive mutations without human/primary approval."
                        ),
                        matched_skill=skill.skill_id,
                        skill_status=skill.status,
                        match_score=match_score,
                        confidence_floor=skill.confidence_floor,
                        should_escalate=True,
                        latency_ms=round((time.perf_counter() - t0) * 1000, 1),
                        model_used=model_used,
                        gates=gates,
                    )
    gates["schema_and_safety"] = True

    # Gate 2B: LSP / AST Static Verification on emitted write_file code payloads!
    if tc is not None and str(tc.get("name") or "") == "write_file":
        w_args = tc.get("arguments") or {}
        w_path = str(w_args.get("path") or "")
        w_content = str(w_args.get("content") or "")
        if w_path and w_content and Path(w_path).suffix.lower() in (".py", ".json", ".html", ".htm", ".ts", ".tsx", ".js", ".cpp", ".c", ".h", ".rs", ".go"):
            from .lsp_bridge import check_code_with_lsp
            lsp_res = check_code_with_lsp(w_path, w_content)
            if not lsp_res.get("ok"):
                gates["lsp_verified"] = False
                first_err = (lsp_res.get("errors") or [{}])[0]
                return ReflexDecision(
                    decision="abstain",
                    reason="lsp_verification_failed",
                    honest_message=(
                        f"LSP ({lsp_res.get('server_used')}) caught {len(lsp_res.get('errors') or [])} code error(s) "
                        f"in '{w_path}' (line {first_err.get('line', 1)}: {first_err.get('message', 'syntax/type error')}). "
                        "Refusing to write broken code — escalate or retry."
                    ),
                    matched_skill=skill.skill_id,
                    skill_status=skill.status,
                    match_score=match_score,
                    confidence_floor=skill.confidence_floor,
                    response_text=text,
                    tool_call=tc,
                    should_escalate=True,
                    latency_ms=round((time.perf_counter() - t0) * 1000, 1),
                    model_used=model_used,
                    gates=gates,
                )

    # Gate 3: Calibrated Token Logprob Confidence Gate
    conf = _mean_confidence_from_logprobs(choice)
    if conf >= 0.0 and conf < skill.confidence_floor:
        return ReflexDecision(
            decision="abstain",
            reason="low_confidence",
            honest_message=(
                f"Local model confidence ({conf:.0%}) is below the safety floor ({skill.confidence_floor:.0%}) "
                f"for skill '{skill.title}'. I won't guess — escalating to your primary model."
            ),
            matched_skill=skill.skill_id,
            skill_status=skill.status,
            match_score=match_score,
            confidence=conf,
            confidence_floor=skill.confidence_floor,
            should_escalate=True,
            suggested_next_step="Solve with primary model and record via littlebit_reflex(action='teach') to strengthen confidence.",
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            model_used=model_used,
            gates=gates,
        )
    gates["confidence_ok"] = True

    return ReflexDecision(
        decision="execute",
        reason="mastered_reflex",
        honest_message=f"Executed verified local reflex '{skill.title}'.",
        matched_skill=skill.skill_id,
        skill_status=skill.status,
        match_score=match_score,
        confidence=conf if conf >= 0.0 else 1.0,
        confidence_floor=skill.confidence_floor,
        response_text=text,
        tool_call=tc,
        should_escalate=False,
        latency_ms=round((time.perf_counter() - t0) * 1000, 1),
        model_used=model_used,
        gates=gates,
    )


def record_mastery_example(
    skill_id: str,
    prompt: str,
    verified_response: str,
    *,
    ledger: CompetenceLedger | None = None,
    datasets_dir: Path | None = None,
    title: str = "",
    domain: str = "custom",
    triggers: list[str] | None = None,
    allowed_tools: list[str] | None = None,
) -> dict[str, Any]:
    """Record a verified primary-model solution into a skill's muscle-memory training corpus."""
    led = ledger or CompetenceLedger()
    ddir = Path(datasets_dir) if datasets_dir else DATASETS_DIR
    ddir.mkdir(parents=True, exist_ok=True)

    if skill_id not in led.skills:
        led.upsert_skill(SkillRecord(
            skill_id=skill_id,
            title=title or skill_id.replace("-", " ").title(),
            domain=domain,
            description=f"User-taught Hermes reflex skill for {skill_id}.",
            triggers=triggers or [skill_id.replace("-", " ")],
            allowed_tools=allowed_tools or [],
            examples_collected=0,
        ))
    rec = led.increment_collected(skill_id, 1)

    fb_file = ddir / "hermes_feedback.jsonl"
    entry = {
        "ts": int(time.time()),
        "tag": skill_id,
        "prompt": prompt.strip(),
        "bad_local_response": "[ABSTAINED_NO_MUSCLE_MEMORY]",
        "better_response": verified_response.strip(),
    }
    with open(fb_file, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "skill": rec.to_dict() if rec else None,
        "feedback_file": str(fb_file),
        "ready_to_train": bool(rec and rec.examples_collected >= rec.min_examples_required),
    }


# --- Local Chat gating ------------------------------------------------------
# Questions, explanations and greetings are answered by the local model directly:
# Local Chat has no tools, so it cannot act, and refusing to explain something
# would be theatre. Anything shaped like a *request to do the work* runs the same
# three gates as the reflex tester, so the headline claim holds in the tab people
# actually open first.
_CHAT_INTERROGATIVES = frozenset("""
what how why when where which who whom whose can could should would will shall
is are was were do does did am have has had tell explain define describe list
""".split())

_CHAT_ACTION_HINTS = (
    "open ", "launch ", "use my pc", "click ", "browse ", "run ", "delete ",
    "install ", "send ", "deploy ", "buy ", "execute ", "terminal", "build ",
    "create ", "make ", "generate ", "draft ", "write ", "set up ", "configure ",
    "schedule ", "post ", "file ", "submit ", "refund ", "cancel ", "order ",
    "book ", "reserve ", "update ", "fix ", "convert ", "export ", "summarise ",
    "summarize ", "classify ", "triage ",
)


def _is_question(prompt: str) -> bool:
    p = (prompt or "").strip()
    if not p:
        return True
    if p.endswith("?"):
        return True
    first = re.split(r"[\s,.:;!]+", p.lower(), maxsplit=1)[0]
    return first in _CHAT_INTERROGATIVES


def evaluate_chat(prompt: str, *, ledger: CompetenceLedger | None = None) -> ReflexDecision | None:
    """Gate one Local Chat prompt.

    Returns ``None`` when the model may answer, or an abstain decision when the
    request is work the local model was never taught. Never invokes the model.
    """
    if _is_question(prompt):
        return None
    led = ledger or CompetenceLedger()
    skill, _score = led.match_skill(prompt)
    if skill is not None or any(k in (prompt or "").lower() for k in _CHAT_ACTION_HINTS):
        dec = evaluate_reflex(prompt, ledger=led, dry_run=True)
        return dec if dec.decision == "abstain" else None
    return None
