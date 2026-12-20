# Operations

How `littlebit` finds its files, which ports it uses, and what it refuses to do.

## Project root

`--root <dir>`, else `$LITTLEBIT_ROOT`, else the current directory. Under the root:

| path | what |
|---|---|
| `reflex/competence_ledger.json` | competence ledger (created on first save) |
| `reflex/hotload_state.json` | SKILL.md sha256 hashes + sync timestamp + capture count |
| `packs/*.json` | business skill packs, including compound packs (`compound` metadata) |
| `packs/<slug>/skills/` | profile skills copied by `packs from-profile` or compound skills merged by `compound build` |
| `attic/from-profile-<slug>-<epoch>/` | old pack archived by `packs from-profile --force` (`<slug>.json` + `<slug>/skills/`) |
| `attic/compound-<slug>-<epoch>/` | old compound pack archived by `compound build --force` |
| `littlebit3/datasets/` | staged pack/hotload/feedback/cloud-capture JSONL, `curriculum.json` shipped in `golden/` |
| `hub/runtime_state.json` | recorded llama-server pid/port/cmd/flags |
| `hub/logs/llama-server-<port>.log` | server stdout/stderr |

## Environment

Read at call time; an unset or unparseable value falls back to the default.

| variable | default | used by |
|---|---|---|
| `LITTLEBIT_ROOT` | cwd | root resolution when `--root` is absent |
| `LITTLEBIT_API_PORT` | `11435` | `runtime` port, reflex `server_offline` message, `chat_proxy` |
| `LITTLEBIT_ANDROID_PORT` | `11436` | `s25_ultra_bridge` status |
| `LITTLEBIT_BIN` | `<root>/dist/linux-x86_64/llama-server` | runtime server binary |
| `LITTLEBIT_MODELS_DIR` | `<root>/models` | model lookup |
| `LITTLEBIT_DATA_DIR` | `~/.local/share/littlebit` (else `$XDG_DATA_HOME/littlebit`) | `seats.json` for `multi` seats |
| `HERMES_HOME` | the single dir under `~/.hermes/profiles`, else `~/.hermes` | `skills/`, `state.db` for hotload and distill; `$HERMES_HOME/profiles` for `packs from-profile` when that dir exists |
| `HOME` | — | `~/.agents/skills`, profile-home fallback |

A bad port value (`LITTLEBIT_API_PORT=abc`) is ignored, never fatal.

## Ports

- `11435` — local OpenAI-compatible llama-server (`/v1/chat/completions`, `/health`).
- `11436` — reserved for an ADB-forwarded S25 Ultra bridge; created on demand, never by a
  daemon, so its absence is not a fault.
- `11437` — hub (`littlebit serve`).
- `8081+` — multi-seat tiny models (`littlebit multi start`), each seat auto-picks the first
  free port from `8081` upward unless an explicit `:PORT` is given; `seats.json` records them
  under `$LITTLEBIT_DATA_DIR` (default `~/.local/share/littlebit/seats.json`).

## Hermes profile packs (`packs from-profile`)

`littlebit --root R packs from-profile <PROFILE> [--profile-home DIR] [--name SLUG] [--out DIR] [--dry-run] [--force]`

