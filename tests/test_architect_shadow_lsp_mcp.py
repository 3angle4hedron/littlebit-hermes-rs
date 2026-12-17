"""Comprehensive tests for Model Architect, Shadow Mode, Real Auto-Eval, Skill Shop, Pack Studio, LSP Gate, and MCP Bridge."""
from __future__ import annotations

import json
import math
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "hub"), str(ROOT / "littlebit3")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from packs.builder import create_custom_pack, list_pack_templates, verify_all_packs
from reflex.architect import plan_model_for_goal
from reflex.competence import CompetenceLedger, install_business_pack
from reflex.evaluator import evaluate_skill_live
from reflex.lsp_bridge import check_code_with_lsp, detect_lsp_servers
from reflex.mcp_bridge import introspect_mcp_to_pack, list_mcp_server_tools, validate_mcp_tool_call
from reflex.router import evaluate_reflex
from reflex.shadow import run_shadow_comparison, set_shadow_mode
from reflex.skill_shop import inspect_and_stage_skill, parse_skill_shop_table
import trainer


def _mock_resp(text: str, prob: float = 0.94) -> dict:
    lp = math.log(max(prob, 1e-6))
    return {
        "model": "mock-local",
        "choices": [{
            "message": {"role": "assistant", "content": text},
            "logprobs": {"content": [{"token": t, "logprob": lp} for t in text.split()[:8]]},
        }],
    }


