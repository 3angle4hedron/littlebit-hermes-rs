# Security policy

## Reporting a vulnerability

Report it **privately**, not in a public issue: go to the **Security** tab of this repository,
choose **Report a vulnerability**, and fill in the form.

Include what happens, how to reproduce it (command, prompt, pack or ledger JSON), and the
version / commit.

## What is in scope

- `littlebit` CLI: `--root` / `LITTLEBIT_ROOT` path handling, pack and SKILL.md parsing, the
  reflex router decision paths, the atomic ledger/state writes.
- The abstain-first invariants: a skill that is not `mastered` (trained ≥ 5 and eval pass rate
  ≥ 0.80) must not execute; unknown prompts must return `no_matching_skill`; read-only skills
  must block destructive tool arguments (`rm -rf`, `mkfs`, `dd if=`, `drop table`,
  `truncate table`, `shutdown`, `reboot`); disallowed tools must be blocked.
- Secret scrubbing in `distill`, `hotload` (SKILL.md demos, history matching) and cloud capture:
  the six patterns for API keys, GitHub/HF tokens, Google keys, bearer tokens and
  `api_key/token/password/secret` assignments.
- `runtime start` process launching: argument construction, refusing to displace a foreign
  listener without `--force`, port-matched stop and the `/proc/<pid>/exe` check in the orphan
  reap.
- The hub HTTP server (`littlebit serve`): request parsing, 4 MB JSON body cap, route handling,
  no path traversal, no secret exposure through `/api/*`.
- `install.sh`: the release download is verified against `SHA256SUMS` before installation; a
  checksum mismatch aborts.

## What is not a vulnerability by itself

- The hub is unauthenticated and intended for `127.0.0.1` or a trusted network; anyone who can
  reach it can evaluate prompts, install packs and start/stop the local server. Binding it to a
  public interface is the operator's choice.
- Hot-loading `~/.agents/skills` and reading `$HERMES_HOME/state.db` is the feature: the tool
  reads the operator's own skill libraries and Hermes session database (read-only).
- A skill can only be promoted to `mastered` through `register_training_result` (training +
  eval), not by editing a pack, installing it, or teaching examples. A pack that ships
  `eval_pass_rate: 1.0` in its JSON does not set the ledger field — install starts at 0.0 and
  `learning`.
- Model output is treated as untrusted: it is checked for degeneration, parsed as a tool call,
  allowlisted and pattern-blocked before anything could act on it. The binary itself never
  executes a model-emitted tool call; it returns the decision JSON.

## Supported versions

Pre-1.0 (`0.1.x`). Fixes land on `main`; security fixes are called out in `CHANGELOG.md`.
