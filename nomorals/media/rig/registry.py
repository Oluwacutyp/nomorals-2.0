"""Rig sessions — the loaded rigs, shared by the tool, the CLI,
and chat.

One process-level registry, the same shape as the mocap tool's
module-level store: a session is loaded once under a name and
driven many times. Loading the same name twice replaces it;
driving an unknown name is refused by name. The default session
(``default``) is the bundled rig with the BVH remap, created on
first use.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import RigError
from .remap import BoneRemap, default_remap
from .rig import RigDefinition, default_rig
from .session import RigSession

__all__ = [
    "get_session",
    "has_session",
    "list_sessions",
    "load_session",
    "peek_session",
    "reset_sessions",
]

_SESSIONS: dict[str, RigSession] = {}


def load_session(name: str, *, rig_path: str | Path | None = None,
                 remap_dialect: str = "bvh",
                 remap_path: str | Path | None = None,
                 width: int = 640, height: int = 360,
                 fps: float = 15.0,
                 smooth: float = 0.35) -> RigSession:
    """Load (or replace) a named session. ``rig_path=None`` loads
    the bundled default rig; ``remap_path=None`` uses the bundled
    table for the dialect."""
    if not isinstance(name, str) or not name.strip():
        raise RigError(
            "session name must be a non-empty string",
            kind="bad_session")
    name = name.strip()
    for label, path in (("rig_path", rig_path),
                        ("remap_path", remap_path)):
        if path is not None and (
                not isinstance(path, (str, Path))
                or not str(path).strip()):
            raise RigError(f"{label} must be a path string",
                           kind="bad_session")
    if not isinstance(remap_dialect, str) \
            or not remap_dialect.strip():
        raise RigError("remap_dialect must be a non-empty string",
                       kind="bad_session")
    rig = (RigDefinition.from_json(rig_path) if rig_path is not None
           else default_rig())
    if remap_path is not None:
        remap = BoneRemap.from_json(remap_path,
                                    dialect=remap_dialect)
    else:
        remap = default_remap(remap_dialect)
    session = RigSession(rig, remap, width=width, height=height,
                         fps=fps, smooth=smooth)
    _SESSIONS[name] = session
    return session


def has_session(name: object) -> bool:
    return isinstance(name, str) and name.strip() in _SESSIONS


def peek_session(name: str = "default") -> RigSession | None:
    """The named session without creating anything — the read
    path. ``get_session`` keeps the legacy lazy default."""
    if not isinstance(name, str):
        return None
    return _SESSIONS.get(name.strip() or "default")


def get_session(name: str = "default") -> RigSession:
    """The named session — the default is created on first use.
    An unknown name is refused by name."""
    if name is not None and not isinstance(name, str):
        raise RigError("session name must be a string",
                       kind="bad_session")
    name = (name or "").strip() or "default"
    session = _SESSIONS.get(name)
    if session is None:
        if name == "default":
            session = load_session("default")
            return session
        raise RigError(
            f"no rig session {name!r} — load it first "
            f"(rig_load / nm mocap rig load)",
            kind="unknown_session")
    return session


def list_sessions(*, create_default: bool = True
                  ) -> list[dict[str, Any]]:
    """Every loaded session, in load order. The legacy shape
    materialises the default rig; ``create_default=False`` is
    the pure read — it creates nothing."""
    if create_default and "default" not in _SESSIONS:
        get_session("default")
    return [dict({"name": name}, **session.to_dict())
            for name, session in _SESSIONS.items()]


def reset_sessions() -> None:
    """Drop every loaded session (tests)."""
    _SESSIONS.clear()
