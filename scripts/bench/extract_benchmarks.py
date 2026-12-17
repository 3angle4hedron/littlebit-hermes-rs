#!/usr/bin/env python3
"""Extract every throughput and perplexity measurement from Hermes session logs.

Published benchmark numbers must be traceable to raw tool output. This script
reads a Hermes `state.db`, finds the measurements inside recorded terminal and
tool messages, and prints each one with its provenance: session, message id,
timestamp and the exact line it came from.

It also judges the completion that preceded each throughput figure, because a
model stuck in a repetition loop generates the same token forever and posts an
artificially high tok/s. A 0.6B model emitting "Google Google Google ..." at
279 tok/s is not faster than one writing sentences at 248 — it is broken.
Samples whose output is a loop are marked DEGENERATE and must not be published.

Usage
    python3 scripts/bench/extract_benchmarks.py
    python3 scripts/bench/extract_benchmarks.py --db ~/.hermes/profiles/<profile>/state.db
    python3 scripts/bench/extract_benchmarks.py --json out.json --md
    python3 scripts/bench/extract_benchmarks.py --only-ok

Exit codes: 0 measurements found, 1 none found, 2 usage/IO error.

Stdlib only, read-only: the database is opened with `mode=ro` so a live Hermes
process is never disturbed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

def _profiles_dir() -> Path:
    """Directory holding per-profile state.db files.

    $HERMES_HOME can name either the Hermes root or a single profile directory —
    this shell's points at profiles/eni — so take the candidate that actually
    contains `profiles/` instead of joining blindly and looking in `eni/profiles`.
    """
    bases = [Path(os.environ["HERMES_HOME"])] if os.environ.get("HERMES_HOME") else []
    for base in bases:
        cand = base / "profiles"
        if cand.is_dir():
            return cand
        # HERMES_HOME may name one profile directory itself; its parent is then
        # the profiles collection. Falling through to ~/.hermes in that case
        # would silently read a different tree than the one the shell points at.
        if base.name == "profiles" and base.is_dir():
            return base
        if base.parent.name == "profiles" and base.parent.is_dir():
            return base.parent
        # HERMES_HOME names a tree that simply has no profiles/ (a fresh root, a
        # renamed home, a fixture): report that tree's profiles path and let the
        # caller say "no state.db" there. Returning ~/.hermes below would check a
        # different tree than the one the shell asked for.
        return cand
    return Path.home() / ".hermes" / "profiles"


def resolve_db(explicit: str | None = None) -> tuple[Path | None, str]:
    """Pick a state.db, and say how it was picked.

    Order: --db, then $HERMES_STATE_DB, then the single profile if the machine
    has exactly one. With several profiles there is no safe default — this box
    has six and the benchmark captures live in one of them — so it refuses and
    lists what it found rather than silently opening the wrong database. Never
    names a profile that belongs to somebody else's machine.
    """
    if explicit:
        return Path(explicit).expanduser(), "--db"
    env = os.environ.get("HERMES_STATE_DB")
    if env:
        return Path(env).expanduser(), "HERMES_STATE_DB"
    found = sorted(p / "state.db" for p in _profiles_dir().glob("*") if (p / "state.db").is_file())
    if len(found) == 1:
        return found[0], f"the only profile under {_profiles_dir()}"
    if not found:
        return None, (f"no state.db under {_profiles_dir()} — pass --db <profile>/state.db "
                      f"or set HERMES_STATE_DB")
    names = ", ".join(p.parent.name for p in found)
    return None, (f"{len(found)} profiles under {_profiles_dir()} ({names}) — there is no safe "
                  f"default; pass --db <profile>/state.db or set HERMES_STATE_DB")

# [prompt 128 tokens, 14489.95 tok/s | generated 64 tokens, 199.91 tok/s]
THROUGHPUT = re.compile(
    r"\[\s*prompt\s+(\d+)\s+tokens?,\s*([\d,.]+)\s+tok/s\s*\|\s*"
    r"generated\s+(\d+)\s+tokens?,\s*([\d,.]+)\s+tok/s\s*\]",
    re.IGNORECASE,
)

# llama-server's OpenAI-compatible reply carries the same pair as a JSON object
# instead of the bracket line (msg 2118, Qwen4-35B-A3B):
#   "timings":{"prompt_n":45,"prompt_ms":26336.053,"prompt_per_second":1.7087,
#              "predicted_n":64,"predicted_ms":17019.285,"predicted_per_second":3.7017}
TIMINGS = re.compile(r'"timings"\s*:\s*\{([^{}]*)\}')
TIMING_FIELD = re.compile(
    r'"(prompt_n|predicted_n|prompt_per_second|predicted_per_second)"\s*:\s*([\d.]+)'
)
JSON_MODEL = re.compile(r'"model"\s*:\s*"([^"]+)"')

# start_ppl=1778763.37 -> end_ppl=44.88 | hid_mse: 1.6199 -> 0.4088 | elapsed=96.72s | vram=2911.7 MiB
# Timing fields are searched across the whole line rather than chained straight
# after end_ppl: a run that reports hid_mse puts it in between, which silently
# dropped elapsed/vram.
PPL = re.compile(
    r"start_ppl[=:]\s*([\d,.]+)\s*->\s*end_ppl[=:]\s*([\d,.]+)[^\n]*",
    re.IGNORECASE,
)
PPL_ELAPSED = re.compile(r"elapsed[=:]\s*([\d.]+)s", re.IGNORECASE)
PPL_VRAM = re.compile(r"vram[=:]\s*([\d.]+)\s*MiB", re.IGNORECASE)

# The LB trainer prints a three-line block instead of one line:
#   start: loss=57.3806 ce_ppl=485165195.41 hid_mse=4.1369
#   end  : loss=14.5842 ce_ppl=2046.52 hid_mse=0.6475 (drop 74.58%)
#   vram : 3680.9 MiB | elapsed: 42.2s | tok/s: 247.3
PPL_CE = re.compile(
    r"start\s*:\s*loss=[\d.]+\s+ce_ppl=([\d.,]+)[^\n]*\n"
    r"\s*end\s*:\s*loss=[\d.]+\s+ce_ppl=([\d.,]+)[^\n]*\n"
    r"[^\n]*?vram\s*:\s*([\d.]+)\s*MiB\s*\|\s*elapsed:\s*([\d.]+)s",
    re.IGNORECASE,
)

# salient_out_err=0.24836  salient_cos=0.97957
SALIENT = re.compile(r"salient_out_err[=:]\s*([\d.]+).*?salient_cos[=:]\s*([\d.]+)", re.IGNORECASE)

# The model banner llama.cpp prints right after a run: "qwen3 0.6B Q4_K - Medium, 10 threads"
BANNER = re.compile(r"^([A-Za-z][\w.\- ]{2,40}),?\s+(\d+)\s+threads\s*$", re.MULTILINE)

# A record may be published only when the model spoke, or when it is a
# bench-timing row (128/64 bracket followed directly by a model banner) whose
# missing completion is the harness's design.
PUBLISHABLE_STATUSES = frozenset({"ok", "bench"})

# This script's own report, quoted back into a database. An analyst session that
# pastes an extraction result into a db is a notebook, not a capture: harvesting
# it makes the corpus grow every time the tool runs and closes the provenance
# chain on itself. Every marker below is a shape llama-server never prints.
REPORT_ECHO = re.compile(
    r"^\s*msg\s+\d+\s+\S+\s+\d+tok\b"                     # a copied report row
    r"|^\d+\s+throughput measurements in the"             # a copied implementation of this tool
    r"|^\d+\s+publishable,"                               # a copied summary line
    r"|^===.*(?:rows containing|@\s*[\d.]+)\s*==="        # a search dump over a db
    r"|^MSG\s+\d+\s+session="                             # a message dump header
    r'|\{"output":\s*"'                                   # another tool record quoted verbatim
    r"|^\s*(?:\d+:)?\s*\[(?:ok|DEGENERATE|no-output|bench)\]\s+msg\s+\d+"  # an annotated row, numbered or not
    r"|^#{5,}"                                            # a printed dump divider
    r"|\bmsg\s*\d{2,}\b"                                  # any reference to a message id: llama-server never prints one
    r"|^=== MSG \d+ \(len=\d+\) ==="                      # an inspection dump header
    r"|^\-\-\- a/"                                        # a unified diff of the document
    r'|\{\s*"success":\s*true,\s*"diff":',                # a patch tool result
    re.MULTILINE,
)


def _status(echo: bool, normal: str) -> str:
    """Status for a row, downgraded when its whole source message is our own output."""
    return "self-report" if echo else normal


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _unwrap(text: str) -> str:
    """Get the raw output string out of the JSON envelope Hermes stores.

    Tool messages are recorded as `{"output": "...", "exit_code": 0}` with the
    real text JSON-escaped inside. Parsing the envelope recovers newlines and
    backslashes exactly, which matters: a run of `\\\\` is a repetition loop and
    must stay visible to the detector. Falls back to manual unescaping when the
    message is not JSON.
    """
    stripped = text.lstrip()
    if stripped.startswith("{") and '"output"' in stripped[:200]:
        try:
            data = json.loads(stripped)
            if isinstance(data, dict):
                for key in ("output", "content", "stdout", "stderr"):
                    val = data.get(key)
                    if isinstance(val, str):
                        return val
        except (json.JSONDecodeError, ValueError):
            pass
    return (text.replace("\\\\", "\\")
                .replace("\\n", "\n")
                .replace('\\"', '"'))


def is_degenerate(completion: str, min_repeat: int = 3, max_period: int = 80) -> tuple[bool, str]:
    """True when the tail of a completion is a repeating unit.

    Catches the failure mode that inflates tok/s: the model locks onto one token
    or one phrase and emits it until the token limit. The test looks for a
    periodic tail, not for repeated words in prose — ordinary text that happens
    to reuse a phrase does not survive three exact repetitions to the window end.

    Calibrated against real captures: catches "Google Google …" (period 1),
    "return return …" (period 1), a backslash run (period 1) and a repeated
    47-character sentence (period 47); passes two natural-English samples.
    """
    tail = "".join(completion.split())[-240:]
    # Whitespace-only output is a loop too: a model that emits nothing but
    # newlines has stopped producing text, and normalising it away would let the
    # sample through as clean.
    if completion and not completion.strip():
        return True, "<whitespace>"
    if len(tail) < 16:
        return False, ""
    for period in range(1, max_period + 1):
        if len(tail) < period * min_repeat:
            break
        unit = tail[-period:]
        reps, i = 0, len(tail) - period
        while i >= 0 and tail[i:i + period] == unit:
            reps += 1
            i -= period
        if reps >= min_repeat:
            return True, unit[:40]

    # Exact tiling of the whole tail, with no cap on the unit length and no
    # dependence on punctuation. A 64-token generation can emit a clause twice
    # and hit the limit; if that clause is longer than max_period and carries no
    # sentence terminator, neither the period scan above nor the sentence check
    # below sees it. Both real shapes are caught here:
    #   "<95-char clause><95-char clause>"   period 95, two repeats, no '.'
    #   "<102-char sentence>. <same>."       caught by the sentence check too
    for period in range(1, len(tail) // 2 + 1):
        reps, remainder = divmod(len(tail), period)
        if reps < 2 or remainder:
            continue
        if tail == tail[:period] * reps:
            return True, tail[:period][:40]

    # Longer loops: a repeated clause or sentence can exceed the 240-char period
    # window above (the 140-step skeleton checkpoint emits a 102-character
    # sentence twice in a row and slips past a period scan capped at 80), so
    # compare the last sentences as whole units too. Two identical sentences of
    # 20+ characters in a row do not occur in natural prose.
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", completion.strip()) if x.strip()]
    if len(sentences) >= 2:
        last = "".join(sentences[-1].split())
        run = 0
        for sentence in reversed(sentences):
            if "".join(sentence.split()) == last:
                run += 1
            else:
                break
        if run >= 2 and len(last) >= 20:
            return True, last[:40]

    # whitespace-separated tokens repeating ("Google Google Google")
    words = completion.split()[-60:]
    if len(words) >= min_repeat:
        last = words[-1]
        run = 0
        for w in reversed(words):
            if w == last:
                run += 1
            else:
                break
        if run >= min_repeat:
            return True, last[:40]
    return False, ""


def _completion_before(flat: str, pos: int, _window: int = 0) -> str:
    """Generated text printed on the same line before the `[prompt …]` bracket.

    Scoping to the line is deliberate. llama.cpp prints a completion immediately
    before its own bracket, so a same-line prefix belongs to that measurement.
    Text from earlier lines belongs to an earlier run — widening the window
    would attribute one bad sample's repetition loop to the next good sample.
    A bench line that opens with the bracket has no captured output, which is
    reported as `no-output` rather than borrowed from a neighbour.
    """
    line_start = flat.rfind("\n", 0, pos) + 1
    prefix = flat[line_start:pos]
    # drop a leading prompt echo / label such as "=== SECTION === "
    bracket = prefix.rfind("]")
    if bracket != -1:
        prefix = prefix[bracket + 1:]
    prefix = prefix.strip()
    if prefix and not _is_section_header(prefix):
        return prefix
    # A loop can also print on the line directly above the bracket (a run of
    # backslashes is emitted as its own line). Only that one line is consulted,
    # so an earlier section cannot contaminate this sample.
    prev = flat[:line_start].rstrip("\n")
    if prev:
        prev_line = prev[prev.rfind("\n") + 1:].strip()
        if (prev_line and len(prev_line) < 200
                and not _is_section_header(prev_line)
                and is_degenerate(prev_line)[0]):
            return prev_line
    return ""


def _is_section_header(line: str) -> bool:
    """Our own `=== LABEL ===` markers are decoration, not model output.

    They are periodic (`=` repeated at both ends) so the repetition test would
    otherwise classify every benchmark section title as a degenerate completion.
    """
    return line.lstrip().startswith("=")


# Which file a measurement actually ran on. The description line llama.cpp prints
# ("qwen3 0.6B Q4_K - Medium, 10 threads") is identical across different exports,
# so it is display text only; identity has to come from a line that names a path.
QUANTIZE = re.compile(r"quantizing '([^']*)' to '([^']*)'")
LOADED = re.compile(r"loaded meta data[^\n]*\bfrom\s+(\S+\.gguf)")
PUSHED = re.compile(r"^(\S+\.gguf):\s*1 file pushed[^\n]*\((\d+) bytes", re.MULTILINE)
# The hub's `=== HEALTH & VRAM ===` probe answers with an unlabelled triple:
#     6254 MiB, 1581 MiB, 8192 MiB
# Used, an unlabelled middle reading, total. Only the first and last are quoted.
HEALTH_VRAM = re.compile(r"^(\d[\d,]*)\s*MiB,\s*(\d[\d,]*)\s*MiB,\s*(\d[\d,]*)\s*MiB\s*$", re.MULTILINE)
# `llama-server -m models/…/x.gguf …` in the command that started the run. Weaker
# than the loader line (it is the launch, not the load), but it is what an A/B
# harness leaves behind, and it beats inferring a filename from a table.
LAUNCH = re.compile(r"(?:^|\s)-m\s+(\S+\.gguf)(?=\s|$)")


def _artifact_before(text: str, pos: int) -> tuple[str | None, str | None]:
    """The model file behind the measurement at ``pos``, and how it was identified.

    Order matters and each step exists because a real record needed it:

    - ``quantizing '<src>' to '<dst>'`` — the bench runs the quantize *output*, so
      the ``to`` target is the answer. The ``loaded … from`` line in the same
      message names the f16 *source*, which is the wrong file (msg 2088).
    - ``<path>: 1 file pushed … (N bytes)`` — a device deploy names no path in the
      push banner, only a basename; this line has the path (msg 1687).
    - ``loaded meta data … from <path>`` — a plain local run, last resort.
    - nothing: return ``(None, None)``. An artifact must never be inferred from a
      filename in a table or from the description line (msg 1633 names no file).
    """
    head = text[:pos]
    found = list(QUANTIZE.finditer(head))
    if found:
        return found[-1].group(2), "quantize"
    found = list(PUSHED.finditer(head))
    if found:
        return found[-1].group(1), "push"
    found = list(LOADED.finditer(head))
    if found:
        return found[-1].group(1), "loader"
    found = list(LAUNCH.finditer(head))
    if found:
        return found[-1].group(1), "launch"
    return None, None


# A/B harness runs put the launch in the *assistant* message that issued the tool
# call, not in the tool output: three legs under `echo "=== LABEL ==="` markers,
# each with its own `.gguf` path and `-ngl` flag, and the matching measurement
# under the same `=== LABEL ===` header in the output (msg 2228 -> 2230). Without
# pairing the two, a multi-arm record looks unattributable even though both the
# command and the measurement sit in the same session, one message apart.
ECHO_HEADER = re.compile(r'echo\s+"?===\s*(.+?)\s*==="?')
OUT_HEADER = re.compile(r"^===\s*(.+?)\s*===\s*$", re.MULTILINE)
NGL_FLAG = re.compile(r"(?:^|\s)-ngl\s+(\d+)")
GGUF_ARG = re.compile(r"([^\s\"']+\.gguf)")


def _norm_label(label: str) -> str:
    return " ".join(label.split()).lower()


def _command_by_call_id(con: sqlite3.Connection, session_prefix: str | None = None) -> dict[str, str]:
    """Map each assistant tool_call id to the shell command that issued it."""
    cols = {row[1] for row in con.execute("PRAGMA table_info(messages)")}
    if "tool_call_id" not in cols:
        return {}
    out: dict[str, str] = {}
    q = "SELECT session_id, tool_calls FROM messages WHERE role='assistant' AND tool_calls IS NOT NULL"
    for r in con.execute(q):
        if session_prefix and not (r["session_id"] or "").startswith(session_prefix):
            continue
        try:
            calls = json.loads(r["tool_calls"] or "[]")
        except (TypeError, ValueError):
            continue
        for c in calls or []:
            call_id = c.get("call_id") or c.get("id")
            fn = c.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except (TypeError, ValueError):
                continue
            cmd = args.get("command")
            if call_id and isinstance(cmd, str) and cmd:
                out[call_id] = cmd
    return out


def _command_legs(command: str) -> dict[str, tuple[str | None, int | None]]:
    """Split a multi-leg shell command by its `=== LABEL ===` echoes.

    Returns ``{normalised label: (gguf path, -ngl value)}``. A leg that names no
    ``-ngl`` gets ``None`` rather than a guessed 0: absent is not zero.
    """
    marks = list(ECHO_HEADER.finditer(command))
    legs: dict[str, tuple[str | None, int | None]] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(command)
        seg = command[m.end():end]
        path = GGUF_ARG.search(seg)
        ngl = NGL_FLAG.search(seg)
        legs[_norm_label(m.group(1))] = (
            path.group(1) if path else None,
            int(ngl.group(1)) if ngl else None,
        )
    return legs


def _leg_at(flat: str, pos: int, legs: dict[str, tuple[str | None, int | None]]
            ) -> tuple[str | None, int | None]:
    """The command leg whose output section contains ``pos``."""
    if not legs:
        return None, None
    label = None
    for h in OUT_HEADER.finditer(flat):
        if h.end() <= pos:
            label = _norm_label(h.group(1))
        else:
            break
    if label is None:
        return None, None
    return legs.get(label, (None, None))


def _bench_shape(flat: str, bracket_end: int, prompt_tokens: int, generated_tokens: int,
                 completion: str) -> bool:
    """True when a row is a bench-timing run, decided by shape rather than by a word.

    Every bench row in the corpus is the same four-line block:

        === … any header, any wording … ===
        [prompt 128 tokens, 14427.07 tok/s | generated 64 tokens, 199.62 tok/s]
        qwen3 0.6B Q4_K - Medium, 10 threads
        === next section ===

    A 128/64 bracket followed directly by a model description line, with no
    completion text in between, is a timing run: the pair is complete on its own
    line and the completion was discarded by design. Keying off the word `BENCH`
    in the header misclassified the identical row under `=== VERIFY … ===`
    (msg 2013) as a failed capture.
    """
    if completion:
        return False
    if prompt_tokens != 128 or generated_tokens != 64:
        return False
    tail = flat[bracket_end:bracket_end + 400]
    nxt = next((line.strip() for line in tail.splitlines() if line.strip()), "")
    return bool(BANNER.fullmatch(nxt))


def _openai_json(flat: str) -> dict | None:
    """The /v1/chat/completions object when a tool printed one as its output."""
    start = flat.find("{")
    if start == -1:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(flat[start:])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _openai_completion(data: dict | None) -> str:
    """The generated text in a chat completion, so the loop filter can read it."""
    if not data:
        return ""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    msg = choices[0].get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    return content if isinstance(content, str) else ""


def extract(db: Path, session_prefix: str | None = None) -> list[dict]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return _extract_from_connection(con, session_prefix)
    finally:
        con.close()


def _extract_from_connection(con: sqlite3.Connection, session_prefix: str | None = None) -> list[dict]:
    con.row_factory = sqlite3.Row
    rows: list[dict] = []
    cols = {row[1] for row in con.execute("PRAGMA table_info(messages)")}
    has_calls = {"tool_call_id", "tool_calls"} <= cols
    commands = _command_by_call_id(con, session_prefix) if has_calls else {}
    sel = "id, session_id, role, tool_name, timestamp, content"
    if has_calls:
        sel += ", tool_call_id"
    q = f"SELECT {sel} FROM messages WHERE role='tool' ORDER BY id"
    for r in con.execute(q):
        sid = r["session_id"] or ""
        if session_prefix and not sid.startswith(session_prefix):
            continue
        flat = _unwrap(r["content"] or "")
        cmd = commands.get(r["tool_call_id"], "") if has_calls else ""
        legs = _command_legs(cmd) if cmd else {}
        timings = list(TIMINGS.finditer(flat))
        health = list(HEALTH_VRAM.finditer(flat))
        if "tok/s" not in flat and "ppl" not in flat.lower() and not timings and not health:
            continue
        # A message that quotes this script's own report is evidence of a run, not
        # the run: every record it yields is downgraded so it can never be published.
        echo = bool(REPORT_ECHO.search(flat))

        # JSON path: /v1/chat/completions returns the same two rates as fields.
        for m in timings:
            f = {k: float(v) for k, v in TIMING_FIELD.findall(m.group(1))}
            if "prompt_per_second" not in f or "predicted_per_second" not in f:
                continue
            data = _openai_json(flat)
            completion = _openai_completion(data)
            degenerate, unit = is_degenerate(completion)
            model = JSON_MODEL.search(flat)
            if completion:
                normal = "DEGENERATE" if degenerate else "ok"
            else:
                normal = "no-output"
            rows.append({
                "kind": "throughput",
                "session": sid[:26],
                "msg_id": r["id"],
                "timestamp": r["timestamp"],
                "prompt_tokens": int(f.get("prompt_n", 0)),
                "prefill_tok_s": f["prompt_per_second"],
                "generated_tokens": int(f.get("predicted_n", 0)),
                "decode_tok_s": f["predicted_per_second"],
                "banner": model.group(1) if model else "",
                "output_preview": completion[-90:],
                "status": _status(echo, normal),
                "artifact_path": None,
                "artifact_source": None,
                "repeat_unit": unit,
                "line": m.group(0)[:240],
            })

        for m in THROUGHPUT.finditer(flat):
            completion = _completion_before(flat, m.start())
            degenerate, unit = is_degenerate(completion)
            tail = flat[m.end():m.end() + 400]
            b = BANNER.search(tail)
            artifact_path, artifact_source = _artifact_before(flat, m.start())
            leg_path, ngl = _leg_at(flat, m.start(), legs)
            if artifact_path is None and leg_path:
                artifact_path, artifact_source = leg_path, "command"
            if echo:  # a quoted record has no artifact of its own to claim
                artifact_path, artifact_source, ngl = None, None, None
            if completion:
                normal = "DEGENERATE" if degenerate else "ok"
            else:
                normal = ("bench" if _bench_shape(flat, m.end(), int(m.group(1)), int(m.group(3)),
                                                  completion) else "no-output")
            rows.append({
                "kind": "throughput",
                "session": sid[:26],
                "msg_id": r["id"],
                "timestamp": r["timestamp"],
                "prompt_tokens": int(m.group(1)),
                "prefill_tok_s": _num(m.group(2)),
                "generated_tokens": int(m.group(3)),
                "decode_tok_s": _num(m.group(4)),
                "banner": (b.group(1).strip() + f", {b.group(2)} threads") if b else "",
                "output_preview": completion[-90:],
                "status": _status(echo, normal),
                "artifact_path": artifact_path,
                "artifact_source": artifact_source,
                "ngl": ngl,
                "repeat_unit": unit,
                "line": flat[m.start():m.end()],
            })

        for m in PPL.finditer(flat):
            line = m.group(0)
            el = PPL_ELAPSED.search(line)
            vr = PPL_VRAM.search(line)
            rows.append({
                "kind": "perplexity",
                "session": sid[:26],
                "msg_id": r["id"],
                "timestamp": r["timestamp"],
                "start_ppl": _num(m.group(1)),
                "end_ppl": _num(m.group(2)),
                "elapsed_s": float(el.group(1)) if el else None,
                "vram_mib": float(vr.group(1)) if vr else None,
                "status": _status(echo, "ok"),
                "line": line,
            })

        for m in PPL_CE.finditer(flat):
            rows.append({
                "kind": "perplexity",
                "session": sid[:26],
                "msg_id": r["id"],
                "timestamp": r["timestamp"],
                "start_ppl": _num(m.group(1)),
                "end_ppl": _num(m.group(2)),
                "elapsed_s": float(m.group(4)),
                "vram_mib": float(m.group(3)),
                "status": _status(echo, "ok"),
                "line": " ".join(m.group(0).split()),
            })

        for m in SALIENT.finditer(flat):
            rows.append({
                "kind": "salient",
                "session": sid[:26],
                "msg_id": r["id"],
                "timestamp": r["timestamp"],
                "salient_out_err": float(m.group(1)),
                "salient_cos": float(m.group(2)),
                "status": _status(echo, "ok"),
                "line": flat[m.start():m.end()],
            })

        for m in health:
            rows.append({
                "kind": "vram",
                "session": sid[:26],
                "msg_id": r["id"],
                "timestamp": r["timestamp"],
                "vram_used_mib": _num(m.group(1)),
                "vram_other_mib": _num(m.group(2)),
                "vram_total_mib": _num(m.group(3)),
                "status": _status(echo, "ok"),
                "line": m.group(0).strip(),
            })
    return rows


def publishable(rows: list[dict]) -> list[dict]:
    """The rows that may be printed as a benchmark number.

    `ok` is a capture where the completion was read and judged. `bench` is a
    128/64 timing row followed directly by a model banner: prefill and decode on
    a filler prompt, with no completion by design — the pairing is complete on
    one line, so the number is publishable, but rule 4's "read the completion"
    clause does not apply to it. Rejected: `DEGENERATE` (produced a loop),
    `no-output` (throughput with the completion never captured and no bench
    shape to explain it), `self-report` (our own report quoted back at us).
    """
    return [r for r in rows if r["status"] in PUBLISHABLE_STATUSES]


def render(rows: list[dict]) -> list[str]:
    """One line per record, labelled with the status the counter reads.

    The label used to be hardcoded `ok` for perplexity and salient rows, so a
    self-report salient row printed as ok while the tally counted it as rejected.
    Both now read ``r["status"]``; a test asserts they cannot diverge again.
    """
    out: list[str] = []
    for r in rows:
        tag = r["status"]
        if r["kind"] == "throughput":
            out.append(f"[{tag:>10}] msg {r['msg_id']:<6} {r['session']} "
                       f"{r['prefill_tok_s']:>10,.2f} prefill | {r['decode_tok_s']:>8.2f} decode tok/s")
            if r["banner"]:
                out.append(f"{'':13}model: {r['banner']}")
            if r.get("artifact_path"):
                out.append(f"{'':13}artifact: {r['artifact_path']} (via {r['artifact_source']})")
            if r.get("ngl") is not None:
                out.append(f"{'':13}flags: -ngl {r['ngl']}")
            if r["status"] == "DEGENERATE":
                out.append(f"{'':13}output: {r['output_preview']!r}")
                out.append(f"{'':13}repeat unit: {r['repeat_unit']!r} — do not publish this sample")
        elif r["kind"] == "perplexity":
            out.append(f"[{tag:>10}] msg {r['msg_id']:<6} {r['session']} "
                       f"PPL {r['start_ppl']:,.2f} -> {r['end_ppl']:,.2f}"
                       + (f" in {r['elapsed_s']}s" if r.get("elapsed_s") else ""))
        elif r["kind"] == "vram":
            out.append(f"[{tag:>10}] msg {r['msg_id']:<6} {r['session']} "
                       f"VRAM {r['vram_used_mib']:,.0f} / {r['vram_total_mib']:,.0f} MiB used "
                       f"(unlabelled middle reading {r['vram_other_mib']:,.0f} MiB)")
        else:
            out.append(f"[{tag:>10}] msg {r['msg_id']:<6} {r['session']} "
                       f"salient_out_err {r['salient_out_err']} · cos {r['salient_cos']}")
    return out


def to_markdown(rows: list[dict]) -> str:
    out = ["| kind | msg | session | measurement | output | status |", "|---|---:|---|---|---|---|"]
    for r in rows:
        if r["kind"] == "throughput":
            meas = f"{r['prefill_tok_s']:,.2f} prefill / **{r['decode_tok_s']:.2f}** decode tok/s ({r['prompt_tokens']}→{r['generated_tokens']} tok)"
            out.append(f"| throughput | {r['msg_id']} | `{r['session']}` | {meas} | {(r['banner'] or '—')}{' · `' + r['artifact_path'] + '`' if r.get('artifact_path') else ''} | {r['status']} |")
        elif r["kind"] == "perplexity":
            meas = f"PPL **{r['start_ppl']:,.2f} → {r['end_ppl']:,.2f}**" + (f" in {r['elapsed_s']}s" if r.get("elapsed_s") else "")
            out.append(f"| perplexity | {r['msg_id']} | `{r['session']}` | {meas} | — | {r['status']} |")
        elif r["kind"] == "vram":
            meas = f"VRAM **{r['vram_used_mib']:,.0f} / {r['vram_total_mib']:,.0f} MiB**"
            out.append(f"| vram | {r['msg_id']} | `{r['session']}` | {meas} | — | {r['status']} |")
        else:
            meas = f"salient_out_err **{r['salient_out_err']}** · cos {r['salient_cos']}"
            out.append(f"| salient | {r['msg_id']} | `{r['session']}` | {meas} | — | {r['status']} |")
    return "\n".join(out)


LEDGER_PATH = Path(__file__).resolve().parent / "README.md"

# The ledger cites message ids two ways: as a table column (`| 2013 |`,
# `2013#output, 2012#call`) and inside prose (`msg 1919: ...`). Both are
# citations, so both are checked. The `#carrier` suffix says which column of
# the cited record holds the evidence (`output` = tool content, `call` =
# the issuing tool_call's arguments); the id is the part before it.
#
# A citation may also name the profile that holds the capture when it is not the
# one whose state.db is being checked: `4hedron-scary:80665`. Ids are bare
# integers, so a recapture that landed in another agent's database could not be
# cited at all without this prefix. The profile is a single path segment — the
# pattern cannot contain `/`, so a citation can never point outside
# <profiles>/<profile>/state.db.
MSG_CITED = re.compile(r"\bmsg\s+(?:([A-Za-z0-9][A-Za-z0-9._-]*):)?(\d{2,})\b")
_CARRIER = r"(?:#(?:output|call))?"
_PROFILE = r"(?:[A-Za-z0-9][A-Za-z0-9._-]*:)?"
IDLIST_CELL = re.compile(
    r"^(?:msg\s+)?" + _PROFILE + r"\d[\d,]*" + _CARRIER + r"(?:\s*\([^)]*\))?"
    r"(?:\s*,\s*(?:msg\s+)?" + _PROFILE + r"\d[\d,]*" + _CARRIER + r"(?:\s*\([^)]*\))?)*$"
)
_CITE_ITEM = re.compile(r"(?:([A-Za-z0-9][A-Za-z0-9._-]*):)?(\d[\d,]*)")


def ledger_citations(text: str) -> list[tuple[str | None, int]]:
    """Every (profile, message id) the ledger cites, in first-seen order.

    ``profile`` is ``None`` for a bare id — the database the ledger is checked
    against — and the named profile when the citation says where it lives.
    """
    cites: list[tuple[str | None, int]] = []
    seen: set[tuple[str | None, int]] = set()

    def add(profile: str | None, raw: str) -> None:
        n = int(raw.replace(",", ""))
        if (profile, n) not in seen:
            seen.add((profile, n))
            cites.append((profile, n))

    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        for cell in cells[:2]:
            if IDLIST_CELL.match(cell):
                for m in _CITE_ITEM.finditer(re.sub(r"\bmsg\s+", "", cell)):
                    add(m.group(1), m.group(2))
    for m in MSG_CITED.finditer(text):
        add(m.group(1), m.group(2))
    return cites


def ledger_message_ids(text: str) -> list[int]:
    """Every message id the ledger cites, in first-seen order, deduplicated.

    Profile prefixes are dropped here; callers that need to know which database
    owns a citation must use :func:`ledger_citations`.
    """
    ids: list[int] = []
    for _, n in ledger_citations(text):
        if n not in ids:
            ids.append(n)
    return ids


def profile_db(profile: str, db: Path | None) -> Path | None:
    """The state.db for a profile-qualified citation, or None when absent.

    Searched beside the database being checked first (so a copied tree or a
    test fixture resolves against itself), then under $HERMES_HOME / ~/.hermes.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", profile):
        return None          # one path segment only: no '/', no '..'
    roots: list[Path] = []
    if db is not None:
        parent = Path(db).expanduser().parent.parent
        if parent.name == "profiles" and parent.is_dir():
            roots.append(parent)
    roots.append(_profiles_dir())
    for root in roots:
        cand = root / profile / "state.db"
        if cand.is_file():
            return cand
    return None


