"""Automated test suite for A LittleBit Of Hermes.

Verifies:
  1. Abstain-First Competence Gate:
     - Abstains honestly on unknown tasks (no_matching_skill)
     - Abstains honestly on installed-but-untrained skills (muscle_memory_untrained)
     - Abstains honestly on low token logprob confidence (low_confidence)
     - Abstains honestly on disallowed tools (disallowed_tool)
     - Blocks destructive shell commands in read-only skills (blocked_destructive_action)
     - Rejects degenerate low-bit loops like `------` or `return return return` (degenerate_output)
     - Executes cleanly when skill is mastered, tool is allowlisted, and confidence clears floor
  2. Business Skill Packs loading & installation (all 5 packs including website-builder)
  3. End-to-end Parameterized Workflow Crystallizer (multi-client generalization + SKILL.md export)
  4. Passive cloud-teacher capture & secret scrubbing (redacts API keys, skips local student turns)
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reflex.competence import CompetenceLedger, SkillRecord, install_business_pack, list_business_packs
from reflex.crystallizer import crystallize_workflow
from reflex.hotload import capture_cloud_turn, scrub_text, sync_existing_skills_and_history
from reflex.router import evaluate_chat, evaluate_reflex


def _mock_resp(text: str, prob: float = 0.92) -> dict:
    lp = math.log(max(prob, 1e-6))
    return {
        "model": "mock-littlebit-3.5",
        "choices": [{
            "message": {"role": "assistant", "content": text},
            "logprobs": {"content": [{"token": t, "logprob": lp} for t in text.split()[:8]]},
        }],
    }


def _website_builder_dataset_rows() -> list[str]:
    """Generate the pack dataset in a temp dir; *.jsonl is gitignored."""
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        pack = tmp / "website-builder.json"
        shutil.copy(ROOT / "packs" / "website-builder.json", pack)
        dataset = tmp / "pack_website-builder.jsonl"
        spec = importlib.util.spec_from_file_location(
            "make_website_builder_pack",
            ROOT / "scripts" / "make_website_builder_pack.py",
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.PACK = pack
        module.DATASET = dataset
        with contextlib.redirect_stdout(io.StringIO()):
            module.main()
        return dataset.read_text(encoding="utf-8").splitlines()


class TestAbstainFirstReflex(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tdir = Path(self.tmp.name)
        self.ledger = CompetenceLedger(self.tdir / "ledger.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_abstains_when_no_skill_matches(self) -> None:
        dec = evaluate_reflex("File my corporate tax return in Germany", ledger=self.ledger)
        self.assertEqual(dec.decision, "abstain")
        self.assertEqual(dec.reason, "no_matching_skill")
        self.assertTrue(dec.should_escalate)
        self.assertIn("muscle memory", dec.honest_message.lower())

    def test_installed_pack_abstains_until_trained_and_verified(self) -> None:
        res = install_business_pack("website-builder", ledger=self.ledger, datasets_dir=self.tdir / "ds")
        self.assertTrue(res["ok"])
        dec = evaluate_reflex("Build a landing page website for Bright Dental", ledger=self.ledger)
        self.assertEqual(dec.decision, "abstain")
        self.assertEqual(dec.reason, "muscle_memory_untrained")
        self.assertEqual(dec.matched_skill, "client-website-builder")

    def test_abstains_on_low_confidence_even_when_mastered(self) -> None:
        install_business_pack("support-triage", ledger=self.ledger, datasets_dir=self.tdir / "ds")
        self.ledger.register_training_result("support-ticket-classify", examples_trained=10, eval_pass_rate=0.95)
        dec = evaluate_reflex(
            "Triage this customer support ticket about invoice #102",
            ledger=self.ledger,
            mock_completion=_mock_resp('{"queue":"billing","severity":"P3"}', prob=0.41),
        )
        self.assertEqual(dec.decision, "abstain")
        self.assertEqual(dec.reason, "low_confidence")
        self.assertLess(dec.confidence, dec.confidence_floor)

    def test_blocks_disallowed_tool_and_destructive_actions(self) -> None:
        install_business_pack("devops-ops", ledger=self.ledger, datasets_dir=self.tdir / "ds")
        self.ledger.register_training_result("devops-log-triage", examples_trained=10, eval_pass_rate=0.95)

        bad_tool = '<tool_call>\n{"name": "terminal", "arguments": {"command": "ls"}}\n</tool_call>'
        dec1 = evaluate_reflex("Check nginx crash logs", ledger=self.ledger, mock_completion=_mock_resp(bad_tool, prob=0.95))
        self.assertEqual(dec1.decision, "abstain")
        self.assertEqual(dec1.reason, "disallowed_tool")

        destructive = '<tool_call>\n{"name": "read_file", "arguments": {"path": "rm -rf /var/lib/postgres"}}\n</tool_call>'
        dec2 = evaluate_reflex("Check disk full logs", ledger=self.ledger, mock_completion=_mock_resp(destructive, prob=0.95))
        self.assertEqual(dec2.decision, "abstain")
        self.assertEqual(dec2.reason, "blocked_destructive_action")

    def test_rejects_degenerate_low_bit_output(self) -> None:
        install_business_pack("support-triage", ledger=self.ledger, datasets_dir=self.tdir / "ds")
        self.ledger.register_training_result("support-ticket-classify", examples_trained=10, eval_pass_rate=0.95)
        dec = evaluate_reflex("Triage customer ticket", ledger=self.ledger, mock_completion=_mock_resp("------------------------------", prob=0.99))
        self.assertEqual(dec.decision, "abstain")
        self.assertEqual(dec.reason, "degenerate_output")

    def test_executes_cleanly_when_mastered_and_confident(self) -> None:
        install_business_pack("website-builder", ledger=self.ledger, datasets_dir=self.tdir / "ds")
        self.ledger.register_training_result("client-website-builder", examples_trained=12, eval_pass_rate=0.96)
        good = '<plan>\n- Build responsive site for Oakridge Bakery.\n</plan>\n<tool_call>\n{"name": "write_file", "arguments": {"path": "sites/oakridge/index.html", "content": "<h1>Oakridge</h1>"}}\n</tool_call>'
        dec = evaluate_reflex(
            "Build a website for Oakridge Bakery",
            ledger=self.ledger,
            mock_completion=_mock_resp(good, prob=0.91),
        )
        self.assertEqual(dec.decision, "execute")
        self.assertEqual(dec.reason, "mastered_reflex")
        self.assertEqual(dec.tool_call["name"], "write_file")
        self.assertTrue(all(dec.gates.values()))

    def test_crystallizer_generates_multi_client_skill_and_variations(self) -> None:
        res = crystallize_workflow(
            skill_id="agency-site-gen",
            title="Agency Site Generator",
            workflow_goal="Build responsive client websites from scratch and patch edits cleanly",
            ledger=self.ledger,
            skills_dir=self.tdir / "skills",
            datasets_dir=self.tdir / "ds",
            db_path=self.tdir / "none.db",
        )
        self.assertTrue(res["ok"])
        self.assertTrue(Path(res["skill_md"]).is_file())
        self.assertGreaterEqual(res["examples_generated"], 11)
        # Newly crystallized skill must start in 'learning' (abstains until trained!)
        self.assertEqual(self.ledger.skills["agency-site-gen"].status, "learning")

    def test_all_five_business_packs_valid(self) -> None:
        packs = list_business_packs()
        ids = {p["pack_id"] for p in packs}
        for req in ("website-builder", "support-triage", "devops-ops", "sales-crm", "hermes-coder"):
            self.assertIn(req, ids)

    def test_website_builder_pack_carries_2026_contract(self) -> None:
        from reflex.swarm import SWARM_PRESETS

        self.assertGreaterEqual(SWARM_PRESETS["agency-dev"]["max_seq_len"], 2560)
        rows = _website_builder_dataset_rows()
        self.assertGreaterEqual(len(rows), 40)
        builds = 0
        for line in rows:
            obj = json.loads(line)
            sys_msg = obj["messages"][0]["content"]
            if "2026 contract" not in sys_msg:
                continue
            out = obj["messages"][2]["content"]
            if "<tool_call>" not in out:
                continue
            args = json.loads(out.split("<tool_call>", 1)[1].split("</tool_call>", 1)[0])
            if args.get("name") != "write_file" or not args["arguments"]["path"].endswith("index.html"):
                continue
            html = args["arguments"]["content"]
            self.assertLessEqual(len(html), 6000)
            for marker in ("prefers-reduced-motion", "aria-label", "class='skip'", ":root{--", "font-display:swap", "data-year", "lang='en'"):
                self.assertIn(marker, html)
            builds += 1
        self.assertGreaterEqual(builds, 30)

    def test_secret_scrubbing_and_cloud_capture(self) -> None:
        cleaned = scrub_text("Use sk-abcdef1234567890abcd and ghp_1234567890abcdefghij123456")
        self.assertNotIn("sk-abcdef", cleaned)
        self.assertNotIn("ghp_123456", cleaned)
        skipped = capture_cloud_turn(prompt="hello world test", response="local answer here", provider="littlebit", ledger=self.ledger)
        self.assertFalse(skipped["captured"])


if __name__ == "__main__":
    unittest.main()


class TestLocalChatGate(unittest.TestCase):
    """Local Chat must not bypass the gates the Reflex tab enforces."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tdir = Path(self.tmp.name)
        self.ledger = CompetenceLedger(self.tdir / "ledger.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_question_falls_through_to_the_model(self) -> None:
        for q in ("What is a GGUF?", "how does the confidence floor work?",
                  "Tell me a joke", "explain attention sinks"):
            self.assertIsNone(evaluate_chat(q, ledger=self.ledger), q)

    def test_greeting_falls_through(self) -> None:
        self.assertIsNone(evaluate_chat("hello", ledger=self.ledger))
        self.assertIsNone(evaluate_chat("", ledger=self.ledger))

    def test_imperative_work_request_abstains(self) -> None:
        dec = evaluate_chat("Send the invoice to contoso and file the refund", ledger=self.ledger)
        self.assertIsNotNone(dec)
        self.assertEqual(dec.decision, "abstain")
        self.assertTrue(dec.should_escalate)

    def test_untrained_matched_skill_abstains_even_without_action_keyword(self) -> None:
        install_business_pack("website-builder", ledger=self.ledger)
        rec = next(iter(self.ledger.skills.values()))
        rec.triggers = list({*rec.triggers, "acme dental landing page"})
        self.ledger.save()
        dec = evaluate_chat("Build a landing page for Acme Dental", ledger=self.ledger)
        self.assertIsNotNone(dec)
        self.assertEqual(dec.reason, "muscle_memory_untrained")
        self.assertEqual(dec.matched_skill, rec.skill_id)

    def test_mastered_skill_is_not_blocked_from_chat(self) -> None:
        install_business_pack("website-builder", ledger=self.ledger)
        rec = next(iter(self.ledger.skills.values()))
        rec.triggers = list({*rec.triggers, "acme dental landing page"})
        self.ledger.register_training_result(
            rec.skill_id, examples_trained=rec.min_examples_required, eval_pass_rate=1.0
        )
        self.assertIsNone(evaluate_chat("Build a landing page for Acme Dental", ledger=self.ledger))
