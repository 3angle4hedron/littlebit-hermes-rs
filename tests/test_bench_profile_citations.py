"""Citations that name the profile holding the capture (`4hedron-scary:80665`).

Benchmark captures do not all live in one state.db. The ledger's ids are bare
integers, so a recapture that landed in another agent's database could not be
cited at all — and re-running six commands just to move the ids into the
benchmark session would publish a number from a busier, noisier run than the
one that was actually measured.

The prefix is a profile name, never a path: a citation may point at
<profiles>/<profile>/state.db and nowhere else.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "bench_extract_profile", ROOT / "scripts" / "bench" / "extract_benchmarks.py")
bench = importlib.util.module_from_spec(_spec)
sys.modules["bench_extract_profile"] = bench
_spec.loader.exec_module(bench)

LEDGER = (
    "| Published figure | Message | Raw tool output |\n"
    "|---|---:|---|\n"
    "| ladder median | 4hedron-scary:80665, 4hedron-scary:80693#output | `276.28` |\n"
    "| benchmark session row | 2011 | `salient_out_err=0.24836` |\n"
    "\n"
    "Prose: the Vulkan arm is msg 4hedron-scary:80749.\n"
)


def _state_db(path: Path, ids: list[int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("create table messages (id integer primary key, session_id text, role text, "
                "tool_name text, tool_calls text, content text)")
    # Each id carries the span text its ledger row claims, so the tier-2 sweep
    # resolves it to exactly one carrier: 276.28 belongs to 80693, not 80665.
    body = {80693: "276.28", 2011: "salient_out_err=0.24836"}
    con.executemany("insert into messages (id, role, content) values (?, 'tool', ?)",
                    [(i, body.get(i, "")) for i in ids])
    con.commit()
    con.close()
    return path


class TestCitationGrammar(unittest.TestCase):
    def test_profile_prefix_and_carrier_parse_together(self):
        cites = bench.ledger_citations(LEDGER)
        self.assertIn(("4hedron-scary", 80665), cites)
        self.assertIn(("4hedron-scary", 80693), cites)
        self.assertIn(("4hedron-scary", 80749), cites)
        self.assertIn((None, 2011), cites)

    def test_prose_citation_carries_its_profile(self):
        cites = bench.ledger_citations("see msg 4hedron-scary:80749 for the runs\n")
        self.assertEqual(cites, [("4hedron-scary", 80749)])

    def test_profile_is_dropped_by_the_int_only_reader(self):
        ids = bench.ledger_message_ids(LEDGER)
        self.assertEqual(ids, [80665, 80693, 2011, 80749])

    def test_a_slash_cannot_be_a_profile_prefix(self):
        cites = bench.ledger_citations("| f | ../eni:80665 | x |\n|---|---:|---|\n")
        self.assertEqual(cites, [], "a path-shaped prefix was accepted as a citation")


class TestProfileResolution(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.profiles = self.tmp / "profiles"
        self.db = _state_db(self.profiles / "gemeni" / "state.db", [2011])
        _state_db(self.profiles / "4hedron-scary" / "state.db", [80665, 80693, 80749])

    def _check(self, ledger_text: str) -> tuple[int, str, str]:
        ledger = self.tmp / "LEDGER.md"
        ledger.write_text(ledger_text)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bench.check_ledger(self.db, ledger)
        return code, out.getvalue(), err.getvalue()

    def test_both_databases_are_checked_in_one_run(self):
        code, out, err = self._check(LEDGER)
        self.assertEqual(code, 0, err)
        self.assertIn("every cited id is present in state.db (1 matched)", out)
        self.assertIn("every id cited in 4hedron-scary is present", out)
        self.assertIn("(3 matched)", out)

    def test_sibling_profile_is_found_beside_the_checked_database(self):
        found = bench.profile_db("4hedron-scary", self.db)
        self.assertEqual(found, self.profiles / "4hedron-scary" / "state.db")

    def test_missing_id_in_a_foreign_profile_fails(self):
        code, _, err = self._check("| f | Message | x |\n|---|---:|---|\n| a | 4hedron-scary:999 | x |\n")
        self.assertEqual(code, 1)
        self.assertIn("MISSING from 4hedron-scary/state.db: 999", err)

    def test_absent_profile_is_unchecked_and_fails_rather_than_passing(self):
        code, _, err = self._check("| f | Message | x |\n|---|---:|---|\n| a | ghost:80665 | x |\n")
        self.assertEqual(code, 1)
        self.assertIn("UNCHECKED profile 'ghost'", err)
        self.assertIn("NOT re-checked", err)

    def test_absent_database_still_skips_loudly_and_exits_zero(self):
        ledger = self.tmp / "LEDGER.md"
        ledger.write_text(LEDGER)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = bench.check_ledger(self.tmp / "no-such.db", ledger)
        self.assertEqual(code, 0)
        self.assertIn("SKIPPED", err.getvalue())
        self.assertIn("these 4 ids were NOT re-checked", err.getvalue().replace("\n", " "))

    def test_profile_db_refuses_a_traversal_name(self):
        self.assertIsNone(bench.profile_db("../eni", self.db))
        self.assertIsNone(bench.profile_db("a/b", self.db))

    def test_verify_accepts_a_profile_prefix(self):
        import json as _json
        import subprocess
        other = self.profiles / "4hedron-scary" / "state.db"
        con = sqlite3.connect(other)
        con.execute("update messages set content=? where id=80665",
                    (_json.dumps({"output": "generated 64 tokens, 15.04 tok/s"}),))
        con.commit()
        con.close()
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "bench" / "extract_benchmarks.py"),
             "--db", str(self.db),
             "--verify", "4hedron-scary:80665=generated 64 tokens, 15.04 tok/s"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)

    def test_verify_fails_loudly_for_a_profile_not_on_this_machine(self):
        import subprocess
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "bench" / "extract_benchmarks.py"),
             "--db", str(self.db), "--verify", "ghost:80665=x"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no state.db for profile 'ghost'", proc.stderr)

    def test_the_shipped_ledger_resolves_against_the_real_profiles(self):
        # Only runs on the box that holds the captures; elsewhere the ids are
        # legitimately absent and this is a skip, not a failure.
        if not bench.LEDGER_PATH.is_file():
            self.skipTest("no shipped ledger")
        cites = bench.ledger_citations(bench.LEDGER_PATH.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cites), 13)


if __name__ == "__main__":
    unittest.main()
