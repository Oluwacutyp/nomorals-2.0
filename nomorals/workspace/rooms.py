"""Project rooms — persistent per-goal workspaces (Prompt 05).

Every goal/project gets a **room**: a directory under
``<workspace>/rooms/<slug>/`` plus a DB row, where ALL of its context
lives — plan, progress, files, scratch work, logs, decisions.  Entering a
room rehydrates from ``ROOM.md`` alone, so Devon never loses its place
across sessions.

Layout::

    rooms/<slug>/
      ROOM.md    # auto-maintained: title, status, step, blockers, decisions
      plan.md    # the decomposed plan
      files/     # deliverables and working documents
      scratch/   # throwaway experiments (safe to clean)
      logs/      # per-step execution logs
      inbox/     # drop-ins for this room (Prompt 06 inbox, room-scoped)

``ROOM.md`` carries a fenced ``state`` JSON block — that is the rehydration
contract: a fresh ``RoomManager`` on the same root can resume the room from
the file alone.  The ``rooms`` DB table is an index (list/search/linked
lookups); on ``enter()`` a missing row is rebuilt from ``ROOM.md``.

Security: :class:`RoomContext.path` is a sandbox boundary.  Every resolved
path is verified to stay inside the room root (symlinks resolved first);
any escape raises :class:`RoomEscapeError`.  All text written to logs and
``ROOM.md`` passes through :func:`redact_secrets` first.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..core.errors import ToolError
from ..core.ids import new_short_id
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..scheduler.ensure import ensure_job
from .inbox import redact_secrets

_log = get_logger(__name__)

ROOM_KINDS = ("goal", "project", "ad_hoc")
ROOM_STATUSES = ("active", "paused", "archived")

#: Obsidian-style room templates: seeded plan + state per room flavor.
#: Explicit ``create()`` args always win over the template.
ROOM_TEMPLATES: dict[str, dict[str, Any]] = {
    "meeting": {
        "kind": "ad_hoc",
        "plan": ["Attendees + agenda", "Notes", "Action items with owners",
                 "Follow-ups scheduled"],
        "state": {"current_step": "collect agenda"},
    },
    "research": {
        "kind": "ad_hoc",
        "plan": ["Define the question", "Gather sources", "Synthesize",
                 "Write up findings"],
        "state": {"current_step": "define the question", "sources": []},
    },
    "build": {
        "kind": "project",
        "plan": ["Scope + acceptance criteria", "Implement", "Test",
                 "Ship + demo"],
        "state": {"current_step": "scope"},
    },
    "goal": {
        "kind": "goal",
        "plan": ["Define what done looks like", "First milestone",
                 "Weekly check-in"],
        "state": {"current_step": "define done"},
    },
    "learning": {
        "kind": "ad_hoc",
        "plan": ["What I want to understand", "Key sources", "Notes + insights",
                 "Teach-back summary"],
        "state": {"current_step": "frame the question"},
    },
}

#: Filesystem-safe slug length cap. Registered cap (slice 30);
#: 0 = no truncation (the full slugified title is the slug).
_MAX_SLUG = register_cap(
    "NM_WORKSPACE_ROOM_MAX_SLUG", 60, area="workspace",
    what="most chars in a room slug (0 = unlimited)")
#: Most chars of a room title stored on create (was an inline
#: ``[:200]`` literal). Registered cap (slice 31); 0 = store the
#: whole title.
_MAX_TITLE_CHARS = register_cap(
    "NM_WORKSPACE_ROOM_MAX_TITLE_CHARS", 200, area="workspace",
    what="most chars of a room title stored on create (0 = unlimited)")
#: Decision-log tail kept per room — configurable via
#: NM_WORKSPACE_ROOM_MAX_DECISIONS, 0 = unlimited.
#: Registered cap (slice 30); the resolver below already reads the
#: env at call time — registration only, behaviour unchanged.
_MAX_DECISIONS = register_cap(
    "NM_WORKSPACE_ROOM_MAX_DECISIONS", 100, area="workspace",
    what="most decisions kept per room log (0 = unlimited)")


def max_decisions() -> int:
    """Configured room decision-log ceiling (0 = unlimited)."""
    import os as _os

    try:
        return max(0, int(_os.environ.get(
            "NM_WORKSPACE_ROOM_MAX_DECISIONS", "100") or 0))
    except ValueError:
        return _MAX_DECISIONS
_STATE_FENCE = "```json"


class RoomEscapeError(Exception):
    """Raised when a room path resolves outside the room root."""


def slugify(title: str) -> str:
    """Filesystem-safe slug: lowercase, dashes, max 60 chars."""
    s = (title or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    s = re.sub(r"-{2,}", "-", s)
    # 0 = unlimited: a bare s[:0] would empty every slug and force
    # the room-<id> fallback.
    truncated = s if not _MAX_SLUG else s[:_MAX_SLUG]
    return (truncated.rstrip("-") or f"room-{new_short_id()[:8]}")


def _utcnow() -> float:
    return time.time()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).isoformat()


# ── Room record ────────────────────────────────────────────────────────────


@dataclass
class Room:
    id: str
    slug: str
    kind: str = "ad_hoc"
    linked_id: str = ""
    title: str = ""
    status: str = "active"
    created_at: float = 0.0
    last_entered_at: float = 0.0
    updated_at: float = 0.0
    state: dict[str, Any] = field(default_factory=dict)

    @property
    def current_step(self) -> str:
        return str(self.state.get("current_step") or "")

    @property
    def blockers(self) -> list[str]:
        b = self.state.get("blockers") or []
        return [str(x) for x in b] if isinstance(b, list) else []

    @property
    def dirty(self) -> bool:
        return bool(self.state.get("dirty"))

    @property
    def decisions(self) -> list[dict[str, Any]]:
        d = self.state.get("decisions") or []
        return list(d) if isinstance(d, list) else []

    @property
    def tags(self) -> list[str]:
        t = self.state.get("tags") or []
        return sorted({str(x) for x in t}) if isinstance(t, list) else []

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "slug": self.slug, "kind": self.kind,
            "linked_id": self.linked_id, "title": self.title,
            "status": self.status, "created_at": self.created_at,
            "last_entered_at": self.last_entered_at,
            "updated_at": self.updated_at,
            "current_step": self.current_step,
            "blockers": self.blockers, "dirty": self.dirty,
            "decisions": self.decisions, "tags": self.tags,
        }


# ── ROOM.md render / parse ────────────────────────────────────────────────


def _render_room_md(room: Room, links: list[str]) -> str:
    st = room.state
    linked = f"{room.kind}:{room.linked_id}" if room.linked_id else "none"
    tags = " ".join(f"#{t}" for t in room.tags) or "none"
    decisions = room.decisions
    if decisions:
        dec_lines = "\n".join(
            f"- [{d.get('at', '?')}] {d.get('decision', '')}"
            + (f" — {d.get('rationale', '')}" if d.get("rationale") else "")
            for d in decisions[-20:]
        )
    else:
        dec_lines = "(none)"
    blockers = room.blockers
    blk_lines = "\n".join(f"- {b}" for b in blockers) if blockers else "(none)"
    link_lines = "\n".join(f"- {s}" for s in links) if links else "(none)"
    # state goes through redaction before it ever touches disk
    state_json = redact_secrets(json.dumps(st, indent=2, default=str))
    body = f"""# Room: {redact_secrets(room.title)}

