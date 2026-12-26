"""Life standalone service — one front door over LifeArchive.

Chat ``/life`` (``agents/partner/runtime_reach.py``) already existed;
this layer is what the brain tool
(``nomorals/tools/life_standalone.py``) and the console (``nm life``)
share, over the same durable store (``<home>/data/life.sqlite``).
It delegates to the existing archive — no second store. Append-only
by design: there is deliberately no delete action here either, and
owner-only stays enforced by ``archive.py``.

Wave 223 parity composition: the composed ``life_query`` (in
:mod:`nomorals.life.query`) drives this service, so brain/CLI/chat/
endpoint share one validation and paging layer.  Reads create
nothing (a missing store is an empty archive, never a file minted
by a status call); a corrupt store is named in status and its bytes
quarantined by name on the next add, never silently emptied or
overwritten; a symlinked store/data directory is refused; no
filesystem path is echoed in status/rendering; home resolution is
explicit > context > non-blank ``NM_HOME`` > legacy
``NOMORALS_HOME`` > ``~/.nomorals`` — never the cwd (a blank
``NM_HOME`` used to be able to resolve relative, and no home at all
used to write ``data/life.sqlite`` into the working directory).

Configuration (all user-configurable, no hard caps):

* ``NM_LIFE_MAX_RESULTS`` — result cap for list/search; ``0`` (the
  default) = unlimited.
* ``NM_LIFE_DEFAULT_KIND`` / ``NM_LIFE_DEFAULT_SOURCE`` — defaults
  for ``add`` when the caller omits them (``"event"`` / ``"chat"``).

Stdlib + sibling imports only (life is layer L2), plus the leaf
``core.limits`` cap registry.
"""

from __future__ import annotations

import contextlib
import math
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from .archive import LifeArchive

__all__ = [
    "LifeService",
    "LifeStoreUnavailable",
    "event_buttons",
    "life_config",
    "parse_life_ts",
    "render_life_events",
    "render_life_status",
]


class LifeStoreUnavailable(RuntimeError):
    """The life store exists but cannot be read (corrupt/damaged).

    Named honestly instead of silently emptied; ``add`` quarantines
    the damaged bytes by name before writing a fresh store.
    """


_UNBOUNDED = 10 ** 18


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    text = str(raw).strip()
    # A whole number only: "1.9"/"inf"/"-3" are invalid config,
    # never laundered to 1 or widened to unlimited (wave 223).
    if not re.fullmatch(r"\+?\d+", text):
        return default
    return int(text)


register_cap("NM_LIFE_MAX_RESULTS", 0, area="life",
             what="most life events shown (0 = unlimited)")


def life_config() -> dict[str, Any]:
    """Effective life-archive configuration (env over defaults)."""
    return {
        "max_results": _env_int("NM_LIFE_MAX_RESULTS", 0),
        "default_kind": (os.environ.get("NM_LIFE_DEFAULT_KIND")
                         or "event").strip() or "event",
        "default_source": (os.environ.get("NM_LIFE_DEFAULT_SOURCE")
                           or "chat").strip() or "chat",
    }


def _effective_limit(limit: int | None) -> int:
    """Explicit limit, else env cap; 0 anywhere = unlimited.

    Legacy service semantics kept (``list(limit=0)`` is unlimited);
    the composed query pages with ``limit >= 1`` instead.  Garbage
    types and negatives refuse — a negative used to widen to
    unlimited.
    """
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be an integer")
        if limit < 0:
            raise ValueError("limit must be >= 0")
        return _UNBOUNDED if limit == 0 else limit
    cap = life_config()["max_results"]
    return _UNBOUNDED if cap <= 0 else cap


def _clean_home(value: Any) -> Path | None:
    if isinstance(value, (str, os.PathLike)) and str(value).strip():
        return Path(os.path.expanduser(str(value).strip()))
    return None


def _home_of(context: Any = None, home: Any = None) -> Path:
    explicit = _clean_home(home)
    if explicit is not None:
        return explicit
    settings = getattr(context, "settings", None) \
        if context is not None else None
    for attr in ("home_path", "home", "workspace_dir"):
        found = _clean_home(getattr(settings, attr, None))
        if found is not None:
            return found
    found = _clean_home(getattr(context, "home", None))
    if found is not None:
        return found
    for name in ("NM_HOME", "NOMORALS_HOME"):
        found = _clean_home(os.environ.get(name))
        if found is not None:
            return found
    return Path(os.path.expanduser("~/.nomorals"))


def default_db_path(context: Any = None, home: Any = None) -> Path:
    return _home_of(context, home) / "data" / "life.sqlite"


