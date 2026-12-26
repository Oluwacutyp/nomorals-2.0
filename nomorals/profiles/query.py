"""Wave 230 parity composition: ``profiles_query``.

The profiles organ (switchable per-person profiles: stored
owner/devon/custom records plus live member views over the
family roster, the active profile per chat, per-profile
locale/timezone/model-provider/verbosity preferences) behind
one composed query: status/home/actions/list/search/show/
active/export/capabilities/doctor/health/metrics/learning/
lanes/department/qa reads (paged, creating nothing) and
create/update/set/delete/switch/switch_many/import writes
(POST-only, so a name, setting or chat key never rides a query
string).  The brain tool (``profile``), the ``nm profile`` CLI
and the ``/profile`` chat board delegate to this same query,
legacy shapes kept at those surfaces.

Validation runs before the store is touched; garbage types,
bare-string fallback/switch/import lists, ``"false"``
truthiness (replace/confirm), bool-as-number and falsy-zero
laundering (limit 0 widening to every profile) refuse by name,
and a field that does not belong to an action is named, never
silently ignored.  A missing store reads as the two built-ins
(owner/devon always exist), not-ready, and creates nothing; a
symlinked store, data directory, family roster or chat
database is refused; a corrupt store is quarantined by name
(``profiles.json.corrupt``) and named unavailable, a corrupt
roster/member-settings/chat database is named and left
untouched — never silently emptied or read as a fabricated
zero.  An ambiguous profile prefix or name part is named as
ambiguous, never folded into not-found.  Owner-context only,
like every profiles surface: an actor naming anyone else (or
a blank actor) is refused fail-closed, member settings are
the owner's to administer, and no caller-sent text, filesystem
path, chat key or person id is echoed back in an error.

Profile-aware rule, structural here: capability is identical
across profiles — a profile carries preferences and lane
sizing only, never a capability cut, and nothing in this
composition filters or moralises what a profile may do.
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any

__all__ = ["PROFILES_QUERY_ACTIONS", "profiles_is_write",
           "profiles_query", "format_profiles_query"]

PROFILES_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "active", "export", "capabilities", "doctor", "health",
    "metrics", "learning", "lanes", "department", "qa",
    "create", "update", "set", "delete", "switch",
    "switch_many", "import")
_PQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "profiles": "list",
               "current": "active", "add": "create",
               "edit": "update", "remove": "delete",
               "use": "switch"}
_PQ_WRITE_ACTIONS = frozenset((
    "create", "update", "set", "delete", "switch",
    "switch_many", "import"))
_PQ_SOURCE = (
    "Devon profiles organ (nomorals.profiles — switchable "
    "per-person profiles, stored owner/devon/custom records "
    "plus member roster views; capability identical across "
    "profiles, preferences and sizing only; owner-context only)")
_PQ_REF_ACTIONS = ("show", "update", "set", "delete", "switch")
_PQ_SETTING_FIELDS = ("locale", "timezone", "provider",
                      "verbosity", "fallback_chain")
_PQ_FIELDS = {
    "query": ("actions", "search", "list", "capabilities",
              "department"),
    "ref": _PQ_REF_ACTIONS,
    "name": ("create", "update"),
    "kind": ("list", "search", "create"),
    "person_id": ("create",),
    "locale": ("create", "update"),
    "timezone": ("create", "update"),
    "provider": ("create", "update"),
    "verbosity": ("create", "update"),
    "fallback_chain": ("create", "update"),
    "field": ("set",),
    "value": ("set",),
    "chat_key": ("status", "list", "show", "active", "switch"),
    "switches": ("switch_many",),
    "rows": ("import",),
    "replace": ("import",),
    "confirm": ("delete",),
}
_PQ_STR_FIELDS = ("query", "ref", "name", "kind", "person_id",
                  "locale", "timezone", "provider", "verbosity",
                  "field", "chat_key")
_PQ_LIST_FIELDS = ("fallback_chain", "switches", "rows")
_PQ_BOOL_FIELDS = ("replace", "confirm")
_PQ_KINDS = ("owner", "member", "devon", "custom")
# Department/catalogue reads never touch the profile store.
_PQ_NO_STORE = frozenset((
    "home", "actions", "capabilities", "health", "metrics",
    "learning", "lanes", "department", "qa"))


def profiles_is_write(action: Any) -> bool:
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
    out["reply"] = format_profiles_query(out)
    return out


def _pq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scrub(value: Any) -> Any:
    """Paths and person/chat identifiers never leave in a
    department/doctor payload; quoted values are masked."""
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()
                if key not in ("path", "home", "person_id",
                               "chat_key")}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, str):
        cleaned = re.sub(r"/(?:[\w.\-]+/)+[\w.\-]*", "<path>", value)
        return re.sub(r"'[^']*'", "'<value>'", cleaned)
    return value


def _store_state(home: Path, store_path: Path | None) -> str:
    """``missing`` | ``ready`` | ``corrupt`` | ``refused`` —
    read-only probe, creates nothing, never repairs.  The
    quarantine itself happens in the store load, by name."""
    path = store_path or (home / "data" / "profiles.json")
    if path.is_symlink() or path.parent.is_symlink() \
            or path.with_suffix(path.suffix + ".bak").is_symlink():
        return "refused"
    family = home / "family"
    if family.is_symlink() or (family / "members.json").is_symlink():
        return "refused"
    corrupt = path.with_suffix(path.suffix + ".corrupt")
    if not path.exists():
        return "corrupt" if corrupt.exists() else "missing"
    return "ready"


def _db_state(home: Path) -> str:
    """Chat-database state: missing | ready | corrupt | refused."""
    db_path = home / "data" / "nomorals.db"
    if db_path.is_symlink() or db_path.parent.is_symlink():
        return "refused"
    if not db_path.is_file():
        return "missing"
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            conn.execute(
                "SELECT name FROM sqlite_master LIMIT 1").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return "corrupt"
    return "ready"


def _active_id_readonly(home: Path, chat_key: str) -> str | None:
    """Stored active profile id via a read-only connection
    (creates nothing); None = database unreadable/corrupt."""
    db_path = home / "data" / "nomorals.db"
    if not db_path.is_file():
        return ""
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            table = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='chat_profiles'").fetchone()
            if not table:
                return ""
            columns = {row[1] for row in conn.execute(
                "PRAGMA table_info(chat_profiles)")}
            if "active_profile_id" not in columns:
                return ""
            row = conn.execute(
                "SELECT active_profile_id FROM chat_profiles "
                "WHERE chat_key = ?", (chat_key,)).fetchone()
            return str(row[0] or "") if row else ""
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _resolve_service(context: Any, home: Any, service: Any,
                     store_path: Any, *, write_db: bool):
    """(service, home_path, refusal) — internal seams for
    surfaces that already hold a service/context/db; endpoint
    and direct callers pass home/context and the stores under
    that home are the truth.  A switch with no context db
    attaches the home's main database (a write); reads never
    create it."""
    from .service import ProfileService
    from .store import ProfileStore

    home_path = Path(_resolve_home(context, home))
    if service is not None:
        return service, home_path, None
    store = None
    if store_path is not None:
        store = ProfileStore(Path(str(store_path)))
    svc = ProfileService(store=store, context=context,
                         home=str(home_path))
    if write_db and svc.db is None:
        state = _db_state(home_path)
        if state == "refused":
            return None, home_path, (
                "chat database is a symlink — refused, nothing "
                "read or written through it", "refused")
        if state == "corrupt":
            return None, home_path, (
                "chat database is corrupt — named here and left "
                "untouched, never silently emptied", "unavailable")
        try:
            (home_path / "data").mkdir(parents=True, exist_ok=True)
            from ..storage.db import Database

            svc.db = Database(str(home_path / "data" / "nomorals.db"))
        except Exception:
            return None, home_path, (
                "chat database is unavailable — the switch was "
                "not stored", "unavailable")
    return svc, home_path, None


def _profile_row(profile: Any, active_id: str = "") -> dict[str, Any]:
    row = profile.to_dict()
    row["settings"] = profile.settings()
    row["active"] = bool(active_id) and profile.id == active_id
    return row


def profiles_query(action: str = "status", *, query: Any = "",
                   ref: Any = None, name: Any = None,
                   kind: Any = None, person_id: Any = None,
                   locale: Any = None, timezone: Any = None,
                   provider: Any = None, verbosity: Any = None,
                   fallback_chain: Any = None, field: Any = None,
                   value: Any = None, chat_key: Any = None,
                   switches: Any = None, rows: Any = None,
                   replace: Any = None, confirm: Any = None,
                   actor: Any = None, limit: Any = 20,
                   offset: Any = 0, home: Any = None,
                   context: Any = None, service: Any = None,
                   store_path: Any = None) -> dict[str, Any]:
    """Compose the profiles organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before the store is touched; reads
    create nothing; create/update/set/delete/switch/
    switch_many/import are the writes (POST-only).
    ``service``/``context.db``/``store_path`` are the internal
    seams for surfaces that hold them (brain/chat/CLI/tools);
    endpoint and direct callers pass home/context instead."""
    if action is not None and not isinstance(action, str):
        return _pq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _PQ_ALIASES.get(raw, raw)
    if action not in PROFILES_QUERY_ACTIONS:
        return _pq_err(
            "unknown profiles action — "
            + " | ".join(PROFILES_QUERY_ACTIONS), action=action)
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
    # Owner-context scoping, fail-closed: a blank or non-owner
    # actor never falls back to the owner.
    if actor is not None:
        if not isinstance(actor, str):
            return _pq_err("actor must be a string", action=action)
        if actor.strip() != "owner":
            return _pq_err(
                "profiles are owner-context only — actor refused",
                kind="refused", action=action)
    supplied = {"query": query, "ref": ref, "name": name,
                "kind": kind, "person_id": person_id,
                "locale": locale, "timezone": timezone,
                "provider": provider, "verbosity": verbosity,
                "fallback_chain": fallback_chain, "field": field,
                "value": value, "chat_key": chat_key,
                "switches": switches, "rows": rows,
                "replace": replace, "confirm": confirm}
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
                    f"{fname} does not belong to profiles {action}",
                    action=action)
        elif fname in _PQ_LIST_FIELDS:
            if isinstance(val, str) or not isinstance(
                    val, (list, tuple)):
                return _pq_err(
                    f"{fname} must be a list, not a bare string",
                    action=action)
            if action not in allowed:
                return _pq_err(
                    f"{fname} does not belong to profiles {action}",
                    action=action)
        elif fname in _PQ_BOOL_FIELDS:
            if not isinstance(val, bool):
                return _pq_err(f"{fname} must be a boolean",
                               action=action)
            if action not in allowed:
                return _pq_err(
                    f"{fname} does not belong to profiles {action}",
                    action=action)
        elif fname == "value":
            if not isinstance(val, (str, list, tuple)) or (
                    isinstance(val, (list, tuple)) and any(
                        not isinstance(v, str) for v in val)):
                return _pq_err(
                    "value must be a string, or a list of strings "
                    "for fallback_chain", action=action)
            if action not in allowed:
                return _pq_err(
                    f"value does not belong to profiles {action}",
                    action=action)
    query = (query or "").strip()
    ref = (ref or "").strip()
    name = name.strip() if isinstance(name, str) else None
    kind = (kind or "").strip().lower()
    person_id = (person_id or "").strip()
    field = (field or "").strip().lower()
    chat_key = (chat_key or "").strip()
    if chat_key and any(ord(c) < 32 for c in chat_key):
        return _pq_err("chat_key must be one line", action=action)
    if kind:
        allowed_kinds = _PQ_KINDS if action in ("list", "search") \
            else ("custom", "member")
        if kind not in allowed_kinds:
            return _pq_err(
                "kind must be one of " + " | ".join(allowed_kinds),
                action=action)
    if fallback_chain is not None and any(
            not isinstance(v, str) for v in fallback_chain):
        return _pq_err("fallback_chain must be a list of strings",
                       action=action)
    if action == "search" and not query:
        return _pq_err("search needs words", action=action)
    if action in ("update", "set", "delete", "switch") and not ref:
        return _pq_err(f"{action} needs a profile ref",
                       action=action)
    if action == "create" and not name:
        return _pq_err("create needs a name", action=action)
    if action == "create" and kind == "member" and not person_id:
        return _pq_err("a member profile needs person_id",
                       action=action)
    if action == "update":
        if name is not None and not name:
            return _pq_err("a profile needs a name", action=action)
        if not any(supplied[f] is not None for f in (
                "name", "locale", "timezone", "provider",
                "verbosity", "fallback_chain")):
            return _pq_err(
                "update needs a field to change (name, locale, "
                "timezone, provider, verbosity or fallback_chain)",
                action=action)
    if action == "set":
        if field not in ("name",) + _PQ_SETTING_FIELDS:
            return _pq_err(
                "set field must be one of name | "
                + " | ".join(_PQ_SETTING_FIELDS), action=action)
        if value is None:
            return _pq_err(
                "set needs a value (\"\" clears a setting)",
                action=action)
        if field == "fallback_chain" and isinstance(value, str):
            return _pq_err(
                "fallback_chain value must be a list of strings, "
                "not a bare string", action=action)
        if field != "fallback_chain" and not isinstance(value, str):
            return _pq_err(f"{field} value must be a string",
                           action=action)
        if field == "name" and not str(value).strip():
            return _pq_err("a profile needs a name", action=action)
    if action == "delete" and confirm is not True:
        return _pq_err(
            "delete needs confirm=true — it removes the custom "
            "profile for good", action=action)
    if action == "switch" and not chat_key:
        return _pq_err("switch needs a chat_key", action=action)
    if action == "switch_many":
        if not switches:
            return _pq_err(
                "switch_many needs at least one switch",
                action=action)
        for row in switches:
            if not isinstance(row, dict):
                return _pq_err(
                    "each switch must be a mapping", action=action)
            if set(row) - {"chat_key", "profile_id", "ref"}:
                return _pq_err(
                    "switch rows carry chat_key and profile_id "
                    "only", action=action)
            if not isinstance(row.get("chat_key"), str) \
                    or not row["chat_key"].strip() or any(
                        ord(c) < 32 for c in row["chat_key"]):
                return _pq_err(
                    "each switch needs a chat_key string",
                    action=action)
            row_ref = row.get("profile_id", row.get("ref"))
            if not isinstance(row_ref, str) or not row_ref.strip():
                return _pq_err(
                    "each switch needs a profile_id string",
                    action=action)
    if action == "import":
        if not rows:
            return _pq_err("import needs at least one row",
                           action=action)
        if any(not isinstance(r, dict) for r in rows):
            return _pq_err(
                "import rows must be profile mappings",
                action=action)

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _PQ_SOURCE, **extra}
        out["reply"] = format_profiles_query(out)
        return out

    home_path = Path(_resolve_home(context, home))
    store_file = Path(str(store_path)) if store_path else None

    if action == "home":
        state = _store_state(home_path, store_file)
        return base(home=str(home_path),
                    store_exists=state == "ready",
                    store_state=state, store="profiles.json",
                    family_state=("present" if (
                        home_path / "family").is_dir() else "missing"),
                    db_state=_db_state(home_path))
    if action == "actions":
        needle = query.lower()
        catalogue = [{"name": act,
                      "write": act in _PQ_WRITE_ACTIONS}
                     for act in PROFILES_QUERY_ACTIONS
                     if needle in act]
        page, paging = _pq_page(catalogue, limit, offset)
        return base(catalogue=page, post_only=sorted(
            _PQ_WRITE_ACTIONS), **paging)

    try:
        if action in _PQ_NO_STORE:
            return _department_action(
                action, base, query=query, limit=limit,
                offset=offset, home_path=home_path,
                store_file=store_file)
        svc, home_path, refusal = _resolve_service(
            context, home, service, store_path,
            write_db=action in ("switch", "switch_many"))
        if refusal:
            return _pq_err(refusal[0], kind=refusal[1],
                           action=action)
        state = _store_state(home_path, store_file)
        if state == "refused":
            return _pq_err(
                "profile store or family roster is a symlink — "
                "refused, nothing read or written through it",
                kind="refused", action=action)
        # Loading names corruption (quarantine by name) instead
        # of reading builtins as a fabricated truth.
        unreadable = svc.store.unreadable()
        if unreadable and action != "doctor":
            kind_err = "refused" if "symlink" in unreadable \
                else "unavailable"
            return _pq_err(unreadable, kind=kind_err, action=action,
                           store_state="corrupt",
                           quarantine="profiles.json.corrupt")
        ready = state == "ready" or bool(
            getattr(svc.store, "recovered_from_backup", False))

        def active_id() -> str | None:
            """Stored active id for chat_key ("" = owner);
            None = chat database unreadable, named."""
            if not chat_key:
                return ""
            if getattr(svc, "db", None) is not None:
                return svc.active_profile_id(chat_key)
            if _db_state(home_path) == "refused":
                return None
            return _active_id_readonly(home_path, chat_key)

        def resolve_ref(ref_text: str):
            """(profile, error) — exact id, exact name, unique
            id prefix, unique name part; ambiguity named."""
            profiles = svc.list_profiles()
            exact = [p for p in profiles if p.id == ref_text]
            if exact:
                return exact[0], None
            needle = ref_text.casefold()
            stages = (
                [p for p in profiles
                 if p.name.casefold() == needle],
                [p for p in profiles
                 if p.id.casefold().startswith(needle)],
                [p for p in profiles
                 if needle in p.name.casefold()],
            )
            for matches in stages:
                if len(matches) == 1:
                    return matches[0], None
                if len(matches) > 1:
                    candidates = [
                        {"id": p.id, "name": p.name, "kind": p.kind}
                        for p in matches]
                    page, paging = _pq_page(
                        candidates, limit, offset)
                    return None, _pq_err(
                        f"ambiguous profile ref — {len(matches)} "
                        "profiles match; use the full profile id",
                        kind="refused", action=action,
                        ambiguous=True, matches=len(matches),
                        candidates=page, profile=None, **paging)
            return None, _pq_err(
                "no single profile matches — list shows ids, "
                "use the full profile id",
                kind="not_found", action=action, profile=None)

        from .service import profile_buttons

        if action == "doctor":
            doctor = _scrub(svc.store.doctor())
            return base(
                doctor=doctor, store_state=state, ready=ready,
                family_state=("present" if (
                    home_path / "family").is_dir() else "missing"),
                db_state=_db_state(home_path),
                status_text="ok" if doctor.get("ok") else "degraded")
        if action == "status":
            stored_active = active_id()
            if stored_active is None:
                return _pq_err(
                    "chat database is corrupt or refused — named "
                    "here and left untouched",
                    kind="unavailable", action=action)
            status = svc.status()
            if not status.get("ok"):
                return _pq_err(
                    str(status.get("error")
                        or "profiles store is unavailable"),
                    kind="unavailable", action=action,
                    store_state="corrupt")
            profiles = svc.list_profiles()
            active = next(
                (p for p in profiles if p.id == stored_active),
                None) if stored_active else None
            if active is None:
                active = next(p for p in profiles
                              if p.id == "owner")
            return base(
                status=_scrub(status), profiles_total=len(profiles),
                by_kind=status.get("by_kind", {}),
                active_profile_id=active.id,
                profile=_profile_row(active, active.id),
                stored_active_missing=bool(stored_active)
                and active.id != stored_active,
                ready=ready, store_state=state,
                recovered_from_backup=bool(getattr(
                    svc.store, "recovered_from_backup", False)))
        if action in ("list", "search"):
            stored_active = active_id()
            if stored_active is None:
                return _pq_err(
                    "chat database is corrupt or refused — named "
                    "here and left untouched",
                    kind="unavailable", action=action)
            profiles = (svc.search(query) if action == "search"
                        else svc.list_profiles())
            if action == "list" and query:
                needle = query.casefold()
                profiles = [p for p in profiles if needle in
                            " ".join([p.id, p.name, p.kind,
                                      p.provider, p.locale,
                                      p.timezone]).casefold()]
            if kind:
                profiles = [p for p in profiles if p.kind == kind]
            rows_out = [_profile_row(p, stored_active)
                        for p in profiles]
            page, paging = _pq_page(rows_out, limit, offset)
            return base(
                profiles=page, rows=page,
                active_profile_id=stored_active or "owner",
                buttons=profile_buttons(profiles[offset:
                                                 offset + limit]),
                ready=ready, store_state=state, **paging)
        if action in ("show", "active"):
            stored_active = active_id()
            if stored_active is None:
                return _pq_err(
                    "chat database is corrupt or refused — named "
                    "here and left untouched",
                    kind="unavailable", action=action)
            if action == "show" and ref:
                profile, error = resolve_ref(ref)
                if error:
                    return error
            else:
                profiles = svc.list_profiles()
                profile = next(
                    (p for p in profiles if p.id == stored_active),
                    None) if stored_active else None
                if profile is None:
                    profile = next(p for p in profiles
                                   if p.id == "owner")
            return base(
                profile=_profile_row(profile, stored_active),
                active_profile_id=stored_active or "owner",
                buttons=profile_buttons([profile]),
                ready=ready, store_state=state)
        if action == "export":
            exported = svc.store.export_rows()
            page, paging = _pq_page(exported, limit, offset)
            member_views = sum(
                1 for p in svc.list_profiles()
                if p.kind == "member")
            return base(profiles=page, rows=page,
                        member_views_excluded=member_views,
                        ready=ready, store_state=state, **paging)
        if action == "create":
            profile = svc.create_profile(
                name or "", kind=kind or "custom",
                person_id=person_id,
                locale=(locale or "").strip(),
                timezone=(timezone or "").strip(),
                provider=(provider or "").strip(),
                fallback_chain=list(fallback_chain or []),
                verbosity=(verbosity or "").strip())
            return base(profile=_profile_row(profile),
                        buttons=profile_buttons([profile]),
                        ready=True, store_state="ready")
        if action in ("update", "set"):
            profile, error = resolve_ref(ref)
            if error:
                return error
            if action == "set":
                updates: dict[str, Any] = {
                    field: (list(value)
                            if field == "fallback_chain"
                            else str(value).strip())}
            else:
                updates = {}
                if name is not None:
                    updates["name"] = name
                for fname in ("locale", "timezone", "provider",
                              "verbosity"):
                    if supplied[fname] is not None:
                        updates[fname] = supplied[fname].strip()
                if fallback_chain is not None:
                    updates["fallback_chain"] = list(fallback_chain)
            updated = svc.update_profile(profile.id, **updates)
            return base(profile=_profile_row(updated),
                        buttons=profile_buttons([updated]),
                        ready=True, store_state="ready")
        if action == "delete":
            profile, error = resolve_ref(ref)
            if error:
                return error
            if not svc.delete_profile(profile.id):
                return _pq_err(
                    "no single profile matches — list shows ids",
                    kind="not_found", action=action, profile=None)
            return base(deleted=profile.id, profile=None,
                        ready=True, store_state="ready")
        if action == "switch":
            profile, error = resolve_ref(ref)
            if error:
                return error
            switched = svc.switch(chat_key, profile.id)
            return base(
                profile=_profile_row(switched, switched.id),
                active_profile_id=switched.id,
                buttons=profile_buttons([switched]),
                ready=True, store_state="ready")
        if action == "switch_many":
            resolved: list[dict[str, Any]] = []
            errors: list[dict[str, Any]] = []
            for index, row in enumerate(switches):
                row_ref = str(row.get("profile_id")
                              or row.get("ref") or "").strip()
                profile, error = resolve_ref(row_ref)
                if error:
                    errors.append({
                        "index": index,
                        "error": error.get("error"),
                        "error_kind": error.get("error_kind"),
                        "ambiguous": bool(error.get("ambiguous"))})
                else:
                    resolved.append({
                        "index": index,
                        "chat_key": row["chat_key"],
                        "profile_id": profile.id})
            switched: list[dict[str, Any]] = []
            if resolved:
                result = svc.switch_many([
                    {"chat_key": r["chat_key"],
                     "profile_id": r["profile_id"]}
                    for r in resolved])
                by_index = {r["index"]: r for r in resolved}
                for row in result.get("switched", []):
                    original = resolved[row["index"]]
                    switched.append({
                        "index": original["index"],
                        "profile_id": row["profile_id"]})
                for row in result.get("errors", []):
                    original = resolved[row["index"]]
                    errors.append({
                        "index": original["index"],
                        "error": row.get("error"),
                        "error_kind": "upstream"})
                del by_index
            switched.sort(key=lambda r: r["index"])
            errors.sort(key=lambda r: r["index"])
            page, paging = _pq_page(switched, limit, offset)
            # Partial success is named, never folded into a
            # whole-request failure after writes have landed;
            # surfaces rebuild their legacy ok from errors.
            return base(switched=page, errors=errors,
                        errors_total=len(errors),
                        switch_ok=not errors,
                        ready=True, store_state="ready", **paging)
        if action == "import":
            result = svc.store.import_rows(
                list(rows), replace=bool(replace))
            added = result.get("added", [])
            page, paging = _pq_page(added, limit, offset)
            return base(
                added=page, skipped=result.get("skipped", []),
                errors=result.get("errors", []),
                skipped_total=len(result.get("skipped", [])),
                errors_total=len(result.get("errors", [])),
                import_ok=bool(result.get("ok")),
                ready=True, store_state="ready", **paging)
    except Exception as exc:  # noqa: BLE001 — named, never raised
        from .store import ProfileStoreError

        message = str(exc)
        if isinstance(exc, ProfileStoreError):
            kind_err = "refused" if "symlink" in message \
                else "unavailable"
            return _pq_err(message, kind=kind_err, action=action)
        if isinstance(exc, KeyError):
            return _pq_err(
                "no single profile matches — list shows ids, "
                "use the full profile id",
                kind="not_found", action=action, profile=None)
        if isinstance(exc, PermissionError):
            return _pq_err(
                "profiles are owner-context only — refused",
                kind="refused", action=action)
        if isinstance(exc, ValueError):
            refused = any(phrase in message for phrase in (
                "only custom profiles can be deleted",
                "member profile name lives on",
                "built-in profiles cannot be deleted"))
            return _pq_err(message,
                           kind="refused" if refused else "bad_input",
                           action=action)
        if isinstance(exc, RuntimeError):
            return _pq_err(
                "profiles store is unavailable — named here, "
                "nothing was written",
                kind="unavailable", action=action)
        return _pq_err("profiles failed", kind="upstream",
                       action=action)
    return _pq_err("profiles failed", kind="upstream", action=action)


def _department_action(action: str, base: Any, *, query: str,
                       limit: int, offset: int, home_path: Path,
                       store_file: Path | None):
    """Catalogue/department reads: profile store untouched,
    reads create nothing, paths never leave."""
    from . import department
    from .store import PROFILE_KINDS, VERBOSITIES

    if action == "capabilities":
        rows = [
            {"name": "capability-invariant",
             "detail": "capability is identical across profiles; "
                       "a profile never cuts what Devon can do"},
            {"name": "sizing-only",
             "detail": "profiles adapt preferences and lane "
                       "width (NM_PROFILES_WORKERS, 0 = "
                       "unlimited), never depth or capability"},
            {"name": "kinds",
             "detail": "owner | devon | member (roster view) | "
                       "custom:<slug>"},
            {"name": "settings",
             "detail": "locale, timezone, provider + "
                       "fallback_chain, verbosity; blank = "
                       "global default"},
            {"name": "per-chat-active",
             "detail": "the active profile is per chat; "
                       "switching one chat never touches another"},
            {"name": "owner-context",
             "detail": "member settings are administered by "
                       "the household owner only, fail-closed"},
        ]
        needle = query.lower()
        rows = [r for r in rows if needle in r["name"]
                or needle in r["detail"].lower()]
        page, paging = _pq_page(rows, limit, offset)
        return base(
            capabilities=page, rows=page, kinds=list(PROFILE_KINDS),
            verbosities=[v or "(none)" for v in VERBOSITIES],
            settings_fields=list(_PQ_SETTING_FIELDS),
            capability_invariant=True,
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
        return base(lanes=_scrub({
            **department.lane_stats(),
            "owner_override_env": department.WORKERS_ENV,
            "capability_invariant": True}))
    if action == "qa":
        report = department.qa_self_check()
        return base(qa=_scrub(report),
                    status_text="ok" if report.get("ok")
                    else "degraded")
    return _pq_err("profiles failed", kind="upstream", action=action)


def format_profiles_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces."""
    if not isinstance(out, dict):
        return "profiles: no result"
    if not out.get("ok"):
        return str(out.get("error") or "profiles failed")
    action = out.get("action", "")
    from .service import render_profile, render_profiles
    from .store import Profile

    def as_profile(row: dict[str, Any]) -> Profile:
        return Profile.from_dict({
            key: row.get(key) for key in (
                "id", "name", "kind", "locale", "timezone",
                "provider", "fallback_chain", "verbosity",
                "person_id", "created_ts", "updated_ts")})

    if action in ("list", "search"):
        profiles = [as_profile(r) for r in out.get("profiles", [])]
        stored_active = next(
            (r["id"] for r in out.get("profiles", [])
             if r.get("active")), "")
        text = render_profiles(profiles, active_id=stored_active)
        if out.get("has_more"):
            text += (f"\n│ showing {out.get('count')} of "
                     f"{out.get('total')} — page with limit/offset")
        return text
    if action in ("show", "active", "create", "update", "set",
                  "switch") and out.get("profile"):
        row = out["profile"]
        return render_profile(
            as_profile(row),
            active=bool(row.get("active"))
            or action in ("active", "switch"))
    if action == "status":
        profile = out.get("profile") or {}
        lines = [
            f"profiles: {out.get('profiles_total', 0)} "
            f"({', '.join(f'{k} {v}' for k, v in sorted((out.get('by_kind') or {}).items()))})",
            f"active here: {profile.get('name', 'Owner')} "
            f"[{out.get('active_profile_id', 'owner')}]",
            "capability is identical across profiles — "
            "preferences and sizing only.",
            "/profile list · /profile switch <id> · "
            "/profile create <name>",
        ]
        if not out.get("ready"):
            lines.append(
                "store not created yet — built-ins only until "
                "the first write.")
        return "\n".join(lines)
    if action == "home":
        return (f"profiles store: {out.get('store')} "
                f"({out.get('store_state')}); family "
                f"{out.get('family_state')}; chat db "
                f"{out.get('db_state')}")
    if action == "actions":
        lines = ["profiles actions:"]
        for row in out.get("catalogue", []):
            lines.append(f"  {row['name']}"
                         + (" (write)" if row.get("write") else ""))
        if out.get("has_more"):
            lines.append(f"  … {out.get('count')} of "
                         f"{out.get('total')}")
        return "\n".join(lines)
    if action == "delete":
        return f"deleted profile {out.get('deleted')}."
    if action == "switch_many":
        return (f"switched {out.get('total', 0)} chat(s); "
                f"{out.get('errors_total', 0)} error(s)")
    if action == "import":
        return (f"imported {out.get('total', 0)} profile(s); "
                f"{out.get('skipped_total', 0)} skipped, "
                f"{out.get('errors_total', 0)} error(s)")
    if action == "export":
        return (f"exported {out.get('count', 0)} of "
                f"{out.get('total', 0)} stored profile(s); "
                f"{out.get('member_views_excluded', 0)} member "
                "view(s) stay on the roster")
    if action == "capabilities":
        lines = ["profiles capabilities "
                 "(identical across profiles):"]
        for row in out.get("capabilities", []):
            lines.append(f"  {row['name']}: {row['detail']}")
        return "\n".join(lines)
    if action == "doctor":
        return f"profiles doctor: {out.get('status_text', 'ok')}"
    if action in ("health", "metrics", "learning", "lanes",
                  "department", "qa"):
        return f"profiles {action}: " + str(
            out.get("status_text") or "ok")
    return "profiles: ok"