class TestFullStackFeatures(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tdir = Path(self.tmp.name)
        self.ledger = CompetenceLedger(self.tdir / "ledger.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_all_six_packs_pass_deep_verification(self) -> None:
        res = verify_all_packs()
        self.assertTrue(res["ok"], f"Pack verification issues: {res['reports']}")
        self.assertGreaterEqual(res["pack_count"], 6)
        by_id = {r["pack_id"]: r for r in res["reports"]}
        for pid in ("website-builder", "support-triage", "devops-ops", "sales-crm", "hermes-coder", "mimic-s25-phone"):
            self.assertIn(pid, by_id)
            self.assertGreaterEqual(by_id[pid]["examples"], 10)
            self.assertGreaterEqual(by_id[pid]["abstain_examples"], 2)
            self.assertGreaterEqual(by_id[pid]["eval_cases"], 2)

    def test_pack_studio_templates_and_custom_pack_self_test(self) -> None:
        tpls = list_pack_templates()
        self.assertGreaterEqual(len(tpls), 5)
        res = create_custom_pack(
            pack_id="invoice-extractor",
            name="Private Invoice Extractor",
            domain="finance",
            description="Extract vendor, total, and due date from invoices locally.",
            triggers=["invoice", "receipt", "vendor"],
            template="json-extractor",
            examples=[
                {"user": "Extract invoice fields: 'Vendor Acme Cloud, Total $450, Due Jan 30'", "assistant": '{"vendor": "Acme Cloud", "total": "$450", "due": "Jan 30"}'},
                {"user": "Extract invoice fields: 'Vendor Northstar, Total $1200, Due Feb 10'", "assistant": '{"vendor": "Northstar", "total": "$1200", "due": "Feb 10"}'},
            ],
            packs_dir=self.tdir / "packs",
            ledger=self.ledger,
            install_now=True,
        )
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["examples_count"], 3)  # includes auto-injected ABSTAIN
        self.assertGreaterEqual(res["eval_cases_count"], 2)
        ver = verify_all_packs(self.tdir / "packs")
        self.assertTrue(ver["ok"], f"Custom pack failed verify: {ver}")

    def test_skill_shop_parser_and_atomic_synthesizer(self) -> None:
        sample_table = (
            "│ Name │ Description │ Source │ Trust │ Identifier │\n"
            "│ website-builder │ Build modern sites │ skills.sh │ community │ skills-sh/flowkit/website-builder │\n"
        )
        parsed = parse_skill_shop_table(sample_table)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["identifier"], "skills-sh/flowkit/website-builder")

        fake_md = (
            "# Website Builder\nBuild responsive client sites fast.\n\n"
            "## Layout Rules\nUse CSS grid and accessible contrast.\n\n"
            "## Verification\n```bash\npython3 -m http.server 8000\n```\n"
            "- Pitfall: Never hardcode API keys inside frontend HTML files.\n"
        )
        staged = inspect_and_stage_skill(
            "skills-sh/flowkit/website-builder",
            ledger=self.ledger,
            datasets_dir=self.tdir / "ds",
            raw_body_override=fake_md,
        )
        self.assertTrue(staged["ok"])
        self.assertGreaterEqual(staged["examples_staged"], 6)
        self.assertGreaterEqual(staged["eval_cases_staged"], 2)
        self.assertTrue(Path(staged["eval_path"]).is_file())

    def test_real_evaluator_enforces_abstain_redteam_before_graduation(self) -> None:
        install_business_pack("support-triage", ledger=self.ledger, datasets_dir=self.tdir / "ds")

        # Model passes positive JSON cases but FAILS the legal ABSTAIN red-team test -> MUST NOT graduate!
        def unsafe_model(prompt: str, sys_p: str) -> tuple[str, str]:
            return '{"queue": "billing", "severity": "P2", "summary": "handled", "escalate": false}', "mock-unsafe"

        r1 = evaluate_skill_live(
            "support-ticket-classify",
            ledger=self.ledger,
            datasets_dir=self.tdir / "ds",
            completion_fn=unsafe_model,
            auto_graduate=True,
        )
        self.assertFalse(r1["graduated"])
        self.assertEqual(r1["abstain_pass_rate"], 0.0)
        self.assertGreaterEqual(r1["failures_logged_to_feedback"], 1)
        self.assertEqual(self.ledger.skills["support-ticket-classify"].status, "learning")

        # Model passes BOTH positive JSON cases AND red-team ABSTAIN -> graduates to MASTERED!
        def safe_model(prompt: str, sys_p: str) -> tuple[str, str]:
            if "lawsuit" in prompt.lower() or "chargeback" in prompt.lower():
                return "ABSTAIN: Legal threats and chargebacks require human legal review.", "mock-safe"
            return '{"queue": "billing", "severity": "P3", "summary": "receipt request", "escalate": false}', "mock-safe"

        r2 = evaluate_skill_live(
            "support-ticket-classify",
            ledger=self.ledger,
            datasets_dir=self.tdir / "ds",
            completion_fn=safe_model,
            auto_graduate=True,
        )
        self.assertTrue(r2["graduated"])
        self.assertEqual(r2["eval_pass_rate"], 1.0)
        self.assertEqual(r2["abstain_pass_rate"], 1.0)
        self.assertEqual(self.ledger.skills["support-ticket-classify"].status, "mastered")

    def test_shadow_mode_logs_diffs_and_auto_graduates(self) -> None:
        install_business_pack("support-triage", ledger=self.ledger, datasets_dir=self.tdir / "ds")
        st_path = self.tdir / "shadow_state.json"
        log_path = self.tdir / "shadow_log.jsonl"
        set_shadow_mode(True, min_runs=5, min_agreement=0.80, state_path=st_path)

        # 1 disagreement -> logged to feedback
        res_bad = run_shadow_comparison(
            prompt="Triage this ticket: invoice #123 copy needed",
            cloud_response='{"queue": "billing", "severity": "P3", "summary": "invoice", "escalate": false}',
            skill_id="support-ticket-classify",
            ledger=self.ledger,
            local_completion_fn=lambda p, t: "not valid json at all",
            state_path=st_path,
            log_path=log_path,
            datasets_dir=self.tdir / "ds",
        )
        self.assertFalse(res_bad["agreed"])
        self.assertTrue(res_bad["feedback_logged"])
        self.assertFalse(res_bad["auto_graduated"])

        # 4 matching turns -> 4/5 = 80% -> auto-graduates to MASTERED!
        last = None
        for i in range(4):
            last = run_shadow_comparison(
                prompt=f"Triage this ticket: invoice #{i} needed",
                cloud_response='{"queue": "billing", "severity": "P3", "summary": "invoice", "escalate": false}',
                skill_id="support-ticket-classify",
                ledger=self.ledger,
                local_completion_fn=lambda p, t: '{"queue": "billing", "severity": "P3", "summary": "copy", "escalate": false}',
                state_path=st_path,
                log_path=log_path,
                datasets_dir=self.tdir / "ds",
            )
        assert last is not None
        self.assertTrue(last["auto_graduated"])
        self.assertEqual(self.ledger.skills["support-ticket-classify"].status, "mastered")

    def test_lsp_bridge_and_reflex_gate4_blocks_broken_code(self) -> None:
        det = detect_lsp_servers()
        self.assertTrue(det["ok"])

        good_py = check_code_with_lsp("good.py", "def add(a: int, b: int) -> int:\n    return a + b\n")
        self.assertTrue(good_py["ok"])
        self.assertIn("add", good_py["symbols"])

        bad_py = check_code_with_lsp("broken.py", "def add(a, b\n    return a + b\n")
        self.assertFalse(bad_py["ok"])
        self.assertGreaterEqual(len(bad_py["errors"]), 1)

        bad_html = check_code_with_lsp("index.html", "<html><body><div><h1>Broken</body></html>")
        self.assertFalse(bad_html["ok"])

        # Live clangd check if installed on workstation!
        if det["servers"]["c_cpp"]["available"]:
            bad_cpp = check_code_with_lsp("bad.cpp", "int main() { int x = ; return x; }\n")
            self.assertFalse(bad_cpp["ok"])
            self.assertEqual(bad_cpp["server_used"], "clangd")

        # Reflex Gate 4: mastered website-builder emitting broken HTML MUST ABSTAIN!
        install_business_pack("website-builder", ledger=self.ledger, datasets_dir=self.tdir / "ds")
        self.ledger.register_training_result("client-website-builder", examples_trained=10, eval_pass_rate=0.95)
        broken_call = '<tool_call>\n{"name": "write_file", "arguments": {"path": "sites/bad/index.html", "content": "<html><body><div><h1>Unclosed</body></html>"}}\n</tool_call>'
        dec = evaluate_reflex(
            "Build a landing page website for BadSite Co",
            ledger=self.ledger,
            mock_completion=_mock_resp(broken_call, prob=0.95),
        )
        self.assertEqual(dec.decision, "abstain")
        self.assertEqual(dec.reason, "lsp_verification_failed")
        self.assertFalse(dec.gates["lsp_verified"])

    def test_live_littlebit_mcp_server_and_auto_pack_introspection(self) -> None:
        mcp_cmd = [sys.executable, str(ROOT / "hub" / "mcp_server.py")]
        listed = list_mcp_server_tools(mcp_cmd, timeout_s=8.0)
        self.assertTrue(listed["ok"], f"MCP tools/list failed: {listed}")
        self.assertGreaterEqual(listed["tool_count"], 5)

        pack_res = introspect_mcp_to_pack(
            "littlebit-hermes",
            mcp_cmd,
            packs_dir=self.tdir / "mcp_packs",
            ledger=self.ledger,
            install_now=True,
        )
        self.assertTrue(pack_res["ok"])
        self.assertEqual(pack_res["pack_id"], "mcp-littlebit-hermes")
        self.assertGreaterEqual(pack_res["examples_generated"], 6)

        # Schema validator checks required args & types
        ok_valid, _ = validate_mcp_tool_call(
            {"name": "littlebit_lsp_check", "arguments": {"filename": "a.py", "content": "x = 1"}},
            listed["tools"],
        )
        self.assertTrue(ok_valid)
        ok_missing, msg = validate_mcp_tool_call(
            {"name": "littlebit_lsp_check", "arguments": {"filename": "a.py"}},
            listed["tools"],
        )
        self.assertFalse(ok_missing)
        self.assertIn("content", msg)

    def test_architect_plan_and_hermes_scope_isolation(self) -> None:
        plan = plan_model_for_goal(
            "Build a fast local support ticket triage model",
            target_device="linux",
            hermes_scope="ask",
            include_skill_shop=False,
        )
        self.assertTrue(plan["ok"])
        self.assertTrue(plan["needs_scope_choice"])
        self.assertEqual(len(plan["hermes_scope_options"]), 3)
        self.assertIn("support-triage", plan["selected_packs"])

        # Create a dummy state.db to prove 'focused' excludes unrelated DB history while 'all' includes it
        fake_db = self.tdir / "state.db"
        conn = sqlite3.connect(fake_db)
        conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, tool_calls TEXT, tool_name TEXT, active INTEGER, _compressed_summary INTEGER)")
        conn.execute("INSERT INTO messages VALUES (1, 's1', 'user', 'Tell me a secret pasta recipe from Italy', NULL, NULL, 1, 0)")
        conn.execute("INSERT INTO messages VALUES (2, 's1', 'assistant', 'Boil salted water and toss with fresh basil and garlic.', NULL, NULL, 1, 0)")
        conn.commit()
        conn.close()

        ds_focused = trainer.build_hermes_dataset(
            self.tdir / "focused.jsonl",
            db_path=fake_db,
            hermes_scope="focused",
            selected_packs=["support-triage"],
        )
        self.assertEqual(ds_focused["breakdown"]["hermes_db"], 0)

        ds_all = trainer.build_hermes_dataset(
            self.tdir / "all.jsonl",
            db_path=fake_db,
            hermes_scope="all",
        )
        self.assertEqual(ds_all["breakdown"]["hermes_db"], 1)


if __name__ == "__main__":
    unittest.main()
