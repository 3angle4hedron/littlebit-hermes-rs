# Deployment, cost and what nobody has measured

This page exists because a business reader asks a different question from a
developer: *what does it cost, what can I rely on, and what is unproven.* The
answers below are the ones that have a measurement behind them. Where there is no
measurement, it says so instead of estimating.

There is no price list, no per-seat figure and no ROI number here, because none
has been measured. Anyone quoting one from this repository is guessing.

## What it is, in commercial terms

A local model that does a repeated task for no per-token fee, and refuses when the
task is outside what it was trained for. The asset is the skill file and the
small checkpoint, both yours to inspect; the cost is a training run on hardware
you already own, plus the one-off effort to build the skill.

The failure mode it removes: a small local model that invents an action. The
failure it does **not** remove: a trained skill being wrong. A mastered skill was
trained and passed its own eval cases. It is not a guarantee of correctness.

## Measured

| What | Value | Where it came from |
|---|---|---|
| Model size on disk | ~125 MiB (Qwen3-0.6B, LittleBit low-bit format) | the `littlebit-qwen3-0.6b` export |
| Training run, full 0.55 bpw | 42.2 s, 3.59 GiB VRAM, PPL 485,165,195 → 2,046.5 | `littlebit3/trainer.py` run, ledger row |
| Training run, dense-skeleton 140 steps | 96.7 s, 2.84 GiB VRAM, PPL 1,778,763 → 44.88 | same |
| Decode, RTX 3060 Ti | 199.9 tok/s (14,490 tok/s prefill) | `llama-server`, Vulkan |
| Decode, Galaxy S25 Ultra | 133.7 tok/s (944.8 tok/s prefill) | on-device, 128-token prompt, 64 generated |
| 35B MoE hybrid on 8 GB VRAM | 3.70 tok/s while holding 6.11 GiB VRAM | `--cpu-moe`, experts in RAM |
| Abstain behaviour | three work-shaped prompts refused with a named reason | `python3 scripts/abstain_evidence.py` |

Every figure above resolves to a message id in `scripts/bench/README.md`, and
`extract_benchmarks.py` re-derives them. If a number cannot be re-derived, it is
not published.

## Not measured — treat these as unknown

| Question | Status |
|---|---|
| Electricity cost per 1,000 requests | **not measured** |
| Accuracy on a real business task | **not measured**; the only number is six armed skills grading their own pack eval cases — **11/15 pass** (support-triage 3/3, sec-code-audit 2/2, sec-log-watch 2/2, sec-recon 2/2, website-builder 1/3, mimic-s25-phone 1/3), median 0.67 s, 5,148 output tokens, $0.0034 at named cloud prices (`scripts/eval_arms.py`). Pack cases are self-authored smoke tests, not a benchmark |
| Cost of a human building a skill | **not measured** |
| Any ROI or payback period | **not measured**; no customer has run this in production |
| Throughput under concurrent load | **not measured** on the 0.6B path |
| Windows / macOS behaviour | **Windows: Wine + one Windows 11 VM**, never on physical hardware; **macOS: unsupported** |

The "$0/token" line is exact and narrow: a request served by the local model
incurs no API charge. It does not mean the system is free to run.

## A pilot, in the order it happens

1. `make setup` — checks the interpreter, prints a preflight (`scripts/doctor.py`)
   naming anything missing and the command that fixes it.
2. `make model` — fetch Qwen3-0.6B Q4_K_M (~378 MiB) and verify its SHA-256.
3. `make runtime` — build `llama-server` from `runtime/` (needs cmake; ~3 minutes;
   falls back to a CPU-only build without Vulkan's `glslc`).
4. `make start` — console on `:11437`, API on `:11435`.
5. Install a pack or crystallize a skill from a completed cloud workflow; train it
   with `littlebit_train`; the ledger moves the skill to `mastered` only when
   trained and eval-verified.
6. Try to make it act on something untrained. It should abstain and name the
   reason. `scripts/abstain_evidence.py` is the reproduction.

Steps 2–3 are the friction today, and both have a shortcut: the release ships a
prebuilt `llama-server` (unpack it and skip 3), and `packaging/windows/` builds a
zip that has run under Wine and in a Windows 11 VM, not on physical hardware. A
macOS user still needs a shell and a compiler. See the Install section of the
README for the platform statement it keeps.

## Before a company ships this

Three things a lawyer or an ops lead will ask, with the answer already in the repo:

- **License.** Apache-2.0 for original code; `docs/LICENSE-MAP.md` lists which
  vendored files came from where and which two were modified. One real carve-out:
  four scripts under `runtime/tools/` require a SamsungLabs checkout under
  **CC BY-NC 4.0** and produce non-commercial results. Nothing on the product path
  calls them — verify that claim in the same file.
- **Weights.** The base model's license travels with any checkpoint you train.
  Qwen3-0.6B is Apache-2.0; check any other base before shipping.
- **Security.** No third-party security review has been done. The plugin exposes
  tools through the Hermes Agent; the gates limit what the *local model* can call,
  not what the agent around it can.

## Honest positioning

Pre-1.0, single maintainer, Linux and Termux only, no telemetry, no hosted
service. A team that wants to evaluate it should run the six steps above on one
machine and measure the task they care about themselves — the tooling to check a
claim is in `scripts/bench/` and takes a minute to run.
