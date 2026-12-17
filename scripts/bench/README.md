# Benchmark provenance

Every number in the README's benchmark section comes from a captured tool run.
This directory exists so a stranger can check that claim instead of trusting it.

```
python3 scripts/bench/extract_benchmarks.py --help
python3 scripts/bench/extract_benchmarks.py --db <profile>/state.db
python3 scripts/bench/extract_benchmarks.py --db <state.db> --md      # markdown table
python3 scripts/bench/extract_benchmarks.py --db <state.db> --json measurements.json
python3 scripts/bench/extract_benchmarks.py --db <state.db> --check-ledger
```

**Which database.** `--db` wins, then `$HERMES_STATE_DB`, then the single
`~/.hermes/profiles/*/state.db` if the machine has exactly one. With several
profiles it refuses and lists them:

```
SKIPPED — no database selected (5 profiles under ~/.hermes/profiles (eni, gemeni, …) —
there is no safe default; pass --db <profile>/state.db or set HERMES_STATE_DB),
so these 10 ids were NOT re-checked.
```

That refusal is the point. The captures live in one profile out of many, and a
harness that picked one silently would check the ledger against the wrong
database and report "every cited id is present" — a green result for a file it
never actually consulted.

`--check-ledger` reads every message id cited in this file — the table column and
the `msg 1919` style prose — and fails if the database no longer contains one. It
opens the database read-only. Without a database the id and verbatim-span checks
print `SKIPPED` with the counts they could not check, and the published-vs-evidence
comparison still runs: a row whose leading figure is not a rounding of a span in
its own row fails even on a public clone. Exit is 0 when every runnable check
passed, 1 when one failed.

The script opens the database **read-only** (`mode=ro`) so a live Hermes process
is never disturbed, and it needs nothing but the standard library.

## Running the checks

Both checks are read-only, standard-library only, and run from the repo root.

| Check | Command | What it needs | What it proves |
|---|---|---|---|
| Cited ids | `python3 scripts/bench/extract_benchmarks.py --check-ledger --db ~/.hermes/profiles/gemeni/state.db` | a Hermes `state.db` — resolved from `--db`, then `$HERMES_STATE_DB`, then the single profile under `$HERMES_HOME` (default `~/.hermes`, `<HERMES_HOME>/profiles/*/state.db`); several profiles with no flag refuses by name | every cited message id exists; with a database selected it also runs the span sweep below. The published-vs-evidence check needs no database. Without one, the id and span checks print `SKIPPED` plus the counts, and the command exits 1 only if a published figure does not derive from its own row. |
| Evidence spans | `python3 scripts/bench/ledger_spans.py --db ~/.hermes/profiles/gemeni/state.db` | the same resolution as the row above (`--db`, `$HERMES_STATE_DB`, single profile under `$HERMES_HOME`) | every backticked span in a ledger row is a verbatim substring of exactly one carrier named in that row's Message cell. With no database it prints `SKIPPED` plus the number of spans it could not check, then exits 0. |

`--check-ledger` is the one command that checks both tiers when a database is
present. `ledger_spans.py` is the standalone entry point for the span sweep;
it resolves a profile-qualified citation against that profile's own
`state.db` just as the ledger check does.

## Where each published figure lives

Session `local-8f05444949…` in `~/.hermes/profiles/gemeni/state.db` is the
benchmark session. Message ids are `messages.id` in that database.

A `Message` cell is a comma-separated list of `<id>#<carrier>` entries. `#output`
is the `content` of a `role='tool'` message; `#call` is the `function.arguments`
of the `tool_call` in the issuing assistant record, joined by `tool_call_id`. A
bare id with no suffix means `#output`.

A capture that lives in another agent's profile is cited by profile:
`4hedron-scary:80665`. Bare ids are checked against the `--db` given;
profile-qualified ids are checked against `~/.hermes/profiles/<profile>/state.db`
(beside the checked database first, then under `$HERMES_HOME`). A profile that is
not on the machine fails the check by name — an id nobody can open is not
provenance. The profile is one path segment: `<profile>:<id>`, never a path.

