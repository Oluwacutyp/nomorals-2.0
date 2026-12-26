"""Wave 231 parity composition: ``identity_query``.

The identity organ (owner-only identity-document expiry
tracking over ``vault:`` references — passport/visa/licence/
id_card/permit/other, expiry/overdue windows, renewal
checklists, the expiry-reminder tick) behind one composed
query: status/home/actions/list/search/show/expiring/overdue/
renew/config/capabilities/doctor/health/metrics/learning/
lanes/department/qa reads (paged, creating nothing) and
add/add_many/update/delete/remind writes (POST-only, so a
vault reference, note or owner binding never rides a query
string).  The brain tool (``iddocs``), the ``nm iddocs`` CLI
and the ``/iddocs`` chat board (Telegram + WhatsApp share the
handler) delegate to this same query, legacy shapes kept at
those surfaces.

Validation runs before the store is touched; garbage types,
bare-string document rows, ``"false"`` truthiness
(confirm/mark_sent), bool-as-number and falsy-zero laundering
(limit/days/expiry 0 widening or defaulting) refuse by name,
and a field that does not belong to an action is named, never
silently ignored.  A missing store reads as empty, not-ready,
and creates nothing; a symlinked store, data directory or
reminder state is refused; a corrupt store (or garbage rows
inside a sound file) is quarantined by name
(``identity_documents.sqlite.corrupt``) and named unavailable,
a corrupt reminder state is quarantined by name too — never
silently emptied into a re-reminder spam or read as a
fabricated zero.  An ambiguous document-id prefix is named as
ambiguous, never folded into not-found.  Owner-context only,
like every identity surface: an actor naming anyone else (or
a blank actor) is refused fail-closed.

Secrets discipline, structural here: only ``vault:``
references are ever stored — a raw document number is refused
before the store is touched and never echoed; no caller-sent
text, filesystem path, owner id or document reference is
echoed back in an error.  Nothing in this composition filters
or moralises what the owner may track; the controls are owner
sovereignty, anti-hijack and reliability only.
"""
from __future__ import annotations

import math
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

__all__ = ["IDENTITY_QUERY_ACTIONS", "identity_is_write",
           "identity_query", "format_identity_query"]

IDENTITY_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "expiring", "overdue", "renew", "config", "capabilities",
    "doctor", "health", "metrics", "learning", "lanes",
    "department", "qa",
    "add", "add_many", "update", "delete", "remind")
_IQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "documents": "list",
               "docs": "list", "create": "add",
               "edit": "update", "remove": "delete",
               "checklist": "renew"}
_IQ_WRITE_ACTIONS = frozenset((
    "add", "add_many", "update", "delete", "remind"))
_IQ_SOURCE = (
    "Devon identity organ (nomorals.identity — owner-only "
    "identity-document expiry tracking over vault references "
    "only, raw document numbers never stored or echoed)")
_IQ_REF_ACTIONS = ("show", "renew", "update", "delete")
_IQ_FIELDS = {
    "query": ("actions", "search", "list", "capabilities",
              "department"),
    "ref": _IQ_REF_ACTIONS,
    "doc_type": ("list", "search", "add", "update"),
    "expiry": ("add", "update"),
    "issued": ("add", "update"),
    "number_ref": ("add", "update"),
    "country": ("add", "update"),
    "notes": ("add", "update"),
    "owner_id": ("add", "list", "search", "expiring",
                 "overdue", "status"),
    "days": ("expiring", "remind"),
    "state": ("list", "search"),
    "rows": ("add_many",),
    "confirm": ("delete",),
    "mark_sent": ("remind",),
}
_IQ_STR_FIELDS = ("query", "ref", "doc_type", "number_ref",
                  "country", "notes", "owner_id", "state")
_IQ_BOOL_FIELDS = ("confirm", "mark_sent")
_IQ_STATES = ("overdue", "expires_today", "expiring_soon", "ok")
# Department/catalogue reads never touch the document store.
_IQ_NO_STORE = frozenset((
    "home", "actions", "config", "capabilities", "health",
    "metrics", "learning", "lanes", "department", "qa"))
_STORE_NAME = "identity_documents.sqlite"


