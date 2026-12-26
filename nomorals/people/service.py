"""People standalone service — one front door over PersonStore.

Chat ``/people`` (``agents/partner/runtime_reach.py``) already
existed, fed by the single importer ``migrate_from_relationships``;
this layer is what the brain tool
(``nomorals/tools/people_standalone.py``) and the console
(``nm people``) share, over the same durable store
(``<home>/data/people.sqlite``). It delegates to the existing spine
— no second store, closeness stays derived by ``store.py``'s exact
formula, notes stay append-only.

Configuration (all user-configurable, no hard caps):

* ``NM_PEOPLE_MAX_RESULTS`` — result cap for list/search/closeness;
  ``0`` (the default) = unlimited. (Chat's ``list`` clamps to 50 and
  ``show`` prints the last 10 notes; this service does neither
  unless configured.)
* ``NM_PEOPLE_MAX_NOTES`` — notes shown per person in ``show``;
  ``0`` (the default) = all notes.
* ``NM_PEOPLE_RECONNECT_DAYS`` — quiet-days threshold for reconnect
  candidates. Default 30.
* ``NM_PEOPLE_RECONNECT_MIN_CLOSENESS`` — closeness floor for
  reconnect candidates. Default 0.4 (the store's own rule, now
  configurable instead of baked in).

Stdlib + sibling imports only (people is layer L2), plus the leaf
``core.limits`` cap registry.
"""

from __future__ import annotations

import contextlib
import math
import os
import re
import time
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from .store import PersonStore

__all__ = [
    "PeopleService",
    "person_buttons",
    "people_config",
    "render_people",
    "render_people_status",
    "render_person",
    "slugify",
    "unique_person_id",
]

_UNBOUNDED = 10 ** 18


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return int(value) if math.isfinite(value) else default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    # "nan"/"inf" env values are garbage, never a threshold.
    return value if math.isfinite(value) else default


# Registration only (slice 33): people_config() already reads these
# knobs at call time; 0 (the default) = show every result / note.
register_cap("NM_PEOPLE_MAX_RESULTS", 0, area="people",
             what="most people shown by people surfaces (0 = unlimited)")
register_cap("NM_PEOPLE_MAX_NOTES", 0, area="people",
             what="most notes kept per person (0 = unlimited)")


def people_config() -> dict[str, Any]:
    """Effective people-spine configuration (env over defaults)."""
    return {
        "max_results": max(0, _env_int("NM_PEOPLE_MAX_RESULTS", 0)),
        "max_notes": max(0, _env_int("NM_PEOPLE_MAX_NOTES", 0)),
        "reconnect_days": max(
            0.0, _env_float("NM_PEOPLE_RECONNECT_DAYS", 30.0)),
        "reconnect_min_closeness": max(
            0.0, _env_float(
                "NM_PEOPLE_RECONNECT_MIN_CLOSENESS", 0.4)),
    }


def _effective_limit(limit: int | None) -> int:
    # Legacy contract kept exactly: explicit 0 = unlimited (the
    # documented knob). Garbage/bool/negative refuses by name
    # instead of laundering into unlimited.
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 0:
            raise ValueError(
                "limit must be a non-negative integer "
                "(0 = unlimited)")
        return _UNBOUNDED if limit == 0 else limit
    cap = people_config()["max_results"]
    return _UNBOUNDED if cap <= 0 else cap


def _home_of(context: Any = None, home: Any = None) -> Path | None:
    """NM_HOME seam: explicit home, context home, NM_HOME,
    legacy NOMORALS_HOME — blank/garbage never falls through
    to the current working directory."""
    candidates: list[Any] = [home]
    settings = getattr(context, "settings", None) \
        if context is not None else None
    if settings is not None:
        candidates += [getattr(settings, attr, None) for attr in
                       ("home_path", "home", "workspace_dir")]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    candidates += [os.environ.get("NM_HOME"),
                   os.environ.get("NOMORALS_HOME")]
    for value in candidates:
        if isinstance(value, (str, Path)) and str(value).strip() \
                and "\x00" not in str(value):
            return Path(os.path.expanduser(str(value).strip()))
    return None


