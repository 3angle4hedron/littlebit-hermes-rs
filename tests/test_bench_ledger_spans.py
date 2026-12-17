"""Tier-2 ledger spans: every evidence span must land on exactly one carrier."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
