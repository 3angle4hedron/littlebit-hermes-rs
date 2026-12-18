# littlebit-hermes-rs

**Abstain first.** A local skill runtime for Hermes Agent — rebuilt in Rust: one binary,
`littlebit`, no Python runtime.

A prompt is matched against a competence ledger. If no skill is mastered for it, the router
abstains (`no_matching_skill`), or abstains because the skill is still learning
(`muscle_memory_untrained`) and tells you how many examples it needs. It only executes when the
skill has trained examples, an eval pass rate above 0.80, a valid tool call in the skill's
allowlist, and enough token confidence. Installing a pack, hot-loading a `SKILL.md`, creating a
pack or teaching an example never marks a skill mastered — only a training result does.

This is the Rust rebuild of
[`littlebit-hermes`](https://github.com/hunterlaidlawwork/littlebit-hermes) (Python original at
`7450b7c`, app version `0.1.3`). The reflex router, competence ledger, pack studio, SKILL.md
hot-load and cloud capture, distillation dataset builders, llama-server lifecycle and hub core
routes are ported and pinned by golden vectors captured from the Python. See
[`docs/PARITY.md`](docs/PARITY.md) for the module map and what is deliberately out of scope.

## Install

```sh
git clone https://github.com/hunterlaidlawwork/littlebit-hermes-rs
cd littlebit-hermes-rs
./install.sh
```

With Rust (cargo) `install.sh` builds this checkout; without cargo, or when the build fails, it
downloads the release binary for the `Cargo.toml` version and verifies it against `SHA256SUMS`
before installing. The binary goes to `~/.local/bin/littlebit` (`PREFIX` overrides) and the
agent skill to `~/.agents/skills/autonomous-ai-agents/littlebit-hermes/`.

Or build it yourself:

```sh
cargo build --release --locked        # target/release/littlebit
```

Requirements: Rust ≥ 1.80 to build; a prebuilt Linux x86_64 binary in the GitHub release. No
Python, no Node, no runtime dependencies.

## Quick start

```sh
# 1. Verify the 9 shipped business packs (structure, ABSTAIN boundary, eval cases,
#    tool allowlist, and that a freshly installed pack abstains).
littlebit --root . packs verify

# 2. Ask the gate about a prompt it has no skill for.
littlebit --root . reflex evaluate --prompt "what is the capital of France"
#   decision: abstain, reason: no_matching_skill

# 3. Install a pack, then ask about a prompt it covers: recognised, still abstaining.
littlebit --root . packs install support-triage
littlebit --root . reflex evaluate --prompt "classify this support ticket about my refund"
#   decision: abstain, reason: muscle_memory_untrained, matched_skill: support-ticket-classify

# 4. Create a new pack from a template (auto ABSTAIN boundary example + eval cases).
littlebit --root . packs create weekly-report --template json-extractor --domain reporting

# 5. Teach a skill a verified answer, then inspect the ledger.
littlebit --root . reflex teach --skill-id expense-review \
  --prompt "review expense 1" --response "approved"
littlebit --root . ledger

# 6. Hot-load SKILL.md files from the skill libraries into the ledger.
littlebit --root . hotload sync
littlebit --root . hotload status

# 7. Serve the mission-control hub on 127.0.0.1:11437.
littlebit --root . serve
```

`--root` defaults to `$LITTLEBIT_ROOT`, else the current directory. The ledger lives at
`<root>/reflex/competence_ledger.json`, packs at `<root>/packs/`.

## Commands

```
littlebit reflex evaluate --prompt TEXT
littlebit reflex teach --skill-id ID --prompt TEXT --response TEXT [--title T] [--domain D] [--triggers a,b] [--tools a,b]
littlebit ledger [--json]
littlebit packs verify [--packs-dir DIR]
littlebit packs install PACK_ID
littlebit packs list
littlebit packs templates
littlebit packs create PACK_ID [--template json-extractor|tool-controller|code-builder|readonly-ops|custom]
                                  [--name N] [--domain D] [--description D] [--trigger a,b] [--tool a,b]
                                  [--read-only|--writable] [--examples-file f.json] [--abstain-prompt T]
                                  [--abstain-reason T] [--confidence-floor F] [--no-install]
littlebit hotload sync [--dir DIRS] [--db PATH] [--max-history-pairs N]
littlebit hotload status
littlebit hotload capture --prompt TEXT --response TEXT [--provider P] [--model M]
littlebit distill build --out FILE [--db PATH] [--scope all|parts|focused] [--packs a,b]
                              [--skills a,b] [--shop a,b] [--no-curriculum] [--max-conversations N]
littlebit distill traces --out FILE [--db PATH] [--max-samples N] [--min-chars N]
littlebit runtime status [--port P]
littlebit runtime start MODEL [--port P] [--host H] [--alias A] [--ngl N] [--threads N] [--ctx N]
                                [--cache-type T] [--draft-model M] [--wait-ready S] [--force]
littlebit runtime stop [--port P]
littlebit runtime bench MODEL [--ngl N] [--threads N]
littlebit runtime android-status
littlebit serve [--port 11437] [--host 127.0.0.1]
littlebit doctor
```