def default_db_path(context: Any = None, home: Any = None) -> Path:
    """``<home>/data/people.sqlite`` — the spine file."""
    base = _home_of(context, home) or Path(
        os.path.expanduser("~/.nomorals"))
    return base / "data" / "people.sqlite"


def slugify(name: str) -> str:
    """The same person_id slug chat ``/people add`` derives."""
    if not isinstance(name, str):
        return ""
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def unique_person_id(store: Any, base_slug: str, name: str) -> str:
    """A collision-free person id for a name slug.

    Two distinct people who share a display name used to merge into
    one spine record (``/people add`` slugified the name and
    ``ensure`` returned the existing row). Now the second person gets
    ``<slug>-2``, the third ``<slug>-3``, and so on — the same name
    re-added returns its own existing id instead of minting a twin.
    An explicit id (``person_id=``, including ``platform:sender_id``
    keys) is never disambiguated: it is used verbatim, so a known
    platform identity always wins over a name slug.
    """
    if not isinstance(base_slug, str) or not isinstance(name, str):
        raise ValueError("give a name with letters in it")
    slug = base_slug.strip()
    if not slug:
        raise ValueError("give a name with letters in it")
    wanted = name.strip().lower()
    existing = store.get(slug)
    if existing is None:
        return slug
    if (existing.get("display_name") or "").strip().lower() == wanted:
        return slug
    suffix = 2
    while True:
        cand = f"{slug}-{suffix}"
        row = store.get(cand)
        if row is None:
            return cand
        if (row.get("display_name") or "").strip().lower() == wanted:
            return cand
        suffix += 1