def _ids_present(db: Path, ids: list[int]) -> set[int]:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return {row[0] for row in con.execute(
            f"select id from messages where id in ({','.join('?' * len(ids))})", ids)}
    finally:
        con.close()


def check_ledger(db: Path | None, ledger: Path = LEDGER_PATH, why: str = "") -> int:
    """Fail if the ledger cites a message id the database no longer has.

    A public reader has the ledger and not the database, so an absent database
    is a loud skip rather than a silent pass: the check says what it could not
    verify and why. Exit 0 in that case, 1 on a missing id, 2 if the ledger is
    unreadable.

    Bare ids are checked against ``db``. Profile-qualified ids
    (``4hedron-scary:80665``) are checked against that profile's own state.db;
    when the machine does not have that profile the citation is reported as
    unverifiable and fails, because an id nobody can open is not provenance.
    """
    if not ledger.is_file():
        print(f"no ledger at {ledger}", file=sys.stderr)
        return 2
    cites = ledger_citations(ledger.read_text(encoding="utf-8"))
    if not cites:
        print(f"{ledger} cites no message ids — the ledger link is decorative", file=sys.stderr)
        return 1
    shown = ", ".join(f"{p}:{i}" if p else str(i) for p, i in cites)
    print(f"{ledger.name}: {len(cites)} cited message ids — {shown}")

    if db is None or not db.is_file():
        detail = f" ({why})" if why else ""
        where = str(db) if db is not None else "no database selected"
        n_spans = None
        try:
            import ledger_spans as _ls
            n_spans = sum(len(r["spans"]) for r in _ls.rows(ledger.read_text(encoding="utf-8")))
        except Exception:
            pass
        span_note = f" and {n_spans} evidence spans" if n_spans else ""
        print(f"SKIPPED — {where}{detail}, so these {len(cites)} ids were NOT re-checked"
              + (f", and {n_spans} evidence spans with them." if n_spans else ".\n")
              + "\n           Run this again next to the Hermes profile that captured the runs:\n"
              f"           python3 scripts/bench/extract_benchmarks.py --check-ledger --db <profile>/state.db",
              file=sys.stderr)
        return 0

    bare = [i for p, i in cites if p is None]
    try:
        present = _ids_present(db, bare) if bare else set()
    except sqlite3.Error as exc:
        print(f"cannot read {db}: {exc}", file=sys.stderr)
        return 2

    failed = False
    missing = [i for i in bare if i not in present]
    if missing:
        print(f"MISSING from {db.name}: {', '.join(map(str, missing))}\n"
              f"           The ledger cites {len(missing)} id(s) this database does not contain.",
              file=sys.stderr)
        failed = True
    elif bare:
        print(f"every cited id is present in {db.name} "
              f"({len(present)} matched)")

    by_profile: dict[str, list[int]] = {}
    for p, i in cites:
        if p is not None:
            by_profile.setdefault(p, []).append(i)
    for prof, ids in by_profile.items():
        pdb = profile_db(prof, db)
        if pdb is None:
            print(f"UNCHECKED profile {prof!r}: no state.db on this machine, so "
                  f"{', '.join(map(str, ids))} were NOT re-checked", file=sys.stderr)
            failed = True
            continue
        try:
            got = _ids_present(pdb, ids)
        except sqlite3.Error as exc:
            print(f"cannot read {pdb}: {exc}", file=sys.stderr)
            return 2
        gone = [i for i in ids if i not in got]
        if gone:
            print(f"MISSING from {prof}/state.db: {', '.join(map(str, gone))}\n"
                  f"           The ledger cites {len(gone)} id(s) this database does not contain.",
                  file=sys.stderr)
            failed = True
        else:
            print(f"every id cited in {prof} is present in {pdb} ({len(got)} matched)")

    # Tier 2: every evidence span must be a verbatim substring of exactly one of
    # the carriers named in its row. This is the half that checking ids cannot do:
    # an id can exist while the text beside it is a paraphrase.
    try:
        import ledger_spans  # local import: ledger_spans imports this module
    except ImportError:
        print("ledger_spans.py is not next to this script — evidence spans NOT checked",
              file=sys.stderr)
        return 1
    try:
        results = ledger_spans.sweep(ledger, db)
    except Exception as exc:  # a broken ledger must read red, not crash
        print(f"span sweep failed: {exc}", file=sys.stderr)
        return 2
    bad = [r for r in results if r[2] != "unique"]
    for row, span, status, hits in bad:
        print(f"SPAN {status.upper():9} {row['cell']} {span!r} hits={len(hits)}", file=sys.stderr)
    if bad:
        failed = True
    if results:
        print(f"evidence spans: {len(results)} — {len(results) - len(bad)} unique, {len(bad)} failed")
    else:
        print("evidence spans: none found — the ledger's Raw tool output column is not being read",
              file=sys.stderr)
        failed = True
    # Tier 2b: a span can verify while the figure beside it came from somewhere
    # else. Every number in column 1 must be a rounding (or a unit conversion) of
    # a number in that row's own spans; a flag argument or a run count is declared
    # not-a-figure by ledger_spans and skipped there.
    unsupported = ledger_spans.unsupported_published(ledger.read_text(encoding="utf-8"))
    for published, cell, bad_numbers in unsupported:
        print(f"UNSUPPORTED {cell} publishes {bad_numbers} with no supporting span in its row",
              file=sys.stderr)
    if unsupported:
        print(f"published-vs-evidence: {len(unsupported)} row(s) fail", file=sys.stderr)
        failed = True
    else:
        print("published-vs-evidence: every published figure derives from its row's spans")
    return 1 if failed else 0


