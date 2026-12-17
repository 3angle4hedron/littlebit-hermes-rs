"""Lock the Hermes plugin tree: one copy of each plugin, at the path Hermes reads.

The model provider shipped twice for months — `hermes-plugin/model-provider-littlebit/`
and `hermes-plugin/model-providers/littlebit/`, byte-identical, neither named in any
doc. Hermes installs provider plugins as `~/.hermes/plugins/model-providers/<name>/`,
so the second path is the only one that can work. This test fails if a duplicate
reappears, if the provider is moved off the install path, or if the architecture doc
stops naming the directories.
"""
from __future__ import annotations

import hashlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / "hermes-plugin"
PROVIDER = PLUGIN_DIR / "model-providers" / "littlebit"
RUNTIME = PLUGIN_DIR / "littlebit-runtime"


def _tree(directory: Path) -> dict[str, str]:
    """Relative path -> sha256 of every file, skipping caches."""
    out: dict[str, str] = {}
    for p in sorted(directory.rglob("*")):
        if p.is_dir() or "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        out[str(p.relative_to(directory))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class TestPluginLayout(unittest.TestCase):
    def test_exactly_one_model_provider_and_it_is_on_the_install_path(self):
        found = sorted(
            p.parent for p in PLUGIN_DIR.rglob("plugin.yaml")
            if "kind: model-provider" in p.read_text(encoding="utf-8")
        )
        self.assertEqual(found, [PROVIDER])

    def test_provider_manifest_is_littlebit(self):
        text = (PROVIDER / "plugin.yaml").read_text(encoding="utf-8")
        self.assertIn("name: littlebit", text)
        self.assertIn("kind: model-provider", text)
        init = (PROVIDER / "__init__.py").read_text(encoding="utf-8")
        self.assertIn("from providers import register_provider", init)
        self.assertIn("littlebit", init)

    def test_runtime_plugin_is_where_the_docs_say(self):
        self.assertTrue((RUNTIME / "plugin.yaml").is_file())
        init = (RUNTIME / "__init__.py").read_text(encoding="utf-8")
        self.assertIn("register", init)

    def test_no_second_copy_of_the_provider_under_the_plugin_tree(self):
        provider_files = _tree(PROVIDER)
        self.assertTrue(provider_files, "provider has no files to compare")
        for candidate in sorted(PLUGIN_DIR.rglob("plugin.yaml")):
            d = candidate.parent
            if d == PROVIDER:
                continue
            if _tree(d) == provider_files:
                self.fail(f"duplicate model provider at {d.relative_to(ROOT)}")

    def test_architecture_doc_names_both_plugin_paths(self):
        doc = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
        self.assertIn("hermes-plugin/littlebit-runtime/", doc)
        self.assertIn("hermes-plugin/model-providers/littlebit/", doc)


def _provides_tools() -> list[str]:
    text = (RUNTIME / "plugin.yaml").read_text(encoding="utf-8")
    block = text.split("provides_tools:", 1)[1].splitlines()[1:]
    names = []
    for line in block:
        if line.startswith("  - "):
            names.append(line[4:].strip())
        elif line.strip():
            break
    return names


class TestPluginManifestParity(unittest.TestCase):
    """The README diagram claimed 8 plugin tools when the plugin declared 10."""

    def test_provides_tools_matches_registration_and_schemas(self):
        declared = _provides_tools()
        self.assertGreaterEqual(len(declared), 10)
        self.assertEqual(len(declared), len(set(declared)), "duplicate tool name in plugin.yaml")
        init = (RUNTIME / "__init__.py").read_text(encoding="utf-8")
        registered = re.findall(r'register_tool\(name="([^"]+)"', init)
        schemas = re.findall(r'"name":\s*"(littlebit_[a-z_]+)"', (RUNTIME / "schemas.py").read_text(encoding="utf-8"))
        defs = re.findall(r"^def (littlebit_[a-z_]+)\(args", (RUNTIME / "tools.py").read_text(encoding="utf-8"), re.M)
        self.assertEqual(declared, registered)
        self.assertEqual(sorted(declared), sorted(schemas))
        self.assertEqual(sorted(declared), sorted(defs))

    def test_readme_diagram_states_the_declared_tool_count(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        m = re.search(r"(\d+) Plugin Tools", readme)
        self.assertIsNotNone(m, "the architecture diagram no longer states a tool count")
        self.assertEqual(int(m.group(1)), len(_provides_tools()))


if __name__ == "__main__":
    unittest.main()