def identity_is_write(action: Any) -> bool:
    """True when the action writes / is POST-only."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _IQ_ALIASES.get(act, act) in _IQ_WRITE_ACTIONS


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


def _iq_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _IQ_SOURCE, **extra}
    out["reply"] = format_identity_query(out)
    return out


def _iq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _scrub(value: Any) -> Any:
    """Paths and owner identifiers never leave in a
    department/doctor payload; quoted values are masked."""
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()
                if key not in ("path", "home", "owner_id",
                               "store")}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, str):
        cleaned = re.sub(r"/(?:[\w.\-]+/)+[\w.\-]*", "<path>", value)
        return re.sub(r"'[^']*'", "'<value>'", cleaned)
    return value


def _store_path(home: Path, store_path: Path | None) -> Path:
    return store_path or (home / "data" / _STORE_NAME)


def _reminder_path(store: Path) -> Path:
    return Path(str(store) + ".reminders.json")


def _symlink_refused(store: Path) -> bool:
    return (store.is_symlink() or store.parent.is_symlink()
            or _reminder_path(store).is_symlink())


def _quarantine(store: Path) -> str:
    """Move a corrupt store aside by name; returns the
    quarantine basename.  Never overwrites an earlier
    quarantine, never silently empties."""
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


def _read_rows(store: Path):
    """(rows, state) — read-only probe + load, creates
    nothing.  state: missing | ready | corrupt | refused.
    Rows are raw dicts; garbage rows are corruption, named by
    the caller, never a silently smaller store."""
    if _symlink_refused(store):
        return None, "refused"
    if not store.is_file():
        quarantined = Path(str(store) + ".corrupt").exists()
        return None, "corrupt" if quarantined else "missing"
    try:
        conn = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
        try:
            conn.row_factory = sqlite3.Row
            table = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='identity_documents'").fetchone()
            if not table:
                # A sound sqlite file with no identity table is
                # not this organ's store — corruption, not empty.
                return None, "corrupt"
            rows = [dict(row) for row in conn.execute(
                "SELECT * FROM identity_documents "
                "ORDER BY expiry_ts ASC")]
        finally:
            conn.close()
    except sqlite3.Error:
        return None, "corrupt"
    return rows, "ready"


def _documents_from_rows(rows: list[dict[str, Any]]):
    """Strict row -> IdentityDocument; None = garbage row."""
    from .documents import IdentityDocument

    docs = []
    for row in rows:
        try:
            docs.append(IdentityDocument.from_dict(row))
        except (ValueError, TypeError, KeyError):
            return None
    return docs


def _doc_dict(doc: Any, now: float, lead_days: float) -> dict[str, Any]:
    from .service import _doc_dict as service_doc_dict

    return service_doc_dict(doc, now, lead_days)


def _parse_when(value: Any, field: str) -> float:
    """Epoch seconds from a number, ISO date or ISO datetime.
    Raises ValueError naming the field only — the value (which
    may be caller content) is never echoed."""
    if isinstance(value, bool):
        raise ValueError(f"{field} must be YYYY-MM-DD or epoch seconds")
    if isinstance(value, (int, float)):
        stamp = float(value)
    elif isinstance(value, str) and value.strip():
        from .service import _parse_expiry

        stamp = _parse_expiry(value.strip())
    else:
        raise ValueError(f"{field} must be YYYY-MM-DD or epoch seconds")
    if not math.isfinite(stamp) or stamp <= 0:
        raise ValueError(f"{field} must be YYYY-MM-DD or epoch seconds")
    return stamp


def identity_query(action: str = "status", *, query: Any = "",
                   ref: Any = None, doc_type: Any = None,
                   expiry: Any = None, issued: Any = None,
                   number_ref: Any = None, country: Any = None,
                   notes: Any = None, owner_id: Any = None,
                   days: Any = None, state: Any = None,
                   rows: Any = None, confirm: Any = None,
                   mark_sent: Any = None, actor: Any = None,
                   limit: Any = 20, offset: Any = 0,
                   home: Any = None, context: Any = None,
                   service: Any = None,
                   store_path: Any = None) -> dict[str, Any]:
    """Compose the identity organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before the store is touched; reads
    create nothing; add/add_many/update/delete/remind are the
    writes (POST-only).  ``service`` is the internal seam for
    surfaces that already hold one (brain tick/tests);
    endpoint and direct callers pass home/context instead."""
    if action is not None and not isinstance(action, str):
        return _iq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _IQ_ALIASES.get(raw, raw)
    if action not in IDENTITY_QUERY_ACTIONS:
        return _iq_err(
            "unknown identity action — "
            + " | ".join(IDENTITY_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _iq_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _iq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(home, (str, Path))
                             or not str(home).strip()
                             or "\x00" in str(home)):
        return _iq_err("home must be a non-blank path",
                       action=action)
    if store_path is not None and (
            not isinstance(store_path, (str, Path))
            or not str(store_path).strip()
            or "\x00" in str(store_path)):
        return _iq_err("store_path must be a non-blank path",
                       action=action)
    # Owner-context scoping, fail-closed: a blank or non-owner
    # actor never falls back to the owner.
    if actor is not None:
        if not isinstance(actor, str):
            return _iq_err("actor must be a string", action=action)
        if actor.strip() != "owner":
            return _iq_err(
                "identity documents are owner-context only — "
                "actor refused", kind="refused", action=action)
    supplied = {"query": query, "ref": ref, "doc_type": doc_type,
                "expiry": expiry, "issued": issued,
                "number_ref": number_ref, "country": country,
                "notes": notes, "owner_id": owner_id,
                "days": days, "state": state, "rows": rows,
                "confirm": confirm, "mark_sent": mark_sent}
    for fname, allowed in _IQ_FIELDS.items():
        val = supplied[fname]
        if val is None:
            continue
        if fname in _IQ_STR_FIELDS:
            if not isinstance(val, str):
                return _iq_err(f"{fname} must be a string",
                               action=action)
            if val.strip() and action not in allowed:
                return _iq_err(
                    f"{fname} does not belong to identity {action}",
                    action=action)
        elif fname in _IQ_BOOL_FIELDS:
            if not isinstance(val, bool):
                return _iq_err(f"{fname} must be a boolean",
                               action=action)
            if action not in allowed:
                return _iq_err(
                    f"{fname} does not belong to identity {action}",
                    action=action)
        elif fname in ("expiry", "issued"):
            if isinstance(val, bool) or not isinstance(
                    val, (str, int, float)):
                return _iq_err(
                    f"{fname} must be YYYY-MM-DD or epoch seconds",
                    action=action)
            if action not in allowed:
                return _iq_err(
                    f"{fname} does not belong to identity {action}",
                    action=action)
        elif fname == "days":
            if isinstance(val, bool) or not isinstance(
                    val, (int, float)) or not math.isfinite(val):
                return _iq_err("days must be a number",
                               action=action)
            if val < 0:
                return _iq_err("days must be >= 0", action=action)
            if action not in allowed:
                return _iq_err(
                    f"days does not belong to identity {action}",
                    action=action)
        elif fname == "rows":
            if isinstance(val, str) or not isinstance(
                    val, (list, tuple)):
                return _iq_err(
                    "rows must be a list, not a bare string",
                    action=action)
            if action not in allowed:
                return _iq_err(
                    f"rows does not belong to identity {action}",
                    action=action)
    from .documents import DOC_TYPES, validate_number_ref

    query = (query or "").strip()
    ref = (ref or "").strip()
    doc_type = (doc_type or "").strip().lower()
    state = (state or "").strip().lower()
    owner_id = owner_id.strip() if isinstance(owner_id, str) else None
    if owner_id is not None and not owner_id:
        return _iq_err("owner_id must be non-blank", action=action)
    if owner_id and any(ord(c) < 32 for c in owner_id):
        return _iq_err("owner_id must be one line", action=action)
    if doc_type and doc_type not in DOC_TYPES:
        return _iq_err(
            "doc_type must be one of " + " | ".join(DOC_TYPES),
            action=action)
    if state and state not in _IQ_STATES:
        return _iq_err(
            "state must be one of " + " | ".join(_IQ_STATES),
            action=action)
    if action == "search" and not query:
        return _iq_err("search needs words", action=action)
    if action in ("show", "renew", "update", "delete") and not ref:
        return _iq_err(f"{action} needs a document ref",
                       action=action)
    expiry_ts = issued_ts = None
    if action == "add":
        if not doc_type:
            return _iq_err(
                "add needs doc_type (" + " | ".join(DOC_TYPES) + ")",
                action=action)
        if expiry is None:
            return _iq_err("add needs expiry (YYYY-MM-DD)",
                           action=action)
        if not (number_ref or "").strip():
            return _iq_err(
                "add needs number_ref (vault:<name> — raw "
                "document numbers are never stored)",
                action=action)
    if action in ("add", "update"):
        if number_ref is not None:
            try:
                validate_number_ref(number_ref)
            except ValueError as exc:
                return _iq_err(str(exc), action=action)
        if expiry is not None:
            try:
                expiry_ts = _parse_when(expiry, "expiry")
            except ValueError as exc:
                return _iq_err(str(exc), action=action)
        if issued is not None:
            try:
                issued_ts = _parse_when(issued, "issued")
            except ValueError as exc:
                return _iq_err(str(exc), action=action)
    if action == "update" and not any(
            supplied[f] is not None for f in (
                "doc_type", "expiry", "issued", "number_ref",
                "country", "notes")):
        return _iq_err(
            "update needs a field to change (doc_type, expiry, "
            "issued, number_ref, country or notes)",
            action=action)
    if action == "delete" and confirm is not True:
        return _iq_err(
            "delete needs confirm=true — it removes the tracked "
            "document for good", action=action)
    clean_rows: list[dict[str, Any]] = []
    if action == "add_many":
        if not rows:
            return _iq_err("add_many needs at least one row",
                           action=action)
        for row in rows:
            if not isinstance(row, dict):
                return _iq_err(
                    "add_many rows must be document mappings",
                    action=action)
            if set(row) - {"doc_type", "expiry", "issued",
                           "number_ref", "country",
                           "issuing_country", "notes",
                           "owner_id"}:
                return _iq_err(
                    "add_many rows carry doc_type, expiry, "
                    "number_ref and optional issued/country/"
                    "notes/owner_id only", action=action)
            row_type = row.get("doc_type")
            if not isinstance(row_type, str) \
                    or row_type.strip().lower() not in DOC_TYPES:
                return _iq_err(
                    "each row needs doc_type (" +
                    " | ".join(DOC_TYPES) + ")", action=action)
            if row.get("expiry") is None:
                return _iq_err("each row needs expiry",
                               action=action)
            row_ref = row.get("number_ref")
            if not isinstance(row_ref, str) or not row_ref.strip():
                return _iq_err(
                    "each row needs number_ref (vault:<name>)",
                    action=action)
            try:
                validate_number_ref(row_ref)
                row_expiry = _parse_when(row["expiry"], "expiry")
                row_issued = (_parse_when(row["issued"], "issued")
                              if row.get("issued") is not None
                              else None)
            except ValueError as exc:
                return _iq_err(str(exc), action=action)
            for fname in ("country", "issuing_country", "notes",
                          "owner_id"):
                if row.get(fname) is not None and not isinstance(
                        row[fname], str):
                    return _iq_err(f"row {fname} must be a string",
                                   action=action)
            if row.get("owner_id") is not None \
                    and not row["owner_id"].strip():
                return _iq_err("row owner_id must be non-blank",
                               action=action)
            clean_rows.append({
                "doc_type": row_type.strip().lower(),
                "expiry_ts": row_expiry, "issued_ts": row_issued,
                "number_ref": row_ref.strip(),
                "country": (row.get("country")
                            or row.get("issuing_country") or ""),
                "notes": row.get("notes") or "",
                "owner_id": (row.get("owner_id") or "owner").strip(),
            })

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _IQ_SOURCE, **extra}
        out["reply"] = format_identity_query(out)
        return out

    home_path = Path(_resolve_home(context, home))
    store = _store_path(
        home_path, Path(str(store_path)) if store_path else None)

    if action == "home":
        _rows, store_state = _read_rows(store)
        return base(home=str(home_path),
                    store_exists=store_state == "ready",
                    store_state=store_state, store=_STORE_NAME,
                    reminder_state=(
                        "present" if _reminder_path(store).is_file()
                        else "missing"))
    if action == "actions":
        needle = query.lower()
        catalogue = [{"name": act,
                      "write": act in _IQ_WRITE_ACTIONS}
                     for act in IDENTITY_QUERY_ACTIONS
                     if needle in act]
        page, paging = _iq_page(catalogue, limit, offset)
        return base(catalogue=page, post_only=sorted(
            _IQ_WRITE_ACTIONS), **paging)

    try:
        if action in _IQ_NO_STORE:
            return _department_action(
                action, base, query=query, limit=limit,
                offset=offset)
        from .service import identity_config

        cfg = identity_config()
        lead = float(cfg["reminder_lead_days"])
        now = time.time()

        # Resolve the document set.  An injected service is the
        # seam (its tracker may be :memory: or port-backed);
        # otherwise reads open the store read-only and create
        # nothing, writes construct the service on the home.
        svc = service
        docs: list[Any] | None = None
        store_state = "ready"
        if svc is not None:
            db_path = str(getattr(svc, "db_path", "") or "")
            if db_path and db_path != ":memory:":
                store = Path(db_path)
                if _symlink_refused(store):
                    return _iq_err(
                        "identity store or reminder state is a "
                        "symlink — refused, nothing read or "
                        "written through it", kind="refused",
                        action=action)
            docs = list(svc.tracker.list(owner=True))
        else:
            raw_rows, store_state = _read_rows(store)
            if store_state == "refused":
                return _iq_err(
                    "identity store or reminder state is a "
                    "symlink — refused, nothing read or written "
                    "through it", kind="refused", action=action)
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
                return _iq_err(
                    "identity store is corrupt — quarantined by "
                    "name and named unavailable, never silently "
                    "emptied", kind="unavailable", action=action,
                    store_state="corrupt", quarantine=quarantine)
            if store_state == "ready":
                docs = _documents_from_rows(raw_rows or [])
                if docs is None:
                    quarantine = _quarantine(store)
                    if action == "doctor":
                        return base(
                            doctor={"ok": False, "store": _STORE_NAME,
                                    "quarantine": quarantine},
                            store_state="corrupt", ready=False,
                            quarantine=quarantine,
                            status_text="degraded")
                    return _iq_err(
                        "identity store holds a garbage document "
                        "row — quarantined by name and named "
                        "unavailable, never read as a smaller "
                        "store", kind="unavailable", action=action,
                        store_state="corrupt",
                        quarantine=quarantine)
            else:
                docs = []
        ready = store_state == "ready"

        def ensure_service():
            """Writable service (creates the store on first
            write); injected service passes through."""
            nonlocal svc
            if svc is None:
                from .service import IdentityService

                store.parent.mkdir(parents=True, exist_ok=True)
                svc = IdentityService(db_path=str(store))
            return svc

        def close_service() -> None:
            if service is None and svc is not None:
                svc.close()

        def resolve_ref(ref_text: str):
            """(document-dict, error) — exact id, unique id
            prefix; ambiguity named, ref never echoed."""
            exact = [d for d in docs if d.id == ref_text]
            if exact:
                return exact[0], None
            matches = [d for d in docs
                       if d.id.startswith(ref_text)]
            if len(matches) == 1:
                return matches[0], None
            if len(matches) > 1:
                candidates = [
                    {"id": d.id, "doc_type": d.doc_type,
                     "expiry_date": _doc_dict(d, now, lead)[
                         "expiry_date"]}
                    for d in matches]
                page, paging = _iq_page(candidates, limit, offset)
                return None, _iq_err(
                    f"ambiguous document ref — {len(matches)} "
                    "documents match; use the full document id",
                    kind="refused", action=action, ambiguous=True,
                    matches=len(matches), candidates=page,
                    document=None, **paging)
            return None, _iq_err(
                "no single document matches — list shows ids, "
                "use the full document id", kind="not_found",
                action=action, document=None)

        def filtered(doc_list: list[Any]) -> list[dict[str, Any]]:
            rows_out = [_doc_dict(d, now, lead) for d in doc_list]
            if owner_id:
                rows_out = [r for r in rows_out
                            if r["owner_id"] == owner_id]
            if doc_type:
                rows_out = [r for r in rows_out
                            if r["doc_type"] == doc_type]
            if state:
                rows_out = [r for r in rows_out
                            if r["state"] == state]
            return rows_out

        from .service import doc_buttons

        try:
            if action == "doctor":
                reminder = _reminder_path(store)
                reminder_state = "missing"
                if reminder.is_file():
                    import json

                    try:
                        loaded = json.loads(
                            reminder.read_text(encoding="utf-8"))
                        reminder_state = (
                            "ready" if isinstance(loaded, dict)
                            else "corrupt")
                    except (ValueError, OSError):
                        reminder_state = "corrupt"
                ok = reminder_state != "corrupt"
                return base(
                    doctor={"ok": ok, "store": _STORE_NAME,
                            "documents": len(docs),
                            "reminder_state": reminder_state},
                    store_state=store_state, ready=ready,
                    status_text="ok" if ok else "degraded")
            if action == "status":
                rows_out = filtered(docs)
                by_type: dict[str, int] = {}
                for row in rows_out:
                    by_type[row["doc_type"]] = \
                        by_type.get(row["doc_type"], 0) + 1
                return base(
                    status={
                        "total": len(rows_out),
                        "overdue": sum(
                            1 for r in rows_out
                            if r["state"] == "overdue"),
                        "expiring_soon": sum(
                            1 for r in rows_out
                            if r["state"] in (
                                "expires_today", "expiring_soon")),
                        "by_type": by_type,
                        "doc_types": list(DOC_TYPES),
                        "next_expiry": (rows_out[0]["expiry_date"]
                                        if rows_out else None),
                        "config": cfg,
                        "reminder_job": "identity expiry reminder",
                    },
                    total=len(rows_out), by_type=by_type,
                    ready=ready, store_state=store_state)
            if action in ("list", "search", "expiring", "overdue"):
                if action == "expiring":
                    window = lead if days is None else float(days)
                    horizon = now + window * 86400
                    chosen = [d for d in docs
                              if d.expiry_ts <= horizon]
                elif action == "overdue":
                    chosen = [d for d in docs if d.expiry_ts < now]
                else:
                    chosen = list(docs)
                rows_out = filtered(chosen)
                if action == "search" or (action == "list"
                                          and query):
                    needle = query.casefold()
                    rows_out = [r for r in rows_out if needle in
                                " ".join([
                                    r["doc_type"],
                                    r["issuing_country"],
                                    r["notes"], r["state"],
                                    r["expiry_date"]]).casefold()]
                page, paging = _iq_page(rows_out, limit, offset)
                return base(
                    documents=page, rows=page,
                    buttons=doc_buttons(page),
                    ready=ready, store_state=store_state, **paging)
            if action in ("show", "renew"):
                doc, error = resolve_ref(ref)
                if error:
                    return error
                row = _doc_dict(doc, now, lead)
                if action == "show":
                    return base(document=row,
                                buttons=doc_buttons([row]),
                                ready=ready,
                                store_state=store_state)
                from .documents import RENEWAL_CHECKLISTS

                steps = [dict(s) for s in sorted(
                    RENEWAL_CHECKLISTS.get(
                        doc.doc_type, RENEWAL_CHECKLISTS["other"]),
                    key=lambda s: s["order"])]
                page, paging = _iq_page(steps, limit, offset)
                return base(document=row, checklist=page,
                            buttons=doc_buttons([row]),
                            ready=ready, store_state=store_state,
                            **paging)
            if action == "add":
                writable = ensure_service()
                row = writable.add(
                    doc_type, expiry_ts, number_ref.strip(),
                    issuing_country=(country or ""),
                    owner_id=owner_id or "owner",
                    notes=(notes or ""),
                    issued=issued_ts, now=now)
                return base(document=row,
                            buttons=doc_buttons([row]),
                            ready=True, store_state="ready")
            if action == "add_many":
                writable = ensure_service()
                added: list[dict[str, Any]] = []
                errors: list[dict[str, Any]] = []
                for index, row_in in enumerate(clean_rows):
                    try:
                        added.append(writable.add(
                            row_in["doc_type"], row_in["expiry_ts"],
                            row_in["number_ref"],
                            issuing_country=row_in["country"],
                            owner_id=row_in["owner_id"],
                            notes=row_in["notes"],
                            issued=row_in["issued_ts"], now=now))
                    except Exception:  # noqa: BLE001 — per-row
                        errors.append({
                            "index": index,
                            "error": "row could not be tracked",
                            "error_kind": "upstream"})
                page, paging = _iq_page(added, limit, offset)
                return base(
                    documents=page, added=page, errors=errors,
                    errors_total=len(errors),
                    add_ok=not errors, ready=True,
                    store_state="ready", **paging)
            if action == "update":
                doc, error = resolve_ref(ref)
                if error:
                    return error
                writable = ensure_service()
                updates: dict[str, Any] = {}
                if doc_type:
                    updates["doc_type"] = doc_type
                if expiry_ts is not None:
                    updates["expiry_ts"] = expiry_ts
                if issued_ts is not None:
                    updates["issued_ts"] = issued_ts
                if number_ref is not None:
                    updates["number_ref"] = number_ref.strip()
                if country is not None:
                    updates["issuing_country"] = country
                if notes is not None:
                    updates["notes"] = notes
                row = writable.update(doc.id, now=now, **updates)
                if row is None:
                    return _iq_err(
                        "no single document matches — list shows "
                        "ids", kind="not_found", action=action,
                        document=None)
                return base(document=row,
                            buttons=doc_buttons([row]),
                            ready=True, store_state="ready")
            if action == "delete":
                doc, error = resolve_ref(ref)
                if error:
                    return error
                writable = ensure_service()
                if not writable.delete(doc.id):
                    return _iq_err(
                        "no single document matches — list shows "
                        "ids", kind="not_found", action=action,
                        document=None)
                return base(deleted=doc.id, document=None,
                            ready=True, store_state="ready")
            if action == "remind":
                writable = ensure_service()
                try:
                    payload = writable.expiry_reminder_payload(
                        now=now,
                        lead_days=(None if days is None
                                   else float(days)),
                        mark_sent=bool(mark_sent))
                except ValueError as exc:
                    message = str(exc)
                    if "reminder state" in message:
                        reminder = _reminder_path(store)
                        quarantine = ""
                        if reminder.is_file() \
                                and not reminder.is_symlink():
                            target = Path(
                                str(reminder) + ".corrupt")
                            counter = 1
                            while target.exists():
                                counter += 1
                                target = Path(
                                    f"{reminder}.corrupt.{counter}")
                            try:
                                reminder.replace(target)
                                quarantine = target.name
                            except OSError:
                                quarantine = target.name
                        return _iq_err(
                            "reminder state is corrupt — "
                            "quarantined by name and named "
                            "unavailable, never silently emptied "
                            "into a re-reminder",
                            kind="unavailable", action=action,
                            quarantine=quarantine)
                    raise
                due = payload.get("due", [])
                page, paging = _iq_page(due, limit, offset)
                return base(
                    due=page, documents=page,
                    due_count=payload.get("due_count", len(due)),
                    overdue_count=payload.get("overdue_count", 0),
                    expiring_count=payload.get(
                        "expiring_count", 0),
                    suppressed_count=len(
                        payload.get("suppressed_ids", [])),
                    lead_days=payload.get("lead_days"),
                    repeat_days=payload.get("repeat_days"),
                    message=payload.get("message", ""),
                    buttons=payload.get("buttons", []),
                    mark_sent=bool(mark_sent),
                    ready=True, store_state="ready", **paging)
        finally:
            close_service()
    except Exception as exc:  # noqa: BLE001 — named, never raised
        if isinstance(exc, PermissionError):
            return _iq_err(
                "identity documents are owner-context only — "
                "refused", kind="refused", action=action)
        if isinstance(exc, KeyError):
            return _iq_err(
                "no single document matches — list shows ids, "
                "use the full document id", kind="not_found",
                action=action, document=None)
        if isinstance(exc, ValueError):
            # Organ validation messages name fields, never the
            # caller value (root-fixed in documents/service).
            return _iq_err(str(exc)[:300], action=action)
        if isinstance(exc, sqlite3.Error):
            return _iq_err(
                "identity store is unavailable — named here, "
                "nothing was written", kind="unavailable",
                action=action)
        return _iq_err("identity failed", kind="upstream",
                       action=action)
    return _iq_err("identity failed", kind="upstream", action=action)


def _department_action(action: str, base: Any, *, query: str,
                       limit: int, offset: int):
    """Catalogue/department reads: document store untouched,
    reads create nothing, paths never leave."""
    from . import department
    from .documents import DOC_TYPES
    from .service import identity_config

    if action == "config":
        cfg = identity_config()
        return base(config=cfg, doc_types=list(DOC_TYPES),
                    workers_env=department.WORKERS_ENV,
                    lane_width=department.resolve_workers())
    if action == "capabilities":
        rows = [
            {"name": "vault-references-only",
             "detail": "only vault:<name> references are stored; "
                       "a raw document number is refused before "
                       "the store and never echoed"},
            {"name": "owner-context",
             "detail": "identity documents are owner-only, "
                       "fail-closed; a blank or non-owner actor "
                       "is refused"},
            {"name": "doc-types",
             "detail": "passport | visa | licence | id_card | "
                       "permit | other; issuing country is free "
                       "text, any country through the same code"},
            {"name": "expiry-windows",
             "detail": "expiring/overdue windows plus the "
                       "reminder tick with lead/repeat dedupe; "
                       "0 lead/repeat is a real setting, never "
                       "widened"},
            {"name": "renewal-checklists",
             "detail": "per-type renewal steps as data, paged"},
            {"name": "sizing-only",
             "detail": "lane width adapts to the profile "
                       "(NM_IDENTITY_WORKERS, 0 = unlimited); "
                       "capability never shrinks"},
        ]
        needle = query.lower()
        rows = [r for r in rows if needle in r["name"]
                or needle in r["detail"].lower()]
        page, paging = _iq_page(rows, limit, offset)
        return base(capabilities=page, rows=page,
                    doc_types=list(DOC_TYPES),
                    workers_env=department.WORKERS_ENV,
                    lane_width=department.resolve_workers(),
                    **paging)
    if action == "department":
        rows = [{"name": name, **spec}
                for name, spec in department.SPECIALISTS.items()
                if query.lower() in name]
        page, paging = _iq_page(rows, limit, offset)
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
            "workers": department.resolve_workers(),
            "owner_override_env": department.WORKERS_ENV,
            "capability_invariant": True}))
    if action == "qa":
        report = department.qa_self_check()
        return base(qa=_scrub(report),
                    status_text="ok" if report.get("ok")
                    else "degraded")
    return _iq_err("identity failed", kind="upstream", action=action)


def format_identity_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces."""
    if not isinstance(out, dict):
        return "identity: no result"
    if not out.get("ok"):
        return str(out.get("error") or "identity failed")
    action = out.get("action", "")
    from .service import render_documents, render_renewal

    if action in ("list", "search", "expiring", "overdue",
                  "add_many"):
        docs = out.get("documents", [])
        titles = {"list": "identity documents",
                  "search": "identity documents",
                  "expiring": "⏰ expiring soon",
                  "overdue": "🔴 overdue documents",
                  "add_many": "tracked 🪪"}
        text = render_documents(docs, title=titles[action])
        if out.get("has_more"):
            text += (f"\n│ showing {out.get('count')} of "
                     f"{out.get('total')} — page with limit/offset")
        if action == "add_many" and out.get("errors_total"):
            text += (f"\n│ {out.get('errors_total')} row(s) "
                     "could not be tracked")
        return text
    if action in ("show", "add", "update") and out.get("document"):
        titles = {"show": "🪪 document", "add": "tracked 🪪",
                  "update": "updated 🪪"}
        return render_documents([out["document"]],
                                title=titles[action])
    if action == "renew" and out.get("document"):
        return render_renewal({
            "document": out["document"],
            "checklist": out.get("checklist", [])})
    if action == "status":
        status = out.get("status") or {}
        lines = [
            f"identity documents: {status.get('total', 0)} "
            f"tracked · overdue {status.get('overdue', 0)} · "
            f"expiring soon {status.get('expiring_soon', 0)}",
            f"next expiry: {status.get('next_expiry') or '—'}",
            "only vault references are stored — never the "
            "document number.",
            "/iddocs list · /iddocs expiring · /iddocs overdue · "
            "/iddocs renew <id>",
        ]
        if not out.get("ready"):
            lines.append(
                "store not created yet — nothing tracked until "
                "the first add.")
        return "\n".join(lines)
    if action == "home":
        return (f"identity store: {out.get('store')} "
                f"({out.get('store_state')}); reminders "
                f"{out.get('reminder_state')}")
    if action == "actions":
        lines = ["identity actions:"]
        for row in out.get("catalogue", []):
            lines.append(f"  {row['name']}"
                         + (" (write)" if row.get("write") else ""))
        if out.get("has_more"):
            lines.append(f"  … {out.get('count')} of "
                         f"{out.get('total')}")
        return "\n".join(lines)
    if action == "delete":
        return f"deleted document {out.get('deleted')}."
    if action == "remind":
        if out.get("message"):
            return str(out["message"])
        return "nothing due for an identity reminder. ✅"
    if action == "config":
        cfg = out.get("config") or {}
        return (f"identity config: lead "
                f"{cfg.get('reminder_lead_days')}d · repeat "
                f"{cfg.get('reminder_repeat_days')}d · reminder "
                f"{'on' if cfg.get('reminder_enabled') else 'off'}"
                f" · result cap "
                f"{cfg.get('max_results') or 'unlimited'}")
    if action == "capabilities":
        lines = ["identity capabilities:"]
        for row in out.get("capabilities", []):
            lines.append(f"  {row['name']}: {row['detail']}")
        return "\n".join(lines)
    if action == "doctor":
        return f"identity doctor: {out.get('status_text', 'ok')}"
    if action in ("health", "metrics", "learning", "lanes",
                  "department", "qa"):
        return f"identity {action}: " + str(
            out.get("status_text") or "ok")
    return "identity: ok"