# A message that is a read or a diff of the ledger cannot source a claim in the
# ledger: the number would be proving itself. These markers appear in a table
# dump or a `git diff` and in no measurement record.
DOC_READ_MARKERS = ("| throughput |", "| perplexity |", "| vram |", "files_modified", "\n+++ b/")
# The claim must be a measurement or the command that caused it, never the write
# that recorded it: a patch/write aimed at the document carries its text in
# tool_calls arguments, which is the carrier #call reads.
WRITE_TOOLS = {"patch", "write_file", "write", "edit_file", "apply_patch", "str_replace"}
DOC_TARGETS = ("scripts/bench/README.md", "README.md")


def _carrier_for_call(con: sqlite3.Connection, msg_id: int) -> tuple[str | None, str]:
    """The arguments of the tool calls in an assistant record, joined, plus a reason."""
    row = con.execute("SELECT role, tool_calls FROM messages WHERE id=?", (msg_id,)).fetchone()
    if row is None:
        return None, f"msg {msg_id} is not in this database"
    role, calls_raw = row
    if not calls_raw:
        return None, f"msg {msg_id} has no tool_calls (role={role}, content-only)"
    try:
        calls = json.loads(calls_raw)
    except (json.JSONDecodeError, TypeError):
        return None, f"msg {msg_id} tool_calls is not JSON"
    parts: list[str] = []
    for call in calls:
        fn = (call or {}).get("function") or {}
        name = (fn.get("name") or "").lower()
        args = fn.get("arguments")
        if not isinstance(args, str):
            args = json.dumps(args)
        if name in WRITE_TOOLS and any(t in args for t in DOC_TARGETS):
            return None, f"msg {msg_id} is a {name} call on the document, not a command that produced a measurement"
        parts.append(args)
    if not parts:
        return None, f"msg {msg_id} has no tool call arguments"
    return "\n".join(parts), ""


