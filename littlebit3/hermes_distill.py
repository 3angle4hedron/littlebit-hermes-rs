#!/usr/bin/env python3
"""LittleBit-3 Hermes-Trace Calibration Exporter & Single-GPU Sink-Aware QAT Distiller.

Bridges Hermes Agent's own session history (read-only snapshot of $HERMES_HOME/state.db,
with automatic secret scrubbing) directly into LittleBit-3 AW-ITQ calibration and single-GPU
(8GB RTX 3060 Ti) attention-sink-aware knowledge distillation.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

_SECRET_PATTERNS = [
    re.compile(r"(sk-[A-Za-z0-9_\-]{16,})"),
    re.compile(r"(ghp_[A-Za-z0-9]{20,})"),
    re.compile(r"(hf_[A-Za-z0-9]{20,})"),
    re.compile(r"(AIza[0-9A-Za-z\-_]{25,})"),
    re.compile(r"((?:API_KEY|TOKEN|SECRET|PASSWORD)\s*[=:]\s*['\"]?[^\s'\"]{8,}['\"]?)", re.IGNORECASE),
]


def scrub_secrets(text: str) -> str:
    out = text
    for rx in _SECRET_PATTERNS:
        out = rx.sub("[REDACTED]", out)
    return out


def export_hermes_calibration_traces(
    out_jsonl: Path,
    *,
    hermes_home: Path | None = None,
    max_samples: int = 256,
    min_chars: int = 60,
) -> dict[str, Any]:
    """Read recent user+assistant+tool turns from $HERMES_HOME/state.db (read-only!) and scrub secrets."""
    home = hermes_home or Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
    db_path = home / "state.db"
    if not db_path.is_file():
        return {"ok": False, "error": f"Hermes state.db not found at {db_path}"}

    uri = f"file:{db_path}?mode=ro"
    samples: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        cur = conn.cursor()
        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "messages" not in tables:
            conn.close()
            return {"ok": False, "error": "messages table not found in state.db"}
        cols = [r[1] for r in cur.execute("PRAGMA table_info(messages)").fetchall()]
        content_col = "content" if "content" in cols else cols[-1]
        role_col = "role" if "role" in cols else None
        q = (
            f"SELECT {role_col or '''assistant'''}, {content_col} FROM messages "
            f"WHERE {content_col} IS NOT NULL AND length({content_col}) >= ? "
            f"ORDER BY rowid DESC LIMIT ?"
        )
        rows = cur.execute(q, (min_chars, max_samples * 2)).fetchall()
        conn.close()
    except Exception as e:
        return {"ok": False, "error": f"Failed reading {db_path}: {e}"}

    for role, content in rows:
        if not isinstance(content, str):
            continue
        clean = scrub_secrets(content.strip())
        if len(clean) < min_chars:
            continue
        samples.append({"role": str(role), "text": clean[:2048]})
        if len(samples) >= max_samples:
            break

    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with open(out_jsonl, "w", encoding="utf-8") as fh:
        for s in samples:
            fh.write(json.dumps(s) + "\n")

    return {"ok": True, "db_path": str(db_path), "exported_samples": len(samples), "out_jsonl": str(out_jsonl)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Export scrubbed Hermes traces for LittleBit-3 calibration")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--hermes-home", type=Path, default=None)
    ap.add_argument("--max-samples", type=int, default=256)
    args = ap.parse_args()
    print(json.dumps(export_hermes_calibration_traces(args.out, hermes_home=args.hermes_home, max_samples=args.max_samples), indent=2))
