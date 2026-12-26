"""Wave 235 parity composition: ``birthdays_query``.

The birthdays organ (consent-first contacts, upcoming/banner,
reminder preferences + exactly-once ledger, scheduled wishes,
cake intents, radar sources, vCard import/export) behind one
composed query: status/home/actions/list/search/show/upcoming/
today/banner/wishes/preferences/reminders/radar/commands/
capabilities/doctor/health reads (paged, creating nothing) and
add/consent/forget/wish/wish_cancel/preference_set/
reminders_claim/dispatch/export/import writes (POST-only, so a
name, date, message, card or export never rides a query string).
The ``/birthday`` + ``/birthdays`` chat commands (Telegram +
WhatsApp share the handler) delegate to this same query.

Tenant isolation is absolute: every read/write is scoped to one
tenant, consent is per-tenant and never fabricated, a pending/
opted-out/revoked person is invisible to upcoming/banner and
their record shows only to themselves or a trusted owner/admin
context, age shows only with age consent, and wishes send only
while wish consent stands.  Validation runs before the store is
touched; garbage types, bare-string lists, ``"false"`` truthiness
and falsy-zero laundering refuse by name.  Reads create nothing:
a missing db reads empty not-ready, a symlinked db/parent is
refused, and a corrupt db is named unavailable — never emptied.
No caller-sent id, date, message or path is echoed in an error.
Consent/privacy controls are the person's own sovereignty; no
moral gate is added.
"""
from __future__ import annotations

import os
import re
import sqlite3
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any

__all__ = ["BIRTHDAYS_QUERY_ACTIONS", "birthdays_is_write",
           "birthdays_query", "format_birthdays_query"]

BIRTHDAYS_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "search", "show",
    "upcoming", "today", "banner", "wishes", "preferences",
    "reminders", "radar", "commands", "capabilities", "doctor",
    "health", "add", "consent", "forget", "wish", "wish_cancel",
    "preference_set", "reminders_claim", "dispatch", "export",
    "import")
_BQ_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "help": "actions", "opt_in": "consent",
               "opt_out": "consent", "cancel_wish": "wish_cancel",
               "preference": "preference_set", "prefs": "preferences"}
_BQ_WRITE_ACTIONS = frozenset((
    "add", "consent", "forget", "wish", "wish_cancel",
    "preference_set", "reminders_claim", "dispatch", "export",
    "import"))
_BQ_SOURCE = ("Devon birthdays organ (nomorals.birthdays — "
              "consent-first, tenant-isolated, exactly-once "
              "reminders/wishes)")
_FIELDS = {
    "query": ("actions", "search", "capabilities", "commands"),
    "tenant_id": BIRTHDAYS_QUERY_ACTIONS,
    "actor_id": BIRTHDAYS_QUERY_ACTIONS,
    "contact_id": ("show", "add", "consent", "forget", "wish",
                   "export"),
    "name": ("add",), "date": ("add",), "consent": ("add", "consent"),
    "share_in_groups": ("add", "consent"),
    "show_age": ("add", "consent"),
    "receive_wishes": ("add", "consent"),
    "timezone": ("add", "preference_set"),
    "leap_day_policy": ("add",), "source": ("add",),
    "source_detail": ("add",), "evidence_ref": ("add", "import"),
    "within_days": ("upcoming", "banner"),
    "from_date": ("upcoming", "today", "banner"),
    "group_id": ("banner",), "member_ids": ("banner", "upcoming"),
    "group_visible_only": ("upcoming",),
    "subscriber_id": ("preferences", "preference_set"),
    "advance_days": ("preference_set",), "at_time": ("preference_set",),
    "enabled": ("preference_set",),
    "message": ("wish",), "send_at": ("wish",),
    "occurrence": ("wish",), "channel": ("wish",),
    "include_cake_sticker": ("wish",),
    "wish_id": ("wish_cancel",), "status_filter": ("wishes",),
    "cards": ("import",),
    "trust_consent_assertions": ("import",),
    "confirm": ("forget", "dispatch"),
}
_STR_FIELDS = ("query", "tenant_id", "actor_id", "contact_id", "name",
               "date", "consent", "timezone", "leap_day_policy",
               "source", "source_detail", "evidence_ref", "from_date",
               "group_id", "subscriber_id", "at_time", "message",
               "send_at", "occurrence", "channel", "wish_id",
               "status_filter")
