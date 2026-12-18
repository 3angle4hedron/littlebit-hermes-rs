# Compounding packs and running several tiny models

Two related features for small local models:

- **Compound packs** compile two or more verified LittleBit packs into one pack and one
  training/eval dataset. It is **data-level compounding** — an honest way to train one tiny
  student model for several tasks.
- **Multi-seat runtime** runs several tiny models at the same time, each on its own
  auto-picked free port, with state in `seats.json`.

## What compounding is (and is not)

LittleBit packs are **data**: skills, triggers, examples, eval cases and optional skill
directories. Compounding merges that data. It does **not** merge GGUF weights. There is no
magic weight averaging, task-arithmetic or model soup here: a compound pack is a unified
training/eval package for one tiny student model distilled from the merged dataset.

### Benefits

- **One tiny student model instead of 2+ task models.** Smaller resident RAM/VRAM footprint
  than keeping one model per task loaded.
- **One process and one port instead of N.** One `llama-server`, one lifecycle, one endpoint,
  simpler health checks and clients.
- **Faster cold start.** Loading one small quantized model beats loading several.
- **Shared patterns on overlapping tasks.** Duplicate skills, examples and eval cases are
  deduped, and shared triggers/prompt patterns are trained once.
- **Repeatable growth loop.** Build two or more packs, verify them, compound them, build the
  merged dataset, train and quantize a tiny GGUF, then gate it on the merged eval set.

### Limits (read these before replacing per-task models)

- **Conflicting tasks can interfere.** One student model has one set of weights; tasks that
  disagree or are very unlike each other can cause catastrophic forgetting or degraded
  accuracy. Keep ABSTAIN boundary cases strict and evaluate per-task slices, not only the
  merged total.
- **Weight merging needs trained adapters.** Merging LoRA adapters or fine-tuned checkpoints
  is a separate training-side technique; LittleBit packs do not carry adapters or weights.
  `compound build` compiles a dataset and metadata only.
- **Always run eval gates before replacing per-task models.** Train the student, run the
  merged `eval_cases[]` (plus per-source slices), and keep the per-task models until the
  student passes. The compound pack stays `review.status: needs_review` because it merges
  existing reviewed-or-scaffolded content without inventing expected answers.
- **Quantization is an estimate here, not a benchmark.** `compound quant-estimate` prints
  token and GGUF size estimates from arithmetic. Measure the actual trained file.

## Commands

### Build a compound pack

```sh
littlebit --root ~/.local/share/littlebit compound build --name compound-smoke --packs pack-a,pack-b
littlebit --root ~/.local/share/littlebit compound build --name compound-smoke --packs pack-a,pack-b --dry-run
littlebit --root ~/.local/share/littlebit compound build --name compound-smoke --packs pack-a,pack-b --force
```

Rules:

- At least **two distinct** source packs are required; a single pack is refused with a clear
  error (`use it directly`).
- Every source pack must exist at `<root>/packs/<id>.json` and pass the same checks as
  `packs verify`. A failing source pack is refused and named with its issues.
- Reads only data: the output is `<root>/packs/<slug>.json` plus `<root>/packs/<slug>/skills/`.
- Skills are the union: identical skill objects (same `skill_id` and identical content) dedupe
  and their triggers are unioned; a duplicate `skill_id` whose content differs is kept under
  `<skill_id>-<sourcepack>`, and examples/eval cases referencing it are remapped.
- Top-level `triggers` is the deduped union of every skill's triggers.
- Examples dedupe on normalized user prompt + normalized assistant expected answer (case and
  whitespace collapsed). Eval cases dedupe on normalized prompt + expectations (all fields
  except `name`, `needs_review` and `prompt`), so cases asserting different answers stay apart.
- Metadata written: `compound: {sources, built_at, dedupe: {skills_before, skills_after,
  examples_before, examples_after, eval_cases_before, eval_cases_after, triggers_before,
  triggers_after}}`; `review.status` is `needs_review`.
- `--force` archives an existing `<slug>.json` and `<slug>/` to
  `<root>/attic/compound-<slug>-<epoch>/` first, then rebuilds. Without `--force` an existing
  compound is refused.
- The report prints before/after counts, `dedupe_saved`, `size_bytes_before`,
  `size_bytes_after`, `size_reduction_bytes` and `size_reduction_pct`.

### List and verify

```sh
littlebit compound list
littlebit compound list --json
littlebit compound verify
littlebit --root . packs verify          # compound packs pass the normal pack verify too
```

`compound list` shows compound packs only, with source count, skill/example/eval counts,
savings and review status. `--json` prints the machine-readable contract below. `compound
verify` runs the normal pack verify on each compound plus compound metadata checks (2+ sources,
dedupe block, `review.status == needs_review`).

### Quantization estimate

```sh
littlebit compound quant-estimate compound-smoke
littlebit compound quant-estimate compound-smoke --bits 5 --json
```

Prints a table of candidate tiny parameter counts (`0.5B`, `1B`, `1.5B`, `3B`) with estimated
GGUF MB at 4/5/8 bits, plus estimated dataset tokens and eval tokens. Method:

- tokens = `ceil(chars / 4)` over example message content (and eval prompt/expected text);
- GGUF MB = `params * bits / 8` bytes times a 1.10 overhead factor for metadata, tokenizer and
  higher-precision embedding/norm tensors, divided by `1024 * 1024`.

These are **estimates only**. A compound pack's dataset is meant for a 4-bit (`Q4_K_M`) tiny
model; actual size varies with architecture, tokenizer, KV cache and the exact quantizer
recipe. No benchmark numbers are fabricated or claimed.

