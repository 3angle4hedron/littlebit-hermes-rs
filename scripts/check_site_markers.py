#!/usr/bin/env python3
"""Score a generated site against the 16-point website-builder acceptance contract.

Usage: python3 scripts/check_site_markers.py <file.html> [<file.html> ...]
Exit 0 only when every listed file hits all 16 markers.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

MARKERS: list[tuple[str, str]] = [
    ("doctype", r"<!doctype html>"),
    ("lang", r"<html[^>]*\blang=['\"]en['\"]"),
    ("viewport", r"name=['\"]viewport['\"]"),
    ("title", r"<title>[^<]+</title>"),
    ("meta_description", r"name=['\"]description['\"][^>]*content=['\"][^'\"]+['\"]"),
    ("skip_link", r"class=['\"]skip['\"][^>]*href=['\"]#main['\"]"),
    ("nav_label", r"<nav[^>]*aria-label="),
    ("main_landmark", r"<main[^>]*id=['\"]main['\"]"),
    ("labelled_sections", r"aria-labelledby=['\"][a-z-]+['\"]"),
    ("token_block", r":root\{[^}]*--[a-z]+:#"),
    ("font_face", r"@font-face\{[^}]*font-display:\s*swap"),
    ("font_display_swap", r"font-display:\s*swap"),
    ("media_query", r"@media\("),
    ("reduced_motion", r"prefers-reduced-motion:\s*reduce"),
    ("dynamic_year", r"data-year"),
    ("inline_svg", r"<svg[^>]*>"),
]


def score(html: str) -> dict:
    hits = {name: bool(re.search(pat, html, re.I)) for name, pat in MARKERS}
    closed = html.rstrip().lower().endswith("</html>")
    return {"hits": hits, "score": sum(hits.values()), "closed": closed, "chars": len(html)}


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    worst = 16
    for raw in argv:
        p = Path(raw)
        res = score(p.read_text(encoding="utf-8", errors="ignore"))
        missing = [k for k, v in res["hits"].items() if not v]
        worst = min(worst, res["score"])
        print(f"{p.name}: {res['score']}/16  closed={res['closed']}  chars={res['chars']}")
        if missing:
            print("  missing:", ", ".join(missing))
    return 0 if worst == 16 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
