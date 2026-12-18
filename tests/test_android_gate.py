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
const { gateMatch, gateCheck } = new Function(block + "; return {gateMatch, gateCheck};")();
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
        self.assertIn("6033c7db7b65e60dc2fdbcd781aa757514078beb7c202d806cda60a93049619a", src)
        self.assertIn("fast-local-customer-suppor-qwen3-06b-q4_k_m.gguf", src)


if __name__ == "__main__":
    unittest.main()
