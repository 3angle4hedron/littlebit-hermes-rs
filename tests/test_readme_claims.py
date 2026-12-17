"""README claims that can rot without anything failing.

Two of them had: the install block advertised `make test # 3 suites` when the suite
was 19 files, and the README pack list named five packs when `packs/` held nine.
Neither is a test failure, so neither got fixed until someone read the README.

These checks key on things that grow by themselves — the files in `packs/`, the
test files in `tests/` — so adding one without touching the README fails.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


class TestReadmeMatchesTheRepo(unittest.TestCase):
    def test_every_pack_is_named_in_the_readme(self):
        packs = sorted(p.stem for p in (ROOT / "packs").glob("*.json"))
        self.assertGreater(len(packs), 5)
        missing = [name for name in packs if f"`{name}`" not in README]
        self.assertEqual(missing, [],
                         "packs shipped but not named in README.md: " + ", ".join(missing))

    def test_the_install_block_does_not_pin_a_suite_count(self):
        # "make test # 3 suites" was wrong at 19 files; a bare number in a
        # comment is a claim nobody re-measures.
        m = re.search(r"^make test\s+#\s*(.+)$", README, re.MULTILINE)
        self.assertIsNotNone(m, "the install block no longer describes `make test`")
        self.assertNotRegex(m.group(1), r"\b\d+\s+suites?\b",
                            "the `make test` comment pins a suite count again")

    def test_readme_does_not_pin_a_total_test_count(self):
        hits = re.findall(r"\b(\d{2,4})\+?\s+tests\b", README)
        self.assertEqual(hits, [], "README pins a test total; it goes stale every commit")


class TestCiEntryPointsAgree(unittest.TestCase):
    """`make ci` says it is everything a first clone is judged on — so it must
    compile what the workflow compiles. It was missing `packs` and `scripts`."""

    def test_make_ci_compiles_the_same_directories_as_ci_yml(self):
        make = (ROOT / "Makefile").read_text(encoding="utf-8")
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        line = next((l for l in make.splitlines() if "compileall" in l), "")
        self.assertTrue(line, "the Makefile no longer has a compileall step")
        make_dirs = set(re.findall(r"\$\(ROOT\)/([A-Za-z_][\w-]*)", line))
        m = re.search(r"compileall -q ([^\n]+)", ci)
        self.assertIsNotNone(m, "ci.yml no longer runs compileall")
        ci_dirs = set(m.group(1).split())
        self.assertEqual(make_dirs ^ ci_dirs, set(),
                         "make ci and ci.yml compile different directories")


class TestGateNamesMatchTheDocs(unittest.TestCase):
    """ARCHITECTURE.md names the five booleans on ReflexDecision.gates; a rename in
    router.py would leave the doc pointing at keys that no longer exist."""

    def test_five_gate_names_in_router_are_the_ones_documented(self):
        router = (ROOT / "reflex" / "router.py").read_text(encoding="utf-8")
        m = re.search(r"gates = \{([^}]*)\}", router)
        self.assertIsNotNone(m, "no gates dict literal in reflex/router.py")
        keys = set(re.findall(r'"(\w+)":', m.group(1)))
        self.assertEqual(len(keys), 5, f"expected five gate booleans, found {sorted(keys)}")
        arch = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
        missing = [k for k in keys if f"`{k}`" not in arch]
        self.assertEqual(missing, [], "gate names in router.py not named in ARCHITECTURE.md")


class TestReadmeCommandsAndLinksResolve(unittest.TestCase):
    """A documented command or link that points at nothing is a claim that rots."""

    def test_every_make_target_named_in_the_readme_exists(self):
        make = (ROOT / "Makefile").read_text(encoding="utf-8")
        targets = set(re.findall(r"^([a-zA-Z][\w-]*):", make, re.M))
        used = set(re.findall(r"\bmake\s+([a-z][\w-]*)", README))
        self.assertTrue(used, "no `make ...` command found in README.md")
        self.assertEqual(used - targets, set(),
                         "README names make targets that are not in the Makefile")

    def test_every_relative_markdown_link_in_shipped_docs_exists(self):
        docs = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "SECURITY.md"]
        docs += sorted((ROOT / "docs").glob("*.md"))
        docs += sorted((ROOT / "scripts" / "bench").glob("*.md"))
        docs += sorted((ROOT / "hermes-plugin").rglob("*.md"))
        broken = []
        for md in docs:
            text = md.read_text(encoding="utf-8", errors="ignore")
            for target in re.findall(r"\]\(([^)]+)\)", text):
                target = target.strip()
                if target.startswith(("http", "#", "mailto:")):
                    continue
                path = (md.parent / target.split("#")[0]).resolve()
                if not path.exists():
                    broken.append(f"{md.relative_to(ROOT)}: {target}")
        self.assertEqual(broken, [], "broken relative links: " + "; ".join(broken))

    def test_business_doc_quotes_only_numbers_the_readme_publishes(self):
        # docs/BUSINESS.md said the S25 row was a "32-token prompt" when the
        # published capture is a 128-token prompt / 64 generated (msg 1687).
        business = (ROOT / "docs" / "BUSINESS.md").read_text(encoding="utf-8")
        measured = business.split("## Measured", 1)[1].split("## Not measured", 1)[0]
        numbers = set(re.findall(r"\d[\d,]*(?:\.\d+)?", measured))
        missing = sorted(n for n in numbers if n not in README)
        self.assertEqual(missing, [],
                         "BUSINESS.md quotes figures README does not publish: " + ", ".join(missing))


class TestBuildConcurrencyClaimMatchesTheCapture(unittest.TestCase):
    """The `JOBS` cap in the Makefile and the README quote one measured peak.

    The comment said "~1 GB each" while the heaviest translation unit peaks at
    1.87 GiB; the README said `JOBS=4` on 16 GB while the formula picks 5. Both now
    quote the capture in scripts/bench/captures/runtime-build-peak-rss-3060ti.txt.
    """

    def test_peak_rss_quoted_in_readme_and_makefile_is_the_captured_one(self):
        cap = (ROOT / "scripts" / "bench" / "captures" /
               "runtime-build-peak-rss-3060ti.txt").read_text(encoding="utf-8")
        m = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", cap)
        self.assertIsNotNone(m, "the peak-RSS capture lost its first Maximum resident line")
        gib = f"{int(m.group(1)) * 1024 / 2**30:.2f} GiB"
        self.assertIn(gib, README, f"README no longer quotes the measured {gib} peak")
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertIn(gib, makefile, f"Makefile comment no longer quotes {gib}")
        self.assertNotIn("~1 GB each", makefile)

    def test_readme_does_not_prescribe_jobs_four_for_a_16gb_box(self):
        # The formula gives 5 on 16 GB; 4 is an override for margin, not the default.
        self.assertNotIn("on a 16 GB box use `make runtime JOBS=4`", README)
        self.assertIn("JOBS=5", README)


if __name__ == "__main__":
    unittest.main()
