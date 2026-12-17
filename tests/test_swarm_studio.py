"""Tests for Swarm Studio (Option A Multi-Port & Option B Shared-Base Multi-LoRA) and Security Ops Packs."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "hub"), str(ROOT / "littlebit3")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from packs.builder import verify_all_packs
from reflex.swarm import list_swarm_presets, plan_swarm, scan_trained_swarm_assets


class TestSwarmStudio(unittest.TestCase):
    def test_security_packs_and_all_nine_packs_verify(self) -> None:
        res = verify_all_packs()
        self.assertTrue(res["ok"], f"Pack verification issues: {res['reports']}")
        ids = {r["pack_id"] for r in res["reports"]}
        for req in ("sec-recon", "sec-log-watch", "sec-code-audit"):
            self.assertIn(req, ids)

    def test_swarm_presets_and_vram_budget_planner(self) -> None:
        presets = list_swarm_presets()
        self.assertGreaterEqual(len(presets), 3)

        p_linux = plan_swarm("security-ops", target_device="linux")
        self.assertTrue(p_linux["ok"])
        self.assertEqual(p_linux["role_count"], 3)
        vb = p_linux["vram_budget"]
        self.assertLess(vb["option_b_shared_base_lora_mib"], vb["option_a_multi_port_mib"])
        self.assertGreater(vb["vram_saved_by_option_b_mib"], 0)

        # On S25 Ultra, auto mode prefers Option B (shared_base_lora) to avoid CPU contention & heat!
        p_phone = plan_swarm("security-ops", target_device="s25_ultra", mode="auto")
        self.assertEqual(p_phone["recommended_mode"], "shared_base_lora")

    def test_scan_trained_swarm_assets(self) -> None:
        assets = scan_trained_swarm_assets()
        self.assertTrue(assets["ok"])
        self.assertIsInstance(assets["standalone_ggufs"], list)
        self.assertIsInstance(assets["lora_ggufs"], list)


if __name__ == "__main__":
    unittest.main()
