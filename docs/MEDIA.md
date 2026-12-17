# Media layer — image, speech, music, video beside the text runtime

LittleBit is a text LLM. A 0.6B GGUF cannot generate an image, a song or a clip, so
the media layer is **not** inside LittleBit: it is a manifest of separate generators,
one shared job store and a runner that hands each job to the interpreter that owns
the weights (`LITTLEBIT_MEDIA_PYTHON`). The console only ever imports
`media.catalog` and `media.jobs`, both stdlib-only; torch and diffusers are imported
inside the child process. `tests/test_media.py` asserts that importing every
adapter leaves `torch` out of `sys.modules`.

## What it is

| Piece | File | Role |
|---|---|---|
| Manifest | `media/entries.json` | one row per generator: `id`, `kind`, `title`, `repo`, `weights_bytes`, `vram_mib`, `license`, `adapter`, `defaults`, `notes` |
| Install state | `media/catalog.py` | `weights_status()` reads the HF cache directory for the repo; `assess()` turns that, the interpreter, the adapter and free VRAM into `ready` + a list of blockers |
| Jobs | `media/jobs.py` | `submit_job()` writes `media/jobs/<id>.json` atomically and starts `python -m media.runner <id>`; cancel, list, get |
| Runner | `media/runner.py` | imports the row's adapter, calls `run(job, report)`, appends a job log, turns an exception into `status: failed` with the traceback |
| Adapters | `media/adapters/*.py` | `echo` (no model, queue probe), `image_diffusers` (text-to-image), `whisper_faster` (speech-to-text), `kokoro_tts` (text-to-speech), `music_musicgen` (text-to-music) |
| CLI | `python3 -m media list \| run \| jobs \| show` | same store as the console |
| Console | Media Studio tab | `/api/media/catalog`, `/api/media/jobs`, `/api/media/generate`, `/api/media/cancel`, `/api/media/file?name=<basename>` |

Environment, read on every call (changed after a restart is not needed):

* `LITTLEBIT_MEDIA_PYTHON` — interpreter that has the generator's packages. `media list`
  says "no LITTLEBIT_MEDIA_PYTHON" until it is set. On this box:
  `~/.venvs/diffusion/bin/python` (torch 2.6.0+cu124, diffusers 0.43.0).
* `LITTLEBIT_MEDIA_DIR` — where `jobs/` and `outputs/` live; default is `media/` in the repo (gitignored).
* `HF_HOME` — honoured through `huggingface_hub`'s own cache lookup; the default is `~/.cache/huggingface`.

## What actually ran

Measured on the RTX 3060 Ti (8192 MiB, 5659 MiB free with `llama-server` resident),
2026-12-17, through `python3 -m media run --entry image-sd-turbo`:

| Run | Job | Wall | load | generate | peak VRAM | PNG | sha256 (16 hex) |
|---|---|---|---|---|---|---|---|
| 1 | `20261217-082256-ab5a2a` | 10.04 s | 1.23 s | 0.72 s | 3097 MiB | 430,050 B | `539ec4f3ef0bb17c` |
| 2 | `20261217-082313-f19bda` | 5.50 s | 1.22 s | 0.70 s | 3097 MiB | 430,050 B | `539ec4f3ef0bb17c` |

Prompt `a red fox in fresh snow at dawn, sharp wildlife photo`, seed 42, 1 step,
guidance 0.0, 512×512, fp16. Of the 10.04 s first run, 1.95 s is load+generate — the rest is the child
interpreter starting and `import torch` (~8 s); the second run was warm. **Same seed, same
bytes** — the PNG hash matched exactly, so a figure quoted from a job can be
reproduced from the job record.

These confirm the earlier bare probe (`scratch/probe_sd.py`, same card): load 254.9 s
(the first run, which also downloaded 2.580 GB), generate 1.86 s, peak 3097 MiB.

Speech through the layer — `python3 -m media run --entry speech-whisper-turbo
--prompt test.wav` (faster-whisper 1.2.1, CTranslate2 4.9.3, weights from the
local HF snapshot, 16-bit PCM 22.05 kHz mono resampled to 16 kHz in numpy; the
20 s clip is `hearing-rig/test.wav`):

| Job | Wall | load | transcribe | RTF | peak VRAM | text |
|---|---|---|---|---|---|---|
| `20261217-083526-7e322a` | 2.44 s | 1.40 s | 0.76 s | 0.038 | 1846 MiB | `We'll see you next time.` |

