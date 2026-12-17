# Security and safety

What this project enforces, what it does not, and how to report a problem.
Nothing here has been through a third-party audit.

## The safety property

A local model is not allowed to act on a task it was not trained for. That is
enforced in `reflex/router.py`, outside the model, and it is the one guarantee
this project will defend:

- **Gate 1** — the prompt must match a registered skill whose ledger state is
  `mastered` (trained and eval-verified; not a flag someone sets by hand).
- **Gate 2** — an emitted `<tool_call>` must be valid JSON naming a tool in that
  skill's `allowed_tools`, and must not match a destructive pattern when the skill
  is read-only.
- **Gate 3** — the output must clear the skill's confidence floor and not be a
  repetition loop.

A failed gate returns `abstain` with a named reason and an escalation step. See
`docs/ARCHITECTURE.md` for the full list of reasons.

This is a capability boundary, not a correctness guarantee. A mastered skill can
still be wrong, and a general question in Local Chat is answered by the model with
no gate at all — it may be answered confidently and wrongly. That limit is stated
in the README and should be assumed before deployment.

## Secret handling

Everything written to a dataset goes through `scrub_text` in `reflex/hotload.py`
first. The patterns it redacts, as implemented:

| Pattern | Replaced with |
|---|---|
| `sk-…` | `[REDACTED_KEY]` |
| `ghp_…` | `[REDACTED_GH_TOKEN]` |
| `hf_…` | `[REDACTED_HF_TOKEN]` |
| `AIza…` | `[REDACTED_GOOGLE_KEY]` |

Session ingestion reads visible `user`/`assistant` turns only — internal
`reasoning` columns are never exported into training sets. `.gitignore` excludes
datasets, logs, caches and weights so operational data is not committed.

The scrubber is a denylist of common credential shapes. It is not a guarantee that
no secret can reach a dataset: a credential in an unfamiliar format passes
through. Treat a training set as sensitive, not as sanitised.

## What is not defended

- **The console has no authentication.** It binds `127.0.0.1` by default and
  serves its JSON API to anyone who can reach the port. Do not expose it on
  `0.0.0.0`. `LITTLEBIT_HOST` changes the bind address; nothing else guards it.
  Loopback does not stop a web page open in the same browser, so the console
  answers **403** to any request whose `Host` is not `127.0.0.1`, `localhost` or
  `[::1]` (the DNS-rebinding case) and to any request whose `Origin` is on another
  host (a cross-site POST to `/api/stop`, `/api/serve` or `/api/chat_proxy`). It
  sends no `Access-Control-Allow-Origin` header, so another site cannot read these
  responses either. A client with no `Origin` — `curl`, a script — is unaffected.
  If you reach the console through a tunnel or a hostname, map it to `localhost`
  (`ssh -L 11437:127.0.0.1:11437`), not to a name that arrives in the `Host` header.
- **Untrusted model output.** The local model's text is attacker-influenced if its
  inputs are. The gates constrain which tools a skill may name, not what a
  malicious prompt inside a document can persuade a mastered skill to do.
- **Prompts from the wider web.** Anything fetched and fed to the crystallizer can
  become training data. Review a skill's `allowed_tools` before mastering it.
- **The Hermes Agent around it.** The plugin exposes tools with whatever
  permissions the agent runs with. The gates limit the *local model*, not the
  agent calling it.
- **Weights.** No model weights are distributed here. `make model` downloads a
  public GGUF and checks its SHA-256 against the published value; the content of
  that file is the publisher's responsibility.

## Reporting

Open a private report through GitHub:

**Security → Report a vulnerability** on
[the repository](https://github.com/hunterlaidlawwork/littlebit-hermes/security/advisories/new).

Do not open a public issue for an unfixed vulnerability. There is no paid bounty
and no formal SLA — this is a pre-1.0 project with a single maintainer. Expect an
acknowledgement before a fix schedule, and credit in the advisory if you want it.

For anything not security-shaped (a wrong number, a broken claim) open an issue;
this project cares about those too.
