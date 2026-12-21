# Architecture

`littlebit-hermes-rs` is a three-crate Rust workspace that compiles to one binary, `littlebit`.
It is the abstain-first local skill runtime for Lobotomy Labs Agent: a prompt is matched against a
competence ledger, and anything not trained and eval-verified abstains with an honest reason.

```
             ┌───────────────────────── littlebit-cli (bin: littlebit) ─────────────────────────┐
             │ reflex | ledger | packs | hotload | distill | runtime | serve | doctor           │
             └───────────────┬──────────────────────────────────────────────┬──────────────────┘
                             │                                              │
             ┌───────────────▼────────────── littlebit-core ────────────────┐  ┌──▼── littlebit-hub ──┐
             │ ledger.rs    SkillRecord, Ledger, tokenize, match_skill,    │  │ http.rs   hub routes │
             │              register_training_result, increment_collected │  │ runtime.rs start/stop│
             │ router.rs    three gates (five booleans), degeneracy check, │  │           status/reap│
             │              tool-call parse, logprob confidence, teach     │  │ hardware.rs Device-  │
             │ hotload.rs   SKILL.md scan, frontmatter, triggers, history  │  │           Profile,   │
             │              match, cloud capture, status                   │  │           assess_fit │
             │ packs.rs     verify_all_packs, install_pack, list_packs,    │  └──────────────────────┘
             │              templates, create_custom_pack                  │
             │ dataset.rs   ChatML distillation build, scrub, traces       │
             └─────────────────────────────────────────────────────────────┘
```

## Crates

| crate | role | depends on |
|---|---|---|
| `littlebit-core` | pure kernel: ledger, router, hotload, packs, datasets. No network, no process spawning. SQLite is read-only via `rusqlite` (bundled). | `serde_json`, `rusqlite`, `sha2` |
| `littlebit-hub` | hub HTTP server (`tiny_http`), llama-server lifecycle, hardware profiler and launch-flag tuner | `littlebit-core`, `serde_json`, `tiny_http` |
| `littlebit-cli` | the `littlebit` binary: clap subcommands over the two libraries | `littlebit-core`, `littlebit-hub`, `serde_json`, `clap` |

## The reflex gate

`router::evaluate_reflex(prompt, &Ledger, &ReflexOpts)` runs the gates in a fixed order; the
first failure returns `decision: "abstain"` with a specific `reason` and a `gates` map of five
booleans:

1. **Gate 1A — skill match.** `Ledger::match_skill` scores every record:
   `phrase_hits * 0.45 + overlap / max(prompt_tokens, 3) * 0.65`, phrase hits match on an ASCII
   alphanumeric word boundary, tokens drop English stopwords. Below 0.22 → `no_matching_skill`.
2. **Gate 1B — mastery.** A skill is `mastered` only when `examples_trained >=
   min_examples_required` (default 5) **and** `eval_pass_rate >= 0.80`. Otherwise
   `muscle_memory_untrained`; the skill stays `learning`/`untrained`.
3. **Dry run** returns `execute / dry_run_mastered_skill` without touching a model.
4. **Model call** (a local llama-server, or an injected `mock_completion`) followed by:
   model self-abstention (`ABSTAIN` prefix), degeneracy (`is_degenerate`), Gate 2 tool schema +
   allowlist + destructive-pattern block for read-only skills, Gate 3 logprob confidence floor.
5. Success is `execute / mastered_reflex` with the parsed tool call and confidence.

Every decision carries `honest_message`, `matched_skill`, `skill_status`, `match_score`,
`confidence`, `confidence_floor`, `response_text`, `tool_call`, `should_escalate`,
`suggested_next_step`, `latency_ms`, `model_used` and `gates`.

`evaluate_chat` answers questions and explanations directly (`None`) and routes anything that
looks like a request to do work through the same gates.

## Competence ledger

One JSON file at `<root>/reflex/competence_ledger.json`:

```json
{
  "schema_version": 1,
  "updated_at": 1790000000,
  "skills": {
    "support-ticket-classify": {
      "skill_id": "support-ticket-classify",
      "title": "Support Ticket Classification & Routing",
      "domain": "support",
      "triggers": ["..."],
      "allowed_tools": [],
      "read_only": true,
      "examples_collected": 10,
      "examples_trained": 0,
      "eval_pass_rate": 0.0,
      "confidence_floor": 0.72,
      "min_examples_required": 5,
      "trained_model": "",
      "last_trained_at": 0,
      "abstain_policy": "strict",
      "status": "learning",
      "can_execute": false
    }
  }
}
```

Writes are atomic (temp file + rename), skills are keyed in sorted order, and load ignores
unknown fields the way the Python does. A missing or unreadable file is an empty ledger, not an
error.

## Packs

`packs/*.json` are single-file business skill packs: `skills[]`, `examples[]` (ChatML messages,
with at least one explicit `ABSTAIN:` boundary answer) and `eval_cases[]` (with at least one
`expect_abstain: true`). `verify_all_packs` checks structure, abstain boundary, eval coverage,
tool-call JSON validity against the skill allowlist, and then installs each pack into a
throwaway ledger and asserts the first trigger abstains with `muscle_memory_untrained`.

