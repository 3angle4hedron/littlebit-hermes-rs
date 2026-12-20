# littlebit-hermes Rattle reflex core

The pure decision logic of `littlebit-hermes` lives here as a Rattle core
(`core/src/main.rt`, Rust dialect) with a Rust twin in `twin/src/policy.rs`.
Both speak the `LB1` wire and must answer every line identically.

## Slice

Moved to Rattle: ledger `tokenize`, `has_phrase`, skill `status` and
`match_skill` scoring; router `is_degenerate`, `is_question` and
`is_dangerous`; and the `gate` order that turns those facts into a
`(decision, reason)` pair (`no_matching_skill` → `muscle_memory_untrained` →
`dry_run_mastered_skill` → `server_offline` → `model_self_abstained` →
`degenerate_output` → `invalid_tool_schema` → `disallowed_tool` →
`blocked_destructive_action` → `low_confidence` → `mastered_reflex`).

Stays in Rust: the ledger file and JSON, the model call, tool-call JSON
extraction, logprob confidence, decision messages and the CLI. `littlebit-core`
includes the twin as `littlebit_core::policy`; `ledger.rs` and `router.rs`
delegate the pure helpers to it, and the Rattle binary is the parallel core.

## Wire

One request line on stdin, one response line on stdout, exit 0 (errors are
`ERR <kind>` lines). Fields are tab-separated and ASCII-only; a non-ASCII byte
returns `ERR non_ascii`. Confidence, floor and eval pass rate are integer
thousandths (`720` = 0.72, `-1000` = no logprobs).

```text
LB1<TAB>tokenize<TAB><text>                                      -> <tok>,<tok>,...
LB1<TAB>has_phrase<TAB><hay><TAB><needle>                        -> <0|1>
LB1<TAB>degenerate<TAB><text>                                    -> <0|1>
LB1<TAB>question<TAB><text>                                      -> <0|1>
LB1<TAB>dangerous<TAB><text>                                     -> <0|1>
LB1<TAB>status<TAB><collected><TAB><trained><TAB><min_examples><TAB><eval_milli> -> <untrained|learning|mastered>
LB1<TAB>match<TAB><prompt><TAB><triggers,by,comma><TAB><title><TAB><domain><TAB><description> -> <score_milli><TAB><0|1>
LB1<TAB>gate<TAB><matched><TAB><mastered><TAB><dry_run><TAB><offline><TAB><self_abstain><TAB><degenerate><TAB><tool_err><TAB><has_tool><TAB><tool_allowed><TAB><read_only><TAB><dangerous><TAB><conf_milli><TAB><floor_milli> -> <decision><TAB><reason>
```

`dry_run` means dry-run with no mock completion; `offline` means the local
model server was not called and no mock was supplied. Unknown flag/integer,
wrong arity, missing newline, trailing newline, a non-ASCII byte and an
oversize input each return their `ERR` line.

## Build and check

```bash
RATTLE_HOME=~/.local/share/rattle-toolchain/rattle-main/rattle bash rattle/check.sh
```

`build.sh` runs `rattle build --unproved` (no proof is checked; this carries no
theorem) and emits the static x86-64 Linux binary
`rattle/build/littlebit-policy-rattle`. `check.sh` builds it and the twin
binary, then runs:

- `crates/littlebit-core/tests/policy_vectors.rs`: the 98 pinned rows of
  `vectors/policy-v1.tsv` through the in-process twin, the twin binary and the
  Rattle binary, plus the oversize case.
- `crates/littlebit-core/tests/policy_differential.rs`: a deterministic
  1500-case randomized sweep; twin, twin binary and Rattle binary must return
  byte-identical responses.

Without `LITTLEBIT_POLICY_RATTLE_BIN` the tests fall back to the in-process
twin only (or fail when `LITTLEBIT_POLICY_REQUIRE_RATTLE=1`).

Built with `--unproved`: no proof is claimed.
