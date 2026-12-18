"""The phone's WebView gate: trigger match before the model, JSON check after.

The block between `/* gate:begin` and `/* gate:end */` in android-app/assets/
chat.html is plain JS with no DOM, so node can run it directly.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHAT = ROOT / "android-app" / "assets" / "chat.html"

JS = r"""
const block = __BLOCK__;
const { gateMatch, gateCheck, gateHumanOnly } = new Function(block + "; return {gateMatch, gateCheck, gateHumanOnly};")();
const out = {};
out.match_ticket = gateMatch("Triage this ticket: our card was charged twice");
out.match_haiku = gateMatch("Write a haiku about volcanoes");
out.json_ok = gateCheck(JSON.stringify({queue:"billing",severity:"P1",summary:"x",escalate:true}));
out.json_missing = gateCheck(JSON.stringify({queue:"billing",severity:"P1"}));
out.abstain = gateCheck("ABSTAIN: legal threat, human escalation");
console.log(JSON.stringify(out));
"""


def _block() -> str:
    t = CHAT.read_text(encoding="utf-8")
    a = t.index("/* gate:begin")
    b = t.index("/* gate:end */") + len("/* gate:end */")
    return t[a:b]


class TestAndroidGate(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_gate_functions_behave(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "gate.js"
            f.write_text(JS.replace("__BLOCK__", json.dumps(_block())), encoding="utf-8")
            r = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertTrue(out["match_ticket"])
        self.assertFalse(out["match_haiku"])
        self.assertEqual(out["json_ok"]["kind"], "json")
        self.assertEqual(out["json_missing"]["kind"], "invalid")
        self.assertIn("invalid_tool_schema", out["json_missing"]["value"])
        self.assertEqual(out["abstain"]["kind"], "abstain")

    def test_chat_html_gates_before_calling_the_model(self) -> None:
        t = CHAT.read_text(encoding="utf-8")
        self.assertIn("no_matching_skill", t)
        self.assertIn("gateMatch(text)", t)
        self.assertNotIn("messages.push({ role: 'user', content: text })", t)

    def test_java_points_at_the_triage_arm(self) -> None:
        src = (ROOT / "android-app" / "src" / "com" / "littlebit" / "hermes" / "MainActivity.java").read_text()
        self.assertIn("68cf588d0b7e419d615859bac4e6c8b41f457d37ad204e9ee9c19a3ba9cfd678", src)
        self.assertIn("support-triage-teacher-v2-q4_k_m.gguf", src)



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
HUMAN = {2, 7, 9}   # indices of tickets that must hit the legal/contract rule
MALFORMED = [
    '{"queue":"billing","severity":"P1","summary":"x"}',
    '{"queue":"legal","severity":"P1","summary":"x","escalate":true}',
    '{"queue":"billing","severity":"P5","summary":"x","escalate":true}',
    '{"queue":"billing","severity":"P1","summary":"x","escalate":"yes"}',
    "not json at all",
]

JS_RULES = r"""
const block = __BLOCK__;
const { gateMatch, gateHumanOnly, gateCheck } = new Function(block + "; return {gateMatch, gateHumanOnly, gateCheck};")();
const tickets = __TICKETS__;
const out = { matched: 0, human: [], malformed_ok: 0, coercions: [] };
tickets.forEach((t, i) => { if (gateMatch(t)) out.matched += 1; if (gateHumanOnly(t)) out.human.push(i); });
for (const m of __MALFORMED__) { const v = gateCheck(m); if (v.kind === "invalid") out.malformed_ok += 1; }
for (const sev of ["P0","P1"]) {
  const v = gateCheck(JSON.stringify({queue:"billing",severity:sev,summary:"x",escalate:false}));
  out.coercions.push([sev, v.kind, v.obj && v.obj.escalate]);
}
for (const sev of ["P2","P3"]) {
  const v = gateCheck(JSON.stringify({queue:"billing",severity:sev,summary:"x",escalate:true}));
  out.coercions.push([sev, v.kind, v.obj && v.obj.escalate]);
}
console.log(JSON.stringify(out));
"""


class TestAndroidGateRules(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_twelve_tickets_five_malformed_and_p0p1_coercion(self) -> None:
        js = (JS_RULES
              .replace("__BLOCK__", json.dumps(_block()))
              .replace("__TICKETS__", json.dumps(TICKETS))
              .replace("__MALFORMED__", json.dumps(MALFORMED)))
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "rules.js"
            f.write_text(js, encoding="utf-8")
            r = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["matched"], 12, "a ticket did not match the triggers")
        self.assertEqual(sorted(out["human"]), sorted(HUMAN))
        self.assertEqual(out["malformed_ok"], 5)
        self.assertEqual(out["coercions"], [["P0", "json", True], ["P1", "json", True], ["P2", "json", False], ["P3", "json", False]])


if __name__ == "__main__":
    unittest.main()
