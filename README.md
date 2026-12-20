# A LittleBit Of Hermes

[![CI](https://github.com/Lobotomy-Labs/littlebit-hermes/actions/workflows/ci.yml/badge.svg)](https://github.com/Lobotomy-Labs/littlebit-hermes/actions/workflows/ci.yml)
  [Python 3.10+](https://www.python.org/downloads/) · Apache-2.0 · no third-party packages to run the console

**Teach it a job once with the cloud. Then it does that job forever for $0/token — and refuses to *act* on anything you never taught it.**

A local skill runtime for your agent: a **crystallizer** that turns cloud workflows into reusable skills, a **GPU trainer** that distills them into 125 MiB models, a **stdlib-only** Mission Control console, and a **Hermes Agent plugin** that routes each request to the cheapest thing that can do it. 8 GB GPU down to a phone.

![Mission Control running on localhost:11437 — Model Architect tab](docs/media/console.png)

*Mission Control on an RTX 3060 Ti. Stdlib-only Python — it serves before you own a single model.*

**The loop.** Run the task once with a cloud model. The crystallizer records the tool calls, scrubs the secrets, parameterizes the client-specific parts, and writes a skill with an explicit tool allowlist. The trainer distills a Qwen3-0.6B into 125 MiB; `llama-server` serves it on `:11435` at 199.9 tok/s, and the same GGUF runs on a Snapdragon 8 Elite.

**What it won't do.** Three hard gates run before any local skill fires. An untrained, unverified skill is never attempted — the runtime says so and escalates to your primary model. No confident guess, no invented tool call, no mutation behind a read-only skill.

![Mission Control Local Chat: an untrained skill returns ABSTAIN — muscle_memory_untrained](docs/media/local-chat-abstain.png)

*Local Chat, asked for an untrained skill: `ABSTAIN — muscle_memory_untrained`, 0 tokens generated.*

Verify in two minutes: stock Python, no GPU, no network:

- `make test` — the full suite, nothing installed; the console imports only the stdlib.
- A naked clone serves the console at **HTTP 200**, before any weights exist.
- `./start.sh --check` names every missing piece and the fix, exiting non-zero.
- `make model` fetches a GGUF and verifies its SHA-256 against Hugging Face metadata.

> **Core Safety Guarantee — Abstain-First Competence Gate**
> Small local models fail in business when they hallucinate actions they never learned. Every local reflex passes 3 hard gates before executing:
> 1. **Muscle-Memory Gate:** If the requested skill isn't trained and eval-verified (`mastered`), the runtime **refuses to guess**, tells you plainly, and escalates to your primary model.
> 2. **Tool Schema & Safety Gate:** Emitted `<tool_call>` JSON must match an explicit per-skill tool allowlist; destructive mutations are blocked in read-only skills.
> 3. **Calibrated Confidence Gate:** Token logprobs from `llama-server` must clear `confidence_floor` and pass anti-degeneration checks.

**The limit, stated plainly.** The gates cover *work*, not trivia. Local Chat answers general questions straight from the 125 MiB model, and a 0.6B model gets facts wrong — ask it what a GGUF is and it may well confabulate. Nothing here verifies knowledge. What is verified is that it will not run a skill it was never trained on, and that it says so when it refuses.

---

## Why This Exists

| Problem | Traditional Ollama / Local LLM | **A LittleBit Of Hermes** |
|---|---|---|
| **Cost** | Cloud APIs charge forever on repeated tasks | **Build once with cloud → crystallize skill → run forever at $0/token** |
| **Hallucinated actions** | Small models guess blindly on unfamiliar tasks | **Abstain-First Gate refuses unlearned tasks & tells you honestly** |
| **Massive models on 8 GB VRAM** | Stock Q4_K_M: 8–9B on an empty 8 GB card, 12B already hybrid | **Dual-dialect LittleBit `Q1_0` + hybrid MoE ([`Qwen4-35B-A3B`](https://huggingface.co/Qwen/Qwen4-35B-A3B) live in 6.11 GiB VRAM!)** |
| **Cross-client generalization** | Raw chat logs only memorize one example | **Parameterized Workflow Crystallizer (`<plan>` micro-thinking + multi-client variations)** |
| **Continuous learning** | Static frozen weights | **Passive `post_llm_call` cloud capture + retroactive `~/.agents/skills` hot-loader** |
| **Supply-chain trust** | Unverified downloaded blobs | **Cryptographic REA (`inspect-model-artifact`) SHA-256 verification** |

> The stock-Q4 row is `hub.hardware.assess_model_fit` at ctx 4096 on real Q4_K_M files
> (Llama-3.1-8B 4.92 GB, gemma-2-9b 5.76 GB, Mistral-Nemo-12B 7.48 GB, Qwen3-14B 9.00 GB):
> an empty 8 GB card holds 8–9B fully, a 12B is hybrid, and with a display attached
> (5,553 MiB free here) even an 8B is hybrid — `tests/test_q4_fit_boundary.py`.

### The part that is new is the contract, not the model

A 0.6B model left to itself is not smart. What makes this different from "run a
small model locally" is what surrounds it: a cloud model's demonstration is the
only teacher, the local model may act only inside a skill that was trained and
eval-verified, every call is checked against that skill's allowlist, and anything
uncovered abstains with a reason instead of guessing.

That loop ran end to end on one skill, measured:

- **Teacher**: `scripts/make_teacher_support_triage.py` rebuilds a 59-row packet
  of cloud-labelled tickets (JSON fields + abstain rows), the same sha256 every
  rebuild.
- **Train**: Qwen3-0.6B, LoRA SFT, 120 steps, 173 s on an RTX 3060 Ti, loss
  1.6694 → 0.0076, merged and quantised to a 396,704,608 B Q4_K_M arm.
- **Unseen tickets**: on the same ten tickets the shipped arm scored 4 clean,
  2 partial, 4 wrong; the retrained arm scored **6 clean right, 1 close, 3
  abstain-case misses**. Two other training runs (balanced data at 160 and 100
  steps) collapsed to ABSTAIN on everything — kept in `docs/ANDROID.md`.
- **Gate rules**: legal threats / chargebacks / subpoenas / contract
  cancellations → `ABSTAIN: legal_or_contract` before any model call; `queue`
  must be one of `billing|engineering_bug|account_auth|feature_request`,
  `severity` one of P0..P3, `escalate` a boolean, and P0/P1 force
  `escalate:true`. With those rules the retrained arm's ten outputs are 10/10
  under the rubric and the gate passes 17/17 node cases.

What the gate cannot do is judge a severity — it checks shape and enforces
invariants. The honest edge: the retrain moved clean judgement from 4 to 6 of 10, and
the rest is the gate saying "I won't" rather than "I might guess".

---

## Architecture

```
                     ┌────────────────────────────────────────────────────────┐
                     │           Hermes Agent (Desktop / CLI / Skills)        │
                     │   10 Plugin Tools · /littlebit · post_llm_call Hook    │
                     └──────────────┬───────────────────────────┬─────────────┘
                                    │                           │
                   (Cloud / Primary Brain)          (Abstain-First Reflex Gate)
                                    │                           │
                                    ▼                           ▼
                   ┌────────────────────────┐   ┌─────────────────────────────┐
                   │  Workflow Crystallizer │   │   Competence Ledger + 3     │
                   │  + Passive Cloud Hook  │   │   Hard Safety Gates         │
                   │  • ~/.agents/skills    │   │   1. Skill Mastered?        │
                   │  • Scrubbed state.db   │   │   2. Tool Allowlist/Schema? │
                   │  • Multi-client <plan> │   │   3. Logprob Confidence OK? │
                   └───────────┬────────────┘   └───────┬─────────────┬───────┘
                               │                        │ PASS        │ FAIL
                               ▼                        ▼             ▼
                   ┌────────────────────────┐   ┌──────────────┐ ┌──────────────┐
                   │ LittleBit-3.5 GPU QAT  │   │ Execute Free │ │   ABSTAIN    │
                   │ • Dual-Side DAW-ITQ    │──▶│ Linux :11435 │ │ Tell User +  │
                   │ • Scale-First Anneal   │   │ S25   :11436 │ │ Escalate +   │
                   │ • Dense-Skeleton FFN   │   │ ($0 / token) │ │ Learn Fix    │
                   └────────────────────────┘   └──────────────┘ └──────────────┘
```

---

## Real-Silicon Benchmarks (Measured on Hardware)

### 1. LittleBit-3.5 Novel Compression & Single-8GB-GPU QAT (`NVIDIA RTX 3060 Ti 8 GB`)
| Method | Metric | Measured Result | Inference Overhead |
|---|---|---|---:|
| LittleBit-1 (`Dual-SVID`) | Salient output error (`2048×2048`, `0.55 bpw`) | `0.6097` (`cos 0.793`) | 0 bytes |
| LittleBit-2 (`Joint-ITQ`) | Salient output error (`2048×2048`, `0.55 bpw`) | `0.3779` (`cos 0.942`) | 0 bytes |
| LittleBit-3 (`Input AW-ITQ`) | Salient output error (`2048×2048`, `0.55 bpw`) | `0.2894` (`cos 0.969`) | 0 bytes |
| **LittleBit-3.5 (`Dual DAW-ITQ`)** | **Salient output error (`2048×2048`, `0.55 bpw`)** | **`0.2484` (`-34.3%` vs LB2 · `cos 0.980`)** | **0 bytes / 0 FLOPs** |
| **Scale-First + Sink-Free MSE (Full 0.55 bpw)** | Qwen3-0.6B CE PPL (`42.2 s`, `3.59 GiB` VRAM) | `485,165,195 → 2,046.5` (loss `57.38 → 14.58`, `-74.6 %`) | Standard GGUF |
| **Dense-Skeleton Hybrid (`DAW-ITQ` FFNs)** | Qwen3-0.6B CE PPL (140 steps, 96.7s, `2.84 GiB` VRAM) | `1,778,763 → 44.88` (`229.7 MiB` GGUF) | Standard GGUF |

### 2. Inference Throughput (Patched Dual-Dialect `llama.cpp` b12257)
| Hardware | Model | Size | Prefill | Decode |
|---|---|---:|---:|---:|
| **Linux RTX 3060 Ti (Vulkan `-ngl 99`)** | `qwen3 0.6B Q1_0` (LittleBit format 1, 10 threads) — no `.gguf` named in the log, so no filename | — | **14,490 tok/s** | **199.9 tok/s** |
| **Linux RTX 3060 Ti (Vulkan `-ngl 99`)** | `qwen3 0.6B Q4_K - Medium` (10 threads) — file from the launch command: `qwen3-0.6b-lb35-skeleton-q4_k.gguf` | — | **11,909 tok/s** | **248.4 tok/s** |
| **Linux RTX 3060 Ti (Vulkan `-ngl 99`)** | `qwen3-0.6b-lb35-skeleton-140` (140-step) | 230 MiB | not captured | not captured |
| **Linux RTX 3060 Ti (Vulkan `-ngl 99`)** | `qwen3-0.6b-hermes-lb3-q4_k.gguf` (LittleBit-3, quantized `2.52 BPW`, `123.2 MiB` on disk) | 123 MiB | **14,427 tok/s** | **199.6 tok/s** |
| **Linux Ryzen 9 3900X + RTX 3060 Ti Hybrid** | [`Qwen4-35B-A3B-Uncensored-AD-Q4_K_M`](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF) (`--cpu-moe`) | 35.93 GiB | 1.71 tok/s (cold) | **3.70 tok/s** (`6.11 GiB` VRAM) |
| **Samsung Galaxy S25 Ultra (`SM-S938W`, 6T `i8mm`)** | `littlebit-qwen3-0.6b-q4_k.gguf` (pushed file, `125.1 MiB`; log description `qwen3 0.6B Q1_0`, 6 threads) | 125 MiB | **944.8 tok/s** | **133.7 tok/s** |

### 3. Three arms, 128/64 window (`littlebit bench`, `-t 10`, temp 0)
Median per arm over 7–9 runs on the RTX 3060 Ti box, later rounds interleaved,
`/proc/loadavg` 8.74–11.70 on 24 cores while other work ran. The spread is real,
so the median is the figure and the range is quoted beside it.

| Arm | Model file | Offload | Runs | Decode median (range) | Ratio (decode) |
|---|---|---:|---:|---:|---:|
| F16 / CPU | `qwen3-0.6b-hermes-fluent-f16.gguf` | `-ngl 0` | 7 | **19.01** (15.04–19.45) | baseline |
| Q4_K_M / CPU | `qwen3-0.6b-hermes-fluent-q4_k_m.gguf` | `-ngl 0` | 7 | **46.30** (37.84–48.91) | **2.44×** — quant only |
| Q4_K_M / Vulkan | `qwen3-0.6b-hermes-fluent-q4_k_m.gguf` | `-ngl 99` | 9 | **276.28** (246.37–299.85) | **5.97×** — offload only; **14.53×** bundle |

One question, one variable per ratio. Against the 5/24 run, the longer window
moves the CPU arms more than the card (F16 `22.17 → 19.01`, Q4_K_M CPU `59.76 →
46.30`, Vulkan `292.87 → 276.28`), so the short window flattered the quant ratio
and understated offload.

**Footnote — the 5-token / 24-generated single run** (`The capital of France is`,
`--temp 0 -n 24`, one command): F16/CPU 22.17, Q4_K_M/CPU 59.76, Q4_K_M/Vulkan
292.87 decode; ratios 2.70× / 4.90× / 13.21×. Kept as the provenance-complete
single record (assistant msg `2228` → tool msg `2230`); the table above supersedes
it as the headline.

Every row in tables 1 and 2 is a single captured run with its raw output in a
Hermes session log, not a best-of-N; table 3 is a median of 7–9 runs with the
range shown. `scripts/bench/README.md` lists the session and message id for each
figure, and `scripts/bench/extract_benchmarks.py` re-derives them from those logs.

Seven honest notes on these tables:

- The four error figures in rows 87–90 are the `salient_out_err` column of one
  record — gemeni msg 2011, `Matrix 2048x2048, rank=264, bpw=0.5489`, lines
  `0.60968 / 0.37794 / 0.28941 / 0.24836`. They are printed to 4 decimals from the
  record's 5, so a literal grep for `0.6097` or `0.2484` misses them. The same
  record also prints `rel_out_err`, and on that column the novel method does not
  win: `0.62207 / 0.37897 / 0.28952 / 0.30599` — LB3.5's `-34.3%` is a salient-column
  result, and its `rel_out_err` is 5.7% worse than LB3's.

- `0.55 bpw` in the first table is the training **target**, not a measured rate. The
  2048×2048 bench record for this comparison (gemeni msg 1645) prints
  `"target_eff_bit": 0.55, "actual_eff_bit": 0.5489`, and the checkpoint configs on
  disk (`models/*/littlebit_ckpt/littlebit_config.json`) record `"actual_avg_bpw"`
  of `0.5379` (LittleBit-3 Hermes) to `0.5445` (the two skeletons). The labels keep
  `0.55 bpw` because that is the setting the rows were trained at; the achieved
  bit rate is the second number.
- The `Scale-First + Sink-Free MSE` row previously read `66,312 → 2,046.5 (32.4× lower)`.
  Those are two different runs stitched together: `66,312` was the end PPL of a
  16-step run and `2,046.5` the end PPL of the 42.2 s run whose actual start was
  `485,165,195`. The ratio was arithmetic across unrelated experiments. Both runs
  are real; the row now quotes one run's own start and end.
- The 140-step skeleton's throughput **has no publishable number**, and that is now
  measured, not assumed. The training run (PPL `1,778,763 → 44.88` in 96.7 s) is
  real. Its generation is not: 4 prompts × 3 runs at temperature 0, 64 tokens each,
  on the 3060 Ti produced **0 clean samples out of 12** — every one locks into a
  phrase loop within 64 tokens (`not not not …`, `user's's's's …`), and decode
  lands between **265.5 and 289.7 tok/s** (median `278.1`); the fastest of the
  twelve (289.67, neutral prompt, run 0) is itself a loop. A rate measured on
  those would describe the repetition, not the model. The run itself — artifact
  path and byte size, exact `llama-server` invocation, per-sample decode/prefill
  and repeat unit — is kept in
  [`scripts/bench/captures/skeleton140-redteam-3060ti.json`](scripts/bench/captures/skeleton140-redteam-3060ti.json).
  Reproduce with `scripts/bench/skeleton140_redteam.py`; it exits 1 when it finds
  no clean sample, which for this checkpoint is every time, so it is a recipe and
  not a gate.
- The earlier `279.6 tok/s` in this row was that loop, and it was measured on the
  **32-step** build, not the 140-step one. The extractor now rejects any sample
  whose completion is a repeating unit; a loop emits one token forever and always
  scores fastest, which is how it got in.
- The two 128/64 Vulkan rows (`qwen3 0.6B Q1_0` at `14,490 / 199.9` and LittleBit-3
  at `14,427 / 199.6`, 10 threads each) are different artifacts whose prefill lands
  0.43% apart and decode 0.15% apart. The prefill column is thread-bound and does
  not separate artifacts; neither row is a re-run of the other.
- Table 3 is medians because a single 128/64 run on this desk is a coin flip. The
  opening pass ran 8–21% under the mean of everything after it (`15.07 → 19.08`,
  `38.66 → 46.89`, `256.2 → 280.1`) with loadavg 8.74–11.70 from other work on the
  same 24 cores, so the 7/7/9-run median with its range is the most this box
  carries; the captures are cited by profile (`4hedron-scary:80665`, `80693`,
  `80719`, `80737`, `80749`). The 5/24 footnote is 24 generated tokens per leg at
  temperature 0, and its Q4_K_M legs repeated a clause inside that window.


The 35B row is a public model, not a private name: base
[`Qwen/Qwen4-35B-A3B`](https://huggingface.co/Qwen/Qwen4-35B-A3B) (Apache-2.0),
quantised by [`AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF`](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF),
downloaded as the two shards named above. Verify your copy before trusting the
numbers:

| Shard | Bytes | SHA-256 |
|---|---:|---|
| `…-00001-of-00002.gguf` | 24,496,398,624 | `0348b2cef11d8364a3c24da4ff85bcedda56e1d2bf32a8c6920f3045b107eb82` |
| `…-00002-of-00002.gguf` | 14,080,315,584 | `4efe6316660dd33f098820555c7f94b5c4d8c895421185b228314be08c8fd651` |

The 6.11 GiB VRAM figure is what `llama-server --cpu-moe --moe-cache-mib 2048 --fit on`
holds on the card; the experts stay in system RAM. The launch record prints
`6254 MiB, 1581 MiB, 8192 MiB`, and `6254 / 1024 = 6.11 GiB` — the row previously
read 6.25 GiB, which is the `/1000` value wearing a GiB label, inconsistent with
the `/1024` figures beside it.


Benchmarks are measured on the named hardware, not vendor numbers: tables 1 and 2 are single captured runs, table 3 is a median of 7–9. Every published figure traces to a run: [`scripts/bench/README.md`](scripts/bench/README.md) maps each one to its message id, records the two figures we withdrew and why, and `python3 scripts/bench/extract_benchmarks.py` re-extracts the lot. Apache-2.0, with one carve-out in five lines below.


---

## Install

Mission Control is stdlib-only. There is nothing to `pip install` to run it.

```bash
git clone https://github.com/Lobotomy-Labs/littlebit-hermes.git littlebit && cd littlebit
bash scripts/install.sh   # one go: venv + prebuilt llama-server + 378 MiB model, no cmake (~45 s)
make setup      # or step by step: creates .venv, checks Python >= 3.10, prints a preflight report
make test       # the full suite; no GPU, no network, no model weights needed
make start      # Mission Control on :11437
```

`scripts/install.sh` is idempotent — a second run checks what is already there and
takes 0.3 s — and takes `--desktop` (adds the app-menu entry) or `--start` (boots
Mission Control when it is done).

**Watch it before you trust it:** `make demo` runs three work-shaped prompts through
the gate (all three refuse, with the reason and the escalation — no model needed) and,
when a trained arm is on disk, grades it against the support-triage pack's own three
cases with `scripts/eval_skills.py` on a throwaway port. `make demo --no-execute` is
the refusal half alone; `make demo --fetch` downloads the 378 MiB support-triage arm
(`fast-local-customer-suppor-qwen3-06b-q4_k_m.gguf`, 396,704,608 B, sha256 `6033c7db…` —
the fourth asset on the v0.1.3 release) and, if it is missing, the 15 MB prebuilt
`llama-server` from the same release (both sha256 checked), so the executing half runs
from a fresh clone that has never trained anything and has never run `make runtime`.

**What the trained skills actually score.** On the six packs that have a trained arm in
this checkout — 15 of their own eval cases, graded by `scripts/eval_arms.py` — **11 pass
and 4 fail**: support-triage 3/3, sec-code-audit 2/2, sec-log-watch 2/2, sec-recon 2/2,
website-builder 1/3, mimic-s25-phone 1/3. The four misses were read, not dismissed: an
invented tool name the pack's allowlist refuses, an abstain case answered with a tool
call instead, a page that spent its token budget before writing, and a tool call buried
in an `ABSTAIN:` line. The cases are the packs' own smoke tests, not a benchmark —
[docs/BUSINESS.md](docs/BUSINESS.md) has the row, including the questions it answers
with "not measured".

Supported today: **Linux x86_64** with `bash`, GNU `make` and Python ≥ 3.10. Windows
x86_64 has two zips, both on the [v0.1.3 release](https://github.com/Lobotomy-Labs/littlebit-hermes/releases/tag/v0.1.3):
a chat-only one (`littlebit-hermes-windows-x86_64.zip`, LittleBit-patched llama-server +
bundled chat page) and a **console** one (`littlebit-hermes-console-windows-x86_64.zip`,
embeddable CPython 3.12 + `hub/ reflex/ packs/` + the LittleBit-patched server) exercised under Wine 12
and, for the chat server and launcher, on a GitHub `windows-latest` runner — not yet on a
physical Windows machine; see `docs/WINDOWS.md`. Build inputs and scripts are in
`packaging/windows/`. Android has a buildable APK (`android-app/`, run on an
Android 13 emulator and on a Galaxy S25 Ultra, Android 17); the ADB shell deploy stays in
`android-bundle/`. The APK carries **one gated skill** — support-triage, the same
`packs/support-triage.json` triggers and JSON contract enforced in the WebView page;
anything else returns `ABSTAIN: no_matching_skill`. It ships the trained arm instead
of the base model; no ledger, no other skill, no console.
macOS is untested.

A per-user desktop entry: `./scripts/install-desktop.sh` adds **LittleBit Hermes** to
your app menu with no root; clicking it starts Mission Control and opens it in the
default browser.

**Install it as an app (PWA).** The console serves a web-app manifest
(`/manifest.webmanifest`), a 192 and a 512 icon (`/pwa/`) and a service worker
(`/sw.js`). Open it in Chrome or Edge and choose *Install* — it lands on a Windows
desktop or a Linux app list with no store and no build step. A service worker only
runs in a secure context, so this works at `http://127.0.0.1:11437` (and on a phone
via `adb reverse tcp:11437 tcp:11437`, then `http://127.0.0.1:11437` there); a bare
LAN IP over plain HTTP will offer a bookmark, not an install. The worker is
network-first and never caches `/api/`, so the panel shows live machine state; the
icons are generated from the shared Hermes reference drawing with `bot-avatars app-icon --sizes 192,512 --out packaging/pwa` (the old Pillow script is archived in `attic/make_pwa_icons.py`).

`make setup` ends by running `scripts/doctor.py`, which prints every piece of the
stack as measured right now — interpreter, `llama-server` binary, `.gguf` weights,
GPU, free ports, disk — and the exact command that fixes each gap. Run it any
time with `make doctor`; nothing in it is assumed.

### The Hermes plugin

Two directories, one copy each: `hermes-plugin/littlebit-runtime/` (tools and the
`post_llm_call` hook) and `hermes-plugin/model-providers/littlebit/` (the
`littlebit` OpenAI-compatible provider). Install by copying each under
`~/.hermes/plugins/` at the same relative path; `python3 hub/verify_provider.py`
then probes the installed provider. Layout table: `docs/ARCHITECTURE.md`.

### Getting weights and the inference binary

`make start` boots the console with no model at all, so the UI is useful before
any download. A live chat server needs two more pieces:

```bash
make model      # Qwen3-0.6B Q4_K_M, 378 MiB, SHA-256 verified against HF LFS metadata
make runtime    # builds llama-server + llama-quantize from runtime/ (~3 min cold, needs cmake)
make start      # now serves an OpenAI-compatible API on :11435 too
```

`make runtime` builds with Vulkan when `glslc` is on PATH (or under the Android
NDK's `shader-tools`), and falls back to a CPU-only binary when it is not — either
way you get a working `llama-server`, only the GPU offload differs. Force one with
`make runtime-vulkan` or `make runtime-cpu`. SPIRV-Headers is fetched and installed
into `runtime/third_party/` automatically, never system-wide.

Compile concurrency is capped by installed RAM, not just core count: the Makefile
formula (`MemTotal_GiB / 3`, min 2, capped by `nproc`) picks `JOBS=10` on the 32 GB
timing box and `JOBS=5` on a 16 GB one. Measured peak per translation unit is
1.87 GiB for `mul_mm.comp.cpp`, 1.02 GiB for `ggml-vulkan.cpp`, 0.32 GiB for
`mul_mat_vec.comp.cpp` and 88 MiB for `ggml.c`, so all five heaviest overlapping is
~3.4 GiB; the default 5 fits a 16 GB box, and `make runtime JOBS=4` is margin for a
desktop that is also using the RAM.

Measured cold from empty build directories on the 24-core Ryzen 9 3900X box
(`JOBS=10`): 2 m 47 s and 3 m 35 s, of which 136–140 s was the compile itself and
the rest fetched and configured `llama.cpp`. A 16 GB box runs fewer jobs.

Both are optional and both fail loudly rather than silently: a truncated model
fails its checksum, a missing binary is reported by `start.sh --check` before
anything launches.

### Prebuilt binary (no cmake)

The `v0.1.3` release ships a prebuilt `llama-server` for Linux x86_64 — a 44 MB binary
(15 MB tarball), Vulkan, built from `runtime/`. It runs on libvulkan, libstdc++ and
libgomp and nothing else from the repo; it loads the LittleBit format as well as plain
GGUF.

```bash
curl -LO https://github.com/Lobotomy-Labs/littlebit-hermes/releases/download/v0.1.3/llama-server-linux-x86_64.tar.gz
mkdir -p dist/linux-x86_64
tar xzf llama-server-linux-x86_64.tar.gz -C dist/linux-x86_64/
(cd dist/linux-x86_64 && sha256sum -c SHA256SUMS)
./start.sh --check
```

`dist/` is gitignored, so a fresh clone has no `dist/linux-x86_64/` to extract into —
the `mkdir -p` is required; without it `tar` exits 2 with `Cannot open: No such file or
directory`. The tarball carries `SHA256SUMS`; the check prints `llama-server: OK` and
the binary reports `version: 0.9.0-dev (build 12257)`.

A stock upstream llama.cpp release binary does **not** work for LittleBit-dialect
GGUFs — it exits with `check_tensor_dims: tensor 'blk.0.attn_q.weight' not found`.
It does load the default `make model` Qwen3-0.6B Q4_K_M, so upstream binaries are
usable for that one path and nothing else here.

### Runtime CLI

`hub/runtime_mgr.py` is the lifecycle manager `start.sh` calls. It works on its
own, and every subcommand exits non-zero when the action failed:

```bash
python3 hub/runtime_mgr.py start models/qwen3-0.6b-base/qwen3-0.6b-base-q4_k_m.gguf --port 11435
python3 hub/runtime_mgr.py status
python3 hub/runtime_mgr.py stop --port 11435
python3 hub/runtime_mgr.py verify some-model.gguf
```

| Flag | Default | Meaning |
|---|---|---|
| `--port` | `11435` (`$LITTLEBIT_API_PORT`) | listen port; `stop` only touches this port |
| `--host` | `127.0.0.1` | bind address |
| `--alias` | model stem | name clients pass as `model` |
| `--ngl` | auto from detected VRAM | layers offloaded to GPU |
| `--threads` | auto from CPU | CPU threads |
| `--ctx` | auto from VRAM | context window |
| `--draft-model` | none | speculative-decoding draft GGUF |
| `--wait` | `90` | seconds to wait for `/health` before reporting |
| `--force` | off (`start` only) | replace whatever is already listening on the port, even a process this manager did not start |

| Piece | Needed for | Size | Skip it and |
|---|---|---|---|
| Python >= 3.10 | everything | 0 | nothing runs |
| `make model` | live chat | 378 MiB | console still boots, API stays down |
| `make runtime` | live chat | ~3 min cold build | console still boots, API stays down |
| `requirements-train.txt` + cu124 torch | training / compression only | 5.4 GiB installed (2.9 GiB downloaded) | training refuses, inference unaffected |
| `requirements-train.txt` + CPU torch | training / compression only | 1.4 GiB installed | training refuses, inference unaffected |

> Training-stack sizes are fresh `python3.12 -m venv`s measured on this box 2026-12-17.
> The header's route — `pip install torch --index-url https://download.pytorch.org/whl/cu124`
> then `pip install -r requirements-train.txt` — takes 380 s + 34 s and lands at
> 5,798,503,627 bytes (`nvidia/*` 2.87 GB, `torch` 1.62 GB, `triton` 0.46 GB); the CPU
> index takes 61 s and lands at 1,529,521,184 bytes (`torch` 0.90 GB). The old `~3 GiB`
> is the cu124 download, not the installed venv.

### Environment overrides

Every path is resolved from the script's own location, so a fork works anywhere.
Nothing needs to be exported, but each can be:

`LITTLEBIT_ROOT`, `LITTLEBIT_PROJECT_ROOT`, `LITTLEBIT_PYTHON`, `LITTLEBIT_MODEL`,
`LITTLEBIT_MODEL_DIR`, `LITTLEBIT_MODELS_DIR`, `LITTLEBIT_BIN`, `LITTLEBIT_TRAIN_PYTHON`,
`LITTLEBIT_HOST`, `LITTLEBIT_HUB_PORT`, `LITTLEBIT_API_PORT`, `LITTLEBIT_ANDROID_PORT`,
`LITTLEBIT_BASE_URL`, `LITTLEBIT_ANDROID_BASE_URL`.

`LITTLEBIT_PROJECT_ROOT` is the plugin's spelling for the repo root (the `post_llm_call`
hook reads it before `LITTLEBIT_ROOT`).

`LITTLEBIT_MODELS_DIR` points local model discovery (console, preflight, `start.sh`) at an
external weights tree; `LITTLEBIT_MODEL_DIR` names the `make model` download directory.
The `littlebit` model provider and the runtime plugin's tool defaults follow the same
port variables (or the explicit `LITTLEBIT_BASE_URL` / `LITTLEBIT_ANDROID_BASE_URL`) at
call time, so a stack moved off 11435/11436 moves as one piece.

Hermes-side paths read `HERMES_HOME`; when it is unset, the hot-loader
(`reflex/hotload.py`) and the dataset builder (`littlebit3/trainer.py`) use the
single profile under `~/.hermes/profiles`, or `~/.hermes` when there are zero or
several — never a named profile.

### Using Inside Hermes Agent (`a-littlebit-of-hermes`)
* Switch Hermes to your running local model: `/model qwen4-local` (or `/model s25-ultra`)
* Import all existing `~/.agents/skills` & session history: `/littlebit reflex ledger` or `littlebit_reflex(action="hotload_sync")`
* Crystallize a workflow into a reusable multi-client skill: `littlebit_reflex(action="crystallize", skill_id="client-website-builder", ...)`
* Train & auto-export on your GPU: `littlebit_train(action="train_littlebit3", model_id="Qwen/Qwen3-0.6B", skeleton_hybrid=True)`

### FreeHand as a second harness (optional, local, no API key)

[`microsoft/FreeHand`](https://github.com/microsoft/FreeHand) is a small agent harness (one bash tool, ~200-word prompt). Pointed at this repo's own `llama-server` (`--provider openai-chat`), it gives a free second loop to test models and to work on the repo:

```
scripts/freehand-local.sh -m ~/.cache/lb-models/qwen3-4b-instruct-2507-q4_k_m.gguf \
  -p "Using bash, print the first line of README.md, then reply with exactly that line." --effort low
# ├─ $ head -n 1 README.md | tail -n 1
# │    # A LittleBit Of Hermes
# qwen3-4b-instruct-2507-q4_k_m · low · context 1.0K · session in 1.9K (50% cached) out 65 · done
```

The script starts its own `llama-server` on port 11439, waits for the model, runs FreeHand, and stops the server on exit. Measured 2026-12-17 on the RTX 3060 Ti:

| model | FreeHand loop |
|---|---|
| Qwen3-4B-Instruct-2507 Q4_K_M | completes the loop, used an absolute path, printed the right line |
| Qwen3-1.7B | 2-turn `echo` loop works; on "how many lines is README.md" it ran `cat` in the wrong cwd and reported `0 lines` |
| shipping `support-triage` v2 arm (0.6B) | failed: emitted a fake bash result without calling the tool |

So 4B is the smallest untuned local model that reliably drives FreeHand here, and the 0.6B arm only works inside its own contract gate — do not expect it to behave as a general agent in a generic harness. FreeHand's own frontier route needs a provider key (OpenRouter was over its limit during this test); the local route needs none.

**Does the phone arm need 4B?** No — and the first answer here was wrong about
why. With the gate's short prompt the untuned 4B answered in its own vocabulary
(`Technical Support`, `High`) — 1/12 conforming. Spell the allowlist out in the
prompt (queues, P0..P3, "reply with exactly `ABSTAIN: legal_or_contract`") and the
same untuned 4B jumps to **9/12**: every queue right, two severity calls one step
low (P1 for the org-wide 403 and the 3-hour outage — escalate true, so the gate
policy holds), and the cancel-contract ticket still JSON, which the gate's regex
catches. That is a prompt gap, not capacity. On the trained 0.6B arm the longer
prompt goes 9/12 → 10/12 but moves which ticket breaks, so the phone keeps the
shorter one: its vocabulary is trained in, and the gate covers the rest. Target
stays 0.6B at 396 MB rather than 2.5 GB. Table: `docs/ANDROID.md`.

**Where the contract text has to live inside FreeHand:** FreeHand loads an
`AGENTS.md` (or `CLAUDE.md`) from the repo root down to the working directory
into the session's first-message context (`session.py`, `PROJECT_FILES`). With
the support-triage allowlist written into `AGENTS.md`, the same untuned 4B
gave valid allowlist JSON on 4 of 5 test tickets (`account_auth P1` for the
staff 403, `engineering_bug P1` for the outage, `billing P3` receipt,
`feature_request P3` dark theme) and missed only the subpoena (JSON instead of
`ABSTAIN`). Without `AGENTS.md` it did not stay on the task at all — prose
answers, context overflows, one run wrote a placeholder receipt file. A
`SKILL.md` in `.freehand/skills` is only a name/description the model is told
about and did not bind the 4B; `AGENTS.md` did.

The three channels, measured on the same untuned Qwen3-4B:

| where the contract text sits | 4B result |
|---|---|
| prompt, allowlist named | 9/12 conform; every queue right, two severity calls one step low |
| `AGENTS.md` (or `CLAUDE.md`) in the repo root | 4/5 valid JSON; with the abstain rule added, 2/3 legal tickets abstain — the **cancel-contract ticket still returns `account_auth P1` JSON** |
| `.freehand/skills/<name>/SKILL.md` | 0 — the model is told the skill exists, and is not bound by it |

That cancel-contract boundary is the one thing no prompt or file held at 0.6–4B —
it is the job of a deterministic rule, which is what the phone gate's regex is.

---

## Included Skill Packs (`packs/`, nine files)
* **`website-builder`** — Parameterized multi-client responsive website scaffolding & targeted `<plan>` edits (abstains on payment/auth/compliance backends).
* **`support-triage`** — Ticket classification, SLA severity JSON, and mandatory escalation on legal/chargeback disputes.
* **`devops-ops`** — Strictly read-only log & service diagnostics (blocks destructive commands).
* **`sales-crm`** — Private on-prem call-notes-to-CRM BANT JSON extraction.
* **`hermes-coder`** — Schema-locked codebase search, file reads, and REA verification reflexes.
* **`mimic-s25-phone`** — "Hey Mimic" voice control for a Galaxy S25 Ultra and the PC beside it: apps, timers, Maps, media, camera.
* **Security Swarm** — `sec-code-audit` (vulnerability review over snippets with an LSP gate), `sec-log-watch` (auth/SIEM log anomalies as alert JSON), `sec-recon` (nmap/ss output into asset inventory JSON).

---

## Screens

![Reflex tab gate tester: ABSTAIN — ESCALATE with the five gate checks](docs/media/refusal.png)

*The same refusal at gate level: all five checks rendered, three failing, `reason=muscle_memory_untrained` at 5 ms.*

![Terminal output of scripts/abstain_evidence.py — three prompts, three refusals, 3/3 prompts refused and escalated](docs/media/abstain-walkthrough.gif)

*All three captures reproduce with `python3 scripts/abstain_evidence.py` — an 8-second terminal clip, three prompts, exit non-zero on any `execute`: two matched untrained skills (`muscle_memory_untrained`) and a scraper request that names no skill (`no_matching_skill`).*

## Documentation
* [Architecture & LittleBit-3.5 Math](docs/ARCHITECTURE.md)
* [Benchmark provenance — every number traced to its run](scripts/bench/README.md)
* [License map — what ships, what it came from](docs/LICENSE-MAP.md)
* [Business Deployment, ROI & Privacy](docs/BUSINESS.md)
* [Security & Abstain-First Safety Model](SECURITY.md)
* [Android app — build, what ran, what has not](docs/ANDROID.md)
* [Windows zip — build, Wine run, what has not](docs/WINDOWS.md)
* [Media layer — image/speech/music/video jobs, what ran and what is manifest-only](docs/MEDIA.md)
* [Contributing](CONTRIBUTING.md)

## Rattle core

The pure decisions live in a Rattle core (`rattle/core/src/main.rt`, Rust dialect, `--unproved`) with a Rust twin,
golden vectors and a differential sweep; `rattle/check.sh` builds the core and runs the vectors and
the sweep against the twin. See [rattle/README.md](rattle/README.md).

```sh
bash rattle/build.sh
bash rattle/check.sh
```

## License

Apache-2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).

One qualification, because it is the first thing a company checks and the last
thing a hobby README says. The vendored `runtime/` tree is a fork of an
Apache-2.0 project (69 of its 71 files byte-identical, 2 modified with their
changes noted in-file). Four of its scripts — `runtime/tools/llm/train.py`,
`make_littlebit_checkpoint.py`, `official_loader.py`, `runtime/tools/ncm/train_sudoku.py`
— need a SamsungLabs/LittleBit checkout under **CC BY-NC 4.0** and produce
non-commercial results. Nothing in `hub/`, `reflex/` or `littlebit3/` calls them;
training through Mission Control does not touch them.

So: running the console, training through `littlebit3/trainer.py`, quantising and
serving GGUF weights is Apache-2.0 and commercial use is permitted. Running those
four scripts is not. Weights inherit their base model's license either way.

`littlebit3/` is an independent implementation, not a fork: 4 shared identifier
names out of 452 (`__init__`, `backward`, `forward`, `main`) and 6 of 801 lines of
40+ characters, all generic library boilerplate. [docs/LICENSE-MAP.md](docs/LICENSE-MAP.md)
has the full file-by-file provenance and the commands to reproduce every number.

