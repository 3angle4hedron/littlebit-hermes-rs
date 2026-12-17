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

_CELL_ID = re.compile(r"^(\d+)(?:#(output|call))?$")
_SPAN = re.compile(r"`([^`]+)`")


def carriers(cell: str) -> list[tuple[int, str]]:
    """`2118#output, 2116#output` -> [(2118, 'output'), (2116, 'output')]."""
    out: list[tuple[int, str]] = []
    for part in cell.split(","):
        m = _CELL_ID.match(part.strip())
        if m:
            out.append((int(m.group(1)), m.group(2) or "output"))
    return out


def rows(ledger_text: str):
    """Yield the evidence rows: a Message cell with ids and a Raw tool output cell."""
    for line in ledger_text.splitlines():
        if not line.startswith("| ") or line.count("|") != 4:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        ids = carriers(cells[1])
        spans = _SPAN.findall(cells[2])
        if ids and spans:
            yield {"published": cells[0], "cell": cells[1], "carriers": ids, "spans": spans}


def sweep(ledger: Path, db: Path) -> list[tuple[dict, str, str, list[tuple[int, str]]]]:
    results = []
    for row in rows(Path(ledger).read_text(encoding="utf-8")):
        for span in row["spans"]:
            hits = [
                (msg_id, carrier)
                for msg_id, carrier in row["carriers"]
                if eb.verify_source(span, msg_id, Path(db), carrier=carrier)[0]
            ]
            status = "unique" if len(hits) == 1 else ("ambiguous" if len(hits) > 1 else "unmatched")
            results.append((row, span, status, hits))
    return results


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
        where = ",".join(f"{i}#{c}" for i, c in (hits or row["carriers"]))
        if status == "unique":
            print(f"PASS  {where:<24} {span[:64]!r}")
        else:
            bad += 1
            print(f"FAIL  {status:<9} {where:<24} {span[:64]!r}", file=sys.stderr)

    print(f"{ledger.name}: {len(results)} spans — {len(results) - bad} unique, {bad} failed")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