_BOOL_FIELDS = ("share_in_groups", "show_age", "receive_wishes",
                "group_visible_only", "enabled",
                "include_cake_sticker", "trust_consent_assertions",
                "confirm")
_NO_STORE = frozenset(("home", "actions", "radar", "commands",
                       "capabilities", "doctor", "health"))


def birthdays_is_write(action: Any) -> bool:
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _BQ_ALIASES.get(act, act) in _BQ_WRITE_ACTIONS


def _home(context: Any, home: Any) -> Path:
    if isinstance(home, (str, Path)) and str(home).strip():
        return Path(os.path.expanduser(str(home).strip()))
    settings = getattr(context, "settings", None) if context else None
    for cand in (getattr(settings, "home_path", None),
                 getattr(settings, "home", None),
                 getattr(context, "home", None) if context else None):
        if isinstance(cand, (str, Path)) and str(cand).strip():
            return Path(os.path.expanduser(str(cand).strip()))
    for name in ("NM_HOME", "NOMORALS_HOME"):
        env = (os.environ.get(name) or "").strip()
        if env:
            return Path(os.path.expanduser(env))
    return Path.home() / ".nomorals"


def _err(message: str, kind: str = "bad_input", action: str = "",
         **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _BQ_SOURCE, **extra}
    out["reply"] = format_birthdays_query(out)
    return out


def _page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _contact_row(c: Any, *, full: bool) -> dict[str, Any]:
    row = {"contact_id": c.contact_id, "display_name": c.display_name,
           "consent": c.consent.value,
           "share_in_groups": c.share_in_groups,
           "show_age": c.show_age, "receive_wishes": c.receive_wishes,
           "timezone": c.timezone,
           "leap_day_policy": c.leap_day_policy.value,
           "source": c.source.value}
    if full:
        row["birthday"] = c.birthday.iso()
        row["source_detail"] = c.source_detail
        row["recorded_by"] = c.recorded_by
    return row


def _entry_row(e: Any) -> dict[str, Any]:
    return {"contact_id": e.contact_id, "display_name": e.display_name,
            "occurrence": e.occurrence.isoformat(),
            "turning_age": e.turning_age, "is_today": e.is_today,
            "days_until": e.days_until, "milestone": e.milestone,
            "text": e.text()}


def _wish_row(w: Any, *, content: bool) -> dict[str, Any]:
    row = {"wish_id": w.wish_id, "contact_id": w.contact_id,
           "sender_id": w.sender_id,
           "occurrence": w.occurrence.isoformat(),
           "send_at": w.send_at.isoformat(), "channel": w.channel,
           "include_cake_sticker": w.include_cake_sticker,
           "status": w.status.value, "attempts": w.attempts}
    if content:
        row["message"] = w.message
    return row


