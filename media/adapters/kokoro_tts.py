"""Text-to-speech through Kokoro-82M — the fourth generator.

Runs inside `LITTLEBIT_MEDIA_PYTHON` (needs kokoro, torch, numpy, and the spaCy
model misaki phonemises with; the console's python must never import them). The
weights are `hexgrad/Kokoro-82M` (`kokoro-v1_0.pth`, 0.33 GB), Apache-2.0 — the
one audio row that is shippable, unlike MusicGen small (CC-BY-NC-4.0).

The WAV is written with the stdlib `wave` module and numpy — no scipy, no
torchaudio, no ffmpeg on the path. Output: `<media dir>/outputs/<job id>.wav`
(24 kHz mono 16-bit) plus a sidecar JSON with the prompt, voice, speed, load and
generate seconds, real-time factor and the measured peak VRAM.

Params: `voice` (default `af_heart`), `lang` (default `a`, American English),
`speed` (default 1.0), `seed` (default random, recorded), `repo`. The prompt is
the text to speak.

Kokoro's vocoder draws noise, so an unseeded run is not bit-reproducible even
with the same text and voice (three runs, same length, sample diff up to 4136 of
32767). Calling `torch.manual_seed(seed)` before synthesis makes it deterministic:
seed 42 twice gives the same samples, seed 43 differs — so the seed is a real
control and a WAV's hash means something.
"""
from __future__ import annotations

import json
import os
import time
import wave

from .. import jobs

DEFAULT_REPO = "hexgrad/Kokoro-82M"
DEFAULT_VOICE = "af_heart"
DEFAULT_LANG = "a"
DEFAULT_SPEED = 1.0
SAMPLE_RATE = 24000


def _write_wav(path, samples, sampling_rate: int = SAMPLE_RATE) -> None:
    """Float samples in [-1, 1] -> 16-bit mono PCM WAV, stdlib only (array + wave).

    Clipping happens here so a runaway sample becomes full scale instead of
    wrapping to the opposite sign (array('h') would).
    """
    import sys
    from array import array

    pcm = array("h", (32767 if s >= 1.0 else -32767 if s <= -1.0 else int(s * 32767.0) for s in samples))
    if sys.byteorder != "little":
        pcm.byteswap()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sampling_rate)
        w.writeframes(pcm.tobytes())


def run(job: dict, report) -> None:
    # Params are validated before anything heavy is imported: an empty prompt is
    # an input error, not a reason to pay for `import torch` and a spaCy load.
    params = job.get("params") or {}
    text = (job.get("prompt") or "").strip()
    if not text:
        raise ValueError("empty prompt — put the text to speak in the prompt")
    voice = (params.get("voice") or DEFAULT_VOICE).strip()
    lang = (params.get("lang") or DEFAULT_LANG).strip()
    speed_raw = params.get("speed")
    speed = DEFAULT_SPEED if speed_raw is None else float(speed_raw)
    if not (0 < speed <= 4):
        raise ValueError("speed must be within (0, 4], got %r" % speed)
    seed = params.get("seed")
    seed = int(seed) if seed is not None else int.from_bytes(os.urandom(4), "big") % (2**31 - 1)
    repo = params.get("repo") or job.get("repo") or DEFAULT_REPO

    import torch
    import numpy as np
    import kokoro
    from kokoro import KPipeline

    device = "cuda" if torch.cuda.is_available() else "cpu"
    report(phase="loading", voice=voice, lang=lang, seed=seed)
    load_t0 = time.time()
    pipeline = KPipeline(lang_code=lang, repo_id=repo, device=device)
    load_s = time.time() - load_t0

    # The vocoder draws noise: seed torch so the same seed gives the same WAV.
    torch.manual_seed(seed)
    if device == "cuda":
        torch.cuda.manual_seed_all(seed)
        torch.cuda.reset_peak_memory_stats()
    report(phase="generating", chars=len(text), seed=seed)
    gen_t0 = time.time()
    chunks = []
    phonemes = []
    for _gs, ps, audio in pipeline(text, voice=voice, speed=speed):
        phonemes.append(ps or "")
        if audio is None:
            continue
        arr = audio.detach().to("cpu").float().numpy() if hasattr(audio, "detach") else np.asarray(audio)
        chunks.append(arr.astype(np.float32, copy=False))
    gen_s = time.time() - gen_t0
    peak = round(torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else 0
    if not chunks:
        raise ValueError("kokoro returned no audio for this text")

    samples = np.concatenate(chunks)
    if samples.ndim == 2:
        samples = samples.mean(axis=0)
    audio_s = len(samples) / float(SAMPLE_RATE)

    out_dir = jobs.outputs_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (job["id"] + ".wav")
    _write_wav(out, samples, SAMPLE_RATE)
    sidecar = {
        "entry": job["entry"], "repo": repo, "prompt": text,
        "params": {"voice": voice, "lang": lang, "speed": speed, "seed": seed},
        "device": device,
        "sampling_rate": SAMPLE_RATE,
        "audio_seconds": round(audio_s, 2),
        "chars": len(text),
        "chunks": len(chunks),
        "phonemes": "".join(phonemes)[:400],
        "peak_amplitude": round(float(np.abs(samples).max()), 3) if samples.size else 0.0,
        "load_seconds": round(load_s, 2),
        "generate_seconds": round(gen_s, 2),
        "real_time_factor": round(gen_s / audio_s, 3) if audio_s else None,
        "vram_peak_mib": peak,
        "torch": torch.__version__,
        "kokoro": getattr(kokoro, "__version__", "unknown"),
        "wav_bytes": out.stat().st_size,
    }
    (out_dir / (job["id"] + ".json")).write_text(json.dumps(sidecar, indent=2), encoding="utf-8")
    report(phase="saved", output=str(out), vram_peak_mib=peak,
           load_seconds=round(load_s, 2), generate_seconds=round(gen_s, 2),
           audio_seconds=sidecar["audio_seconds"], voice=voice, lang=lang, speed=speed)
