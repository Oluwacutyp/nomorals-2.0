"""MediaVault — the voice/media timeline Devon never had.

Peace-xmd proved the shape (.voices/.media timeline resend); Devon
only had fragments: the media-vault pack searches the expression
library, /voices is the TTS picker, /media is engine status, /vnote
keeps voice notes for gig/community chats. Nothing indexed the
media that actually flows through the owner's chats — who sent it,
where, what was said in it, whether it may travel, and when it must
die. This organ is that index, with laws Peace taught and Devon
sharpens:

* **View-once is never vaulted.** Recording one keeps only a
  tombstone (kind/chat/sender/time — no file, no caption, no
  transcript) and the same content hash or source ref can never be
  recorded again. Deleted-by-sender is the same hard tombstone.
  Resurrection is refused in words, forever.
* **Owner-forget is soft.** The owner deleting his own copy does not
  ban the content; he may vault it again. The asymmetry is the
  point: other people's deletion binds Devon, his own does not.
* **Consent gates travel.** Media from anyone else starts
  ``pending``: it may be resent into the chat it came from, but not
  carried to a different chat until consent is ``granted``.
  ``declined`` blocks resend everywhere. Owner-authored media is
  ``owner`` consent and travels freely.
* **Expiry tombstones.** A TTL'd entry dies on schedule — lazily on
  read and via ``sweep`` — file removed, tombstone kept so the
  timeline stays honest about what was there. TTL arms per kind at
  arrival: ``NM_MEDIAVAULT_TTL_<KIND>_DAYS`` (0 = keep forever)
  over the ``NM_MEDIAVAULT_TTL_DAYS`` fallback; unset = no expiry,
  and arming a TTL never retroactively kills vaulted media.
* **Bulk consent by sender is a standing rule.** Grant-all /
  decline-all flips every live entry from that sender (owner media
  and tombstones untouched) and future arrivals inherit it until
  the rule is cleared — consent decided once per person, not
  per file.
* **Dedupe by content.** The same bytes vaulted twice are one entry
  (sha256), however many chats forwarded them.
* **Quota evicts soft, pins are keeps.** ``NM_MEDIAVAULT_QUOTA_MB``
  caps live bytes (unset = unlimited); over quota, expired entries
  sweep first, then oldest unpinned entries evict in consent tiers
  (declined, pending, granted, owner last) as soft tombstones that
  may vault again. Pinned highlights never expire and never evict;
  an arrival that cannot fit without breaking a pin refuses.

Storage: SQLite under the NM_HOME seam (``social/mediavault.db``) +
vault copies under ``social/mediavault/`` — the voice_notes shape.
``ingest_message`` auto-vaults inbound media at runtime
intake; ``record_media`` is the programmatic door;
``/mediavault`` is the owner's surface (personal scope). Resend
delivery rides a ``deliver(path, caption, kind)`` seam the runtime
binds to the gateway file-send path; without it the reply is an
honest ready-to-resend card, never a fake "sent".
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import sqlite3
import time
import uuid
from collections.abc import Callable
from typing import Any

from ...core.paths import nm_path

__all__ = [
    "KINDS",
    "MediaVaultStore",
    "VaultRefused",
    "control_mediavault",
    "ingest_message",
    "note_transcript_for_message",
    "record_media",
]

KINDS = ("voice", "audio", "photo", "video", "document",
         "sticker", "gif")

_KIND_ICON = {"voice": "🎙️", "audio": "🎵", "photo": "🖼️",
              "video": "🎬", "document": "📄", "sticker": "🏷️",
              "gif": "🎞️"}

#: Gateway send kinds per vault kind (voice rides audio, like party).
_SEND_KIND = {"voice": "audio", "audio": "audio", "photo": "photo",
              "video": "video", "document": "document",
              "sticker": "sticker", "gif": "animation"}

_EXT_KIND = {
    ".ogg": "voice", ".opus": "voice", ".mp3": "audio",
    ".m4a": "audio", ".wav": "audio", ".flac": "audio",
    ".jpg": "photo", ".jpeg": "photo", ".png": "photo",
    ".webp": "sticker", ".gif": "gif", ".mp4": "video",
    ".mov": "video", ".webm": "video", ".pdf": "document",
}

_DDL = """CREATE TABLE IF NOT EXISTS mediavault (
    id TEXT PRIMARY KEY, kind TEXT, chat_key TEXT, sender TEXT,
    caption TEXT, transcript TEXT, vault_path TEXT, sha256 TEXT,
    size INTEGER, duration_s REAL, source_ref TEXT,
    consent TEXT, state TEXT, tombstone_reason TEXT,
    created_at REAL, expires_at REAL, deleted_at REAL,
    pinned INTEGER DEFAULT 0)"""


class VaultRefused(Exception):
    """A vault law refused the operation; str(exc) says why."""


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def guess_kind(path: str) -> str:
    return _EXT_KIND.get(os.path.splitext(path)[1].lower(),
                         "document")


class MediaVaultStore:
    """SQLite timeline index + vault copies. Never raises on read;
    writes raise VaultRefused only for law refusals."""

    def __init__(self, db_path: str | None = None,
                 vault_dir: str | None = None,
                 now_fn: Callable[[], float] = time.time,
                 quota_bytes: int | None = None,
                 ttl_days_by_kind: dict | None = None):
        # None = NM_MEDIAVAULT_TTL_<KIND>_DAYS env over the
        # NM_MEDIAVAULT_TTL_DAYS fallback (unset/0 = no expiry);
        # a dict pins per-kind TTL days programmatically.
        self._ttl_by_kind = ttl_days_by_kind
        # None = NM_MEDIAVAULT_QUOTA_MB env (unset/0 = unlimited:
        # no artificial cap by default, the owner arms it for a
        # small-disk box); an int pins the quota programmatically.
        self._quota_bytes = quota_bytes
        self._db_path = db_path or str(
            nm_path("social", "mediavault.db"))
        self._vault = vault_dir or str(
            nm_path("social", "mediavault"))
        self._now = now_fn
        os.makedirs(os.path.dirname(self._db_path) or ".",
                    exist_ok=True)
        os.makedirs(self._vault, exist_ok=True)
        with self._conn() as conn:
            conn.execute(_DDL)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS mediavault_sha "
                "ON mediavault(sha256)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS mediavault_ref "
                "ON mediavault(source_ref)")
            cols = {r[1] for r in conn.execute(
                "PRAGMA table_info(mediavault)")}
            if "pinned" not in cols:  # pre-highlights vaults
                conn.execute(
                    "ALTER TABLE mediavault ADD COLUMN "
                    "pinned INTEGER DEFAULT 0")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS "
                "mediavault_sender_consent ("
                "sender TEXT PRIMARY KEY COLLATE NOCASE, "
                "consent TEXT, updated_at REAL)")

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # ── ingest ──────────────────────────────────────────────────

    def record(self, *, kind: str = "", chat_key: str = "",
               sender: str = "", sender_is_owner: bool = False,
               caption: str = "", transcript: str = "",
               file_path: str = "", source_ref: str = "",
               view_once: bool = False, consent: str = "",
               ttl_days: float | None = None,
               duration_s: float = 0.0) -> dict[str, Any]:
        kind = (kind or guess_kind(file_path)).lower()
        if kind not in KINDS:
            raise VaultRefused(
                f"unknown media kind {kind!r} — one of "
                + ", ".join(KINDS))
        now = self._now()
        digest = ""
        if file_path:
            if not os.path.isfile(file_path):
                raise VaultRefused(
                    f"no file at {file_path} — nothing vaulted")
            digest = _sha256(file_path)
        # Hard-tombstone law: view-once / sender-deleted content
        # never comes back, by hash or by source ref.
        blocker = self._hard_tombstone(digest, source_ref)
        if blocker is not None and not view_once:
            raise VaultRefused(
                "that media was "
                + ("view-once" if blocker["tombstone_reason"]
                   == "view-once" else "deleted by its sender")
                + " — the vault never resurrects it")
        if view_once:
            # Tombstone only: no file, no caption, no transcript.
            entry = self._insert(
                kind=kind, chat_key=chat_key, sender=sender,
                caption="", transcript="", vault_path="",
                sha256=digest, size=0, duration_s=0.0,
                source_ref=source_ref, consent="declined",
                state="tombstone", tombstone_reason="view-once",
                created_at=now, expires_at=0.0, deleted_at=now)
            return entry
        if digest:
            live = self._by_sha(digest, state="live")
            if live is not None:
                live = dict(live)
                live["deduped"] = True
                return live
        evicted = 0
        if file_path:
            evicted = self._make_room(os.path.getsize(file_path))
        entry_id = uuid.uuid4().hex[:10]
        vault_path = ""
        size = 0
        if file_path:
            ext = os.path.splitext(file_path)[1].lower()
            vault_path = os.path.join(self._vault, entry_id + ext)
            shutil.copyfile(file_path, vault_path)
            size = os.path.getsize(vault_path)
        if not consent:
            consent = ("owner" if sender_is_owner
                       else self.sender_consent(sender)
                       or "pending")
        if ttl_days is None:
            ttl_days = self._ttl_days(kind)
        expires = now + ttl_days * 86400 if ttl_days else 0.0
        entry = self._insert(
            entry_id=entry_id, kind=kind, chat_key=chat_key,
            sender=sender, caption=caption, transcript=transcript,
            vault_path=vault_path, sha256=digest, size=size,
            duration_s=float(duration_s or 0.0),
            source_ref=source_ref, consent=consent, state="live",
            tombstone_reason="", created_at=now,
            expires_at=expires, deleted_at=0.0)
        if evicted:
            entry["quota_evicted"] = evicted
        return entry

    def _insert(self, entry_id: str = "", **fields: Any) -> dict:
        entry = {"id": entry_id or uuid.uuid4().hex[:10],
                 "pinned": 0, **fields}
        cols = ("id", "kind", "chat_key", "sender", "caption",
                "transcript", "vault_path", "sha256", "size",
                "duration_s", "source_ref", "consent", "state",
                "tombstone_reason", "created_at", "expires_at",
                "deleted_at", "pinned")
        with self._conn() as conn:
            conn.execute(
                f"INSERT INTO mediavault ({','.join(cols)}) "
                f"VALUES ({','.join('?' * len(cols))})",
                tuple(entry[c] for c in cols))
        return entry

    # ── reads ───────────────────────────────────────────────────

    def _row(self, where: str, args: tuple) -> dict | None:
        with self._conn() as conn:
            row = conn.execute(
                f"SELECT * FROM mediavault WHERE {where} "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1", args).fetchone()
        return dict(row) if row else None

    def _by_sha(self, digest: str, state: str) -> dict | None:
        if not digest:
            return None
        return self._row("sha256=? AND state=?", (digest, state))

    def _hard_tombstone(self, digest: str,
                        source_ref: str) -> dict | None:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM mediavault WHERE state='tombstone' "
                "AND tombstone_reason IN ('view-once',"
                "'sender-deleted') AND ((sha256<>'' AND sha256=?) "
                "OR (source_ref<>'' AND source_ref=?))",
                (digest, source_ref)).fetchall()
        return dict(rows[0]) if rows else None

    def get(self, entry_id: str) -> dict | None:
        entry = self._row("id=? OR id LIKE ?",
                          (entry_id, entry_id + "%"))
        if entry is not None:
            self._expire_if_due(entry)
            entry = self._row("id=?", (entry["id"],))
        return entry

    def timeline(self, kind: str = "", chat_key: str = "",
                 sender: str = "",
                 limit: int = 30) -> list[dict]:
        self.sweep()
        where, args = ["state='live'"], []
        if kind:
            where.append("kind=?")
            args.append(kind.lower())
        if chat_key:
            where.append("chat_key=?")
            args.append(chat_key)
        if sender:
            where.append("LOWER(sender)=LOWER(?)")
            args.append(sender.strip())
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM mediavault WHERE "
                + " AND ".join(where)
                + " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (*args, max(1, int(limit)))).fetchall()
        return [dict(r) for r in rows]

    def search(self, query: str, limit: int = 20) -> list[dict]:
        self.sweep()
        like = f"%{query.strip()}%"
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM mediavault WHERE state='live' AND "
                "(caption LIKE ? OR transcript LIKE ? OR "
                "sender LIKE ?) ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (like, like, like, max(1, int(limit)))).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict[str, Any]:
        self.sweep()
        with self._conn() as conn:
            live = conn.execute(
                "SELECT kind, COUNT(*) n, COALESCE(SUM(size),0) b "
                "FROM mediavault WHERE state='live' "
                "GROUP BY kind").fetchall()
            tombs = conn.execute(
                "SELECT COUNT(*) n FROM mediavault "
                "WHERE state='tombstone'").fetchone()["n"]
            pending = conn.execute(
                "SELECT COUNT(*) n FROM mediavault "
                "WHERE state='live' AND consent='pending'"
            ).fetchone()["n"]
            pinned = conn.execute(
                "SELECT COUNT(*) n FROM mediavault "
                "WHERE state='live' AND pinned=1"
            ).fetchone()["n"]
        return {"by_kind": {r["kind"]: r["n"] for r in live},
                "bytes": sum(r["b"] for r in live),
                "live": sum(r["n"] for r in live),
                "tombstones": tombs, "pending_consent": pending,
                "pinned": pinned,
                "expiring_7d": len(self.expiring(days=7)),
                "ttl_days": self.ttl_report(),
                "sender_consent_rules": len(
                    self.sender_consent_rules()),
                **self._quota_fields(
                    sum(r["b"] for r in live))}

    # ── highlights + context threads ────────────────────────────

    def set_pinned(self, entry_id: str, pinned: bool) -> dict:
        entry = self.get(entry_id)
        if entry is None:
            raise VaultRefused(f"no vault entry {entry_id}")
        if entry["state"] != "live":
            raise VaultRefused(
                "that entry is a tombstone — a highlight cannot "
                "resurrect it")
        # A pin is a keep: pinned entries are exempt from TTL
        # expiry (sweep/_expire_if_due skip them), so a highlight
        # never silently tombstones. Unpinning past the original
        # due date re-arms expiry with a 7-day grace instead of
        # killing the entry on the spot.
        expires = entry["expires_at"]
        if not pinned and expires and expires <= self._now():
            expires = self._now() + 7 * 86400
        with self._conn() as conn:
            conn.execute("UPDATE mediavault SET pinned=?, "
                         "expires_at=? WHERE id=?",
                         (1 if pinned else 0, expires,
                          entry["id"]))
        return self.get(entry["id"])

    def expiring(self, *, days: float = 7.0,
                 limit: int = 30) -> list[dict]:
        """Live unpinned entries due to expire within ``days``,
        soonest first — the pin-it-before-it-goes list. Pinned
        entries never appear: they are already kept."""
        self.sweep()
        horizon = self._now() + abs(days) * 86400
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM mediavault WHERE state='live' "
                "AND pinned=0 AND expires_at>0 "
                "AND expires_at<=? "
                "ORDER BY expires_at ASC, rowid ASC LIMIT ?",
                (horizon, max(1, int(limit)))).fetchall()
        return [dict(r) for r in rows]

    def highlights(self, limit: int = 30) -> list[dict]:
        self.sweep()
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM mediavault WHERE state='live' "
                "AND pinned=1 ORDER BY created_at DESC, "
                "rowid DESC LIMIT ?",
                (max(1, int(limit)),)).fetchall()
        return [dict(r) for r in rows]

    def thread(self, entry_id: str, *,
               window_s: float = 3600.0,
               limit: int = 30) -> list[dict]:
        """Context thread: live media from the same chat around
        the anchor entry, chronological — what surrounded it."""
        anchor = self.get(entry_id)
        if anchor is None or anchor["state"] != "live":
            return []
        if not anchor["chat_key"]:
            return [anchor]
        self.sweep()
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM mediavault WHERE state='live' "
                "AND chat_key=? AND created_at BETWEEN ? AND ? "
                "ORDER BY created_at ASC, rowid ASC LIMIT ?",
                (anchor["chat_key"],
                 anchor["created_at"] - abs(window_s),
                 anchor["created_at"] + abs(window_s),
                 max(1, int(limit)))).fetchall()
        return [dict(r) for r in rows]

    # ── laws in motion ──────────────────────────────────────────

    def set_consent(self, entry_id: str, consent: str) -> dict:
        if consent not in ("granted", "declined", "pending"):
            raise VaultRefused(f"unknown consent state {consent!r}")
        entry = self.get(entry_id)
        if entry is None:
            raise VaultRefused(f"no vault entry {entry_id}")
        if entry["state"] != "live":
            raise VaultRefused(
                "that entry is a tombstone — consent cannot "
                "resurrect it")
        with self._conn() as conn:
            conn.execute("UPDATE mediavault SET consent=? "
                         "WHERE id=?", (consent, entry["id"]))
        return self.get(entry["id"])

    # ── bulk consent by sender + per-kind TTL ───────────────────

    def sender_consent(self, sender: str) -> str:
        """Standing consent rule for a sender, or "" if none."""
        if not (sender or "").strip():
            return ""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT consent FROM mediavault_sender_consent "
                "WHERE sender=? COLLATE NOCASE",
                (sender.strip(),)).fetchone()
        return row["consent"] if row else ""

    def sender_consent_rules(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT sender, consent, updated_at FROM "
                "mediavault_sender_consent ORDER BY sender"
            ).fetchall()
        return [dict(r) for r in rows]

    def set_consent_by_sender(self, sender: str,
                              consent: str) -> dict:
        """Bulk grant/decline: flip every live non-owner entry
        from this sender and arm the standing rule so future
        arrivals inherit it. Tombstones never resurrect; owner
        media is never re-consented by a bulk door."""
        if consent not in ("granted", "declined"):
            raise VaultRefused(
                f"bulk consent is granted/declined, not "
                f"{consent!r}")
        sender = (sender or "").strip()
        if not sender:
            raise VaultRefused("bulk consent needs a sender")
        self.sweep()
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE mediavault SET consent=? WHERE "
                "state='live' AND consent<>'owner' AND "
                "LOWER(sender)=LOWER(?) AND consent<>?",
                (consent, sender, consent))
            changed = cur.rowcount
            total = conn.execute(
                "SELECT COUNT(*) n FROM mediavault WHERE "
                "state='live' AND consent<>'owner' AND "
                "LOWER(sender)=LOWER(?)",
                (sender,)).fetchone()["n"]
            conn.execute(
                "INSERT INTO mediavault_sender_consent "
                "(sender, consent, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(sender) DO UPDATE SET "
                "consent=excluded.consent, "
                "updated_at=excluded.updated_at",
                (sender, consent, self._now()))
        return {"sender": sender, "consent": consent,
                "changed": changed, "live": total,
                "already": total - changed}

    def clear_sender_consent(self, sender: str) -> bool:
        """Drop the standing rule; existing entries keep the
        consent they already carry."""
        with self._conn() as conn:
            cur = conn.execute(
                "DELETE FROM mediavault_sender_consent WHERE "
                "sender=? COLLATE NOCASE",
                ((sender or "").strip(),))
        return cur.rowcount > 0

    def _ttl_days(self, kind: str) -> float:
        """Armed TTL days for a kind at arrival. Per-kind env
        NM_MEDIAVAULT_TTL_<KIND>_DAYS wins (0 = keep forever,
        junk falls through); NM_MEDIAVAULT_TTL_DAYS is the
        fallback; unset everywhere = 0, no expiry — no
        artificial death by default."""
        if self._ttl_by_kind is not None:
            try:
                return max(0.0, float(
                    self._ttl_by_kind.get(kind, 0) or 0))
            except (TypeError, ValueError):
                return 0.0
        for key in (f"NM_MEDIAVAULT_TTL_{kind.upper()}_DAYS",
                    "NM_MEDIAVAULT_TTL_DAYS"):
            raw = os.environ.get(key, "").strip()
            if not raw:
                continue
            try:
                return max(0.0, float(raw))
            except ValueError:
                continue
        return 0.0

    def ttl_report(self) -> dict[str, float]:
        return {kind: self._ttl_days(kind) for kind in KINDS}

    def note_transcript(self, entry_id: str, text: str) -> dict:
        entry = self.get(entry_id)
        if entry is None:
            raise VaultRefused(f"no vault entry {entry_id}")
        if entry["state"] != "live":
            raise VaultRefused("tombstones take no transcript")
        with self._conn() as conn:
            conn.execute("UPDATE mediavault SET transcript=? "
                         "WHERE id=?", (text, entry["id"]))
        return self.get(entry["id"])

    def forget(self, entry_id: str, by: str = "owner") -> dict:
        entry = self.get(entry_id)
        if entry is None:
            raise VaultRefused(f"no vault entry {entry_id}")
        if entry["state"] != "live":
            return entry
        reason = ("sender-deleted" if by == "sender"
                  else "owner-forgot")
        self._tombstone(entry, reason)
        return self.get(entry["id"])

    def _tombstone(self, entry: dict, reason: str) -> None:
        path = entry.get("vault_path") or ""
        if path and os.path.isfile(path):
            with contextlib.suppress(OSError):
                os.remove(path)
        # Hard tombstones keep hash+ref (the resurrection ban);
        # soft ones drop them so the owner may vault it again.
        keep = reason in ("view-once", "sender-deleted")
        with self._conn() as conn:
            conn.execute(
                "UPDATE mediavault SET state='tombstone', pinned=0, "
                "tombstone_reason=?, vault_path='', caption='', "
                "transcript='', deleted_at=?, sha256=?, "
                "source_ref=? WHERE id=?",
                (reason, self._now(),
                 entry["sha256"] if keep else "",
                 entry["source_ref"] if keep else "",
                 entry["id"]))

    def _expire_if_due(self, entry: dict) -> bool:
        if (entry["state"] == "live" and not entry.get("pinned")
                and entry["expires_at"]
                and entry["expires_at"] <= self._now()):
            self._tombstone(entry, "expired")
            return True
        return False

    def sweep(self) -> int:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM mediavault WHERE state='live' "
                "AND pinned=0 AND expires_at>0 "
                "AND expires_at<=?",
                (self._now(),)).fetchall()
        for row in rows:
            self._tombstone(dict(row), "expired")
        return len(rows)

    # ── quota ───────────────────────────────────────────────────
    # Auto-ingest copies up to NM_MEDIAVAULT_MAX_MB per item with
    # no total bound — on a phone disk that fills the box. The
    # quota (NM_MEDIAVAULT_QUOTA_MB, unset = unlimited) caps live
    # bytes: expired entries sweep first, then oldest unpinned
    # entries evict soft (re-vaultable, never a hard ban) in
    # consent tiers — declined, pending, granted, owner last.
    # Pinned highlights are keeps: never evicted, exactly as
    # they never expire. When only pinned bytes block the fit,
    # the arrival refuses in words instead of breaking the keep.

    def _quota(self) -> int:
        if self._quota_bytes is not None:
            return max(0, int(self._quota_bytes))
        try:
            mb = float(os.environ.get(
                "NM_MEDIAVAULT_QUOTA_MB", "") or 0)
        except ValueError:
            mb = 0.0
        return max(0, int(mb * 1024 * 1024))

    def _live_bytes(self) -> int:
        with self._conn() as conn:
            return conn.execute(
                "SELECT COALESCE(SUM(size),0) b FROM mediavault "
                "WHERE state='live'").fetchone()["b"]

    def _quota_fields(self, used: int) -> dict[str, Any]:
        quota = self._quota()
        with self._conn() as conn:
            evictable = conn.execute(
                "SELECT COALESCE(SUM(size),0) b FROM mediavault "
                "WHERE state='live' AND pinned=0"
            ).fetchone()["b"]
        return {"quota_bytes": quota, "quota_used": used,
                "quota_headroom": (quota - used) if quota else None,
                "evictable_bytes": evictable}

    def _make_room(self, incoming: int) -> int:
        """Evict until ``incoming`` fits the quota; returns the
        evicted count. Raises VaultRefused when it cannot fit
        without breaking a pin (or can never fit at all)."""
        quota = self._quota()
        if not quota or incoming <= 0:
            return 0
        if incoming > quota:
            raise VaultRefused(
                f"that file alone ({incoming} bytes) exceeds the "
                f"vault quota ({quota} bytes, "
                "NM_MEDIAVAULT_QUOTA_MB) — nothing evicted "
                "chasing a fit that can never happen")
        self.sweep()  # expired bytes free before live eviction
        # Refuse before evicting anyone when even evicting
        # everything evictable cannot make it fit — a refused
        # arrival never destroys vaulted media on its way out.
        fields = self._quota_fields(self._live_bytes())
        if (fields["quota_used"] - fields["evictable_bytes"]
                + incoming > quota):
            raise VaultRefused(
                "the vault is at its quota "
                f"({quota} bytes, NM_MEDIAVAULT_QUOTA_MB) "
                "and everything that would have to go is "
                "pinned — pinned highlights are keeps and "
                "never evict; unpin or forget something, or "
                "raise the quota (/mediavault quota)")
        evicted = 0
        while self._live_bytes() + incoming > quota:
            with self._conn() as conn:
                row = conn.execute(
                    "SELECT * FROM mediavault WHERE state='live' "
                    "AND pinned=0 AND size>0 ORDER BY "
                    "CASE consent WHEN 'declined' THEN 0 "
                    "WHEN 'pending' THEN 1 WHEN 'granted' THEN 2 "
                    "ELSE 3 END, created_at ASC, rowid ASC "
                    "LIMIT 1").fetchone()
            if row is None:
                raise VaultRefused(
                    "the vault is at its quota "
                    f"({quota} bytes, NM_MEDIAVAULT_QUOTA_MB) "
                    "and everything left is pinned — pinned "
                    "highlights are keeps and never evict; "
                    "unpin or forget something, or raise the "
                    "quota (/mediavault quota)")
            self._tombstone(dict(row), "quota-evicted")
            evicted += 1
        return evicted

    def quota_report(self, limit: int = 5) -> dict[str, Any]:
        self.sweep()
        used = self._live_bytes()
        with self._conn() as conn:
            pinned_bytes = conn.execute(
                "SELECT COALESCE(SUM(size),0) b FROM mediavault "
                "WHERE state='live' AND pinned=1"
            ).fetchone()["b"]
            largest = conn.execute(
                "SELECT * FROM mediavault WHERE state='live' "
                "AND size>0 ORDER BY size DESC, rowid ASC "
                "LIMIT ?", (max(1, int(limit)),)).fetchall()
        return {**self._quota_fields(used),
                "pinned_bytes": pinned_bytes,
                "largest": [dict(r) for r in largest]}

    def by_source_ref(self, source_ref: str) -> dict | None:
        if not source_ref:
            return None
        return self._row("source_ref=?", (source_ref,))

    def forget_by_source_ref(self, source_ref: str, *,
                             kind: str = "document",
                             chat_key: str = "",
                             sender: str = "") -> dict:
        """Sender-deleted event for a platform message: tombstone
        the vaulted entry, or plant the hard tombstone when the
        delete beat the download — the later arrival is refused."""
        entry = self.by_source_ref(source_ref)
        if entry is not None:
            if entry["state"] == "live":
                self._tombstone(entry, "sender-deleted")
                entry = self.get(entry["id"])
            return entry
        now = self._now()
        return self._insert(
            kind=kind if kind in KINDS else "document",
            chat_key=chat_key, sender=sender, caption="",
            transcript="", vault_path="", sha256="", size=0,
            duration_s=0.0, source_ref=source_ref,
            consent="declined", state="tombstone",
            tombstone_reason="sender-deleted", created_at=now,
            expires_at=0.0, deleted_at=now)

    def resend_plan(self, entry_id: str,
                    target_chat: str = "") -> dict[str, Any]:
        entry = self.get(entry_id)
        if entry is None:
            return {"ok": False,
                    "reason": f"no vault entry {entry_id}"}
        if entry["state"] != "live":
            why = {"view-once": "it was view-once — never kept, "
                                "never resent",
                   "sender-deleted": "its sender deleted it — "
                                     "the vault never resurrects it",
                   "expired": "it expired and was tombstoned",
                   "owner-forgot": "you forgot it — vault it "
                                   "again to resend",
                   "quota-evicted": "it was evicted to make "
                                    "quota room — vault it "
                                    "again to resend"}.get(
                       entry["tombstone_reason"],
                       "it is a tombstone")
            return {"ok": False, "reason": why, "entry": entry}
        if entry["consent"] == "declined":
            return {"ok": False, "entry": entry,
                    "reason": "consent was declined — it does "
                              "not travel"}
        if (entry["consent"] == "pending" and target_chat
                and entry["chat_key"]
                and target_chat != entry["chat_key"]):
            return {"ok": False, "entry": entry,
                    "reason": "consent is still pending — it may "
                              "return to its own chat, but not "
                              "travel to another until granted"}
        if not entry["vault_path"] or not os.path.isfile(
                entry["vault_path"]):
            return {"ok": False, "entry": entry,
                    "reason": "the vault copy is missing on disk"}
        return {"ok": True, "entry": entry,
                "path": entry["vault_path"],
                "caption": entry["caption"],
                "send_kind": _SEND_KIND.get(entry["kind"],
                                            "document")}


def record_media(store: MediaVaultStore | None = None,
                 **fields: Any) -> dict[str, Any]:
    """Programmatic ingest door for bridge/runtime media arrival."""
    return (store or MediaVaultStore()).record(**fields)


# ── inbound auto-ingest ─────────────────────────────────────────
# The bridge/runtime arrival seam: every inbound ChatMessage with
# media is vaulted at intake (before vision-off can drop it, before
# the reply turn), so the timeline is what actually flowed through
# the owner's chats — not only what someone remembered to /add.
# Duck-typed on purpose: no base import, no cycle, adapters and
# tests hand over the same shape. Never raises; every item gets a
# named outcome (vaulted/deduped/tombstoned/refused/skipped).

_INGEST_KIND = {
    "image": "photo", "photo": "photo", "video": "video",
    "video_note": "video", "voice": "voice", "audio": "audio",
    "document": "document", "sticker": "sticker", "gif": "gif",
    "animation": "gif",
}

#: One message never vaults more than this many attachments.
_INGEST_MAX_ITEMS = 10


def _ingest_enabled(meta: dict) -> bool:
    if meta.get("mediavault_ingest") is False:
        return False
    raw = os.environ.get("NM_MEDIAVAULT_INGEST", "").strip().lower()
    return raw not in ("off", "0", "false", "no")


def _ingest_max_bytes() -> int:
    try:
        mb = float(os.environ.get("NM_MEDIAVAULT_MAX_MB", "")
                   or 64)
    except ValueError:
        mb = 64.0
    return max(1, int(mb * 1024 * 1024))


def _ingest_kind(media: Any) -> str:
    if getattr(media, "is_voice", False) or getattr(
            media, "voice_note", False):
        return "voice"
    kind = _INGEST_KIND.get(
        str(getattr(media, "kind", "") or "").strip().lower())
    if kind:
        return kind
    mime = str(getattr(media, "mime", "") or "").lower()
    for prefix, mapped in (("image/", "photo"), ("video/", "video"),
                           ("audio/", "audio")):
        if mime.startswith(prefix):
            return mapped
    return guess_kind(str(getattr(media, "path", "") or ""))


def _deleted_ids(meta: dict) -> list[str]:
    """Sender-deleted ids an adapter stamped on this event.

    Every adapter's delete feed (WhatsApp revoke, Telegram
    MessageDeleted, Discord raw delete) stamps
    ``sender_deleted``/``deleted_for_everyone`` plus
    ``deleted_message_id``/``deleted_message_ids``; the older
    evidentiary shape (``service="delete"`` + ``deleted_ids``)
    is honoured too so an unstamped feed still tombstones.
    """
    stamped = meta.get("sender_deleted") is True or meta.get(
        "deleted_for_everyone") is True
    if not stamped and meta.get("service") != "delete":
        return []
    ids: list[str] = []
    for key in ("deleted_message_ids", "deleted_ids"):
        raw = meta.get(key)
        if isinstance(raw, (list, tuple)):
            ids += [str(x) for x in raw if str(x or "")]
    single = str(meta.get("deleted_message_id") or "")
    if single and single not in ids:
        ids.insert(0, single)
    seen: set[str] = set()
    return [i for i in ids if not (i in seen or seen.add(i))]


def ingest_message(message: Any, *,
                   store: MediaVaultStore | None = None,
                   sender_is_owner: bool = False) -> list[dict]:
    """Vault one inbound message's media. Returns per-item
    outcomes; stamps ``meta["mediavault_ids"]`` with live entry
    ids so STT/assistant downstream can find them. Outbound,
    service/bot and opted-out messages vault nothing."""
    meta = getattr(message, "meta", None)
    if not isinstance(meta, dict):
        meta = {}
    if not getattr(message, "incoming", False):
        return []
    deleted_ids = _deleted_ids(meta)
    if meta.get("sender_is_bot") is True:
        return []
    if meta.get("service") and not deleted_ids:
        # Service traffic vaults nothing — except the delete
        # feed itself, which every adapter stamps
        # sender_deleted (service="delete" + deleted_ids).
        return []
    if not _ingest_enabled(meta):
        return []
    chat = getattr(message, "chat", None)
    chat_key = str(getattr(chat, "key", "") or "")
    sender = str(getattr(message, "sender", "") or "")
    owner = bool(sender_is_owner or meta.get("is_owner") is True
                 or meta.get("from_owner") is True
                 or meta.get("own_message") is True
                 or meta.get("self_chat") is True)
    s = store or MediaVaultStore()
    outcomes: list[dict] = []

    # Sender-deleted event: no media rides it, the ref is the
    # point. Tombstone (or plant the ban) and stop. One event
    # may carry many ids (Telegram MessageDeleted).
    if deleted_ids:
        refs = []
        for deleted_id in deleted_ids:
            base = f"{chat_key}:{deleted_id}"
            # Album items carry :<index> suffixes: tombstone
            # the slots that exist; the base ref alone plants
            # the ban when the delete beat the download (no
            # tombstone spam).
            slots = [ref for i in range(_INGEST_MAX_ITEMS)
                     if s.by_source_ref(
                         ref := f"{base}:{i}")]
            if slots and s.by_source_ref(base) is None:
                refs += slots
            else:
                refs.append(base)
                refs += slots
        for ref in refs:
            try:
                entry = s.forget_by_source_ref(
                    ref, chat_key=chat_key, sender=sender)
                outcomes.append({"status": "tombstoned",
                                 "id": entry["id"],
                                 "source_ref": ref})
            except Exception as exc:  # noqa: BLE001 - named, kept
                outcomes.append({"status": "skipped",
                                 "reason": str(exc)[:160],
                                 "source_ref": ref})
        return outcomes

    media_items = list(getattr(message, "media", None) or [])
    if not media_items:
        return []
    message_id = str(getattr(message, "message_id", "") or "")
    text = str(getattr(message, "text", "") or "").strip()
    transcript = str(meta.get("transcript")
                     or meta.get("stt_text") or "").strip()
    max_bytes = _ingest_max_bytes()
    live_ids: list[str] = []
    for index, media in enumerate(media_items[:_INGEST_MAX_ITEMS]):
        kind = _ingest_kind(media)
        if message_id:
            source_ref = f"{chat_key}:{message_id}"
            if len(media_items) > 1:
                source_ref += f":{index}"
        else:
            source_ref = str(getattr(media, "file_id", "") or "")
        view_once = bool(getattr(media, "view_once", False)
                         or meta.get("view_once") is True)
        path = str(getattr(media, "path", "") or "")
        try:
            existing = s.by_source_ref(source_ref)
            if existing is not None:
                # A live entry dedupes; a tombstone refuses the
                # arrival (view-once replay reads tombstoned).
                status = ("deduped" if existing["state"] == "live"
                          else "tombstoned" if view_once
                          else "refused")
                outcomes.append({"status": status,
                                 "id": existing["id"],
                                 "source_ref": source_ref})
                if existing["state"] == "live":
                    live_ids.append(existing["id"])
                continue
            if not view_once:
                if not path or not os.path.isfile(path):
                    outcomes.append({
                        "status": "skipped",
                        "reason": "no local file at arrival — "
                                  "nothing vaulted",
                        "source_ref": source_ref})
                    continue
                size = os.path.getsize(path)
                if size > max_bytes:
                    outcomes.append({
                        "status": "skipped",
                        "reason": f"too large to vault "
                                  f"({size} bytes > {max_bytes} "
                                  f"cap, NM_MEDIAVAULT_MAX_MB)",
                        "source_ref": source_ref})
                    continue
            caption = ""
            if not view_once:
                caption = text if index == 0 else ""
                name = str(getattr(media, "name", "") or "")
                if name and name not in caption:
                    caption = (caption + " " + name).strip()
            duration = float(getattr(media, "audio_seconds", 0)
                             or meta.get("duration_s") or 0)
            entry = s.record(
                kind=kind, chat_key=chat_key, sender=sender,
                sender_is_owner=owner, caption=caption,
                transcript="" if view_once else transcript,
                file_path=path if path and os.path.isfile(path)
                else "",
                source_ref=source_ref, view_once=view_once,
                duration_s=duration)
            if entry["state"] == "tombstone":
                outcomes.append({"status": "tombstoned",
                                 "id": entry["id"],
                                 "source_ref": source_ref})
            else:
                outcome = {
                    "status": "deduped" if entry.get("deduped")
                    else "vaulted",
                    "id": entry["id"], "source_ref": source_ref}
                if entry.get("quota_evicted"):
                    outcome["quota_evicted"] = \
                        entry["quota_evicted"]
                outcomes.append(outcome)
                live_ids.append(entry["id"])
        except VaultRefused as exc:
            outcomes.append({"status": "refused",
                             "reason": str(exc)[:200],
                             "source_ref": source_ref})
        except Exception as exc:  # noqa: BLE001 - intake never dies
            outcomes.append({"status": "skipped",
                             "reason": str(exc)[:160],
                             "source_ref": source_ref})
    if live_ids:
        with contextlib.suppress(Exception):
            message.meta["mediavault_ids"] = live_ids
    return outcomes


def note_transcript_for_message(
        message: Any, transcript: str, *,
        store: MediaVaultStore | None = None) -> int:
    """STT finished after ingest: attach what was said to the
    vaulted voice entry so search finds it. Returns entries
    noted; tombstones and missing ids are skipped in silence."""
    text = str(transcript or "").strip()
    meta = getattr(message, "meta", None)
    ids = meta.get("mediavault_ids") if isinstance(meta, dict) \
        else None
    if not text or not ids:
        return 0
    s = store or MediaVaultStore()
    noted = 0
    for entry_id in ids:
        try:
            s.note_transcript(str(entry_id), text)
            noted += 1
        except Exception:  # noqa: BLE001 - best-effort attach
            continue
    return noted


# ── /mediavault surface ─────────────────────────────────────────

def _stamp(ts: float) -> str:
    return time.strftime("%d %b %H:%M", time.localtime(ts))


def _line(entry: dict) -> str:
    icon = _KIND_ICON.get(entry["kind"], "📦")
    who = entry["sender"] or "unknown sender"
    what = (entry["caption"] or entry["transcript"] or "")[:60]
    consent = {"pending": " · consent pending",
               "declined": " · consent declined"}.get(
                   entry["consent"], "")
    pin = "📌 " if entry.get("pinned") else ""
    return (f"{pin}{icon} [{entry['id']}] {entry['kind']} · {who} · "
            f"{_stamp(entry['created_at'])}{consent}"
            + (f"\n   {what}" if what else ""))


def _buttons(entry: dict) -> list[str]:
    return [
        f"• Resend this {entry['kind']}: "
        f"`/mediavault resend {entry['id']}`",
        f"• Forget it: `/mediavault forget {entry['id']}`",
        (f"• Unpin highlight: `/mediavault unpin {entry['id']}`"
         if entry.get("pinned") else
         f"• Pin as highlight: `/mediavault pin {entry['id']}`"),
        f"• Context around it: `/mediavault thread {entry['id']}`",
    ]


def _human_bytes(n: int) -> str:
    for unit, step in (("GB", 1024 ** 3), ("MB", 1024 ** 2),
                       ("KB", 1024)):
        if abs(n) >= step:
            return f"{n / step:.1f} {unit}"
    return f"{n} bytes"


def _usage() -> str:
    return (
        "🗄️ MediaVault — your voice/media timeline\n"
        "Every voice note, photo, video and document Devon vaults, "
        "indexed by who sent it, where, and what was said in it. "
        "View-once is never kept; sender-deleted media never "
        "resurrects; other people's media needs consent before it "
        "travels to another chat.\n\n"
        "• Timeline: `/mediavault timeline`\n"
        "• One chat: `/mediavault chat <chat-key>`\n"
        "• One sender: `/mediavault from <sender>`\n"
        "• Voice notes only: `/mediavault voices`\n"
        "• Search captions/transcripts: `/mediavault search price`\n"
        "• Vault a file: `/mediavault add <path> [caption]`\n"
        "• Highlights reel: `/mediavault highlights` · "
        "`/mediavault reel`\n"
        "• Pin / context: `/mediavault pin <id>` · "
        "`/mediavault thread <id>` (pinned = kept, never "
        "expires)\n"
        "• Expiring soon: `/mediavault expiring`\n"
        "• Pending consent: `/mediavault consent` · bulk: "
        "`/mediavault grant-all <sender>` / `decline-all "
        "<sender>` (standing rule, future arrivals inherit; "
        "`consent-clear <sender>` drops it)\n"
        "• Expiry per kind: `/mediavault ttl` "
        "(NM_MEDIAVAULT_TTL_<KIND>_DAYS, 0 = keep forever; "
        "unset = no expiry)\n"
        "• Disk quota: `/mediavault quota` "
        "(NM_MEDIAVAULT_QUOTA_MB caps live bytes; pinned "
        "never evicts)\n"
        "• Vault stats: `/mediavault stats`\n"
        "Inbound media vaults itself at arrival "
        "(NM_MEDIAVAULT_INGEST=off stops it); view-once and "
        "sender-deleted are tombstones only.")


def control_mediavault(tail: str = "", context: Any = None, *,
                       chat_key: str = "",
                       store: MediaVaultStore | None = None,
                       deliver: Callable | None = None) -> str:
    """Owner surface. Never raises — refusals render in words."""
    s = store or getattr(context, "mediavault_store", None) \
        or MediaVaultStore()
    parts = (tail or "").strip().split()
    verb = parts[0].lower() if parts else ""
    rest = (tail or "").strip()[len(parts[0]):].strip() if parts \
        else ""
    try:
        if verb in ("", "help", "?"):
            return _usage()
        if verb in ("timeline", "list", "voices", "media"):
            kind = "voice" if verb == "voices" else ""
            if rest and rest.split()[0].lower() in KINDS:
                kind = rest.split()[0].lower()
            rows = s.timeline(kind=kind)
            if not rows:
                return ("🗄️ MediaVault is empty"
                        + (f" for {kind}" if kind else "")
                        + " — media Devon vaults will land here.\n"
                        "• Vault a file: `/mediavault add <path>`")
            lines = [f"🗄️ MediaVault timeline "
                     f"({len(rows)} shown)", ""]
            for row in rows:
                lines.append(_line(row))
            lines += ["", *_buttons(rows[0]),
                      "• Search the vault: `/mediavault search "
                      "<words>`"]
            return "\n".join(lines)
        if verb in ("chat", "from"):
            if not rest:
                return (f"usage: /mediavault {verb} "
                        + ("<chat-key>" if verb == "chat"
                           else "<sender>"))
            rows = s.timeline(
                chat_key=rest if verb == "chat" else "",
                sender=rest if verb == "from" else "")
            if not rows:
                return (f"🗄️ MediaVault is empty for "
                        f"{verb} {rest} — nothing vaulted "
                        "there yet.\n"
                        "• Full timeline: `/mediavault timeline`")
            lines = [f"🗄️ MediaVault {verb} {rest} "
                     f"({len(rows)} shown)", ""]
            lines += [_line(row) for row in rows]
            lines += ["", *_buttons(rows[0])]
            return "\n".join(lines)
        if verb == "search":
            if not rest:
                return "usage: /mediavault search <words>"
            rows = s.search(rest)
            if not rows:
                return (f"nothing in the vault matches {rest!r} — "
                        "captions, transcripts and senders are "
                        "searched.")
            lines = [f"🗄️ {len(rows)} vault match(es) for "
                     f"{rest!r}", ""]
            lines += [_line(r) for r in rows]
            lines += ["", *_buttons(rows[0])]
            return "\n".join(lines)
        if verb == "add":
            bits = rest.split(None, 1)
            if not bits:
                return "usage: /mediavault add <path> [caption]"
            entry = s.record(
                file_path=bits[0], chat_key=chat_key,
                sender="owner", sender_is_owner=True,
                caption=bits[1] if len(bits) > 1 else "")
            if entry.get("deduped"):
                return (f"already vaulted as [{entry['id']}] — "
                        "same bytes, one entry.\n"
                        + _line(entry))
            evict_note = (
                f"\n(quota made room: {entry['quota_evicted']} "
                "oldest unpinned entr"
                + ("y" if entry["quota_evicted"] == 1 else "ies")
                + " evicted soft — `/mediavault quota`)"
                if entry.get("quota_evicted") else "")
            return (f"🗄️ vaulted [{entry['id']}] "
                    f"{entry['kind']}.\n" + _line(entry)
                    + evict_note + "\n"
                    + "\n".join(_buttons(entry)))
        if verb == "show":
            entry = s.get(rest.split()[0]) if rest else None
            if entry is None:
                return f"no vault entry {rest!r}"
            if entry["state"] != "live":
                return (f"🪦 [{entry['id']}] {entry['kind']} — "
                        f"tombstone ({entry['tombstone_reason']}). "
                        "The content is gone and stays gone.")
            lines = [_line(entry),
                     f"chat: {entry['chat_key'] or '—'} · "
                     f"consent: {entry['consent']} · "
                     f"{entry['size']} bytes"]
            if entry["transcript"]:
                lines.append(f"📝 {entry['transcript'][:300]}")
            lines += _buttons(entry)
            return "\n".join(lines)
        if verb in ("grant-all", "decline-all"):
            if not rest:
                return f"usage: /mediavault {verb} <sender>"
            rep_b = s.set_consent_by_sender(
                rest, "granted" if verb == "grant-all"
                else "declined")
            return (f"{'✅' if verb == 'grant-all' else '⛔'} "
                    f"consent {rep_b['consent']} for "
                    f"{rep_b['sender']}: {rep_b['changed']} "
                    f"entr"
                    + ("y" if rep_b["changed"] == 1 else "ies")
                    + f" flipped ({rep_b['live']} live from "
                    "them; owner media and tombstones "
                    "untouched). Future arrivals from "
                    f"{rep_b['sender']} inherit this until "
                    f"`/mediavault consent-clear "
                    f"{rep_b['sender']}`.\n"
                    "• Waiting on consent: "
                    "`/mediavault consent`")
        if verb == "consent-clear":
            if not rest:
                return "usage: /mediavault consent-clear <sender>"
            had = s.clear_sender_consent(rest)
            return (f"consent rule for {rest} cleared — "
                    "existing entries keep their consent, new "
                    "arrivals start pending again."
                    if had else
                    f"no standing consent rule for {rest} — "
                    "nothing to clear.")
        if verb == "ttl":
            ttls = s.ttl_report()
            lines = ["⏳ MediaVault expiry per kind (armed at "
                     "arrival; pinned highlights never "
                     "expire):", ""]
            for kind in KINDS:
                days = ttls[kind]
                lines.append(
                    f"{_KIND_ICON.get(kind, '📦')} {kind}: "
                    + (f"{days:g} days "
                       f"(NM_MEDIAVAULT_TTL_{kind.upper()}"
                       "_DAYS)" if days else
                       "kept forever (no TTL armed)"))
            lines += ["",
                      "Arm one: NM_MEDIAVAULT_TTL_VOICE_DAYS=7 "
                      "· all kinds: NM_MEDIAVAULT_TTL_DAYS=30 "
                      "· per-kind 0 keeps that kind forever. "
                      "Arming never retroactively expires "
                      "what is already vaulted.",
                      "• Expiring soon: `/mediavault expiring`"]
            return "\n".join(lines)
        if verb in ("grant", "decline"):
            entry = s.set_consent(
                rest.split()[0],
                "granted" if verb == "grant" else "declined")
            return (f"consent {entry['consent']} for "
                    f"[{entry['id']}] {entry['kind']} from "
                    f"{entry['sender'] or 'unknown sender'}.")
        if verb == "consent":
            rows = [r for r in s.timeline(limit=100)
                    if r["consent"] == "pending"]
            if not rows:
                return "no media is waiting on consent."
            lines = ["🗄️ waiting on consent — these may return "
                     "to their own chat but not travel:", ""]
            for row in rows:
                lines.append(_line(row))
                lines.append(
                    f"• Allow travel: `/mediavault grant "
                    f"{row['id']}`")
                lines.append(
                    f"• Refuse travel: `/mediavault decline "
                    f"{row['id']}`")
            senders = sorted({r["sender"] for r in rows
                              if r["sender"]})
            if senders:
                lines += ["", "decide once per sender "
                          "(future arrivals inherit):"]
                for sender in senders:
                    lines.append(
                        f"• Allow all from {sender}: "
                        f"`/mediavault grant-all {sender}`")
                    lines.append(
                        f"• Refuse all from {sender}: "
                        f"`/mediavault decline-all {sender}`")
            rules = s.sender_consent_rules()
            if rules:
                lines += ["", "standing rules: " + ", ".join(
                    f"{r['sender']}={r['consent']}"
                    for r in rules)]
            return "\n".join(lines)
        if verb == "note":
            bits = rest.split(None, 1)
            if len(bits) < 2:
                return "usage: /mediavault note <id> <transcript>"
            entry = s.note_transcript(bits[0], bits[1])
            return f"📝 transcript saved on [{entry['id']}]."
        if verb == "forget":
            entry = s.forget(rest.split()[0], by="owner")
            return (f"🪦 [{entry['id']}] forgotten — file removed, "
                    "tombstone kept. Vault the same file again "
                    "any time; your own forget does not ban it.")
        if verb == "resend":
            bits = rest.split()
            if not bits:
                return "usage: /mediavault resend <id> [chat]"
            target = bits[1] if len(bits) > 1 else chat_key
            plan = s.resend_plan(bits[0], target_chat=target)
            if not plan["ok"]:
                return f"can't resend that: {plan['reason']}."
            entry = plan["entry"]
            if deliver is None:
                return (f"🗄️ ready to resend [{entry['id']}] "
                        f"{entry['kind']} — no delivery seam is "
                        "bound on this surface, so nothing was "
                        f"sent. Vault copy: {plan['path']}")
            ok = deliver(plan["path"], plan["caption"],
                         plan["send_kind"])
            if not ok:
                return (f"delivery failed for [{entry['id']}] — "
                        "the vault copy is intact, nothing was "
                        "marked sent.")
            return (f"📤 sent [{entry['id']}] {entry['kind']} "
                    "back into this chat.")
        if verb in ("pin", "unpin"):
            if not rest:
                return f"usage: /mediavault {verb} <id>"
            entry = s.set_pinned(rest.split()[0], verb == "pin")
            return (f"📌 [{entry['id']}] "
                    + ("pinned to highlights — kept, it will "
                       "not expire." if verb == "pin"
                       else "unpinned from highlights.")
                    + "\n" + _line(entry)
                    + "\n• See the reel: `/mediavault reel`")
        if verb == "expiring":
            rows = s.expiring(days=7)
            if not rows:
                return ("🗄️ nothing unpinned expires in the "
                        "next 7 days — pinned highlights are "
                        "kept for good.\n"
                        "• Highlights: `/mediavault highlights`")
            lines = [f"⏳ {len(rows)} entr"
                     + ("y expires" if len(rows) == 1
                        else "ies expire")
                     + " within 7 days — pin to keep:", ""]
            for row in rows:
                lines.append(
                    _line(row)
                    + f"\n   expires {_stamp(row['expires_at'])}")
                lines.append(
                    f"• Keep it: `/mediavault pin {row['id']}`")
            return "\n".join(lines)
        if verb in ("highlights", "reel"):
            rows = s.highlights()
            if not rows:
                return ("📌 no highlights yet — pin the media "
                        "worth keeping:\n"
                        "• Timeline: `/mediavault timeline`\n"
                        "• Pin one: `/mediavault pin <id>`")
            if verb == "highlights":
                lines = [f"📌 MediaVault highlights "
                         f"({len(rows)} pinned)", ""]
                lines += [_line(r) for r in rows]
                lines += ["", *_buttons(rows[0])]
                return "\n".join(lines)
            lines = [f"🎞️ MediaVault reel — {len(rows)} "
                     "highlight(s), by sender", ""]
            seen: dict[str, list[dict]] = {}
            for row in rows:
                seen.setdefault(row["sender"] or "unknown sender",
                                []).append(row)
            for sender, group in seen.items():
                lines.append(f"— {sender} ({len(group)})")
                lines += [_line(r) for r in group]
            lines += ["", *_buttons(rows[0])]
            return "\n".join(lines)
        if verb == "thread":
            if not rest:
                return "usage: /mediavault thread <id>"
            entry = s.get(rest.split()[0])
            if entry is None:
                return f"no vault entry {rest!r}"
            if entry["state"] != "live":
                return (f"🪦 [{entry['id']}] is a tombstone "
                        f"({entry['tombstone_reason']}) — its "
                        "thread stays gone with it.")
            rows = s.thread(entry["id"])
            lines = [f"🧵 context thread around [{entry['id']}] "
                     f"in {entry['chat_key'] or 'this chat'} "
                     f"({len(rows)} item(s), oldest first)", ""]
            for row in rows:
                mark = "▶ " if row["id"] == entry["id"] else ""
                lines.append(mark + _line(row))
            lines += ["", *_buttons(entry)]
            return "\n".join(lines)
        if verb == "sweep":
            n = s.sweep()
            return (f"swept {n} expired entr"
                    + ("y" if n == 1 else "ies")
                    + " into tombstones.")
        if verb == "quota":
            rep_q = s.quota_report()
            used = _human_bytes(rep_q["quota_used"])
            if rep_q["quota_bytes"]:
                head = (f"🗄️ vault quota: {used} of "
                        f"{_human_bytes(rep_q['quota_bytes'])} "
                        f"used, {_human_bytes(max(0, rep_q['quota_headroom']))} "
                        "headroom (NM_MEDIAVAULT_QUOTA_MB). "
                        "Over quota, oldest unpinned entries "
                        "evict soft — declined first, owner "
                        "last; pinned highlights never evict.")
            else:
                head = (f"🗄️ vault quota: unlimited — {used} "
                        "vaulted, no cap armed. Set "
                        "NM_MEDIAVAULT_QUOTA_MB to cap live "
                        "bytes on a small disk; pinned "
                        "highlights would still never evict.")
            lines = [head,
                     f"pinned keeps: "
                     f"{_human_bytes(rep_q['pinned_bytes'])} · "
                     f"evictable: "
                     f"{_human_bytes(rep_q['evictable_bytes'])}"]
            if rep_q["largest"]:
                lines += ["", "largest entries:"]
                for row in rep_q["largest"]:
                    lines.append(
                        _line(row)
                        + f"\n   {_human_bytes(row['size'])}"
                        + (" · 📌 pinned keep"
                           if row["pinned"] else ""))
                    if not row["pinned"]:
                        lines.append(
                            f"• Keep it: `/mediavault pin "
                            f"{row['id']}` · Free it: "
                            f"`/mediavault forget {row['id']}`")
            return "\n".join(lines)
        if verb == "stats":
            st = s.stats()
            kinds = ", ".join(f"{k} {v}" for k, v in
                              sorted(st["by_kind"].items())) \
                or "nothing yet"
            return (f"🗄️ MediaVault: {st['live']} live "
                    f"({kinds}), {st['bytes']} bytes, "
                    f"{st['pinned']} pinned highlight(s) kept, "
                    f"{st['expiring_7d']} expiring within 7 days, "
                    f"{st['pending_consent']} waiting on consent, "
                    f"{st['tombstones']} tombstone(s) kept honest."
                    + (f" Quota: {_human_bytes(st['bytes'])} of "
                       f"{_human_bytes(st['quota_bytes'])} "
                       f"({_human_bytes(max(0, st['quota_headroom']))} "
                       "headroom)."
                       if st["quota_bytes"] else
                       " Quota: unlimited "
                       "(NM_MEDIAVAULT_QUOTA_MB arms a cap).")
                    + (" TTL armed: " + ", ".join(
                        f"{k} {v:g}d" for k, v in
                        st["ttl_days"].items() if v) + "."
                       if any(st["ttl_days"].values()) else
                       " No TTL armed (kept forever).")
                    + "\n• Pin before it goes: "
                    "`/mediavault expiring` · Disk: "
                    "`/mediavault quota` · Expiry: "
                    "`/mediavault ttl`")
        return _usage()
    except VaultRefused as exc:
        return f"🗄️ vault refused: {exc}."
    except Exception as exc:  # noqa: BLE001 — surface never raises
        return f"🗄️ MediaVault hit a wall: {exc}"