def verify_source(claim, msg_id: int, db: Path, carrier: str = "output") -> tuple[bool, str]:
    """Tier-2 provenance: does every span of ``claim`` appear verbatim in a carrier?

    ``claim`` is a string or a list of spans; all must match. ``carrier`` is
    ``"output"`` (the content of a role='tool' message) or ``"call"`` (the
    ``function.arguments`` of the tool calls in the issuing assistant record — a
    command's evidence is the call, not its result, and its text often breaks
    the path and the flags across lines, which is why a claim is a set of spans
    and not one joined string).

    Rejects: a missing message, an output carrier on a non-tool role, a call
    carrier with no tool_calls, any span that is not verbatim present, a hit in a
    read or diff of the document, and a match inside a write call on the document
    ("the claim must be a measurement or the command that caused it, never the
    write that recorded it").
    """
    if db is None or not Path(db).is_file():
        return False, "no database"
    spans = [claim] if isinstance(claim, str) else list(claim)
    if not spans:
        return False, "empty claim"
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            if carrier == "call":
                text, why = _carrier_for_call(con, msg_id)
                if text is None:
                    return False, why
            else:
                row = con.execute(
                    "SELECT role, tool_name, content FROM messages WHERE id=?", (msg_id,)
                ).fetchone()
                if row is None:
                    return False, f"msg {msg_id} is not in {Path(db).name}"
                role, tool_name, content = row
                if role != "tool":
                    return False, f"msg {msg_id} has role={role}, not a tool output"
                raw = content or ""
                flat = _unwrap(raw)
                if any(mk in raw for mk in DOC_READ_MARKERS) or any(mk in flat for mk in DOC_READ_MARKERS):
                    return False, f"msg {msg_id} is a read or diff of the document, not a measurement"
                text = raw if all(s in raw for s in spans) else flat
        finally:
            con.close()
    except sqlite3.Error as exc:
        return False, f"cannot read {Path(db).name}: {exc}"
    missing = [s for s in spans if s not in text]
    if missing:
        return False, f"span(s) not in msg {msg_id} ({carrier}): {missing!r}"
    return True, f"ok: msg {msg_id} ({carrier}) contains {len(spans)} span(s)"