def birthdays_query(action: str = "status", *, query: Any = "",
                    tenant_id: Any = None, actor_id: Any = None,
                    contact_id: Any = None, name: Any = None,
                    date: Any = None, consent: Any = None,
                    share_in_groups: Any = None, show_age: Any = None,
                    receive_wishes: Any = None, timezone: Any = None,
                    leap_day_policy: Any = None, source: Any = None,
                    source_detail: Any = None, evidence_ref: Any = None,
                    within_days: Any = None, from_date: Any = None,
                    group_id: Any = None, member_ids: Any = None,
                    group_visible_only: Any = None,
                    subscriber_id: Any = None, advance_days: Any = None,
                    at_time: Any = None, enabled: Any = None,
                    message: Any = None, send_at: Any = None,
                    occurrence: Any = None, channel: Any = None,
                    include_cake_sticker: Any = None,
                    wish_id: Any = None, status_filter: Any = None,
                    cards: Any = None,
                    trust_consent_assertions: Any = None,
                    confirm: Any = None, actor: Any = None,
                    limit: Any = 20, offset: Any = 0, home: Any = None,
                    db_path: Any = None, context: Any = None,
                    service: Any = None, trusted_admin: bool = False,
                    now: Any = None) -> dict[str, Any]:
    """Compose the birthdays organ exactly. ``limit``/``offset``
    page every list. Validation before the store is touched;
    reads create nothing; writes/export/import/dispatch are
    POST-only. ``service``/``trusted_admin``/``now`` are internal
    seams (chat/tests), never endpoint fields."""
    if action is not None and not isinstance(action, str):
        return _err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _BQ_ALIASES.get(raw, raw)
    if action not in BIRTHDAYS_QUERY_ACTIONS:
        return _err("unknown birthdays action — "
                    + " | ".join(BIRTHDAYS_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _err(f"{fname} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _err("limit must be >= 1 and offset >= 0", action=action)
    for fname, val in (("home", home), ("db_path", db_path)):
        if val is not None and (not isinstance(val, (str, Path))
                                or not str(val).strip()
                                or "\x00" in str(val)):
            return _err(f"{fname} must be a non-blank path", action=action)
    if actor is not None:
        if not isinstance(actor, str) or actor.strip() != "owner":
            return _err("birthdays endpoint is owner-context only "
                        "— actor refused", kind="refused", action=action)
        trusted_admin = True
    supplied = {"query": query, "tenant_id": tenant_id,
                "actor_id": actor_id, "contact_id": contact_id,
                "name": name, "date": date, "consent": consent,
                "share_in_groups": share_in_groups,
                "show_age": show_age, "receive_wishes": receive_wishes,
                "timezone": timezone, "leap_day_policy": leap_day_policy,
                "source": source, "source_detail": source_detail,
                "evidence_ref": evidence_ref, "within_days": within_days,
                "from_date": from_date, "group_id": group_id,
                "member_ids": member_ids,
                "group_visible_only": group_visible_only,
                "subscriber_id": subscriber_id,
                "advance_days": advance_days, "at_time": at_time,
                "enabled": enabled, "message": message,
                "send_at": send_at, "occurrence": occurrence,
                "channel": channel,
                "include_cake_sticker": include_cake_sticker,
                "wish_id": wish_id, "status_filter": status_filter,
                "cards": cards,
                "trust_consent_assertions": trust_consent_assertions,
                "confirm": confirm}
    for fname, val in supplied.items():
        if val in (None, ""):
            continue
        if action not in _FIELDS[fname]:
            return _err(f"{fname} does not belong to {action}",
                        action=action)
        if fname in _STR_FIELDS and not isinstance(val, str):
            return _err(f"{fname} must be a string", action=action)
        if fname in _BOOL_FIELDS and not isinstance(val, bool):
            return _err(f"{fname} must be a boolean", action=action)
    if within_days is not None and (isinstance(within_days, bool)
                                    or not isinstance(within_days, int)
                                    or not 0 <= within_days <= 3660):
        return _err("within_days must be an integer in 0..3660",
                    action=action)
    if member_ids is not None and (
            isinstance(member_ids, (str, bytes))
            or not isinstance(member_ids, (list, tuple))
            or any(not isinstance(m, str) or not m.strip()
                   for m in member_ids)):
        return _err("member_ids must be a list of strings", action=action)
    if advance_days is not None and (
            isinstance(advance_days, (str, bytes))
            or not isinstance(advance_days, (list, tuple))
            or any(isinstance(d, bool) or not isinstance(d, int)
                   for d in advance_days)):
        return _err("advance_days must be a list of integers",
                    action=action)
    if cards is not None and (isinstance(cards, (str, bytes, dict))
                              or not isinstance(cards, (list, tuple))):
        return _err("cards must be a list of objects", action=action)
    tenant = tenant_id.strip() if isinstance(tenant_id, str) \
        and tenant_id.strip() else "owner"
    actor_name = actor_id.strip() if isinstance(actor_id, str) \
        and actor_id.strip() else "owner"
    if actor_name == "owner":
        trusted_admin = True
    # Parse typed fields before touching the store.
    parsed_from = None
    if from_date:
        try:
            parsed_from = datetime.strptime(
                from_date.strip(), "%Y-%m-%d").date()
        except ValueError:
            return _err("from_date must be YYYY-MM-DD", action=action)
    parsed_send = None
    if send_at:
        try:
            parsed_send = datetime.fromisoformat(send_at.strip())
        except ValueError:
            return _err("send_at must be an ISO datetime", action=action)
        if parsed_send.tzinfo is None:
            return _err("send_at must be timezone-aware", action=action)
    parsed_occ = None
    if occurrence:
        try:
            parsed_occ = datetime.strptime(
                occurrence.strip(), "%Y-%m-%d").date()
        except ValueError:
            return _err("occurrence must be YYYY-MM-DD", action=action)
    parsed_time = None
    if at_time:
        try:
            parsed_time = time.fromisoformat(at_time.strip())
        except ValueError:
            return _err("at_time must be HH:MM", action=action)
        if parsed_time.tzinfo is not None:
            return _err("at_time must be a wall-clock time", action=action)
    if now is not None and (not isinstance(now, datetime)
                            or now.tzinfo is None):
        return _err("now must be timezone-aware", action=action)
    now = now or datetime.now(UTC)

    def done(payload: dict[str, Any]) -> dict[str, Any]:
        out = {"ok": True, "action": action, "tenant_id": tenant,
               "source": _BQ_SOURCE, **payload}
        out["reply"] = format_birthdays_query(out)
        return out

    if action in _NO_STORE:
        from .intents import declared_commands
        from .radar_sources import radar_source_descriptors
        if action == "home":
            return done({"ready": True, "actions": list(
                BIRTHDAYS_QUERY_ACTIONS),
                "writes": sorted(_BQ_WRITE_ACTIONS),
                "hint": "/birthdays upcoming 14 · /birthday add "
                        "<id> <YYYY-MM-DD> --groups"})
        if action == "actions":
            rows = [{"action": a, "write": a in _BQ_WRITE_ACTIONS}
                    for a in BIRTHDAYS_QUERY_ACTIONS
                    if not query or query.strip().lower() in a]
            page, meta = _page(rows, limit, offset)
            return done({"actions": page, **meta})
        if action == "radar":
            rows = [dict(d) if isinstance(d, dict) else
                    {"name": getattr(d, "name", str(d))}
                    for d in radar_source_descriptors()]
            page, meta = _page(rows, limit, offset)
            return done({"radar_sources": page, **meta})
        if action == "commands":
            rows = [c for c in declared_commands()
                    if not query or query.strip().lower()
                    in str(c).lower()]
            page, meta = _page(rows, limit, offset)
            return done({"commands": page, **meta})
        if action == "capabilities":
            rows = [{"capability": c} for c in (
                "consent-first contacts", "tenant isolation",
                "upcoming/today/banner any group size",
                "reminder preferences + exactly-once ledger",
                "scheduled wishes consent rechecked at send",
                "leap-day policy", "cake reaction/sticker intents",
                "vCard import/export with provenance",
                "radar sources")
                if not query or query.strip().lower() in c]
            page, meta = _page(rows, limit, offset)
            return done({"capabilities": page, **meta})
        return done({"ready": True, "health": "ok",
                     "doctor": "birthdays organ composed; consent "
                               "per tenant, wishes exactly-once"})

    # Resolve store without creating anything on reads.
    svc = service
    own_svc = False
    db = None
    if svc is None:
        db = Path(os.path.expanduser(str(db_path).strip())) \
            if db_path else _home(context, home) / "birthdays.db"
        if db.is_symlink() or db.parent.is_symlink():
            return _err("birthdays db is a symlink — refused",
                        kind="refused", action=action)
        if not db.is_file() and action not in _BQ_WRITE_ACTIONS:
            if action == "status":
                return done({"ready": False, "contacts": None,
                             "opted_in": None, "wishes": None,
                             "hint": "no birthdays yet — /birthday "
                                     "add <id> <YYYY-MM-DD>"})
            return done({"ready": False, "items": [], "count": 0,
                         "total": 0, "has_more": False})
        try:
            from .service import BirthdayService
            svc = BirthdayService(db_path=db)
            own_svc = True
        except (OSError, sqlite3.Error, ValueError):
            return _err("birthdays store unavailable",
                        kind="unavailable", action=action)
    try:
        from .models import (BirthdaySource, ConsentState,
                             LeapDayPolicy, WishStatus)
        if action == "status":
            contacts = svc.list_contacts(tenant)
            wishes = svc.list_wishes(tenant)
            return done({"ready": True, "contacts": len(contacts),
                         "opted_in": sum(1 for c in contacts
                                         if c.opted_in),
                         "wishes": len(wishes),
                         "preferences": len(
                             svc.store.list_all_preferences(tenant))})
        if action in ("list", "search"):
            contacts = svc.list_contacts(tenant)
            if not trusted_admin:
                contacts = [c for c in contacts if c.opted_in
                            or c.contact_id == actor_name]
            if action == "search":
                needle = (query or "").strip().lower()
                if not needle:
                    return _err("search needs a query", action=action)
                contacts = [c for c in contacts
                            if needle in c.display_name.lower()
                            or needle in c.contact_id.lower()]
            rows = [_contact_row(c, full=trusted_admin
                                 or c.contact_id == actor_name)
                    for c in contacts]
            page, meta = _page(rows, limit, offset)
            return done({"items": page, **meta})
        if action == "show":
            if not contact_id:
                return _err("show needs contact_id", action=action)
            contact = svc.get_contact(tenant, contact_id.strip())
            if contact is None:
                return _err("no birthday contact in tenant",
                            kind="not_found", action=action)
            if not (contact.opted_in or trusted_admin
                    or contact_id.strip() == actor_name):
                return _err("birthday stays private until opt-in",
                            kind="refused", action=action)
            full = trusted_admin or contact_id.strip() == actor_name
            return done({"contact": _contact_row(contact, full=full)})
        if action in ("upcoming", "today", "banner"):
            days = 0 if action == "today" else (
                within_days if within_days is not None else
                7 if action == "banner" else 30)
            if action == "banner" and group_id:
                members = list(member_ids or ())
                banner = svc.group_banner(
                    tenant, group_id.strip(), members,
                    on_date=parsed_from, upcoming_days=days)
                rows = [_entry_row(e) for e in banner.entries]
                page, meta = _page(rows, limit, offset)
                return done({"items": page, "group_size": len(members),
                             "intents": svc.banner_intents(banner),
                             **meta})
            entries = svc.upcoming(
                tenant, within_days=days, from_date=parsed_from,
                member_ids=list(member_ids) if member_ids else None,
                group_visible_only=bool(group_visible_only)
                or action == "banner")
            rows = [_entry_row(e) for e in entries]
            page, meta = _page(rows, limit, offset)
            return done({"items": page, "within_days": days, **meta})
        if action == "wishes":
            status = None
            if status_filter:
                try:
                    status = WishStatus(status_filter.strip().lower())
                except ValueError:
                    return _err("unknown wish status", action=action)
            wishes = svc.list_wishes(tenant, status=status)
            if not trusted_admin:
                wishes = [w for w in wishes
                          if w.sender_id == actor_name
                          or w.contact_id == actor_name]
            rows = [_wish_row(w, content=trusted_admin
                              or w.sender_id == actor_name)
                    for w in wishes]
            page, meta = _page(rows, limit, offset)
            return done({"items": page, **meta})
        if action == "preferences":
            prefs = svc.store.list_all_preferences(tenant)
            if subscriber_id:
                prefs = [p for p in prefs
                         if p.subscriber_id == subscriber_id.strip()]
            if not trusted_admin:
                prefs = [p for p in prefs
                         if p.subscriber_id == actor_name]
            rows = [{"subscriber_id": p.subscriber_id,
                     "timezone": p.timezone,
                     "advance_days": list(p.advance_days),
                     "at_time": p.at_time.strftime("%H:%M"),
                     "enabled": p.enabled} for p in prefs]
            page, meta = _page(rows, limit, offset)
            return done({"items": page, **meta})
        if action in ("reminders", "reminders_claim"):
            due = svc.due_reminders(
                tenant, now=now, claim=action == "reminders_claim")
            if not trusted_admin:
                due = [r for r in due if r.subscriber_id == actor_name]
            rows = [{"subscriber_id": r.subscriber_id,
                     "contact_id": r.contact_id,
                     "display_name": r.display_name,
                     "occurrence": r.occurrence.isoformat(),
                     "advance_days": r.advance_days,
                     "turning_age": r.turning_age,
                     "timezone": r.timezone, "text": r.text()}
                    for r in due]
            page, meta = _page(rows, limit, offset)
            return done({"items": page,
                         "claimed": action == "reminders_claim",
                         **meta})
        # ---- writes ----
        if action == "add":
            if not contact_id or not date:
                return _err("add needs contact_id and date",
                            action=action)
            cid = contact_id.strip()
            self_add = cid == actor_name
            try:
                consent_value = ConsentState(
                    consent.strip().lower()) if consent else (
                    ConsentState.OPTED_IN if self_add
                    else ConsentState.PENDING)
                source_value = BirthdaySource(
                    source.strip().lower()) if source else \
                    BirthdaySource.MANUAL_ENTRY
                leap_value = LeapDayPolicy(
                    leap_day_policy.strip().lower()) \
                    if leap_day_policy else LeapDayPolicy.FEB_28
            except ValueError:
                return _err("invalid consent/source/leap_day_policy",
                            action=action)
            if consent_value is ConsentState.OPTED_IN and not (
                    self_add or trusted_admin):
                return _err("only the person themselves can opt in",
                            kind="refused", action=action)
            contact = svc.add_contact(
                tenant, cid, (name or cid).strip(), date.strip(),
                consent=consent_value,
                share_in_groups=bool(share_in_groups),
                show_age=bool(show_age),
                receive_wishes=bool(receive_wishes) or self_add,
                timezone=(timezone or "UTC").strip(),
                leap_day_policy=leap_value, source=source_value,
                source_detail=(source_detail or "").strip(),
                recorded_by=actor_name,
                evidence_ref=(evidence_ref or "").strip(), now=now)
            return done({"contact": _contact_row(contact, full=True)})
        if action == "consent":
            if not contact_id or not consent:
                return _err("consent needs contact_id and consent",
                            action=action)
            cid = contact_id.strip()
            if cid != actor_name and not trusted_admin:
                return _err("consent is personal — refused",
                            kind="refused", action=action)
            try:
                consent_value = ConsentState(consent.strip().lower())
            except ValueError:
                return _err("invalid consent value", action=action)
            contact = svc.set_consent(
                tenant, cid, consent_value,
                share_in_groups=share_in_groups, show_age=show_age,
                receive_wishes=receive_wishes,
                updated_by=actor_name, now=now)
            return done({"contact": _contact_row(contact, full=True)})
        if action == "forget":
            if not contact_id:
                return _err("forget needs contact_id", action=action)
            if confirm is not True:
                return _err("forget needs confirm=true", action=action)
            cid = contact_id.strip()
            if cid != actor_name and not trusted_admin:
                return _err("only the person themselves can erase "
                            "their record", kind="refused",
                            action=action)
            gone = svc.forget_contact(tenant, cid)
            if not gone:
                return _err("no birthday contact in tenant",
                            kind="not_found", action=action)
            return done({"forgotten": True})
        if action == "wish":
            if not contact_id or not message:
                return _err("wish needs contact_id and message",
                            action=action)
            if parsed_send is not None:
                wish, created = svc.schedule_wish(
                    tenant, contact_id.strip(), actor_name,
                    message=message, send_at=parsed_send,
                    occurrence=parsed_occ,
                    channel=(channel or "dm").strip(),
                    include_cake_sticker=bool(include_cake_sticker),
                    now=now)
            else:
                wish, created = svc.schedule_wish_for_next_birthday(
                    tenant, contact_id.strip(), actor_name,
                    message=message,
                    channel=(channel or "dm").strip(),
                    include_cake_sticker=bool(include_cake_sticker),
                    now=now)
            return done({"wish": _wish_row(wish, content=True),
                         "created": created})
        if action == "wish_cancel":
            if not wish_id:
                return _err("wish_cancel needs wish_id", action=action)
            wish = svc.store.get_wish(tenant, wish_id.strip())
            if wish is None:
                return _err("no wish in tenant", kind="not_found",
                            action=action)
            if wish.sender_id != actor_name and not trusted_admin:
                return _err("only the sender can cancel a wish",
                            kind="refused", action=action)
            cancelled = svc.cancel_wish(tenant, wish_id.strip())
            return done({"cancelled": cancelled})
        if action == "preference_set":
            subscriber = (subscriber_id or actor_name).strip()
            if subscriber != actor_name and not trusted_admin:
                return _err("preferences are personal — refused",
                            kind="refused", action=action)
            pref = svc.set_reminder_preference(
                tenant, subscriber,
                timezone=(timezone or "UTC").strip(),
                advance_days=tuple(advance_days)
                if advance_days is not None else (7, 1, 0),
                at_time=parsed_time or time(9, 0),
                enabled=True if enabled is None else enabled)
            return done({"preference": {
                "subscriber_id": pref.subscriber_id,
                "timezone": pref.timezone,
                "advance_days": list(pref.advance_days),
                "at_time": pref.at_time.strftime("%H:%M"),
                "enabled": pref.enabled}})
        if action == "dispatch":
            if confirm is not True:
                return _err("dispatch needs confirm=true", action=action)
            if not trusted_admin:
                return _err("dispatch is owner-context only",
                            kind="refused", action=action)
            sent = svc.dispatch_due_wishes(now=now, limit=limit)
            rows = [_wish_row(w, content=False) for w in sent
                    if w.tenant_id == tenant]
            return done({"sent": rows, "count": len(rows)})
        if action == "export":
            if contact_id:
                cards_out = [svc.export_vcard_dict(
                    tenant, contact_id.strip())]
            else:
                if not trusted_admin:
                    return _err("export all is owner-context only",
                                kind="refused", action=action)
                cards_out = svc.export_all_vcard_dicts(tenant)
            page, meta = _page(cards_out, limit, offset)
            return done({"cards": page, **meta})
        if action == "import":
            if cards is None:
                return _err("import needs cards", action=action)
            result = svc.import_vcard_dicts(
                tenant, list(cards), recorded_by=actor_name,
                evidence_ref=(evidence_ref or "").strip(),
                trust_consent_assertions=bool(
                    trust_consent_assertions), now=now)
            return done({"imported": result["imported"],
                         "errors": result["errors"],
                         "count": len(result["imported"])})
        return _err("unhandled birthdays action", action=action)
    except KeyError:
        return _err("no birthday contact in tenant",
                    kind="not_found", action=action)
    except (ValueError, sqlite3.Error, OSError) as exc:
        kind = "unavailable" if isinstance(
            exc, (sqlite3.Error, OSError)) else "bad_input"
        message = "birthdays store unavailable" if kind == \
            "unavailable" else re.sub(r"'[^']*'", "'<value>'",
                                      str(exc))[:300]
        return _err(message, kind=kind, action=action)
    finally:
        if own_svc and svc is not None:
            try:
                svc.close()
            except Exception:
                pass


def format_birthdays_query(out: dict[str, Any]) -> str:
    if not isinstance(out, dict):
        return "birthdays: unavailable"
    if not out.get("ok"):
        return f"🎂 birthdays: {out.get('error', 'failed')}"
    action = out.get("action", "status")
    if action == "status":
        if not out.get("ready"):
            return "🎂 birthdays: none yet — /birthday add <id> " \
                   "<YYYY-MM-DD> --groups"
        return (f"🎂 birthdays: {out.get('contacts')} contacts, "
                f"{out.get('opted_in')} opted in, "
                f"{out.get('wishes')} wishes")
    items = out.get("items")
    if isinstance(items, list):
        if not items:
            return "🎂 no opted-in birthdays here."
        lines = []
        for item in items[:20]:
            if isinstance(item, dict) and item.get("text"):
                lines.append(str(item["text"]))
            elif isinstance(item, dict):
                lines.append("🎂 " + str(
                    item.get("display_name")
                    or item.get("contact_id")
                    or item.get("subscriber_id") or "item"))
        return "\n".join(lines)
    if out.get("contact"):
        c = out["contact"]
        return (f"🎂 {c.get('display_name')}: "
                f"{c.get('birthday', '')} "
                f"(consent: {c.get('consent')})").strip()
    if out.get("wish"):
        return ("🎂 wish " + ("scheduled" if out.get("created")
                              else "already scheduled")
                + f" for {out['wish'].get('occurrence')}")
    return f"🎂 birthdays {action}: ok"
