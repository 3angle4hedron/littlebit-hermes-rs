---
name: littlebit-hermes
description: "Use when installing, running or extending the Rust littlebit-hermes runtime: reflex gates, competence ledger, business packs, compound packs, multi-seat tiny models, hotload, distillation data, hub."
version: 0.1.0
author: Hunter Laidlaw
license: MIT
metadata:
  hermes:
    tags: [littlebit, hermes, reflex, skills, packs, hotload, hub, rust]
---

# LittleBit-Hermes (Rust)

The abstain-first local skill runtime for Hermes Agent, rebuilt in Rust. One binary, `littlebit`:
reflex gate and teach, competence ledger, business skill packs (verify/install/list/templates/
create), SKILL.md hot-load and cloud capture, distillation dataset builders, the local
llama-server lifecycle (`runtime start|stop|status|bench`), the mission-control hub
(`serve`), and `doctor`.

## When to use

- You need a prompt routed through the three-gate abstain-first reflex check before a local
  model is allowed to act: `littlebit reflex evaluate --prompt "..."`.
- You are installing or verifying business skill packs: `littlebit packs verify`,
  `littlebit packs install <id>`, `littlebit packs create`.
- You want to compound 2+ verified packs into one tiny-model training/eval package:
  `littlebit compound build --name <slug> --packs a,b,c`, then `compound verify`,
  `compound list --json`, `compound quant-estimate <slug> [--bits 4] [--json]`.
  Compounding is data-level only (no GGUF weight merging); always run eval gates before
  replacing per-task models.
- You need several tiny models running at once:
  `littlebit multi plan --seat a=m.gguf --seat b=m.gguf`,
  `littlebit multi start --seat a=m.gguf --seat b=m.gguf [--vram-mb N]`,
  `littlebit multi status [--json]`, `littlebit multi stop [--name a]`.
  State is `seats.json` under `$LITTLEBIT_DATA_DIR` (default `~/.local/share/littlebit`).
- You want SKILL.md files hot-loaded into the competence ledger: `littlebit hotload sync`,
  `littlebit hotload status`, `littlebit hotload capture`.
- You are building ChatML distillation data: `littlebit distill build --out <file>`,
  `littlebit distill traces --out <file>`.
- You are starting or checking the local llama-server: `littlebit runtime start <model>`,
  `littlebit runtime status`, `littlebit runtime stop`, `littlebit runtime bench <model>`.
- You want the mission-control UI/API: `littlebit serve --port 11437`.

## Install

```sh
git clone https://github.com/hunterlaidlawwork/littlebit-hermes-rs && cd littlebit-hermes-rs
./install.sh            # binary -> ~/.local/bin/littlebit, skill -> ~/.agents/skills/autonomous-ai-agents/littlebit-hermes
```

Without cargo, or if the build fails, `install.sh` downloads the release binary for the
Cargo.toml version and verifies it against `SHA256SUMS` before installing.

## Ground rules

- **Abstain first.** A skill that is not trained and eval-verified (`mastered`) must abstain with
  `muscle_memory_untrained`; an unrecognised prompt abstains with `no_matching_skill`. Never
  weaken the 0.22 match floor or the 0.80 eval-pass threshold.
- **Project root** is `--root <dir>`, else `$LITTLEBIT_ROOT`, else the current directory. The
  ledger lives at `<root>/reflex/competence_ledger.json`, packs at `<root>/packs/`, staged
  datasets at `<root>/littlebit3/datasets/`.
- **Golden parity.** `golden/router_vectors.json` holds the Python decision for every case;
  `cargo test --workspace` asserts field-for-field equality against `reflex/router.py` and
  `reflex/competence.py`.
- **No new Python.** All code here is Rust; shell is glue in `install.sh` and examples only.

## Subcommands

```
littlebit reflex evaluate --prompt TEXT
littlebit reflex teach --skill-id ID --prompt TEXT --response TEXT [--title T] [--domain D] [--triggers a,b] [--tools a,b]
littlebit ledger [--json]
littlebit packs verify [--packs-dir DIR]
littlebit packs install PACK_ID
littlebit packs list
littlebit packs templates
littlebit packs create PACK_ID [--template json-extractor|tool-controller|code-builder|readonly-ops|custom] [--name N] [--domain D] [--trigger a,b] [--tool a,b] [--examples-file f.json] [--no-install]
littlebit hotload sync [--dir DIRS] [--db PATH] [--max-history-pairs N]
littlebit hotload status
littlebit hotload capture --prompt TEXT --response TEXT [--provider P] [--model M]
littlebit distill build --out FILE [--db PATH] [--scope all|parts|focused] [--packs a,b] [--skills a,b] [--shop a,b] [--no-curriculum]
littlebit distill traces --out FILE [--db PATH] [--max-samples N] [--min-chars N]
littlebit compound build --name SLUG --packs a,b,c [--force] [--dry-run]
littlebit compound list [--json]
littlebit compound verify
littlebit compound quant-estimate SLUG [--bits 4] [--json]
littlebit multi plan --seat NAME=MODEL[:PORT] [...] [--host H] [--vram-mb N] [--dry-run] [--state-dir DIR]
littlebit multi start --seat NAME=MODEL[:PORT] [...] [--host H] [--vram-mb N] [--wait-ready S] [--dry-run] [--state-dir DIR]
littlebit multi status [--json] [--state-dir DIR]
littlebit multi stop [--name NAME] [--state-dir DIR]
littlebit runtime status [--port P]
littlebit runtime start MODEL [--port P] [--host H] [--alias A] [--ngl N] [--threads N] [--ctx N] [--cache-type T] [--draft-model M] [--wait-ready S] [--force]
littlebit runtime stop [--port P]
littlebit runtime bench MODEL [--ngl N] [--threads N]
littlebit runtime android-status
littlebit serve [--port 11437] [--host 127.0.0.1]
littlebit doctor
```

## Verify a checkout

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
cargo build --release --locked
./target/release/littlebit --root . packs verify
sh -n install.sh
```

An empty `reflex/competence_ledger.json` is not an error: the ledger loads as empty and
`reflex evaluate` abstains with `no_matching_skill` until a pack or hotload seeds skills.
