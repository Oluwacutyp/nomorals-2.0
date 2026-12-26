"""Wave 232 parity composition: ``people_query``.

The people organ (the owner's identity spine: one durable
record per person, closeness derived from interaction
counters, append-only notes/links/gifts/obligations, insights
— distribution/reconnect/graph/neighbours/path/duplicates —
merge, export/import, doctor) behind one composed query:
status/home/actions/list/search/show/closeness/distribution/
reconnect/graph/neighbours/path/duplicates/config/
capabilities/doctor/health/metrics/learning/lanes/department/
qa reads (paged, creating nothing) and add/note/link/gift/
obligation/obligation_status/merge/import/export writes
(POST-only, so a name, note or obligation never rides a query
string; export is content, so it is POST-only too).  The brain
tool (``people``), the department tool (``people`` /
``people_department``), the ``nm people`` CLI and the
``/people`` chat board (Telegram + WhatsApp share the handler)
delegate to this same query, legacy shapes kept at those
surfaces.

Validation runs before the store is touched; garbage types,
bare-string import rows/notes, ``"false"`` truthiness
(confirm), bool-as-number and falsy-zero laundering
(limit/depth/value 0 widening or defaulting) refuse by name,
and a field that does not belong to an action is named, never
silently ignored.  A missing store reads as empty, not-ready,
and creates nothing; a symlinked store or data directory is
refused; a corrupt store (or garbage rows inside a sound
file) is quarantined by name (``people.sqlite.corrupt``) and
named unavailable — never silently emptied or read as a
fabricated zero.  An ambiguous person ref (exact name, id
prefix, name part or search hit matching several people) is
named as ambiguous with candidates, never folded into
not-found or a silent first match.  Owner-context only, like
every people surface: an actor naming anyone else (or a blank
actor) is refused fail-closed, and no caller-sent text,
filesystem path or person id is echoed back in an error.

History discipline, structural here: notes/links/gifts/
obligations append, corrections append, merge keeps the
merged record marked — nothing in this composition deletes
history or filters/moralises who the owner may record; the
controls are owner sovereignty, anti-hijack and reliability
only.
"""
from __future__ import annotations

import math
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

__all__ = ["PEOPLE_QUERY_ACTIONS", "people_is_write",
           "people_query", "format_people_query"]

PEOPLE_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "closeness", "distribution", "reconnect", "graph",
    "neighbours", "path", "duplicates", "config",
    "capabilities", "doctor", "health", "metrics", "learning",
    "lanes", "department", "qa",
    "add", "note", "link", "gift", "obligation",
    "obligation_status", "merge", "import", "export")
_PQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "people": "list",
               "get": "show", "create": "add",
               "neighbors": "neighbours"}
_PQ_WRITE_ACTIONS = frozenset((
    "add", "note", "link", "gift", "obligation",
    "obligation_status", "merge", "import", "export"))
_PQ_SOURCE = (
    "Devon people organ (nomorals.people — owner-context "
    "identity spine, closeness derived from interaction "
    "counters, append-only notes/links/gifts/obligations)")
_REF_ACTIONS = ("show", "note", "link", "gift", "obligation",
                "neighbours")
_PQ_FIELDS = {
    "query": ("actions", "search", "list", "capabilities",
              "department"),
    "ref": _REF_ACTIONS + ("closeness", "path"),
    "name": ("add",),
    "person_id": ("add",),
    "text": ("note",),
    "other_ref": ("link", "path"),
    "kind": ("link",),
    "description": ("gift",),
    "direction": ("gift",),
    "value_minor": ("gift",),
    "currency": ("gift",),
    "date": ("gift",),
    "what": ("obligation",),
    "deadline": ("obligation",),
    "commitment_id": ("obligation",),
    "obligation_id": ("obligation_status",),
    "status": ("obligation", "obligation_status"),
    "keep_id": ("merge",),
    "merge_id": ("merge",),
    "confirm": ("merge",),
    "rows": ("import",),
    "depth": ("neighbours",),
    "days": ("reconnect",),
    "min_closeness": ("reconnect",),
}
_PQ_STR_FIELDS = ("query", "ref", "name", "person_id", "text",
                  "other_ref", "kind", "description",
                  "direction", "currency", "date", "what",
                  "deadline", "commitment_id", "status",
                  "keep_id", "merge_id")
_PQ_INT_FIELDS = ("value_minor", "obligation_id", "depth")
_PQ_NO_STORE = frozenset((
    "home", "actions", "config", "capabilities", "health",
    "metrics", "learning", "lanes", "department", "qa"))
_STORE_NAME = "people.sqlite"
_TABLES = ("persons", "notes", "links", "gifts", "obligations")


