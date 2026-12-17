#!/usr/bin/env python3
"""Measure generation throughput of a local checkpoint, and refuse to publish a loop.

The 279.6 tok/s row this repo withdrew was a repetition loop: a model locked onto
one token decodes faster than one that has to choose, so the highest tok/s in a run
is usually the broken sample. This harness asks the same checkpoint several
questions, records llama-server's own timings, and marks every sample whose tail is
periodic. It prints the rate for the clean samples only, and exits non-zero when
there are none — because then there is no number to publish.

Usage
    dist/linux-x86_64/llama-server -m models/<dir>/<model>.gguf --port 11441 -ngl 99 &
    python3 scripts/bench/skeleton140_redteam.py --base http://127.0.0.1:11441

Stdlib only. No weights are bundled; point it at a server you started yourself.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.bench.extract_benchmarks import is_degenerate  # noqa: E402

FILLER = (
    "The local runtime turns a workflow that was solved once with a cloud model into a reusable skill, "
    "and then serves that skill from a small quantised model on the user's own hardware. "
) * 4

PROMPTS = [
    ("explain", "Explain in one paragraph how a quantised local model serves a skill without calling the cloud. " + FILLER),
    ("gate", "Summarise what an abstain-first gate does and why a business would want one. " + FILLER),
    ("gpu", "Write a short paragraph about running an assistant on an 8 GB graphics card. " + FILLER),
    ("neutral", "The quick brown fox jumps over the lazy dog and then walks back to the barn. " + FILLER),
]


def run(base: str, prompt: str, n_predict: int) -> dict:
    body = json.dumps({
        "prompt": prompt, "n_predict": n_predict, "temperature": 0.0, "top_k": 1,
        "cache_prompt": False, "stream": False,
    }).encode()
    req = urllib.request.Request(base.rstrip("/") + "/completion", data=body,
                                headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        data = json.loads(resp.read().decode())
    timings = data["timings"]
    text = (data.get("content") or "").strip()
    degenerate, unit = is_degenerate(text)
    return {
        "prefill_tps": round(timings["prompt_per_second"], 1),
        "decode_tps": round(timings["predicted_per_second"], 2),
        "prompt_tokens": timings["prompt_n"],
        "predicted_tokens": timings["predicted_n"],
        "degenerate": degenerate,
        "repeat_unit": unit,
        "text": text,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:11441")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--n-predict", type=int, default=64)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    rows = []
    for name, prompt in PROMPTS:
        for i in range(args.runs):
            sample = run(args.base, prompt, args.n_predict)
            sample.update({"prompt": name, "run": i})
            rows.append(sample)
            print(f"{name:8s} run{i}  prefill {sample['prefill_tps']:8.1f}  "
                  f"decode {sample['decode_tps']:7.2f}  "
                  f"{'DEGENERATE ' + sample['repeat_unit'][:14] if sample['degenerate'] else 'clean'}")
            print(f"         {sample['text'][:110]}")

    clean = [r["decode_tps"] for r in rows if not r["degenerate"]]
    print(f"\nclean samples: {len(clean)}/{len(rows)}")
    if clean:
        print(f"decode tok/s, clean only: min {min(clean):.2f}  "
              f"median {statistics.median(clean):.2f}  max {max(clean):.2f}")
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1))
    if not clean:
        print("no clean sample: this checkpoint has no publishable generation rate")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
