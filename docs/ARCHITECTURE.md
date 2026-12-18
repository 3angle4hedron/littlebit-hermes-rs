# Architecture

A LittleBit Of Hermes is a loop with three parts: capture a workflow once, distill
it into a small local model, and refuse to act on anything that was never trained.
Everything else in this repository supports one of those three.

```
  cloud model + your agent            skill                      local model
  ───────────────────────→  crystallizer  →  competence ledger  →  router gate
        (build it once)       (skill +        (untrained →          (execute or
                             allowlist)       learning →            ABSTAIN)
                                              mastered)
```

The essential property is the last box. A local 0.6B model answers confidently
whether or not it knows anything, so the system never lets it decide. The router
decides, and the model only gets to act inside a skill that has been trained and
evaluated.

That ordering is the one Microsoft's Freehand harness (MIT, arXiv 2612.02442)
puts a number on from the other side. Freehand leaves every decision to the model
and wins with frontier models; its own results page shows the order reversing
below the top tier — on Terminal-Bench 4, Codex 34.9% vs Freehand 29.2% with
GPT-6 Sol, Claude Code 41.6% vs 34.9% with Sonnet 5.5, DeepSeek Harness 28.9% vs
23.8% with V4.1 Flash. Its README's line is "for weaker models these presets are
a crutch; for frontier models they become a cage." LittleBit runs the weak end of
that table on purpose: the presets — gate, ledger, allowlist — are the product.

---

## The request path

`reflex/router.py` holds the decision. `evaluate_reflex(prompt)` runs three gates —
five checks, 1A through 3 below — and returns a `ReflexDecision` with
`decision = "execute" | "abstain"`. The five booleans ride on
`ReflexDecision.gates`: `skill_matched`, `muscle_memory_mastered`,
`schema_and_safety`, `lsp_verified`, `confidence_ok`.

| Gate | Question | Fails with `reason=` |
|---|---|---|
| 1A — skill match | Does the prompt match a registered skill? | `no_matching_skill` |
| 1B — muscle memory | Is that skill *mastered* (trained and eval-verified)? | `muscle_memory_untrained` |
| 2A — schema & allowlist | Is each emitted `<tool_call>` valid JSON naming a tool in the skill's allowlist, and not a blocked destructive action? | `invalid_tool_schema`, `disallowed_tool`, `blocked_destructive_action` |
| 2B — code check | Does code the skill would run pass the verifier when one applies? | `lsp_verification_failed` |
| 3 — confidence | Do the logprobs from `llama-server` clear `confidence_floor`, and is the output not a repetition loop? | `low_confidence`, `degenerate_output` |
| — | The model refused on its own, or the server is down | `model_self_abstained`, `server_offline` |

`evaluate_chat(prompt)` is the same gates for Local Chat, with one distinction
that is deliberate: questions, explanations and greetings fall through to the
model, while anything shaped like a request to *do* work is gated. The gates cover
actions, not knowledge — a local 0.6B model will answer a general question, and
may answer it wrongly. That limit is stated in the README and is not hidden by
the router.

Failure is not an error path. An abstain carries `matched_skill`,
`confidence_floor`, `latency_ms`, the per-gate booleans, and a
`suggested_next_step` telling the caller what would clear the gate.

## Competence ledger

`reflex/competence.py` persists one record per skill with a state derived from its
own counts — `untrained` → `learning` → `mastered` — plus the tool allowlist, the
eval cases and the confidence floor. Nothing sets `mastered` by hand: it is
computed from trained examples and eval pass rate, which is what makes Gate 1B
meaningful rather than decorative.

## Repository map