SD 1.5 at its manifest defaults — `python3 -m media run --entry image-sd15 --prompt "a red fox in fresh snow at dawn, sharp wildlife photo" --params '{"seed":42}' --wait`, 512×512, 20 steps, guidance 7.5, fp16 (weights: the fp16 subset, snapshot `451f4fe16113`, downloaded in 4 m 27 s):

| Job | Wall | load | generate | peak VRAM | PNG | sha256 (16 hex) |
|---|---|---|---|---|---|---|
| `20261217-084122-5e9e30` | 12.68 s | 1.92 s | 3.31 s | 3257 MiB | 414,862 B | `6bb5d25fd726f268` |
| `20261217-084143-489c8b` | 9.72 s | 1.21 s | 2.44 s | 3257 MiB | 414,862 B | `6bb5d25fd726f268` |

Same seed, same bytes again — the two PNGs hash identically. The 12.68 s first wall is
the child interpreter + `import torch`; generation itself is 3.31 s (2.44 s warm).
The picture is a recognisable fox in snow, not the draft-quality blob 1-step sd-turbo
gives at 512×512 — so the sd15 row is the one to pick for image quality, sd-turbo
for speed.

VRAM here is `nvidia-smi --query-compute-apps pid,used_memory` delta over the job
process's own baseline (faster-whisper allocates through CTranslate2, so
`torch.cuda.max_memory_allocated()` reads 0 and is not the measure). With
`--params '{"language":"en"}'` a bare probe of the same model transcribed the clip
in 0.59 s; the 0.76 s above includes language detection. A 20 s silent-ish test
clip is one sentence — it is a speed and VRAM measurement, not a WER benchmark.
Audio must be a 16-bit PCM WAV under `media/inputs/` (`media/outputs/` also reads);
the adapter refuses any path outside the media dir because the console's JSON API
is unauthenticated. Resampling is numpy `interp`, not a filter — good enough for
16 kHz speech, and it means no ffmpeg/PyAV dependency on the path (PyAV 19 in the
venv is rejected by faster-whisper's `metadata_errors=` call; the adapter never
calls it).

Music through the layer — `python3 -m media run --entry music-musicgen-small
--prompt "warm lo-fi hip hop beat, vinyl crackle, mellow piano, 80 bpm"
--params '{"duration_s": 8, "seed": 42}'` (transformers 5.24.1 `MusicgenForConditionalGeneration`,
`facebook/musicgen-small` fp32 2.36 GB, 32 kHz mono 16-bit WAV written with `array` + `wave`, no numpy or scipy in the writer):

| Job | Wall | load | generate | audio | RTF | peak VRAM | WAV | sha256 (16 hex) |
|---|---|---|---|---|---|---|---|---|
| `20261217-084632-03b0fa` | 163.97 s | 153.81 s | 7.26 s | 7.94 s | 0.914 | 2493 MiB | 508,204 B | `20612a08544dd9eb` |
| `20261217-085027-ffc838` | 13.72 s | 1.91 s | 6.44 s | 7.94 s | 0.811 | 2493 MiB | 508,204 B | `20612a08544dd9eb` |
| `20261217-085303-9a530d` | 11.48 s | 2.10 s | 6.41 s | 7.94 s | 0.808 | 2493 MiB | 508,204 B | `20612a08544dd9eb` |

The first run's 153.81 s load is the 2.36 GB download (~10 MB/s here); warm load is
1.91 s. Generation is ~55 tokens/s for 400 tokens (50 tokens per second of audio,
`frame_rate` read from the model config). Same seed, same bytes — all three WAVs
hash identically (the third ran after the WAV writer was rewritten stdlib-only).
Every run passed `seed: 42`; without a seed the adapter draws a random one and
records it in the sidecar. The WAV is not silence (RMS 0.18,
peak 0.77, per-second RMS between 0.165 and 0.203) and an onset-autocorrelation of the
spectral flux puts **79.8 bpm** among its top peaks, next to the 80 bpm the prompt
asked for — that is a signal check, not a judgement of whether you like the tune.
MusicGen is CC-BY-NC-4.0, so this row can demo but not ship in a paid product.