| Published figure | Message | Raw tool output |
|---|---|---|
| Target `0.55 bpw` / achieved `0.5489 bpw` (`2048×2048`) | 1645 | `"target_eff_bit": 0.55,` `"actual_eff_bit": 0.5489,` |
| Salient err `0.6097` / cos `0.793` (LB1) | 2011 | `salient_out_err=0.60968` `salient_cos=0.79269` |
| Salient err `0.3779` / cos `0.942` (LB2) | 2011 | `salient_out_err=0.37794` `salient_cos=0.94235` |
| Salient err `0.2894` / cos `0.969` (LB3) | 2011 | `salient_out_err=0.28941` `salient_cos=0.96932` |
| Salient err `0.2484` / cos `0.980` (LB3.5) | 2011 | `salient_out_err=0.24836` `salient_cos=0.97957` |
| PPL `485,165,195 → 2,046.5`, 42.2 s, 3.59 GiB | 2011 | `start: loss=57.3806 ce_ppl=485165195.41` → `loss=14.5842 ce_ppl=2046.52`, `vram : 3680.9 MiB` `elapsed: 42.2s` |
| PPL `1,778,763 → 44.88`, 140 steps, 96.7 s, 2.84 GiB | 2013 | `start_ppl=1778763.37 -> end_ppl=44.88` `140-step Skeleton Hybrid` `elapsed=96.72s` `vram=2911.7 MiB` |
| `14,490` prefill / `199.9` decode, 125 MiB | 1633#output, 1687#output | `[prompt 128 tokens, 14489.95 tok/s | generated 64 tokens, 199.91 tok/s]` + live run `227.45` (5-token prompt, 32 generated, repetition loop — not published); pushed file `(125 MiB)` / `131172416` bytes |
| `11,909` prefill / `248.4` decode, 32-step skeleton | 2013#output, 2012#call, 2003#call | `[prompt 128 tokens, 11909.01 tok/s | generated 64 tokens, 248.42 tok/s]`, banner `qwen3 0.6B Q4_K - Medium, 10 threads`; launch command names `qwen3-0.6b-lb35-skeleton-q4_k.gguf` `-ngl 99 -t 10`; trained `--steps 32` into models/qwen3-0.6b-lb35-skeleton |
| `944.8` prefill / `133.7` decode, S25 Ultra | 1687 | `[prompt 128 tokens, 944.82 tok/s | generated 64 tokens, 133.69 tok/s]`, on-device `160.79` (5-token prompt, 32 generated, repetition loop — not published) |
| `14,427` prefill / `199.6` decode, LittleBit-3 `q4_k` (`2.52 BPW`) | 2088 | `qwen3-0.6b-hermes-lb3-f16.gguf' to` `qwen3-0.6b-hermes-lb3-q4_k.gguf' as Q4_K` `(2.52 BPW)` → `[prompt 128 tokens, 14427.07 tok/s | generated 64 tokens, 199.62 tok/s]` |
| `1.71` prefill / `3.70` decode, 35B Qwen4 hybrid, `6.11 GiB` VRAM | 2118#output, 2116#output | `"prompt_per_second":1.7086842891757545` `"predicted_per_second":3.7016831200605664`; launch record `=== HEALTH & VRAM ===` → `6254 MiB, 1581 MiB, 8192 MiB` |
| Three-arm ladder: F16/CPU `22.17`, Q4_K_M/CPU `59.76`, Q4_K_M/Vulkan `292.87` decode (5-token prompt, 24 generated) | 2230#output, 2228#call | `[prompt 5 tokens, 87.92 tok/s \| generated 24 tokens, 22.17 tok/s]`, `[prompt 5 tokens, 228.77 tok/s \| generated 24 tokens, 59.76 tok/s]`, `[prompt 5 tokens, 397.15 tok/s \| generated 24 tokens, 292.87 tok/s]`; launch arms `qwen3-0.6b-hermes-fluent-f16.gguf` `-ngl 0`, `qwen3-0.6b-hermes-fluent-q4_k_m.gguf` `-ngl 0`, `-ngl 99 -t 10` |

