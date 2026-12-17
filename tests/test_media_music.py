"""MusicGen: the third generator — its pinned row, its token arithmetic, its WAV writer.

No torch here: the manifest row, the duration→token helper and the stdlib WAV
writer are all testable on the console's python.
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
from media.adapters import music_musicgen  # noqa: E402


class TestMusicRow(unittest.TestCase):
    def test_row_pins_the_measured_run(self):
        row = catalog.get_entry("music-musicgen-small")
        self.assertEqual(row["adapter"], "media.adapters.music_musicgen")
        self.assertEqual(row["vram_mib"], 2493)
        self.assertEqual(row["defaults"]["duration_s"], 8)
        src = row["vram_source"]
        self.assertIn("measured", src.lower())
        self.assertIn("20261217-084632-03b0fa", src)
        self.assertIn("20261217-085027-ffc838", src)
        self.assertIn("20612a08544dd9eb", src)

    def test_adapter_defaults_agree_with_the_row(self):
        row = catalog.get_entry("music-musicgen-small")
        self.assertEqual(music_musicgen.DEFAULT_REPO, row["repo"])
        self.assertEqual(music_musicgen.DEFAULT_DURATION_S, row["defaults"]["duration_s"])
        self.assertEqual(music_musicgen.DEFAULT_GUIDANCE, row["defaults"]["guidance"])


class TestTokens(unittest.TestCase):
    def test_eight_seconds_is_four_hundred_tokens(self):
        self.assertEqual(music_musicgen.tokens_for(8), 400)

    def test_never_zero(self):
        self.assertEqual(music_musicgen.tokens_for(0), 1)
        self.assertEqual(music_musicgen.tokens_for(-3), 1)
        self.assertEqual(music_musicgen.tokens_for(0.001), 1)

    def test_uses_the_model_frame_rate(self):
        self.assertEqual(music_musicgen.tokens_for(2.0, frame_rate=32), 64)


class TestWavWriter(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "out.wav"

    def tearDown(self):
        self._tmp.cleanup()

    def test_round_trip_is_16_bit_mono_at_the_given_rate(self):
        import math

        sr = 32000
        sine = [0.5 * math.sin(2 * math.pi * 440 * i / sr) for i in range(sr)]
        music_musicgen._write_wav(self.path, sine, sr)
        with wave.open(str(self.path), "rb") as w:
            self.assertEqual(w.getnchannels(), 1)
            self.assertEqual(w.getsampwidth(), 2)
            self.assertEqual(w.getframerate(), sr)
            self.assertEqual(w.getnframes(), sr)
            raw = w.readframes(sr)
        self.assertEqual(self.path.stat().st_size, 44 + 2 * sr)
        first = int.from_bytes(raw[:2], "little", signed=True)
        self.assertAlmostEqual(first / 32767.0, sine[0], places=4)

    def test_out_of_range_samples_are_clipped_not_wrapped(self):
        music_musicgen._write_wav(self.path, [2.0, -2.0, 0.0], 32000)
        with wave.open(str(self.path), "rb") as w:
            raw = w.readframes(3)
        vals = [int.from_bytes(raw[i:i + 2], "little", signed=True) for i in (0, 2, 4)]
        self.assertEqual(vals, [32767, -32767, 0])


class TestEmptyPrompt(unittest.TestCase):
    def test_empty_prompt_fails_before_torch_is_imported(self):
        self.assertNotIn("torch", sys.modules)
        with self.assertRaises(ValueError) as ctx:
            music_musicgen.run({"prompt": "   ", "params": {}}, lambda **k: None)
        self.assertIn("empty prompt", str(ctx.exception))
        self.assertNotIn("torch", sys.modules)


if __name__ == "__main__":
    unittest.main()
