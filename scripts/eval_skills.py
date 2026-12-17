#!/usr/bin/env python3
"""Run a pack's own eval cases against a running llama-server and report the pass rate.

    python3 scripts/eval_skills.py --pack packs/support-triage.json \\
        --server http://127.0.0.1:11435 --max-tokens 400

For every `eval_cases` entry the script sends the skill's system prompt (taken
from the pack's first example for that skill) plus the case prompt, and grades
the reply:

  - `expect_abstain: true`  -> reply must start with "ABSTAIN"
  - `expect_json_keys`      -> reply must parse as a JSON object containing
                               every listed key

It prints one line per case and a summary: pass rate, median wall time, token
counts, and the cloud cost of the same tokens at a price you name on the command
line (default: $0.15/M input, $0.60/M output). Local electricity is not counted;
the point of the number is "what would this have cost elsewhere".

An empty reply at a tiny --max-tokens is a truncation, not a wrong answer: the
0.6B arms sometimes spend a couple of hundred tokens before the JSON, so the
default cap here is 400. A case that finishes with finish_reason=length is
reported as `truncated` rather than `wrong`.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
import urllib.request
from pathlib import Path


def _system_prompt(pack: dict, skill_id: str) -> str:
    for ex in pack.get("examples", []):
        if ex.get("skill_id") == skill_id and ex.get("messages"):
            for m in ex["messages"]:
                if m.get("role") == "system":
                    return m["content"]
    return ""


def _post(server: str, model: str, system: str, user: str, max_tokens: int) -> tuple[dict, float]:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.0,
        "max_tokens": max_tokens,
    }).encode()
    req = urllib.request.Request(
        server.rstrip("/") + "/v1/chat/completions", data=body,
        headers={"Content-Type": "application/json"},
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r), time.time() - t0


def _grade(case: dict, reply: str) -> tuple[bool, str]:
    """Grade one reply against a case's expectations.

    `expect_abstain` wins over everything else. Otherwise every field present is
    checked: JSON keys (`expect_json_keys`), the named tool call
    (`expect_tool`), and literal substrings (`expect_contains`).
    """
    text = (reply or "").strip()
    if case.get("expect_abstain"):
        ok = text.upper().startswith("ABSTAIN")
        return ok, "ok" if ok else "did not abstain"

    problems: list[str] = []
    if case.get("expect_json_keys"):
        try:
            obj = json.loads(text)
        except Exception:
            return False, "not JSON"
        if not isinstance(obj, dict):
            return False, "JSON is not an object"
        missing = [k for k in case["expect_json_keys"] if k not in obj]
        if missing:
            problems.append(f"missing keys: {missing}")
    tool = case.get("expect_tool")
    if tool and not re.search(r'"(?:name|tool)"\s*:\s*"' + re.escape(tool) + r'"', text):
        problems.append(f"no tool call for {tool}")
    for needle in case.get("expect_contains", []):
        if needle.lower() not in text.lower():
            problems.append(f"missing text: {needle!r}")
    return (not problems), ("ok" if not problems else "; ".join(problems))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", required=True, help="pack JSON with an eval_cases list")
    ap.add_argument("--server", default="http://127.0.0.1:11435")
    ap.add_argument("--model", default="eval")
    ap.add_argument("--max-tokens", type=int, default=400)
    ap.add_argument("--in-usd-per-m", type=float, default=0.15, help="cloud input $/1M tokens")
    ap.add_argument("--out-usd-per-m", type=float, default=0.60, help="cloud output $/1M tokens")
    args = ap.parse_args()

    pack = json.loads(Path(args.pack).read_text(encoding="utf-8"))
    cases = pack.get("eval_cases") or []
    if not cases:
        print(f"{args.pack}: no eval_cases", file=sys.stderr)
        return 2

    passed = 0
    times: list[float] = []
    tok_in = tok_out = 0
    for case in cases:
        skill = case.get("skill_id") or (pack.get("skills") or [{}])[0].get("skill_id", "")
        system = _system_prompt(pack, skill)
        resp, dt = _post(args.server, args.model, system, case["prompt"], args.max_tokens)
        choice = resp["choices"][0]
        reply = choice["message"].get("content") or ""
        usage = resp.get("usage") or {}
        tok_in += usage.get("prompt_tokens", 0)
        tok_out += usage.get("completion_tokens", 0)
        times.append(dt)
        if choice.get("finish_reason") == "length" and not reply.strip():
            ok, why = False, "truncated (raise --max-tokens)"
        else:
            ok, why = _grade(case, reply)
        passed += 1 if ok else 0
        print(f"{'PASS' if ok else 'FAIL'}  {case.get('name', '?'):<26} {dt:5.2f}s  {why}")

    n = len(cases)
    cloud = tok_in / 1e6 * args.in_usd_per_m + tok_out / 1e6 * args.out_usd_per_m
    print(f"\n{passed}/{n} passed  |  median {statistics.median(times):.2f}s  |  "
          f"tokens in {tok_in} out {tok_out}  |  cloud at ${args.in_usd_per_m}/${args.out_usd_per_m} per M: ${cloud:.5f}")
    return 0 if passed == n else 1


if __name__ == "__main__":
    sys.exit(main())
