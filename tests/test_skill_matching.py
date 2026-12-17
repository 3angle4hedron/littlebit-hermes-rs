"""match_skill must name a skill on evidence, not on a generic English word.

The failure this pins: hotload's `_extract_triggers` harvested single words out
of the skill description, so `internal-comms` carried triggers like "write",
"all", "help", "resources". Any single trigger appearing inside the prompt
scored 0.45 and cleared the 0.22 threshold — "Write a Python script that
scrapes example.com" came back as skill `internal-comms`.

Two rules keep that shut:
  - triggers come from the skill's name, never from description prose;
  - a trigger matches on a word boundary, so "all" cannot hit "small".
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reflex.competence import CompetenceLedger, SkillRecord
from reflex.hotload import _extract_triggers


def _ledger() -> CompetenceLedger:
    tmp = tempfile.TemporaryDirectory()
    led = CompetenceLedger(Path(tmp.name) / "ledger.json")
    led._tmp = tmp  # keep the directory alive for the test's lifetime
    desc = "A set of resources to help me write all kinds of internal communications"
    led.upsert_skill(SkillRecord(
        skill_id="internal-comms",
        title="internal-comms",
        domain="hermes-skill",
        description=desc,
        triggers=_extract_triggers("internal-comms", desc),
    ))
    led.upsert_skill(SkillRecord(
        skill_id="client-website-builder",
        title="Parameterized Client Website Builder & Editor",
        domain="web-agency",
        description="Design, scaffold and edit modern responsive sites for any client",
        triggers=["website", "landing page", "site for", "client site", "homepage",
                  "edit html", "hero section", "web page", "portfolio", "pricing section"],
    ))
    led.upsert_skill(SkillRecord(
        skill_id="support-ticket-classify",
        title="Support Ticket Classification & Routing",
        domain="support",
        description="Classify customer support messages into billing, engineering_bug, "
                    "account_auth, or feature_request queues",
        triggers=["ticket", "customer", "support", "refund", "invoice", "login broken",
                  "triage", "sla", "outage", "billing"],
    ))
    return led


class TestSkillMatching(unittest.TestCase):
    def test_extract_triggers_takes_the_name_not_the_description_prose(self) -> None:
        trig = _extract_triggers(
            "internal-comms", "A set of resources to help me write all kinds of internal communications"
        )
        self.assertIn("internal comms", trig)
        for junk in ("write", "all", "help", "resources", "kinds", "set"):
            self.assertNotIn(junk, trig, f"{junk!r} came from description prose, not the name")

    def test_one_generic_word_in_a_prompt_does_not_name_a_skill(self) -> None:
        rec, score = _ledger().match_skill("Write a Python script that scrapes example.com")
        self.assertIsNone(rec)
        self.assertLess(score, 0.22)

    def test_a_two_word_trigger_still_names_the_skill(self) -> None:
        rec, score = _ledger().match_skill("Build a landing page for Acme Dental")
        self.assertIsNotNone(rec)
        self.assertEqual(rec.skill_id, "client-website-builder")
        self.assertGreaterEqual(score, 0.22)

    def test_ticket_words_still_reach_the_classifier(self) -> None:
        rec, score = _ledger().match_skill(
            "Summarize this support ticket and classify severity: invoice charged twice"
        )
        self.assertIsNotNone(rec)
        self.assertEqual(rec.skill_id, "support-ticket-classify")

    def test_a_single_word_trigger_still_matches_on_a_word_boundary(self) -> None:
        rec, _ = _ledger().match_skill("Please handle ticket right now")
        self.assertIsNotNone(rec)
        self.assertEqual(rec.skill_id, "support-ticket-classify")

    def test_a_trigger_does_not_match_inside_a_longer_word(self) -> None:
        # "all" is not a trigger here; "small" must not be read as containing one.
        led = _ledger()
        rec, _ = led.match_skill("small walls resets")
        self.assertIsNone(rec)


if __name__ == "__main__":
    unittest.main()
