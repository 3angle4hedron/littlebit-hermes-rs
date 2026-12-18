# Changelog

## 0.1.0 (18 Dec 2026)

First Rust rebuild of `littlebit-hermes` (Python original @ `7450b7c`, app version `0.1.3`,
`reflex/router.py` + `reflex/competence.py` + `packs/builder.py` + `hub/`).

- `littlebit-core`
  - `ledger`: `SkillRecord` (status `mastered`/`learning`/`untrained`, `can_execute`),
    `Ledger` load/save (atomic, sorted keys, `updated_at`), `match_skill` (word-boundary
    trigger phrases + stopword-filtered token overlap, 0.22 floor), `register_training_result`,
    `increment_collected`, `summary`.
  - `router`: the three abstain-first gates as five booleans, degeneracy check, `<tool_call>`
    extraction with JSON schema check, logprob geometric-mean confidence, dangerous-pattern
    block for read-only skills, `evaluate_reflex` with `honest_message` per reason,
    `evaluate_chat`, `record_mastery_example` (teach → `hermes_feedback.jsonl`).
  - `hotload`: SKILL.md walk (hidden dirs skipped), frontmatter name/description,
    sha256-16 hash state, triggers from the skill name only, state.db history matching,
    `capture_cloud_turn` with six-pattern secret scrubbing, `hotload_status`, single-profile
    `$HERMES_HOME` default.
  - `packs`: `verify_all_packs` (structure, ABSTAIN boundary, eval coverage, tool allowlist,
    untrained-abstain self-test), `install_pack`, `list_packs`, five pack templates and
    `create_custom_pack` (auto ABSTAIN example + eval cases).
  - `profile_pack`: `from_profile` / `FromProfileOpts` / `resolve_profile_home` — Hermes
    Powerkit profile (`SOUL.md` role section, `profile.yaml` description, `skills/**/SKILL.md`,
    hidden `.dupes` skipped) -> `packs/<slug>.json` plus `packs/<slug>/skills/...`; 5–8
    positive examples from the skills' own text + 2 ABSTAIN boundary examples + 3 eval cases,
    each flagged `needs_review`; deterministic pack bytes, idempotent (`exists` on re-run),
    `--force` archives to `attic/from-profile-<slug>-<epoch>/`. `hotload::find_skill_files`
    exposed and reused for the walk.
  - `dataset`: `build_hermes_dataset` (state.db + packs + skills + shop + teacher feedback +
    curriculum; scope filters) and `export_hermes_calibration_traces`.
- `littlebit-hub`
  - `http`: hub page plus `/api/health`, `/api/status`, `/api/hardware`,
    `/api/reflex/{ledger,packs,hotload_status,evaluate,hotload_sync,install_pack}`,
    `/api/packs/verify`, `/api/serve`, `/api/stop`, `/api/chat_proxy`.
  - `runtime`: model resolution under `models/`, fit-based llama-server launch
    (`-ngl/-t/-c/-ctk/-ctv`, `--no-repack`, MoE flags, draft model), `/health` readiness with
    timeout = failure, ownership-based status (`running` vs `foreign` + `foreign_alias`),
    port-matched stop, orphan reap by `/proc/<pid>/exe`, `benchmark_model`, `android_status`.
  - `hardware`: Linux and S25 Ultra `DeviceProfile`, `assess_model_fit` tiers and flags
    (`full_gpu`, `hybrid_gpu_cpu`, `cpu_ram`, `mmap_stream`, `too_large`, phone tiers).
- `littlebit-cli`: one `littlebit` binary with `reflex evaluate|teach`, `ledger [--json]`,
  `packs verify|install|list|templates|create|from-profile`, `hotload sync|status|capture`,
  `distill build|traces`, `runtime status|start|stop|bench|android-status`, `serve`, `doctor`.
- Tests: 5 golden suites against `golden/router_vectors.json` (18 reflex, 7 chat, 27 match,
  34 pure cases), 6 core parity tests, 3 profile-to-pack tests, 3 hardware-fit tests
  (Python-captured numbers), 4 CLI tests (including `packs from-profile`), 6 unit tests
  (3 new for the `profile.yaml` / SOUL role parsers) — 27 tests total.
- Repo: README, ARCHITECTURE, docs/PARITY, docs/OPERATIONS, CONTRIBUTING, SECURITY, MIT
  licence, `install.sh` (binary + agent skill at
  `skills/autonomous-ai-agents/littlebit-hermes/`), examples/demo.sh, tests/smoke.sh, CI
  (fmt, clippy `-D warnings`, test, doc, shell syntax, demo, home-path guard), audit, release.
- Repo look and docs completed: Researcher-style README (badges, hero, real screenshots,
  measured evidence, design notes, limits), `docs/MANUAL.md` (install, full CLI reference,
  packs, reflex, hotload, distill, runtime, hardware fit, hub routes and env, files,
  troubleshooting), `docs/img/{header,verify,abstain,demo}.png` rendered from real CLI output,
  `.github/ISSUE_TEMPLATE/{bug_report.yml,config.yml,feature_request.yml}`,
  `.github/pull_request_template.md`, `.github/dependabot.yml` (cargo + github-actions),
  `deny.toml` (`cargo deny check` passes: advisories/bans/licenses/sources ok) with a `deny` CI
  job, `RELEASE_NOTES.md`, CHANGELOG. Workspace crates set `publish = false` so the
  path-only dependencies satisfy the wildcard ban.
- Stack bridge: `littlebit packs from-profile <PROFILE>` turns a Hermes Powerkit profile's
  focused skills into a verified pack; README has a "Part of the stack" section linking
  hermes-powerkit and lobby-multiplayer-rs, and MANUAL / OPERATIONS document the
  profile -> `from-profile` -> verify -> install -> distill -> train workflow.