class PeopleService:
    """Delegating service over :class:`PersonStore`."""

    def __init__(self, store: PersonStore | None = None, *,
                 db_path: str | Path | None = None,
                 context: Any = None, home: Any = None) -> None:
        self._owns = store is None
        if store is not None:
            self.store = store
            self.db_path = str(getattr(store, "path", ":memory:"))
        else:
            path = Path(db_path) if db_path else default_db_path(context, home)
            if str(path) != ":memory:":
                path.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(path)
            self.store = PersonStore(path)

    @classmethod
    def from_context(cls, context: Any = None) -> "PeopleService":
        return cls(context=context)

    def close(self) -> None:
        if self._owns:
            with contextlib.suppress(Exception):
                self.store.close()

    def __enter__(self) -> "PeopleService":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # -- resolution ----------------------------------------------------
    def resolve(self, ref: str) -> dict[str, Any] | None:
        """Person by exact id, exact display name, or unique search hit.

        Ambiguous refs return None; callers that need the candidate
        list use :meth:`search` (chat lists matches the same way).
        """
        if not isinstance(ref, str) or not ref.strip():
            return None
        ref = ref.strip()
        hit = self.store.get(ref)
        if hit is not None:
            return hit
        found = self.store.search(ref)
        exact = [r for r in found
                 if (r.get("display_name") or "").lower() == ref.lower()]
        if len(exact) == 1:
            return self.store.get(exact[0]["person_id"])
        if len(found) == 1:
            return self.store.get(found[0]["person_id"])
        return None

    # -- actions -------------------------------------------------------
    def list(self, *, limit: int | None = None) -> list[dict[str, Any]]:
        """Closest first (the spine's own ordering)."""
        return self.store.top_contacts(limit=_effective_limit(limit))

    def search(self, query: str, *,
               limit: int | None = None) -> list[dict[str, Any]]:
        if not isinstance(query, str):
            raise ValueError("query must be a string")
        rows = self.store.search(query)
        cap = _effective_limit(limit)
        return rows if cap == _UNBOUNDED else rows[:cap]

    def show(self, ref: str) -> dict[str, Any] | None:
        person = self.resolve(ref)
        if person is None:
            return None
        out = dict(person)
        max_notes = people_config()["max_notes"]
        notes = list(out.get("notes") or [])
        out["notes_total"] = len(notes)
        if max_notes > 0:
            out["notes"] = notes[-max_notes:]
        out["links"] = self.store.links_for(out["person_id"])
        out["gifts"] = self.store.gifts_for(out["person_id"])
        out["obligations"] = self.store.obligations_for(out["person_id"])
        return out

    def add(self, name: str, *, person_id: str = "") -> dict[str, Any]:
        """Get-or-create a person.

        An explicit ``person_id`` (including ``platform:sender_id``
        keys) is used verbatim — a known platform identity always
        wins over a name slug. Otherwise the id is the name slug,
        disambiguated (``-2``, ``-3``, …) when a *different* person
        already holds it, so two same-name people never merge.
        """
        if not isinstance(name, str) or not isinstance(
                person_id, str):
            raise ValueError("name and person_id must be strings")
        name = name.strip()
        pid = person_id.strip()
        if not name:
            raise ValueError("add needs a name")
        if pid:
            return self.store.ensure(pid, name)
        slug = slugify(name)
        if not slug:
            raise ValueError("give a name with letters in it")
        return self.store.ensure(
            unique_person_id(self.store, slug, name), name)

    def note(self, ref: str, text: str) -> dict[str, Any] | None:
        """Append a note to a resolved person; None when unresolved."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("note needs text")
        person = self.resolve(ref)
        if person is None:
            return None
        note_id = self.store.add_note(person["person_id"], text)
        return {"person": self.store.get(person["person_id"]),
                "note_id": note_id, "note": text.strip()}

    def closeness(self, ref: str = "", *, limit: int | None = None,
                  now: float | None = None) -> dict[str, Any]:
        """One person's closeness detail, or the whole ranking plus
        reconnect candidates (close contacts gone quiet)."""
        now = time.time() if now is None else float(now)
        if ref is not None and not isinstance(ref, str):
            raise ValueError("ref must be a string")
        if (ref or "").strip():
            person = self.resolve(ref)
            if person is None:
                # The caller ref is never echoed back.
                return {"ok": False,
                        "error": "no single person matches"}
            return {"ok": True, "person": _closeness_row(person, now)}
        cfg = people_config()
        everyone = self.store.top_contacts(limit=_UNBOUNDED)
        ranking = [_closeness_row(p, now) for p in everyone]
        ranking.sort(key=lambda r: (-r["fresh_closeness"],
                                    str(r["person_id"])))
        cap = _effective_limit(limit)
        if cap != _UNBOUNDED:
            ranking = ranking[:cap]
        cutoff = now - cfg["reconnect_days"] * 86400
        reconnect = [
            _closeness_row(p, now) for p in everyone
            if float(p.get("closeness") or 0)
            >= cfg["reconnect_min_closeness"]
            and max(float(p.get("last_inbound") or 0),
                    float(p.get("last_outbound") or 0)) < cutoff
        ]
        return {"ok": True, "ranking": ranking,
                "needs_reconnect": reconnect,
                "reconnect_days": cfg["reconnect_days"],
                "reconnect_min_closeness":
                    cfg["reconnect_min_closeness"]}

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else float(now)
        everyone = self.store.top_contacts(limit=_UNBOUNDED)
        close = self.closeness(now=now)
        return {
            "ok": True,
            "store": self.db_path,
            "total": len(everyone),
            "with_notes": sum(1 for p in everyone if p.get("notes")),
            "closest": (_closeness_row(everyone[0], now)
                        if everyone else None),
            "needs_reconnect": len(close.get("needs_reconnect") or []),
            "config": people_config(),
        }


def _closeness_row(person: dict[str, Any], now: float) -> dict[str, Any]:
    """One ranking row; fresh closeness decays with silence."""
    from .insights import fresh_closeness

    last = max(float(person.get("last_inbound") or 0),
               float(person.get("last_outbound") or 0))
    return {
        "person_id": person.get("person_id"),
        "display_name": person.get("display_name") or person.get("person_id"),
        "closeness": float(person.get("closeness") or 0),
        "fresh_closeness": fresh_closeness(person, now=now),
        "warmth": float(person.get("warmth") or 0),
        "inbound_count": person.get("inbound_count", 0),
        "outbound_count": person.get("outbound_count", 0),
        "owner_initiated_count": person.get("owner_initiated_count", 0),
        "days_quiet": (round((now - last) / 86400, 1) if last else None),
        "last_topic": person.get("last_topic", ""),
    }


# ── designed rendering ───────────────────────────────────────────────

def person_buttons(people: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Tappable per-person buttons."""
    buttons = [
        {"label": f"👤 {p.get('display_name') or p.get('person_id')}",
         "command": f"/people show {p.get('display_name') or p['person_id']}"}
        for p in people
    ]
    buttons.append({"label": "👥 Closest people",
                    "command": "/people list"})
    return buttons


