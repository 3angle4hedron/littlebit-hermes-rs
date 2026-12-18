# littlebit: user manual

Version 0.1.0. This manual is for using the program day to day. The [README](../README.md) has the measured evidence, the install summary, the reasons behind the design ("Why it is built this way") and the list of what is not ported.

**Contents**

1. [What it does](#1-what-it-does)
2. [Install and first run](#2-install-and-first-run)
3. [Command reference](#3-command-reference)
4. [Packs: verify, install, create](#4-packs-verify-install-create)
5. [Reflex: evaluate, teach, ledger](#5-reflex-evaluate-teach-ledger)
6. [Hot-load: sync, status, capture](#6-hot-load-sync-status-capture)
7. [Distillation data: build, traces](#7-distillation-data-build-traces)
8. [Runtime: start, stop, bench](#8-runtime-start-stop-bench)
9. [Hardware fit](#9-hardware-fit)
10. [The hub: routes, ports, environment](#10-the-hub-routes-ports-environment)
11. [Files and paths](#11-files-and-paths)
12. [Troubleshooting](#12-troubleshooting)
13. [Compound packs: build, list, verify, quant-estimate](#13-compound-packs-build-list-verify-quant-estimate)
14. [Multi-seat runtime: start, status, stop, plan](#14-multi-seat-runtime-start-status-stop-plan)

---

## 1. What it does

`littlebit` is the abstain-first local skill runtime for Hermes Agent. It does not answer prompts with a model by itself. It answers one question: **may a local skill handle this prompt, or must the caller abstain?**

1. The prompt is matched against the **competence ledger** (trigger phrases and token overlap on a 0.22 floor).
2. If no skill matches, the answer is `abstain` / `no_matching_skill`.
3. If a skill matches but is not trained and eval-verified, the answer is `abstain` / `muscle_memory_untrained`.
4. A skill is `mastered` only when it has at least 5 trained examples **and** an eval pass rate of 0.80 or more. That promotion happens only in `register_training_result` (the training result from the Python trainer); the CLI does not expose a training command.
5. Every other abstain reason is specific: `model_self_abstained`, `degenerate_output`, `malformed_tool_call_schema`, `invalid_tool_schema`, `disallowed_tool`, `blocked_destructive_action`, `low_confidence`.

Installing a pack, creating a pack, hot-loading a `SKILL.md` or teaching an example **never** marks a skill mastered. They register it as `learning` and collect examples. The ledger's `can_execute` stays `false`.

The CLI also verifies packs, builds distillation datasets, manages the local `llama-server`, and serves the mission-control hub. It never runs a model-emitted tool call: it returns the decision JSON and the caller decides.

## 2. Install and first run

### Linux

```sh
git clone https://github.com/hunterlaidlawwork/littlebit-hermes-rs
cd littlebit-hermes-rs
./install.sh
```

`install.sh` builds this checkout with cargo when Rust is installed. Without cargo, or if the build fails on Linux x86_64, it downloads the prebuilt binary for the `Cargo.toml` version from the GitHub release, checks it against `SHA256SUMS.txt`, and aborts on a mismatch. It installs:

- the binary to `$PREFIX/bin/littlebit` (default `~/.local/bin`),
- the agent skill to `~/.agents/skills/autonomous-ai-agents/littlebit-hermes/`.

Or build it yourself:

```sh
cargo build --release --locked        # target/release/littlebit
```

### Windows

There is no `install.ps1` and no prebuilt `.exe` yet: releases ship Linux x86_64 only. Use WSL2 and the Linux steps above, or build with cargo on Windows — the runtime and hardware probes target Linux and are untested on native Windows.

### First run

```sh
littlebit --version                      # littlebit 0.1.0
littlebit --root . packs verify          # 9 shipped packs, every one ok: true
littlebit --root . reflex evaluate --prompt "what is the capital of France"
```

The last command prints `"decision": "abstain"` and `"reason": "no_matching_skill"`. `littlebit doctor` prints the root, ledger path, pack count, runtime binary and status, both hardware profiles and the resolved Hermes home.

The **project root** is `--root <dir>`, else `$LITTLEBIT_ROOT`, else the current directory. Every runtime file (ledger, packs, datasets, runtime state, logs) lives under it. `--root` is accepted before or after the subcommand.

## 3. Command reference

Run `littlebit <command> --help` for the exact flags. Output is pretty-printed JSON on stdout unless noted.

| Command | What it does |
|---|---|
| `reflex evaluate --prompt TEXT` | Dry-run gate. Never calls a model. |
| `reflex teach --skill-id ID --prompt TEXT --response TEXT [--title T] [--domain D] [--triggers a,b] [--tools a,b]` | Append one verified answer to a skill's corpus. |
| `ledger [--json]` | Print the competence ledger as a table or JSON. |
| `packs verify [--packs-dir DIR]` | Structural, ABSTAIN-boundary, allowlist and untrained-abstain self-tests. |
| `packs install PACK_ID` | Register a pack's skills in the ledger and stage its examples. |
| `packs list` | List the packs with skill and example counts. |
| `packs templates` | List the five pack studio templates. |
| `packs create PACK_ID [options]` | Write a new pack JSON (ABSTAIN example + eval cases generated); installs it unless `--no-install`. |
| `packs from-profile PROFILE [--profile-home DIR] [--name SLUG] [--out DIR] [--dry-run] [--force]` | Turn a Hermes Powerkit profile's focused skills into a verified pack. |
| `hotload sync [--dir DIRS] [--db PATH] [--max-history-pairs N]` | Scan skill dirs, stage demos, match `state.db` history. |
| `hotload status` | Tracked files, captures, ready-to-train list, ledger totals. |
| `hotload capture --prompt TEXT --response TEXT [--provider P] [--model M]` | Store one scrubbed cloud-teacher turn. |
| `distill build --out FILE [--scope all\|parts\|focused] [--packs a,b] [--skills a,b] [--shop a,b] [--no-curriculum] [--max-conversations N]` | Build the ChatML JSONL dataset. |
| `distill traces --out FILE [--max-samples N] [--min-chars N]` | Export scrubbed `{"role","text"}` calibration turns. |
| `compound build --name SLUG --packs a,b,c [--force] [--dry-run]` | Merge 2+ verified packs into one compound pack (data-level; dedupe + savings). |
| `compound list [--json]` | List compound packs with sources, counts and savings. |
| `compound verify` | Verify compound packs: normal pack checks + compound metadata invariants. |
| `compound quant-estimate SLUG [--bits 4] [--json]` | Estimate dataset tokens and GGUF MB at 4/5/8 bits for candidate tiny models. |
| `multi start --seat NAME=MODEL[:PORT] ... [--host H] [--vram-mb N] [--wait-ready S] [--dry-run] [--state-dir DIR]` | Start several tiny models at once on auto-free ports from 8081. |
| `multi status [--json] [--state-dir DIR]` | Table or JSON of recorded seats and up/down status. |
| `multi stop [--name NAME] [--state-dir DIR]` | Stop one seat or all seats and clean `seats.json`. |
| `multi plan --seat NAME=MODEL[:PORT] ... [--vram-mb N] [--dry-run] [--state-dir DIR]` | Dry-run port assignment and memory budget check. |
| `runtime status [--port P]` | What this installation started, and separately what listens on the port. |
| `runtime start MODEL [--port P] [--host H] [--alias A] [--ngl N] [--threads N] [--ctx N] [--cache-type T] [--draft-model M] [--wait-ready S] [--force]` | Start `llama-server` with fit-based flags. |
| `runtime stop [--port P]` | Stop the recorded server on this port; reap an orphaned `llama-server`. |
| `runtime bench MODEL [--ngl N] [--threads N]` | Run the runtime's own bench on a model. |
| `runtime android-status` | S25 Ultra profile and the binaries staged for Android. |
| `serve [--port 11437] [--host 127.0.0.1]` | Serve the mission-control hub. |
| `doctor` | Root, ledger, packs, runtime binary/status, hardware profiles, Hermes home. |

Defaults: `packs` at `<root>/packs`, `from-profile` profile home at `$HERMES_HOME/profiles` else `~/.hermes/profiles`, directory scanning in `hotload` at `~/.agents/skills` plus `$HERMES_HOME/skills` (and its profiles), `runtime` port `11435`, hub port `11437`, multi-seat auto ports from `8081`, `seats.json` at `$LITTLEBIT_DATA_DIR/seats.json` else `~/.local/share/littlebit/seats.json`, `--max-history-pairs 250`, `--max-conversations 300`, `--max-samples 256`, `--min-chars 60`, `--wait-ready 30`.

`packs verify` and `compound verify` exit 1 when their report is not `ok`. The other commands print JSON and exit 0 on success; a missing pack, a refused compound build, a refused multi start/stop or a failed ledger save prints an error on stderr or an `ok: false` JSON and exits 1. `compound list`, `compound quant-estimate` and `multi status` print a readable table by default and machine-readable JSON with `--json`.

## 4. Packs: verify, install, create

A pack is one JSON file, `packs/<pack_id>.json`, holding `skills[]` (one or more), `examples[]` (ChatML messages with at least one explicit `ABSTAIN:` boundary answer) and `eval_cases[]` (with at least one `expect_abstain: true`).

The nine shipped packs:

| pack_id | name | examples | eval cases |
|---|---|---:|---:|
| `devops-ops` | On-Prem DevOps & Safe Log Diagnostics | 10 | 3 |
| `hermes-coder` | Hermes Local Code & Runtime Reflexes | 10 | 3 |
| `mimic-s25-phone` | Mimic — Galaxy S25 Ultra Voice & PC Controller | 10 | 3 |
| `sales-crm` | Revenue & CRM Meeting Extractor | 10 | 2 |
| `sec-code-audit` | Security Swarm — Code Vulnerability Auditor | 10 | 2 |
| `sec-log-watch` | Security Swarm — Auth & SIEM Log Watcher | 10 | 2 |
| `sec-recon` | Security Swarm — Asset & Port Recon Parser | 10 | 2 |
| `support-triage` | Customer Support & SLA Triage | 10 | 3 |
| `website-builder` | End-to-End Client Website Builder (Multi-Client) | 42 | 3 |

Every pack has two ABSTAIN examples. Each skill in the ledger is read-only or has an explicit allowed-tools list.

### `packs verify`

```sh
littlebit --root . packs verify
# or a different folder:
littlebit packs verify --packs-dir /path/to/packs
```

What is checked per pack: structure (skills, examples, eval cases), at least one ABSTAIN boundary answer, eval coverage, tool-call JSON against the skill allowlist, and an untrained-abstain self-test that installs the pack into a throwaway ledger and asserts the first trigger abstains with `muscle_memory_untrained`. Output:

```json
{
  "ok": true,
  "pack_count": 9,
  "reports": [
    { "pack_id": "devops-ops", "name": "On-Prem DevOps & Safe Log Diagnostics",
      "skills": 1, "examples": 10, "abstain_examples": 2, "eval_cases": 3,
      "ok": true, "issues": [] }
  ]
}
```

A failing pack gets `"ok": false` and an `issues` list; the overall `ok` is false and the command exits 1.

### `packs install PACK_ID`

```sh
littlebit --root . packs install support-triage
```

Registers each skill as `learning` with `examples_collected` from the pack, `examples_trained: 0`, `eval_pass_rate: 0.0`, and `can_execute: false`. It also stages the examples to `littlebit3/datasets/pack_<pack_id>.jsonl` and prints `installed_skills`, `examples_file` and `examples_staged`. Re-installing refreshes the skill record and the staged file; it does not promote anything.

### `packs create PACK_ID`

```sh
littlebit --root . packs create weekly-report --template json-extractor --domain reporting
```

Writes `<root>/packs/<pack_id>.json` and, unless `--no-install`, installs it into the ledger. Template starters, one ABSTAIN boundary example and positive + abstain eval cases are generated automatically.

Options: `--name`, `--domain`, `--description`, `--template json-extractor|tool-controller|code-builder|readonly-ops|custom` (default `custom`), `--trigger a,b` (default: pack id words + domain), `--tool a,b` (default: the template's), `--read-only` / `--writable` (the template decides when neither is set), `--examples-file file.json` (array of `{"user","assistant"}`; replaces the template starters), `--abstain-prompt`, `--abstain-reason`, `--confidence-floor` (default `0.72`), `--no-install`.

The templates:

| template_id | name | domain | read_only | allowed tools |
|---|---|---|---|---|
| `json-extractor` | Structured JSON Extractor | operations | yes | none |
| `tool-controller` | Tool & Device Action Controller | automation | no | `read_file`, `search_files` |
| `code-builder` | Parameterized Code / Site Builder | engineering | no | `read_file`, `write_file`, `patch` |
| `readonly-ops` | Read-Only Log & Health Diagnostician | devops | yes | `read_file`, `search_files` |
| `custom` | Custom Local Reflex | custom | yes | none |

`packs create` slugifies the pack id: lowercase letters, digits, `-` and `_` survive, other characters become a dash, and an id that slugifies to nothing is rejected.

### `packs from-profile PROFILE`

```sh
littlebit --root . packs from-profile web-builder
littlebit --root . packs from-profile web-builder --dry-run
littlebit --root . packs from-profile web-builder --name web-builder-pack --out /tmp/packs
littlebit --root . packs from-profile web-builder --force
```

Turns a Hermes Powerkit profile (`~/.hermes/profiles/<PROFILE>`, or `--profile-home DIR`) into a pack: `<root>/packs/<slug>.json` plus `<root>/packs/<slug>/skills/...` with every profile skill directory copied verbatim. Hidden directories in the profile skills tree (`.dupes`, `.hub`) are skipped. `--profile-home` defaults to `$HERMES_HOME/profiles` when that directory exists, else `~/.hermes/profiles`; `--out` defaults to `<root>/packs`; `--name` defaults to the profile name (slugified).

What it reads from the profile:

- `SOUL.md` — the `## Role — <Title> (<slug>)` section, when present. Its title names the pack (`<Title> Profile Pack`) and the role is the description fallback.
- `profile.yaml` — the `description:` value, with folded continuation lines joined; `DESCRIPTION.md` is a fallback.
- `skills/**/SKILL.md` — recursive and sorted. Frontmatter `name` and `description` become each pack skill's id, title and description; triggers come from the skill name; skills are `read_only: true` with no allowed tools.

What it writes:

- `skills[]` — one entry per profile skill.
- `examples[]` — 5–8 positive examples built from the first skills' own descriptions and `SKILL.md` workflow text, plus 2 `ABSTAIN:` boundary examples (destructive/out-of-policy, and a request that matches no skill in the profile).
- `eval_cases[]` — 2 positive prompts and 1 `expect_abstain: true` boundary prompt.
- `source` and `review` — provenance (`hermes-profile`, profile name, role, skill ids) and `"status": "needs_review"`. Every generated example and eval case also carries `"needs_review": true`. Positive eval cases carry a prompt only; no expected answer is invented.

Same args twice: the second run returns `"status": "exists"` and writes nothing. `--force` archives the existing `packs/<slug>.json` and `packs/<slug>/` to `<root>/attic/from-profile-<slug>-<epoch>/`, then regenerates. `--dry-run` prints `status` (`would_create` or `would_replace`), `writes[]` and `archive_to`; it touches nothing. A missing profile, a profile without `skills/` or `SKILL.md`, or an empty slug returns `ok: false` and exits 1.

The workflow across the stack — powerkit builds the profile, littlebit turns it into a pack, the pack trains the local model:

```sh
hermes-powerkit new-profile web-builder --purpose "Build websites that ship"  # focused skills + SOUL role
littlebit --root . packs from-profile web-builder                             # packs/web-builder.json + packs/web-builder/skills/
littlebit --root . packs verify                                               # structure, ABSTAIN boundary, untrained self-test
littlebit --root . packs install web-builder                                  # learning; stage examples to littlebit3/datasets/
littlebit --root . distill build --out train.jsonl --packs web-builder         # ChatML for the local model
# train the local model on train.jsonl, then runtime start MODEL and use the hub chat proxy
```

Review the generated examples and eval cases before training: they are scaffolded from the profile's own skill text, not operator-verified answers.

### `packs list` and `packs templates`

`packs list` returns `{"packs": [{pack_id, name, domain, description, skill_count, example_count, path}]}`. `packs templates` returns each template's id, name, domain, read-only flag, allowed tools and `system_hint`.

## 5. Reflex: evaluate, teach, ledger

### `reflex evaluate --prompt TEXT`

Dry run through the gate: no model call, no network, no state change. Unknown prompt:

```json
{
  "decision": "abstain",
  "reason": "no_matching_skill",
  "matched_skill": null,
  "skill_status": "untrained",
  "match_score": 0.0,
  "confidence": 0.0,
  "confidence_floor": 0.72,
  "should_escalate": true,
  "gates": {
    "skill_matched": false,
    "muscle_memory_mastered": false,
    "schema_and_safety": false,
    "lsp_verified": true,
    "confidence_ok": false
  }
}
```

After `packs install support-triage`, a prompt about a refund ticket matches and still abstains:

```json
{
  "decision": "abstain",
  "reason": "muscle_memory_untrained",
  "matched_skill": "support-ticket-classify",
  "skill_status": "learning",
  "match_score": 1.0,
  "should_escalate": true,
  "suggested_next_step": "Run the eval suite and littlebit_train for 'support-ticket-classify' to clear Gate 1."
}
```

Every decision carries `honest_message`, `confidence_floor`, `response_text`, `tool_call`, `latency_ms`, `model_used` and the five `gates` booleans. `suggested_next_step` says what to do to clear the failed gate.

The gate order, and what fails where:

1. **Gate 1A, skill match.** Trigger phrase hits (word-boundary) and stopword-filtered token overlap; below 0.22 is `no_matching_skill`.
2. **Gate 1B, mastery.** Needs `examples_trained >= min_examples_required` (5) and `eval_pass_rate >= 0.80`; otherwise `muscle_memory_untrained`.
3. **Dry run** returns `decision: "execute"`, `reason: "dry_run_mastered_skill"` for a mastered skill without calling a model.
4. **Model call** (in the library path, or via the hub proxy): model self-abstention (`model_self_abstained`), degeneracy (`degenerate_output`), tool-call JSON schema (`malformed_tool_call_schema`, `invalid_tool_schema`), allowlist (`disallowed_tool`), destructive patterns for read-only skills (`blocked_destructive_action`), and logprob confidence (`low_confidence`).
5. **Success** is `decision: "execute"`, `reason: "mastered_reflex"` with the parsed `tool_call` and `confidence`.

`gates.lsp_verified` is always `true` in this build: the Python original's LSP gate is not ported. Schema, allowlist and destructive-pattern checks still run.

### `reflex teach`

```sh
littlebit --root . reflex teach --skill-id expense-review \
  --prompt "review expense 1" --response "approved" \
  --title "Expense Review" --domain finance
```

Creates the skill if it does not exist (title defaults to the skill id, domain to `custom`, triggers derived from the skill id unless `--triggers` is given), appends the pair to `littlebit3/datasets/hermes_feedback.jsonl`, increments `examples_collected`, and prints the skill plus `ready_to_train` (`true` once collected examples reach the minimum). `--tools a,b` sets the allowed-tool list. Teaching never increments `examples_trained`.

### `ledger`

```sh
littlebit --root . ledger
```

```
expense-review                     learning  examples 1/5  eval 0.00  tools 0  Expense Review
support-ticket-classify            learning  examples 10/5  eval 0.00  tools 0  Support Ticket Classification & Routing
```

Columns: skill id, status (`mastered` / `learning` / `untrained`), collected/required examples, eval pass rate, allowed tool count, title. `--json` prints the path, counts (`total_skills`, `mastered_count`, `learning_count`, `untrained_count`) and every skill record.

The ledger file is `<root>/reflex/competence_ledger.json`, written atomically (temp file + rename) with skills in sorted order. A missing file is an empty ledger, not an error.

## 6. Hot-load: sync, status, capture

### `hotload sync [--dir DIRS] [--db PATH] [--max-history-pairs N]`

Scans skill roots for `SKILL.md` files, skipping hidden directories. Default roots: `~/.agents/skills`, `$HERMES_HOME/skills`, and `$HERMES_HOME/profiles/*/skills`. `--dir` overrides with a comma-separated list. `--db` overrides the `state.db` path (default `$HERMES_HOME/state.db`).

For each `SKILL.md`:

- frontmatter `name` and `description` are read;
- the file is hashed (sha256, first 16 hex characters) and compared with `reflex/hotload_state.json`; new and changed files are registered;
- triggers come from the **skill name only** (words of the name), never the description prose;
- a new skill is registered as `learning` with `examples_collected = 1` (the spec itself);
- one demonstration is staged to `littlebit3/datasets/hotload_skills.jsonl`;
- visible user/assistant pairs from `$HERMES_HOME/state.db` (read-only SQLite, up to `--max-history-pairs`, default 250) are matched to registered skills and appended as history examples.

The command saves the ledger and prints the sync report.

### `hotload status`

```json
{
  "ok": true,
  "tracked_skill_files": 0,
  "last_sync_at": 0,
  "cloud_captures_count": 0,
  "ready_to_train_count": 1,
  "ready_to_train_skills": ["support-ticket-classify"],
  "ledger": { "total": 1, "mastered": 0, "learning": 1, "untrained": 0 }
}
```

`tracked_skill_files` counts the `SKILL.md` hashes in the state file; `ready_to_train_skills` lists skills whose collected examples meet the minimum.

### `hotload capture`

```sh
littlebit --root . hotload capture --prompt "refund a customer ticket" \
  --response "escalate to billing" --provider anthropic --model claude
```

Scrubs secrets from both strings (API keys `sk-…`, GitHub and Hugging Face tokens, Google API keys, bearer tokens, and `api_key` / `token` / `password` / `secret` assignments), finds the matching skill, increments its `examples_collected`, and appends the turn to `littlebit3/datasets/cloud_captures.jsonl`. Output: `{"ok": true, "captured": true, "matched_skill": "...", "cloud_captures_total": 1}`.

Turns from a local student provider (`littlebit`, `littlebit-local`, `lb`) are skipped: `{"ok": true, "captured": false, "reason": "skip_local_student"}`.

## 7. Distillation data: build, traces

`distill build --out FILE` merges visible `state.db` turns, staged pack examples, hot-loaded skill demonstrations, teacher feedback (`hermes_feedback.jsonl`), cloud captures and `golden/curriculum.json` into ChatML JSONL, with secrets scrubbed. Options: `--db PATH`, `--scope all|parts|focused` (default `all`), `--packs a,b`, `--skills a,b`, `--shop a,b` to narrow the selection, `--no-curriculum`, `--max-conversations N` (default 300).

`distill traces --out FILE` writes scrubbed `{"role", "text"}` calibration turns from `state.db`. Options: `--db PATH`, `--max-samples N` (default 256), `--min-chars N` (default 60).

The GPU training step (QAT/LoRA) stays in the Python original; this binary produces the dataset it consumes.

## 8. Runtime: start, stop, bench

The runtime manages a local OpenAI-compatible `llama-server` (port `11435` by default) for `/v1/chat/completions` and `/health`.

### `runtime status [--port P]`

Prints `{"linux": {...}, "s25_ultra_bridge": {...}}`. Per side:

- `running` is true only when the recorded pid is alive **and** the recorded port matches.
- Anything else that answers on the port is reported `foreign: true` with `foreign_alias` (the `id` its `/v1/models` advertises); its `/health` is never presented as this installation's.
- `pid` is `null` when the recorded process is gone.

### `runtime start MODEL [options]`

Model resolution: an existing path first, then by name, filename or substring under `$LITTLEBIT_MODELS_DIR` (default `<root>/models`).

1. Loads the live Linux profile (`hardware::detect_linux_host`) and computes the fit tier with `assess_model_fit`.
2. Builds the command from the tier's flags: `-ngl`, `-t`, `-c`, `-ctk`/`-ctv` (same value), `-fa on`, `--jinja --metrics`; `--no-repack` for `mmap_stream` / `too_large`; `--cpu-moe --moe-cache-mib 2048 --fit on` for MoE-named models larger than VRAM.
3. Refuses with `ok: false` when the port is served by a process this installation did not start, naming the occupant — unless `--force`.
4. Stops any prior instance of its own on the port first.
5. Spawns the server in its own process group, records pid, port, command and flags in `hub/runtime_state.json`, and polls `/health` until `status: ok`. `--wait-ready` defaults to 30 seconds (raised to 120 for models over 10 GiB). A timeout returns `ok: false` with the log tail; an early exit returns `ok: false` with `log_tail`.
6. Server output goes to `hub/logs/llama-server-<port>.log`.

Overrides: `--port`, `--host`, `--alias`, `--ngl`, `--threads`, `--ctx`, `--cache-type`, `--draft-model`.

The server binary is `$LITTLEBIT_BIN`, else `<root>/dist/linux-x86_64/llama-server`. `doctor` reports `binary_present`.

### `runtime stop [--port P]`

Kills the recorded pid only when the recorded port matches, then reaps any orphan `llama-server` whose `--port P` matches and whose `/proc/<pid>/exe` basename is `llama-server`. Shells that merely mention the port are not touched.

### `runtime bench MODEL [--ngl N] [--threads N]`

Runs the runtime's own benchmark on the model.

### `runtime android-status`

Prints the S25 Ultra device profile (enriched from adb when a device is attached) plus the staged binary directories `<root>/dist/android-s25-ultra` and `<root>/dist/android-s25-ultra-vulkan`. It is a status report; deploying an APK over adb is not ported.

## 9. Hardware fit

`assess_model_fit` estimates today's model as `file size + KV cache + compute reserve`, with KV `max(64, params_b * ctx/4096 * 32)` MiB and a compute reserve of 120 MiB (280 MiB above 1 GiB). `params_b` comes from the filename when present, otherwise from size.

On Linux the profile reads cores, `/proc/meminfo`, `nvidia-smi` VRAM and Vulkan availability; `safe_ram_budget_mib` is 80% of available RAM (floor 1536) and the VRAM budget is `vram_free - 550`.

| tier | when | flags (ngl, KV, ctx, repack) |
|---|---|---|
| `full_gpu` | Vulkan available and `total <= vram budget` | 99, f16, min(ctx, 4096), repack |
| `hybrid_gpu_cpu` | Vulkan available, VRAM budget >= 2048 MiB, `total <= vram budget + safe RAM budget` | estimated layers (clamped 15–90% of 36/48/80), q8_0 or q4_0, min(ctx, 4096), repack |
| `cpu_ram` | `total <= safe RAM budget` | 0, q8_0, min(ctx, 4096), repack |
| `mmap_stream` | `size <= ram_total * 1.6` | 0 or VRAM-proportional, q4_0, 2048, `--no-repack` |
| `too_large` | anything bigger | 0, q4_0, 2048, `--no-repack` |

On the S25 Ultra profile the tiers are `phone_fast`, `phone_fit`, `phone_ufs_stream` and `too_large`. The `hardware` crate passes `assess_model_fit` numbers pinned in `crates/littlebit-hub/tests/fit.rs` against values captured from the Python `hub/hardware.py`.

`littlebit doctor` shows both profiles; `runtime start` uses the Linux one to choose the flags.

## 10. The hub: routes, ports, environment

```sh
littlebit --root . serve --port 11437 --host 127.0.0.1
```

Binds `127.0.0.1` by default. **It has no authentication**: anyone who can reach it can evaluate prompts, install packs, start and stop the local server. Expose it only on loopback or a trusted network. Request bodies are JSON, capped at 4 MB.

| method | path | body / result |
|---|---|---|
| GET | `/` | mission-control page (server, chat proxy, hardware, reflex, ledger, packs) |
| GET | `/api/health` | `{"ok": true, "service": "littlebit-hub", "version": "0.1.0"}` |
| GET | `/api/status` | runtime status for the root's state file |
| GET | `/api/hardware` | Linux + S25 Ultra device profiles |
| GET | `/api/reflex/ledger` | ledger JSON (`schema_version`, `updated_at`, `skills`) |
| GET | `/api/reflex/packs` | `{"packs": [{pack_id, name, domain, description, skill_count, example_count, path}]}` |
| GET | `/api/reflex/hotload_status` | tracked files, captures, ready-to-train, ledger totals |
| POST | `/api/reflex/evaluate` | `{"prompt": "..."}` → decision (dry-run gate, no model call) |
| POST | `/api/reflex/hotload_sync` | scan skill dirs + `state.db` → report |
| POST | `/api/reflex/install_pack` | `{"pack_id": "..."}` → installs and saves the ledger |
| POST | `/api/packs/verify` | verify all packs in the root |
| POST | `/api/serve` | `{"model": "...", "port": ..., "host": ..., "alias": ..., "ngl": ..., "threads": ..., "ctx": ...}` |
| POST | `/api/stop` | `{"port": ...}` |
| POST | `/api/chat_proxy` | `{"prompt": "..."}` → forwarded to the local llama-server |

Ports: `11435` local llama-server, `11436` reserved for an ADB-forwarded S25 Ultra bridge (created on demand, never by a daemon), `11437` hub.

Environment variables are read at call time; an unset or unparseable value falls back to its default (`LITTLEBIT_API_PORT=abc` is ignored, never fatal):

| variable | default | used by |
|---|---|---|
| `LITTLEBIT_ROOT` | current directory | root resolution when `--root` is absent |
| `LITTLEBIT_API_PORT` | `11435` | runtime port, reflex `server_offline` message, `chat_proxy` |
| `LITTLEBIT_ANDROID_PORT` | `11436` | `s25_ultra_bridge` status |
| `LITTLEBIT_BIN` | `<root>/dist/linux-x86_64/llama-server` | runtime server binary |
| `LITTLEBIT_MODELS_DIR` | `<root>/models` | model lookup |
| `LITTLEBIT_DATA_DIR` | `~/.local/share/littlebit` | `seats.json` for `multi` (override per command with `--state-dir`) |
| `HERMES_HOME` | the single directory under `~/.hermes/profiles`, else `~/.hermes` | `skills/`, `state.db` for hotload and distill |
| `HOME` | — | `~/.agents/skills`, profile-home fallback |

## 11. Files and paths

Under the project root:

| path | what |
|---|---|
| `reflex/competence_ledger.json` | competence ledger (created on first save) |
| `reflex/hotload_state.json` | SKILL.md sha256 hashes, sync timestamp, capture count |
| `packs/*.json` | business skill packs, including compound packs (`compound` metadata) |
| `packs/<slug>/skills/` | profile skills copied by `packs from-profile` or compound skills merged by `compound build` |
| `attic/compound-<slug>-<epoch>/` | old compound pack archived by `compound build --force` |
| `littlebit3/datasets/` | staged `pack_<id>.jsonl`, `hotload_skills.jsonl`, `hermes_feedback.jsonl`, `cloud_captures.jsonl` |
| `hub/runtime_state.json` | recorded llama-server pid, port, command, flags |
| `hub/logs/llama-server-<port>.log` | server stdout and stderr |
| `dist/linux-x86_64/llama-server` | default llama-server binary |
| `models/` | model files for `runtime start` |
| `golden/curriculum.json` | curriculum shipped with the repo (read by `distill build` from the repo checkout) |

Elsewhere:

- `~/.agents/skills/**/SKILL.md` and `$HERMES_HOME/skills/**/SKILL.md` are read by `hotload sync`.
- `$HERMES_HOME/state.db` is read read-only by `hotload sync` and `distill`.
- `$HERMES_HOME/profiles/*/skills` are scanned when a profiles directory exists.
- `$LITTLEBIT_DATA_DIR/seats.json` (else `$XDG_DATA_HOME/littlebit/seats.json`, else `~/.local/share/littlebit/seats.json`, or `--state-dir DIR`) records multi-seat `name, model, model_path, port, host, pid, url, started_at, log_file`.

The repository layout: `crates/littlebit-core` (ledger, router, hotload, packs, datasets), `crates/littlebit-hub` (HTTP hub, runtime, hardware), `crates/littlebit-cli` (the binary), `packs/` (nine packs), `golden/` (frozen vectors), `skills/` (the agent skill `install.sh` copies), `docs/`, `examples/`, `tests/`.

## 12. Troubleshooting

**`packs verify` fails.** Read the `issues` array in the report; the command exits 1. Check the pack JSON is valid and has an `ABSTAIN:` example and an `expect_abstain` eval case. Run with `--packs-dir` to test another folder.

**A command acts on the wrong ledger.** The root is `--root`, else `$LITTLEBIT_ROOT`, else the current directory. Pass `--root` explicitly, or check `littlebit doctor` for the resolved paths.

**`reflex evaluate` says `no_matching_skill` for something a pack covers.** The pack must be installed (`packs install <id>`) before its skill enters the ledger, and the prompt must hit a trigger phrase or token overlap above 0.22. `packs list` and `ledger` show what is registered.

**A skill never becomes `mastered`.** That is the invariant: install, create, hotload and teach only collect examples. Promotion needs a training result (`register_training_result`: trained count >= minimum and eval pass rate >= 0.80); training runs in the Python original.

**`runtime start` refuses with `ok: false`.** The port is held by a process this installation did not start; `runtime status` names it with `foreign: true` and `foreign_alias`. Stop that process yourself, use another `--port`, or pass `--force`.

**`runtime start` times out.** Read `hub/logs/llama-server-<port>.log`; the command returns the tail as `log_tail`. Check `doctor` for `binary_present` and that the model resolves under `$LITTLEBIT_MODELS_DIR` (default `<root>/models`). The default wait is 30 s, 120 s for models over 10 GiB; raise it with `--wait-ready`.

**`runtime stop` did not stop something.** It only kills the recorded pid when the recorded port matches, and only reaps an orphan whose `/proc/<pid>/exe` is `llama-server`. A shell that mentions the port is left alone by design.

**`hotload sync` finds no skills.** Default roots are `~/.agents/skills` and `$HERMES_HOME/skills`. With no `HERMES_HOME`, the home is the single folder under `~/.hermes/profiles`, else `~/.hermes`. Pass `--dir` and `--db` explicitly to test a location. `hotload status` shows `tracked_skill_files`.

**Hot-load reads a stale skill.** The state is keyed by the first 16 hex characters of the file's sha256; edit or change the `SKILL.md` and run `hotload sync` again.

**The hub is unreachable.** It binds `127.0.0.1` unless `--host` is given, and the default port is 11437. Check that `littlebit serve` is running and try `curl http://127.0.0.1:11437/api/health`.

**A bad port environment variable.** Unparseable values are ignored and fall back to defaults; nothing is fatal.

**Nothing works and the build is odd.** Run the gates from `CONTRIBUTING.md`: `cargo fmt --all -- --check`, `cargo clippy --locked --workspace --all-targets -- -D warnings`, `cargo test --workspace --locked`, `cargo build --release --locked`, `sh tests/smoke.sh`, `sh examples/demo.sh`. For dependency policy, `cargo deny check` uses `deny.toml`.

## 13. Compound packs: build, list, verify, quant-estimate

See [`docs/COMPOUNDING.md`](COMPOUNDING.md) for the benefits, limits and the Powerkit JSON contract.

```sh
littlebit --root ~/.local/share/littlebit compound build --name compound-smoke --packs pack-a,pack-b
littlebit --root ~/.local/share/littlebit compound list --json
littlebit --root ~/.local/share/littlebit compound verify
littlebit --root ~/.local/share/littlebit compound quant-estimate compound-smoke
```

- **Data-level only.** A compound pack is one training/eval package for one tiny student model. It merges skills/triggers/examples/eval cases; it does **not** merge GGUF weights. Always run eval gates before replacing per-task models, and expect conflicting tasks to interfere.
- **Build rules:** 2+ distinct source packs, each existing and passing `packs verify`; single pack refused; duplicate differing `skill_id` gets `-<sourcepack>` (examples remapped); identical skills, normalized prompt+expected examples and prompt+expectation eval cases dedupe; top-level `triggers` is the union; `compound` metadata has `sources`, `built_at` and `dedupe` before/after counts; `review.status` is `needs_review`.
- **Force:** `--force` archives the old `<slug>.json` + `<slug>/skills/` to `<root>/attic/compound-<slug>-<epoch>/` first.
- **Quant estimate:** `compound quant-estimate SLUG [--bits 4]` prints `dataset_tokens`, `eval_tokens` and a table of candidate params (`0.5B`, `1B`, `1.5B`, `3B`) with estimated GGUF MB at 4/5/8 bits. Arithmetic estimates only (`ceil(chars/4)` tokens; `params * bits/8 * 1.10`), no benchmark claims. A 4-bit (`Q4_K_M`) tiny model is the intended target.
- **Next step:** `packs install compound-smoke`, then `distill build --out train.jsonl --packs compound-smoke`; train, quantize and run the merged eval set.

## 14. Multi-seat runtime: start, status, stop, plan

```sh
littlebit multi plan --seat a=models/a.gguf --seat b=models/b.gguf --dry-run
littlebit multi start --seat a=models/a.gguf --seat b=models/b.gguf --vram-mb 6144
littlebit multi status          # or --json
littlebit multi stop --name a   # or no --name to stop all
```

- **Seats:** `NAME=MODEL[:PORT]`, repeatable `--seat`. Existing seat name, busy port, duplicate name/port or a duplicate recorded name are refused.
- **Ports:** explicit `:PORT` must be free; otherwise auto-picked from `8081` upward skipping busy sockets and recorded ports.
- **State:** `seats.json` in `$LITTLEBIT_DATA_DIR`, else `~/.local/share/littlebit/seats.json`; override with `--state-dir DIR`. Each seat stores pid, port, model path, started_at and `url: http://127.0.0.1:PORT/v1`.
- **Spawning:** reuses `runtime.rs`'s serve path (`spawn_seat_server`: fit flags, process group, log file). `--wait-ready` defaults to 30 s per seat; `0` spawns and checks alive only (for a fake runtime binary in tests via `$LITTLEBIT_BIN`).
- **Memory budget:** `--vram-mb N` is compared against `nvidia-smi` free VRAM when present, else `/proc/meminfo` `MemAvailable`; if neither is readable the report says `unavailable` and leaves the budget unverified. Start refuses when the budget exceeds the readable source.
- **Stop:** SIGTERM, wait up to 2.5 s, then SIGKILL; removes the seat record and removes `seats.json` when no seats remain.
- **JSON contract:** `multi status --json` returns `{ok, state_file, seats:[{name, model, model_path, port, pid, url, up, status, alias, started_at, health, log_file}], count, up_count}` for Powerkit to render and drive start/stop buttons.
