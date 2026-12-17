#!/usr/bin/env python3
"""Check every evidence span in the provenance ledger against its cited message.

`--check-ledger` proves the cited ids still exist. This proves the text beside
them is really in the record: each backticked span in a row's Raw tool output
column must be a verbatim substring of a carrier named in that row's Message
cell, resolved through `verify_source` (tier 2, with the read/write guards).

One rule the ledger's column layout needs and the grammar does not carry: when a
row names more than one carrier (`2118#output, 2116#output`), a span belongs to
exactly one of them. Zero matches is a missing capture; two matches is an
ambiguous citation. Both fail, because "it is in one of these two" is not a
provenance claim.

Standard library only; opens the database read-only. Exit 0 only when every span
resolved to a single carrier.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract_benchmarks as eb  # noqa: E402

_CELL_ID = re.compile(r"^(?:([A-Za-z0-9][A-Za-z0-9._-]*):)?(\d+)(?:#(output|call))?$")
_SPAN = re.compile(r"`([^`]+)`")


def carriers(cell: str) -> list[tuple[str | None, int, str]]:
    """`2118#output, 4hedron-scary:80665` -> [(None, 2118, 'output'), ('4hedron-scary', 80665, 'output')].

    The leading element is the profile that holds the capture, or None for the
    database passed to --db. Without it the recapture rows were silently skipped
    by rows() — a table nobody checks is worse than no table.
    """
    out: list[tuple[str | None, int, str]] = []
    for part in cell.split(","):
        m = _CELL_ID.match(part.strip())
        if m:
            out.append((m.group(1), int(m.group(2)), m.group(3) or "output"))
    return out


def _cells(line: str) -> list[str]:
    """Split a markdown row on unescaped `|`, leaving pipes inside backticks alone.

    Counting pipes instead (`line.count("|") != 4`) dropped the throughput rows:
    their evidence quotes `[prompt 128 tokens, 14489.95 tok/s | generated 64
    tokens, 199.91 tok/s]` inside one backticked span, so the row has 5 or 7
    pipes and the two most-cited rows in the table were skipped before anything
    was checked (11 of 41 spans). `\\|` is an escaped pipe and becomes a literal
    `|` in the cell, which is how the three-arm row writes its brackets.
    """
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    cells, cur, in_code, i = [], [], False, 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body) and body[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            cur.append(ch)
            i += 1
            continue
        if ch == "|" and not in_code:
            cells.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    cells.append("".join(cur).strip())
    return cells


def rows(ledger_text: str):
    """Yield the evidence rows: a Message cell with ids and a Raw tool output cell.

    Row shape is decided by the cells, not by a pipe count: three cells, the
    second parsing as carriers and the third containing spans.
    """
    for line in ledger_text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) != 3:
            continue
        ids = carriers(cells[1])
        spans = _SPAN.findall(cells[2])
        if ids and spans:
            yield {"published": cells[0], "cell": cells[1], "carriers": ids, "spans": spans}


def _resolve(profile: str | None, db: Path) -> Path | None:
    """The state.db a carrier lives in, or None when the profile is absent here."""
    if profile is None:
        return Path(db)
    return eb.profile_db(profile, Path(db))


def sweep(ledger: Path, db: Path) -> list[tuple[dict, str, str, list[tuple]]]:
    results = []
    for row in rows(Path(ledger).read_text(encoding="utf-8")):
        for span in row["spans"]:
            hits = []
            for profile, msg_id, carrier in row["carriers"]:
                target = _resolve(profile, db)
                if target is None:
                    continue
                if eb.verify_source(span, msg_id, target, carrier=carrier)[0]:
                    hits.append((profile, msg_id, carrier))
            status = "unique" if len(hits) == 1 else ("ambiguous" if len(hits) > 1 else "unmatched")
            results.append((row, span, status, hits))
    return results


def _label(profile: str | None, msg_id: int, carrier: str) -> str:
    return f"{profile + ':' if profile else ''}{msg_id}#{carrier}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ledger", default=str(eb.LEDGER_PATH))
    ap.add_argument("--db", required=True, help="Hermes state.db that captured the runs")
    args = ap.parse_args(argv)

    ledger, db = Path(args.ledger), Path(args.db)
    if not ledger.is_file():
        print(f"no ledger at {ledger}", file=sys.stderr)
        return 2
    if not db.is_file():
        print(f"no database at {db}", file=sys.stderr)
        return 2

    results = sweep(ledger, db)
    if not results:
        print(f"{ledger} has no evidence rows to check", file=sys.stderr)
        return 1

    bad = 0
    for row, span, status, hits in results:
        where = ",".join(_label(p, i, c) for p, i, c in (hits or row["carriers"]))
        if status == "unique":
            print(f"PASS  {where:<24} {span[:64]!r}")
        else:
            bad += 1
            absent = sorted({p for p, _, _ in row["carriers"]
                             if p is not None and _resolve(p, db) is None})
            note = f"  [no state.db for profile {', '.join(absent)}]" if absent else ""
            print(f"FAIL  {status:<9} {where:<24} {span[:64]!r}{note}", file=sys.stderr)

    print(f"{ledger.name}: {len(results)} spans — {len(results) - bad} unique, {bad} failed")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
