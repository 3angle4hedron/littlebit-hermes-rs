#!/usr/bin/env python3
"""Verify Hermes discovers our `littlebit` model-provider plugin and probes live servers."""
import json
import os
import sys

os.environ.setdefault("HERMES_HOME", "/home/hunter/.hermes/profiles/gemeni")
sys.path.insert(0, "/home/hunter/.hermes/hermes-agent")

from providers import get_provider_profile, list_providers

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
