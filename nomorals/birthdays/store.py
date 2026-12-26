"""Durable sqlite store for birthdays: contacts, prefs, ledgers, wishes.

Every table is keyed by ``tenant_id`` first; there is no query path that
crosses tenants. Reminder and wish ledgers make delivery exactly-once per
occurrence across restarts: a reminder/wish row is claimed in a transaction
before any transport call, so a crash cannot silently double-send (a wish
left in ``dispatching`` needs explicit reconciliation, never auto-resend).
"""
from __future__ import annotations

import os
import sqlite3
import threading
from datetime import UTC, date, datetime, time
from pathlib import Path

from .models import (
    BirthdayContact,
    BirthdayDate,
    BirthdaySource,
    ConsentState,
    LeapDayPolicy,
    ReminderPreference,
    ScheduledWish,
    WishStatus,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS birthday_contacts (
    tenant_id TEXT NOT NULL,
    contact_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    month INTEGER NOT NULL,
    day INTEGER NOT NULL,
    birth_year INTEGER,
    consent TEXT NOT NULL,
    share_in_groups INTEGER NOT NULL DEFAULT 0,
    show_age INTEGER NOT NULL DEFAULT 0,
    receive_wishes INTEGER NOT NULL DEFAULT 0,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    leap_day_policy TEXT NOT NULL DEFAULT 'feb28',
    source TEXT NOT NULL,
    source_detail TEXT NOT NULL DEFAULT '',
    recorded_by TEXT NOT NULL DEFAULT '',
    evidence_ref TEXT NOT NULL DEFAULT '',
    recorded_at TEXT,
    consent_updated_at TEXT,
    consent_updated_by TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (tenant_id, contact_id)
);
CREATE TABLE IF NOT EXISTS birthday_reminder_prefs (
    tenant_id TEXT NOT NULL,
    subscriber_id TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    advance_days TEXT NOT NULL DEFAULT '7,1,0',
    at_time TEXT NOT NULL DEFAULT '09:00',
    enabled INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (tenant_id, subscriber_id)
);
CREATE TABLE IF NOT EXISTS birthday_reminder_ledger (
    dedupe_key TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    subscriber_id TEXT NOT NULL,
    contact_id TEXT NOT NULL,
    occurrence TEXT NOT NULL,
    advance_days INTEGER NOT NULL,
    claimed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS birthday_wishes (
    wish_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    contact_id TEXT NOT NULL,
    sender_id TEXT NOT NULL,
    occurrence TEXT NOT NULL,
    send_at TEXT NOT NULL,
    message TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT 'dm',
    include_cake_sticker INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT,
    sent_at TEXT,
    last_error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_birthday_wishes_due
    ON birthday_wishes (status, send_at);
CREATE INDEX IF NOT EXISTS idx_birthday_contacts_tenant
    ON birthday_contacts (tenant_id, consent);
"""


def default_db_path() -> Path:
    """``$NM_HOME/birthdays.db`` (NM_HOME defaults to ~/.nomorals)."""
    home = (os.environ.get("NM_HOME") or "").strip() or str(
        Path.home() / ".nomorals")
    return Path(os.path.expanduser(home)) / "birthdays.db"


def _dt(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value else None


def _parse_dt(value: str | None) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("corrupt birthday timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("corrupt birthday timestamp")
    return parsed


def _stored_bool(value: object, name: str) -> bool:
    if value not in (0, 1):
        raise ValueError(f"corrupt birthday {name}")
    return bool(value)


class BirthdayStore:
    """Thread-safe sqlite store. ``path=':memory:'`` for tests/ephemeral."""

    def __init__(self, path: str | Path | None = None) -> None:
        if path is not None and (not isinstance(path, (str, Path))
                                 or not str(path).strip()
                                 or "\x00" in str(path)):
            raise ValueError("birthday db path must be non-blank")
        self.path = str(path).strip() if path is not None else str(default_db_path())
        if self.path != ":memory:":
            _path = Path(os.path.expanduser(self.path))
            if _path.is_symlink() or _path.parent.is_symlink():
                raise ValueError("birthday db path is a symlink — refused")
            self.path = str(_path)
            _path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            if self.path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- contacts ---------------------------------------------------------
    def upsert_contact(self, c: BirthdayContact) -> BirthdayContact:
        with self._lock:
            self._conn.execute(
                """INSERT INTO birthday_contacts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(tenant_id, contact_id) DO UPDATE SET
                     display_name=excluded.display_name, month=excluded.month,
                     day=excluded.day, birth_year=excluded.birth_year,
                     consent=excluded.consent,
                     share_in_groups=excluded.share_in_groups,
                     show_age=excluded.show_age,
                     receive_wishes=excluded.receive_wishes,
                     timezone=excluded.timezone,
                     leap_day_policy=excluded.leap_day_policy,
                     source=excluded.source, source_detail=excluded.source_detail,
                     recorded_by=excluded.recorded_by,
                     evidence_ref=excluded.evidence_ref,
                     recorded_at=excluded.recorded_at,
                     consent_updated_at=excluded.consent_updated_at,
                     consent_updated_by=excluded.consent_updated_by""",
                (
                    c.tenant_id, c.contact_id, c.display_name,
                    c.birthday.month, c.birthday.day, c.birthday.year,
                    c.consent.value, int(c.share_in_groups), int(c.show_age),
                    int(c.receive_wishes), c.timezone, c.leap_day_policy.value,
                    c.source.value, c.source_detail, c.recorded_by,
                    c.evidence_ref, _dt(c.recorded_at),
                    _dt(c.consent_updated_at), c.consent_updated_by,
                ),
            )
            self._conn.commit()
        return c

    @staticmethod
    def _contact(row: sqlite3.Row) -> BirthdayContact:
        return BirthdayContact(
            tenant_id=row["tenant_id"], contact_id=row["contact_id"],
            display_name=row["display_name"],
            birthday=BirthdayDate(month=row["month"], day=row["day"],
                                  year=row["birth_year"]),
            consent=ConsentState(row["consent"]),
            share_in_groups=_stored_bool(row["share_in_groups"], "share_in_groups"),
            show_age=_stored_bool(row["show_age"], "show_age"),
            receive_wishes=_stored_bool(row["receive_wishes"], "receive_wishes"),
            timezone=row["timezone"],
            leap_day_policy=LeapDayPolicy(row["leap_day_policy"]),
            source=BirthdaySource(row["source"]),
            source_detail=row["source_detail"], recorded_by=row["recorded_by"],
            evidence_ref=row["evidence_ref"],
            recorded_at=_parse_dt(row["recorded_at"]),
            consent_updated_at=_parse_dt(row["consent_updated_at"]),
            consent_updated_by=row["consent_updated_by"],
        )

    def get_contact(self, tenant_id: str, contact_id: str) -> BirthdayContact | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM birthday_contacts WHERE tenant_id=? AND contact_id=?",
                (tenant_id, contact_id),
            ).fetchone()
        return self._contact(row) if row else None

    def list_contacts(
        self, tenant_id: str, *, consent: ConsentState | None = None
    ) -> list[BirthdayContact]:
        sql = "SELECT * FROM birthday_contacts WHERE tenant_id=?"
        args: list = [tenant_id]
        if consent is not None:
            sql += " AND consent=?"
            args.append(consent.value)
        sql += " ORDER BY display_name, contact_id"
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [self._contact(r) for r in rows]

    def delete_contact(self, tenant_id: str, contact_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM birthday_contacts WHERE tenant_id=? AND contact_id=?",
                (tenant_id, contact_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # -- reminder preferences ---------------------------------------------
    def upsert_preference(self, p: ReminderPreference) -> ReminderPreference:
        with self._lock:
            self._conn.execute(
                """INSERT INTO birthday_reminder_prefs VALUES (?,?,?,?,?,?)
                   ON CONFLICT(tenant_id, subscriber_id) DO UPDATE SET
                     timezone=excluded.timezone,
                     advance_days=excluded.advance_days,
                     at_time=excluded.at_time, enabled=excluded.enabled""",
                (p.tenant_id, p.subscriber_id, p.timezone,
                 ",".join(str(d) for d in p.advance_days),
                 p.at_time.strftime("%H:%M"), int(p.enabled)),
            )
            self._conn.commit()
        return p

    def get_preference(
        self, tenant_id: str, subscriber_id: str
    ) -> ReminderPreference | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM birthday_reminder_prefs "
                "WHERE tenant_id=? AND subscriber_id=?",
                (tenant_id, subscriber_id),
            ).fetchone()
        if row is None:
            return None
        try:
            hh, mm = row["at_time"].split(":")
            _advance = tuple(int(d) for d in row["advance_days"].split(",") if d != "")
        except (AttributeError, TypeError, ValueError):
            raise ValueError("corrupt birthday reminder preference") from None
        return ReminderPreference(
            tenant_id=row["tenant_id"], subscriber_id=row["subscriber_id"],
            timezone=row["timezone"],
            advance_days=_advance,
            at_time=time(int(hh), int(mm)), enabled=_stored_bool(row["enabled"], "enabled"),
        )

    def list_preferences(self, tenant_id: str) -> list[ReminderPreference]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT subscriber_id FROM birthday_reminder_prefs "
                "WHERE tenant_id=? AND enabled=1 ORDER BY subscriber_id",
                (tenant_id,),
            ).fetchall()
        return [self.get_preference(tenant_id, r["subscriber_id"]) for r in rows]

    def list_all_preferences(self, tenant_id: str) -> list[ReminderPreference]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT subscriber_id FROM birthday_reminder_prefs "
                "WHERE tenant_id=? ORDER BY subscriber_id",
                (tenant_id,),
            ).fetchall()
        return [self.get_preference(tenant_id, r["subscriber_id"]) for r in rows]

    # -- reminder ledger (exactly-once) ------------------------------------
    def claim_reminder(self, dedupe_key: str, tenant_id: str, subscriber_id: str,
                       contact_id: str, occurrence: date, advance_days: int,
                       now: datetime) -> bool:
        """True if this caller won the claim; False if already reminded."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO birthday_reminder_ledger VALUES (?,?,?,?,?,?,?)",
                (dedupe_key, tenant_id, subscriber_id, contact_id,
                 occurrence.isoformat(), advance_days, _dt(now)),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # -- wishes -------------------------------------------------------------
    @staticmethod
    def _wish(row: sqlite3.Row) -> ScheduledWish:
        return ScheduledWish(
            wish_id=row["wish_id"], tenant_id=row["tenant_id"],
            contact_id=row["contact_id"], sender_id=row["sender_id"],
            occurrence=date.fromisoformat(row["occurrence"]),
            send_at=_parse_dt(row["send_at"]), message=row["message"],
            channel=row["channel"],
            include_cake_sticker=_stored_bool(row["include_cake_sticker"], "include_cake_sticker"),
            status=WishStatus(row["status"]), attempts=row["attempts"],
            created_at=_parse_dt(row["created_at"]),
            sent_at=_parse_dt(row["sent_at"]), last_error=row["last_error"],
        )

    def insert_wish(self, w: ScheduledWish) -> tuple[ScheduledWish, bool]:
        """Insert, or return the existing row for the same idempotency key.

        Returns ``(wish, created)``. A duplicate schedule for the same
        sender->person->occurrence->channel never creates a second send.
        """
        with self._lock:
            cur = self._conn.execute(
                """INSERT OR IGNORE INTO birthday_wishes
                   (wish_id, idempotency_key, tenant_id, contact_id, sender_id,
                    occurrence, send_at, message, channel, include_cake_sticker,
                    status, attempts, created_at, sent_at, last_error)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (w.wish_id, w.idempotency_key, w.tenant_id, w.contact_id,
                 w.sender_id, w.occurrence.isoformat(), _dt(w.send_at),
                 w.message, w.channel, int(w.include_cake_sticker),
                 w.status.value, w.attempts, _dt(w.created_at),
                 _dt(w.sent_at), w.last_error),
            )
            self._conn.commit()
            created = cur.rowcount > 0
            row = self._conn.execute(
                "SELECT * FROM birthday_wishes WHERE idempotency_key=?",
                (w.idempotency_key,),
            ).fetchone()
        return self._wish(row), created

    def get_wish(self, tenant_id: str, wish_id: str) -> ScheduledWish | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM birthday_wishes WHERE tenant_id=? AND wish_id=?",
                (tenant_id, wish_id),
            ).fetchone()
        return self._wish(row) if row else None

    def list_wishes(self, tenant_id: str,
                    status: WishStatus | None = None) -> list[ScheduledWish]:
        sql = "SELECT * FROM birthday_wishes WHERE tenant_id=?"
        args: list = [tenant_id]
        if status is not None:
            sql += " AND status=?"
            args.append(status.value)
        sql += " ORDER BY send_at, wish_id"
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [self._wish(r) for r in rows]

    def due_wishes(self, now: datetime, limit: int = 100) -> list[ScheduledWish]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM birthday_wishes WHERE status='pending' "
                "AND send_at<=? ORDER BY send_at, wish_id LIMIT ?",
                (_dt(now), int(limit)),
            ).fetchall()
        return [self._wish(r) for r in rows]

    def claim_wish(self, wish_id: str) -> bool:
        """Atomically pending -> dispatching. Only the winner may send."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE birthday_wishes SET status='dispatching', "
                "attempts=attempts+1 WHERE wish_id=? AND status='pending'",
                (wish_id,),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def finish_wish(self, wish_id: str, *, sent: bool, now: datetime,
                    error: str = "", retry: bool = False,
                    cancelled: bool = False) -> None:
        if sent:
            status, sent_at = WishStatus.SENT.value, _dt(now)
        elif cancelled:
            status, sent_at = WishStatus.CANCELLED.value, None
        elif retry:
            status, sent_at = WishStatus.PENDING.value, None
        else:
            status, sent_at = WishStatus.FAILED.value, None
        with self._lock:
            self._conn.execute(
                "UPDATE birthday_wishes SET status=?, sent_at=?, last_error=? "
                "WHERE wish_id=? AND status='dispatching'",
                (status, sent_at, error, wish_id),
            )
            self._conn.commit()

    def cancel_wish(self, tenant_id: str, wish_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE birthday_wishes SET status='cancelled' "
                "WHERE tenant_id=? AND wish_id=? AND status='pending'",
                (tenant_id, wish_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def reconcile_dispatching(self, tenant_id: str, wish_id: str,
                              *, was_sent: bool, now: datetime) -> bool:
        """Resolve a wish stuck in dispatching after a crash.

        The operator/integrator states whether the transport actually
        delivered it; we never guess, because guessing 'not sent' is how
        exactly-once becomes twice.
        """
        status = WishStatus.SENT.value if was_sent else WishStatus.PENDING.value
        with self._lock:
            cur = self._conn.execute(
                "UPDATE birthday_wishes SET status=?, sent_at=? "
                "WHERE tenant_id=? AND wish_id=? AND status='dispatching'",
                (status, _dt(now) if was_sent else None, tenant_id, wish_id),
            )
            self._conn.commit()
            return cur.rowcount > 0