`install_pack` registers skills as `learning` (never `mastered`) and stages
`littlebit3/datasets/pack_<id>.jsonl`. `create_custom_pack` builds a new pack from one of five
templates (`json-extractor`, `tool-controller`, `code-builder`, `readonly-ops`, `custom`),
always appends an ABSTAIN boundary example, and auto-generates positive + abstain eval cases.

## Hot-load

`hotload::sync_existing_skills` walks every skill root (default `~/.agents/skills` and
`$HERMES_HOME/skills`), skips hidden components, hashes each `SKILL.md` (sha256, 16 hex chars)
against `reflex/hotload_state.json`, registers new skills as `learning` with
`examples_collected = 1` (the spec itself), and refreshes changed ones. Triggers come from the
skill **name** only — never description prose. It also stages one demonstration per skill into
`littlebit3/datasets/hotload_skills.jsonl` and matches past visible user/assistant pairs from
`$HERMES_HOME/state.db` (read-only SQLite) to registered skills, appending history examples.

`capture_cloud_turn` scrubs secrets with the six patterns from `littlebit3/hermes_distill.py`,
skips local-student turns, counts the matched skill, and appends to
`littlebit3/datasets/cloud_captures.jsonl`.

## Runtime and hub

`runtime::start_server` resolves a model path under `models/` (or an explicit path), loads the
Linux device profile (`hardware::detect_linux_host`), classifies the model with
`assess_model_fit` (`full_gpu`, `hybrid_gpu_cpu`, `cpu_ram`, `mmap_stream`, `too_large`), builds
the llama-server command from the tier's recommended flags (`-ngl`, `-t`, `-c`, `-ctk/-ctv`,
`-fa on`, `--jinja --metrics`, plus `--no-repack` or the MoE flags where the tier calls for
them), spawns it in its own process group, records pid/port/cmd in
`hub/runtime_state.json`, and polls `/health` until ready or the deadline. A timeout is
`ok: false`; a live process that never answered is not reported as running.

Ownership is derived from the recorded pid and port, never from a healthy endpoint on the port.
`get_server_status` reports `running` only for our live server and reports anything else that
answers as `foreign` with `foreign_alias` (the advertised model id). `start_server` refuses to
displace a foreign listener unless `--force`; `stop_server` only kills the recorded pid when its
recorded port matches, then reaps an orphan `llama-server` bound to that port after confirming
`/proc/<pid>/exe` is `llama-server`.

`compound.rs` (core) compiles two or more verified packs into one pack: union of skills with
duplicate differing ids suffixed `-<sourcepack>`, deduped triggers/examples/eval cases, merged
`<slug>/skills/` tree, `compound` metadata and `review.status = needs_review`. It is data-level
compounding only; no GGUF weights are merged. `model.rs` holds the transparent token / GGUF size
estimates used by `compound quant-estimate`. `multi.rs` (hub) runs several tiny models at once:
it validates seats, auto-picks free ports from 8081 upward, reuses `runtime::spawn_seat_server`
(the same spawn path as `start_server` without the single-server state), records
`seats.json` under `$LITTLEBIT_DATA_DIR` / `~/.local/share/littlebit`, and reports/stops seats.
Tests use a fake runtime executable via `$LITTLEBIT_BIN` and `wait_ready_s = 0` so no
`llama-server` or GGUF is needed.

`http.rs` serves the hub on `tiny_http`: the page at `/`, `GET /api/health`, `/api/status`,
`/api/hardware`, `/api/reflex/ledger`, `/api/reflex/packs`, `/api/reflex/hotload_status`; `POST
/api/reflex/evaluate`, `/api/reflex/hotload_sync`, `/api/reflex/install_pack`, `/api/packs/verify`,
`/api/serve`, `/api/stop`, `/api/chat_proxy`.

## Invariants

- **Abstain first.** Nothing reaches execution unless its skill is `mastered` and every gate
  passes. Installing, hot-loading, teaching or creating a pack never marks a skill mastered;
  only `register_training_result` does, and only above both thresholds.
- **Golden parity.** `golden/router_vectors.json` is captured from the Python original;
  `cargo test` asserts field-for-field equality.
- **Env at call time.** `LITTLEBIT_ROOT`, `LITTLEBIT_API_PORT`, `LITTLEBIT_ANDROID_PORT`,
  `LITTLEBIT_BIN`, `LITTLEBIT_MODELS_DIR`, `LITTLEBIT_DATA_DIR`, `HERMES_HOME` are read when used, never frozen at
  startup, and unreadable/unset values fall back to documented defaults
  (`~/.agents/skills`, one profile under `~/.hermes/profiles`, else `~/.hermes`).
- **No unsafe code.** The workspace forbids `unsafe_code`.
- **Files are written atomically** where another process may read them (ledger, hotload state,
  runtime state), with temp-file + rename.
