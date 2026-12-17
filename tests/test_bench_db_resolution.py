"""Which state.db the benchmark harness opens, and why that answer must be earned.

The default used to name one agent's profile (`~/.hermes/profiles/eni/state.db`) —
correct on the machine that produced the benchmarks, meaningless everywhere else.
On a box with several profiles there is no safe default: the captures live in
exactly one of them, and guessing silently would quietly check the ledger against
the wrong database and call it verified.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("bench_extract_db", ROOT / "scripts" / "bench" / "extract_benchmarks.py")
bench = importlib.util.module_from_spec(_spec)
sys.modules["bench_extract_db"] = bench
_spec.loader.exec_module(bench)


def _make_profiles(root: Path, names: list[str]) -> Path:
    """Create <root>/profiles/<name>/state.db for each name, return the root."""
    for name in names:
        p = root / "profiles" / name
        p.mkdir(parents=True)
        (p / "state.db").write_bytes(b"")
    return root


class TestDatabaseResolution(unittest.TestCase):
    def test_explicit_flag_wins(self):
        with mock.patch.dict(os.environ, {"HERMES_STATE_DB": "/ignored.db"}, clear=False):
            db, why = bench.resolve_db("/explicit.db")
        self.assertEqual(db, Path("/explicit.db"))
        self.assertEqual(why, "--db")

    def test_environment_variable_beats_profile_scan(self):
        with tempfile.TemporaryDirectory() as d:
            home = _make_profiles(Path(d), ["alpha", "beta"])
            with mock.patch.dict(os.environ, {"HERMES_HOME": str(home), "HERMES_STATE_DB": "/env.db"},
                                 clear=False):
                db, why = bench.resolve_db(None)
        self.assertEqual(db, Path("/env.db"))
        self.assertEqual(why, "HERMES_STATE_DB")

    def test_single_profile_is_usable_without_any_flag(self):
        with tempfile.TemporaryDirectory() as d:
            home = _make_profiles(Path(d), ["solo"])
            with mock.patch.dict(os.environ, {"HERMES_HOME": str(home)}, clear=False):
                os.environ.pop("HERMES_STATE_DB", None)
                db, why = bench.resolve_db(None)
        self.assertEqual(db, home / "profiles" / "solo" / "state.db")
        self.assertIn("only profile", why)

    def test_several_profiles_refuses_and_names_them(self):
        with tempfile.TemporaryDirectory() as d:
            home = _make_profiles(Path(d), ["alpha", "beta", "gamma"])
            with mock.patch.dict(os.environ, {"HERMES_HOME": str(home)}, clear=False):
                os.environ.pop("HERMES_STATE_DB", None)
                db, why = bench.resolve_db(None)
        self.assertIsNone(db, "picking one of several profiles silently would check the wrong database")
        for name in ("alpha", "beta", "gamma"):
            self.assertIn(name, why)
        self.assertIn("--db", why)

    def test_no_profiles_reports_none_found(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "profiles").mkdir()  # a Hermes root with no profile dirs inside
            with mock.patch.dict(os.environ, {"HERMES_HOME": str(d)}, clear=False):
                os.environ.pop("HERMES_STATE_DB", None)
                db, why = bench.resolve_db(None)
        self.assertIsNone(db)
        self.assertIn("no state.db", why)

    def test_hermes_home_with_no_profiles_dir_does_not_fall_back_to_dot_hermes(self):
        # HERMES_HOME pointing at a fresh root (no profiles/ inside) used to fall
        # through to ~/.hermes/profiles, so a run asked to read one tree checked
        # a different one. It must report the tree it was given.
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"HERMES_HOME": d}, clear=False):
                os.environ.pop("HERMES_STATE_DB", None)
                db, why = bench.resolve_db(None)
        self.assertIsNone(db)
        self.assertIn(str(Path(d) / "profiles"), why)

    def test_hermes_home_pointing_at_a_profile_dir_still_finds_profiles(self):
        # This shell exports HERMES_HOME=~/.hermes/profiles/eni; joining blindly
        # produced .../profiles/eni/profiles and reported "no state.db".
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _make_profiles(root, ["eni", "gemeni"])
            profile_home = root / "profiles" / "eni"
            with mock.patch.dict(os.environ, {"HERMES_HOME": str(profile_home)}, clear=False):
                os.environ.pop("HERMES_STATE_DB", None)
                db, why = bench.resolve_db(None)
        self.assertIsNone(db)
        self.assertIn("2 profiles", why)
        self.assertIn("eni", why)
        self.assertIn("gemeni", why)


class TestLedgerCheckWithoutADatabase(unittest.TestCase):
    def test_skips_loudly_rather_than_passing_silently(self):
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as fh:
            fh.write("| fig | msg |\n|---|---|\n| 1.0 | 2011 |\n")
            ledger = Path(fh.name)
        self.addCleanup(ledger.unlink)
        out = []

        class Cap:
            def __init__(self): self.buf = []
            def write(self, s): self.buf.append(s); return len(s)
            def flush(self): pass

        cap = Cap()
        with mock.patch.object(sys, "stderr", cap):
            rc = bench.check_ledger(None, ledger, "no database selected")
        sys.stderr.write("".join(cap.buf))
        self.assertEqual(rc, 0)
        text = "".join(cap.buf)
        self.assertIn("SKIPPED", text)
        self.assertIn("NOT re-checked", text)
        self.assertIn("--db", text)

    def test_no_module_level_default_database(self):
        # The old shape was a module constant naming one agent's profile, which
        # is correct on exactly one machine. Resolution is now a function so its
        # decision can be reported to the caller.
        self.assertFalse(hasattr(bench, "DEFAULT_DB"),
                         "a module-level default database path is back")


class TestWithdrawnCitationsStayChecked(unittest.TestCase):
    """A withdrawn number is still evidence the run existed, so its id is checked like any other."""

    LEDGER = ROOT / "scripts" / "bench" / "README.md"

    def test_withdrawn_table_is_labelled_as_still_verified(self):
        text = self.LEDGER.read_text()
        self.assertIn("Withdrawn (message ids still verified)", text,
                      "the withdrawn table lost its marker; a reader can no longer tell the ids are checked")

    def test_withdrawn_message_id_is_included_in_the_citation_set(self):
        ids = bench.ledger_message_ids(self.LEDGER.read_text())
        self.assertIn(1919, ids, "the withdrawn 16-step citation is no longer being verified")


if __name__ == "__main__":
    unittest.main()
