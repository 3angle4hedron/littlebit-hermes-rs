#!/usr/bin/env python3
"""Verify Hermes discovers our `littlebit` model-provider plugin and probes live servers.

Both locations come from the environment so this runs on any machine:

    HERMES_HOME       Hermes profile directory      (default: ~/.hermes)
    HERMES_AGENT_DIR  Hermes agent source tree      (default: $HERMES_HOME/hermes-agent)

    python3 hub/verify_provider.py
"""
import json
import os
import sys
from pathlib import Path

HERMES_HOME = Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes")).expanduser()
AGENT_DIR = Path(os.environ.get("HERMES_AGENT_DIR") or (HERMES_HOME / "hermes-agent")).expanduser()

os.environ.setdefault("HERMES_HOME", str(HERMES_HOME))

if not (AGENT_DIR / "providers").is_dir():
    print(json.dumps({
        "ok": False,
        "error": "Hermes agent tree not found",
        "looked_in": str(AGENT_DIR),
        "fix": "export HERMES_AGENT_DIR=/path/to/hermes-agent (a checkout of the Hermes repo)",
    }, indent=2))
    sys.exit(1)
sys.path.insert(0, str(AGENT_DIR))

from providers import get_provider_profile, list_providers  # noqa: E402

prof = get_provider_profile("littlebit")
if prof is None:
    print(json.dumps({"ok": False, "error": "littlebit provider not discovered"}))
    sys.exit(1)

models = prof.fetch_models()
print(json.dumps({
    "ok": True,
    "name": prof.name,
    "display_name": prof.display_name,
    "aliases": list(prof.aliases),
    "base_url": prof.base_url,
    "models": models,
    "extra_body_sample": prof.build_extra_body(model="littlebit-qwen3-0.6b-q4_k"),
    "total_registered_providers": len(list_providers()),
}, indent=2))