def render_people(people: list[dict[str, Any]], *,
                  title: str = "people (closest first)") -> str:
    """The designed frame for a people list."""
    lines = ["╭─ 👥 ─────────────────────────────",
             f"│ {title} ({len(people)})",
             "├──────────────────────────────────"]
    if not people:
        lines.append("│ no people recorded yet")
        lines.append("│ start the spine: `/people add <name>`")
    for p in people:
        name = p.get("display_name") or p.get("person_id")
        lines.append(
            f"│  👤 {name} — closeness "
            f"{float(p.get('closeness') or 0):.2f} · in "
            f"{p.get('inbound_count', 0)}/out "
            f"{p.get('outbound_count', 0)}")
        lines.append(f"│     show: `/people show {name}` · "
                     f"note: `/people note {name} <text>`")
    lines.append("├──────────────────────────────────")
    lines.append("│ `/people list` · `/people add <name>`")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def render_person(person: dict[str, Any]) -> str:
    """The designed frame for one person."""
    name = person.get("display_name") or person.get("person_id")
    lines = ["╭─ 👤 ─────────────────────────────",
             f"│ {name} (id {person.get('person_id')})",
             "├──────────────────────────────────",
             f"│ closeness {float(person.get('closeness') or 0):.2f}"
             f" · warmth {float(person.get('warmth') or 0):.2f}"
             f" · inbound {person.get('inbound_count', 0)}"
             f" · outbound {person.get('outbound_count', 0)}"]
    if person.get("last_topic"):
        lines.append(f"│ last topic: {person['last_topic']}")
    notes = person.get("notes") or []
    if notes:
        lines.append(f"│ notes ({person.get('notes_total', len(notes))}):")
        lines.extend(f"│   - {n}" for n in notes)
    for label, key in (("links", "links"), ("gifts", "gifts"),
                       ("obligations", "obligations")):
        rows = person.get(key) or []
        if rows:
            lines.append(f"│ {label}: {len(rows)}")
    lines.append("├──────────────────────────────────")
    lines.append(f"│ note: `/people note {name} <text>` · "
                 "`/people list`")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def render_people_status(status: dict[str, Any]) -> str:
    """The designed frame for spine status."""
    cfg = status["config"]
    closest = status.get("closest") or {}
    lines = ["╭─ 👥 ─────────────────────────────",
             "│ people spine — status",
             "├──────────────────────────────────",
             f"│ people: {status['total']} · with notes: "
             f"{status['with_notes']} · needs reconnect: "
             f"{status['needs_reconnect']}",
             f"│ closest: {closest.get('display_name') or '—'}"
             + (f" ({closest['closeness']:.2f})" if closest else ""),
             f"│ store: {status['store']}",
             f"│ result cap: {cfg['max_results'] or 'unlimited'}"
             f" · notes cap: {cfg['max_notes'] or 'unlimited'}",
             "├──────────────────────────────────",
             "│ `/people list` · `/people add <name>`",
             "╰──────────────────────────────────"]
    return "\n".join(lines)