def parse_life_ts(value: Any) -> float | None:
    """Epoch seconds from a number, numeric text or a date.

    ``0`` is a real instant (never dropped as falsy); booleans,
    NaN/infinity and garbage refuse, and the caller's text is never
    echoed back in the error (wave 223).
    """
    if value is None or (isinstance(value, str)
                         and not value.strip()):
        return None
    if isinstance(value, bool):
        raise ValueError("date must be YYYY-MM-DD or epoch seconds")
    if isinstance(value, (int, float)):
        out = float(value)
        if not math.isfinite(out):
            raise ValueError(
                "date must be YYYY-MM-DD or epoch seconds")
        return out
    if not isinstance(value, str):
        raise ValueError("date must be YYYY-MM-DD or epoch seconds")
    text = value.strip()
    try:
        out = float(text)
    except ValueError:
        pass
    else:
        if not math.isfinite(out):
            raise ValueError(
                "date must be YYYY-MM-DD or epoch seconds")
        return out
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).replace(
                tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            "date must be YYYY-MM-DD or epoch seconds") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


_parse_ts = parse_life_ts


def _event_dict(event: dict[str, Any]) -> dict[str, Any]:
    out = dict(event)
    ts = float(out.get("ts") or 0)
    out["date"] = (datetime.fromtimestamp(ts, tz=timezone.utc)
                   .strftime("%Y-%m-%d %H:%M UTC")
                   if out.get("ts") is not None else "")
    return out


