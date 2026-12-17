"""LittleBit-3 local model provider plugin for Hermes Agent.

Connects Hermes directly to our patched dual-dialect LittleBit llama-server on:
  - Linux workstation: http://127.0.0.1:11435/v1 (Vulkan RTX 3060 Ti + AVX2)
  - Galaxy S25 Ultra ADB bridge: http://127.0.0.1:11436/v1 (Snapdragon 8 Elite Oryon i8mm / Adreno)
  - Both ports follow $LITTLEBIT_API_PORT / $LITTLEBIT_ANDROID_PORT, overridable
    with $LITTLEBIT_BASE_URL / $LITTLEBIT_ANDROID_BASE_URL

Features:
  - Zero-auth local execution (works immediately with no API key required)
  - Live model discovery probing both running servers and local models/ directory
  - Automatic llama.cpp grammar-constrained tool-call enforcement when running sub-1-bit models
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

from providers import register_provider
from providers.base import ProviderProfile

DEFAULT_API_PORT = 11435
DEFAULT_ANDROID_PORT = 11436
# Module-level names kept for callers that import them as constants; the live
# values are resolved per call so $LITTLEBIT_API_PORT / $LITTLEBIT_ANDROID_PORT
# (and the explicit $LITTLEBIT_BASE_URL override) take effect without a re-import,
# the same way reflex.router.local_api_base() does for the rest of the stack.
DEFAULT_BASE_URL = f"http://127.0.0.1:{DEFAULT_API_PORT}/v1"
S25_BRIDGE_URL = f"http://127.0.0.1:{DEFAULT_ANDROID_PORT}/v1"


def _env_value(name: str) -> str:
    """Hermes-style env read: the bound home's .env first, os.environ as fallback.

    Hermes imports provider plugins during discovery, which runs *before* it calls
    ``load_hermes_dotenv()`` at CLI/gateway start (and a multiplex gateway keeps each
    home's .env apart). Reading os.environ alone misses a port written in
    ``~/.hermes/.env`` at import time; Hermes' own convention is .env over inherited.
    """
    try:
        from hermes_cli.config import get_env_value_prefer_dotenv

        val = get_env_value_prefer_dotenv(name)
    except Exception:
        val = None
    return str(val or os.environ.get(name) or "")


def local_api_base() -> str:
    explicit = _env_value("LITTLEBIT_BASE_URL").strip()
    if explicit:
        return explicit.rstrip("/")
    port = _env_value("LITTLEBIT_API_PORT").strip() or str(DEFAULT_API_PORT)
    return f"http://127.0.0.1:{port}/v1"


def android_api_base() -> str:
    explicit = _env_value("LITTLEBIT_ANDROID_BASE_URL").strip()
    if explicit:
        return explicit.rstrip("/")
    port = _env_value("LITTLEBIT_ANDROID_PORT").strip() or str(DEFAULT_ANDROID_PORT)
    return f"http://127.0.0.1:{port}/v1"


def _models_dir() -> Path:
    """Local weights directory, resolved without a hardcoded home path."""
    for env in ("LITTLEBIT_MODELS_DIR", "LITTLEBIT_ROOT", "LITTLEBIT_PROJECT_ROOT"):
        val = _env_value(env).strip()
        if not val:
            continue
        p = Path(val)
        cand = p / "models" if (p / "models").is_dir() else p
        if cand.is_dir():
            return cand
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "models").is_dir():
            return parent / "models"
    return Path.home() / ".littlebit" / "models"


def _probe_models_endpoint(base_url: str, timeout: float = 1.5) -> list[str]:
    url = f"{base_url.rstrip('/')}/models"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [str(m["id"]) for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
    except Exception:
        return []


class LittleBitProviderProfile(ProviderProfile):
    """Hermes Model Provider for our LittleBit-3 Linux & Galaxy S25 Ultra runtime."""

    def resolve_api_key_secret(self, **kwargs: Any) -> tuple[str, str]:
        return ("littlebit-local", "littlebit:local")

    def runtime_base_url(self, *, api_key: str, default: str, env_url: str) -> str | None:
        """Resolve $LITTLEBIT_BASE_URL / $LITTLEBIT_API_PORT per request, not per import.

        Hermes mirrors this profile's ``base_url`` into PROVIDER_REGISTRY during discovery —
        before ``load_hermes_dotenv()`` runs — so ``default`` can be the import-time
        11435 while the bound home's .env names another port. ``env_url`` already wins
        when $LITTLEBIT_BASE_URL is set; otherwise re-derive from the live environment.
        """
        return env_url.rstrip("/") if env_url else local_api_base()

    def get_hostname(self) -> str:
        """Claim no host: the base_url is loopback and must not shadow 127.0.0.1.

        Hermes auto-extends its URL->provider table from ProviderProfile.get_hostname(),
        which parses base_url. With a loopback host there, every 127.0.0.1 endpoint
        infers as littlebit and detect_local_server_type() bails before probing Ollama /
        llama.cpp / vLLM (measured: 'http://127.0.0.1:11434/v1' -> None with this
        plugin installed, 'ollama' without it). LM Studio avoids the same trap by
        leaving base_url empty; we need base_url, so return no hostname instead.
        """
        return ""

    def fetch_models(self, *, api_key: str | None = None, base_url: str | None = None,
                     timeout: float = 4.0) -> list[str] | None:
        found: list[str] = []
        for url in (base_url or local_api_base(), android_api_base()):
            for mid in _probe_models_endpoint(url, timeout=min(timeout, 2.0)):
                if mid not in found:
                    found.append(mid)
        models_dir = _models_dir()
        if models_dir.is_dir():
            for p in sorted(models_dir.rglob("*.gguf")):
                if p.stem not in found:
                    found.append(p.stem)
        return found or list(self.fallback_models)

    def build_extra_body(self, *, model: str = "", **context: Any) -> dict[str, Any]:
        # Enable llama.cpp prompt caching & clean repetition damping for sub-1-bit models
        extras: dict[str, Any] = {
            "cache_prompt": True,
        }
        if "littlebit" in (model or "").lower() or "0.1" in (model or "").lower() or "0.55" in (model or "").lower():
            extras.setdefault("repeat_penalty", 1.12)
            extras.setdefault("repeat_last_n", 128)
        return extras


register_provider(LittleBitProviderProfile(
    name="littlebit",
    aliases=("lb", "littlebit3", "littlebit-local"),
    display_name="LittleBit-3 Local Runtime (Linux + S25 Ultra)",
    description="Sub-1-bit LittleBit-1/2/3 & massive IQ1/IQ2/MoE local GGUF server (Vulkan + AVX2 + S25 Ultra)",
    env_vars=("LITTLEBIT_API_KEY", "LITTLEBIT_BASE_URL"),
    base_url=local_api_base(),
    auth_type="api_key",
    supports_model_listing=True,
    supports_health_check=True,
    fallback_models=(
        "littlebit-qwen3-0.6b-q4_k",
        "littlebit-qwen3-8b-0.55bpw",
        "Qwen3-30B-A3B-UD-IQ1_S",
        "Qwen3-14B-IQ2_XXS",
        "Llama-3.3-70B-Instruct-IQ1_S",
    ),
    model_capabilities={
        "littlebit-qwen3-0.6b-q4_k": {
            "supports_reasoning": False,
            "supports_vision": False,
            "supports_tools": True,
            "context_window": 40960,
            "model_family": "qwen3",
        },
        "littlebit-qwen3-8b-0.55bpw": {
            "supports_reasoning": False,
            "supports_vision": False,
            "supports_tools": True,
            "context_window": 32768,
            "model_family": "qwen3",
        },
    },
))