### The 128/64 recapture — three arms, 7–9 runs each

`littlebit bench` hardwires a 128-token prompt and 64 generated tokens at temp 0;
the three arms differ only in quantisation and `-ngl`. This recapture is the
headline table 3 in `README.md`; the table above keeps the earlier one-run
5-token prompt / 24-token window as its footnote. It was run on the 3060 Ti box
while the box was otherwise loaded (`loadavg 8.74–11.70` on 24 cores, printed per
interleaved round in `4hedron-scary:80749`), so the spread is real and the median
is the figure that carries:

| Published figure | Message | Raw tool output |
|---|---|---|
| F16 / CPU `-ngl 0`: median **19.01** decode, 7 runs, range 15.04–19.45 | 4hedron-scary:80665, 4hedron-scary:80737, 4hedron-scary:80749 | `generated 64 tokens, 15.04 tok/s` (min) `generated 64 tokens, 19.01 tok/s` (median) `generated 64 tokens, 19.45 tok/s` (max) |
| Q4_K_M / CPU `-ngl 0`: median **46.30** decode, 7 runs, range 37.84–48.91 | 4hedron-scary:80665, 4hedron-scary:80737, 4hedron-scary:80749 | `generated 64 tokens, 37.84 tok/s` (min) `generated 64 tokens, 46.30 tok/s` (median) `generated 64 tokens, 48.91 tok/s` (max) |
| Q4_K_M / Vulkan `-ngl 99`: median **276.28** decode, 9 runs, range 246.37–299.85 | 4hedron-scary:80665, 4hedron-scary:80693, 4hedron-scary:80719, 4hedron-scary:80749 | `generated 64 tokens, 246.37 tok/s` (min) `generated 64 tokens, 276.28 tok/s` (median) `generated 64 tokens, 299.85 tok/s` (max) |

At the median: **2.44×** quant only (`46.30 / 19.01`), **5.97×** offload only
(`276.28 / 46.30`), **14.53×** both (`276.28 / 19.01`). Same ordering as the 5/24
ladder's `2.70× / 4.90× / 13.21×`, but the longer window penalises the CPU arms
more than the card (F16 `22.17 → 19.01`, Q4 CPU `59.76 → 46.30`, Vulkan
`292.87 → 276.28`), so the short window flattered the quant ratio and understated
offload. The first two runs of each arm came in 8–21% below the mean of everything
after them (`15.07 → 19.08`, `38.66 → 46.89`, `256.2 → 280.1`): a single 128/64 run
on a busy desk is a coin flip, which is why the median is quoted with its range.

Two figures are **not** in the table because they could not be tied to a single
run, and are recorded here so the omission is deliberate:

| Withdrawn (message ids still verified) | Why |
|---|---|
| `66,312 → 2,046.5 (32.4×)` | `66,312` is the end PPL of a 16-step run (msg 1919: `98862422.41 → 66312.09`); `2,046.5` is the end PPL of a different run (msg 2011) whose start was `485,165,195`. The ratio crossed two experiments. |
| `279.6 tok/s` (140-step skeleton) | It is the decode rate of a repetition loop — `Google Google Google …` — on the **32-step** model (msg 2013). Fast because the model emitted one token forever. |

The message ids in the table above are checked by `--check-ledger` exactly like the
published ones. A withdrawn figure is still evidence that the run existed, and a
citation that stops being checked rots the same way any other number does — so a
row is only removed from this table when the run behind it is repudiated, never
because the number stopped being quoted.


