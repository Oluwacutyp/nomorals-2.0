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
  timeline stays honest about what was there.
* **Dedupe by content.** The same bytes vaulted twice are one entry
  (sha256), however many chats forwarded them.

Storage: SQLite under the NM_HOME seam (``social/mediavault.db``) +
vault copies under ``social/mediavault/`` — the voice_notes shape.
``record_media`` is the programmatic door for bridge/runtime ingest;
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
    created_at REAL, expires_at REAL, deleted_at REAL)"""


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
                 now_fn: Callable[[], float] = time.time):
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
        entry_id = uuid.uuid4().hex[:10]
        vault_path = ""
        size = 0
        if file_path:
            ext = os.path.splitext(file_path)[1].lower()
            vault_path = os.path.join(self._vault, entry_id + ext)
            shutil.copyfile(file_path, vault_path)
            size = os.path.getsize(vault_path)
        if not consent:
            consent = "owner" if sender_is_owner else "pending"
        expires = now + ttl_days * 86400 if ttl_days else 0.0
        return self._insert(
            entry_id=entry_id, kind=kind, chat_key=chat_key,
            sender=sender, caption=caption, transcript=transcript,
            vault_path=vault_path, sha256=digest, size=size,
            duration_s=float(duration_s or 0.0),
            source_ref=source_ref, consent=consent, state="live",
            tombstone_reason="", created_at=now,
            expires_at=expires, deleted_at=0.0)

    def _insert(self, entry_id: str = "", **fields: Any) -> dict:
        entry = {"id": entry_id or uuid.uuid4().hex[:10], **fields}
        cols = ("id", "kind", "chat_key", "sender", "caption",
                "transcript", "vault_path", "sha256", "size",
                "duration_s", "source_ref", "consent", "state",
                "tombstone_reason", "created_at", "expires_at",
                "deleted_at")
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
                 limit: int = 30) -> list[dict]:
        self.sweep()
        where, args = ["state='live'"], []
        if kind:
            where.append("kind=?")
            args.append(kind.lower())
        if chat_key:
            where.append("chat_key=?")
            args.append(chat_key)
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
        return {"by_kind": {r["kind"]: r["n"] for r in live},
                "bytes": sum(r["b"] for r in live),
                "live": sum(r["n"] for r in live),
                "tombstones": tombs, "pending_consent": pending}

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
                "UPDATE mediavault SET state='tombstone', "
                "tombstone_reason=?, vault_path='', caption='', "
                "transcript='', deleted_at=?, sha256=?, "
                "source_ref=? WHERE id=?",
                (reason, self._now(),
                 entry["sha256"] if keep else "",
                 entry["source_ref"] if keep else "",
                 entry["id"]))

    def _expire_if_due(self, entry: dict) -> bool:
        if (entry["state"] == "live" and entry["expires_at"]
                and entry["expires_at"] <= self._now()):
            self._tombstone(entry, "expired")
            return True
        return False

    def sweep(self) -> int:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM mediavault WHERE state='live' "
                "AND expires_at>0 AND expires_at<=?",
                (self._now(),)).fetchall()
        for row in rows:
            self._tombstone(dict(row), "expired")
        return len(rows)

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
    return (f"{icon} [{entry['id']}] {entry['kind']} · {who} · "
            f"{_stamp(entry['created_at'])}{consent}"
            + (f"\n   {what}" if what else ""))


def _buttons(entry: dict) -> list[str]:
    return [
        f"• Resend this {entry['kind']}: "
        f"`/mediavault resend {entry['id']}`",
        f"• Forget it: `/mediavault forget {entry['id']}`",
    ]


def _usage() -> str:
    return (
        "🗄️ MediaVault — your voice/media timeline\n"
        "Every voice note, photo, video and document Devon vaults, "
        "indexed by who sent it, where, and what was said in it. "
        "View-once is never kept; sender-deleted media never "
        "resurrects; other people's media needs consent before it "
        "travels to another chat.\n\n"
        "• Timeline: `/mediavault timeline`\n"
        "• Voice notes only: `/mediavault voices`\n"
        "• Search captions/transcripts: `/mediavault search price`\n"
        "• Vault a file: `/mediavault add <path> [caption]`\n"
        "• Pending consent: `/mediavault consent`\n"
        "• Vault stats: `/mediavault stats`")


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
            return (f"🗄️ vaulted [{entry['id']}] "
                    f"{entry['kind']}.\n" + _line(entry) + "\n"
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
        if verb == "sweep":
            n = s.sweep()
            return (f"swept {n} expired entr"
                    + ("y" if n == 1 else "ies")
                    + " into tombstones.")
        if verb == "stats":
            st = s.stats()
            kinds = ", ".join(f"{k} {v}" for k, v in
                              sorted(st["by_kind"].items())) \
                or "nothing yet"
            return (f"🗄️ MediaVault: {st['live']} live "
                    f"({kinds}), {st['bytes']} bytes, "
                    f"{st['pending_consent']} waiting on consent, "
                    f"{st['tombstones']} tombstone(s) kept honest.")
        return _usage()
    except VaultRefused as exc:
        return f"🗄️ vault refused: {exc}."
    except Exception as exc:  # noqa: BLE001 — surface never raises
        return f"🗄️ MediaVault hit a wall: {exc}"