Environment (`LITTLEBIT_ROOT`, `LITTLEBIT_API_PORT`, `LITTLEBIT_ANDROID_PORT`, `LITTLEBIT_BIN`,
`LITTLEBIT_MODELS_DIR`, `HERMES_HOME`) is read at call time; defaults and behaviour are in
[`docs/OPERATIONS.md`](docs/OPERATIONS.md).

## Measured proof

All output below is from the release build of this tree on 2026-12-18 (Rust stable 1.100.0,
Linux x86_64); the release binary is 4,487,672 bytes.

```
$ cargo fmt --all -- --check                      -> exit 0
$ cargo clippy --locked --workspace --all-targets -- -D warnings   -> exit 0
$ cargo test --workspace --locked                 -> exit 0
     Running tests/cli.rs        test result: ok. 3 passed; 0 failed
     Running unittests src/lib.rs (core)  test result: ok. 3 passed; 0 failed
     Running tests/golden.rs     test result: ok. 5 passed; 0 failed
     Running tests/parity.rs     test result: ok. 6 passed; 0 failed
     Running tests/fit.rs        test result: ok. 3 passed; 0 failed
     (20 passed, 0 failed across the workspace; doc-tests 0)
$ RUSTDOCFLAGS='-D warnings' cargo doc --locked --no-deps --document-private-items  -> exit 0
$ cargo build --release --locked                  -> exit 0
$ sh -n install.sh                                -> exit 0
$ sh tests/smoke.sh                               -> smoke ok: packs=9 templates ok doctor ok
```

`sh examples/demo.sh` (paths shortened to `$TMPDIR` / `$PWD`):

```
demo root: $TMPDIR
binary:    $PWD/target/release/littlebit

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

`packs verify` on the repo root — 9 packs, each `ok: true`:

```
$ littlebit --root . packs verify
{
  "ok": true,
  "pack_count": 9,
  "reports": [
    { "pack_id": "devops-ops", "name": "On-Prem DevOps & Safe Log Diagnostics",
      "skills": 1, "examples": 10, "abstain_examples": 2, "eval_cases": 3,
      "ok": true, "issues": [] },
    ...
```

(The full report lists all nine: `devops-ops`, `hermes-coder`, `mimic-s25-phone`, `sales-crm`,
`sec-code-audit`, `sec-log-watch`, `sec-recon`, `support-triage`, `website-builder`. Each has
10 examples, 2 ABSTAIN examples and 2–3 eval cases, except `website-builder` with 42 examples;
all nine are `"ok": true`.)

Golden parity: `golden/router_vectors.json` holds the Python decisions — 18 reflex cases, 7
chat cases, 27 skill-match cases, 34 pure checks — and `crates/littlebit-core/tests/golden.rs`
asserts equality field for field. `crates/littlebit-hub/tests/fit.rs` pins `assess_model_fit`
against numbers captured from `hub/hardware.py`.

## Repository layout

```
crates/littlebit-core/   ledger, router, hotload, packs, datasets   (tests: golden, parity)
crates/littlebit-hub/    hub HTTP server, llama-server lifecycle, hardware fit  (tests: fit)
crates/littlebit-cli/    the `littlebit` binary                      (tests: cli)
golden/                  router_vectors.json, curriculum.json, gen_router_vectors.py (provenance)
packs/                   9 business skill packs (devops-ops .. website-builder)
skills/autonomous-ai-agents/littlebit-hermes/SKILL.md   installed by install.sh
docs/                    PARITY.md (Python -> Rust map), OPERATIONS.md (env, ports, routes)
examples/demo.sh, tests/smoke.sh, install.sh
.github/workflows/       ci.yml, audit.yml, release.yml
```

Design notes and invariants: [`ARCHITECTURE.md`](ARCHITECTURE.md). Contributing guide:
[`CONTRIBUTING.md`](CONTRIBUTING.md). Security policy: [`SECURITY.md`](SECURITY.md).

## Scope

Ported: reflex gates and teach, ledger, pack verify/install/list/templates/create, SKILL.md
hot-load and history matching, cloud capture with secret scrubbing, distillation dataset build
and calibration traces, llama-server lifecycle (fit-based flags, ownership-aware status, stop,
orphan reap, bench), hub core HTTP routes, doctor, Android hardware profile status.

Not ported (needs GPU training, Android tooling or a browser stack): QAT/LoRA training,
compressor, Android APK deploy over adb, REA verification, Hugging Face catalog/download,
media jobs, LSP static verification (`gates.lsp_verified` stays `true`; schema/allowlist/
destructive-pattern checks still run), the full Python console and MCP server.

## Licence

MIT — see [`LICENSE`](LICENSE).
