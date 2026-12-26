"""BirthdayService: consent, reminders, banners, wishes, import/export.

Surpassing the reported WhatsApp feature, point by point:

* WhatsApp: group banner only in groups of <=32 members.
  Devon: banner for **all** group sizes; privacy comes from per-tenant
  opt-in + granular group/age consent, not from a size cap.
* WhatsApp: reminders tied to the platform's contact graph.
  Devon: advance + day-of reminders per subscriber, each in their own
  configurable timezone, exactly-once via a durable ledger.
* Devon adds: scheduled wishes (durable sqlite, exactly-once per
  occurrence), leap-day policy per person, cake reaction/sticker intent
  hooks, vCard-ish import/export with provenance, multi-tenant isolation.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .intents import cake_reaction_intent, cake_sticker_intent
from .models import (
    MILESTONE_AGES,
    BannerEntry,
    BirthdayContact,
    BirthdayDate,
    BirthdaySource,
    ConsentState,
    GroupBanner,
    LeapDayPolicy,
    Reminder,
    ReminderPreference,
    ScheduledWish,
    WishStatus,
)
from .store import BirthdayStore
from .transport import BirthdayTransport, FakeTransport, OutboundMessage


def _tz(name: str) -> ZoneInfo:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("timezone must be non-blank")
    try:
        return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("unknown timezone") from exc


def _aware(now: datetime | None) -> datetime:
    if now is not None and not isinstance(now, datetime):
        raise ValueError("datetimes must be timezone-aware")
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("datetimes must be timezone-aware")
    return now


class BirthdayService:
    def __init__(self, store: BirthdayStore | None = None,
                 db_path: str | Path | None = None) -> None:
        self.store = store or BirthdayStore(db_path)

    def close(self) -> None:
        self.store.close()

    # -- contacts & consent -------------------------------------------------
    def add_contact(
        self, tenant_id: str, contact_id: str, display_name: str,
        birthday: BirthdayDate | str, *,
        consent: ConsentState = ConsentState.PENDING,
        share_in_groups: bool = False, show_age: bool = False,
        receive_wishes: bool = False, timezone: str = "UTC",
        leap_day_policy: LeapDayPolicy = LeapDayPolicy.FEB_28,
        source: BirthdaySource = BirthdaySource.MANUAL_ENTRY,
        source_detail: str = "", recorded_by: str = "",
        evidence_ref: str = "", now: datetime | None = None,
    ) -> BirthdayContact:
        """Record a birthday. Default consent is PENDING (invisible).

        Only pass ``consent=OPTED_IN`` when the person themselves agreed
        (typically ``source=SELF_DECLARED``); imports never fabricate it.
        Re-adding an existing contact updates fields but never *upgrades*
        consent implicitly: an existing OPTED_OUT/REVOKED stays unless
        :meth:`set_consent` is called explicitly.
        """
        _tz(timezone)
        for _name, _value in (("share_in_groups", share_in_groups),
                              ("show_age", show_age),
                              ("receive_wishes", receive_wishes)):
            if not isinstance(_value, bool):
                raise ValueError(f"{_name} must be a boolean")
        try:
            consent = ConsentState(consent)
            source = BirthdaySource(source)
            leap_day_policy = LeapDayPolicy(leap_day_policy)
        except (TypeError, ValueError):
            raise ValueError("invalid birthday enum value") from None
        if isinstance(birthday, str):
            birthday = BirthdayDate.parse(birthday)
        now = _aware(now)
        existing = self.store.get_contact(tenant_id, contact_id)
        if existing is not None and existing.consent in (
            ConsentState.OPTED_OUT, ConsentState.REVOKED,
        ) and consent is ConsentState.OPTED_IN:
            consent = existing.consent  # withdrawal beats a re-import
        contact = BirthdayContact(
            tenant_id=tenant_id, contact_id=contact_id,
            display_name=display_name, birthday=birthday, consent=consent,
            share_in_groups=share_in_groups, show_age=show_age,
            receive_wishes=receive_wishes, timezone=timezone,
            leap_day_policy=leap_day_policy, source=source,
            source_detail=source_detail, recorded_by=recorded_by,
            evidence_ref=evidence_ref,
            recorded_at=existing.recorded_at if existing else now,
            consent_updated_at=now if consent is not ConsentState.PENDING else (
                existing.consent_updated_at if existing else None
            ),
            consent_updated_by=recorded_by,
        )
        return self.store.upsert_contact(contact)

    def get_contact(self, tenant_id: str,
                    contact_id: str) -> BirthdayContact | None:
        return self.store.get_contact(tenant_id, contact_id)

    def list_contacts(self, tenant_id: str, *,
                      opted_in_only: bool = False) -> list[BirthdayContact]:
        return self.store.list_contacts(
            tenant_id,
            consent=ConsentState.OPTED_IN if opted_in_only else None,
        )

    def set_consent(
        self, tenant_id: str, contact_id: str, consent: ConsentState, *,
        share_in_groups: bool | None = None, show_age: bool | None = None,
        receive_wishes: bool | None = None, updated_by: str = "",
        now: datetime | None = None,
    ) -> BirthdayContact:
        for _name, _value in (("share_in_groups", share_in_groups),
                              ("show_age", show_age),
                              ("receive_wishes", receive_wishes)):
            if _value is not None and not isinstance(_value, bool):
                raise ValueError(f"{_name} must be a boolean")
        try:
            consent = ConsentState(consent)
        except (TypeError, ValueError):
            raise ValueError("invalid consent value") from None
        contact = self.store.get_contact(tenant_id, contact_id)
        if contact is None:
            raise KeyError("no birthday contact in tenant")
        contact.consent = consent
        if share_in_groups is not None:
            contact.share_in_groups = share_in_groups
        if show_age is not None:
            contact.show_age = show_age
        if receive_wishes is not None:
            contact.receive_wishes = receive_wishes
        if contact.consent is not ConsentState.OPTED_IN:
            # Withdrawal/decline switches every granular grant off, so a
            # later re-opt-in starts from a clean, explicit slate.
            contact.share_in_groups = contact.show_age = False
            contact.receive_wishes = False
        contact.consent_updated_at = _aware(now)
        contact.consent_updated_by = updated_by or contact_id
        return self.store.upsert_contact(contact)

    def forget_contact(self, tenant_id: str, contact_id: str) -> bool:
        """Erase a person's birthday record from this tenant entirely."""
        return self.store.delete_contact(tenant_id, contact_id)

    # -- upcoming / banner ----------------------------------------------------
    def upcoming(self, tenant_id: str, *, within_days: int = 30,
                 from_date: date | None = None,
                 member_ids: Iterable[str] | None = None,
                 group_visible_only: bool = False) -> list[BannerEntry]:
        """Opted-in birthdays in the next ``within_days`` (inclusive)."""
        if isinstance(within_days, bool) or not isinstance(within_days, int) or not 0 <= within_days <= 3660:
            raise ValueError("within_days must be an integer in 0..3660")
        if from_date is not None and (not isinstance(from_date, date) or isinstance(from_date, datetime)):
            raise ValueError("from_date must be a date")
        if not isinstance(group_visible_only, bool):
            raise ValueError("group_visible_only must be a boolean")
        if isinstance(member_ids, (str, bytes)):
            raise ValueError("member_ids must be a list of strings")
        start = from_date or datetime.now(UTC).date()
        members = set(member_ids) if member_ids is not None else None
        if members is not None and any(not isinstance(m, str) for m in members):
            raise ValueError("member_ids must be strings")
        entries: list[BannerEntry] = []
        for c in self.list_contacts(tenant_id, opted_in_only=True):
            if members is not None and c.contact_id not in members:
                continue
            if group_visible_only and not c.visible_in_groups:
                continue
            occ = c.birthday.next_occurrence(start, c.leap_day_policy)
            if occ is None:
                continue
            days = (occ - start).days
            if days > within_days:
                continue
            age = c.public_age(occ)
            entries.append(BannerEntry(
                contact_id=c.contact_id, display_name=c.display_name,
                occurrence=occ, turning_age=age, is_today=days == 0,
                days_until=days,
                milestone=age in MILESTONE_AGES if age else False,
            ))
        return sorted(entries, key=lambda e: (e.days_until, e.display_name))

    def group_banner(self, tenant_id: str, group_id: str,
                     member_ids: Iterable[str], *,
                     on_date: date | None = None,
                     upcoming_days: int = 0) -> GroupBanner:
        """Birthday banner for a group of ANY size (WhatsApp caps at 32).

        Only members who opted in *and* granted group sharing appear;
        age appears only with age consent. ``upcoming_days`` optionally
        widens the banner beyond today (e.g. 7 for a weekly digest).
        """
        if isinstance(member_ids, (str, bytes)):
            raise ValueError("member_ids must be a list of strings")
        if isinstance(upcoming_days, bool) or not isinstance(upcoming_days, int) or not 0 <= upcoming_days <= 3660:
            raise ValueError("upcoming_days must be an integer in 0..3660")
        members = list(member_ids)
        if any(not isinstance(m, str) for m in members):
            raise ValueError("member_ids must be strings")
        today = on_date or datetime.now(UTC).date()
        entries = self.upcoming(
            tenant_id, within_days=upcoming_days, from_date=today,
            member_ids=members, group_visible_only=True,
        )
        return GroupBanner(tenant_id=tenant_id, group_id=group_id,
                           on_date=today, group_size=len(members),
                           entries=entries)

    def banner_intents(self, banner: GroupBanner) -> list[dict[str, Any]]:
        """Cake reaction + sticker intent payloads for today's entries."""
        intents: list[dict[str, Any]] = []
        for entry in banner.entries:
            if not entry.is_today:
                continue
            intents.append(cake_reaction_intent(
                tenant_id=banner.tenant_id, contact_id=entry.contact_id,
                group_id=banner.group_id))
            intents.append(cake_sticker_intent(
                tenant_id=banner.tenant_id, contact_id=entry.contact_id,
                group_id=banner.group_id))
        return intents

    # -- reminders --------------------------------------------------------------
    def set_reminder_preference(
        self, tenant_id: str, subscriber_id: str, *, timezone: str = "UTC",
        advance_days: Iterable[int] = (7, 1, 0), at_time: time = time(9, 0),
        enabled: bool = True,
    ) -> ReminderPreference:
        _tz(timezone)
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        if isinstance(advance_days, (str, bytes)):
            raise ValueError("advance_days must be a list of integers")
        return self.store.upsert_preference(ReminderPreference(
            tenant_id=tenant_id, subscriber_id=subscriber_id, timezone=timezone,
            advance_days=tuple(advance_days), at_time=at_time, enabled=enabled,
        ))

    def due_reminders(self, tenant_id: str, *, now: datetime | None = None,
                      claim: bool = True) -> list[Reminder]:
        """Reminders due for every enabled subscriber in the tenant.

        A reminder fires when, in the *subscriber's* timezone, today is
        ``advance_days`` before the observed occurrence and local time has
        reached their configured send time. With ``claim=True`` (default)
        each due reminder is ledger-claimed exactly once -- calling again
        (even after a restart) returns nothing already claimed.
        """
        if not isinstance(claim, bool):
            raise ValueError("claim must be a boolean")
        now = _aware(now)
        contacts = self.list_contacts(tenant_id, opted_in_only=True)
        due: list[Reminder] = []
        for pref in self.store.list_preferences(tenant_id):
            local = now.astimezone(_tz(pref.timezone))
            if local.timetz().replace(tzinfo=None) < pref.at_time:
                continue  # not yet their send time today
            today = local.date()
            for c in contacts:
                if c.contact_id == pref.subscriber_id:
                    continue  # don't remind people about themselves
                for advance in pref.advance_days:
                    target = today + timedelta(days=advance)
                    occ = c.birthday.occurrence_in(target.year, c.leap_day_policy)
                    # Occurrence may fall in the next calendar year when
                    # advance crosses New Year; check that year too.
                    if occ != target:
                        occ_next = c.birthday.occurrence_in(
                            target.year + 1, c.leap_day_policy)
                        occ = occ_next if occ_next == target else occ
                    if occ != target:
                        continue
                    reminder = Reminder(
                        tenant_id=tenant_id, subscriber_id=pref.subscriber_id,
                        contact_id=c.contact_id, display_name=c.display_name,
                        occurrence=occ, advance_days=advance,
                        turning_age=c.public_age(occ), timezone=pref.timezone,
                    )
                    if claim and not self.store.claim_reminder(
                        reminder.dedupe_key, tenant_id, pref.subscriber_id,
                        c.contact_id, occ, advance, now,
                    ):
                        continue
                    due.append(reminder)
        return sorted(due, key=lambda r: (r.subscriber_id, r.occurrence,
                                          -r.advance_days, r.display_name))

    def send_due_reminders(self, tenant_id: str,
                           transport: BirthdayTransport | None = None,
                           *, now: datetime | None = None) -> list[Reminder]:
        transport = transport or FakeTransport()
        sent = self.due_reminders(tenant_id, now=now, claim=True)
        for r in sent:
            transport.send(OutboundMessage(
                tenant_id=tenant_id, channel="dm",
                recipient_id=r.subscriber_id, text=r.text(),
                intent={"intent": "birthday.reminder",
                        "contact_id": r.contact_id,
                        "occurrence": r.occurrence.isoformat(),
                        "advance_days": r.advance_days},
                idempotency_key=r.dedupe_key,
            ))
        return sent

    # -- wishes -------------------------------------------------------------------
    def schedule_wish(
        self, tenant_id: str, contact_id: str, sender_id: str, *,
        message: str, send_at: datetime, occurrence: date | None = None,
        channel: str = "dm", include_cake_sticker: bool = False,
        now: datetime | None = None,
    ) -> tuple[ScheduledWish, bool]:
        """Durably schedule a wish; exactly-once per occurrence.

        Returns ``(wish, created)`` -- re-scheduling the same
        sender->person->occurrence->channel returns the existing wish with
        ``created=False`` instead of queueing a duplicate. The recipient
        must be opted in with wish consent; otherwise ValueError.
        """
        contact = self.store.get_contact(tenant_id, contact_id)
        if contact is None:
            raise KeyError("no birthday contact in tenant")
        if not (contact.opted_in and contact.receive_wishes):
            raise ValueError("contact has not opted in to birthday wishes")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be non-blank")
        if not isinstance(channel, str) or not channel.strip():
            raise ValueError("channel must be non-blank")
        if not isinstance(include_cake_sticker, bool):
            raise ValueError("include_cake_sticker must be a boolean")
        send_at = _aware(send_at)
        if occurrence is None:
            local_day = send_at.astimezone(_tz(contact.timezone)).date()
            occurrence = contact.birthday.next_occurrence(
                local_day - timedelta(days=1), contact.leap_day_policy)
            if occurrence is None:
                raise ValueError("no upcoming occurrence for this birthday")
        wish = ScheduledWish(
            wish_id=uuid.uuid4().hex, tenant_id=tenant_id,
            contact_id=contact_id, sender_id=sender_id, occurrence=occurrence,
            send_at=send_at, message=message, channel=channel,
            include_cake_sticker=include_cake_sticker,
            created_at=_aware(now),
        )
        return self.store.insert_wish(wish)

    def schedule_wish_for_next_birthday(
        self, tenant_id: str, contact_id: str, sender_id: str, *,
        message: str, at_time: time = time(9, 0),
        channel: str = "dm", include_cake_sticker: bool = False,
        now: datetime | None = None,
    ) -> tuple[ScheduledWish, bool]:
        """Schedule for the next occurrence at ``at_time`` in *their* tz."""
        contact = self.store.get_contact(tenant_id, contact_id)
        if contact is None:
            raise KeyError("no birthday contact in tenant")
        now = _aware(now)
        tz = _tz(contact.timezone)
        today_local = now.astimezone(tz).date()
        occ = contact.birthday.next_occurrence(today_local, contact.leap_day_policy)
        if occ is None:
            raise ValueError("no upcoming occurrence for this birthday")
        send_at = datetime.combine(occ, at_time, tzinfo=tz)
        if send_at <= now:  # today's slot already passed: next occurrence
            occ = contact.birthday.next_occurrence(
                occ + timedelta(days=1), contact.leap_day_policy)
            send_at = datetime.combine(occ, at_time, tzinfo=tz)
        return self.schedule_wish(
            tenant_id, contact_id, sender_id, message=message,
            send_at=send_at, occurrence=occ, channel=channel,
            include_cake_sticker=include_cake_sticker, now=now,
        )

    def dispatch_due_wishes(self, transport: BirthdayTransport | None = None,
                            *, now: datetime | None = None,
                            limit: int = 100) -> list[ScheduledWish]:
        """Send due wishes exactly once. Consent is re-checked at send time:
        a wish scheduled before someone opted out is cancelled, not sent."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        transport = transport or FakeTransport()
        now = _aware(now)
        sent: list[ScheduledWish] = []
        for wish in self.store.due_wishes(now, limit=limit):
            if not self.store.claim_wish(wish.wish_id):
                continue  # another dispatcher won; exactly-once holds
            contact = self.store.get_contact(wish.tenant_id, wish.contact_id)
            if contact is None or not (contact.opted_in and contact.receive_wishes):
                self.store.finish_wish(wish.wish_id, sent=False, now=now,
                                       error="consent withdrawn before send",
                                       cancelled=True)
                continue
            intent: dict[str, Any] = {
                "intent": "birthday.wish", "contact_id": wish.contact_id,
                "occurrence": wish.occurrence.isoformat(),
            }
            if wish.include_cake_sticker:
                intent["sticker"] = cake_sticker_intent(
                    tenant_id=wish.tenant_id, contact_id=wish.contact_id,
                    group_id=wish.channel[6:] if wish.channel.startswith("group:") else None)
                intent["reaction"] = cake_reaction_intent(
                    tenant_id=wish.tenant_id, contact_id=wish.contact_id)
            recipient = (wish.channel[6:] if wish.channel.startswith("group:")
                         else wish.contact_id)
            try:
                transport.send(OutboundMessage(
                    tenant_id=wish.tenant_id, channel=wish.channel,
                    recipient_id=recipient, text=wish.message, intent=intent,
                    idempotency_key=wish.idempotency_key,
                ))
            except Exception as exc:  # transport says: not delivered -> retry
                self.store.finish_wish(wish.wish_id, sent=False, now=now,
                                       error=str(exc), retry=True)
                continue
            self.store.finish_wish(wish.wish_id, sent=True, now=now)
            done = self.store.get_wish(wish.tenant_id, wish.wish_id)
            if done is not None:
                sent.append(done)
        return sent

    def cancel_wish(self, tenant_id: str, wish_id: str) -> bool:
        return self.store.cancel_wish(tenant_id, wish_id)

    def list_wishes(self, tenant_id: str,
                    status: WishStatus | None = None) -> list[ScheduledWish]:
        return self.store.list_wishes(tenant_id, status=status)

    # -- vCard-ish import / export -------------------------------------------------
    def export_vcard_dict(self, tenant_id: str, contact_id: str) -> dict[str, Any]:
        c = self.store.get_contact(tenant_id, contact_id)
        if c is None:
            raise KeyError("no birthday contact in tenant")
        return {
            "FN": c.display_name,
            "UID": c.contact_id,
            "BDAY": c.birthday.iso(),
            "X-NOMORALS-TENANT": c.tenant_id,
            "X-NOMORALS-CONSENT": c.consent.value,
            "X-NOMORALS-SHARE-IN-GROUPS": str(c.share_in_groups).lower(),
            "X-NOMORALS-SHOW-AGE": str(c.show_age).lower(),
            "X-NOMORALS-RECEIVE-WISHES": str(c.receive_wishes).lower(),
            "X-NOMORALS-TIMEZONE": c.timezone,
            "X-NOMORALS-LEAP-DAY-POLICY": c.leap_day_policy.value,
            "X-NOMORALS-SOURCE": c.source.value,
            "X-NOMORALS-SOURCE-DETAIL": c.source_detail,
        }

    def export_all_vcard_dicts(self, tenant_id: str) -> list[dict[str, Any]]:
        return [self.export_vcard_dict(tenant_id, c.contact_id)
                for c in self.list_contacts(tenant_id)]

    def import_vcard_dicts(
        self, tenant_id: str, cards: Iterable[dict[str, Any]], *,
        recorded_by: str = "", evidence_ref: str = "",
        trust_consent_assertions: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Import vCard-ish dicts (FN/UID/BDAY + optional X-NOMORALS-*).

        Consent is **not** fabricated: a plain external vCard lands as
        PENDING with ``vcard_import`` provenance. X-NOMORALS consent
        assertions are honoured only with ``trust_consent_assertions=True``
        (e.g. re-importing our own export into the same tenant); even then
        a prior opt-out/revocation in this tenant is never overridden.
        Bad cards are reported, never silently dropped or half-imported.
        """
        if isinstance(cards, (str, bytes, dict)):
            raise ValueError("cards must be a list of objects")
        if not isinstance(trust_consent_assertions, bool):
            raise ValueError("trust_consent_assertions must be a boolean")
        imported: list[str] = []
        errors: list[dict[str, str]] = []
        for card in cards:
            try:
                if not isinstance(card, dict):
                    raise ValueError("card must be an object")
                for _key, _value in card.items():
                    if not isinstance(_key, str) or not isinstance(_value, str):
                        raise ValueError("card fields must be strings")
                contact_id = str(card.get("UID") or card.get("FN") or "").strip()
                if not contact_id:
                    raise ValueError("card has neither UID nor FN")
                if not card.get("BDAY"):
                    raise ValueError("card has no BDAY")
                birthday = BirthdayDate.parse(str(card["BDAY"]))
                consent = ConsentState.PENDING
                share = age = wishes = False
                if trust_consent_assertions and card.get("X-NOMORALS-CONSENT"):
                    consent = ConsentState(str(card["X-NOMORALS-CONSENT"]))
                    share = str(card.get("X-NOMORALS-SHARE-IN-GROUPS", "")).lower() == "true"
                    age = str(card.get("X-NOMORALS-SHOW-AGE", "")).lower() == "true"
                    wishes = str(card.get("X-NOMORALS-RECEIVE-WISHES", "")).lower() == "true"
                self.add_contact(
                    tenant_id, contact_id,
                    str(card.get("FN") or contact_id), birthday,
                    consent=consent, share_in_groups=share, show_age=age,
                    receive_wishes=wishes,
                    timezone=str(card.get("X-NOMORALS-TIMEZONE") or "UTC"),
                    leap_day_policy=LeapDayPolicy(
                        str(card.get("X-NOMORALS-LEAP-DAY-POLICY") or "feb28")),
                    source=BirthdaySource.VCARD_IMPORT,
                    source_detail=str(card.get("X-NOMORALS-SOURCE-DETAIL") or "vCard import"),
                    recorded_by=recorded_by, evidence_ref=evidence_ref, now=now,
                )
                imported.append(contact_id)
            except (ValueError, KeyError, AttributeError, TypeError) as exc:
                _uid = card.get("UID") if isinstance(card, dict) else None
                errors.append({"card": _uid if isinstance(_uid, str) else "?",
                               "error": str(exc)})
        return {"imported": imported, "errors": errors}
