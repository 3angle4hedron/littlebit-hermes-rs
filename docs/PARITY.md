# Parity map — Python original → Rust

Source of truth: the Python original at `~/projects/littlebit-hermes`
(`7450b7c2358393a47fbdbcd2e137c70b9989880f`, app version `0.1.3`). The Python tree is never
modified from here; the Rust workspace reproduces its core behaviour and keeps the Python output
as the golden.

## Module map

| Python file | lines | Rust module | lines | status |
|---|---:|---|---:|---|
| `reflex/competence.py` | 280 | `littlebit-core/src/ledger.rs` + `packs.rs` (`list_packs`, `install_pack`) | 337 + 718 | **done** — `SkillRecord`, `status`/`can_execute`, `tokenize`, `has_phrase`, `match_skill`, `register_training_result`, `increment_collected`, `summary`, JSON load/save (atomic), timestamps |
| `reflex/router.py` | 541 | `littlebit-core/src/router.rs` | 677 | **done** — `Gates`, `Decision` (`to_json` = `ReflexDecision.to_dict`), `is_degenerate`, `extract_tool_call`, `mean_confidence_from_logprobs`, `is_dangerous`, `evaluate_reflex`, `record_mastery_example`, `is_question`, `evaluate_chat`, `local_api_base`; LSP gate not ported (see below) |
| `reflex/hotload.py` | 383 | `littlebit-core/src/hotload.rs` | 524 | **done** — `parse_skill_md`, `extract_triggers` (name only), `sync_existing_skills` (hashes, state, history match from state.db), `capture_cloud_turn`, `hotload_status`, `default_hermes_profile_home` |
| `packs/builder.py` | 323 | `littlebit-core/src/packs.rs` | 718 | **done** — `PACK_TEMPLATES` (5), `list_pack_templates`, `create_custom_pack` (auto ABSTAIN boundary + eval cases), `verify_all_packs` |
| `hub/runtime_mgr.py` | 673 | `littlebit-hub/src/runtime.rs` | 640 | **core done** — binary resolution, env-at-call-time ports, state file, `/health` probe, status with `running`/`foreign`, stop with port-matched pid + orphan reap, `start_server` with fit flags, `benchmark_model`, `android_status`; Android deploy over adb and REA verification not ported |
| `hub/hardware.py` | 319 | `littlebit-hub/src/hardware.rs` | 378 | **done** — `DeviceProfile`, `detect_linux_host`, `detect_s25_ultra` (adb enrich), `assess_model_fit`, `detect_all_devices` |
| `hub/web_server.py` | 1811 | `littlebit-hub/src/http.rs` | 277 | **core routes done** — page, health/status/hardware, ledger/packs/hotload status, reflex evaluate, hotload sync, install pack, packs verify, serve/stop, chat proxy; the full console (catalog/download/media/swarm UI) is not ported |
| `littlebit3/trainer.py` | 1552 | `littlebit-core/src/dataset.rs` | 713 | **dataset builder done** — `scrub_secrets` (six patterns), `build_hermes_dataset` (state.db + packs + skills + shop + teacher files + curriculum, scope filters); QAT/LoRA GPU training not ported |
| `littlebit3/hermes_distill.py` | 93 | `littlebit-core/src/dataset.rs` | 713 | **done** — `export_hermes_calibration_traces` |

## Deliberately not ported

These are not missing parity: they need GPU training, Android tooling or a browser stack and are
out of scope for the binary:

- Torch QAT / LoRA training, compressor (`littlebit3/compressor.py`), trainer job management.
- Android APK build/deploy over adb, REA binary verification, `models/` download catalog and
  Hugging Face refresh, media jobs, swarm presets.
- The LSP static-verification gate (`reflex/lsp_bridge.py`): `router.rs` keeps
  `gates.lsp_verified = true` and does not call a language server. Gate 2 still enforces tool
  schema, allowlist and destructive-pattern blocking.
- The Python console's full HTML page and MCP server; `http.rs` serves its own page and the core
  API routes.
- Python CLI wrappers (`scripts/*.py`, plugin tools) live in the Python repo and call this
  binary or the library.

## Golden vectors

`golden/router_vectors.json` is the Python's decision for every case, captured from the Python
implementation (frozen fixtures; reference generator archived outside the repo). It holds:

| group | cases | what is pinned |
|---|---:|---|
| `reflex_cases` | 18 | full decision fields: decision, reason, matched_skill, skill_status, match_score, confidence, confidence_floor, response_text, tool_call, should_escalate, suggested_next_step, gates |
| `chat_cases` | 7 | `evaluate_chat` returns `None` (answer allowed) or an abstain decision |
| `match_cases` | 27 | `match_skill` skill id + score across three ledgers (`empty`, `packs`, `trained`) |
| `pure.is_degenerate` / `pure.is_question` / `pure.confidence` / `pure.extract` | 34 (10 + 9 + 8 + 7) | pure checks and tool-call extraction |

`crates/littlebit-core/tests/golden.rs` asserts equality field for field. Cases that differ only
in fields the Python does not pin (`latency_ms`, `model_used`, `honest_message`) are not
compared; everything else fails the test on any drift.

`crates/littlebit-hub/tests/fit.rs` pins `assess_model_fit` against numbers captured from the
Python for Linux and S25 Ultra profiles (tiers, `ngl`, KV cache type, `ctx`, `repack`,
`est_total_mib`).

## Beyond the vectors — tested parity

`crates/littlebit-core/tests/parity.rs` and `crates/littlebit-cli/tests/cli.rs` cover the
behaviour the vectors do not:

- `register_training_result` promotion to `mastered` (5 trained + ≥0.80 eval), `max()` on
  trained count, `summary` counts, saved ledger shape (`schema_version`, `updated_at`, sorted
  keys).
- `record_mastery_example` creates the skill (`title`, `triggers`, `domain`), counts it, appends
  `hermes_feedback.jsonl`.
- `capture_cloud_turn` skips local-student providers, scrubs `sk-…` keys, appends
  `cloud_captures.jsonl`, counts it in `hotload_status`.
- `default_hermes_profile_home`: one profile under `~/.hermes/profiles` wins, two fall back.
- `create_custom_pack` + `verify_all_packs`: 3 examples (2 starter + ABSTAIN), 3 eval cases,
  `expect_json_keys`, `expect_abstain`, newly installed skill `learning` and abstaining.
- `packs verify` on the repo's 9 packs (`ok: true`, `pack_count: 9`), `reflex evaluate` on an
  unknown prompt → `abstain / no_matching_skill`, create/teach/capture round trip through the
  binary.

## Parity rule for future edits

1. Change the Python behaviour in your head only; the Python original is the oracle.
2. Re-capture `golden/router_vectors.json` from the Python checkout before changing a decision
   rule, then make the Rust match.
3. Never add new Python to this repository. Shell is glue in `install.sh`, `examples/demo.sh`
   and `tests/smoke.sh` only.
4. Keep the abstain-first thresholds: match floor `0.22`, eval pass `0.80`, confidence floor
   default `0.72`, minimum examples `5`.
