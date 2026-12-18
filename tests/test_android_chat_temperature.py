"""The phone's gated skill call must be deterministic.

Measured on the S25 against the support-triage arm with chat.html's own system
prompt and the ticket "card charged twice on subscription 4419": at
temperature 0.7 ten identical requests gave six distinct answers (queue was
always billing; severity P0/P2/P3 and escalate true/false both varied) and one
returned an ABSTAIN line for a billing ticket the gate had matched. At
temperature 0 the same ten gave one answer, ten times.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHAT = ROOT / "android-app" / "assets" / "chat.html"


class TestAndroidChatTemperature(unittest.TestCase):
    def test_skill_request_is_greedy(self):
        text = CHAT.read_text()
        self.assertRegex(text, r"temperature:\s*0\s*,")
        self.assertNotRegex(text, r"temperature:\s*0\.[1-9]")

    def test_thinking_stays_off(self):
        self.assertIn("enable_thinking: false", CHAT.read_text())


if __name__ == "__main__":
    unittest.main()
