"""CloudCam sessions — the loaded streams, shared by the tool,
the CLI, and chat.

One process-level registry, the same shape as the rig session
registry: a session is loaded once under a name and driven many
times. Loading the same name twice replaces it (stopping the
old poller first); driving an unknown name is refused by name.
The default session (``default``) is created on first use with
the idle source — it stages the placeholder grid until a real
source is loaded over it.

Sources by name: ``idle`` (nothing ever arrives — the
placeholder), ``zmq`` (ZeroMQ PULL, CloudCam wire),
``store`` (the mocap store's pointcloud channel), ``file``
(a JSON frames file or an ASCII PLY file).

Wave 212: ``peek_session``/``sessions_snapshot`` are the read
path — they create nothing, so a status/list read never
materialises the default (the legacy ``get_session``/
``list_sessions`` keep their create-on-first-use shape for the
brain/CLI/chat surfaces that have always had it). A replace
builds and validates the new session BEFORE the old poller is
stopped, so a damaged file or a failed bind leaves the old
stream running instead of half-replaced; the old source is
closed on swap so its socket never stays bound.
"""

from __future__ import annotations

import contextlib
import threading
from pathlib import Path
from typing import Any

from .errors import CloudCamError
from .session import CloudCamSession
from .sources import (
    CallableSource,
    FileSource,
    FrameSource,
    StoreSource,
    ZmqSource,
)

__all__ = [
    "drop_session",
    "get_session",
    "list_sessions",
    "load_session",
    "peek_session",
    "reset_sessions",
    "sessions_snapshot",
]

_SESSIONS: dict[str, CloudCamSession] = {}
_LOCK = threading.RLock()

SOURCE_KINDS = ("idle", "zmq", "store", "file")


def _strict_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip() \
            or "/" in name or "\\" in name or "\x00" in name \
            or name.strip() in (".", ".."):
        raise CloudCamError(
            "session name must be a plain name (no path "
            "separators)", kind="bad_session")
    return name.strip()


def _build_source(source: str, *, endpoint: str | None = None,
                  path: str | Path | None = None,
                  store: Any = None) -> FrameSource:
    """Name → a live source. Unknown names are refused by name."""
    if not isinstance(source, str) or not source.strip():
        raise CloudCamError(
            "cloudcam source must be one of idle|zmq|store|file",
            kind="bad_source")
    kind = source.strip().lower()
    if kind == "idle":
        return CallableSource(lambda: None, source="idle")
    if kind == "zmq":
        if endpoint is not None and (
                not isinstance(endpoint, str)
                or not endpoint.strip()):
            raise CloudCamError(
                "ZeroMQ endpoint must be a string",
                kind="bad_source")
        return ZmqSource(endpoint or "tcp://*:8888")
    if kind == "store":
        return StoreSource(store)
    if kind == "file":
        if not path:
            raise CloudCamError(
                "file source needs path=<frames.json or cloud.ply>",
                kind="bad_source")
        return FileSource(path)
    raise CloudCamError(
        "unknown cloudcam source — use one of idle|zmq|store|file",
        kind="bad_source")


def load_session(name: str, *, source: str = "idle",
                 endpoint: str | None = None,
                 path: str | Path | None = None,
                 store: Any = None,
                 width: int = 256, height: int = 256,
                 capacity: int = 10) -> CloudCamSession:
    """Load (or replace) a named session. The new source and
    session are built and validated first; only then is the old
    poller stopped and its source closed — a failed load leaves
    the old stream exactly as it was (wave 212 partial-replace
    fix), and a load never leaves two pollers on one name."""
    name = _strict_name(name)
    built = _build_source(source, endpoint=endpoint, path=path,
                          store=store)
    try:
        session = CloudCamSession(name, built, width=width,
                                  height=height,
                                  capacity=capacity)
    except BaseException:
        with contextlib.suppress(Exception):
            built.close()
        raise
    with _LOCK:
        old = _SESSIONS.get(name)
        _SESSIONS[name] = session
    if old is not None and old is not session:
        with contextlib.suppress(Exception):
            old.close()
    return session


def peek_session(name: str = "default") -> CloudCamSession | None:
    """The named session if loaded, else ``None`` — creates
    nothing (the composed query's read path, wave 212)."""
    name = _strict_name(name)
    with _LOCK:
        return _SESSIONS.get(name)


def sessions_snapshot() -> list[dict[str, Any]]:
    """Every loaded session, in load order — creates nothing."""
    with _LOCK:
        items = list(_SESSIONS.items())
    return [dict({"name": name}, **session.to_dict())
            for name, session in items]


def drop_session(name: str) -> dict[str, Any]:
    """Stop, close and forget a session. Unknown names are
    refused by name; nothing is created to drop it."""
    name = _strict_name(name)
    with _LOCK:
        session = _SESSIONS.pop(name, None)
    if session is None:
        raise CloudCamError(
            "no cloudcam session by that name — nothing dropped",
            kind="unknown_session")
    session.close()
    return {"name": name, "dropped": True}


def get_session(name: str = "default") -> CloudCamSession:
    """The named session — the default is created on first use
    (idle source, placeholder grid). An unknown name is refused
    by name."""
    if name is None or (isinstance(name, str) and not name.strip()):
        name = "default"
    name = _strict_name(name)
    session = peek_session(name)
    if session is None:
        if name == "default":
            return load_session("default")
        raise CloudCamError(
            "no cloudcam session by that name — load it first "
            "(cloudcam start / nm cloudcam start)",
            kind="unknown_session")
    return session


def list_sessions() -> list[dict[str, Any]]:
    """Every loaded session, in load order (legacy shape: the
    default is created on first use)."""
    if peek_session("default") is None:
        get_session("default")
    return sessions_snapshot()


def reset_sessions() -> None:
    """Stop every poller and drop every session (tests)."""
    with _LOCK:
        sessions = list(_SESSIONS.values())
        _SESSIONS.clear()
    for session in sessions:
        with contextlib.suppress(Exception):
            session.close()
