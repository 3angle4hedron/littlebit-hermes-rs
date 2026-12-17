"""The Linux desktop entry installs into a fake XDG home and validates clean.

`./scripts/install-desktop.sh` is the "app" claim for Linux: a per-user
.Desktop entry with a real Exec that resolves, an icon on disk, and a file
`desktop-file-validate` accepts. These tests hold it to that without needing a
desktop session.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _entry_field(text: str, key: str) -> str:
    for line in text.splitlines():
        if line.startswith(key + "="):
            return line[len(key) + 1:]
    return ""


class TestLinuxDesktopEntry(unittest.TestCase):
    def test_install_writes_valid_entry(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, XDG_DATA_HOME=d)
            r = subprocess.run(
                ["bash", str(ROOT / "scripts" / "install-desktop.sh")],
                env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            entry = Path(d) / "applications" / "littlebit-hermes.desktop"
            self.assertTrue(entry.is_file())
            text = entry.read_text()
            self.assertEqual(_entry_field(text, "Type"), "Application")
            self.assertTrue(_entry_field(text, "Name"))

            exec_value = _entry_field(text, "Exec")
            self.assertTrue(
                exec_value.startswith('"') and exec_value.endswith('"'),
                f"Exec path must be quoted for spaces: {exec_value!r}",
            )
            launcher = Path(exec_value.strip('"'))
            self.assertTrue(launcher.is_file(), launcher)
            self.assertTrue(os.access(launcher, os.X_OK), launcher)

            icon = Path(_entry_field(text, "Icon"))
            self.assertTrue(icon.is_file(), icon)

            validator = shutil.which("desktop-file-validate")
            if validator:
                v = subprocess.run(
                    [validator, str(entry)], capture_output=True, text=True,
                )
                self.assertEqual(v.returncode, 0, v.stdout + v.stderr)

    def test_scripts_parse(self):
        for name in ("install-desktop.sh", "desktop-launch.sh"):
            path = ROOT / "scripts" / name
            r = subprocess.run(
                ["bash", "-n", str(path)], capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, f"{name}: {r.stderr}")
            self.assertTrue(os.access(path, os.X_OK), f"{name} is not executable")


if __name__ == "__main__":
    unittest.main()