def people_is_write(action: Any) -> bool:
    """True when the action writes / is POST-only."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _PQ_ALIASES.get(act, act) in _PQ_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    candidates = []
    if settings is not None:
        candidates += [getattr(settings, "home_path", None),
                       getattr(settings, "home", None),
                       getattr(settings, "workspace_dir", None)]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    for home in candidates:
        if isinstance(home, (str, Path)) and str(home).strip() \
                and "\x00" not in str(home):
            return os.path.expanduser(str(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    if isinstance(home, (str, Path)) and str(home).strip():
        return os.path.expanduser(str(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _pq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _PQ_SOURCE, **extra}
    out["reply"] = format_people_query(out)
    return out


def _pq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()
                if key not in ("path", "home", "store")}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, str):
        cleaned = re.sub(r"/(?:[\w.\-]+/)+[\w.\-]*", "<path>", value)
        return re.sub(r"'[^']*'", "'<value>'", cleaned)
    return value


def _store_path(home: Path, store_path: Path | None) -> Path:
    return store_path or (home / "data" / _STORE_NAME)


def _quarantine(store: Path) -> str:
    target = Path(str(store) + ".corrupt")
    counter = 1
    while target.exists() or target.is_symlink():
        counter += 1
        target = Path(f"{store}.corrupt.{counter}")
    try:
        store.replace(target)
    except OSError:
        return target.name
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(store) + suffix)
        if sidecar.exists() and not sidecar.is_symlink():
            try:
                sidecar.replace(Path(str(target) + suffix))
            except OSError:
                pass
    return target.name


def _valid_person(row: dict[str, Any]) -> bool:
    if not isinstance(row.get("person_id"), str) \
            or not row["person_id"].strip():
        return False
    for fname in ("display_name", "last_topic"):
        if not isinstance(row.get(fname), str):
            return False
    for fname in ("closeness", "warmth", "first_seen",
                  "last_inbound", "last_outbound", "created_at",
                  "updated_at"):
        value = row.get(fname)
        if isinstance(value, bool) or not isinstance(
                value, (int, float)) or not math.isfinite(value) \
                or value < 0:
            return False
    for fname in ("inbound_count", "outbound_count",
                  "owner_initiated_count"):
        value = row.get(fname)
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < 0:
            return False
    return True


def _read_store(store: Path):
    """(data, state) — read-only load, creates nothing.
    data = {persons, notes, links, gifts, obligations,
    integrity, orphans}; state missing|ready|corrupt|refused.
    Garbage rows are corruption, never a smaller spine."""
    if store.is_symlink() or store.parent.is_symlink():
        return None, "refused"
    if not store.is_file():
        quarantined = Path(str(store) + ".corrupt").exists()
        return None, "corrupt" if quarantined else "missing"
    try:
        conn = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
        try:
            conn.row_factory = sqlite3.Row
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table'")}
            if not set(_TABLES) <= tables:
                return None, "corrupt"
            data: dict[str, Any] = {}
            for table in _TABLES:
                data[table] = [dict(row) for row in conn.execute(
                    f"SELECT * FROM {table}")]
            data["integrity"] = conn.execute(
                "PRAGMA integrity_check").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return None, "corrupt"
    if data["integrity"] != "ok":
        return None, "corrupt"
    persons = data["persons"]
    if any(not _valid_person(row) for row in persons):
        return None, "corrupt"
    ids = {row["person_id"] for row in persons}
    if len(ids) != len(persons):
        return None, "corrupt"
    orphans = 0
    for table, str_fields in (
            ("notes", ("person_id", "note")),
            ("links", ("from_person", "to_person", "kind")),
            ("gifts", ("person_id", "description", "direction",
                       "currency", "date")),
            ("obligations", ("person_id", "what", "deadline",
                             "status"))):
        for row in data[table]:
            if isinstance(row.get("id"), bool) or not isinstance(
                    row.get("id"), int):
                return None, "corrupt"
            if any(not isinstance(row.get(f), str)
                   for f in str_fields):
                return None, "corrupt"
            created = row.get("created_at")
            if isinstance(created, bool) or not isinstance(
                    created, (int, float)) \
                    or not math.isfinite(created):
                return None, "corrupt"
            owner = row.get("person_id") or row.get("from_person")
            if owner not in ids:
                orphans += 1
    for row in data["gifts"]:
        if row["direction"] not in ("given", "received"):
            return None, "corrupt"
        value = row.get("value_minor")
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, int)):
            return None, "corrupt"
    for row in data["obligations"]:
        commitment = row.get("commitment_id")
        if commitment is not None and not isinstance(
                commitment, str):
            return None, "corrupt"
    data["orphans"] = orphans
    # Closest first, the spine's own ordering.
    persons.sort(key=lambda r: (-r["closeness"], r["person_id"]))
    for table in ("notes", "links", "gifts", "obligations"):
        data[table].sort(key=lambda r: r["id"])
    return data, "ready"


def _empty_data() -> dict[str, Any]:
    return {"persons": [], "notes": [], "links": [],
            "gifts": [], "obligations": [],
            "integrity": "ok", "orphans": 0}


class _RowStore:
    """Insights adapter over loaded rows (all_people/links_for/
    get), so graph reads run on the read-only load."""

    def __init__(self, people: list[dict[str, Any]],
                 links: list[dict[str, Any]]):
        self._people = people
        self._links = links

    def all_people(self) -> list[dict[str, Any]]:
        return list(self._people)

    def links_for(self, person_id: str) -> list[dict[str, Any]]:
        return [row for row in self._links
                if row["from_person"] == person_id
                or row["to_person"] == person_id]

    def get(self, person_id: str) -> dict[str, Any] | None:
        for person in self._people:
            if person["person_id"] == person_id:
                return person
        return None


def people_query(action: str = "status", *, query: Any = "",
                 ref: Any = None, name: Any = None,
                 person_id: Any = None, text: Any = None,
                 other_ref: Any = None, kind: Any = None,
                 description: Any = None, direction: Any = None,
                 value_minor: Any = None, currency: Any = None,
                 date: Any = None, what: Any = None,
                 deadline: Any = None, commitment_id: Any = None,
                 obligation_id: Any = None, status: Any = None,
                 keep_id: Any = None, merge_id: Any = None,
                 confirm: Any = None, rows: Any = None,
                 depth: Any = None, days: Any = None,
                 min_closeness: Any = None, actor: Any = None,
                 limit: Any = 20, offset: Any = 0,
                 home: Any = None, context: Any = None,
                 service: Any = None,
                 store_path: Any = None) -> dict[str, Any]:
    """Compose the people organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before the store is touched; reads
    create nothing; add/note/link/gift/obligation/
    obligation_status/merge/import/export are the writes
    (POST-only).  ``service`` is the internal seam for surfaces
    that already hold one; endpoint and direct callers pass
    home/context instead."""
    if action is not None and not isinstance(action, str):
        return _pq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PQ_ALIASES.get(raw, raw)
    if action not in PEOPLE_QUERY_ACTIONS:
        return _pq_err(
            "unknown people action — "
            + " | ".join(PEOPLE_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _pq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _pq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(home, (str, Path))
                             or not str(home).strip()
                             or "\x00" in str(home)):
        return _pq_err("home must be a non-blank path",
                       action=action)
    if store_path is not None and (
            not isinstance(store_path, (str, Path))
            or not str(store_path).strip()
            or "\x00" in str(store_path)):
        return _pq_err("store_path must be a non-blank path",
                       action=action)
    if actor is not None:
        if not isinstance(actor, str):
            return _pq_err("actor must be a string", action=action)
        if actor.strip() != "owner":
            return _pq_err(
                "the people spine is owner-context only — "
                "actor refused", kind="refused", action=action)
    supplied = {"query": query, "ref": ref, "name": name,
                "person_id": person_id, "text": text,
                "other_ref": other_ref, "kind": kind,
                "description": description,
                "direction": direction,
                "value_minor": value_minor, "currency": currency,
                "date": date, "what": what, "deadline": deadline,
                "commitment_id": commitment_id,
                "obligation_id": obligation_id, "status": status,
                "keep_id": keep_id, "merge_id": merge_id,
                "confirm": confirm, "rows": rows, "depth": depth,
                "days": days, "min_closeness": min_closeness}
    for fname, allowed in _PQ_FIELDS.items():
        val = supplied[fname]
        if val is None:
            continue
        if fname in _PQ_STR_FIELDS:
            if not isinstance(val, str):
                return _pq_err(f"{fname} must be a string",
                               action=action)
            if val.strip() and action not in allowed:
                return _pq_err(
                    f"{fname} does not belong to people {action}",
                    action=action)
        elif fname in _PQ_INT_FIELDS:
            if isinstance(val, bool) or not isinstance(val, int):
                return _pq_err(f"{fname} must be an integer",
                               action=action)
            if action not in allowed:
                return _pq_err(
                    f"{fname} does not belong to people {action}",
                    action=action)
        elif fname == "confirm":
            if not isinstance(val, bool):
                return _pq_err("confirm must be a boolean",
                               action=action)
            if action not in allowed:
                return _pq_err(
                    f"confirm does not belong to people {action}",
                    action=action)
        elif fname in ("days", "min_closeness"):
            if isinstance(val, bool) or not isinstance(
                    val, (int, float)) or not math.isfinite(val):
                return _pq_err(f"{fname} must be a number",
                               action=action)
            if val < 0:
                return _pq_err(f"{fname} must be >= 0",
                               action=action)
            if action not in allowed:
                return _pq_err(
                    f"{fname} does not belong to people {action}",
                    action=action)
        elif fname == "rows":
            if isinstance(val, str) or not isinstance(
                    val, (list, tuple)):
                return _pq_err(
                    "rows must be a list, not a bare string",
                    action=action)
            if action not in allowed:
                return _pq_err(
                    f"rows does not belong to people {action}",
                    action=action)
    query = (query or "").strip()
    ref = (ref or "").strip()
    name = name.strip() if isinstance(name, str) else None
    person_id = (person_id or "").strip()
    if person_id and any(ord(c) < 32 for c in person_id):
        return _pq_err("person_id must be one line", action=action)
    if action == "search" and not query:
        return _pq_err("search needs words", action=action)
    if action in _REF_ACTIONS and not ref:
        return _pq_err(f"{action} needs a person ref",
                       action=action)
    if action == "add":
        if not name:
            return _pq_err("add needs a name", action=action)
        from .service import slugify

        if not person_id and not slugify(name):
            return _pq_err("give a name with letters in it",
                           action=action)
    if action == "note" and not (text or "").strip():
        return _pq_err("note needs text", action=action)
    if action in ("link", "path") and not (other_ref or "").strip():
        return _pq_err(f"{action} needs other_ref", action=action)
    if action == "path" and not ref:
        return _pq_err("path needs a person ref", action=action)
    if action == "gift":
        if (direction or "").strip().lower() not in (
                "given", "received"):
            return _pq_err(
                "direction must be given or received",
                action=action)
        if value_minor is not None and value_minor < 0:
            return _pq_err("value_minor must be >= 0",
                           action=action)
    if action == "obligation" and not (what or "").strip() \
            and not (commitment_id or "").strip():
        return _pq_err(
            "obligation needs what (or a commitment_id)",
            action=action)
    if action == "obligation_status":
        if obligation_id is None or obligation_id < 1:
            return _pq_err(
                "obligation_status needs obligation_id >= 1",
                action=action)
        if not (status or "").strip():
            return _pq_err(
                "obligation_status needs a status", action=action)
    if action == "merge":
        if not (keep_id or "").strip() \
                or not (merge_id or "").strip():
            return _pq_err(
                "merge needs keep_id and merge_id", action=action)
        if keep_id.strip() == merge_id.strip():
            return _pq_err(
                "cannot merge a person into themselves",
                action=action)
        if confirm is not True:
            return _pq_err(
                "merge needs confirm=true — it folds one record "
                "into the other (history is kept, marked)",
                action=action)
    if action == "neighbours" and depth is not None and depth < 0:
        return _pq_err("depth must be >= 0", action=action)
    if action == "import":
        if not rows:
            return _pq_err("import needs at least one row",
                           action=action)
        for row in rows:
            if not isinstance(row, dict):
                return _pq_err(
                    "import rows must be person mappings",
                    action=action)
            pid = row.get("person_id")
            if not isinstance(pid, str) or not pid.strip():
                return _pq_err(
                    "each import row needs a person_id string",
                    action=action)
            notes = row.get("notes")
            if notes is not None and (
                    isinstance(notes, str)
                    or not isinstance(notes, (list, tuple))
                    or any(not isinstance(n, str) for n in notes)):
                return _pq_err(
                    "row notes must be a list of strings, not a "
                    "bare string", action=action)
            for child in ("links", "gifts", "obligations"):
                value = row.get(child)
                if value is not None and (
                        isinstance(value, str)
                        or not isinstance(value, (list, tuple))):
                    return _pq_err(
                        f"row {child} must be a list",
                        action=action)

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _PQ_SOURCE, **extra}
        out["reply"] = format_people_query(out)
        return out

    home_path = Path(_resolve_home(context, home))
    store = _store_path(
        home_path, Path(str(store_path)) if store_path else None)

    if action == "home":
        _data, store_state = _read_store(store)
        return base(home=str(home_path),
                    store_exists=store_state == "ready",
                    store_state=store_state, store=_STORE_NAME)
    if action == "actions":
        needle = query.lower()
        catalogue = [{"name": act,
                      "write": act in _PQ_WRITE_ACTIONS}
                     for act in PEOPLE_QUERY_ACTIONS
                     if needle in act]
        page, paging = _pq_page(catalogue, limit, offset)
        return base(catalogue=page, post_only=sorted(
            _PQ_WRITE_ACTIONS), **paging)

    try:
        if action in _PQ_NO_STORE:
            return _department_action(
                action, base, query=query, limit=limit,
                offset=offset)
        from .service import people_config

        cfg = people_config()
        now = time.time()
        svc = service
        data: dict[str, Any]
        store_state = "ready"
        if svc is not None:
            db_path = str(getattr(svc, "db_path", "") or "")
            if db_path and db_path != ":memory:":
                store = Path(db_path)
                if store.is_symlink() or store.parent.is_symlink():
                    return _pq_err(
                        "people store is a symlink — refused, "
                        "nothing read or written through it",
                        kind="refused", action=action)
            people_rows = svc.store.all_people()
            data = {
                "persons": people_rows, "notes": [],
                "links": [], "gifts": [], "obligations": [],
                "integrity": "ok", "orphans": 0}
            for person in people_rows:
                pid = person["person_id"]
                data["links"].extend(svc.store.links_for(pid))
                data["gifts"].extend(svc.store.gifts_for(pid))
                data["obligations"].extend(
                    svc.store.obligations_for(pid))
            # links_for touches both directions; dedupe by id.
            seen: set[Any] = set()
            unique_links = []
            for link in data["links"]:
                if link.get("id") not in seen:
                    seen.add(link.get("id"))
                    unique_links.append(link)
            data["links"] = unique_links
        else:
            loaded, store_state = _read_store(store)
            if store_state == "refused":
                return _pq_err(
                    "people store is a symlink — refused, "
                    "nothing read or written through it",
                    kind="refused", action=action)
            if store_state == "corrupt":
                quarantine = _quarantine(store) \
                    if store.is_file() else _STORE_NAME + ".corrupt"
                if action == "doctor":
                    return base(
                        doctor={"ok": False, "store": _STORE_NAME,
                                "quarantine": quarantine},
                        store_state="corrupt", ready=False,
                        quarantine=quarantine,
                        status_text="degraded")
                return _pq_err(
                    "people store is corrupt — quarantined by "
                    "name and named unavailable, never silently "
                    "emptied", kind="unavailable", action=action,
                    store_state="corrupt", quarantine=quarantine)
            data = loaded if loaded is not None else _empty_data()
        ready = store_state == "ready"

        notes_by: dict[str, list[str]] = {}
        if svc is not None:
            for person in data["persons"]:
                notes_by[person["person_id"]] = list(
                    person.get("notes") or [])
        else:
            for row in data["notes"]:
                notes_by.setdefault(row["person_id"], []).append(
                    row["note"])
        people: list[dict[str, Any]] = []
        for row in data["persons"]:
            person = {key: row.get(key) for key in (
                "person_id", "display_name", "closeness",
                "warmth", "inbound_count", "outbound_count",
                "owner_initiated_count", "first_seen",
                "last_inbound", "last_outbound", "last_topic",
                "created_at", "updated_at")}
            person["notes"] = notes_by.get(row["person_id"], [])
            people.append(person)
        row_store = _RowStore(people, data["links"])

        def ensure_service():
            nonlocal svc
            if svc is None:
                from .service import PeopleService

                store.parent.mkdir(parents=True, exist_ok=True)
                svc = PeopleService(db_path=str(store))
            return svc

        def close_service() -> None:
            if service is None and svc is not None:
                svc.close()

        def resolve_ref(ref_text: str):
            """(person, error) — exact id, exact name, unique
            id prefix, unique name part, unique search hit;
            ambiguity named, ref never echoed."""
            exact = [p for p in people
                     if p["person_id"] == ref_text]
            if exact:
                return exact[0], None
            needle = ref_text.casefold()
            stages = (
                [p for p in people
                 if (p["display_name"] or "").casefold() == needle],
                [p for p in people
                 if p["person_id"].casefold().startswith(needle)],
                [p for p in people
                 if needle in (p["display_name"] or "").casefold()],
                [p for p in people if needle in " ".join([
                    p["person_id"], p["display_name"] or "",
                    p["last_topic"] or "",
                    *p["notes"]]).casefold()],
            )
            for matches in stages:
                if len(matches) == 1:
                    return matches[0], None
                if len(matches) > 1:
                    candidates = [
                        {"person_id": p["person_id"],
                         "display_name": p["display_name"],
                         "closeness": p["closeness"]}
                        for p in matches]
                    page, paging = _pq_page(
                        candidates, limit, offset)
                    return None, _pq_err(
                        f"ambiguous person ref — {len(matches)} "
                        "people match; use the full person id",
                        kind="refused", action=action,
                        ambiguous=True, matches=len(matches),
                        candidates=page, person=None, **paging)
            return None, _pq_err(
                "no single person matches — list shows ids, "
                "use the full person id", kind="not_found",
                action=action, person=None)

        def person_detail(person: dict[str, Any]) -> dict[str, Any]:
            pid = person["person_id"]
            detail = dict(person)
            notes = list(detail.get("notes") or [])
            detail["notes_total"] = len(notes)
            max_notes = cfg["max_notes"]
            if max_notes > 0:
                notes = notes[-max_notes:]
            detail["notes"] = notes
            detail["links"] = [
                row for row in data["links"]
                if row["from_person"] == pid
                or row["to_person"] == pid]
            detail["gifts"] = [
                row for row in data["gifts"]
                if row["person_id"] == pid]
            detail["obligations"] = [
                row for row in data["obligations"]
                if row["person_id"] == pid]
            return detail

        from .service import person_buttons

        try:
            if action == "doctor":
                counts = {table: len(data[table])
                          for table in _TABLES}
                if svc is not None:
                    counts["notes"] = sum(
                        len(p["notes"]) for p in people)
                ok = data.get("integrity") == "ok" \
                    and not data.get("orphans")
                return base(
                    doctor={"ok": ok, "store": _STORE_NAME,
                            "schema_version": 1,
                            "people": len(people),
                            "with_notes": sum(
                                1 for p in people if p["notes"]),
                            "counts": counts,
                            "orphans": data.get("orphans", 0),
                            "integrity": data.get("integrity")},
                    store_state=store_state, ready=ready,
                    status_text="ok" if ok else "degraded")
            if action == "status":
                from .insights import reconnect_plan
                from .service import _closeness_row

                plan = reconnect_plan(
                    people, now=now,
                    min_closeness=cfg["reconnect_min_closeness"],
                    quiet_days=cfg["reconnect_days"])
                return base(
                    status={
                        "total": len(people),
                        "with_notes": sum(
                            1 for p in people if p["notes"]),
                        "closest": (_closeness_row(people[0], now)
                                    if people else None),
                        "needs_reconnect": len(plan),
                        "config": cfg,
                    },
                    total=len(people), ready=ready,
                    store_state=store_state)
            if action in ("list", "search"):
                chosen = people
                if action == "search" or query:
                    needle = query.casefold()
                    chosen = [p for p in people if needle in
                              " ".join([
                                  p["person_id"],
                                  p["display_name"] or "",
                                  p["last_topic"] or "",
                                  *p["notes"]]).casefold()]
                page, paging = _pq_page(chosen, limit, offset)
                return base(people=page, rows=page,
                            buttons=person_buttons(page),
                            ready=ready, store_state=store_state,
                            **paging)
            if action == "show":
                person, error = resolve_ref(ref)
                if error:
                    return error
                detail = person_detail(person)
                notes_page, paging = _pq_page(
                    detail["notes"], limit, offset)
                detail = {**detail, "notes": notes_page}
                return base(person=detail,
                            buttons=person_buttons([detail]),
                            ready=ready, store_state=store_state,
                            **paging)
            if action == "closeness":
                from .service import _closeness_row

                if ref:
                    person, error = resolve_ref(ref)
                    if error:
                        return error
                    row = _closeness_row(person, now)
                    return base(person=row, ranking=[row],
                                buttons=person_buttons([row]),
                                ready=ready,
                                store_state=store_state)
                ranking = [_closeness_row(p, now) for p in people]
                ranking.sort(key=lambda r: (
                    -r["fresh_closeness"], str(r["person_id"])))
                from .insights import reconnect_plan

                plan = reconnect_plan(
                    people, now=now,
                    min_closeness=cfg["reconnect_min_closeness"],
                    quiet_days=cfg["reconnect_days"])
                page, paging = _pq_page(ranking, limit, offset)
                return base(
                    ranking=page, rows=page,
                    needs_reconnect=plan,
                    reconnect_days=cfg["reconnect_days"],
                    reconnect_min_closeness=cfg[
                        "reconnect_min_closeness"],
                    buttons=person_buttons(page), ready=ready,
                    store_state=store_state, **paging)
            if action == "distribution":
                from .insights import closeness_distribution

                return base(
                    distribution=closeness_distribution(
                        people, now=now),
                    ready=ready, store_state=store_state)
            if action == "reconnect":
                from .insights import reconnect_plan

                plan = reconnect_plan(
                    people, now=now,
                    min_closeness=(cfg["reconnect_min_closeness"]
                                   if min_closeness is None
                                   else float(min_closeness)),
                    quiet_days=(cfg["reconnect_days"]
                                if days is None else float(days)))
                page, paging = _pq_page(plan, limit, offset)
                return base(plan=page, rows=page,
                            buttons=person_buttons(page),
                            ready=ready, store_state=store_state,
                            **paging)
            if action == "graph":
                from .insights import relationship_graph

                graph = relationship_graph(row_store)
                edges_page, paging = _pq_page(
                    graph["edges"], limit, offset)
                return base(
                    graph={**graph, "edges": edges_page},
                    edges=edges_page, nodes=graph["nodes"],
                    ready=ready, store_state=store_state,
                    **paging)
            if action == "neighbours":
                person, error = resolve_ref(ref)
                if error:
                    return error
                from .insights import neighbours

                result = neighbours(
                    row_store, person["person_id"],
                    depth=1 if depth is None else depth)
                page, paging = _pq_page(
                    result["neighbours"], limit, offset)
                return base(person_id=person["person_id"],
                            depth=result["depth"],
                            neighbours=page, rows=page,
                            ready=ready, store_state=store_state,
                            **paging)
            if action == "path":
                person, error = resolve_ref(ref)
                if error:
                    return error
                other, error = resolve_ref(other_ref.strip())
                if error:
                    return error
                from .insights import path_between

                result = path_between(
                    row_store, person["person_id"],
                    other["person_id"])
                if not result.get("ok"):
                    return _pq_err(
                        "no link path connects them",
                        kind="not_found", action=action, path=[])
                return base(path=result["path"],
                            hops=result["hops"], ready=ready,
                            store_state=store_state)
            if action == "duplicates":
                from .insights import duplicate_candidates

                candidates = duplicate_candidates(people)
                page, paging = _pq_page(candidates, limit, offset)
                return base(candidates=page, rows=page,
                            ready=ready, store_state=store_state,
                            **paging)
            if action == "export":
                exported = []
                for person in people:
                    pid = person["person_id"]
                    exported.append({
                        **person,
                        "links": [r for r in data["links"]
                                  if r["from_person"] == pid
                                  or r["to_person"] == pid],
                        "gifts": [r for r in data["gifts"]
                                  if r["person_id"] == pid],
                        "obligations": [
                            r for r in data["obligations"]
                            if r["person_id"] == pid]})
                page, paging = _pq_page(exported, limit, offset)
                return base(people=page, rows=page, ready=ready,
                            store_state=store_state, **paging)
            # -- writes -------------------------------------------
            if action == "add":
                writable = ensure_service()
                person = writable.add(name or "",
                                      person_id=person_id)
                return base(person=person,
                            buttons=person_buttons([person]),
                            ready=True, store_state="ready")
            if action == "note":
                person, error = resolve_ref(ref)
                if error:
                    return error
                writable = ensure_service()
                note_id = writable.store.add_note(
                    person["person_id"], text.strip())
                updated = writable.store.get(person["person_id"])
                return base(person=updated, note_id=note_id,
                            note=text.strip(),
                            buttons=person_buttons([updated]),
                            ready=True, store_state="ready")
            if action == "link":
                person, error = resolve_ref(ref)
                if error:
                    return error
                other, error = resolve_ref(other_ref.strip())
                if error:
                    return error
                if person["person_id"] == other["person_id"]:
                    return _pq_err(
                        "cannot link a person to themselves",
                        action=action)
                writable = ensure_service()
                link_id = writable.store.add_link(
                    person["person_id"], other["person_id"],
                    (kind or "").strip())
                return base(link_id=link_id,
                            person=writable.store.get(
                                person["person_id"]),
                            ready=True, store_state="ready")
            if action == "gift":
                person, error = resolve_ref(ref)
                if error:
                    return error
                writable = ensure_service()
                gift_id = writable.store.add_gift(
                    person["person_id"],
                    (description or "").strip(),
                    direction.strip().lower(),
                    value_minor=value_minor,
                    currency=(currency or "").strip(),
                    date=(date or "").strip())
                return base(gift_id=gift_id,
                            person=writable.store.get(
                                person["person_id"]),
                            ready=True, store_state="ready")
            if action == "obligation":
                person, error = resolve_ref(ref)
                if error:
                    return error
                writable = ensure_service()
                obligation_id_new = writable.store.link_obligation(
                    person["person_id"],
                    (commitment_id or "").strip() or None,
                    (what or "").strip(),
                    deadline=(deadline or "").strip(),
                    status=(status or "open").strip() or "open")
                return base(
                    obligation_id=obligation_id_new,
                    person=writable.store.get(person["person_id"]),
                    ready=True, store_state="ready")
            if action == "obligation_status":
                writable = ensure_service()
                row = writable.store.set_obligation_status(
                    obligation_id, status.strip())
                if row is None:
                    return _pq_err(
                        "no single obligation matches — show "
                        "lists obligation ids", kind="not_found",
                        action=action, obligation=None)
                return base(obligation=row, ready=True,
                            store_state="ready")
            if action == "merge":
                keep, error = resolve_ref(keep_id.strip())
                if error:
                    return error
                other, error = resolve_ref(merge_id.strip())
                if error:
                    return error
                if keep["person_id"] == other["person_id"]:
                    return _pq_err(
                        "cannot merge a person into themselves",
                        action=action)
                writable = ensure_service()
                result = writable.store.merge_people(
                    keep["person_id"], other["person_id"])
                return base(person=result.get("kept"),
                            kept=result.get("kept"),
                            merged_id=result.get("merged_id"),
                            ready=True, store_state="ready")
            if action == "import":
                writable = ensure_service()
                result = writable.store.import_rows(list(rows))
                errors = result.get("errors", [])
                page, paging = _pq_page(errors, limit, offset)
                return base(
                    inserted=result.get("inserted", 0),
                    import_total=result.get("total", 0),
                    errors=page, errors_total=len(errors),
                    import_ok=bool(result.get("ok")),
                    ready=True, store_state="ready", **paging)
        finally:
            close_service()
    except Exception as exc:  # noqa: BLE001 — named, never raised
        if isinstance(exc, PermissionError):
            return _pq_err(
                "the people spine is owner-context only — "
                "refused", kind="refused", action=action)
        if isinstance(exc, KeyError):
            return _pq_err(
                "no single person matches — list shows ids, "
                "use the full person id", kind="not_found",
                action=action, person=None)
        if isinstance(exc, ValueError):
            return _pq_err(str(exc)[:300], action=action)
        if isinstance(exc, sqlite3.Error):
            return _pq_err(
                "people store is unavailable — named here, "
                "nothing was written", kind="unavailable",
                action=action)
        return _pq_err("people failed", kind="upstream",
                       action=action)
    return _pq_err("people failed", kind="upstream", action=action)


def _department_action(action: str, base: Any, *, query: str,
                       limit: int, offset: int):
    """Catalogue/department reads: spine untouched, reads
    create nothing, paths never leave."""
    from . import department
    from .service import people_config

    if action == "config":
        return base(config=people_config(),
                    workers_env=department.WORKERS_ENV,
                    lane_width=department.resolve_workers())
    if action == "capabilities":
        rows = [
            {"name": "derived-closeness",
             "detail": "closeness is recomputed from interaction "
                       "counters (frequency + recency + owner "
                       "initiation), never assigned"},
            {"name": "append-only-history",
             "detail": "notes/links/gifts/obligations append; "
                       "corrections append; merge keeps the "
                       "merged record marked"},
            {"name": "insights",
             "detail": "distribution, reconnect plan with "
                       "reasons, relationship graph, neighbours, "
                       "introduction path, duplicate candidates "
                       "named for the owner's merge decision"},
            {"name": "owner-context",
             "detail": "the spine is the owner's private record, "
                       "fail-closed; a blank or non-owner actor "
                       "is refused"},
            {"name": "same-name-distinct",
             "detail": "two people sharing a display name get "
                       "distinct ids (-2, -3), never merged "
                       "silently"},
            {"name": "sizing-only",
             "detail": "lane width adapts to the profile "
                       "(NM_PEOPLE_WORKERS, 0 = unlimited); "
                       "capability never shrinks"},
        ]
        needle = query.lower()
        rows = [r for r in rows if needle in r["name"]
                or needle in r["detail"].lower()]
        page, paging = _pq_page(rows, limit, offset)
        return base(capabilities=page, rows=page,
                    workers_env=department.WORKERS_ENV,
                    lane_width=department.resolve_workers(),
                    **paging)
    if action == "department":
        rows = [{"name": name, **spec}
                for name, spec in department.SPECIALISTS.items()
                if query.lower() in name]
        page, paging = _pq_page(rows, limit, offset)
        return base(specialists=page, rows=page,
                    department_name=department.DEPARTMENT, **paging)
    if action == "health":
        report = department.health()
        return base(health=_scrub(report),
                    status_text=report.get("status", "ok"))
    if action == "metrics":
        return base(metrics=_scrub(department.metrics()))
    if action == "learning":
        return base(learning=_scrub(department.learning_stats()))
    if action == "lanes":
        return base(lanes=_scrub(department.lane_stats()))
    if action == "qa":
        report = department.qa_self_check()
        return base(qa=_scrub(report),
                    status_text="ok" if report.get("ok")
                    else "degraded")
    return _pq_err("people failed", kind="upstream", action=action)


def format_people_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces."""
    if not isinstance(out, dict):
        return "people: no result"
    if not out.get("ok"):
        return str(out.get("error") or "people failed")
    action = out.get("action", "")
    from .service import render_people, render_person

    if action in ("list", "search", "export"):
        titles = {"list": "people (closest first)",
                  "search": "matches",
                  "export": "exported people"}
        text = render_people(out.get("people", []),
                             title=titles[action])
        if out.get("has_more"):
            text += (f"\n│ showing {out.get('count')} of "
                     f"{out.get('total')} — page with limit/offset")
        return text
    if action in ("show", "add", "note", "link", "gift",
                  "obligation", "merge") and out.get("person"):
        return render_person(out["person"])
    if action == "closeness":
        if out.get("person"):
            row = out["person"]
            return render_people(
                [row], title=f"closeness — {row['display_name']}")
        return render_people(out.get("ranking", []),
                             title="closeness ranking")
    if action == "status":
        status = out.get("status") or {}
        closest = status.get("closest") or {}
        lines = [
            f"people: {status.get('total', 0)} · with notes: "
            f"{status.get('with_notes', 0)} · needs reconnect: "
            f"{status.get('needs_reconnect', 0)}",
            f"closest: {closest.get('display_name') or '—'}",
            "/people list · /people add <name> · "
            "/people show <name> · /people note <name> <text>",
        ]
        if not out.get("ready"):
            lines.append(
                "store not created yet — nothing recorded until "
                "the first add.")
        return "\n".join(lines)
    if action == "home":
        return (f"people store: {out.get('store')} "
                f"({out.get('store_state')})")
    if action == "actions":
        lines = ["people actions:"]
        for row in out.get("catalogue", []):
            lines.append(f"  {row['name']}"
                         + (" (write)" if row.get("write") else ""))
        if out.get("has_more"):
            lines.append(f"  … {out.get('count')} of "
                         f"{out.get('total')}")
        return "\n".join(lines)
    if action == "distribution":
        dist = out.get("distribution") or {}
        return (f"people distribution: {dist.get('total', 0)} "
                f"people, bands {dist.get('bands', {})}, median "
                f"closeness {dist.get('median_closeness')}")
    if action == "reconnect":
        return render_people(out.get("plan", []),
                             title="needs reconnect")
    if action == "graph":
        return (f"people graph: {out.get('nodes', 0)} people, "
                f"{out.get('total', 0)} link(s)")
    if action == "neighbours":
        return (f"neighbours within {out.get('depth')}: "
                f"{out.get('total', 0)}")
    if action == "path":
        path = out.get("path") or []
        return ("path: " + " → ".join(path)) if path \
            else "no link path connects them"
    if action == "duplicates":
        return (f"duplicate candidates: {out.get('total', 0)} "
                "group(s) — merge is your call")
    if action == "obligation_status":
        row = out.get("obligation") or {}
        return f"obligation {row.get('id')} is now {row.get('status')}."
    if action == "import":
        return (f"imported {out.get('inserted', 0)} new "
                f"person(s) of {out.get('import_total', 0)}; "
                f"{out.get('errors_total', 0)} error(s)")
    if action == "config":
        cfg = out.get("config") or {}
        return (f"people config: result cap "
                f"{cfg.get('max_results') or 'unlimited'} · notes "
                f"cap {cfg.get('max_notes') or 'unlimited'} · "
                f"reconnect after {cfg.get('reconnect_days')}d "
                f"below closeness "
                f"{cfg.get('reconnect_min_closeness')}")
    if action == "capabilities":
        lines = ["people capabilities:"]
        for row in out.get("capabilities", []):
            lines.append(f"  {row['name']}: {row['detail']}")
        return "\n".join(lines)
    if action == "doctor":
        return f"people doctor: {out.get('status_text', 'ok')}"
    if action in ("health", "metrics", "learning", "lanes",
                  "department", "qa"):
        return f"people {action}: " + str(
            out.get("status_text") or "ok")
    return "people: ok"
