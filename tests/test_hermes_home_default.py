"""No shipped module may default to one developer's Hermes profile.

`reflex/hotload.py` and `littlebit3/trainer.py` both fell back to
`~/.hermes/profiles/gemeni` when `$HERMES_HOME` was unset, so on any other
machine the hot-loader and the dataset builder looked in a directory that does
not exist. The default is now the single profile under `~/.hermes/profiles` when
there is exactly one, and `~/.hermes` otherwise (callers degrade to no-op).
"""
from __future__ import annotations

import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("reflex.hotload", "littlebit3.trainer")


def _env(home: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "HERMES_HOME"}
    env["HOME"] = str(home)
    if extra:
        env.update(extra)
    return env


def _reload(name: str, env: dict[str, str]):
    importlib.import_module(name)
    with mock.patch.dict(os.environ, env, clear=True):
        return importlib.reload(sys.modules[name])


class TestHermesHomeDefault(unittest.TestCase):
    def setUp(self):
        self._saved = {name: sys.modules.get(name) for name in MODULES}

    def tearDown(self):
        # Reload under the real environment so later tests see the normal values.
        for name in MODULES:
            if self._saved[name] is not None:
                with mock.patch.dict(os.environ, dict(os.environ), clear=True):
                    importlib.reload(sys.modules[name])

    def _home(self, profiles: list[str]):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        for name in profiles:
            (home / ".hermes" / "profiles" / name).mkdir(parents=True)
        return home

    def test_single_profile_is_the_default(self):
        home = self._home(["only-me"])
        hl = _reload("reflex.hotload", _env(home))
        self.assertEqual(hl.HERMES_HOME, home / ".hermes" / "profiles" / "only-me")
        self.assertEqual(hl.PROFILE_SKILLS_DIR, hl.HERMES_HOME / "skills")
        self.assertEqual(hl.STATE_DB, hl.HERMES_HOME / "state.db")

    def test_several_profiles_fall_back_to_the_root_not_one_of_them(self):
        home = self._home(["alpha", "beta"])
        hl = _reload("reflex.hotload", _env(home))
        self.assertEqual(hl.HERMES_HOME, home / ".hermes")
        self.assertNotIn("alpha", str(hl.HERMES_HOME))
        self.assertNotIn("beta", str(hl.HERMES_HOME))

    def test_no_profiles_directory_falls_back_to_the_root(self):
        home = self._home([])
        hl = _reload("reflex.hotload", _env(home))
        self.assertEqual(hl.HERMES_HOME, home / ".hermes")

    def test_explicit_hermes_home_wins(self):
        home = self._home(["only-me"])
        target = home / "custom-profile"
        hl = _reload("reflex.hotload", _env(home, {"HERMES_HOME": str(target)}))
        self.assertEqual(hl.HERMES_HOME, target)

    def test_trainer_default_db_uses_the_same_resolution(self):
        home = self._home(["only-me"])
        tr = _reload("littlebit3.trainer", _env(home))
        self.assertEqual(tr.DEFAULT_DB, home / ".hermes" / "profiles" / "only-me" / "state.db")
        home2 = self._home(["alpha", "beta"])
        tr2 = _reload("littlebit3.trainer", _env(home2))
        self.assertEqual(tr2.DEFAULT_DB, home2 / ".hermes" / "state.db")

    def test_no_module_names_a_profile_in_its_default(self):
        for rel in ("reflex/hotload.py", "littlebit3/trainer.py"):
            src = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("profiles/gemeni", src)
            self.assertNotIn('"profiles" / "gemeni"', src)


if __name__ == "__main__":
    unittest.main()
