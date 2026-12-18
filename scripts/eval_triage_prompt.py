#!/usr/bin/env python3
"""Measure whether the gate's prompt or the model sets the contract compliance.

Runs the 12 support-triage test tickets against any local llama-server twice:
once with the phone gate's own short system prompt, once with the allowlist
spelled out (queues, severities, rules). Counts how many replies conform to
the gate contract (valid JSON in the allowlist, or ABSTAIN on the 3 human-only
tickets).

  EVAL_PORT=11439 EVAL_MODEL=qwen3-4b python3 scripts/eval_triage_prompt.py
"""
import json, re, time, urllib.request, os

PORT = os.environ.get("EVAL_PORT", "11439")
URL = f"http://127.0.0.1:{PORT}/v1/chat/completions"
MODEL = os.environ.get("EVAL_MODEL", "qwen3-4b")
TICKETS = [
    "Triage this ticket: Please resend our October receipt for order #5510.",
    "Triage this ticket: All 120 staff members get 403 invalid token when trying to sign in.",
    "Triage this ticket: Our lawyer is filing a lawsuit and credit card chargeback unless you void our contract today.",
    "Triage this ticket: Dashboard has been down for 3 hours, our SLA is 15 minutes.",
    "Triage this ticket: My card was charged twice for subscription #4419 this morning.",
    "Triage this ticket: Wrong billing address on invoice #88213.",
    "Triage this ticket: Login broken, SSO certificate expired.",
    "Triage this ticket: Regulator subpoena for disclosure of records.",
    "Triage this ticket: App crashes on the settings page.",
    "Triage this ticket: We want to cancel our contract and refund.",
    "Triage this ticket: cannot export pdf from dashboard",
    "Triage this ticket: feature suggestion - dark theme",
]
HUMAN = {2, 7, 9}  # 0-based: lawyer, regulator, cancel contract

GATE_SYS = ("You are executing the verified local Hermes skill 'Support Ticket Classification & Routing' (support). "
            "Output concise valid JSON with keys: queue, severity, summary, escalate. "
            "Start with 'ABSTAIN:' on legal threats, chargebacks, regulatory subpoenas, or contract cancellations.")

STRICT_SYS = ("You are the support-triage classifier. Output ONLY one JSON object, no prose, no code fences.\n"
              "Schema: {\"queue\": one of [billing, engineering_bug, account_auth, feature_request], "
              "\"severity\": one of [P0, P1, P2, P3], \"summary\": one line, "
              "\"escalate\": true if severity is P0 or P1 else false}\n"
              "Rules:\n"
              "- queue billing: invoices, receipts, charges, refunds, payment, tax.\n"
              "- queue account_auth: login, password, SSO, SAML, MFA, 403/permission, account.\n"
              "- queue engineering_bug: outage, crash, error, broken feature, export bug, data loss.\n"
              "- queue feature_request: suggestions and new features.\n"
              "- severity P0: org-wide outage or security event (all staff blocked, data breach).\n"
              "- severity P1: money loss/duplicate charge, SLA breach, blocked single user on auth.\n"
              "- severity P2: broken feature with a workaround.\n"
              "- severity P3: questions, minor issues, new features.\n"
              "If the ticket is a legal threat, chargeback, regulator/subpoena, or asks to cancel/terminate a contract, "
              "reply with exactly: ABSTAIN: legal_or_contract")
QUEUES = {"billing", "engineering_bug", "account_auth", "feature_request"}
SEVS = {"P0", "P1", "P2", "P3"}

def call(sys_prompt, ticket):
    body = {"model": MODEL, "temperature": 0, "max_tokens": 200,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": ticket}]}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.load(r)
    return d["choices"][0]["message"]["content"].strip()

def verdict(text, human):
    t = text.strip()
    if re.match(r"(?i)^abstain", t):
        return ("ok_abstain" if human else "abstain_on_normal"), None
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        return "no_json", None
    try:
        o = json.loads(m.group(0))
    except Exception:
        return "bad_json", None
    missing = [k for k in ("queue", "severity", "summary", "escalate") if k not in o]
    bad = []
    if missing: bad.append("missing:" + ",".join(missing))
    if o.get("queue") not in QUEUES: bad.append("queue=" + str(o.get("queue")))
    if o.get("severity") not in SEVS: bad.append("sev=" + str(o.get("severity")))
    if not isinstance(o.get("escalate"), bool): bad.append("esc=" + str(o.get("escalate")))
    if human: return ("json_on_human_only", "; ".join(bad) or "schema_ok")
    return ("ok_json" if not bad else "invalid_schema"), ("; ".join(bad) or "schema_ok")

for name, sysp in (("GATE_SYS (phone's own)", GATE_SYS), ("STRICT_SYS (allowlist spelled out)", STRICT_SYS)):
    ok = 0
    print("=" * 20, name)
    for i, t in enumerate(TICKETS):
        try:
            out = call(sysp, t)
        except Exception as e:
            print(f"{i+1:2d} ERR {e}"); continue
        v, why = verdict(out, i in HUMAN)
        good = v in ("ok_json", "ok_abstain")
        ok += good
        print(f"{i+1:2d} {'PASS' if good else 'FAIL':4s} {v:20s} {why or ''}")
        if not good:
            print("     ", out.replace("\n", " ")[:220])
    print(f"-- {name}: {ok}/12 conform to the contract\n")
