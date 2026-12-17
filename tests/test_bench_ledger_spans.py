"""Tier-2 ledger spans: every evidence span must land on exactly one carrier."""
import contextlib
import io
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "bench"))

import ledger_spans  # noqa: E402


class TestLedgerSpans(unittest.TestCase):
    def _db(self, rows):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        con = sqlite3.connect(tmp.name)
        con.execute(
            "CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT,"
            " tool_name TEXT, timestamp REAL, content TEXT, tool_calls TEXT,"
            " tool_call_id TEXT)"
        )
        con.executemany(
            "INSERT INTO messages (id, session_id, role, tool_name, timestamp, content,"
            " tool_calls, tool_call_id) VALUES (?,?,?,?,?,?,?,?)", rows
        )
        con.commit()
        con.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def _ledger(self, text):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False)
        tmp.write(text)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    HEADER = "| Published figure | Message | Raw tool output |\n|---|---|---|\n"

    def test_span_resolves_to_exactly_one_of_two_carriers(self):
        db = self._db([
            (2118, "s", "tool", "terminal", 0, 'stats: "prompt_per_second":1.70868', None, None),
            (2116, "s", "tool", "terminal", 0, "=== HEALTH & VRAM ===\n6254 MiB, 1581 MiB, 8192 MiB", None, None),
        ])
        led = self._ledger(self.HEADER +
            '| 1.71 prefill | 2118#output, 2116#output | `"prompt_per_second":1.70868` `6254 MiB, 1581 MiB, 8192 MiB` |\n')
        results = ledger_spans.sweep(led, db)
        self.assertEqual([(s, st, hits) for _, s, st, hits in results],
                         [('"prompt_per_second":1.70868', "unique", [(None, 2118, "output")]),
                          ("6254 MiB, 1581 MiB, 8192 MiB", "unique", [(None, 2116, "output")])])

    def test_span_present_in_both_carriers_is_ambiguous(self):
        db = self._db([
            (1, "s", "tool", "terminal", 0, "run 397.15 tok/s", None, None),
            (2, "s", "tool", "terminal", 0, "rerun 397.15 tok/s", None, None),
        ])
        led = self._ledger(self.HEADER + "| 397.15 | 1, 2 | `397.15 tok/s` |\n")
        results = ledger_spans.sweep(led, db)
        self.assertEqual(results[0][2], "ambiguous")
        self.assertEqual(len(results[0][3]), 2)

    def test_span_in_no_carrier_is_unmatched(self):
        db = self._db([(1, "s", "tool", "terminal", 0, "nothing here", None, None)])
        led = self._ledger(self.HEADER + "| 397.15 | 1 | `397.15 tok/s` |\n")
        self.assertEqual(ledger_spans.sweep(led, db)[0][2], "unmatched")

    def test_bare_id_means_output_carrier(self):
        self.assertEqual(ledger_spans.carriers("2011"), [(None, 2011, "output")])
        self.assertEqual(ledger_spans.carriers("2230#output, 2228#call"),
                         [(None, 2230, "output"), (None, 2228, "call")])

    def test_a_profile_prefix_is_carried_not_dropped(self):
        self.assertEqual(ledger_spans.carriers("4hedron-scary:80665, 4hedron-scary:80737#output"),
                         [("4hedron-scary", 80665, "output"),
                          ("4hedron-scary", 80737, "output")])

    def test_exit_code(self):
        db = self._db([(1, "s", "tool", "terminal", 0, "value 9.60", None, None)])
        ok = self._ledger(self.HEADER + "| 9.60 | 1 | `9.60` |\n")
        bad = self._ledger(self.HEADER + "| 9.60 | 1 | `9.61` |\n")
        self.assertEqual(ledger_spans.main(["--ledger", str(ok), "--db", str(db)]), 0)
        self.assertEqual(ledger_spans.main(["--ledger", str(bad), "--db", str(db)]), 1)

    def test_missing_database_skips_loudly_with_the_span_count(self):
        led = self._ledger(self.HEADER + "| 9.60 | 1 | `9.60` `9.61` |\n")
        err = io.StringIO()
        with mock.patch.object(ledger_spans.eb, "resolve_db",
                               return_value=(None, "two profiles — no safe default")):
            with contextlib.redirect_stderr(err):
                code = ledger_spans.main(["--ledger", str(led)])
        self.assertEqual(code, 0)
        message = err.getvalue()
        self.assertIn("SKIPPED", message)
        self.assertIn("2 spans in 1 rows were NOT re-checked", message)
        self.assertIn("ledger_spans.py --db <profile>/state.db", message)

    def test_a_span_with_a_pipe_inside_is_one_row_not_zero(self):
        # L67/L69 shape: a bracket span contains a literal `|` (or an escaped one),
        # so a pipe-count row filter drops the row before any span is checked —
        # which is how 11 of 41 evidence spans sat unexamined.
        db = self._db([
            (1, "s", "tool", "terminal", 0,
             "=== VULKAN BENCH ===\n[prompt 128 tokens, 14427.07 tok/s | generated 64 tokens, 199.62 tok/s]\n"
             "qwen3 0.6B Q4_K - Medium, 10 threads\n", None, None),
        ])
        row = "| `14,427` prefill | 1 | `[prompt 128 tokens, 14427.07 tok/s | generated 64 tokens, 199.62 tok/s]` |\n"
        led = self._ledger(self.HEADER + row)
        got = list(ledger_spans.rows(led.read_text()))
        self.assertEqual(len(got), 1)
        self.assertEqual(len(got[0]["spans"]), 1)
        self.assertEqual(got[0]["spans"][0],
                         "[prompt 128 tokens, 14427.07 tok/s | generated 64 tokens, 199.62 tok/s]")
        results = ledger_spans.sweep(led, db)
        self.assertEqual([st for _, _, st, _ in results], ["unique"])

    def test_escaped_pipe_in_the_three_arm_row_becomes_a_literal(self):
        # L69 writes `\|` inside the backticked bracket; P findall must yield the
        # unescaped text the record actually prints.
        line = ("| Three-arm | 2230#output | `[prompt 5 tokens, 87.92 tok/s \\| generated 24 tokens, 22.17 tok/s]`"
                " `-ngl 99 -t 10` |\n")
        cells = ledger_spans._cells(line)
        self.assertEqual(len(cells), 3)
        spans = ledger_spans._SPAN.findall(cells[2])
        self.assertEqual(spans[0], "[prompt 5 tokens, 87.92 tok/s | generated 24 tokens, 22.17 tok/s]")
        self.assertEqual(spans[1], "-ngl 99 -t 10")
        self.assertEqual(ledger_spans.carriers(cells[1]), [(None, 2230, "output")])

    def test_a_span_echoed_by_the_run_is_ambiguous_across_carriers(self):
        # `-ngl 99` appears in the launch command and again in the harness's own
        # banner line in the output — a command span the run echoed proves the
        # label, not the launch, and the ambiguity branch must catch it.
        db = self._db([
            (2228, "s", "assistant", None, 0, "",
             '[{"id":"c","function":{"name":"terminal","arguments":"llama-server -m x.gguf -ngl 99 -t 10"}}]', None),
            (2230, "s", "tool", "terminal", 0,
             "=== PLAIN PROMPT ON Q4_K_M (VULKAN -ngl 99) ===\n[prompt 5 tokens, 87.92 tok/s | generated 24 tokens, 22.17 tok/s]\n",
             None, None),
        ])
        led = self._ledger(self.HEADER + "| 292.87 | 2230#output, 2228#call | `-ngl 99` |\n")
        res = ledger_spans.sweep(led, db)
        self.assertEqual(res[0][2], "ambiguous")
        self.assertEqual(len(res[0][3]), 2)

    def test_the_shipped_ledger_has_no_unchecked_row_shape(self):
        # No evidence row may be silently skipped: every 3-cell row whose second
        # cell parses as carriers must yield at least one span.
        text = ledger_spans.LEDGER.read_text(encoding="utf-8") if hasattr(ledger_spans, "LEDGER") else \
            (Path(__file__).resolve().parent.parent / "scripts/bench/README.md").read_text(encoding="utf-8")
        checked = {r["cell"]: r for r in ledger_spans.rows(text)}
        skipped = []
        for line in text.splitlines():
            if not line.lstrip().startswith("|"):
                continue
            cells = ledger_spans._cells(line)
            if len(cells) == 3 and ledger_spans.carriers(cells[1]) and ledger_spans._SPAN.findall(cells[2]):
                if cells[1] not in checked:
                    skipped.append(cells[1])
        self.assertEqual(skipped, [])

    def test_published_figure_must_be_a_rounding_of_its_own_rows_span(self):
        # The swap @eni demonstrated: LB3's number published beside LB1's span.
        good = ("| Salient err `0.6097` / cos `0.793` (LB1) | 2011 | "
                "`salient_out_err=0.60968` `salient_cos=0.79269` |\n")
        bad = ("| Salient err `0.2894` / cos `0.969` (LB1) | 2011 | "
               "`salient_out_err=0.60968` `salient_cos=0.79269` |\n")
        self.assertEqual(ledger_spans.unsupported_published(self.HEADER + good), [])
        misses = ledger_spans.unsupported_published(self.HEADER + bad)
        self.assertEqual(len(misses), 1)
        self.assertEqual(misses[0][2], ["0.2894", "0.969"])

    def test_flag_arguments_and_capture_counts_are_not_published_figures(self):
        cell = ("| Q4_K_M / Vulkan `-ngl 99`: median **276.28** decode, 9 runs, "
                "range 246.37–299.85 |")
        self.assertEqual(ledger_spans._published_numbers(cell),
                         ["276.28", "246.37", "299.85"])
        row = ("| median `276.28` decode, 9 runs, `-ngl 99` | 80693 | "
               "`generated 64 tokens, 276.28 tok/s` |\n")
        self.assertEqual(ledger_spans.unsupported_published(self.HEADER + row), [])

    def test_gib_conversion_is_a_derivation_and_a_wrong_one_is_not(self):
        row = ("| `6.11 GiB` VRAM | 2116 | `6254 MiB, 1581 MiB, 8192 MiB` |\n")
        self.assertEqual(ledger_spans.unsupported_published(self.HEADER + row), [])
        wrong = row.replace("`6.11 GiB`", "`6.25 GiB`")
        self.assertEqual(len(ledger_spans.unsupported_published(self.HEADER + wrong)), 1)


if __name__ == "__main__":
    unittest.main()
