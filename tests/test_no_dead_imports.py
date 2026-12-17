"""Imports nobody uses: a dead binding is how an env default goes stale.

An AST pass over the shipped packages found thirteen unused imports, two of them
load-bearing in an argument: `hub/runtime_mgr.py` imported `catalog.MODELS_DIR`
and never read it, so when the models directory moved the constant it had bound
at import was simply wrong. This test keeps the list at zero — an import that is
only there for side effects must say `# noqa: F401` or be listed in `__all__`.
"""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("hub", "reflex", "littlebit3", "scripts", "packs", "hermes-plugin", "media")


def _imported_lines_with_noqa(tree: ast.Module, lines: list[str]) -> set[str]:
    """Names on import statements that carry a `# noqa` comment are intentional."""
    keep: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            end = getattr(node, "end_lineno", node.lineno) or node.lineno
            if any("noqa" in lines[i - 1] for i in range(node.lineno, end + 1)):
                for alias in node.names:
                    if alias.name != "*":
                        keep.add(alias.asname or alias.name.split(".")[0])
    return keep


def dead_imports(path: Path) -> list[str]:
    src = path.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(src)
    lines = src.splitlines()

    imported: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported[alias.asname or alias.name.split(".")[0]] = node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.module == "__future__":
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                imported[alias.asname or alias.name] = node.lineno

    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    used |= {n.value.id for n in ast.walk(tree)
             if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            for elt in getattr(node.value, "elts", []):
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    used.add(elt.value)
        # A name mentioned inside a string literal (a forward reference in an
        # annotation, a __all__ built from a tuple, a registry key) counts too.
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            used |= set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", node.value))

    keep = _imported_lines_with_noqa(tree, lines)
    return sorted(name for name in imported
                  if name not in used and name not in keep)


class TestNoDeadImports(unittest.TestCase):
    def test_the_check_would_catch_a_dead_import_and_spare_a_noqa_one(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sample.py"
            p.write_text(
                "import os\n"
                "import side_effect_only  # noqa: F401\n"
                "from math import pi\n"
                "print(pi)\n"
            )
            self.assertEqual(dead_imports(p), ["os"])

    def test_no_shipped_module_imports_a_name_it_never_uses(self):
        offenders: list[str] = []
        for base in PACKAGES:
            for path in sorted((ROOT / base).rglob("*.py")):
                if "__pycache__" in path.parts:
                    continue
                for name in dead_imports(path):
                    offenders.append(f"{path.relative_to(ROOT)}: {name}")
        self.assertEqual(offenders, [], "unused imports: " + "; ".join(offenders))


if __name__ == "__main__":
    unittest.main()
