"""Structural checks on the test suite itself.

A test that never runs is worse than a missing test: the suite stays green, the
count does not move, and the thing it was supposed to guard stays unguarded. That
happened here — an assertion was added in a shape `unittest discover` never
collects, and the only symptom was that "48 tests" read the same before and after.

Measured behaviour of the runner, which is what these checks encode:

* a `TestCase` defined *after* `if __name__ == "__main__": unittest.main()` **is**
  collected — the guard body is skipped on import, the rest of the module still
  executes ([regression proof below](TestRunnerSemantics))
* a statement written *inside* that guard block is **not** collected
* a bare module-level assertion is not a test and never shows up in the count

So the durable guard is not "don't put tests after `__main__`" — it is "every
declared test must be collected, and nothing executable hides under the guard".
"""
from __future__ import annotations

import ast
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"


def _collect_ids() -> set[str]:
    """Every test id unittest actually discovers, as `module.Class.method`."""
    loader = unittest.TestLoader()
    suite = loader.discover(str(TESTS), pattern="test_*.py", top_level_dir=str(TESTS))
    ids: set[str] = set()

    def walk(node):
        if isinstance(node, unittest.TestSuite):
            for child in node:
                walk(child)
        else:
            test_id = node.id()
            # strip the leading "tests." / package prefix, keep module.Class.method
            parts = test_id.split(".")
            ids.add(".".join(parts[-3:]) if len(parts) >= 3 else test_id)

    walk(suite)
    return ids


def _declared(path: Path) -> list[tuple[str, str]]:
    """(class_name, method_name) for every `test_*` method declared in a file."""
    tree = ast.parse(path.read_text())
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test_"):
                    out.append((node.name, item.name))
    return out


class TestEveryDeclaredTestIsCollected(unittest.TestCase):
    def test_no_declared_test_is_silently_skipped(self):
        collected = _collect_ids()
        missing = []
        for path in sorted(TESTS.glob("test_*.py")):
            stem = path.stem
            for class_name, method in _declared(path):
                wanted = f"{stem}.{class_name}.{method}"
                if wanted not in collected:
                    missing.append(wanted)
        self.assertEqual(
            missing, [],
            "these test methods are declared but unittest does not collect them: "
            + ", ".join(missing),
        )

    def test_suite_is_not_empty(self):
        self.assertGreater(len(_collect_ids()), 20, "the suite has shrunk implausibly")


class TestNothingHidesUnderTheMainGuard(unittest.TestCase):
    ALLOWED = {"main"}

    def test_only_unittest_main_runs_under_the_guard(self):
        offences = []
        for path in sorted(TESTS.glob("test_*.py")):
            tree = ast.parse(path.read_text())
            for node in tree.body:
                if not isinstance(node, ast.If):
                    continue
                if not _is_main_guard(node.test):
                    continue
                for statement in node.body:
                    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
                        func = statement.value.func
                        name = getattr(func, "attr", getattr(func, "id", ""))
                        if name in self.ALLOWED:
                            continue
                    offences.append(f"{path.name}: {ast.dump(statement)[:80]}")
        self.assertEqual(
            offences, [],
            "statements under the __main__ guard never run under discover; "
            "move the assertion into a TestCase: " + "; ".join(offences),
        )


def _is_main_guard(test: ast.expr) -> bool:
    if not isinstance(test, ast.Compare):
        return False
    left = test.left
    if not (isinstance(left, ast.Name) and left.id == "__name__"):
        return False
    return any(isinstance(c, ast.Constant) and c.value == "__main__" for c in test.comparators)


class TestRunnerSemantics(unittest.TestCase):
    """Pin the runner behaviour the checks above depend on.

    If a future Python or unittest changes how discovery walks a module, these
    fail and the guards get re-derived instead of quietly becoming decorative.
    """

    SNIPPETS = {
        "after_the_guard": (
            "import unittest\n"
            "class TestBefore(unittest.TestCase):\n"
            "    def test_a(self): self.assertTrue(True)\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
            "class TestAfterTheGuard(unittest.TestCase):\n"
            "    def test_b(self): self.assertTrue(True)\n"
        ),
        "inside_the_guard": (
            "import unittest\n"
            "class TestBefore(unittest.TestCase):\n"
            "    def test_a(self): self.assertTrue(True)\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
            "    assert 1 == 2, 'never evaluated by discover'\n"
        ),
    }

    def _run(self, name: str) -> str:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / f"test_{name}.py").write_text(self.SNIPPETS[name])
            out = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", tmp, "-p", "test_*.py"],
                capture_output=True, text=True, cwd=tmp,
            )
            return out.stderr + out.stdout

    def test_a_class_after_the_guard_is_collected(self):
        self.assertIn("Ran 2 tests", self._run("after_the_guard"))

    def test_a_statement_inside_the_guard_is_not_collected(self):
        self.assertIn("Ran 1 test", self._run("inside_the_guard"))


if __name__ == "__main__":
    unittest.main()