The 140-step redteam run quoted in the README notes — 12 samples, 0 clean,
decode 265.48–289.67 tok/s — is captured at
`scripts/bench/captures/skeleton140-redteam-3060ti.json` (sha256 `3ab308a9…`):
artifact path and byte size, server invocation, per-sample decode/prefill and
repeat unit. The `288.8 tok/s` the note used to quote was a single uncaptured
sample from an earlier run of the same checkpoint; the captured run's maximum is
289.67 and its median 278.13, so the note quotes the band.

## Why the repetition filter exists

`llama.cpp` reports tok/s for whatever it generated. A model that locks onto one
token generates that token until the token limit, which is the cheapest possible
decode loop and therefore always scores highest. Sampling throughput without
reading the completion selects for broken models.

`extract_benchmarks.py` therefore judges the text printed next to each
measurement and marks a sample `DEGENERATE` when its tail is a repeating unit.
Observed in this project's own logs:

| Sample | Decode | Output | Verdict |
|---|---:|---|---|
| msg 2013 | 279.55 | `Google Google Google …` | DEGENERATE |
| msg 2013 | 268.88 | `return return return …` | DEGENERATE |
| msg 2225 | 322.52 | 32 × newline | DEGENERATE |

Thresholds, in the order they run:

1. **Whitespace-only output** — the model emitted nothing but newlines; it has
   stopped producing text.
2. **Period scan** — three exact repetitions of a unit up to 80 characters, or
   four consecutive identical whitespace-separated tokens.
3. **Whole-tail tiling** — the normalised tail divides exactly into two or more
   identical parts, with no cap on the unit length and no dependence on
   punctuation. This catches a clause longer than the period-scan cap emitted
   twice and cut off by the token limit, which is a realistic 64-token failure and
   invisible to both other checks.
4. **Sentence repeat** — two or more identical sentences of 20+ characters.

Calibrated so natural prose that reuses a phrase is not rejected.

**Known boundary:** the filter flags tails that *tile exactly*. A completion that
loops once and then recovers, or that repeats a clause twice inside otherwise
varied text, is not flagged. That is deliberate — tightening further starts
rejecting legitimate prose, and a false positive discards a real measurement. If
a sample sits that close to the line, re-run it rather than publish it.

## Rules for adding a number

1. Run it, capture the raw output, keep the message id.
2. Run it again. Two runs that agree are publishable; one run that looks good is
   an anecdote. A table publishes single captured runs unless it says it is a
   median with its range and run count.
3. Never join a start from one run to an end from another. That mistake produced
   the `32.4×` figure above.
4. Never quote a tok/s figure without reading the completion it produced. The one
   exception is a `bench` row: a 128/64 timing bracket followed directly by a
   model description line, with no completion in between, where the completion
   is discarded by design (decided by shape, not by header wording). Publish
   that pair as printed, state the prompt size beside it, and never pair one
   half of it with a figure from another record.
5. `scripts/bench/extract_benchmarks.py` must still find the number after the
   change. If it can't, the number has no provenance.
6. A database that quotes this script's own output is a notebook, not a capture.
   An analyst session that pastes a report back into `state.db` would otherwise
   grow the corpus on every run and close the provenance chain on itself, so the
   extractor marks those records `self-report` and never counts them.
7. `bench` and `no-output` are different things. `bench` is a 128/64 timing row
   followed directly by a model banner whose pair is complete. `no-output` is
   throughput with no completion and no bench shape to explain it — a capture
   that failed, and never publishable.
8. A multi-arm run's flags live one message earlier, not only in the output. The
   extractor pairs each tool message with the assistant `tool_call_id` that
   issued it, splits the command on its `echo "=== LABEL ==="` markers and the
   output on the same `=== LABEL ===` headers, and takes the `.gguf` path and
   `-ngl` from the matching leg (`artifact_source: command`). A leg with no
   `-ngl` records `None`, never `0`. A ratio still has to name the one variable
   between its two arms — same prompt, same thread count, one change.
