"""Speech-to-text through faster-whisper (CTranslate2) — the second real generator.

Runs inside the interpreter named by `LITTLEBIT_MEDIA_PYTHON` (it needs
faster-whisper and numpy; the console's python must never import them). The
weights are the `large-v3-turbo` CTranslate2 conversion already in the HF cache
(`models--mobiuslabsgmbh--faster-whisper-large-v3-turbo`), loaded from the
snapshot directory so no download happens if the cache is warm.

Input is a 16-bit PCM WAV placed in `media/inputs/` — named in the prompt box or
in `params.audio` — and never an arbitrary path on the machine: a job submitted
through the console's unauthenticated JSON API may only read files under the
media dir. A 22.05 kHz or stereo file is mixed to mono and linearly resampled to
16 kHz with numpy, so no ffmpeg/PyAV is needed on the path.

Output: `<media dir>/outputs/<job id>.txt` (the transcript) plus a sidecar JSON
with the audio file, its duration, the detected language, load and transcribe
seconds, real-time factor, and the VRAM the process held according to
`nvidia-smi` (faster-whisper allocates through CTranslate2, not torch, so
`torch.cuda.max_memory_allocated()` reads 0 and must not be used here).
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import time
import wave
from pathlib import Path

from .. import catalog, jobs

DEFAULT_REPO = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"


def inputs_dir() -> Path:
    return jobs.media_root() / "inputs"


def resolve_audio(name: str) -> Path:
    """A WAV under media/inputs or media/outputs, addressed by name or relative path."""
    name = (name or "").strip()
    if not name:
        raise ValueError(
            "no audio file: copy a 16-bit PCM .wav into media/inputs/ and put its "
            "name in the prompt box (or params.audio)")
    roots = [inputs_dir(), jobs.outputs_dir()]
    p = Path(name).expanduser()
    candidates = [p] if p.is_absolute() else [root / p for root in roots]
    for cand in candidates:
        rc = cand.resolve()
        for root in roots:
            rr = root.resolve()
            if (rc == rr or rr in rc.parents) and rc.is_file():
                return rc
    raise ValueError("audio file not found under %s: %s" % (inputs_dir(), name))


def read_wav_16k(path: Path):
    """16-bit PCM WAV -> mono float32 at 16 kHz (numpy is imported here, not at import time)."""
    import numpy as np

    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("need 16-bit PCM, got %d-byte samples: %s" % (w.getsampwidth(), path))
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        raw = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        raw = raw.reshape(-1, ch).mean(axis=1)
    if sr != 16000 and raw.size:
        seconds = len(raw) / sr
        n_out = max(1, int(round(seconds * 16000)))
        raw = np.interp(np.linspace(0, seconds, n_out, endpoint=False),
                        np.linspace(0, seconds, len(raw), endpoint=False), raw).astype(np.float32)
    return raw


def snapshot_for(repo: str) -> Path | None:
    """The cached snapshot dir holding model.bin for a CTranslate2 repo, if any."""
    repo_dir = catalog.hf_cache_dir() / ("models--" + repo.replace("/", "--"))
    for snap in sorted(glob.glob(str(repo_dir / "snapshots" / "*"))):
        if (Path(snap) / "model.bin").is_file():
            return Path(snap)
    return None


def _gpu_mib_for_pid(pid: int) -> int:
    """VRAM this process holds per nvidia-smi, or 0 when the query is unavailable."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_memory",
             "--format=csv,nounits,noheader"],
            capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    for line in out.splitlines():
        p, _, mem = line.partition(",")
        if p.strip() == str(pid):
            try:
                return int(mem.strip())
            except ValueError:
                return 0
    return 0


def run(job: dict, report) -> None:
    # Imported inside run: the console's python is stdlib-only.
    from faster_whisper import WhisperModel
    import ctranslate2

    params = job.get("params") or {}
    audio_path = resolve_audio(params.get("audio") or job.get("prompt") or "")
    repo = params.get("repo") or job.get("repo") or DEFAULT_REPO
    language = (params.get("language") or "").strip() or None
    beam_size = int(params.get("beam_size") or 5)

    snap = snapshot_for(repo)
    model_src = str(snap) if snap else repo
    report(phase="loading", audio=str(audio_path), model=model_src)

    pid = os.getpid()
    base_mib = _gpu_mib_for_pid(pid)
    load_t0 = time.time()
    model = WhisperModel(model_src, device="cuda", compute_type="float16")
    load_s = time.time() - load_t0
    after_load_mib = _gpu_mib_for_pid(pid)

    samples = read_wav_16k(audio_path)
    audio_s = len(samples) / 16000.0
    report(phase="transcribing", audio_seconds=round(audio_s, 2))
    gen_t0 = time.time()
    segments, info = model.transcribe(samples, language=language, beam_size=beam_size,
                                      vad_filter=False)
    seg_rows = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text}
                for s in segments]
    gen_s = time.time() - gen_t0
    after_mib = _gpu_mib_for_pid(pid)
    peak_mib = max(0, max(after_load_mib, after_mib) - base_mib)

    text = "".join(r["text"] for r in seg_rows).strip()
    out_dir = jobs.outputs_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / (job["id"] + ".txt")
    out.write_text(text + "\n", encoding="utf-8")
    sidecar = {
        "entry": job["entry"], "repo": repo, "model": model_src,
        "audio": audio_path.name, "audio_seconds": round(audio_s, 2),
        "language": getattr(info, "language", None),
        "language_probability": round(float(getattr(info, "language_probability", 0.0)), 3),
        "params": {"language": language, "beam_size": beam_size},
        "segments": len(seg_rows),
        "text": text,
        "load_seconds": round(load_s, 2),
        "generate_seconds": round(gen_s, 2),
        "real_time_factor": round(gen_s / audio_s, 3) if audio_s else None,
        "vram_peak_mib": peak_mib,
        "vram_source": "nvidia-smi --query-compute-apps pid,used_memory, delta over baseline",
        "ctranslate2": ctranslate2.__version__,
        "text_bytes": out.stat().st_size,
    }
    (out_dir / (job["id"] + ".json")).write_text(json.dumps(sidecar, indent=2), encoding="utf-8")
    report(phase="saved", output=str(out), vram_peak_mib=peak_mib,
           load_seconds=round(load_s, 2), generate_seconds=round(gen_s, 2),
           language=sidecar["language"], text=text, audio_seconds=sidecar["audio_seconds"])