slug: {room.slug}
kind: {room.kind}
linked: {linked}
status: {room.status}
tags: {tags}
created: {_iso(room.created_at)}
last_entered: {_iso(room.last_entered_at) if room.last_entered_at else "(never)"}

## Current step
{redact_secrets(room.current_step) or "(none)"}

## Blockers
{redact_secrets(blk_lines)}

## Decisions
{redact_secrets(dec_lines)}

## Links
{link_lines}

## State
{_STATE_FENCE}
{state_json}
```
"""
    return body


_STATE_RE = re.compile(r"## State\s+```json\s*\n(.*?)\n```", re.DOTALL)


def _parse_room_md(text: str) -> dict[str, Any]:
    """Extract the state dict from a ROOM.md file.  {} when absent."""
    m = _STATE_RE.search(text or "")
    if not m:
        return {}
    try:
        st = json.loads(m.group(1))
        return st if isinstance(st, dict) else {}
    except (json.JSONDecodeError, ValueError):
        return {}


def _parse_room_header(text: str) -> dict[str, str]:
    """Best-effort parse of the ROOM.md header fields (for rehydration)."""
    out: dict[str, str] = {}
    for key in ("slug", "kind", "linked", "status", "title", "tags"):
        m = re.search(rf"^{key}:\s*(.+)$", text or "", re.MULTILINE)
        if m:
            out[key] = m.group(1).strip()
    m = re.search(r"^# Room:\s*(.+)$", text or "", re.MULTILINE)
    if m:
        out["title"] = m.group(1).strip()
    return out


# ── RoomContext: the agent's handle inside a room ───────────────────────────


class RoomContext:
    """What an agent works with while inside a room.

    Usable as a context manager::

        with manager.enter(slug) as ctx:
            out = ctx.path("files", "report.md")
            out.write_text("...")
            ctx.log("step-1", "done", {"words": 1200})
            ctx.decide("use sqlite", "simpler than postgres for this")
            ctx.checkpoint("step 1 complete")

    Exiting the ``with`` block checkpoints automatically.
    """

    def __init__(self, manager: RoomManager, room: Room) -> None:
        self._manager = manager
        self._room = room
        # resolved once: the sandbox root every path is checked against
        self._dir = (manager.rooms_dir / room.slug).resolve()
        self._closed = False

    @property
    def room(self) -> Room:
        return self._room

    @property
    def slug(self) -> str:
        return self._room.slug

    # -- sandbox -----------------------------------------------------------
    def path(self, *parts: str) -> Path:
        """Resolve ``parts`` INSIDE the room.

        Raises :class:`RoomEscapeError` on any escape attempt: ``..``,
        absolute paths, or symlinks (inside or outside the room) that
        resolve outside the room root.
        """
        for p in parts:
            if not p:
                continue
            if os.path.isabs(p):
                raise RoomEscapeError(
                    f"absolute path rejected in room {self._room.slug}: {p!r}")
            # a part that is exactly ".." or starts with "../" is rejected
            # early for a clear error; the resolve() check below is the
            # real boundary (it also catches symlink tricks)
            segs = Path(p).parts
            if any(s == ".." for s in segs):
                raise RoomEscapeError(
                    f"parent traversal rejected in room {self._room.slug}: "
                    f"{p!r}")
        target = (self._dir.joinpath(*[p for p in parts if p])).resolve()
        if target != self._dir and self._dir not in target.parents:
            raise RoomEscapeError(
                f"path escapes room {self._room.slug}: "
                f"{os.path.join(*parts)!r}")
        return target

    def mkdir(self, *parts: str) -> Path:
        """``path()`` + create the directory (still sandboxed)."""
        p = self.path(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return p

    # -- logging / decisions ------------------------------------------------
    def log(self, step: str, event: str, data: Any = None) -> None:
        """Append a JSON-lines entry to the room's activity log."""
        entry = {
            "ts": _utcnow(), "at": _iso(_utcnow()),
            "step": redact_secrets(str(step))[:120],
            "event": redact_secrets(str(event))[:120],
            "data": redact_secrets(
                json.dumps(data, default=str)[:4000]
                if data is not None else ""),
        }
        log_file = self._dir / "logs" / "activity.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with open(log_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")

    def decide(self, decision: str, rationale: str = "") -> None:
        """Record a decision in ROOM.md and in state (redacted, capped)."""
        now = _utcnow()
        self._room.state.setdefault("decisions", []).append({
            "at": _iso(now), "ts": now,
            "decision": redact_secrets(decision)[:500],
            "rationale": redact_secrets(rationale)[:500],
        })
        # cap the log; ROOM.md renders the tail (0 = unlimited)
        _cap = max_decisions()
        if _cap:
            self._room.state["decisions"] = self._room.state[
                "decisions"][-_cap:]
        self.log("room", "decision", {"decision": decision})
        self._manager._write_room_md(self._room)  # noqa: SLF001

    def set_step(self, step: str) -> None:
        """Update the room's current step (and ROOM.md)."""
        self._room.state["current_step"] = redact_secrets(step)[:500]
        self._manager._write_room_md(self._room)  # noqa: SLF001

    def add_blocker(self, blocker: str) -> None:
        """Flag a blocker — rooms with blockers are skipped by tick()."""
        blockers = self._room.state.setdefault("blockers", [])
        b = redact_secrets(blocker)[:300]
        if b not in blockers:
            blockers.append(b)
        self.log("room", "blocker", {"blocker": blocker})
        self._manager._write_room_md(self._room)  # noqa: SLF001

    def clear_blockers(self) -> None:
        self._room.state["blockers"] = []
        self.log("room", "blockers_cleared", {})
        self._manager._write_room_md(self._room)  # noqa: SLF001

    def read_log(self, limit: int = 20) -> list[dict[str, Any]]:
        """Tail of the room's activity log, newest last.  Pure read."""
        entries: list[dict[str, Any]] = []
        log_file = self._dir / "logs" / "activity.log"
        try:
            if not log_file.is_file():
                return entries
            lines = log_file.read_text(
                encoding="utf-8").strip().split("\n")
            for line in lines[-max(1, limit):]:
                try:
                    entries.append(json.loads(line))
                except (json.JSONDecodeError, ValueError):
                    continue
        except OSError:  # noqa: BLE001 — missing log is not an error
            pass
        return entries

    # -- persistence ---------------------------------------------------------
    def checkpoint(self, summary: str = "") -> None:
        """Persist full state NOW: clear the dirty flag, write ROOM.md+DB."""
        if summary:
            self._room.state["last_checkpoint"] = redact_secrets(summary)[:300]
            self._room.state["last_checkpoint_at"] = _utcnow()
        self._room.state["dirty"] = False
        self._manager._persist(self._room)  # noqa: SLF001

    # -- context manager ------------------------------------------------------
    def __enter__(self) -> RoomContext:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        # exiting checkpoints — even on exception, so the room is never
        # left dirty-without-a-trace; the exception still propagates
        try:
            if exc_type is not None:
                self.log("room", "exit_with_error",
                         {"error": f"{exc_type.__name__}: {exc}"})
                # an errored session stays dirty: it needs reconciliation,
                # not a clean bill of health
                self._room.state["dirty"] = True
                self._manager._persist(self._room)  # noqa: SLF001
            else:
                self.checkpoint("session exit")
        finally:
            self._closed = True

    def close(self) -> None:
        """Explicit close outside a ``with`` block (checkpoints)."""
        if not self._closed:
            self.__exit__(None, None, None)


# ── RoomManager ─────────────────────────────────────────────────────────────


class RoomManager:
    """Owns rooms: creation, entry/exit, persistence, tick, search.

    ``root`` is the workspace root (``context.settings.workspace_dir``);
    rooms live at ``<root>/rooms/<slug>/``.  ``db`` is Devon's Database
    (migration 56 creates the tables; the manager also creates them
    ``IF NOT EXISTS`` defensively).
    """

    def __init__(self, root: str | os.PathLike[str], db: Any = None) -> None:
        self.root = Path(root).resolve()
        self.rooms_dir = self.root / "rooms"
        self.rooms_dir.mkdir(parents=True, exist_ok=True)
        self.db = db
        self._lock = threading.RLock()
        if db is not None:
            self._ensure_tables()

    # -- schema ----------------------------------------------------------------
    def _ensure_tables(self) -> None:
        assert self.db is not None
        self.db.execute_statements(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                id              TEXT PRIMARY KEY,
                slug            TEXT NOT NULL UNIQUE,
                kind            TEXT NOT NULL DEFAULT 'ad_hoc',
                linked_id       TEXT NOT NULL DEFAULT '',
                title           TEXT NOT NULL DEFAULT '',
                status          TEXT NOT NULL DEFAULT 'active',
                created_at      REAL NOT NULL DEFAULT 0,
                last_entered_at REAL NOT NULL DEFAULT 0,
                updated_at      REAL NOT NULL DEFAULT 0,
                state_json      TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_rooms_linked
                ON rooms(kind, linked_id);
            CREATE INDEX IF NOT EXISTS idx_rooms_status ON rooms(status);
            CREATE TABLE IF NOT EXISTS room_links (
                slug_a     TEXT NOT NULL,
                slug_b     TEXT NOT NULL,
                created_at REAL NOT NULL DEFAULT 0,
                PRIMARY KEY (slug_a, slug_b)
            );
            """)

    # -- RoomProvider protocol (lets this replace FilesystemRooms) ------------
    def inbox_path(self, slug: str) -> Path | None:
        room = self.get(slug)
        if room is None:
            return None
        p = self.rooms_dir / room.slug / "inbox"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def files_path(self, slug: str) -> Path | None:
        room = self.get(slug)
        if room is None:
            return None
        p = self.rooms_dir / room.slug / "files"
        p.mkdir(parents=True, exist_ok=True)
        return p

    # -- create ------------------------------------------------------------------
    def create(self, title: str, kind: str | None = None,
               linked_id: str = "", plan: list[str] | None = None,
               state: dict[str, Any] | None = None,
               template: str = "", tags: list[str] | None = None) -> Room:
        """Create a room: DB row + directory layout + ROOM.md + plan.md.

        ``template`` seeds kind/plan/state from :data:`ROOM_TEMPLATES`
        ("meeting" | "research" | "build" | "goal" | "learning") —
        explicit args always win.  ``tags`` are stored in state and are
        searchable.
        """
        tpl = ROOM_TEMPLATES.get((template or "").lower(), {})
        # explicit kind wins; otherwise the template's; else ad_hoc
        kind = kind or str(tpl.get("kind", "")) or "ad_hoc"
        if kind not in ROOM_KINDS:
            raise ValueError(f"bad room kind: {kind!r}")
        seed_plan = list(tpl.get("plan", [])) if plan is None else plan
        seed_state: dict[str, Any] = dict(tpl.get("state", {}))
        seed_state.update(state or {})
        tag_list = sorted({t.strip().lower() for t in (tags or [])
                           if t and t.strip()})
        if tag_list:
            seed_state["tags"] = sorted(set(seed_state.get("tags", []))
                                        | set(tag_list))
        base = slugify(title)
        slug = base
        with self._lock:
            n = 2
            while self._slug_taken(slug):
                suffix = f"-{n}"
                # 0 = unlimited: a bare base[:0 - len(suffix)] would
                # chop the tail instead of appending the suffix.
                slug = (base + suffix if not _MAX_SLUG else
                        base[:_MAX_SLUG - len(suffix)] + suffix)
                n += 1
            now = _utcnow()
            room = Room(
                id=new_short_id("room"), slug=slug, kind=kind,
                linked_id=linked_id or "",
                title=((title or "").strip()[:_MAX_TITLE_CHARS]
                       if _MAX_TITLE_CHARS else (title or "").strip()),
                status="active", created_at=now, last_entered_at=0.0,
                updated_at=now,
                state={"current_step": "", "blockers": [],
                       "decisions": [], "dirty": False,
                       **seed_state},
            )
            room_dir = self.rooms_dir / slug
            for sub in ("files", "scratch", "logs", "inbox"):
                (room_dir / sub).mkdir(parents=True, exist_ok=True)
            plan_text = "\n".join(
                f"{i + 1}. {redact_secrets(str(s))[:400]}"
                for i, s in enumerate(seed_plan or [])) or "(no plan yet)"
            (room_dir / "plan.md").write_text(
                f"# Plan: {redact_secrets(room.title)}\n\n{plan_text}\n",
                encoding="utf-8")
            self._write_room_md(room)
            self._persist(room)
            _log.info("room created: %s (%s)", slug, kind)
            return room

    def _slug_taken(self, slug: str) -> bool:
        if (self.rooms_dir / slug).exists():
            return True
        if self.db is None:
            return False
        try:
            rows = self.db.query_rows(
                "SELECT 1 FROM rooms WHERE slug=? LIMIT 1", (slug,))
            return bool(rows)
        except Exception:  # noqa: BLE001 — table may not exist yet
            return False

    # -- read --------------------------------------------------------------------
    def _row_to_room(self, row: Any) -> Room:
        d = dict(row) if not isinstance(row, dict) else row
        try:
            state = json.loads(d.get("state_json") or "{}")
        except (json.JSONDecodeError, ValueError):
            state = {}
        if not isinstance(state, dict):
            state = {}
        return Room(
            id=str(d.get("id") or ""), slug=str(d.get("slug") or ""),
            kind=str(d.get("kind") or "ad_hoc"),
            linked_id=str(d.get("linked_id") or ""),
            title=str(d.get("title") or ""),
            status=str(d.get("status") or "active"),
            created_at=float(d.get("created_at") or 0),
            last_entered_at=float(d.get("last_entered_at") or 0),
            updated_at=float(d.get("updated_at") or 0),
            state=state,
        )

    def get(self, slug: str) -> Room | None:
        if self.db is None:
            return None
        try:
            rows = self.db.query_rows(
                "SELECT * FROM rooms WHERE slug=? LIMIT 1", (slug,))
        except Exception:  # noqa: BLE001
            return None
        return self._row_to_room(rows[0]) if rows else None

    def get_by_linked(self, kind: str, linked_id: str) -> Room | None:
        if self.db is None or not linked_id:
            return None
        try:
            rows = self.db.query_rows(
                "SELECT * FROM rooms WHERE kind=? AND linked_id=? LIMIT 1",
                (kind, linked_id))
        except Exception as exc:  # noqa: BLE001
            # a failed read is NOT "no linked room": callers auto-create
            # a room on None, so swallowing this would duplicate rooms.
            # Surface it — every production caller already guards this
            # call (records / logs) and treats a raise as "cannot tell".
            _log.warning("room get_by_linked failed for %s/%s: %s",
                         kind, linked_id, exc)
            raise
        return self._row_to_room(rows[0]) if rows else None

    def list(self, status: str = "") -> list[Room] | None:
        """All rooms (optionally filtered by status), newest first.

        Returns ``None`` when the room store could not be read — a DB
        failure is NOT "no rooms": consumers must treat None as
        "unavailable" and must not render it as an empty estate.
        A genuinely empty store returns ``[]``.
        """
        if self.db is None:
            return []
        try:
            if status:
                rows = self.db.query_rows(
                    "SELECT * FROM rooms WHERE status=? ORDER BY updated_at DESC",
                    (status,))
            else:
                rows = self.db.query_rows(
                    "SELECT * FROM rooms ORDER BY updated_at DESC")
        except Exception as exc:  # noqa: BLE001
            _log.warning("room list failed: %s", exc)
            return None
        return [self._row_to_room(r) for r in rows]

    # -- enter / exit --------------------------------------------------------------
    def enter(self, slug: str) -> RoomContext:
        """Enter a room, returning its context.

        Rehydration: if the DB row is missing but ``ROOM.md`` exists on
        disk, the room is rebuilt from the file alone (the rehydration
        contract).  A room whose state is ``dirty`` is reconciled from
        its logs and flagged — never silently resumed mid-step.
        """
        with self._lock:
            room = self.get(slug)
            if room is None:
                room = self._rehydrate_from_disk(slug)
            if room is None:
                raise KeyError(f"no room {slug!r}")
            if room.dirty:
                self._reconcile_dirty(room)
            room.state["dirty"] = True
            room.last_entered_at = _utcnow()
            room.updated_at = room.last_entered_at
            self._persist(room)
            return RoomContext(self, room)

    def _rehydrate_from_disk(self, slug: str) -> Room | None:
        room_md = self.rooms_dir / slug / "ROOM.md"
        if not room_md.is_file():
            return None
        try:
            text = room_md.read_text(encoding="utf-8")
        except OSError:
            return None
        header = _parse_room_header(text)
        state = _parse_room_md(text)
        linked = header.get("linked", "none")
        kind, _, linked_id = linked.partition(":")
        if kind not in ROOM_KINDS:
            kind = "ad_hoc"
            linked_id = ""
        tags = [t.lstrip("#") for t in header.get("tags", "").split()
                if t.lstrip("#") and t != "none"]
        if tags and not state.get("tags"):
            state["tags"] = sorted(set(tags))
        room = Room(
            id=new_short_id("room"), slug=slug, kind=kind,
            linked_id=linked_id if linked_id != "none" else "",
            title=header.get("title", slug),
            status=header.get("status", "active")
            if header.get("status") in ROOM_STATUSES else "active",
            created_at=_utcnow(), state=state or {
                "current_step": "", "blockers": [], "decisions": [],
                "dirty": False},
        )
        self._persist(room)
        _log.warning("room %s rehydrated from ROOM.md (DB row was missing)",
                     slug)
        return room

    def _reconcile_dirty(self, room: Room) -> None:
        """A dirty room exited without checkpoint — reconcile, don't resume.

        Reads the tail of the activity log to report where it stopped,
        keeps ``dirty`` set until an explicit checkpoint, and records the
        event so the morning briefing can flag it.
        """
        tail: list[str] = []
        log_file = self.rooms_dir / room.slug / "logs" / "activity.log"
        try:
            if log_file.is_file():
                lines = log_file.read_text(
                    encoding="utf-8").strip().split("\n")
                for line in lines[-5:]:
                    try:
                        e = json.loads(line)
                        tail.append(
                            f"{e.get('at', '?')} {e.get('step')}: "
                            f"{e.get('event')}")
                    except (json.JSONDecodeError, ValueError):
                        continue
        except OSError:  # noqa: E103 - dirty-room recovery is best-effort; missing log is expected
            pass
        room.state["dirty_reconciled_at"] = _utcnow()
        room.state["dirty_tail"] = tail
        room.state.setdefault("blockers", [])
        note = ("recovered from unclean exit — review before continuing")
        if note not in room.state["blockers"]:
            room.state["blockers"].append(note)
        _log.warning("room %s was dirty; reconciled from logs (%d entries)",
                     room.slug, len(tail))

    # -- persistence -----------------------------------------------------------------
    def _room_links(self, slug: str) -> list[str]:
        if self.db is None:
            return []
        try:
            rows = self.db.query_rows(
                "SELECT slug_b AS other FROM room_links WHERE slug_a=? "
                "UNION SELECT slug_a AS other FROM room_links WHERE slug_b=?",
                (slug, slug))
            return sorted({str(r["other"]) for r in rows})
        except Exception:  # noqa: BLE001
            return []

    def _write_room_md(self, room: Room) -> None:
        links = self._room_links(room.slug)
        text = _render_room_md(room, links)
        room_dir = self.rooms_dir / room.slug
        room_dir.mkdir(parents=True, exist_ok=True)
        # atomic: tmp + rename so a crash never leaves half a ROOM.md
        tmp = room_dir / "ROOM.md.tmp"
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, room_dir / "ROOM.md")

    def _persist(self, room: Room) -> None:
        room.updated_at = _utcnow()
        self._write_room_md(room)
        if self.db is None:
            return
        try:
            self.db.execute(
                "INSERT INTO rooms (id, slug, kind, linked_id, title, status,"
                " created_at, last_entered_at, updated_at, state_json)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(slug) DO UPDATE SET"
                " kind=excluded.kind, linked_id=excluded.linked_id,"
                " title=excluded.title, status=excluded.status,"
                " last_entered_at=excluded.last_entered_at,"
                " updated_at=excluded.updated_at,"
                " state_json=excluded.state_json",
                (room.id, room.slug, room.kind, room.linked_id, room.title,
                 room.status, room.created_at, room.last_entered_at,
                 room.updated_at,
                 redact_secrets(json.dumps(room.state, default=str))))
        except Exception as exc:  # noqa: BLE001 — disk is source of truth
            _log.warning("room %s DB persist failed: %s", room.slug, exc)

    # -- lifecycle ----------------------------------------------------------------------
    def archive(self, slug: str) -> Room:
        return self._set_status(slug, "archived")

    def pause(self, slug: str) -> Room:
        return self._set_status(slug, "paused")

    def resume(self, slug: str) -> Room:
        return self._set_status(slug, "active")

    def _set_status(self, slug: str, status: str) -> Room:
        with self._lock:
            room = self.get(slug) or self._rehydrate_from_disk(slug)
            if room is None:
                raise KeyError(f"no room {slug!r}")
            room.status = status
            self._persist(room)
            return room

    def link(self, slug_a: str, slug_b: str) -> dict[str, Any]:
        """Record a read-only cross reference between two rooms."""
        if slug_a == slug_b:
            raise ValueError("cannot link a room to itself")
        with self._lock:
            for s in (slug_a, slug_b):
                if self.get(s) is None and \
                        self._rehydrate_from_disk(s) is None:
                    raise KeyError(f"no room {s!r}")
            if self.db is not None:
                a, b = sorted((slug_a, slug_b))
                try:
                    self.db.execute(
                        "INSERT OR IGNORE INTO room_links "
                        "(slug_a, slug_b, created_at) VALUES (?,?,?)",
                        (a, b, _utcnow()))
                except Exception as exc:  # noqa: BLE001
                    _log.warning("room link persist failed: %s", exc)
            # record in both rooms' ROOM.md
            for s in (slug_a, slug_b):
                room = self.get(s)
                if room is not None:
                    self._write_room_md(room)
            return {"linked": [slug_a, slug_b]}

    # -- tags --------------------------------------------------------------------
    def tag(self, slug: str, *tags: str) -> Room:
        """Add tags to a room (searchable, rendered on cards)."""
        with self._lock:
            room = self.get(slug) or self._rehydrate_from_disk(slug)
            if room is None:
                raise KeyError(f"no room {slug!r}")
            current = set(room.tags)
            current.update(t.strip().lower() for t in tags if t.strip())
            room.state["tags"] = sorted(current)
            self._persist(room)
            return room

    def untag(self, slug: str, *tags: str) -> Room:
        with self._lock:
            room = self.get(slug) or self._rehydrate_from_disk(slug)
            if room is None:
                raise KeyError(f"no room {slug!r}")
            drop = {t.strip().lower() for t in tags}
            room.state["tags"] = [t for t in room.tags if t not in drop]
            self._persist(room)
            return room

    # -- fork: LangGraph-style time travel --------------------------------------
    def fork(self, slug: str, new_title: str) -> Room:
        """Branch a room: copy its tree + state into a new room.

        The experiment-time-travel primitive — try a risky direction in
        the fork while the original stays untouched.  Provenance is
        recorded in ``state["forked_from"]`` and the activity log.
        """
        with self._lock:
            src = self.get(slug) or self._rehydrate_from_disk(slug)
            if src is None:
                raise KeyError(f"no room {slug!r}")
            state = dict(src.state)
            state["forked_from"] = src.slug
            state["dirty"] = False
            state.setdefault("blockers", [])
            new = self.create(new_title, kind=src.kind,
                              linked_id=src.linked_id, state=state,
                              tags=list(src.tags))
            src_dir = self.rooms_dir / src.slug
            dst_dir = self.rooms_dir / new.slug
            for sub in ("files", "scratch", "logs"):
                s, d = src_dir / sub, dst_dir / sub
                if s.is_dir():
                    shutil.copytree(s, d, dirs_exist_ok=True)
            plan_src = src_dir / "plan.md"
            if plan_src.is_file():
                shutil.copy2(plan_src, dst_dir / "plan.md")
            self._write_room_md(new)
        with self.enter(new.slug) as ctx:
            ctx.log("room", "forked", {"from": src.slug,
                                       "title": src.title})
        _log.info("room forked: %s → %s", slug, new.slug)
        return new

    # -- presentation -------------------------------------------------------------
    @staticmethod
    def _ago(ts: float) -> str:
        if not ts:
            return "never"
        dt = time.time() - ts
        if dt < 3600:
            return f"{int(dt // 60)}m ago"
        if dt < 86400:
            return f"{int(dt // 3600)}h ago"
        return f"{int(dt // 86400)}d ago"

    def render_card(self, room: Room) -> str:
        """One pretty bordered card for a room — chat/CLI friendly, pure."""
        glyph = {"active": "●", "paused": "⏸", "archived": "✦"}
        w = 52
        bar = "─" * w
        step = (room.current_step or "(no step set)")[: w - 10]
        blockers = room.blockers
        blk = (blockers[0][: w - 14] + f" (+{len(blockers) - 1} more)"
               if len(blockers) > 1 else
               (blockers[0][: w - 12] if blockers else "none"))
        tags = (" #" + " #".join(room.tags[:4])) if room.tags else ""
        dirty = " ⚠ unclean exit" if room.dirty else ""
        lines = [
            f"╭{bar}╮",
            f"│ 🏠 {room.title[: w - 5]}{tags[: w - len(room.title) - 6]}"
            .ljust(w + 1) + "│",
            f"│ {glyph.get(room.status, '?')} {room.status:<8} "
            f"{room.kind:<8} {room.slug[: w - 24]}".ljust(w + 1) + "│",
            f"├{bar}┤",
            f"│ step:     {step}".ljust(w + 1) + "│",
            f"│ blockers: {blk}".ljust(w + 1) + "│",
            f"│ decisions: {len(room.decisions):<3} entered: "
            f"{self._ago(room.last_entered_at):<10}{dirty}".ljust(w + 1) + "│",
            f"╰{bar}╯",
        ]
        return "\n".join(lines)

    def brief(self, slug: str) -> str:
        """'Where did I leave off?' — one recap page for re-entering a room.

        Last step, open blockers, tail of activity, recent decisions, and
        the suggested next move.  Pure (returns a string).
        """
        room = self.get(slug) or self._rehydrate_from_disk(slug)
        if room is None:
            raise KeyError(f"no room {slug!r}")
        ctx = RoomContext(self, room)
        tail = ctx.read_log(5)
        lines = [f"# {room.title} — recap",
                 f"_{room.slug} · {room.kind} · {room.status} · "
                 f"last entered {self._ago(room.last_entered_at)}_",
                 ""]
        lines.append(f"**Current step:** {room.current_step or '(none set)'}")
        if room.blockers:
            lines.append("**Blockers:**")
            lines.extend(f"- ⛔ {b}" for b in room.blockers[:5])
        if room.dirty:
            lines.append("- ⚠ exited uncleanly last time — "
                         "reconciled from logs; review before continuing")
        if tail:
            lines.append("**Last activity:**")
            for e in tail[-4:]:
                at = str(e.get("at", "?"))[:16].replace("T", " ")
                lines.append(f"- {at} · {e.get('step')}: {e.get('event')}")
        decs = room.decisions[-3:]
        if decs:
            lines.append("**Recent decisions:**")
            for d in decs:
                lines.append(f"- {d.get('decision', '')}")
        nxt = room.current_step or "pick a next step"
        lines.append(f"\n**Next:** {nxt}")
        return "\n".join(lines)

    def index(self) -> Path | None:
        """Write the MOC-style hub: ``rooms/INDEX.md`` listing every room
        with status, step, and freshness.  Returns the path, or None
        when the room store could not be read — in that case INDEX.md
        is left untouched rather than overwritten with a false
        "0 rooms" hub."""
        rooms = self.list()
        if rooms is None:
            return None
        now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        lines = ["# Rooms index", "", f"_updated {now} · {len(rooms)} rooms_",
                 ""]
        for status in ("active", "paused", "archived"):
            group = [r for r in rooms if r.status == status]
            if not group:
                continue
            glyph = {"active": "●", "paused": "⏸", "archived": "✦"}[status]
            lines.append(f"## {glyph} {status} ({len(group)})")
            lines.append("")
            for r in group:
                step = r.current_step or "—"
                tags = (" #" + " #".join(r.tags)) if r.tags else ""
                lines.append(
                    f"- **[{r.title}]({r.slug}/ROOM.md)** `{r.slug}`"
                    f" _{r.kind}_{tags} — {step[:80]}"
                    f" _(entered {self._ago(r.last_entered_at)})_")
                if r.blockers:
                    lines.append(f"  - ⛔ {r.blockers[0][:100]}")
            lines.append("")
        dest = self.rooms_dir / "INDEX.md"
        dest.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        return dest

    def review(self, days: float = 7.0) -> str:
        """PARA-style weekly review: what's active, blocked, stale, dirty,
        and what got decided lately.  Pure (returns a string)."""
        rooms = self.list()
        if rooms is None:
            return ("# Room review — unavailable\n\n"
                    "Room store unavailable — the room list could not "
                    "be read, so no review can be produced.")
        stale = self.stale_rooms(30.0)
        if stale is None:
            return ("# Room review — unavailable\n\n"
                    "Room store unavailable — the room list could not "
                    "be read, so no review can be produced.")
        stale_slugs = {r.slug for r in stale}
        cutoff = time.time() - days * 86400
        lines = [f"# Room review — last {days:g} days", ""]
        blocked = [r for r in rooms if r.blockers and r.status == "active"]
        if blocked:
            lines.append(f"## ⛔ Blocked ({len(blocked)})")
            for r in blocked:
                lines.append(f"- **{r.title}** `{r.slug}`: "
                             f"{r.blockers[0][:110]}")
            lines.append("")
        dirty = [r for r in rooms if r.dirty and r.status == "active"]
        if dirty:
            lines.append(f"## ⚠ Unclean exits ({len(dirty)})")
            for r in dirty:
                lines.append(f"- **{r.title}** `{r.slug}` — needs a look")
            lines.append("")
        if stale:
            lines.append(f"## 💤 Stale — idle 30d+ ({len(stale)})")
            for r in stale:
                lines.append(f"- **{r.title}** `{r.slug}` — archive or "
                             f"revive? (idle {self._ago(r.last_entered_at)})")
            lines.append("")
        active = [r for r in rooms
                  if r.status == "active" and r.slug not in stale_slugs]
        lines.append(f"## ● Active & healthy ({len(active)})")
        for r in active:
            step = r.current_step or "—"
            lines.append(f"- **{r.title}** `{r.slug}` — {step[:90]}")
        if not active:
            lines.append("- (none)")
        lines.append("")
        recent: list[tuple[float, str, str]] = []
        for r in rooms:
            for d in r.decisions:
                ts = d.get("ts") or 0
                if ts and ts >= cutoff:
                    recent.append((ts, r.slug, str(d.get("decision", ""))))
        if recent:
            lines.append(f"## 🧠 Decisions this week ({len(recent)})")
            for _, slug, dec in sorted(recent, reverse=True)[:15]:
                lines.append(f"- `{slug}`: {dec[:110]}")
            lines.append("")
        paused = [r for r in rooms if r.status == "paused"]
        if paused:
            lines.append(f"## ⏸ Paused ({len(paused)}): "
                         + ", ".join(f"`{r.slug}`" for r in paused))
        return "\n".join(lines).rstrip()

    # -- search ------------------------------------------------------------------------------
    def search(self, query: str, *, deep: bool = False,
               limit: int = 20) -> list[dict[str, Any]] | None:
        """Search ROOM.md + decisions across rooms.

        Default searches titles, current step, blockers and decisions —
        NOT file contents (``deep=True`` also greps ``files/``).
        Returns None when the room store could not be read (``[]``
        means "searched, no matches" and is never a failure value).
        """
        q = (query or "").lower().strip()
        if not q:
            return []
        rooms = self.list()
        if rooms is None:
            return None
        hits: list[dict[str, Any]] = []
        for room in rooms:
            hay = "\n".join([
                room.title, room.slug, room.current_step,
                *room.blockers, *room.tags,
                *(str(d.get("decision", "")) for d in room.decisions),
                *(str(d.get("rationale", "")) for d in room.decisions),
            ]).lower()
            if q in hay:
                hits.append({"slug": room.slug, "title": room.title,
                             "kind": room.kind, "status": room.status,
                             "current_step": room.current_step[:200],
                             "where": "room"})
            if deep and len(hits) < limit:
                files_dir = self.rooms_dir / room.slug / "files"
                if files_dir.is_dir():
                    for f in sorted(files_dir.rglob("*")):
                        if len(hits) >= limit:
                            break
                        if not f.is_file() or f.stat().st_size > 200_000:
                            continue
                        try:
                            text = f.read_text(
                                encoding="utf-8", errors="replace")
                        except OSError:
                            continue
                        if q in text.lower():
                            hits.append({
                                "slug": room.slug, "title": room.title,
                                "kind": room.kind, "status": room.status,
                                "where": f"files/{f.name}"})
                            break  # one hit per room in deep mode
            if len(hits) >= limit:
                break
        return hits[:limit]

    def stale_rooms(self, days: float = 30.0) -> list[Room] | None:
        """Rooms idle longer than ``days`` — reported, never auto-archived.

        Returns None when the room store could not be read."""
        rooms = self.list(status="active")
        if rooms is None:
            return None
        cutoff = _utcnow() - days * 86400
        return [r for r in rooms
                if (r.last_entered_at or r.created_at) < cutoff]


    # -- tick: between-chat continuity ---------------------------------------------------
    def tick(self, *, executor: Any = None,
             goal_system: Any = None, project_manager: Any = None,
             max_steps_per_tick: int = 3,
             workers: int = 4) -> dict[str, Any]:
        """Advance each active room's linked goal/project by one tick.

        Respects per-room ``max_steps_per_tick`` (default 3).  Rooms with
        blockers are SKIPPED (not retried) until the blocker clears.  Dirty
        rooms are reconciled, not advanced.  Idempotent: a crash mid-step
        leaves the room dirty, which the next tick reconciles.
        """
        summary: dict[str, Any] = {"advanced": [], "skipped": [],
                                   "reconciled": [], "errors": []}
        active = self.list(status="active")
        if active is None:
            # the store read failed: nothing was processed, and the
            # summary must say so — never report a clean run.
            summary["errors"].append(
                {"slug": "rooms",
                 "error": "room store unavailable: room list could "
                          "not be read"})
            return summary
        # Rooms advance in parallel (workers=0 = unlimited, 1 =
        # serial): one room's slow goal step must not block every
        # other room's tick.  Summary order stays the room order.
        def _one(room: Room) -> tuple[str, dict[str, Any]]:
            slug = room.slug
            try:
                if room.blockers:
                    return "skipped", {
                        "slug": slug,
                        "reason": f"blocked: {room.blockers[0][:120]}"}
                if room.dirty:
                    with self._lock:
                        fresh = self.get(slug) or room
                        self._reconcile_dirty(fresh)
                        self._persist(fresh)
                    return "reconciled", {"slug": slug}
                steps = self._advance_linked(
                    room, executor=executor, goal_system=goal_system,
                    project_manager=project_manager,
                    max_steps=max_steps_per_tick)
                return "advanced", {"slug": slug, "steps": steps}
            except Exception as exc:  # noqa: BLE001 - one room never kills tick
                _log.warning("room tick failed for %s: %s", slug, exc)
                return "errors", {
                    "slug": slug,
                    "error": f"{type(exc).__name__}: {exc}"[:200]}
        width = len(active) if workers == 0 else max(1, int(workers))
        if width <= 1 or len(active) <= 1:
            outcomes = [_one(room) for room in active]
        else:
            from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
            with ThreadPoolExecutor(
                    max_workers=min(width, len(active)),
                    thread_name_prefix="nm-rooms-tick",
                    # Goal/project steps are arbitrary mixed work.
                    work_kind="unknown") as pool:
                outcomes = list(pool.map(_one, active))
        for bucket, entry in outcomes:
            summary[bucket].append(entry)
        return summary

    def _advance_linked(self, room: Room, *, executor: Any,
                        goal_system: Any, project_manager: Any,
                        max_steps: int) -> int:
        """Drive a room's linked goal/project forward.  Returns steps done."""
        done = 0
        if room.kind == "goal" and room.linked_id and goal_system is not None:
            for _ in range(max(1, max_steps)):
                g = goal_system.get(room.linked_id)
                if g is None or g.status != "active":
                    break
                if not any(s.status == "pending" for s in g.steps):
                    break
                goal_system.advance(room.linked_id, executor=executor)
                done += 1
        elif (room.kind == "project" and room.linked_id
                and project_manager is not None):
            for _ in range(max(1, max_steps)):
                p = project_manager._load(room.linked_id) \
                    if hasattr(project_manager, "_load") else None
                if p is None or getattr(p, "status", "") not in {
                        "running", "planning"}:
                    break
                if p.next_step is None:
                    break
                project_manager.advance(room.linked_id, executor=executor)
                done += 1
        return done


# ── scheduler ─────────────────────────────────────────────────────────────

ROOMS_TICK_JOB_NAME = "rooms tick"


def resolve_room_ref(context: Any, ref: str) -> tuple[bytes, str]:
    """``room:<slug>:<path>`` → bytes, resolved inside the room sandbox.

    The vision tool's room-reference reader lives here (the rooms organ
    owns the sandbox) and is injected into tools.vision by the
    composition root — tools (L4) may not import workspace (L5).

    The manager is built exactly the way the room tool builds it —
    ``RoomManager(root, db=context.db)`` — because rooms are persisted
    in the database: a db-less manager's ``get()`` returns None for
    every slug, so no reference could ever resolve.  A context without
    a db (or an unknown slug) fails honestly with "no such room".
    """
    _, slug, rel = ref.split(":", 2)

    settings = getattr(context, "settings", None) if context is not None else None
    workspace = Path(getattr(settings, "workspace_dir", "workspace"))
    db = getattr(context, "db", None) if context is not None else None
    manager = RoomManager(workspace, db=db)
    room = manager.get(slug)
    if room is None:
        raise ToolError(f"room reference {ref!r}: no such room")
    target = RoomContext(manager, room).path(rel)
    if not target.is_file():
        raise ToolError(f"room reference {ref!r}: not a file")
    return target.read_bytes(), f"room:{slug}:{rel}"


def ensure_rooms_tick_job(context: Any) -> dict[str, Any]:
    """Register the single rooms tick job on the agent scheduler.

    Idempotent by name; safe to call on every boot.  Follows the
    watchers ``ensure_sweeper_job`` pattern.  Every 5m the job calls the
    ``room`` tool's ``tick`` action, which advances each active room's
    linked goal/project (≤3 steps, blockers skipped).
    """
    from ..agents.scheduler import Scheduler

    sched = Scheduler(context)
    job = ensure_job(sched, ROOMS_TICK_JOB_NAME, "every 5m", "tool",
                    {"tool": "room", "args": {"action": "tick"}},
                    routine=True)
    _log.info("scheduled rooms tick job: %s", ROOMS_TICK_JOB_NAME)
    return {"name": ROOMS_TICK_JOB_NAME, "scheduled": job.get("status") == "created", "already_scheduled": job.get("status") != "created", "status": job.get("status"),
            "job_id": job.get("id")}
