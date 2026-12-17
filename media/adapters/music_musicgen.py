"""Text-to-music through MusicGen (transformers) — the third generator.

Runs inside `LITTLEBIT_MEDIA_PYTHON` (needs torch, transformers, sentencepiece,
numpy; the console's python must never import them). Weights are the
`facebook/musicgen-small` safetensors file; transformers 5 loads it fp32 and the
model is 2.36 GB, which fits the 3060 Ti beside llama-server.

The WAV is written with the stdlib `wave` module and numpy — no scipy, no
torchaudio, no ffmpeg on the path. Output: `<media dir>/outputs/<job id>.wav`
(32 kHz mono 16-bit) plus a sidecar JSON with prompt, seed, tokens, load and
generate seconds, real-time factor and the measured peak VRAM.

Params: `duration_s` (default 8; 50 tokens per second of audio), `seed`,
`guidance` (default 3.0), `repo`.
"""
from __future__ import annotations

import json
import os
import time
import wave

from .. import jobs

DEFAULT_REPO = "facebook/musicgen-small"
DEFAULT_DURATION_S = 8
DEFAULT_GUIDANCE = 3.0
FRAME_RATE_FALLBACK = 50
SAMPLING_RATE_FALLBACK = 32000


def _write_wav(path, samples, sampling_rate: int) -> None:
    """Float samples in [-1, 1] -> 16-bit mono PCM WAV, stdlib only (array + wave).

    Takes any iterable of floats (a numpy array works); clipping happens here so
    a runaway sample becomes full scale instead of wrapping to the opposite sign.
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


def tokens_for(duration_s: float, frame_rate: int = FRAME_RATE_FALLBACK) -> int:
    """MusicGen emits `frame_rate` (50) tokens per second of audio; never zero."""
    return max(1, int(round(float(duration_s) * frame_rate)))


def run(job: dict, report) -> None:
    # Params are validated before anything heavy is imported: an empty prompt is
    # an input error, not a reason to pay 8 s of `import torch`.
    params = job.get("params") or {}
    prompt = (job.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("empty prompt")
    repo = params.get("repo") or job.get("repo") or DEFAULT_REPO
    duration_s = float(params.get("duration_s") or DEFAULT_DURATION_S)
    guidance = float(params.get("guidance", DEFAULT_GUIDANCE))
    seed = params.get("seed")
    seed = int(seed) if seed is not None else int.from_bytes(os.urandom(4), "big") % (2**31 - 1)

    import torch
    import transformers
    from transformers import AutoProcessor, MusicgenForConditionalGeneration

    report(phase="loading", seed=seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    load_t0 = time.time()
    processor = AutoProcessor.from_pretrained(repo)
    model = MusicgenForConditionalGeneration.from_pretrained(repo)
    model.eval()
    model.to(device)
    load_s = time.time() - load_t0

    frame_rate = int(getattr(model.config.audio_encoder, "frame_rate", FRAME_RATE_FALLBACK) or FRAME_RATE_FALLBACK)
    sampling_rate = int(getattr(model.config.audio_encoder, "sampling_rate", SAMPLING_RATE_FALLBACK) or SAMPLING_RATE_FALLBACK)
    max_new_tokens = tokens_for(duration_s, frame_rate)

    inputs = processor(text=[prompt], padding=True, return_tensors="pt").to(device)
    torch.manual_seed(seed)
    if device == "cuda":
        torch.cuda.manual_seed_all(seed)
        torch.cuda.reset_peak_memory_stats()
    report(phase="generating", tokens=max_new_tokens)
    gen_t0 = time.time()
    with torch.inference_mode():
        audio_values = model.generate(**inputs, max_new_tokens=max_new_tokens,
                                      do_sample=True, guidance_scale=guidance)
    gen_s = time.time() - gen_t0
    peak = round(torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else 0

    samples = audio_values[0].detach().to("cpu").float().numpy()
    if samples.ndim == 2:
        samples = samples.mean(axis=0)
    audio_s = len(samples) / float(sampling_rate)

    out_dir = jobs.outputs_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (job["id"] + ".wav")
    _write_wav(out, samples, sampling_rate)

    sidecar = {
        "entry": job["entry"], "repo": repo, "prompt": prompt,
        "params": {"duration_s": duration_s, "tokens": max_new_tokens,
                   "guidance": guidance, "seed": seed},
        "cuda": device == "cuda",
        "sampling_rate": sampling_rate,
        "audio_seconds": round(audio_s, 2),
        "load_seconds": round(load_s, 2),
        "generate_seconds": round(gen_s, 2),
        "real_time_factor": round(gen_s / audio_s, 3) if audio_s else None,
        "vram_peak_mib": peak,
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "wav_bytes": out.stat().st_size,
    }
    (out_dir / (job["id"] + ".json")).write_text(json.dumps(sidecar, indent=2), encoding="utf-8")
    report(phase="saved", output=str(out), vram_peak_mib=peak,
           load_seconds=round(load_s, 2), generate_seconds=round(gen_s, 2),
           audio_seconds=sidecar["audio_seconds"])