Speech-out through the layer — `python3 -m media run --entry speech-kokoro
--prompt "LittleBit runs on your own machine and refuses a skill it was never trained on."
--params '{"seed": 42}'` (kokoro 0.9.4, `hexgrad/Kokoro-82M`, voice `af_heart`,
speed 1.0, 24 kHz mono 16-bit WAV written with `array` + `wave`):

| Job | Wall | load | generate | audio | RTF | peak VRAM | WAV | sha256 (16 hex) |
|---|---|---|---|---|---|---|---|---|
| `20261217-090054-a942f0` | 6.19 s | 2.00 s | 0.70 s | 5.38 s | 0.130 | 650 MiB | 258,044 B | `3fc0d306ba9b9d35` |
| `20261217-090101-ce9cb7` | 6.15 s | 2.02 s | 0.65 s | 5.38 s | 0.121 | 650 MiB | 258,044 B | `3fc0d306ba9b9d35` |

Kokoro at RTF 0.13 is ~7× faster than real time — a 1-minute narration is about 8 s of
GPU. **Seeded it is deterministic, unseeded it is not:** three runs without a seed
had the same length and no repeated bytes (max sample difference 4136 of 32767 —
the vocoder draws noise). `torch.manual_seed(seed)` before synthesis fixes that;
seed 42 twice gives the identical WAV above, seed 43 differs. The adapter records
the seed in the sidecar, like every other generator.

Dependencies, in `LITTLEBIT_MEDIA_PYTHON`: `uv pip install kokoro` and the spaCy
model misaki phonemises with, installed straight from its wheel —
`uv pip install https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl`.
The trap is `misaki`'s lazy `spacy.cli.download("en_core_web_sm")`: in a uv venv it
shells out to `uv pip install` without a venv selected and dies with "No virtual
environment found" — pre-installing the wheel avoids it. No espeak-ng binary is
needed for English (the library data is on this box, the CLI is not).

VRAM for image, music and Kokoro is `torch.cuda.max_memory_allocated()` — allocator
bytes, not `nvidia-smi` total, so the CUDA context (~300 MiB) is not included.
Whisper's figure is the `nvidia-smi` per-process delta because CTranslate2 allocates
outside torch. `vram_mib` in the manifest is the measured figure, and every
adapter-backed row now pins one.

Manifest rows whose weights were measured from the HF API (fp16 files, `?blobs=true`),
not from a run:

| Row | Kind | Weights | Fits 8 GB? |
|---|---|---|---|
| `image-sd-turbo` | image | 2.580 GB (unet 1.73 + text encoder 0.68 + vae 0.17) | yes — measured 3097 MiB |
| `image-sd15` | image | 2.740 GB fp16 subset (incl. 0.61 GB safety_checker) | yes — measured 3257 MiB at 20 steps, 512×512; the repo's `.ckpt` files are 4–7 GB each, don't pull them |
| `image-flux-schnell` | image | transformer alone 23.78 GB; repo 57.85 GB | no, unquantised; gated repo |
| `speech-whisper-turbo` | speech | 1.618 GB | yes — measured 1846 MiB (CTranslate2, not torch); weights already in the local cache (1.62 GB model.bin + a 0.55 GB `.incomplete` leftover) |
| `speech-kokoro` | speech | 0.363 GB repo (327 MB `kokoro-v1_0.pth` + 54 voices) | yes — measured 650 MiB, 0.65–0.70 s for 5.38 s of speech; Apache-2.0 |
| `music-musicgen-small` | music | 2.364 GB safetensors (repo 5.81 GB incl. a duplicate `.bin`) | yes — measured 2493 MiB, 6.44–7.26 s for 8 s of audio |
| `video-wan21-1.3b` | video | 17.57 GB (DiT 5.68 + umt5-xxl 11.36 + VAE 0.51) | no, unquantised |

`probe-echo`, `image-sd-turbo`, `image-sd15`, `speech-whisper-turbo`,
`speech-kokoro` and `music-musicgen-small` have adapters. The other two rows
(`image-flux-schnell`, `video-wan21-1.3b`) say "manifest row only — no … adapter
yet" and `submit_job` refuses them; they are a roadmap with measured sizes, not a
claim that they run.

## Licences, plainly

* `stabilityai/sd-turbo` — Stability AI Community License, not Apache-2.0. Free for
  research and non-commercial use; commercial use needs a Stability licence or an
  enterprise agreement.