| Path | What it does |
|---|---|
| `reflex/router.py` | the three gates, `evaluate_reflex` and `evaluate_chat` |
| `reflex/competence.py` | the ledger: skill state, allowlists, eval cases |
| `reflex/crystallizer.py` | cloud transcript → parameterized `SKILL.md` + training variants |
| `reflex/hotload.py` | retroactive import of `~/.agents/skills` and scrubbed session turns; `post_llm_call` capture |
| `reflex/evaluator.py` | eval cases per skill, pass rate |
| `reflex/swarm.py` | multi-model layouts: N small servers, or one base model with LoRA adapters |
| `reflex/architect.py`, `shadow.py`, `skill_shop.py`, `lsp_bridge.py`, `mcp_bridge.py` | model planning, shadow-mode comparison, skill import, LSP and MCP verification |
| `littlebit3/trainer.py` | GPU QAT / LoRA training loop, dataset assembly, job runner |
| `littlebit3/compressor.py` | DAW-ITQ and skeleton-hybrid compression of linear layers |
| `hub/web_server.py` | Mission Control: the stdlib-only console and its JSON API |
| `hub/runtime_mgr.py` | start/stop/diagnose `llama-server`, read health, own the port |
| `hub/catalog.py`, `hardware.py` | model catalogue, VRAM fit estimation |
| `packs/` | nine ship-fast skill packs (support triage, devops, security recon, …) |
| `hermes-plugin/` | the Hermes Agent plugin: tools, hooks, model provider |
| `runtime/` | the patched `llama.cpp` engine (fork, see below) |
| `scripts/bench/` | benchmark provenance: extract figures from a session log, reject loops, check the ledger |
| `scripts/doctor.py`, `abstain_evidence.py`, `fold_wordcount.py` | preflight, red-team probe, README fold measurement |

## Hermes plugin layout

Two plugins, one directory each. There is no second copy of either.

| Source | Installs to | Contains |
|---|---|---|
| `hermes-plugin/littlebit-runtime/` | `~/.hermes/plugins/littlebit-runtime/` | runtime tools, the `post_llm_call` hook, skill packs |
| `hermes-plugin/model-providers/littlebit/` | `~/.hermes/plugins/model-providers/littlebit/` | the `littlebit` OpenAI-compatible provider (`kind: model-provider`) |

Hermes discovers a provider plugin at `plugins/model-providers/<name>/`, which is
why the provider lives in the plural directory. An early duplicate at
`hermes-plugin/model-provider-littlebit/` was byte-identical and unreferenced; it now
sits in `attic/` and `tests/test_plugin_layout.py` fails if a copy reappears.
`hub/verify_provider.py` probes the installed provider through the Hermes API.

## Training path

The compressor and trainer turn a HF checkpoint into a small GGUF.

- `compressor.py` factorises linear layers with activation-weighted Joint-ITQ and
  can keep attention and boundary blocks dense while compressing the middle FFNs
  (`--skeleton-hybrid`).
- `trainer.py` runs the QAT loop against cached teacher logits/hidden states,
  then exports GGUF.
- What that produced, measured: the matrix benchmarks in the README section 1 are
  `2048×2048` linear-layer error against the full-precision output, and the two
  PPL rows are full Qwen3-0.6B runs. Each is traceable to a recorded run — see
  `scripts/bench/README.md`.

## Runtime

`runtime/` is a fork of `GritHat/littlebit-runtime` (Apache-2.0), which adds
LittleBit layers to `llama.cpp` at tag `b12257`. Two GGUF metadata dialects exist
in the wild and the fork loads both; `docs/LICENSE-MAP.md` records which files are
byte-identical to upstream and which two were modified.

The engine is only needed for the LittleBit low-bit format. The default model path
(`make model`) downloads a standard `Q4_K_M` GGUF.

## Provenance tooling

Benchmark claims in this repository are checked rather than asserted:

- `scripts/bench/extract_benchmarks.py` re-derives every published figure from the
  Hermes session log that recorded it, and classifies each sample. A model stuck
  on one token decodes fastest, so a sample whose completion is a repeating unit
  is marked `DEGENERATE` and cannot be published.
- `--check-ledger` fails when a message id cited in the ledger no longer exists in
  the database.
- `scripts/fold_wordcount.py` measures the README fold two ways and fails when the
  two definitions disagree, so a relocated rule cannot change the count without
  changing the page.

## What is deliberately not here

- **No bundled weights.** `make model` fetches a public GGUF and verifies its
  SHA-256; nothing binary is committed.
- **No gated knowledge.** The gates govern actions. There is no claim that the
  local model knows facts.
- **No guarantee that a mastered skill is correct** — only that it was trained,
  eval-verified against its own cases, and stayed inside its tool allowlist.
- **No macOS support.** `start.sh` is bash and `make` is GNU make, so the supported
  path is Linux x86_64. Two other platforms have code and partial evidence but no
  support claim: `packaging/windows/` builds two zips that ran under Wine and on a
  GitHub `windows-latest` runner (Windows Server) — not on physical Windows
  hardware — and `android-app/` builds an APK that ran on an Android 13 x86_64
  emulator and on a Galaxy S25 Ultra (Android 17, arm64-v8a). The README support
  line stays at Linux until one of them runs on a physical Windows machine.
