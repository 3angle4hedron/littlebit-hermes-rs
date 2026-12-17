"""A row a user can actually pick carries a measured VRAM figure.

The manifest is a promise: `adapter` means "this runs", and `vram_mib` is what
`assess()` compares against free VRAM. A row with an adapter and a null VRAM is
the state SD 1.5 was in until its 20-step run — runnable, but the UI could not
warn the user it would not fit. These tests keep the two fields in step.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from media import catalog  # noqa: E402


class TestAdapterRowsPinVram(unittest.TestCase):
    def test_every_adapter_row_has_a_vram_number(self):
        unpinned = [r["id"] for r in catalog.list_entries()
                    if r.get("adapter") and r.get("vram_mib") is None]
        self.assertEqual(unpinned, [],
                         "adapter-backed rows with no measured VRAM: " + ", ".join(unpinned))

    def test_any_nonzero_vram_says_it_was_measured(self):
        for row in catalog.list_entries():
            if row.get("vram_mib"):
                self.assertIn("measured", (row.get("vram_source") or "").lower(),
                              "%s has a VRAM number with no measurement behind it" % row["id"])

    def test_manifest_only_rows_say_so(self):
        for row in catalog.list_entries():
            if not row.get("adapter"):
                self.assertIsNone(row.get("vram_mib"),
                                  "%s has no adapter but pins VRAM" % row["id"])

    def test_sd15_row_is_the_measured_twenty_step_run(self):
        row = catalog.get_entry("image-sd15")
        self.assertEqual(row["vram_mib"], 3257)
        self.assertEqual(row["defaults"]["steps"], 20)
        src = row["vram_source"]
        self.assertIn("20261217-084122-5e9e30", src)
        self.assertIn("6bb5d25fd726f268", src)


if __name__ == "__main__":
    unittest.main()
