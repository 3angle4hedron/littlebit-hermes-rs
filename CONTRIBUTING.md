# Contributing

## Ground rules

- **Rust only.** New behaviour is Rust in this workspace. Shell is glue for `install.sh`,
  `examples/demo.sh`, `tests/smoke.sh`; no new Python, Node, Go or C#.
- **The Python original is the oracle.** When a decision rule or a data shape changes,
  `golden/router_vectors.json` is re-captured from the Python checkout and the Rust made to
  match. Do not edit the vectors to make a test pass.
- **Never weaken abstain-first.** Match floor 0.22, eval pass 0.80, default confidence floor
  0.72, minimum 5 examples. A pack install, hotload or teach must never produce a `mastered`
  skill.
- **Never delete material.** Pruned files move to `attic/` (git-ignored) rather than being
  removed, unless the file is generated build output.
- **No `unsafe`.** The workspace sets `unsafe_code = "forbid"`.

## Build and test loop

Run the same steps as CI, in this order:

```sh
cargo fmt --all
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --workspace --locked
RUSTDOCFLAGS='-D warnings' cargo doc --locked --no-deps --document-private-items
cargo build --release --locked
sh -n install.sh && sh -n examples/demo.sh && sh -n tests/smoke.sh
./target/release/littlebit --root . packs verify
sh examples/demo.sh
sh tests/smoke.sh
```

`cargo clippy` is run with `-D warnings`: a warning is a failure.

## Adding a test

- Decision behaviour → add a case to the golden vectors (re-captured from Python) and a test in
  `crates/littlebit-core/tests/golden.rs`.
- Ledger / packs / hotload behaviour the vectors do not cover → `crates/littlebit-core/tests/parity.rs`.
- Hardware fit numbers → capture from `hub/hardware.py` and extend `crates/littlebit-hub/tests/fit.rs`.
- CLI surface → `crates/littlebit-cli/tests/cli.rs` (use a throwaway temp root, never the repo's
  own ledger or `packs/`).
- Test fixtures must never paste a real home directory path; CI greps every tracked file for
  one. Use a temp dir or a neutral prefix.

## Style

- `rustfmt.toml`: 120 columns, max small heuristics. Run `cargo fmt --all`.
- Doc comments on public items; module-level `//!` comment states which Python module the file
  ports and what it covers. `RUSTDOCFLAGS='-D warnings'` is enforced.
- The crate docs are built with `--document-private-items`, so private helpers need plain names
  and comments, not dead placeholders.

## Commits

- One concern per commit; a message that says what changed and why (`core: teach records a
  skill and feedback`, not `update`).
- Do not commit generated runtime state: `reflex/competence_ledger.json`,
  `reflex/hotload_state.json`, `littlebit3/datasets/`, `hub/runtime_state.json`, `hub/logs/`
  are git-ignored. If a commit touches one of them, something is wrong with the working tree.

## Lessons

After a change where you learned something reusable about this runtime (a parity trap, a
process-lifecycle bug, a docs claim that drifted), add one dated rule to
`~/.agents/skills/autonomous-ai-agents/littlebit-hermes/LESSONS.md` (or the shared skill
library) — a rule, not a log, with the measurement that proved it.
