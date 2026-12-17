"""The Hermes plugin must follow the same port env vars as the rest of the stack.

`reflex.router.local_api_base()` reads `$LITTLEBIT_API_PORT` at call time so a
console started on 11535 does not send traffic to 11435. The model provider plugin
and the runtime plugin's tool defaults still had 11435 / 11436 / 11437 baked in,
so a Hermes pointed at the plugin was the one client that could not be moved.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PROVIDER_INIT = ROOT / "hermes-plugin" / "model-providers" / "littlebit" / "__init__.py"
RUNTIME_INIT = ROOT / "hermes-plugin" / "littlebit-runtime" / "__init__.py"
RUNTIME_TOOLS = ROOT / "hermes-plugin" / "littlebit-runtime" / "tools.py"

PORT_ENVS = ("LITTLEBIT_API_PORT", "LITTLEBIT_ANDROID_PORT", "LITTLEBIT_HUB_PORT",
             "LITTLEBIT_BASE_URL", "LITTLEBIT_ANDROID_BASE_URL")


def _clean_env(extra: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in PORT_ENVS}
    env.update(extra)
    return env


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _load_provider(env: dict[str, str]):
    """Import the provider plugin with a stubbed `providers` package."""
    providers = types.ModuleType("providers")
    base = types.ModuleType("providers.base")

    class ProviderProfile:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    captured: dict = {}

    def register_provider(profile):
        captured["profile"] = profile

    providers.register_provider = register_provider
    providers.base = base
    base.ProviderProfile = ProviderProfile
    saved = {k: sys.modules.get(k) for k in ("providers", "providers.base")}
    sys.modules["providers"] = providers
    sys.modules["providers.base"] = base
    try:
        with mock.patch.dict(os.environ, _clean_env(env), clear=True):
            module = _load("littlebit_provider_under_test", PROVIDER_INIT)
            profile = captured["profile"]
            # _models_dir() would scan the repo's gitignored models/ directory;
            # point it at nothing for the test.
            module._models_dir = lambda: Path("/nonexistent-littlebit-models")
            urls: list[str] = []
            module._probe_models_endpoint = lambda url, timeout=1.5: (urls.append(url), [])[1]
            profile.fetch_models()
            # resolved inside the patched environment: the values are read at call time
            return module, profile, urls, module.local_api_base(), module.android_api_base()
    finally:
        sys.modules.pop("littlebit_provider_under_test", None)
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


class TestProviderFollowsPortEnv(unittest.TestCase):
    def test_registered_base_url_uses_the_configured_port(self):
        _, profile, urls, local, android = _load_provider(
            {"LITTLEBIT_API_PORT": "11535", "LITTLEBIT_ANDROID_PORT": "11536"})
        self.assertEqual(profile.base_url, "http://127.0.0.1:11535/v1")
        self.assertEqual(local, "http://127.0.0.1:11535/v1")
        self.assertEqual(android, "http://127.0.0.1:11536/v1")
        self.assertEqual(urls, ["http://127.0.0.1:11535/v1", "http://127.0.0.1:11536/v1"])

    def test_defaults_are_the_documented_ports(self):
        _, profile, _, local, android = _load_provider({})
        self.assertEqual(profile.base_url, "http://127.0.0.1:11435/v1")
        self.assertEqual(local, "http://127.0.0.1:11435/v1")
        self.assertEqual(android, "http://127.0.0.1:11436/v1")

    def test_explicit_base_urls_override_the_ports(self):
        _, profile, _, local, android = _load_provider({
            "LITTLEBIT_BASE_URL": "http://10.0.0.5:9999/v1/",
            "LITTLEBIT_ANDROID_BASE_URL": "http://10.0.0.6:9998/v1",
        })
        self.assertEqual(profile.base_url, "http://10.0.0.5:9999/v1")
        self.assertEqual(local, "http://10.0.0.5:9999/v1")
        self.assertEqual(android, "http://10.0.0.6:9998/v1")

    def test_port_is_read_at_call_time_not_only_at_import(self):
        module, _, _, _, _ = _load_provider({})
        with mock.patch.dict(os.environ, {"LITTLEBIT_API_PORT": "12535"}):
            self.assertEqual(module.local_api_base(), "http://127.0.0.1:12535/v1")

    def test_runtime_base_url_follows_the_env_after_import(self):
        # Hermes discovers provider plugins before load_hermes_dotenv(), so a port
        # written in ~/.hermes/.env arrives after this module imported and the
        # registered base_url says 11435. runtime_base_url() is the profile hook
        # resolve_api_key_provider_credentials consults per request.
        _, profile, _, _, _ = _load_provider({})
        with mock.patch.dict(os.environ, {"LITTLEBIT_API_PORT": "12535"}):
            self.assertEqual(
                profile.runtime_base_url(
                    api_key="k", default="http://127.0.0.1:11435/v1", env_url=""),
                "http://127.0.0.1:12535/v1")

    def test_runtime_base_url_keeps_the_explicit_override(self):
        _, profile, _, _, _ = _load_provider({})
        with mock.patch.dict(os.environ, {"LITTLEBIT_API_PORT": "12535"}):
            self.assertEqual(
                profile.runtime_base_url(
                    api_key="k", default="", env_url="http://10.0.0.5:9999/v1/"),
                "http://10.0.0.5:9999/v1")

    def test_models_dir_is_read_when_fetch_models_runs(self):
        module, profile, _, _, _ = _load_provider({})
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fresh-model.gguf").write_bytes(b"")
            module._models_dir = lambda: Path(tmp)
            self.assertIn("fresh-model", profile.fetch_models())

    def test_profile_does_not_claim_the_loopback_host(self):
        # Hermes auto-extends its URL->provider table from ProviderProfile.get_hostname(),
        # which parses base_url. A loopback host claimed here would make every
        # 127.0.0.1 endpoint infer as littlebit and stop local-server detection
        # (Ollama, llama.cpp, vLLM) before it probes them.
        _, profile, _, _, _ = _load_provider({})
        self.assertEqual(profile.get_hostname(), "")
        self.assertTrue(profile.base_url.startswith("http://127.0.0.1:"))

    def test_no_frozen_models_dir_constant(self):
        module, _, _, _, _ = _load_provider({})
        self.assertFalse(hasattr(module, "LOCAL_MODELS_DIR"))

    def test_env_file_wins_over_the_process_env(self):
        # Hermes' own read (get_env_value_prefer_dotenv) prefers the bound home's
        # .env to a stale inherited value; the plugin uses the same order. Stand
        # a fake hermes_cli.config in for the standalone test env.
        module, _, _, _, _ = _load_provider({})
        saved = {k: sys.modules.get(k) for k in ("hermes_cli", "hermes_cli.config")}
        fake_pkg = types.ModuleType("hermes_cli")
        fake_cfg = types.ModuleType("hermes_cli.config")
        fake_cfg.get_env_value_prefer_dotenv = (
            lambda key: {"LITTLEBIT_API_PORT": "13636"}.get(key))
        fake_pkg.config = fake_cfg
        sys.modules["hermes_cli"] = fake_pkg
        sys.modules["hermes_cli.config"] = fake_cfg
        try:
            with mock.patch.dict(os.environ, {"LITTLEBIT_API_PORT": "9999"}):
                self.assertEqual(module.local_api_base(), "http://127.0.0.1:13636/v1")
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v


class TestRuntimeToolPortDefaults(unittest.TestCase):
    def setUp(self):
        self.tools = _load("littlebit_tools_under_test", RUNTIME_TOOLS)

    def tearDown(self):
        sys.modules.pop("littlebit_tools_under_test", None)

    def test_port_helpers_follow_the_environment(self):
        with mock.patch.dict(os.environ, {
            "LITTLEBIT_API_PORT": "12535",
            "LITTLEBIT_ANDROID_PORT": "12536",
            "LITTLEBIT_HUB_PORT": "12537",
        }):
            self.assertEqual(self.tools._api_port(), 12535)
            self.assertEqual(self.tools._android_port(), 12536)
            self.assertEqual(self.tools._hub_port(), 12537)

    def test_bad_or_absent_values_fall_back_to_the_defaults(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("LITTLEBIT_API_PORT", "LITTLEBIT_ANDROID_PORT", "LITTLEBIT_HUB_PORT")}
        env["LITTLEBIT_API_PORT"] = "not-a-port"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(self.tools._api_port(), 11435)
            self.assertEqual(self.tools._android_port(), 11436)
            self.assertEqual(self.tools._hub_port(), 11437)

    def test_cli_defaults_read_the_same_env_vars(self):
        text = RUNTIME_INIT.read_text(encoding="utf-8")
        self.assertIn('os.environ.get("LITTLEBIT_API_PORT")', text)
        self.assertIn('os.environ.get("LITTLEBIT_HUB_PORT")', text)


if __name__ == "__main__":
    unittest.main()
