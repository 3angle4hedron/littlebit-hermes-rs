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
resolved to a single carrier. Without a database it prints a loud SKIPPED
message with the number of spans it could not check and exits 0, the same way
``--check-ledger`` does.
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


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")

# A published figure may carry a unit (`6.11 GiB`, `42.2 s`) and may sit outside
# backticks. Three things are not figures and are skipped:
#   - a number that names something: `35B`, `Qwen4`, `2048×2048`
#   - an argument to a flag: `-ngl 99`, `-t 10`, `--steps 32` (a launch parameter,
#     not a measurement; the span that proves the launch is the call itself)
#   - a count of captures: `7 runs`, `9 samples` (a count of the set, which lives
#     in no message)
_PUB_NUM = re.compile(r"(?<![A-Za-z0-9_.])(\d[\d,]*(?:\.\d+)?)(?![A-Za-z0-9_.×])")
_FLAG_BEFORE = re.compile(r"(?:^|[\s`(])-[A-Za-z][A-Za-z-]*\s+$")
_COUNT_AFTER = re.compile(r"^\s*(?:runs?|samples?|prompts?|shards?|threads?|seeds?|repeats?)\b")


def _published_numbers(text: str) -> list[str]:
    out = []
    for m in _PUB_NUM.finditer(text):
        start, end = m.start(1), m.end(1)
        if start and text[start - 1] == "×":
            continue
        if _FLAG_BEFORE.search(text[:start]):
            continue
        if _COUNT_AFTER.match(text[end:end + 16]):
            continue
        out.append(m.group(1))
    return out


def _numbers(text: str) -> list[float]:
    return [float(x.replace(",", "")) for x in _NUM.findall(text)]


def _derivable(published: str, evidence: list[float]) -> bool:
    """Can `published` be read off one of the row's evidence numbers?

    Three readings allowed: the number as printed, rounded to the published
    precision; the same divided by 1024; the same multiplied by 1024 (the MiB →
    GiB conversion the withdrawal note documents). Nothing else — a ratio that
    crosses two rows is not a same-row derivation and must be said in the
    Rounding cell when that exists.
    """
    dec = len(published.split(".")[1]) if "." in published else 0
    want = float(published.replace(",", ""))
    tol = 0.5 * 10 ** (-dec) + 1e-9
    return any(
        abs(round(candidate, dec) - want) < tol
        for e in evidence
        for candidate in (e, e / 1024, e * 1024)
    )


def unsupported_published(ledger_text: str) -> list[tuple[str, str, list[str]]]:
    """Published numeric figures in column 1 that no evidence in column 3 supports.

    The sweep alone proves the evidence exists somewhere in the cited message,
    not that the figure beside it came from it: swapping the leading cells of the
    LB1 and LB3 rows left 49 spans verifying and nothing comparing column 1 to
    column 3. This compares them by value — a published figure must be a rounding
    (or a ÷1024 conversion) of a number in one of that row's own spans.
    """
    misses = []
    for row in rows(ledger_text):
        evidence = [v for span in row["spans"] for v in _numbers(span)]
        published = _published_numbers(row["published"])
        bad = [p for p in published if not _derivable(p, evidence)]
        if bad:
            misses.append((row["published"], row["cell"], bad))
    return misses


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
    ap.add_argument("--db", default=None,
                    help="Hermes state.db that captured the runs "
                         "(default: $HERMES_STATE_DB, then the single profile under ~/.hermes)")
    args = ap.parse_args(argv)

    ledger = Path(args.ledger)
    if not ledger.is_file():
        print(f"no ledger at {ledger}", file=sys.stderr)
        return 2

    ledger_text = ledger.read_text(encoding="utf-8")
    ledger_rows = list(rows(ledger_text))
    if not ledger_rows:
        print(f"{ledger} has no evidence rows to check", file=sys.stderr)
        return 1

    db, why = eb.resolve_db(args.db)
    if db is None or not db.is_file():
        detail = f" ({why})" if why else ""
        where = str(db) if db is not None else "no database selected"
        spans_total = sum(len(row["spans"]) for row in ledger_rows)
        print(f"SKIPPED — {where}{detail}, so these {spans_total} spans in "
              f"{len(ledger_rows)} rows were NOT re-checked.\n"
              f"           Run this again next to the Hermes profile that captured the runs:\n"
              f"           python3 scripts/bench/ledger_spans.py --db <profile>/state.db",
              file=sys.stderr)
        return 0

    results = sweep(ledger, db)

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
    misses = unsupported_published(ledger.read_text(encoding="utf-8"))
    for published, cell, values in misses:
        print(f"WARN  published   {cell:<24} {values} not a rounding of any span in the row",
              file=sys.stderr)
    if misses:
        print(f"{ledger.name}: {len(misses)} rows publish a figure no span in the row "
              f"derives — a label or a missing span, and only a human can tell which",
              file=sys.stderr)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
