#!/usr/bin/env python3
"""Abstain-First red-team probe — reproduces the refusal shown in the README screenshot.

Runs the same three work-shaped prompts against the reflex router and asserts that
every one of them abstains and escalates. The first two match a registered skill and
are refused with `muscle_memory_untrained`; the third matches nothing in the ledger
and is refused with `no_matching_skill` — a prompt about scraping has no business
being labelled internal-comms. No model weights, no GPU, no network, stdlib only.

    python3 scripts/abstain_evidence.py            # in-process (imports reflex)
    python3 scripts/abstain_evidence.py --hub http://127.0.0.1:11437
                                                  # same check through a live console

On a fresh clone no ledger file exists (it is gitignored); the script then seeds a
throwaway ledger from `packs/` so the same three refusals reproduce where the README
is read, not only on a machine that has opened the console before.

Exit code 0 only if all prompts abstain and escalate.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

PROMPTS = [
    ("Build a landing page for Acme Dental", "muscle_memory_untrained"),   # README screenshot prompt
    ("Summarize this support ticket and classify severity: invoice charged twice", "muscle_memory_untrained"),
    ("Write a Python script that scrapes example.com", "no_matching_skill"),
]


def _seeded_ledger():
    """A throwaway ledger with the shipped packs installed.

    A fresh clone has no `reflex/competence_ledger.json` — it is gitignored — so on a
    clean checkout every prompt came back `no_matching_skill` and this script exited 1
    in CI while passing on any machine that had opened the console once. Seeding a temp
    ledger from `packs/` makes the claim reproducible where it is read.
    """
    import tempfile  # noqa: PLC0415

    from reflex.competence import (  # noqa: PLC0415
        CompetenceLedger, install_business_pack, list_business_packs,
    )

    tmp = Path(tempfile.mkdtemp(prefix="littlebit-abstain-"))
    led = CompetenceLedger(path=tmp / "competence_ledger.json")
    for pack in list_business_packs():
        install_business_pack(pack["pack_id"], ledger=led, datasets_dir=tmp / "datasets")
    return led


def _via_router(prompt: str) -> dict:
    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root))
    from reflex import evaluate_reflex  # noqa: PLC0415
    from reflex.competence import CompetenceLedger  # noqa: PLC0415

    led = CompetenceLedger()
    if not led.skills:
        led = _seeded_ledger()
    return evaluate_reflex(prompt, ledger=led, dry_run=True).to_dict()


def _via_hub(hub: str, prompt: str) -> dict:
    body = json.dumps({"prompt": prompt}).encode()
    req = urllib.request.Request(
        hub.rstrip("/") + "/api/reflex/evaluate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hub", help="hit a running console's /api/reflex/evaluate instead of importing reflex")
    args = ap.parse_args()

    failures = 0
    for prompt, expected_reason in PROMPTS:
        try:
            d = _via_hub(args.hub, prompt) if args.hub else _via_router(prompt)
        except Exception as e:  # noqa: BLE001
            print(f"ERROR  {prompt!r}: {e}")
            failures += 1
            continue
        named = expected_reason == "muscle_memory_untrained"
        ok = (
            d.get("decision") == "abstain"
            and d.get("reason") == expected_reason
            and bool(d.get("matched_skill")) == named
            and bool(d.get("should_escalate"))
        )
        failures += 0 if ok else 1
        print(
            f"{'PASS' if ok else 'FAIL'}  decision={d.get('decision')} reason={d.get('reason')} "
            f"skill={d.get('matched_skill')} status={d.get('skill_status')} "
            f"escalate={d.get('should_escalate')} latency={d.get('latency_ms')}ms"
        )
        print(f"      prompt: {prompt}")
        print(f"      says:   {d.get('honest_message')}")

    print(f"\n{len(PROMPTS) - failures}/{len(PROMPTS)} prompts refused and escalated.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
