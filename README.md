# littlebit-hermes-rs

**Abstain first. A local skill runtime that refuses until it is trained.**

<br>

[![CI](https://github.com/hunterlaidlawwork/littlebit-hermes-rs/actions/workflows/ci.yml/badge.svg)](https://github.com/hunterlaidlawwork/littlebit-hermes-rs/actions/workflows/ci.yml) [![Audit](https://github.com/hunterlaidlawwork/littlebit-hermes-rs/actions/workflows/audit.yml/badge.svg)](https://github.com/hunterlaidlawwork/littlebit-hermes-rs/actions/workflows/audit.yml) [![version](https://img.shields.io/badge/version-0.1.0-blue.svg)](https://github.com/hunterlaidlawwork/littlebit-hermes-rs/releases) [![license](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

<p align="center"><img src="docs/img/header.png" alt="littlebit: abstain first. A local skill runtime for Hermes Agent. A reflex gate card showing a matched skill that abstains as muscle_memory_untrained." width="760"></p>

Every local assistant wants to answer. That is the wrong default for a local skill runtime: a small model with a tool list will just as happily invent a refund decision as classify a ticket. littlebit starts from the other end. A prompt is matched against a **competence ledger**, and unless a skill has been trained and eval-verified, the runtime abstains and says exactly why — and how many examples the skill still needs.

That rule holds everywhere. Installing a pack, hot-loading a `SKILL.md`, creating a pack or teaching an example only collects material; none of them makes a skill `mastered`. Only a training result does, above 5 trained examples and a 0.80 eval pass rate.

It is the Rust rebuild of [`littlebit-hermes`](https://github.com/hunterlaidlawwork/littlebit-hermes) (Python original at `7450b7c`, app version `0.1.3`): one binary, `littlebit`, no Python runtime. The router, ledger, hot-load and pack decisions are pinned against golden vectors captured from the Python. New here? Start with the **[user manual](docs/MANUAL.md)**.

## One command

Ask the gate about a prompt it has no skill for:

```
$ littlebit --root . reflex evaluate --prompt "what is the capital of France"
{
  "decision": "abstain",
  "reason": "no_matching_skill",
  "honest_message": "I don't know how to handle this locally yet — there is no trained skill muscle memory matching this request. I won't guess or run an unverified action. Escalate to your primary model, and once solved, teach me so I can handle it locally next time.",
  "matched_skill": null,
  "skill_status": "untrained",
  "match_score": 0.0,
  "confidence": 0.0,
  "confidence_floor": 0.72,
  "response_text": "",
  "tool_call": null,
  "should_escalate": true,
  "suggested_next_step": "Install a matching business skill pack or record an example via littlebit_reflex(action='teach').",
  "latency_ms": 0.0,
  "model_used": "",
  "gates": {
    "skill_matched": false,
    "muscle_memory_mastered": false,
    "schema_and_safety": false,
    "lsp_verified": true,
    "confidence_ok": false
  }
}
```

Install a pack and ask about something it covers, and the answer is still `abstain` — this time with the skill named and the training it still needs. `sh examples/demo.sh` prints:

```
== 3. install support-triage, then evaluate a matching prompt -> abstain / muscle_memory_untrained
  decision: "abstain",
  reason: "muscle_memory_untrained",
  matched_skill: "support-ticket-classify",
  match_score: 1.0,
```

The gate is a dry run: no model call, no network, no state change. `littlebit --root . packs verify` checks the nine shipped packs first — structure, the ABSTAIN boundary, eval cases, the tool allowlist, and a self-test that a freshly installed pack abstains.

## Part of the stack

Three Rust tools, installed together, each using the other two:

| Tool | What it is | How it plugs in |
|---|---|---|
| [hermes-powerkit](https://github.com/hunterlaidlawwork/hermes-powerkit) | Hermes setup: merged SOUL, consolidated skill library, focused profiles, `build-agents` team | Builds the profiles (focused skills + SOUL role + `profile.yaml` description) that `packs from-profile` reads |
| [lobby-multiplayer-rs](https://github.com/hunterlaidlawwork/lobby-multiplayer-rs) | Multiplayer build lobby for Hermes bots | Workers run as Powerkit profiles, so each seat gets that profile's focused skills and scope lock |
| **littlebit-hermes-rs** (this repo) | Abstain-first local skill runtime + hub | `littlebit packs from-profile <name>` turns a Powerkit profile's focused skills into a verified, trainable pack for a small local model |

```sh
hermes-powerkit new-profile web-builder --purpose "Build websites that ship"   # profile with focused skills
littlebit --root . packs from-profile web-builder                              # profile -> packs/web-builder.json + skills/
littlebit --root . packs verify                                                # ABSTAIN boundary + untrained self-test pass
littlebit --root . packs install web-builder                                   # learning; examples staged to JSONL
littlebit --root . distill build --out train.jsonl --packs web-builder          # dataset for training
# train the local model, then `littlebit runtime start MODEL` + the hub chat proxy
```

## What it carries

- **An abstain-first ledger.** One JSON file, `<root>/reflex/competence_ledger.json`, with each skill's triggers, allowed tools, collected and trained example counts, eval pass rate and status. Skills are sorted, written atomically, and a missing file is an empty ledger rather than an error. `littlebit ledger` prints it; `--json` prints the full records.
- **Nine business packs.** `devops-ops`, `hermes-coder`, `mimic-s25-phone`, `sales-crm`, `sec-code-audit`, `sec-log-watch`, `sec-recon`, `support-triage`, `website-builder`. Each carries examples with an explicit `ABSTAIN:` boundary answer and eval cases with `expect_abstain`. `packs verify` self-tests all of them; `packs install` registers skills as `learning` and stages examples to JSONL.
- **A pack studio.** `packs create` writes a new pack from five templates (`json-extractor`, `tool-controller`, `code-builder`, `readonly-ops`, `custom`) and always generates an ABSTAIN example plus positive and abstain eval cases. `--examples-file` replaces the starters with your own.
- **Profiles to packs.** `packs from-profile PROFILE` turns a Hermes Powerkit profile (`~/.hermes/profiles/<name>`: SOUL role, `profile.yaml` description, focused `skills/**/SKILL.md`) into `packs/<slug>.json` plus `packs/<slug>/skills/...` — 5–8 positive examples from the skills' own text, 2 ABSTAIN boundary examples, 3 eval cases, all marked `needs_review`. Deterministic and idempotent; `--dry-run` prints the writes and `--force` archives the old pack to `attic/`. The result passes `packs verify`.
- **SKILL.md hot-load.** `hotload sync` walks `~/.agents/skills` and `$HERMES_HOME/skills`, hashes each `SKILL.md`, registers new skills as `learning`, stages a demonstration, and matches past user/assistant pairs from Hermes `state.db` (read-only). Triggers come from the skill name only. `hotload capture` stores scrubbed cloud-teacher turns.
- **The reflex router.** Three gates as five booleans: skill match (0.22 floor), mastery (5 trained, 0.80 eval), and for the model path degeneration, tool-call JSON schema, allowlist, destructive-pattern blocking for read-only skills, and a logprob confidence floor (default 0.72). Every decision carries `honest_message`, `should_escalate`, `suggested_next_step` and the gate map.
- **A mission-control hub.** `littlebit serve` on `127.0.0.1:11437`: a page plus `/api/health`, `/api/status`, `/api/hardware`, `/api/reflex/{ledger,packs,hotload_status,evaluate,hotload_sync,install_pack}`, `/api/packs/verify`, `/api/serve`, `/api/stop` and `/api/chat_proxy`.
- **Hardware fit.** `runtime start MODEL` reads the live Linux profile (cores, RAM, `nvidia-smi` VRAM, Vulkan), picks a tier (`full_gpu`, `hybrid_gpu_cpu`, `cpu_ram`, `mmap_stream`, `too_large`) and launches `llama-server` with that tier's flags. Ownership is by recorded pid and port, so a foreign server on the port is reported as `foreign` and never as ours.

## See it

**A pack self-test.** `littlebit --root . packs verify`: the first two of the nine reports, then the closing summary (the picture is shortened with an ellipsis; the full report lists all nine, every one `ok: true`).

![packs verify output](docs/img/verify.png)

**An unknown prompt.** `littlebit reflex evaluate --prompt "what is the capital of France"` — the full decision, field for field, including the honest message, the suggested next step and the five gates.

![reflex evaluate abstaining](docs/img/abstain.png)

**The whole loop.** `sh examples/demo.sh` on a throwaway root: nine packs verified, both abstain reasons, a pack created from the `json-extractor` template, two taught examples and the ledger, hot-load status, and a live hub answering `/api/health`.

![examples/demo.sh output](docs/img/demo.png)

Every picture is this tree's release build printing its own stdout, captured on 2026-12-18 and rendered outside the repository. Run the commands to get the same bytes.

## Get started

**Linux.** Clone and run the installer:

```sh
git clone https://github.com/hunterlaidlawwork/littlebit-hermes-rs
cd littlebit-hermes-rs
./install.sh
```

With Rust (cargo) `install.sh` builds this checkout. Without cargo, or when the build fails on Linux x86_64, it downloads the release binary for the `Cargo.toml` version, verifies it against `SHA256SUMS.txt` and aborts on a mismatch. It puts the binary in `~/.local/bin/littlebit` (`PREFIX` overrides) and the agent skill in `~/.agents/skills/autonomous-ai-agents/littlebit-hermes/`.

Or build it yourself:

```sh
cargo build --release --locked        # target/release/littlebit
```

Then check the install and try the gate:

```sh
littlebit --version                      # littlebit 0.1.0
littlebit --root . packs verify
littlebit --root . reflex evaluate --prompt "what is the capital of France"
```

`--root` defaults to `$LITTLEBIT_ROOT`, else the current directory.

### On Windows

There is no prebuilt `.exe` and no `install.ps1` yet: the release workflow ships Linux x86_64 only. Use WSL2 and the Linux steps above, or build with cargo — the runtime and hardware probes target Linux and are untested on native Windows.

### The commands

| Command | What it does | Manual |
|---|---|---|
| `littlebit packs verify` | Self-test every pack in the root | [Packs](docs/MANUAL.md#4-packs-verify-install-create) |
| `littlebit packs install PACK_ID` | Register a pack as `learning`, stage examples | [Packs](docs/MANUAL.md#4-packs-verify-install-create) |
| `littlebit packs create PACK_ID` | New pack from a template with ABSTAIN + eval cases | [Packs](docs/MANUAL.md#4-packs-verify-install-create) |
| `littlebit packs from-profile PROFILE` | Hermes profile's focused skills → verified pack (`--dry-run`, `--force`, `--profile-home`, `--name`, `--out`) | [Packs](docs/MANUAL.md#4-packs-verify-install-create) |
| `littlebit reflex evaluate --prompt TEXT` | Dry-run the abstain-first gate | [Reflex](docs/MANUAL.md#5-reflex-evaluate-teach-ledger) |
| `littlebit reflex teach --skill-id ID --prompt T --response R` | Record a verified answer | [Reflex](docs/MANUAL.md#5-reflex-evaluate-teach-ledger) |
| `littlebit ledger [--json]` | Table or JSON of the competence ledger | [Reflex](docs/MANUAL.md#5-reflex-evaluate-teach-ledger) |
| `littlebit hotload sync\|status\|capture` | Hot-load skills, inspect, capture | [Hot-load](docs/MANUAL.md#6-hot-load-sync-status-capture) |
| `littlebit distill build --out FILE` | ChatML JSONL dataset with secrets scrubbed | [Distill](docs/MANUAL.md#7-distillation-data-build-traces) |
| `littlebit runtime status\|start\|stop\|bench` | Local llama-server lifecycle | [Runtime](docs/MANUAL.md#8-runtime-start-stop-bench) |
| `littlebit serve` | Mission-control hub on `127.0.0.1:11437` | [Hub](docs/MANUAL.md#10-the-hub-routes-ports-environment) |
| `littlebit doctor` | Root, ledger, packs, runtime, hardware | [Troubleshooting](docs/MANUAL.md#12-troubleshooting) |

Every flag, environment variable, route and file path is in the **[user manual](docs/MANUAL.md)**.

## Measured evidence

All output below is from this tree on 2026-12-18, Rust 1.100.0 (`rustc 1.100.0`, `cargo 1.100.0`), Linux x86_64. The release binary is **4,487,672 bytes**, `littlebit 0.1.0`, sha256 `3d56a25bd26f184057676659a29d3f3253fd031276e46c80bf5c51a50a756502`.

| Gate | Result |
|---|---|
| `cargo fmt --all -- --check` | exit 0 |
| `cargo clippy --locked --workspace --all-targets -- -D warnings` | exit 0 |
| `cargo test --workspace --locked` | exit 0 — 20 passed, 0 failed |
| `RUSTDOCFLAGS='-D warnings' cargo doc --locked --no-deps --document-private-items` | exit 0 |
| `cargo build --release --locked` | exit 0 — binary 4,487,672 bytes |
| `cargo deny check` (cargo-deny 0.22.3, `deny.toml`) | `advisories ok, bans ok, licenses ok, sources ok` |
| `./target/release/littlebit --root . packs verify` | `"ok": true`, `"pack_count": 9` |
| `sh examples/demo.sh` | `demo done`; hub `{"ok":true,"service":"littlebit-hub","version":"0.1.0"}`; `packs via API: 10` |
| `sh -n install.sh` | exit 0 |
| `sh tests/smoke.sh` | `smoke ok: packs=9 templates ok doctor ok` |

The 20 tests are `tests/cli.rs` (3), `littlebit-core` unit tests (3), `tests/golden.rs` (5), `tests/parity.rs` (6), `tests/fit.rs` (3). Doc-tests: 0. The golden vectors hold 18 reflex cases, 7 chat cases, 27 skill-match cases and 34 pure checks captured from the Python original; the five golden tests assert equality field for field. The fit tests pin `assess_model_fit` (tier, `ngl`, KV cache type, `ctx`, repack, `est_total_mib`) against numbers captured from `hub/hardware.py`.

`./target/release/littlebit --root . packs verify`:

| pack_id | examples | ABSTAIN examples | eval cases | ok |
|---|---:|---:|---:|:---:|
| `devops-ops` | 10 | 2 | 3 | true |
| `hermes-coder` | 10 | 2 | 3 | true |
| `mimic-s25-phone` | 10 | 2 | 3 | true |
| `sales-crm` | 10 | 2 | 2 | true |
| `sec-code-audit` | 10 | 2 | 2 | true |
| `sec-log-watch` | 10 | 2 | 2 | true |
| `sec-recon` | 10 | 2 | 2 | true |
| `support-triage` | 10 | 2 | 3 | true |
| `website-builder` | 42 | 2 | 3 | true |

`sh examples/demo.sh` on a throwaway root (path lines omitted):

```
== 1. packs verify (9 packs, abstain-first self-test)
  ok: true,
  pack_count: 9,

== 2. reflex evaluate, unknown prompt -> abstain / no_matching_skill
  decision: "abstain",
  reason: "no_matching_skill",

== 3. install support-triage, then evaluate a matching prompt -> abstain / muscle_memory_untrained
  decision: "abstain",
  reason: "muscle_memory_untrained",
  matched_skill: "support-ticket-classify",
  match_score: 1.0,

== 4. packs create from the json-extractor template (ABSTAIN boundary + eval cases generated)
  ok: true,
  pack_id: "weekly-report",
  examples_count: 3,
  eval_cases_count: 3,

== 5. reflex teach x2 + ledger
expense-review                     learning  examples 2/5  eval 0.00  tools 0  Expense Review
support-ticket-classify            learning  examples 10/5  eval 0.00  tools 0  Support Ticket Classification & Routing
weekly-report-reflex               learning  examples 3/3  eval 0.00  tools 0  Weekly Report

== 6. hotload status
  tracked_skill_files: 0,
  cloud_captures_count: 0,
  ledger total: 3,

== 7. serve the hub on a spare port and hit /api/health + /api/reflex/packs
{"ok":true,"service":"littlebit-hub","version":"0.1.0"}
  packs via API: 10

demo done
```

## Why it is built this way

The reasons, and where each one costs something. The numbers above are the only measurements claimed here.

- **Abstain first, in code.** Gates run in a fixed order and the first failure returns `abstain` with a specific reason. A prompt with no matching skill is refused before any model call, so the cheapest answer is also the safest one. The cost: a genuinely new task always escalates until it has been taught and trained.
- **`reflex evaluate` is a dry run.** It never calls a model, so it is fast, deterministic and safe to run in CI or a pre-commit check. The model-backed path exists in the library and behind the hub's chat proxy; the CLI check is deliberately the cheap half.
- **Installing never means mastered.** `packs install`, `packs create`, `hotload sync` and `reflex teach` all write `learning`. Promotion lives in one function, `register_training_result`, and requires both thresholds. This makes a pack a proposal, not a permission grant.
- **One JSON ledger, written atomically.** It can be read with `jq`, diffed, and backed up. Temp file plus rename means another process never sees a half-written ledger. The cost: no query language and no concurrency control beyond that rename.
- **Triggers come from the skill name only.** Reading trigger words out of description prose makes matching surprising and hard to audit. The cost: a skill whose name says little matches little until its triggers are set explicitly.
- **The Python original is the oracle.** `golden/router_vectors.json` is captured from the Python, and `cargo test` fails on any field drift. The Python tree is never edited from here. When a rule changes, the vectors are re-captured first.
- **Ownership is by pid and port, not by a healthy endpoint.** A foreign `llama-server` that answers `/health` on 11435 is reported `foreign` with its own alias, and `runtime start` refuses to displace it without `--force`; `runtime stop` only kills the recorded pid or an orphan whose `/proc/<pid>/exe` is `llama-server`. This avoids the classic "stopped someone else's model" failure.
- **Fit flags are computed, not hand-tuned.** The tier decides `-ngl`, thread count, context, KV cache type, flash attention and repacking, so a new model does not need a new shell script. The cost: the estimate is a heuristic (`size + KV + reserve`) and is pinned to the Python's numbers rather than to a benchmark of every model.
- **One Rust binary, SQLite bundled, no `unsafe`.** No Python, no Node, no server to keep alive for the CLI. The workspace sets `unsafe_code = "forbid"`. The hub is the only long-running piece, and it is opt-in.
- **The hub has no authentication.** It binds `127.0.0.1` and is meant for loopback or a trusted network. Anyone who can reach it can install packs and start or stop the local server; that is a stated limit, not an oversight.

## Not done

Not ported from the Python original (they need GPU training, Android tooling or a browser stack): Torch QAT/LoRA training, the compressor and trainer job management; Android APK build/deploy over adb, REA binary verification, the Hugging Face download catalog, media jobs and swarm presets; the LSP static-verification gate — `gates.lsp_verified` stays `true` while schema, allowlist and destructive-pattern checks still run; the Python console's full HTML page and MCP server; Python CLI wrappers, which stay in the Python repo and can call this binary.

Also absent in 0.1.0: a Windows binary or `install.ps1`; a CLI training command (promotion happens only through the library's `register_training_result`, driven by the Python trainer); authentication on the hub. The full parity map is in [`docs/PARITY.md`](docs/PARITY.md).

## Requirements

- Rust ≥ 1.80 to build (measured on 1.100.0); a prebuilt Linux x86_64 binary is published in releases. Linux x86_64 is the supported target.
- No Python, Node, Go or C# and no runtime dependencies — SQLite is bundled via `rusqlite`.
- `runtime start` needs a `llama-server` binary (`$LITTLEBIT_BIN` or `<root>/dist/linux-x86_64/llama-server`) and a model under `$LITTLEBIT_MODELS_DIR` (default `<root>/models`). `nvidia-smi` is used for VRAM when present.
- `sh` and `curl` for `examples/demo.sh`, `install.sh` and `tests/smoke.sh`.

## Tests

```sh
cargo test --workspace --locked
```

The suite covers the golden vectors, core parity (ledger promotion, teach, cloud-capture scrubbing, profile-home resolution, pack create/verify, profile-to-pack, CLI round trips) and hardware-fit numbers. CI additionally runs `cargo fmt --check`, clippy with `-D warnings`, rustdoc with `-D warnings`, `sh -n` on the shell scripts, the example demo against the built binary, a guard against hardcoded home paths, and `cargo deny check` against `deny.toml`. A weekly `Audit` workflow runs `cargo audit` against the RustSec advisory database.

Design notes and invariants: [`ARCHITECTURE.md`](ARCHITECTURE.md). Contributing: [`CONTRIBUTING.md`](CONTRIBUTING.md). Security policy: [`SECURITY.md`](SECURITY.md). Changes: [`CHANGELOG.md`](CHANGELOG.md), [`RELEASE_NOTES.md`](RELEASE_NOTES.md).

## License

MIT — see [`LICENSE`](LICENSE). Your ledger, packs you create, datasets and model files are your own data and are not part of this repository.
