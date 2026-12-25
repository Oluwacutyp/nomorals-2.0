"""Burn-note tool: ``burn_note`` — seal and read one-time notes.

Devon seals a note under a fresh random key and hands the link
back; the key travels inside the link and never lives in her
store. The first read returns the text and deletes the row — a
second read finds nothing. One tool, action-dispatched, over
:mod:`nomorals.memory.ephemeral_notes`; the organ owns the seal,
the store, the burn log and the sweep; this module is only the
surface.

``action=seal`` seals text (``text=...``, ``expire=1h|1d|7d|30d|never``
— default 30 days — ``password=...`` adds an extra gate) and
returns the link. ``action=read`` reads once (``code=...``,
``password=...`` when one was set) and returns the text — or an
honest refusal when the note is gone, expired, or the code or
password is wrong. ``action=list`` lists live notes as metadata
only, never contents. ``action=purge`` deletes an unread note
early. ``action=status`` reports the live count, the burn log
length and the sweep job.

The tool never logs a note's text or a link's key — neither is
ever passed to a logger anywhere in this path.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..memory.ephemeral_notes import (
    BURN_NOTE_JOB,
    BURN_NOTE_SPEC,
    BurnNoteStore,
    list_notes,
    parse_expiry,
    purge_note,
    read_note,
    seal_note,
    sweep_expired,
)

__all__ = ["register"]


def _home_of(context: Any) -> str | None:
    settings = (getattr(context, "settings", None)
                if context is not None else None)
    home = (getattr(settings, "home", None)
            if settings is not None else None)
    return str(home) if home else None


def register(registry: Any) -> None:
    """Attach the ``burn_note`` tool."""
    context = registry.context

    @registry.register(
        "burn_note",
        description=(
            "Seal and read burn-after-reading notes: write a note, "
            "get a link, the first read shows it and destroys it — "
            "a second read finds nothing. action=seal seals text "
            "(text=<the note>, expire=<1h|1d|7d|30d|never, default "
            "30d>, password=<optional extra gate>) and returns the "
            "link — the key travels inside the link and never lives "
            "in storage. action=read reads once (code=<the link>, "
            "password=<when one was set>) and returns the text, or "
            "an honest refusal when the note is gone, expired, or "
            "the code or password is wrong. action=list lists live "
            "notes as metadata only, never contents. action=purge "
            "deletes an unread note early (note_id=<id>). "
            "action=status reports the live count, the burn log and "
            "the sweep job. Anyone holding the link can read it "
            "once — that is the design, not a bug."
        ),
        capability=Capability.MEM_WRITE,
    )
    def burn_note_tool(action: str = "seal", text: str = "",
                       code: str = "", expire: str = "",
                       password: str = "",
                       note_id: str = "") -> dict[str, Any]:
        verb = (action or "seal").strip().lower()
        home = _home_of(context)
        if home is None:
            raise ValueError("burn_note needs a home (settings.home)")
        store = BurnNoteStore(home)
        if verb == "seal":
            if not (text or "").strip():
                raise ValueError("burn_note seal needs text")
            try:
                seconds = parse_expiry(expire if expire else None)
            except ValueError as exc:
                raise ValueError(str(exc)) from exc
            return seal_note(store, text, expires_in_s=seconds,
                             password=password or None)
        if verb == "read":
            if not (code or "").strip():
                raise ValueError("burn_note read needs a code")
            return read_note(store, code.strip(),
                             password=password or None)
        if verb == "list":
            return {"ok": True, "action": "list",
                    "notes": list_notes(store)}
        if verb == "purge":
            if not (note_id or "").strip():
                raise ValueError("burn_note purge needs a note_id")
            purged = purge_note(store, note_id.strip())
            return {"ok": purged, "action": "purge",
                    "note_id": note_id.strip(),
                    "error": "" if purged else "no such live note"}
        if verb == "status":
            return {"ok": True, "action": "status",
                    "live": len(list_notes(store)),
                    "burned": len(store.burned_log()),
                    "job": BURN_NOTE_JOB, "spec": BURN_NOTE_SPEC}
        raise ValueError(f"unknown burn_note action {verb!r} "
                         "(seal | read | list | purge | status)")

# --- Wave 138: composed parity query ---
BURN_NOTE_QUERY_ACTIONS = ("status", "home", "expiries", "seal",
                           "read", "list", "purge", "burned", "sweep")
_BQ_SOURCE = ("local burn-note organ (key travels in the link, never "
              "stored; first successful read burns the note)")
_BQ_EXPIRIES = (
    {"spec": "90s", "seconds": 90.0, "note": "ninety seconds"},
    {"spec": "1h", "seconds": 3600.0, "note": "one hour"},
    {"spec": "1d", "seconds": 86400.0, "note": "one day"},
    {"spec": "7d", "seconds": 604800.0, "note": "one week"},
    {"spec": "30d", "seconds": 2592000.0, "note": "default when omitted"},
    {"spec": "never", "seconds": None, "note": "until read or purged"},
)


def _bq_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _BQ_SOURCE}


def burn_note_query(action="status", *, text="", code="", expire="",
                    password="", note_id="", home=None, context=None,
                    limit=20, offset=0):
    """Composed surface over the ephemeral-notes organ exactly
    (seal_note/read_note/list_notes/purge_note/sweep_expired);
    validation before any store touch, no second store, note text
    and link keys never in list/status/burned output."""
    action = str(action or "status").strip().lower()
    if action not in BURN_NOTE_QUERY_ACTIONS:
        return _bq_err(f"unknown burn_note action {action!r} — one of "
                       f"{', '.join(BURN_NOTE_QUERY_ACTIONS)}",
                       action=action)
    for n, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _bq_err(f"{n} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _bq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for n, v in (("text", text), ("code", code), ("expire", expire),
                 ("password", password), ("note_id", note_id)):
        if v is not None and not isinstance(v, str):
            return _bq_err(f"{n} must be a string", action=action)
    text, code = text or "", (code or "").strip()
    expire, password = (expire or "").strip(), password or ""
    note_id = (note_id or "").strip()
    seconds = None
    if action == "seal":
        if not text.strip():
            return _bq_err("seal needs text", action=action)
        try:
            seconds = parse_expiry(expire if expire else None)
        except ValueError as exc:
            return _bq_err(str(exc), action=action)
    if action == "read" and not code:
        return _bq_err("read needs the burn: code", action=action)
    if action == "purge" and not note_id:
        return _bq_err("purge needs a note_id", action=action)
    base = {"ok": True, "action": action,
            "actions": list(BURN_NOTE_QUERY_ACTIONS),
            "source": _BQ_SOURCE,
            "job": BURN_NOTE_JOB, "spec": BURN_NOTE_SPEC}
    if action == "expiries":
        rows = [dict(r) for r in _BQ_EXPIRIES]
        page = rows[offset:offset + limit]
        return {**base, "expiries": page, "count": len(page),
                "total": len(rows),
                "has_more": offset + len(page) < len(rows),
                "note": "any <number><s|m|h|d|w> works, e.g. 45m, 2w"}
    resolved = str(home) if home else _home_of(context)
    if not resolved:
        if action in ("status", "home"):
            return {**base, "live": None, "burned": None,
                    "expiries": [r["spec"] for r in _BQ_EXPIRIES],
                    "note": "no home resolved yet — seal a note and "
                            "Devon hands back a burn: link; first "
                            "read shows it once, then it is gone"}
        return _bq_err("burn_note needs a home (settings.home)",
                       kind="unavailable", action=action)
    store = BurnNoteStore(resolved)
    if action in ("status", "home"):
        return {**base, "live": len(list_notes(store)),
                "burned": len(store.burned_log()),
                "expiries": [r["spec"] for r in _BQ_EXPIRIES],
                "note": "seal returns a burn: link; first read "
                        "shows the note once, then it is gone"}
    if action == "seal":
        try:
            out = seal_note(store, text, expires_in_s=seconds,
                            password=password or None)
        except ValueError as exc:
            return _bq_err(str(exc), action=action)
        return {**base, **out}
    if action == "read":
        out = read_note(store, code, password=password or None)
        if not out.get("ok"):
            kind = ("bad_input" if "not a burn-note code"
                    in str(out.get("error")) else "not_found")
            return _bq_err(str(out.get("error") or "read refused"),
                           kind=kind, action=action)
        return {**base, **out}
    if action == "list":
        rows = list_notes(store)
        page = rows[offset:offset + limit]
        return {**base, "notes": page, "count": len(page),
                "total": len(rows),
                "has_more": offset + len(page) < len(rows)}
    if action == "burned":
        rows = list(reversed(store.burned_log()))
        page = rows[offset:offset + limit]
        return {**base, "burned": page, "count": len(page),
                "total": len(rows),
                "has_more": offset + len(page) < len(rows)}
    if action == "purge":
        if not purge_note(store, note_id):
            return _bq_err("no such live note", kind="not_found",
                           action=action)
        return {**base, "note_id": note_id, "purged": True}
    # sweep
    return {**base, "swept": sweep_expired(store),
            "live": len(list_notes(store))}


def format_burn_note_query(out):
    if not out.get("ok"):
        return f"Burn note: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("status", "home"):
        live = out.get("live")
        return ("Burn notes: seal one and get a burn: link — first "
                "read shows it once, then gone"
                + (f" ({live} live)" if live is not None else ""))
    if a == "expiries":
        return "\n".join(
            f"{r['spec']}: {r['note']}" for r in out["expiries"])
    if a == "seal":
        return (f"Sealed — share this link, it reads once: "
                f"{out['link']}")
    if a == "read":
        return out.get("text") or ""
    if a == "list":
        if not out["notes"]:
            return "No live burn notes."
        return "\n".join(
            f"{r['note_id']} reads_left={r['reads_left']}"
            + (" password" if r["has_password"] else "")
            + (" expired" if r["expired"] else "")
            for r in out["notes"])
    if a == "burned":
        if not out["burned"]:
            return "Nothing burned yet."
        return "\n".join(f"{r['note_id']}: {r['reason']}"
                         for r in out["burned"])
    if a == "purge":
        return f"Purged {out['note_id']} — gone unread."
    if a == "sweep":
        return (f"Swept {out['swept']} expired note(s); "
                f"{out['live']} live.")
    return "Burn note done."
