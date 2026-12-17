"""Reflex, eval and shadow calls follow LITTLEBIT_API_PORT, not a literal :11435."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reflex import architect, evaluator, router, shadow  # noqa: E402
from reflex.competence import SkillRecord  # noqa: E402


class _FakeResponse:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._body


class TestReflexApiPort(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = os.environ.pop("LITTLEBIT_API_PORT", None)

    def tearDown(self) -> None:
        os.environ.pop("LITTLEBIT_API_PORT", None)
        if self._saved is not None:
            os.environ["LITTLEBIT_API_PORT"] = self._saved

    def test_local_api_base_defaults_and_follows_the_environment(self) -> None:
        self.assertEqual(router.local_api_port(), 11435)
        self.assertEqual(router.local_api_base(), "http://127.0.0.1:11435/v1")
        os.environ["LITTLEBIT_API_PORT"] = "11535"
        self.assertEqual(router.local_api_port(), 11535)
        self.assertEqual(router.local_api_base(), "http://127.0.0.1:11535/v1")

    def test_router_server_call_uses_the_environment_port(self) -> None:
        skill = SkillRecord(skill_id="s", title="S", domain="test", description="")
        captured: dict[str, str] = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            return _FakeResponse({"choices": [{"message": {"content": "ok"}}]})

        os.environ["LITTLEBIT_API_PORT"] = "11535"
        with mock.patch("reflex.router.urllib.request.urlopen", fake_urlopen):
            router._call_local_server("hello", skill)
        self.assertEqual(captured["url"], "http://127.0.0.1:11535/v1/chat/completions")

    def test_evaluator_query_uses_the_environment_port(self) -> None:
        captured: dict[str, str] = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            return _FakeResponse({
                "choices": [{"message": {"content": "ok"}}],
                "model": "local",
            })

        os.environ["LITTLEBIT_API_PORT"] = "11535"
        with mock.patch("reflex.evaluator.urllib.request.urlopen", fake_urlopen):
            text, model = evaluator._query_local_model("hello", "sys")
        self.assertEqual(captured["url"], "http://127.0.0.1:11535/v1/chat/completions")
        self.assertEqual((text, model), ("ok", "local"))

    def test_shadow_call_uses_the_environment_port(self) -> None:
        captured: dict[str, str] = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            return _FakeResponse({"choices": [{"message": {"content": "ok"}}]})

        os.environ["LITTLEBIT_API_PORT"] = "11535"
        with mock.patch("reflex.shadow.urllib.request.urlopen", fake_urlopen):
            text = shadow._call_shadow_local("hello", "Skill")
        self.assertEqual(captured["url"], "http://127.0.0.1:11535/v1/chat/completions")
        self.assertEqual(text, "ok")

    def test_mimic_voice_uses_the_environment_port(self) -> None:
        from mimic import voice_mimic

        captured: dict[str, str] = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            return _FakeResponse({"choices": [{"message": {"content": "ok"}}]})

        os.environ["LITTLEBIT_API_PORT"] = "11535"
        with mock.patch("mimic.voice_mimic.urllib.request.urlopen", fake_urlopen):
            out = voice_mimic.handle_utterance("Mimic hello", require_wake=True)
        self.assertEqual(captured["url"], "http://127.0.0.1:11535/v1/chat/completions")
        self.assertEqual(out["spoken"], "ok")

    def test_architect_serves_on_the_configured_port(self) -> None:
        source = Path(architect.__file__).read_text(encoding="utf-8")
        self.assertNotIn("port=11435", source)
        self.assertIn("port=local_api_port()", source)


if __name__ == "__main__":
    unittest.main()