def rounds_to(claim: str, published: str, decimals: int, factor: float = 1.0) -> bool:
    """The published column may be a rounded (or unit-converted) form of a claim.

    ``0.60968 -> 0.6097`` (4 dp), ``1.70868 -> 1.71`` (2 dp), ``6254 MiB -> 6.11``
    (factor 1/1024). Rounding is checked by arithmetic, never by substring: a
    correct ledger must not read red because the table prints 4 decimals of a
    5-decimal record.
    """
    try:
        a = float(str(claim).replace(",", ""))
        b = float(str(published).replace(",", ""))
    except ValueError:
        return False
    return round(a * factor, decimals) == round(b, decimals)


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract benchmark measurements from a Hermes state.db")
    ap.add_argument("--db", default=None,
                    help="state.db path (default: $HERMES_STATE_DB, then the single profile under ~/.hermes)")
    ap.add_argument("--check-ledger", action="store_true",
                    help="verify every message id cited in scripts/bench/README.md still exists")
    ap.add_argument("--ledger", default=str(LEDGER_PATH), help=f"ledger path (default {LEDGER_PATH})")
    ap.add_argument("--session", default=None, help="only sessions whose id starts with this")
    ap.add_argument("--json", default=None, help="write the raw records here")
    ap.add_argument("--md", action="store_true", help="print a markdown table")
    ap.add_argument("--only-ok", action="store_true", help="hide DEGENERATE samples")
    ap.add_argument("--verify", action="append", metavar="MSG_ID=CLAIM",
                    help="assert CLAIM appears verbatim in tool message MSG_ID (tier-2 provenance); repeatable")
    args = ap.parse_args()

    db, why = resolve_db(args.db)
    if db is None and args.db is None:
        # No explicit --db and no safe default: say how it was chosen, and let the
        # caller decide. --check-ledger still skips loudly; extraction has nothing
        # to read and reports that.
        if args.check_ledger:
            return check_ledger(None, Path(args.ledger).expanduser(), why)
        print(f"no database selected: {why}", file=sys.stderr)
        return 2
    db = Path(str(db)).expanduser()
    if args.check_ledger:
        return check_ledger(db, Path(args.ledger).expanduser(), why)
    if not db.is_file():
        print(f"no such database: {db}", file=sys.stderr)
        return 2
    if args.verify:
        bad = 0
        for item in args.verify:
            head, _, claim = item.partition("=")
            mid_text, _, carrier = head.strip().partition("#")
            profile, _, mid_text = mid_text.rpartition(":")
            if not claim or not mid_text.isdigit():
                print(f"--verify expects [PROFILE:]MSG_ID[#output|#call]=CLAIM, got {item!r}",
                      file=sys.stderr)
                return 2
            vdb = db
            if profile:
                found = profile_db(profile, db)
                if found is None:
                    print(f"FAIL  no state.db for profile {profile!r} on this machine",
                          file=sys.stderr)
                    bad += 1
                    continue
                vdb = found
            spans = claim.split("||") if "||" in claim else claim
            ok, reason = verify_source(spans, int(mid_text), vdb, carrier=carrier or "output")
            print(("PASS  " if ok else "FAIL  ") + reason, file=sys.stdout if ok else sys.stderr)
            bad += 0 if ok else 1
        return 1 if bad else 0
    try:
        rows = extract(db, args.session)
    except sqlite3.Error as exc:
        print(f"cannot read {db}: {exc}", file=sys.stderr)
        return 2

    if args.only_ok:
        rows = publishable(rows)

    if not rows:
        print(f"no measurements found in {db}", file=sys.stderr)
        return 1

    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=2) + "\n")
        print(f"wrote {len(rows)} records to {args.json}")

    if args.md:
        print(to_markdown(rows))
    else:
        print("\n".join(render(rows)))

    good = publishable(rows)
    bench = [r for r in rows if r["status"] == "bench"]
    bad = [r for r in rows if r["status"] == "DEGENERATE"]
    no_out = [r for r in rows if r["status"] == "no-output"]
    echoed = [r for r in rows if r["status"] == "self-report"]
    print(f"\n{len(good)} publishable ({len(bench)} bench-timing), "
          f"{len(bad)} rejected as degenerate repetition, "
          f"{len(no_out)} rejected for missing output, {len(echoed)} rejected as self-report.",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
