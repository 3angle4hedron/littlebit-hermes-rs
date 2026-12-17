"""Which media generators exist, what each one weighs, and what is installed here.

The manifest is data (`media/entries.json`) so the console, the CLI and the tests
read the same rows. No module in this package imports torch or a pipeline: the
console is stdlib-only and the generators run in their own interpreter, named by
`LITTLEBIT_MEDIA_PYTHON`.

Every env var is read when called, not at import — the same discipline the port
sweep forced on `hub/runtime_mgr.py` and the Hermes plugin.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

MEDIA_DIR = Path(__file__).resolve().parent
ENTRIES_PATH = MEDIA_DIR / "entries.json"

# Fields every manifest row must carry. Tests pin this list.
REQUIRED_FIELDS = ("id", "kind", "title", "license", "adapter", "weights_bytes", "vram_mib")


def list_entries() -> list[dict]:
    """Every manifest row, in file order."""
    return json.loads(ENTRIES_PATH.read_text(encoding="utf-8"))


def get_entry(entry_id: str) -> dict | None:
    for entry in list_entries():
        if entry["id"] == entry_id:
            return entry
    return None


def hf_cache_dir(env: dict | None = None) -> Path:
    """Where huggingface_hub keeps weights: HF_HUB_CACHE, HF_HOME/hub, ~/.cache/huggingface/hub."""
    env = os.environ if env is None else env
    if env.get("HF_HUB_CACHE"):
        return Path(env["HF_HUB_CACHE"])
    if env.get("HF_HOME"):
        return Path(env["HF_HOME"]) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def resolve_python(env: dict | None = None) -> str | None:
    """The interpreter that has the generator's packages, or None if nobody named one."""
    env = os.environ if env is None else env
    exe = (env.get("LITTLEBIT_MEDIA_PYTHON") or "").strip()
    if exe and Path(exe).is_file():
        return exe
    return None


def _tree_bytes(root: Path) -> int:
    """Bytes on disk under root, counting a symlinked blob once.

    huggingface_hub links `snapshots/<rev>/<file>` to `blobs/<sha>` inside the same
    repo dir, so a plain walk sees every weight twice: sd-turbo read 5.16 GB when
    the cache held 2.58 GB. Dedupe by real path.
    """
    seen: set[str] = set()
    total = 0
    for path in root.rglob("*"):
        try:
            if not path.is_file():
                continue
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            total += os.stat(real).st_size
        except OSError:
            continue
    return total


def weights_status(entry: dict, cache_dir: str | Path | None = None) -> dict:
    """How much of this entry's repo is on disk, and is that enough to run it.

    A HF cache dir can exist with only the config files in it (a repo that was
    listed but never fetched); counting bytes rather than checking `is_dir` is
    what tells the two apart.
    """
    repo = entry.get("repo")
    needed = int(entry.get("weights_bytes") or 0)
    if not repo or needed <= 0:
        return {"present": True, "bytes": 0, "needed": needed, "path": None}
    cache = Path(cache_dir) if cache_dir else hf_cache_dir()
    repo_dir = cache / ("models--" + repo.replace("/", "--"))
    have = _tree_bytes(repo_dir) if repo_dir.is_dir() else 0
    return {
        "present": have >= needed * 0.95,
        "bytes": have,
        "needed": needed,
        "path": str(repo_dir),
    }


def assess(entry: dict, *, vram_free_mib: int | None = None,
           env: dict | None = None, cache_dir: str | Path | None = None) -> dict:
    """Ready to run or the exact list of what stops it."""
    weights = weights_status(entry, cache_dir=cache_dir)
    python = resolve_python(env=env)
    blockers: list[str] = []
    if not entry.get("adapter"):
        blockers.append("manifest row only — no adapter written yet")
    if python is None:
        blockers.append("no interpreter: set LITTLEBIT_MEDIA_PYTHON to a python with the packages")
    if not weights["present"]:
        blockers.append("weights not in the HF cache (%.2f GB needed, %.2f GB there)"
                        % (weights["needed"] / 1e9, weights["bytes"] / 1e9))
    need = entry.get("vram_mib")
    if need and vram_free_mib is not None and need > vram_free_mib:
        blockers.append("needs %d MiB VRAM, %d MiB free" % (need, vram_free_mib))
    return {
        "id": entry["id"],
        "kind": entry["kind"],
        "ready": not blockers,
        "blockers": blockers,
        "python": python,
        "weights": weights,
    }


def catalog_payload(vram_free_mib: int | None = None) -> dict:
    """`/api/media/catalog`: every row plus its assess() verdict."""
    entries = []
    for entry in list_entries():
        entries.append({**entry, "assess": assess(entry, vram_free_mib=vram_free_mib)})
    return {"ok": True, "vram_free_mib": vram_free_mib, "entries": entries}
