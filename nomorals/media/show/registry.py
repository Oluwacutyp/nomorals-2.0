"""Show sessions — the loaded shows, shared by the tool, the CLI,
and chat.

One process-level registry, the same shape as the rig and
cloudcam registries: a show is loaded once under a name and
driven many times. Loading the same name twice stops the old
show first, then replaces it; driving an unknown name is
refused by name. A show is never created without a store — a
show with nothing to coordinate is not a show.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import ShowError
from .show import Show

__all__ = [
    "drop_show",
    "get_show",
    "list_shows",
    "load_show",
    "peek_show",
    "reset_shows",
    "shows_snapshot",
]

_SHOWS: dict[str, Show] = {}


def _strict_name(name: Any, *, default: bool = False) -> str:
    """A plain show name — garbage types and path separators
    refused by name (wave 217: a name is an identity, never a
    path fragment chat/CLI then write files under)."""
    if name is not None and not isinstance(name, str):
        raise ShowError("show name must be a string",
                        kind="bad_show")
    name = (name or "").strip()
    if not name and default:
        name = "default"
    if not name:
        raise ShowError("show name must not be empty",
                        kind="bad_show")
    if "/" in name or "\\" in name or "\x00" in name \
            or name in (".", ".."):
        raise ShowError(
            "show name must be a plain name (no path "
            "separators)", kind="bad_show")
    return name


def load_show(name: str, store: Any, *, rig: Any = None,
              cloudcam: Any = None, fps: float = 15.0,
              render_dir: str | Path | None = None,
              export_path: str | Path | None = None) -> Show:
    """Load (or replace) a named show. The replacement is built
    first (wave 217: a failed build never stops the live show
    it would have replaced); only then is a live old show
    stopped — a replaced show must not leak its channel claim
    or its cloudcam poller."""
    name = _strict_name(name)
    show = Show(name, store, rig=rig, cloudcam=cloudcam, fps=fps,
                render_dir=render_dir, export_path=export_path)
    old = _SHOWS.get(name)
    if old is not None and old.state.value not in (
            "idle", "done", "failed"):
        old.stop()
    _SHOWS[name] = show
    return show


def get_show(name: str = "default") -> Show:
    """The named show. An unknown name is refused by name."""
    name = _strict_name(name, default=True)
    show = _SHOWS.get(name)
    if show is None:
        raise ShowError(
            f"no show {name!r} — create it first "
            f"(show create / nm show create)",
            kind="unknown_show")
    return show


def list_shows() -> list[dict[str, Any]]:
    """Every loaded show, in load order."""
    return [show.status() for show in _SHOWS.values()]


def peek_show(name: str = "default") -> Show | None:
    """The named show if loaded, else ``None`` — creates
    nothing (the composed query's read path, wave 217)."""
    return _SHOWS.get(_strict_name(name, default=True))


def shows_snapshot() -> list[dict[str, Any]]:
    """Every loaded show's status, in load order — creates
    nothing."""
    return [show.status() for show in _SHOWS.values()]


def drop_show(name: str) -> dict[str, Any]:
    """Stop a show (when it is running) and drop it. A live show
    is stopped first — dropping a running show must not leak its
    channel claim or its cloudcam poller."""
    show = get_show(name)
    if show.state.value not in ("idle", "done", "failed"):
        show.stop()
    del _SHOWS[show.name]
    return {"ok": True, "show": show.name,
            "state": show.state.value}


def reset_shows() -> None:
    """Stop every loaded show and drop them all (tests)."""
    for show in list(_SHOWS.values()):
        try:
            if show.state.value not in ("idle", "done", "failed"):
                show.stop()
        except Exception:
            pass
    _SHOWS.clear()
