"""The agency-dev preset's lookups must resolve, not merely parse.

A preset that names a `pack_id` and a `skill_id` is scaffolding until both
resolve to something the runner can read: a pack file on disk, eval cases, and a
system prompt. This is the check that has to pass *before* a LoRA is fitted, so
no GPU hours are spent training an arm whose skill lookup is a dead string.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "hub"), str(ROOT / "littlebit3")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from reflex.evaluator import load_eval_cases_for_skill  # noqa: E402
from reflex.swarm import SWARM_PRESETS  # noqa: E402

# Every one of these is a marker a real page can be checked for.
CONTRACT_MARKERS = (
    "prefers-reduced-motion",
    "aria-label",
    "font-display:swap",
    ":root",
    "skip link",
)


class TestPresetLookups(unittest.TestCase):
    def test_every_preset_role_resolves_to_a_pack_cases_and_a_prompt(self) -> None:
        for preset_id, preset in SWARM_PRESETS.items():
            for role in preset["roles"]:
                with self.subTest(preset=preset_id, role=role["role"]):
                    pack = ROOT / "packs" / f"{role['pack_id']}.json"
                    self.assertTrue(pack.is_file(), f"no pack file for {role['pack_id']}")
                    cases, prompt = load_eval_cases_for_skill(role["skill_id"])
                    self.assertGreater(len(cases), 0, f"{role['skill_id']} resolves to no eval cases")
                    self.assertGreater(len(prompt), 50, f"{role['skill_id']} resolves to no system prompt")

    def test_the_agency_dev_role_skill_ids_match_the_packs(self) -> None:
        roles = {r["role"]: r for r in SWARM_PRESETS["agency-dev"]["roles"]}
        for role_name, pack_name in (("web-builder", "website-builder"), ("code-inspector", "hermes-coder")):
            pack = json.loads((ROOT / "packs" / f"{pack_name}.json").read_text(encoding="utf-8"))
            declared = {s["skill_id"] for s in pack["skills"]}
            self.assertIn(roles[role_name]["skill_id"], declared,
                          f"{role_name} names a skill the {pack_name} pack does not define")

    def test_web_builder_prompt_carries_the_2026_contract(self) -> None:
        _, prompt = load_eval_cases_for_skill("client-website-builder")
        for marker in CONTRACT_MARKERS:
            self.assertIn(marker, prompt, f"2026 contract lost its {marker!r} requirement")

    def test_the_pack_ships_worked_examples_not_only_eval_cases(self) -> None:
        pack = json.loads((ROOT / "packs" / "website-builder.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(pack["examples"]), 40)
        self.assertEqual(len(pack["eval_cases"]), 3)
        # every example is a chat row for the same skill, so the skill_id cannot
        # drift between the pack header and the training rows
        for ex in pack["examples"]:
            self.assertEqual(ex["skill_id"], "client-website-builder")
            self.assertEqual(ex["messages"][0]["role"], "system")

    def test_the_contract_still_asks_for_a_tool_call_envelope(self) -> None:
        # Recorded, not endorsed: the prompt demands exactly one <tool_call> JSON,
        # and the pre-build test on base-qwen3-06b showed the 0.6b emitting
        # ABSTAIN loops instead of holding that envelope. If the contract is
        # relaxed to "emit the document", this assertion is the thing to change.
        _, prompt = load_eval_cases_for_skill("client-website-builder")
        self.assertIn("<tool_call>", prompt)


if __name__ == "__main__":
    unittest.main()
