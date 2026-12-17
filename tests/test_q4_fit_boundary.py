"""README's "Stock Q4 caps at ~8B–12B" is a measurement now, and it has a boundary.

The row carried the usual rule of thumb (~0.60 GB/param) with no run behind it.
Fed real Q4_K_M file sizes from the Hugging Face models API through
hub.hardware.assess_model_fit at ctx 4096:

* an empty 8 GB card (vram_free_mib=8192) puts an 8B (Llama-3.1-8B,
  4,920,739,232 B) and a 9B (gemma-2-9b, 5,761,057,728 B) in full_gpu, while a
  12B (Mistral-Nemo-12B, 7,477,208,192 B) is already hybrid_gpu_cpu;
* the 5,553 MiB this 3060 Ti reports free with a display attached moves the
  boundary to just under 8B, so an 8B Q4_K_M there is hybrid_gpu_cpu too.

If the overheads in assess_model_fit move, these fail before the README
sentence does.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Q4_K_M blob sizes from the Hugging Face models API, 2026-12-17. Names in the
# comments are the repos the sizes came from.
LLAMA_31_8B = 4_920_739_232      # bartowski/Meta-Llama-3.1-8B-Instruct-GGUF
GEMMA_2_9B = 5_761_057_728       # bartowski/gemma-2-9b-it-GGUF
MISTRAL_NEMO_12B = 7_477_208_192  # bartowski/Mistral-Nemo-Instruct-2407-GGUF
QWEN3_14B = 9_001_752_960        # Qwen/Qwen3-14B-GGUF

# What this box's RTX 3060 Ti reports free with the desktop running.
DISPLAY_FREE_MIB = 5553


def _device(vram_free_mib: int):
    from hub.hardware import DeviceProfile

    return DeviceProfile(
        id="test", name="test", os_kind="linux", arch="x86_64", cpu_model="test",
        physical_cores=12, logical_cores=24, recommended_threads=10, isa_flags=[],
        ram_total_mib=32000, ram_available_mib=20000, safe_ram_budget_mib=14000,
        gpu_name="RTX 3060 Ti", vram_total_mib=8192, vram_free_mib=vram_free_mib,
        vulkan_available=True, storage_fast_gbps=3.5,
    )


class TestEightGbQ4Boundary(unittest.TestCase):
    def tier(self, size: int, params_b: int, vram_free_mib: int) -> str:
        from hub.hardware import assess_model_fit

        fit = assess_model_fit(size, _device(vram_free_mib), params_b=params_b, ctx=4096)
        return fit["tier"]

    def test_an_empty_8gb_card_holds_8b_and_9b_q4_fully(self) -> None:
        self.assertEqual(self.tier(LLAMA_31_8B, 8, 8192), "full_gpu")
        self.assertEqual(self.tier(GEMMA_2_9B, 9, 8192), "full_gpu")

    def test_12b_q4_is_already_hybrid_on_an_empty_8gb_card(self) -> None:
        self.assertEqual(self.tier(MISTRAL_NEMO_12B, 12, 8192), "hybrid_gpu_cpu")
        self.assertEqual(self.tier(QWEN3_14B, 14, 8192), "hybrid_gpu_cpu")

    def test_with_a_display_attached_even_8b_is_hybrid(self) -> None:
        self.assertEqual(self.tier(LLAMA_31_8B, 8, DISPLAY_FREE_MIB), "hybrid_gpu_cpu")
        self.assertEqual(self.tier(GEMMA_2_9B, 9, DISPLAY_FREE_MIB), "hybrid_gpu_cpu")

    def test_the_readme_no_longer_quotes_the_unrun_heuristic(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("~8B–12B", readme)
        self.assertIn("8–9B", readme)
