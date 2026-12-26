"""Face-take sessions — the loaded takes, shared by the tool,
the CLI, and chat.

One process-level registry, the same shape as the rig and
cloudcam registries: a take is loaded once under a name and
driven many times. Loading the same name twice replaces it;
driving an unknown name is refused by name.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import FaceMocapError
from .loader import load_csv, load_manifest, load_take_json
from .take import FaceTake

__all__ = [
    "drop_take",
    "get_take",
    "list_takes",
    "load_take",
    "peek_take",
    "register_take",
    "reset_takes",
    "takes_snapshot",
]

_TAKES: dict[str, FaceTake] = {}


def _clean_name(name, *, default: str = "") -> str:
    """A take name is a non-empty string or a refusal — a
    garbage type never crashes the registry (wave 208)."""
    if name is None and default:
        return default
    if not isinstance(name, str) or not name.strip():
        raise FaceMocapError("take name must not be empty",
                             kind="bad_take")
    return name.strip()


def load_take(name: str, path: str | Path, *,
              mapping: Any = None, root_name: str | None = None,
              fps: float | None = None) -> FaceTake:
    """Load (or replace) a named face take from a manifest
    (``.morph_anim.json``), a face-take JSON file, or a CSV
    file (``.csv``). A ``.json`` file is a manifest when it
    carries a ``csv`` key and a face take when it carries
    ``frames`` — anything else is refused by name."""
    name = _clean_name(name)
    if not isinstance(path, (str, Path)) \
            or not str(path).strip() or "\x00" in str(path):
        raise FaceMocapError("face take path must be a path",
                             kind="bad_take")
    target = Path(path).expanduser()
    if target.is_symlink():
        raise FaceMocapError(
            "refusing to load a face take through a symlink",
            kind="symlink_file")
    suffix = target.suffix.lower()
    if suffix == ".json":
        # mapping/root_name/fps shape a CSV load only; with a
        # JSON take they were silently ignored (wave 213
        # silent-default fix) — refuse by name instead. The
        # old take under this name stays loaded either way:
        # the replacement is built before it is stored.
        if mapping is not None or root_name is not None \
                or fps is not None:
            raise FaceMocapError(
                "mapping/root_name/fps belong to a .csv load; "
                "a .json take carries its own",
                kind="bad_take")
        if not target.is_file():
            raise FaceMocapError(
                "no face take there", kind="missing_take")
        try:
            blob = json.loads(target.read_text(encoding="utf-8"))
        except (ValueError, OSError,
                UnicodeDecodeError) as exc:
            raise FaceMocapError(
                "the face take file is unreadable or damaged",
                kind="bad_take") from exc
        if isinstance(blob, dict) and "csv" in blob:
            take = load_manifest(target, name=name)
        elif isinstance(blob, dict) and "frames" in blob:
            take = load_take_json(target, name=name)
        else:
            raise FaceMocapError(
                "that file is neither a manifest (needs a "
                "'csv' key) nor a face take (needs a "
                "'frames' key)",
                kind="bad_take")
    elif suffix == ".csv":
        take = load_csv(target, name=name, root_name=root_name,
                        fps=fps, mapping=mapping)
    else:
        raise FaceMocapError(
            "a face take must be .morph_anim.json, .json, "
            f"or .csv, got {suffix or 'no suffix'}",
            kind="bad_take")
    _TAKES[name] = take
    return take


def register_take(name: str, take: FaceTake) -> FaceTake:
    """Register an in-memory take under a name — the same
    store a file load lands in, for takes built by another
    organ (facemesh captures from a camera, not a CSV).
    Loading the same name twice replaces it, here too."""
    name = _clean_name(name)
    if not isinstance(take, FaceTake):
        raise FaceMocapError(
            "only a FaceTake can be registered as a take",
            kind="bad_take")
    take.name = name
    _TAKES[name] = take
    return take


def get_take(name: str = "default") -> FaceTake:
    """The named take. An unknown name is refused by name."""
    if isinstance(name, str) and not name.strip():
        name = "default"
    name = _clean_name(name, default="default")
    take = _TAKES.get(name)
    if take is None:
        raise FaceMocapError(
            f"no face take {name!r} — load it first "
            f"(facemcap load / nm facemcap load)",
            kind="unknown_take")
    return take


def peek_take(name: str = "default") -> FaceTake | None:
    """The named take without creating or refusing anything —
    the read path (wave 213). A garbage name peeks nothing."""
    if not isinstance(name, str):
        return None
    return _TAKES.get(name.strip() or "default")


def takes_snapshot() -> list[dict[str, Any]]:
    """Every loaded take's summary, in load order, creating
    nothing — the composed read over :func:`list_takes`."""
    return list_takes()


def list_takes() -> list[dict[str, Any]]:
    """Every loaded take, in load order. A damaged registry
    entry is named damaged, never a crash that hides every
    healthy take beside it (wave 208)."""
    rows: list[dict[str, Any]] = []
    for name, take in list(_TAKES.items()):
        try:
            row = take.to_dict()
            if not isinstance(row, dict):
                raise TypeError("take summary is not an object")
        except Exception as exc:  # noqa: BLE001 - named damaged
            rows.append({"name": name, "damaged": True,
                         "error": "damaged take in the registry "
                                  f"({type(exc).__name__})"})
            continue
        rows.append(row)
    return rows


def drop_take(name: str) -> dict[str, Any]:
    """Drop a loaded take. A damaged entry whose recorded
    name drifted from its registry key drops by key, never
    a KeyError that leaves it stuck (wave 213)."""
    take = get_take(name)
    key = name.strip() if isinstance(name, str) \
        and name.strip() else "default"
    _TAKES.pop(key, None)
    if _TAKES.get(take.name) is take:
        _TAKES.pop(take.name, None)
    return {"ok": True, "take": take.name,
            "frames": take.total}


def reset_takes() -> None:
    """Drop every loaded take (tests)."""
    _TAKES.clear()
