#!/usr/bin/env python3
"""Measure the README's above-the-fold word count, two ways, and say when they disagree.

A "fold" is whatever a reader sees before scrolling. In this repo it has been
measured as *everything above the first `---`*. That definition travels with the
layout: move the horizontal rule past a paragraph and the count drops by that
paragraph's length while the page a visitor reads is unchanged. Exactly that
happened — the fold was reported as 353 words when the 67-word limits paragraph
had simply been cut out of the measured region by a relocated `---`.

So this script reports both available definitions, always, side by side:

  before_hr   everything above the first `---`
  before_h2   everything above the first `## ` heading

When they agree, the boundary sits at the end of the fold's content and the
number is stable. When they differ, the rule is inside the content and any count
quoted from it can be changed by moving a line.

Usage
    python3 scripts/fold_wordcount.py                 # human report
    python3 scripts/fold_wordcount.py --json
    python3 scripts/fold_wordcount.py --max 360       # exit 1 when over budget

Exit codes: 0 within budget and definitions agree, 1 otherwise, 2 read error.

Stdlib only. Definition, for anyone quoting the number: markdown images, HTML and
link syntax stripped (link text kept), blockquote lines excluded, a word is a
whitespace-separated run containing at least one alphanumeric character.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DEFAULT_README = Path(__file__).resolve().parents[1] / "README.md"
TOLERANCE = 5  # words of slack before the two definitions count as divergent


def _clean(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)          # images
    text = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", " ", text)  # linked images
    text = re.sub(r"<[^>]+>", " ", text)                       # html
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)       # links -> text
    text = re.sub(r"[`*_#|]", " ", text)                       # markdown noise
    return text


def _words(text: str) -> int:
    return len([w for w in text.split() if re.search(r"[A-Za-z0-9]", w)])


def measure(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8").splitlines()
    hr = next((i for i, l in enumerate(lines) if l.strip() == "---"), len(lines))
    h2 = next((i for i, l in enumerate(lines) if l.startswith("## ")), len(lines))

    def block(end: int) -> int:
        body = "\n".join(l for l in lines[:end] if not l.lstrip().startswith(">"))
        return _words(_clean(body))

    before_hr, before_h2 = block(hr), block(h2)
    return {
        "path": str(path),
        "before_hr": before_hr,
        "before_h2": before_h2,
        "delta": before_h2 - before_hr,
        "agree": abs(before_h2 - before_hr) <= TOLERANCE,
        "hr_line": hr + 1 if hr < len(lines) else None,
        "first_h2_line": h2 + 1 if h2 < len(lines) else None,
        "with_blockquote": _words(_clean("\n".join(lines[:hr]))),
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Fold word count, two definitions.",
        epilog="The path may be given positionally or with --readme; both mean the same file.",
    )
    ap.add_argument("path", nargs="?", default=None,
                    help="README to measure (default: this repository's README.md)")
    ap.add_argument("--readme", default=None, help="same as the positional path")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--max", type=int, default=None, help="fail when before_hr exceeds this")
    args = ap.parse_args()

    # A positional path used to be rejected, which made `tool somefile || tool`
    # fall back to the default and print a perfectly plausible number for the
    # wrong file. Accepting it removes the footgun instead of documenting it.
    target = args.path or args.readme or str(DEFAULT_README)
    path = Path(target).expanduser()
    if not path.is_file():
        print(f"no such file: {path}", file=sys.stderr)
        return 2

    r = measure(path)
    if args.json:
        print(json.dumps(r, indent=2))
    else:
        print(f"{r['path']}")
        print(f"  before first '---' (line {r['hr_line']}) : {r['before_hr']} words")
        print(f"  before first '## '  (line {r['first_h2_line']}) : {r['before_h2']} words")
        print(f"  including the gate blockquote           : {r['with_blockquote']} words")
        if r["agree"]:
            print(f"  definitions agree (delta {r['delta']:+d}) — the boundary sits at the end of the fold")
        else:
            print(f"  DEFINITIONS DISAGREE (delta {r['delta']:+d}) — {abs(r['delta'])} words sit below")
            print("    '---' but above the first section heading. The fold count is boundary-dependent:")
            print("    moving the rule changes the number without changing the page. Move '---' to sit")
            print("    at the end of the fold's content, or move the first '## ' heading up to it.")

    ok = r["agree"]
    if args.max is not None and r["before_hr"] > args.max:
        print(f"  over budget: {r['before_hr']} > {args.max}", file=sys.stderr)
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
