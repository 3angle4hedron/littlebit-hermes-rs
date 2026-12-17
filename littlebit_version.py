"""Single source of truth for the version this repository ships.

`pyproject.toml` reads `__version__` dynamically, the MCP handshakes announce it,
and `scripts/doctor.py` prints it. Change it here and nowhere else — a version
repeated in five files is five versions, and the one that drifts is always the
one a stranger reads first.

Release policy: **0.1.x**, pre-1.0, because the plugin API and the skill-pack
schema can still change without a deprecation cycle. `v0.1.0` was the first
public release, `v0.1.1` fixed the licence GitHub could not read, and `v0.1.2`
is the first archive whose README carries the corrected benchmark numbers — the
earlier two still quote a throughput figure this project withdrew. A tag that
claims 1.x while the package says 0.1.x invents a history the git log does not
contain.

Two version lines exist on purpose, and they measure different things:

* this file — the application and library. Tags, `pyproject`, MCP handshakes.
* `hermes-plugin/*/plugin.yaml` — the installed plugin artefact. Hermes compares
  it to the copy already on disk to decide whether to update. Renumbering a
  published plugin downward makes every existing install look newer than the
  repository, so it is never reset to match this number.
"""
from __future__ import annotations

__version__ = "0.1.2"
__version_info__ = tuple(int(part) for part in __version__.split(".") if part.isdigit())

__all__ = ["__version__", "__version_info__"]
