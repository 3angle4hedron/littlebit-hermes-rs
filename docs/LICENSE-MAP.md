# License map

What ships here, where it came from, and what a commercial user may rely on.
Every number below is reproducible; the commands are at the bottom.

Repository license: **Apache-2.0** ([LICENSE](../LICENSE)). Third-party credits:
[NOTICE](../NOTICE). This file answers the question a company actually asks:
*which files can I use, and which ones poison a product?*

## What ships

| Path | Origin | License | Status |
|---|---|---|---|
| `littlebit3/`, `reflex/`, `hub/`, `packs/`, `scripts/`, `tests/`, `hermes-plugin/` | original work of this project | Apache-2.0 | ours |
| `runtime/` — 71 tracked files | [GritHat/littlebit-runtime](https://github.com/GritHat/littlebit-runtime) | Apache-2.0 | vendored; **69 byte-identical**, 2 modified (below) |
| `llama.cpp` / `ggml` | [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) at tag `b12257` | MIT | **not vendored** — fetched and patched by CMake at build time |
| `upstream/` | 6 third-party checkouts used for comparison while developing | mixed | **not shipped** — gitignored, 0 tracked files |

`runtime/` is a fork of an Apache-2.0 project, which is permitted. Apache-2.0
§4(b) requires modified files to say so, so both carry a header notice.

### The two modified files

| File | Change |
|---|---|
| `runtime/src/core/core.cpp` | thread count counts unique physical cores on x86_64 SMT; big-core threshold is 70% of the fastest instead of 80% |
| `runtime/src/llm/llm.cpp` | accepts `littlebit.format_version` as an alias for `littlebit.version` |

## Is `littlebit3/` derived from SamsungLabs/LittleBit?

SamsungLabs/LittleBit carries **CC BY-NC 4.0** terms, so anything derived from it
may not be used commercially. `littlebit3/` is not derived from it. Measured:

| Check | Result |
|---|---|
| Shared `class`/`def` names | 4 — `__init__`, `backward`, `forward`, `main` — Python protocol and entry-point names only. 452 SamsungLabs names against 52 here |
| Shared lines of 40+ characters | 6 of 801 unique stripped lines — every one generic library boilerplate: `torch.linalg.svd(M, full_matrices=False)`, `for name, param in model.named_parameters():`, `if hasattr(model, "enable_input_require_grads"):`, `model = AutoModelForCausalLM.from_pretrained(`, `out_path.parent.mkdir(parents=True, exist_ok=True)`, `tokenizer.pad_token = tokenizer.eos_token` |
| Imports of `littlebit`, `nanoquant`, or `quantization` | none |
| SamsungLabs files in the shipped tree | none — the checkouts live in `upstream/`, which git does not track |
| Calls into `runtime/tools/` | none from `hub/`, `reflex/`, `littlebit3/` |

A rename-only fork would keep most identifiers. Four protocol names out of 452
is not a fork; it is an implementation of the published method.

This is evidence, not a legal opinion. If a contract depends on it, get it
reviewed.

## The one thing that is not commercially free

Four vendored scripts are byte-identical to upstream and carry a non-commercial
edge in their own docstrings:

- `runtime/tools/llm/train.py`
- `runtime/tools/llm/make_littlebit_checkpoint.py`
- `runtime/tools/llm/official_loader.py`
- `runtime/tools/ncm/train_sudoku.py`

`train.py` states: *"Needs transformers 4.51 and a checkout of SamsungLabs/LittleBit
(CC BY-NC 4.0: results are non-commercial)."* The upstream `runtime/THIRD_PARTY.md`
classifies SamsungLabs/LittleBit as optional — *"imported by `tools/` and the
comparison tests. Not needed to convert or run models."*

Nothing in `hub/`, `reflex/` or `littlebit3/` calls these scripts. They are the
vendored project's research and comparison path and its own test suite.

**What this means in practice**

- Running Mission Control, training through `littlebit3/trainer.py`, quantising,
  and serving GGUF weights: Apache-2.0, commercial use permitted.
- Running `runtime/tools/llm/*` or `runtime/tools/ncm/*` pulls in a CC BY-NC 4.0
  dependency and makes the resulting weights non-commercial. Do not build a paid
  pipeline on them.
- Weights inherit their base model's terms regardless of this repository. Qwen3-0.6B
  is Apache-2.0; check any other base before shipping.

## Reproduce these numbers

```bash
# tracked runtime files that differ from the GritHat fork
git ls-files runtime | while read -r f; do
  g="upstream/GritHat-littlebit-runtime/${f#runtime/}"
  [ -f "$g" ] && ! diff -q "$f" "$g" >/dev/null && echo "$f"
done

# symbol and line overlap with SamsungLabs/LittleBit
python3 - <<'PY'
import pathlib
b = pathlib.Path('.')
def syms(ps):
    out=set()
    for p in ps:
        for l in p.read_text(errors='ignore').splitlines():
            s=l.strip()
            if s.startswith(('class ','def ')): out.add(s.split()[1].split('(')[0].split(':')[0])
    return out
up = syms(list((b/'upstream/SamsungLabs-LittleBit').rglob('*.py'))+list((b/'upstream/SamsungLabs-NanoQuant').rglob('*.py')))
ours = syms((b/'littlebit3').glob('*.py'))
print('symbols:', len(up), 'upstream,', len(ours), 'ours, shared', sorted(up & ours))

def longl(ps):
    return {l.strip() for p in ps for l in p.read_text(errors='ignore').splitlines() if len(l.strip()) >= 40}
up_l = longl(list((b/'upstream/SamsungLabs-LittleBit').rglob('*.py'))+list((b/'upstream/SamsungLabs-NanoQuant').rglob('*.py')))
our_l = longl((b/'littlebit3').glob('*.py'))
print('lines:', len(up_l & our_l), 'shared of', len(our_l), 'ours')
for s in sorted(up_l & our_l): print(' ', s)
PY
```

The counts are measured from the tree at the time of the last edit; `littlebit3/` keeps changing, so re-run the snippet
before quoting them. Re-checked 2026-12-17: 452/52 symbols, 4 shared; 801 lines, 6 shared.

`upstream/` is required for the second check and is not part of a clone; re-fetch
the repositories named in `NOTICE` to repeat it.
