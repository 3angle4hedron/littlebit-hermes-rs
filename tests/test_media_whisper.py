"""The speech adapter: a WAV from media/inputs, transcribed inside the media interpreter.

Nothing here loads a model. The checks are the parts that must hold on any machine:
the manifest row points at the adapter and carries the measured VRAM, the audio
resolver refuses paths outside the media dir (the console's JSON API has no auth),
and the WAV reader mixes to mono / resamples to 16 kHz correctly (skipped when
numpy is absent, as on a naked clone).
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from media import catalog  # noqa: E402
from media.adapters import whisper_faster  # noqa: E402

HAVE_NUMPY = importlib.util.find_spec("numpy") is not None


def _write_wav(path: Path, *, rate: int = 16000, seconds: float = 1.0,
               channels: int = 1, freq: float = 440.0) -> None:
    import math
    import struct

    n = int(rate * seconds)
    frames = bytearray()
    for i in range(n):
        v = int(12000 * math.sin(2 * math.pi * freq * i / rate))
        for _ in range(channels):
            frames += struct.pack("<h", v)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


class TestWhisperEntry(unittest.TestCase):
    def test_manifest_row_now_has_an_adapter_and_measured_vram(self):
        row = catalog.get_entry("speech-whisper-turbo")
        self.assertEqual(row["adapter"], "media.adapters.whisper_faster")
        self.assertEqual(row["vram_mib"], 1846)
        self.assertIn("measured", row["vram_source"])
        self.assertEqual(row["defaults"]["beam_size"], 5)

    def test_adapter_imports_without_torch_or_faster_whisper(self):
        sys.modules.pop("torch", None)
        mod = __import__("media.adapters.whisper_faster", fromlist=["run"])
        self.assertTrue(callable(mod.run))
        self.assertNotIn("torch", sys.modules)
        self.assertNotIn("faster_whisper", sys.modules)


class TestAudioResolver(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.media = Path(self.tmp.name)
        (self.media / "inputs").mkdir()
        _write_wav(self.media / "inputs" / "clip.wav", seconds=0.05)
        p = mock.patch.dict(os.environ, {"LITTLEBIT_MEDIA_DIR": str(self.media)})
        p.start()
        self.addCleanup(p.stop)

    def test_accepts_a_wav_in_media_inputs(self):
        self.assertEqual(whisper_faster.resolve_audio("clip.wav"),
                         (self.media / "inputs" / "clip.wav").resolve())

    def test_refuses_paths_outside_the_media_dir(self):
        outside = Path(self.tmp.name) / ".." / "secret.wav"
        for bad in ("../secret.wav", str(outside), "/etc/passwd", "inputs/../../x.wav", ""):
            with self.assertRaises(ValueError, msg=bad):
                whisper_faster.resolve_audio(bad)


class TestWavReader(unittest.TestCase):
    @unittest.skipUnless(HAVE_NUMPY, "numpy not installed (naked clone)")
    def test_mono_16k_passthrough(self):
        import numpy as np

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.wav"
            _write_wav(p, rate=16000, seconds=1.0)
            samples = whisper_faster.read_wav_16k(p)
        self.assertEqual(samples.dtype, np.float32)
        self.assertEqual(len(samples), 16000)
        self.assertLessEqual(float(abs(samples).max()), 1.0)

    @unittest.skipUnless(HAVE_NUMPY, "numpy not installed (naked clone)")
    def test_stereo_22k_is_mixed_and_resampled_to_16k(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "b.wav"
            _write_wav(p, rate=22050, seconds=0.5, channels=2)
            samples = whisper_faster.read_wav_16k(p)
        self.assertEqual(len(samples), 8000)

    @unittest.skipUnless(HAVE_NUMPY, "numpy not installed (naked clone)")
    def test_8_bit_wav_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "8bit.wav"
            with wave.open(str(p), "wb") as w:
                w.setnchannels(1); w.setsampwidth(1); w.setframerate(16000); w.writeframes(b"\x80" * 100)
            with self.assertRaises(ValueError):
                whisper_faster.read_wav_16k(p)


class TestSnapshotLookup(unittest.TestCase):
    def test_snapshot_with_model_bin_is_found_under_hf_hub_cache(self):
        with tempfile.TemporaryDirectory() as d:
            repo_dir = Path(d) / "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo"
            snap = repo_dir / "snapshots" / "abc123"
            snap.mkdir(parents=True)
            (snap / "model.bin").write_bytes(b"x")
            with mock.patch.dict(os.environ, {"HF_HUB_CACHE": d}):
                self.assertEqual(whisper_faster.snapshot_for(
                    "mobiuslabsgmbh/faster-whisper-large-v3-turbo"), snap)

    def test_no_snapshot_returns_none(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"HF_HUB_CACHE": d}):
                self.assertIsNone(whisper_faster.snapshot_for("x/y"))


if __name__ == "__main__":
    unittest.main()
