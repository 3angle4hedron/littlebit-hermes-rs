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


if __name__ == "__main__":
    unittest.main()