## Compounding workflow

```sh
littlebit --root ~/.local/share/littlebit packs verify
littlebit --root ~/.local/share/littlebit compound build --name compound-smoke --packs pack-a,pack-b
littlebit --root ~/.local/share/littlebit compound verify
littlebit --root ~/.local/share/littlebit compound quant-estimate compound-smoke
littlebit --root ~/.local/share/littlebit packs install compound-smoke
littlebit --root ~/.local/share/littlebit distill build --out train.jsonl --packs compound-smoke
# train and quantize a tiny GGUF (Q4_K_M), then gate on the merged eval set before replacing
# the per-task models:
littlebit --root ~/.local/share/littlebit runtime start student.gguf
```

`distill build --packs compound-smoke` reads the staged `pack_compound-smoke.jsonl` produced
by `packs install compound-smoke`; install the compound pack before building the dataset.

## Multi-seat runtime

Run several tiny models at once, each on its own port (auto-picked from `8081` upward):

```sh
littlebit multi plan --seat a=models/a.gguf --seat b=models/b.gguf --dry-run
littlebit multi start --seat a=models/a.gguf --seat b=models/b.gguf
littlebit multi start --seat a=models/a.gguf:8090 --seat b=models/b.gguf --vram-mb 6144
littlebit multi status
littlebit multi status --json
littlebit multi stop --name a
littlebit multi stop
```

- Seat syntax: `NAME=MODEL[:PORT]`. Repeat `--seat` for each seat. Names may contain letters,
  digits, `-`, `_`, `.` and must be unique.
- Ports: explicit ports must be free and unique; otherwise ports are auto-picked from `8081`
  upward skipping busy sockets and ports already recorded in `seats.json`. Start refuses a
  busy port, a duplicate seat name, and a duplicate/recorded name.
- State: `seats.json` lives in `$LITTLEBIT_DATA_DIR` (else `$XDG_DATA_HOME/littlebit`, else
  `~/.local/share/littlebit`), overridable with `--state-dir DIR` on the `multi` commands. Each
  seat records `name, model, model_path, port, host, pid, url (http://127.0.0.1:PORT/v1),
  alias, started_at, log_file`.
- Spawning reuses the runtime's own serve path (`runtime.rs`: fit flags, process group, log
  file), one process per seat. `--wait-ready S` defaults to 30 s per seat; `--wait-ready 0`
  spawns and only checks the child is alive without probing `/health`.
- `--vram-mb N` is a total memory budget check: it compares against free GPU VRAM from
  `nvidia-smi` when available, else `MemAvailable` from `/proc/meminfo`. If neither probe is
  available it says so clearly and leaves the budget unverified. Start refuses when the budget
  exceeds the readable source.
- `multi stop [--name NAME]` sends SIGTERM, waits up to 2.5 s, then SIGKILL, and removes the
  seat record; stopping all seats removes `seats.json`.
- **Tests / fake runtime:** when no `llama-server` binary or GGUF is available, point
  `$LITTLEBIT_BIN` at any executable that stays alive ignoring the server arguments and pass
  `--wait-ready 0`. This is how the test suite exercises start/status/stop without a real model
  and without leaking processes.

### Machine-readable contract for Powerkit

`compound list --json`:

```json
{
  "compounds": [
    {
      "name": "Compound Smoke Compound Pack",
      "pack_id": "compound-smoke",
      "sources": ["pack-a", "pack-b"],
      "source_count": 2,
      "skill_count": 5,
      "example_count": 5,
      "eval_case_count": 5,
      "savings": {"skills": 1, "examples": 2, "eval_cases": 1},
      "built_at": 1760000000,
      "review_status": "needs_review",
      "path": ".../packs/compound-smoke.json"
    }
  ],
  "packs_dir": ".../packs"
}
```

`compound quant-estimate <slug> --json`:

```json
{
  "ok": true,
  "pack_id": "compound-smoke",
  "is_compound": true,
  "bits": 4,
  "dataset_tokens": 1234,
  "examples": 5,
  "eval_cases": 5,
  "table": [
    {
      "params_b": 0.5,
      "params_label": "0.5B",
      "params": 500000000,
      "est_gguf_mb": {"4": 262.3, "5": 327.9, "8": 524.5},
      "est_gguf_mb_at_bits": 262.3
    }
  ],
  "note": "Estimates only. ..."
}
```

`multi status --json`:

```json
{
  "ok": true,
  "state_file": ".../seats.json",
  "seats": [
    {
      "name": "a",
      "model": "models/a.gguf",
      "model_path": ".../models/a.gguf",
      "port": 8081,
      "pid": 12345,
      "url": "http://127.0.0.1:8081/v1",
      "up": true,
      "status": "up",
      "alias": "a",
      "started_at": 1760000000,
      "health": {"status": "ok"},
      "log_file": ".../hub/logs/llama-server-8081.log"
    }
  ],
  "count": 1,
  "up_count": 1
}
```

Suggested Powerkit buttons map to:

- Build compound from selected packs:
  `littlebit --root <data-root> compound build --name <slug> --packs <a,b,c> [--force]`
- Start a seat: `littlebit multi start --seat <name>=<model-path>[:<port>] [--vram-mb N]`
- Stop a seat: `littlebit multi stop --name <name>`
- Refresh: `compound list --json`, `multi status --json`, `compound quant-estimate <slug> --json`.

All of these exit 0 on `ok: true` and 1 on `ok: false`, with the JSON on stdout.