- **Profile home**: `--profile-home`, else `$HERMES_HOME/profiles` if it is a directory, else `~/.hermes/profiles`. The profile is `<home>/<PROFILE>`; the name must be one directory name (no `/`, `\`, `..`).
- **Inputs**: `SOUL.md` (`## Role — <Title> (<slug>)` section), `profile.yaml` (`description:`, folded lines joined; `DESCRIPTION.md` fallback), `skills/**/SKILL.md` (recursive, sorted; hidden directories such as `.dupes` and `.hub` skipped; max depth 8).
- **Outputs** (under `--out`, default `<root>/packs`): `<slug>.json` (what `packs verify` and `packs install` read) and `<slug>/skills/<category>/<skill>/...` (each profile skill directory copied file for file; `skill_files_copied` counts them). Nothing is written on `--dry-run`.
- **Generated content**: one `skills[]` entry per profile skill (`read_only: true`, no allowed tools, triggers from the skill name); 5–8 positive examples from the first skills' descriptions and `SKILL.md` workflow text; 2 `ABSTAIN:` boundary examples; 2 positive eval prompts + 1 `expect_abstain: true` eval case. Every example and eval case has `"needs_review": true`, the pack has `"review": {"status": "needs_review", ...}`. No expected answer is invented for the positive eval cases.
- **Determinism**: no timestamps or absolute paths in the pack JSON, sorted skills, stable ids (duplicate skill names get `-2`, `-3`, ...). Same inputs produce the same bytes.
- **Idempotence**: if `<slug>.json` or `<slug>/` exists and `--force` is absent, the command prints `"status": "exists"` and writes nothing. With `--force`, both are moved to `<root>/attic/from-profile-<slug>-<epoch>/` (a `-1`, `-2`, ... suffix avoids same-second collisions) before the new pack is written.
- **Exit codes**: 0 for `created`, `exists` and `dry_run` reports; 1 with `{"ok": false, "error": ...}` for a missing profile, a profile without `skills/` or `SKILL.md`, or an empty slug.

## Runtime behaviour

`littlebit runtime status [--port P]` prints `{linux: {...}, s25_ultra_bridge: {...}}`:

- `running` is true only when the recorded pid is alive **and** the recorded port matches.
- Anything else that answers on the port is reported as `foreign: true` with `foreign_alias`
  (the `id` from its `/v1/models`); its `/health` is never shown as ours.
- `pid` is null when the recorded process is gone.

`littlebit runtime start <model> [--force]`:

- Resolves the model as an existing path, then by name/filename/substring under `models/`.
- Computes the fit tier with `assess_model_fit` from the live Linux profile (cores, RAM,
  `nvidia-smi` VRAM, Vulkan) and launches with the tier's `-ngl/-t/-c/-ctk/-ctv`, `-fa on`,
  `--jinja --metrics`; `--no-repack` for `mmap_stream`/`too_large`; `--cpu-moe
  --moe-cache-mib 2048 --fit on` for MoE-named models larger than VRAM.
- Refuses with `ok: false` when the port is served by a process this installation did not start,
  naming the occupant — unless `--force`.
- Stops any prior instance of its own on this port first.
- Waits up to `--wait-ready` seconds (default 30; raised to 120 for models over 10 GiB) for
  `/health` `status: ok`. A timeout returns `ok: false` with the log tail; an early exit returns
  `ok: false` with `log_tail`.

`littlebit runtime stop [--port P]`: kills the recorded pid only when its recorded port matches,
then reaps any orphan `llama-server` whose `--port P` matches and whose `/proc/<pid>/exe`
basename is `llama-server`. Shells that merely mention the port are not touched.

## Hub routes (`littlebit serve`, default `127.0.0.1:11437`)

| method | path | body / result |
|---|---|---|
| GET | `/` | mission-control page (server, chat proxy, hardware, reflex, ledger, packs) |
| GET | `/api/health` | `{"ok": true, "service": "littlebit-hub", "version": "..."}` |
| GET | `/api/status` | runtime status for the root's state file |
| GET | `/api/hardware` | Linux + S25 Ultra device profiles |
| GET | `/api/reflex/ledger` | ledger JSON (`schema_version`, `updated_at`, `skills`) |
| GET | `/api/reflex/packs` | `{"packs": [{pack_id, name, domain, description, skill_count, example_count, path}]}` |
| GET | `/api/reflex/hotload_status` | tracked files, captures, ready-to-train, ledger totals |
| POST | `/api/reflex/evaluate` | `{"prompt": "..."}` → decision (dry-run gate, no model call) |
| POST | `/api/reflex/hotload_sync` | scan skill dirs + state.db → report |
| POST | `/api/reflex/install_pack` | `{"pack_id": "..."}` → installs and saves ledger |
| POST | `/api/packs/verify` | verify all packs in the root |
| POST | `/api/serve` | `{"model": "...", "port": ..., "host": ..., "alias": ..., "ngl": ..., "threads": ..., "ctx": ...}` |
| POST | `/api/stop` | `{"port": ...}` |
| POST | `/api/chat_proxy` | `{"prompt": "..."}` → forwarded to the local llama-server |

The hub binds `127.0.0.1` by default. It has no authentication: expose it only on a loopback or
trusted network.

## Distillation data

`littlebit distill build --out FILE` merges visible state.db turns, staged pack examples,
hotloaded skill demonstrations, teacher feedback and `golden/curriculum.json` into ChatML JSONL,
with secrets scrubbed. `--scope all|parts|focused` plus `--packs/--skills/--shop` narrow the
selection. `littlebit distill traces --out FILE` writes scrubbed `{"role","text"}` calibration
turns.

The GPU training step (QAT/LoRA) stays in the Python original; this binary produces the dataset
it consumes.
