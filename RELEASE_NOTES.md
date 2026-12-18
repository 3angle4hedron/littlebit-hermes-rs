0.1.0 is the first Rust rebuild of `littlebit-hermes`: the abstain-first local skill runtime for Hermes Agent, in one `littlebit` binary. No Python runtime, no server required.

- **Abstain-first reflex gate.** A prompt is matched against the competence ledger. No skill match returns `abstain` / `no_matching_skill`; a matched skill that is not trained and eval-verified returns `abstain` / `muscle_memory_untrained` with the example count it still needs. Installing a pack, creating a pack, hot-loading a `SKILL.md` or teaching an example never marks a skill `mastered` — only a training result above 5 trained examples and a 0.80 eval pass rate does.
- **Reflex router and ledger.** `littlebit reflex evaluate` (dry run, never calls a model), `reflex teach`, `ledger [--json]`; a JSON ledger at `<root>/reflex/competence_ledger.json` with atomic writes.
- **Pack studio.** Nine shipped business packs (`devops-ops`, `hermes-coder`, `mimic-s25-phone`, `sales-crm`, `sec-code-audit`, `sec-log-watch`, `sec-recon`, `support-triage`, `website-builder`), `packs verify` self-tests, `packs install`, `packs list`, and `packs create` from five templates with an ABSTAIN boundary example and eval cases generated.
- **SKILL.md hot-load.** `hotload sync` hashes and registers skills from `~/.agents/skills` and `$HERMES_HOME/skills`, matches history from `state.db` (read-only), and `hotload capture` stores scrubbed cloud-teacher turns.
- **Distillation datasets.** `distill build` (ChatML JSONL from state.db, packs, skills, feedback and curriculum) and `distill traces` (calibration turns), with secret scrubbing.
- **Local llama-server runtime.** `runtime status|start|stop|bench`, fit-based launch flags from the live Linux profile, ownership-based status (`running` / `foreign`), port-matched stop and orphan reap.
- **Mission-control hub.** `littlebit serve` on `127.0.0.1:11437` with health, hardware, ledger, packs, hot-load, evaluate, verify, serve/stop and chat-proxy routes.
- **Parity.** The router, ledger, hot-load and pack decisions are pinned against golden vectors captured from the Python original (`golden/router_vectors.json`): 18 reflex cases, 7 chat cases, 27 match cases, 34 pure checks; hardware fit numbers are pinned against the Python's `assess_model_fit`.

Install (Linux):

```sh
git clone https://github.com/hunterlaidlawwork/littlebit-hermes-rs
cd littlebit-hermes-rs
./install.sh
```

`install.sh` builds this checkout with cargo when Rust is present, otherwise downloads the release binary for this version and checks it against `SHA256SUMS.txt`, then installs `~/.local/bin/littlebit` and the agent skill. There is no Windows installer yet; releases ship Linux x86_64 only.

Or build it yourself with `cargo build --release --locked`. Read [docs/MANUAL.md](docs/MANUAL.md) for the command reference.