class LifeService:
    """Delegating service over :class:`LifeArchive` (owner-only).

    Lazy: constructing the service touches nothing.  Reads over a
    missing store answer empty without creating it; the first
    ``add`` creates ``<home>/data/life.sqlite``.
    """

    def __init__(self, archive: LifeArchive | None = None, *,
                 db_path: str | Path | None = None,
                 context: Any = None, home: Any = None) -> None:
        self._owns = archive is None
        self._archive = archive
        self.store_corrupt = False
        self.store_symlink = False
        self.dropped_rows = 0
        self.quarantined_name: str | None = None
        if archive is not None:
            self.db_path = str(getattr(archive, "db_path",
                                       ":memory:"))
        elif db_path is not None:
            if not isinstance(db_path, (str, os.PathLike)) \
                    or not str(db_path).strip():
                raise ValueError("db_path must be a non-blank path")
            self.db_path = os.path.expanduser(
                os.fspath(db_path).strip())
        else:
            if home is not None and _clean_home(home) is None:
                raise ValueError("home must be a non-blank path")
            self.db_path = str(default_db_path(context, home))

    @property
    def archive(self) -> LifeArchive:
        """The archive, opened for reading (creating nothing)."""
        return self._open(write=False)

    @archive.setter
    def archive(self, value: LifeArchive) -> None:
        self._archive = value

    @classmethod
    def from_context(cls, context: Any = None) -> "LifeService":
        return cls(context=context)

    def close(self) -> None:
        if self._owns and self._archive is not None:
            with contextlib.suppress(Exception):
                self._archive.close()
            self._archive = None

    def __enter__(self) -> "LifeService":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # -- store opening -------------------------------------------------
    def _store_path(self) -> Path | None:
        if self.db_path == ":memory:":
            return None
        return Path(self.db_path)

    def _check_symlink(self) -> bool:
        path = self._store_path()
        if path is None:
            return False
        self.store_symlink = bool(
            path.is_symlink() or path.parent.is_symlink())
        return self.store_symlink

    def _probe_corrupt(self, path: Path) -> bool:
        """True when an existing store cannot be read as the life
        archive.  Read-only probe; bytes left exactly as found."""
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                conn.execute(
                    "SELECT id, source, kind, text, ts, provenance,"
                    " private, created_ts FROM life_events"
                    " LIMIT 1").fetchone()
            finally:
                conn.close()
        except sqlite3.Error:
            return True
        return False

    def _open(self, *, write: bool) -> LifeArchive:
        if self._archive is not None:
            return self._archive
        path = self._store_path()
        if path is None:
            self._archive = LifeArchive(":memory:")
            return self._archive
        if self._check_symlink():
            raise PermissionError(
                "life store is a symlink — refused")
        if not path.exists():
            if not write:
                # Reads create nothing; not cached as the durable
                # archive, so a later add still lands on disk.
                return LifeArchive(":memory:")
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.parent.is_symlink():
                raise PermissionError(
                    "life store is a symlink — refused")
            self._archive = LifeArchive(str(path))
            return self._archive
        if not path.is_file():
            self.store_corrupt = True
            raise LifeStoreUnavailable(
                "life store is damaged — named here, never "
                "silently emptied")
        if self._probe_corrupt(path):
            self.store_corrupt = True
            if not write:
                raise LifeStoreUnavailable(
                    "life store is damaged — named here, never "
                    "silently emptied")
            self._quarantine(path)
            self._archive = LifeArchive(str(path))
            return self._archive
        self.store_corrupt = False
        self._archive = LifeArchive(str(path))
        return self._archive

    def _quarantine(self, path: Path) -> None:
        """Move damaged bytes aside by name; never overwrite them."""
        stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime())
        base = f"{path.name}.corrupt-{stamp}"
        target = path.with_name(base)
        counter = 1
        while target.exists() or target.is_symlink():
            counter += 1
            target = path.with_name(f"{base}-{counter}")
        os.replace(path, target)
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = path.with_name(path.name + suffix)
            if sidecar.exists() and not sidecar.is_symlink():
                os.replace(sidecar,
                           target.with_name(target.name + suffix))
        self.quarantined_name = target.name
        self.store_corrupt = False

    def _sync_dropped(self, archive: LifeArchive) -> None:
        self.dropped_rows = int(
            getattr(archive, "dropped_rows", 0) or 0)

    # -- actions -------------------------------------------------------
    def events(self, kind: str | None = None, *,
               source: str | None = None,
               query: str = "") -> list[dict[str, Any]]:
        """Every event (newest first), optionally filtered — the
        composed query pages over this; no env cap hides rows."""
        if kind is not None and not isinstance(kind, str):
            raise ValueError("kind must be a string")
        if source is not None and not isinstance(source, str):
            raise ValueError("source must be a string")
        if not isinstance(query, str):
            raise ValueError("query must be a string")
        archive = self._open(write=False)
        rows = archive.timeline(
            limit=_UNBOUNDED,
            kind=(kind.strip() or None) if kind else None,
            owner=True)
        self._sync_dropped(archive)
        out = [_event_dict(r) for r in rows]
        if source and source.strip():
            out = [r for r in out
                   if r.get("source") == source.strip()]
        needle = query.strip().lower()
        if needle:
            out = [r for r in out
                   if needle in str(r.get("text", "")).lower()
                   or needle in str(r.get("kind", "")).lower()
                   or needle in str(r.get("source", "")).lower()]
        return out

    def list(self, kind: str | None = None, *,
             limit: int | None = None) -> list[dict[str, Any]]:
        cap = _effective_limit(limit)
        rows = self.events(kind)
        return rows if cap == _UNBOUNDED else rows[:cap]

    def add(self, text: str, *, kind: str = "", source: str = "",
            provenance: str = "", ts: Any = None,
            private: bool = True) -> dict[str, Any]:
        # Validate everything before the store is touched.
        if not isinstance(text, str) or not text.strip():
            raise ValueError("text is required")
        for name, value in (("kind", kind), ("source", source),
                            ("provenance", provenance)):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{name} must be a string")
        if not isinstance(private, bool):
            raise ValueError("private must be a boolean")
        when = parse_life_ts(ts)
        cfg = life_config()
        archive = self._open(write=True)
        event_id = archive.record_event(
            (source or "").strip() or cfg["default_source"],
            (kind or "").strip() or cfg["default_kind"],
            text.strip(), ts=when,
            provenance=provenance or "",
            private=private, owner=True)
        found = self.show(event_id)
        if found is None:  # pragma: no cover - just-written row
            raise LifeStoreUnavailable(
                "life event was recorded but could not be read back")
        return found

    def resolve(self, ref: str) -> dict[str, Any]:
        """Exact id, else unique id-prefix.  Unknown raises
        ``LookupError``; an ambiguous prefix raises ``ValueError``
        — it never silently picks one or reports not-found."""
        if not isinstance(ref, str) or not ref.strip():
            raise ValueError("show needs an event id")
        ref = ref.strip()
        archive = self._open(write=False)
        hit = archive.get(ref, owner=True)
        if hit is not None:
            return _event_dict(hit)
        matches = [e for e in archive.timeline(
            limit=_UNBOUNDED, owner=True)
            if str(e.get("id", "")).startswith(ref)]
        self._sync_dropped(archive)
        if len(matches) == 1:
            return _event_dict(matches[0])
        if not matches:
            raise LookupError("no such life event")
        raise ValueError(
            "that event id prefix matches more than one event — "
            "use the full id")

    def show(self, ref: str) -> dict[str, Any] | None:
        """Exact id, else unique id-prefix, else None (as chat does)."""
        if not isinstance(ref, str) or not ref.strip():
            return None
        try:
            return self.resolve(ref)
        except LookupError:
            return None

    def search(self, query: str, *,
               limit: int | None = None) -> list[dict[str, Any]]:
        cap = _effective_limit(limit)
        rows = self.search_all(query)
        return rows if cap == _UNBOUNDED else rows[:cap]

    def search_all(self, query: str) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("search needs a query")
        archive = self._open(write=False)
        rows = archive.search(query.strip(), owner=True)
        self._sync_dropped(archive)
        return [_event_dict(r) for r in rows]

    def status(self) -> dict[str, Any]:
        path = self._store_path()
        store_exists = bool(path is not None and path.is_file()
                            and not path.is_symlink())
        base: dict[str, Any] = {
            "ok": True,
            # Store name only — no filesystem path echoed.
            "store": ("data/life.sqlite" if path is not None
                      else ":memory:"),
            "store_exists": store_exists,
            "store_corrupt": False,
            "store_symlink": self._check_symlink(),
            "dropped_rows": self.dropped_rows,
            "quarantined": self.quarantined_name,
            "append_only": True,
            "config": life_config(),
        }
        if base["store_symlink"]:
            return {**base, "total": None, "by_kind": {},
                    "by_source": {}, "newest": None, "oldest": None}
        try:
            rows = self.events()
        except LifeStoreUnavailable:
            return {**base, "store_corrupt": True, "total": None,
                    "by_kind": {}, "by_source": {},
                    "newest": None, "oldest": None}
        by_kind: dict[str, int] = {}
        by_source: dict[str, int] = {}
        for r in rows:
            by_kind[r.get("kind", "")] = \
                by_kind.get(r.get("kind", ""), 0) + 1
            by_source[r.get("source", "")] = \
                by_source.get(r.get("source", ""), 0) + 1
        return {
            **base,
            "store_corrupt": self.store_corrupt,
            "dropped_rows": self.dropped_rows,
            "total": len(rows),
            "by_kind": by_kind,
            "by_source": by_source,
            "newest": rows[0]["date"] if rows else None,
            "oldest": rows[-1]["date"] if rows else None,
        }


