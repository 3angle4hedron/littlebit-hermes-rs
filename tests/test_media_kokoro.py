"""The Kokoro TTS row: defaults, the WAV writer, and the input checks before torch.

No model is loaded here. What is checked is what must hold on any machine: the
manifest row names the adapter and its measured VRAM, the adapter module imports
with no torch/kokoro in the console's python, an empty prompt or bad speed raises
before anything heavy is imported, and the stdlib WAV writer clips instead of
wrapping.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from media import catalog  # noqa: E402
from media.adapters import kokoro_tts  # noqa: E402


class TestKokoroRow(unittest.TestCase):
    def test_manifest_row_points_at_the_adapter_with_measured_vram(self):
        row = catalog.get_entry("speech-kokoro")
        self.assertEqual(row["adapter"], "media.adapters.kokoro_tts")
        self.assertEqual(row["vram_mib"], 650)
        self.assertEqual(row["license"], "Apache-2.0")
        self.assertIn("measured", row["vram_source"])
        self.assertIn("20261217-090054-a942f0", row["vram_source"])

    def test_defaults_match_the_adapter_constants(self):
        row = catalog.get_entry("speech-kokoro")
        self.assertEqual(row["defaults"]["voice"], kokoro_tts.DEFAULT_VOICE)
        self.assertEqual(row["defaults"]["lang"], kokoro_tts.DEFAULT_LANG)
        self.assertEqual(row["defaults"]["speed"], kokoro_tts.DEFAULT_SPEED)

    def test_adapter_imports_without_torch_or_kokoro_in_the_console(self):
        self.assertNotIn("torch", sys.modules)
        self.assertNotIn("kokoro", sys.modules)
        mod = __import__("media.adapters.kokoro_tts", fromlist=["run"])
        self.assertTrue(callable(mod.run))
        self.assertNotIn("torch", sys.modules)
        self.assertNotIn("kokoro", sys.modules)


class TestInputValidation(unittest.TestCase):
    def _job(self, prompt, params=None):
        return {"id": "t1", "entry": "speech-kokoro", "repo": None,
                "prompt": prompt, "params": params or {}}

    def test_empty_prompt_raises_before_torch_is_imported(self):
        with self.assertRaises(ValueError):
            kokoro_tts.run(self._job("   "), lambda **k: None)
        self.assertNotIn("torch", sys.modules)

    def test_bad_speed_raises_before_torch_is_imported(self):
        for speed in (0, -1, 5):
            with self.assertRaises(ValueError):
                kokoro_tts.run(self._job("hello", {"speed": speed}), lambda **k: None)
        self.assertNotIn("torch", sys.modules)


class TestWavWriter(unittest.TestCase):
    def test_clips_instead_of_wrapping_and_writes_16_bit_mono(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.wav"
            kokoro_tts._write_wav(p, [0.0, 0.5, 1.5, -1.5, -0.25], 24000)
            with wave.open(str(p), "rb") as w:
                self.assertEqual(w.getnchannels(), 1)
                self.assertEqual(w.getsampwidth(), 2)
                self.assertEqual(w.getframerate(), 24000)
                self.assertEqual(w.getnframes(), 5)
                import array
                samples = array.array("h", w.readframes(5))
        self.assertEqual(samples[0], 0)
        self.assertEqual(samples[1], int(0.5 * 32767))
        self.assertEqual(samples[2], 32767, "a sample above 1.0 wrapped instead of clipping")
        self.assertEqual(samples[3], -32767)
        self.assertEqual(samples[4], int(-0.25 * 32767))


if __name__ == "__main__":
    unittest.main()
