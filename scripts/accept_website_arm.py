#!/usr/bin/env python3
"""Acceptance verdict for a website-builder arm's output page.

`check_site_markers.py` answers "how many of the 16 markers are present". This
answers the question the run is actually graded on: does the page clear the bar
set before training — the markers, a closing `</html>`, and a length inside the
ceiling the training window was sized for.

The bar, and why each part exists:

- markers: a LoRA under 14/16 is not better than the deterministic generator
  that produced the dataset (`make_website_builder_pack.py` renders every brief
  in the pack at 16/16), so 14 is the floor for "the arm generalised".
- closed: the base model hit its token cap at 6,772 and 7,001 chars with no
  `</html>` in either run — a page that never closes is not a page.
- ceiling: the dataset's own builds are 4,998–5,131 chars (2,201 tokens end to
  end, inside a 2,560 window). A 5,500-char ceiling is the same budget the
  fine-tune was trained to; a longer page passes only because the harness is
  more generous, which is not the thing being measured.

Usage:
    python3 scripts/accept_website_arm.py <file.html> [<file.html> ...]
        [--min-markers N] [--ceiling N] [--json]

Exit 0 only when every file passes all three gates.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_checker_spec = importlib.util.spec_from_file_location(
    "check_site_markers", _HERE / "check_site_markers.py")
_checker = importlib.util.module_from_spec(_checker_spec)
_checker_spec.loader.exec_module(_checker)

MIN_MARKERS_DEFAULT = 14
CEILING_CHARS_DEFAULT = 5500


def verdict(html: str, min_markers: int = MIN_MARKERS_DEFAULT,
            ceiling: int = CEILING_CHARS_DEFAULT) -> dict:
    """Grade one page. Returns the marker score plus the pass/fail reasons."""
    res = _checker.score(html)
    reasons: list[str] = []
    if res["score"] < min_markers:
        reasons.append(f"markers {res['score']}/16 < {min_markers}")
    if not res["closed"]:
        reasons.append("no closing </html>")
    if res["chars"] > ceiling:
        reasons.append(f"chars {res['chars']} > {ceiling}")
    return {
        "score": res["score"],
        "out_of": len(_checker.MARKERS),
        "closed": res["closed"],
        "chars": res["chars"],
        "missing": [k for k, v in res["hits"].items() if not v],
        "ok": not reasons,
        "reasons": reasons,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+", help="generated .html files to grade")
    ap.add_argument("--min-markers", type=int, default=MIN_MARKERS_DEFAULT)
    ap.add_argument("--ceiling", type=int, default=CEILING_CHARS_DEFAULT,
                    help="max chars; the dataset's own pages are ~5,100")
    ap.add_argument("--json", action="store_true", help="machine-readable result")
    args = ap.parse_args(argv if argv is not None else sys.argv[1:])

    out = []
    failed = 0
    for raw in args.files:
        p = Path(raw)
        if not p.is_file():
            print(f"{raw}: no such file", file=sys.stderr)
            return 2
        v = verdict(p.read_text(encoding="utf-8", errors="ignore"),
                    min_markers=args.min_markers, ceiling=args.ceiling)
        v["file"] = p.name
        out.append(v)
        if not v["ok"]:
            failed += 1
        if not args.json:
            print(f"{p.name}: {v['score']}/{v['out_of']}  closed={v['closed']}  "
                  f"chars={v['chars']}  {'PASS' if v['ok'] else 'FAIL'}")
            if v["missing"]:
                print("  missing:", ", ".join(v["missing"]))
            for r in v["reasons"]:
                print("  reason:", r)
    if args.json:
        print(json.dumps(out, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