# ── designed rendering ───────────────────────────────────────────────

def event_buttons(events: list[dict[str, Any]]) -> list[dict[str, str]]:
    buttons = [
        {"label": f"📖 {e.get('kind', 'event')} · {e.get('date', '')}",
         "command": f"/life show {e['id']}"}
        for e in events if e.get("id")
    ]
    buttons.append({"label": "🕰️ Timeline", "command": "/life list"})
    return buttons


def render_life_events(events: list[dict[str, Any]], *,
                       title: str = "life events") -> str:
    """Framed, designed list; each command individually copyable."""
    lines = ["╭─ 🕰️ ─────────────────────────────",
             f"│ {title} ({len(events)})",
             "├──────────────────────────────────"]
    if not events:
        lines.append("│ no events yet")
        lines.append("│ record one: `/life add milestone | "
                     "shipped the build`")
    for e in events:
        lines.append(f"│  {e.get('date', '')} — {e.get('kind', '')} — "
                     f"{e.get('text', '')}")
        meta = []
        if e.get("source"):
            meta.append(f"source: {e['source']}")
        if e.get("provenance"):
            meta.append(f"provenance: {e['provenance']}")
        suffix = f" ({', '.join(meta)})" if meta else ""
        lines.append(f"│     {suffix.strip()}  show: "
                     f"`/life show {e['id']}`".rstrip())
    lines.append("├──────────────────────────────────")
    lines.append("│ `/life list` · `/life search <query>` · "
                 "`/life add <kind> | <text>`")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def render_life_status(status: dict[str, Any]) -> str:
    cfg = status["config"]
    kinds = ", ".join(f"{k}×{v}" for k, v in
                      sorted(status["by_kind"].items())) or "—"
    total = status["total"]
    lines = ["╭─ 🕰️ ─────────────────────────────",
             "│ life archive — status (append-only)",
             "├──────────────────────────────────",
             f"│ events: {'damaged store' if total is None else total}"
             f" · kinds: {kinds}",
             f"│ span: {status['oldest'] or '—'} → "
             f"{status['newest'] or '—'}",
             f"│ store: {status['store']}",
             f"│ result cap: {cfg['max_results'] or 'unlimited'}",
             "├──────────────────────────────────",
             "│ `/life list` · `/life search <query>`",
             "╰──────────────────────────────────"]
    return "\n".join(lines)
