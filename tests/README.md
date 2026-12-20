# tests/

The Rust tests live beside the crates:

| suite | file | what it pins |
|---|---|---|
| golden router vectors | `crates/littlebit-core/tests/golden.rs` | field-for-field equality against `golden/router_vectors.json` captured from the Python: 18 reflex cases, 7 chat cases, 27 skill-match cases, pure checks (degeneracy, question detection, logprob confidence, tool-call extraction) and dangerous patterns |
| core parity | `crates/littlebit-core/tests/parity.rs` | ledger training result / promotion to `mastered` / summary, `teach` feedback, cloud capture scrubbing, profile-home default, pack studio `create_custom_pack` + `verify_all_packs`, `list_packs` shape |
| hardware fit | `crates/littlebit-hub/tests/fit.rs` | `assess_model_fit` tiers and launch flags on Linux and S25 Ultra profiles, numbers captured from `hub/hardware.py` |
| CLI round trip | `crates/littlebit-cli/tests/cli.rs` | the `littlebit` binary: `packs verify` on the repo's 9 packs, `reflex evaluate` abstain, create/teach/hotload capture in a throwaway root |
| unit | `crates/littlebit-core/src/{dataset,hotload}.rs` | scrub patterns, dataset builder, SKILL.md frontmatter and trigger extraction |

This folder holds the post-build shell smoke test, run by CI after `cargo build`:

```sh
sh tests/smoke.sh
```

It requires `--help`, `packs verify` (9 packs, `ok: true`), `packs templates` (5 templates) and
`doctor` to succeed against the checkout, with no network and no model call.