* `stable-diffusion-v1-5/stable-diffusion-v1-5` — CreativeML OpenRAIL-M.
* `black-forest-labs/FLUX.1-schnell` — Apache-2.0, gated (HF login + accept).
* `facebook/musicgen-small` — CC-BY-NC-4.0 (non-commercial).
* `Wan-AI/Wan2.1-T2V-1.3B`, `hexgrad/Kokoro-82M` — Apache-2.0; whisper — MIT.

## Usage

```bash
export LITTLEBIT_MEDIA_PYTHON=~/.venvs/diffusion/bin/python
python3 -m media list
python3 -m media run --entry image-sd-turbo --prompt "a red fox in fresh snow at dawn" \
    --params '{"seed": 42}' --wait
cp some-16k-mono.wav media/inputs/
python3 -m media run --entry speech-whisper-turbo --prompt some-16k-mono.wav \
    --params '{"language":"en"}' --wait
python3 -m media run --entry music-musicgen-small --prompt "warm lo-fi beat" \
    --params '{"duration_s": 8, "seed": 42}' --wait
python3 -m media run --entry speech-kokoro --prompt "Read this aloud." \
    --params '{"voice": "af_heart", "speed": 1.0, "seed": 42}' --wait
python3 -m media jobs
python3 -m media show <job id>
```

`media jobs` takes `--limit N` (default 30); `media run` takes `--timeout` seconds for
`--wait` (default 3600) and `--force`.

**VRAM admission.** Before a job file is written, `submit_job` compares the row's
pinned `vram_mib` with free VRAM *minus the pins already queued or running*: a job is
admitted when `vram_mib <= vram_free_mib - reserved`. The console passes the live
`nvidia-smi` reading, the CLI probes `nvidia-smi --query-gpu=memory.free`, and a host
without the probe passes None, which skips the check.

The reservation is the sum of `vram_mib` over jobs whose status is `queued` or
`running`. A running job counts while its runner pid answers (`os.kill(pid, 0)`); a
queued job counts for **600 s** (`QUEUED_STALE_S`), after which a runner that never
started (killed console, reboot) is treated as stale instead of blocking the card
forever. Every job record carries its own `vram_mib` copy, so editing the manifest
mid-queue does not change what an already-queued job holds.

The check and the job write run under `fcntl.flock` on `<media dir>/jobs/.submit.lock`,
so two POSTs in the same second cannot both read the same free number and both queue.
On Windows `fcntl` is absent and the lock degrades to a no-op — the console there is
one process. When the pin does not fit, the submit is refused with
`needs 3257 MiB VRAM, 4000 MiB free, 3257 MiB already reserved by queued/running jobs
— free the card or pass force`, and no job file is written. `force` (`--force`, or
`"force": true` on `/api/media/generate`) queues it anyway and records
`vram_forced: true` on the job.

From the console: open `http://127.0.0.1:11437`, tab **Media Studio**, pick a row, type
a prompt, Generate. The latest finished image is shown in the panel and served by
`/api/media/file?name=<basename>` (path components refused). A job that is still
queued or running can be cancelled; a done job is left alone.

## Limits, stated rather than hidden

* Five generations run: image (sd-turbo, sd15), speech-to-text (whisper),
  text-to-speech (kokoro), music (musicgen-small). FLUX and Wan 2.1 are manifest
  rows only — sizes and licences, no claim that they run.
* Music generation is near real time here (RTF 0.81–0.91 for 8 s), not faster than
  real time: a 60 s track would take about a minute of GPU.
* The speech adapter computes peak VRAM from `nvidia-smi` per-process figures, not
  the CUDA allocator; it is a whole-process number and includes the CUDA context.
* A job holds the GPU for its whole run. Admission is a submit-time decision taken
  against free VRAM minus the pins of queued/running jobs (see VRAM admission
  above): it makes media jobs admit against each other, but it is not a runtime
  reservation. Nothing stops llama-server being started mid-run, and a CLI submit
  from a host with no `nvidia-smi` probe skips the check entirely. The llama-server
  start path does not take `.submit.lock` yet.
* sd-turbo at 1 step / 512×512 is a draft-quality image; sd15 at 20 steps is
  recognisable at the same size (3257 MiB, 3.31 s cold / 2.44 s warm). Raise
  `width`/`height` to 768 to judge quality further; neither row was tried above
  512×512 on this card.
* The console zip for Windows ships no media runtime: it has no python with torch,
  and `LITTLEBIT_MEDIA_PYTHON` is unset there until the user points it at one.
