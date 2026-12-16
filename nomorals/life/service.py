"""Life standalone service — one front door over LifeArchive.

Chat ``/life`` (``agents/partner/runtime_reach.py``) already existed;
this layer is what the brain tool
(``nomorals/tools/life_standalone.py``) and the console (``nm life``)
share, over the same durable store (``<home>/data/life.sqlite``).
It delegates to the existing archive — no second store. Append-only
by design: there is deliberately no delete action here either, and
owner-only stays enforced by ``archive.py``.

Configuration (all user-configurable, no hard caps):

* ``NM_LIFE_MAX_RESULTS`` — result cap for list/search; ``0`` (the
  default) = unlimited. (The archive's own ``timeline(limit=50)``
  default is a caller default, not a cap: this service passes an
  unbounded limit unless a cap is configured or requested.)
* ``NM_LIFE_DEFAULT_KIND`` / ``NM_LIFE_DEFAULT_SOURCE`` — defaults
  for ``add`` when the caller omits them (``"event"`` / ``"chat"``).

Stdlib + sibling imports only (life is layer L2), plus the leaf
``core.limits`` cap registry.
"""

from __future__ import annotations

import contextlib
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from .archive import LifeArchive

__all__ = [
    "LifeService",
    "event_buttons",
    "life_config",
    "render_life_events",
    "render_life_status",
]

#: Passed to timeline() when no cap applies — SQLite treats a huge
#: LIMIT as "all rows"; the archive has no internal ceiling.
_UNBOUNDED = 10 ** 18


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return default


# Registration only (slice 33): life_config() already reads this
# knob at call time; 0 (the default) = show every life event.
register_cap("NM_LIFE_MAX_RESULTS", 0, area="life",
             what="most life events shown (0 = unlimited)")


def life_config() -> dict[str, Any]:
    """Effective life-archive configuration (env over defaults)."""
    return {
        "max_results": max(0, _env_int("NM_LIFE_MAX_RESULTS", 0)),
        "default_kind": (os.environ.get("NM_LIFE_DEFAULT_KIND")
                         or "event").strip() or "event",
        "default_source": (os.environ.get("NM_LIFE_DEFAULT_SOURCE")
                           or "chat").strip() or "chat",
    }


def _effective_limit(limit: int | None) -> int:
    """Explicit limit, else env cap; 0 anywhere = unlimited."""
    if limit is not None:
        return _UNBOUNDED if int(limit) <= 0 else int(limit)
    cap = life_config()["max_results"]
    return _UNBOUNDED if cap <= 0 else cap


def _home_of(context: Any = None, home: Any = None) -> Path | None:
    if home:
        return Path(os.path.expanduser(str(home)))
    settings = getattr(context, "settings", None) if context is not None else None
    for attr in ("home_path", "home", "workspace_dir"):
        value = getattr(settings, attr, None)
        if value:
            return Path(os.path.expanduser(str(value)))
    env_home = os.environ.get("NM_HOME")
    if env_home:
        return Path(os.path.expanduser(env_home))
    return None


def default_db_path(context: Any = None, home: Any = None) -> Path:
    base = _home_of(context, home) or Path.cwd()
    return base / "data" / "life.sqlite"


def _parse_ts(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        raise ValueError(
            f"date must be YYYY-MM-DD or epoch seconds — got {text!r}"
        ) from None


def _event_dict(event: dict[str, Any]) -> dict[str, Any]:
    out = dict(event)
    ts = float(out.get("ts") or 0)
    out["date"] = (datetime.fromtimestamp(ts, tz=timezone.utc)
                   .strftime("%Y-%m-%d %H:%M UTC") if ts else "")
    return out


class LifeService:
    """Delegating service over :class:`LifeArchive` (owner-only)."""

    def __init__(self, archive: LifeArchive | None = None, *,
                 db_path: str | Path | None = None,
                 context: Any = None, home: Any = None) -> None:
        self._owns = archive is None
        if archive is not None:
            self.archive = archive
            self.db_path = getattr(archive, "db_path", ":memory:")
        else:
            path = Path(db_path) if db_path else default_db_path(context, home)
            if str(path) != ":memory:":
                path.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(path)
            self.archive = LifeArchive(self.db_path)

    @classmethod
    def from_context(cls, context: Any = None) -> "LifeService":
        return cls(context=context)

    def close(self) -> None:
        if self._owns:
            with contextlib.suppress(Exception):
                self.archive.close()

    def __enter__(self) -> "LifeService":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # -- actions -------------------------------------------------------
    def list(self, kind: str | None = None, *,
             limit: int | None = None) -> list[dict[str, Any]]:
        rows = self.archive.timeline(
            limit=_effective_limit(limit),
            kind=(kind or None), owner=True)
        return [_event_dict(r) for r in rows]

    def add(self, text: str, *, kind: str = "", source: str = "",
            provenance: str = "", ts: Any = None,
            private: bool = True) -> dict[str, Any]:
        cfg = life_config()
        event_id = self.archive.record_event(
            (source or cfg["default_source"]).strip(),
            (kind or cfg["default_kind"]).strip(),
            text, ts=_parse_ts(ts), provenance=provenance or "",
            private=bool(private), owner=True)
        found = self.show(event_id)
        return found or {"id": event_id, "kind": kind, "text": text}

    def show(self, ref: str) -> dict[str, Any] | None:
        """Exact id, else unique id-prefix, else None (as chat does)."""
        ref = (ref or "").strip()
        if not ref:
            return None
        hit = self.archive.get(ref, owner=True)
        if hit is not None:
            return _event_dict(hit)
        matches = [e for e in self.archive.timeline(
            limit=_UNBOUNDED, owner=True)
            if str(e.get("id", "")).startswith(ref)]
        return _event_dict(matches[0]) if len(matches) == 1 else None

    def search(self, query: str, *,
               limit: int | None = None) -> list[dict[str, Any]]:
        rows = self.archive.search(query or "", owner=True)
        cap = _effective_limit(limit)
        if cap != _UNBOUNDED:
            rows = rows[:cap]
        return [_event_dict(r) for r in rows]

    def status(self) -> dict[str, Any]:
        rows = self.list(limit=0)
        by_kind: dict[str, int] = {}
        by_source: dict[str, int] = {}
        for r in rows:
            by_kind[r.get("kind", "")] = by_kind.get(r.get("kind", ""), 0) + 1
            by_source[r.get("source", "")] = (
                by_source.get(r.get("source", ""), 0) + 1)
        return {
            "ok": True,
            "store": self.db_path,
            "total": len(rows),
            "by_kind": by_kind,
            "by_source": by_source,
            "newest": rows[0]["date"] if rows else None,
            "oldest": rows[-1]["date"] if rows else None,
            "append_only": True,
            "config": life_config(),
        }


# ── designed rendering ───────────────────────────────────────────────

def event_buttons(events: list[dict[str, Any]]) -> list[dict[str, str]]:
    buttons = [
        {"label": f"📖 {e.get('kind', 'event')} · {e.get('date', '')}",
         "command": f"/life show {e['id']}"}
        for e in events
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
    lines = ["╭─ 🕰️ ─────────────────────────────",
             "│ life archive — status (append-only)",
             "├──────────────────────────────────",
             f"│ events: {status['total']} · kinds: {kinds}",
             f"│ span: {status['oldest'] or '—'} → "
             f"{status['newest'] or '—'}",
             f"│ store: {status['store']}",
             f"│ result cap: {cfg['max_results'] or 'unlimited'}",
             "├──────────────────────────────────",
             "│ `/life list` · `/life search <query>`",
             "╰──────────────────────────────────"]
    return "\n".join(lines)

