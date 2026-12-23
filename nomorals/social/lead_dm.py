"""Comment-to-DM lead send (business-operator Devon).

The census (§2) found the lead loop was trigger + ledger, not
trigger → message: ``leads.handle_comment`` accepted a ``dm_sender``
but nothing in the repo ever wired one in, and ``mark_dmed`` was
bookkeeping for a send that never happened. This module is the
wiring:

* :func:`gateway_dm_sender` — adapts a real send function (the
  ``social_send`` brain tool's gateway: ``send_fn(chat_key, text)``)
  into the ``dm_sender(platform, contact, body) -> bool`` shape
  ``handle_comment`` takes. WhatsApp and Telegram contacts map to
  gateway chat keys; Instagram / Facebook / TikTok have no gateway
  DM path in-repo, and the sender says so per platform instead of
  pretending.
* :class:`LeadDMQueue` — the owner-review queue. Under the default
  SAFE autonomy, a trigger-matched DM is *queued*, not sent: the
  owner approves (or rejects) it, and only the approval calls the
  sender and marks the lead DM'd. Caps are enforced here too.
* :func:`process_comment` — the wired entry point: trigger match →
  authority check → send now (trusted accounts with a sender) or
  queue for owner review (everything else), with the per-trigger
  per-day cap (``None`` = unlimited, the standing rule) applied
  before either path.

The queue is durable SQLite (``<home>/data/lead_dm_queue.db`` by
default, ``:memory:`` in tests) with its own table — it never writes
into the leads ledger except through ``LeadStore.mark_dmed`` /
``set_lead_status`` on a real send, so "DM'd" in the CRM always
means a message actually went out.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..commerce.shop_profile import AuthorityPolicy, ShopProfile
from .leads import CommentEvent, LeadStore, handle_comment

__all__ = [
    "LeadDMQueue",
    "default_lead_dm_path",
    "gateway_dm_sender",
    "get_lead_dm_queue",
    "process_comment",
    "control_lead_dm",
]

#: Platforms with a gateway DM path (``social_send`` chat keys).
_GATEWAY_DM_PLATFORMS = ("whatsapp", "telegram")


def default_lead_dm_path(home: Path | str | None = None) -> Path:
    if home is not None:
        return Path(home) / "data" / "lead_dm_queue.db"
    # NM_HOME seam (slice-165 precedent): the old Path.home()
    # default froze ~/data regardless of NM_HOME and died under
    # an isolated HOME whose data/ dir nobody had created.
    from ..core.paths import nm_path

    return nm_path("data", "lead_dm_queue.db")


_DM_QUEUE_DDL = """
CREATE TABLE IF NOT EXISTS lead_dm_queue (
    id TEXT PRIMARY KEY,
    lead_id TEXT NOT NULL DEFAULT '',
    trigger_id TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT '',
    post_id TEXT NOT NULL DEFAULT '',
    commenter TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    public_reply TEXT NOT NULL DEFAULT '',
    qualifier TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL DEFAULT 0,
    decided_at REAL NOT NULL DEFAULT 0,
    sent_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_lead_dm_queue_status
    ON lead_dm_queue(status, created_at);
CREATE INDEX IF NOT EXISTS idx_lead_dm_queue_trigger
    ON lead_dm_queue(trigger_id, status);
"""


class LeadDMQueue:
    """Durable owner-review queue for trigger-matched DMs."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._path = str(db_path)
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True,
                                           exist_ok=True)
        self._db = sqlite3.connect(self._path)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_DM_QUEUE_DDL)
        self._db.commit()

    # ── enqueue ────────────────────────────────────────────────

    def enqueue(self, *, lead_id: str = "", trigger_id: str = "",
                platform: str = "", post_id: str = "",
                commenter: str = "", contact: str = "", body: str = "",
                public_reply: str = "", qualifier: str = "",
                reason: str = "owner review") -> dict[str, Any]:
        """Queue one DM for owner review. Returns the queued row."""
        row_id = "dmq_" + uuid.uuid4().hex[:10]
        self._db.execute(
            "INSERT INTO lead_dm_queue (id, lead_id, trigger_id,"
            " platform, post_id, commenter, contact, body,"
            " public_reply, qualifier, reason, status, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row_id, lead_id, trigger_id, platform, post_id,
             commenter, contact, body, public_reply, qualifier,
             reason, "pending", time.time()))
        self._db.commit()
        return self.get(row_id) or {"id": row_id, "status": "pending"}

    def get(self, row_id: str) -> dict[str, Any] | None:
        row = self._db.execute(
            "SELECT * FROM lead_dm_queue WHERE id = ?",
            (row_id,)).fetchone()
        return dict(row) if row else None

    def pending(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT * FROM lead_dm_queue WHERE status = 'pending'"
            " ORDER BY created_at ASC LIMIT ?",
            (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def sent_today(self, trigger_id: str, *,
                   now: float | None = None) -> int:
        """DMs actually sent today for one trigger (cap accounting)."""
        moment = now if now is not None else time.time()
        day_start = moment - (moment % 86400)
        row = self._db.execute(
            "SELECT COUNT(*) AS n FROM lead_dm_queue"
            " WHERE trigger_id = ? AND status = 'sent'"
            " AND sent_at >= ?",
            (trigger_id, day_start)).fetchone()
        return int(row["n"]) if row else 0

    # ── decide ─────────────────────────────────────────────────

    def approve(self, row_id: str, sender: Any, *,
                store: LeadStore | None = None) -> dict[str, Any]:
        """Owner approved a queued DM: send it for real, then mark
        the lead DM'd. A failed send leaves the row pending with
        the error recorded — it is retried, never marked sent."""
        row = self.get(row_id)
        if row is None:
            return {"ok": False, "error": "no such queued DM"}
        if row["status"] != "pending":
            return {"ok": False,
                    "error": f"that DM is already {row['status']}"}
        if sender is None:
            return {"ok": False,
                    "error": "no DM sender attached — nothing sent"}
        try:
            sent = bool(sender(str(row["platform"]),
                              str(row["contact"]), str(row["body"])))
        except Exception as exc:  # noqa: BLE001 - a failed send is data
            self._db.execute(
                "UPDATE lead_dm_queue SET reason = ? WHERE id = ?",
                (f"send failed: {exc}", row_id))
            self._db.commit()
            return {"ok": False, "error": f"send failed: {exc}"}
        if not sent:
            self._db.execute(
                "UPDATE lead_dm_queue SET reason = ? WHERE id = ?",
                ("sender reported not sent", row_id))
            self._db.commit()
            return {"ok": False,
                    "error": "sender reported not sent — still queued"}
        now = time.time()
        self._db.execute(
            "UPDATE lead_dm_queue SET status = 'sent', sent_at = ?,"
            " decided_at = ? WHERE id = ?",
            (now, now, row_id))
        self._db.commit()
        if store is not None:
            store.mark_dmed(str(row["platform"]), str(row["post_id"]),
                            str(row["commenter"]), str(row["trigger_id"]))
            if row.get("lead_id"):
                store.set_lead_status(str(row["lead_id"]), "dmed")
        return {"ok": True, "sent": True, "id": row_id}

    def reject(self, row_id: str, reason: str = "") -> dict[str, Any]:
        """Owner rejected a queued DM: it never goes out."""
        row = self.get(row_id)
        if row is None:
            return {"ok": False, "error": "no such queued DM"}
        if row["status"] != "pending":
            return {"ok": False,
                    "error": f"that DM is already {row['status']}"}
        self._db.execute(
            "UPDATE lead_dm_queue SET status = 'rejected',"
            " decided_at = ?, reason = ? WHERE id = ?",
            (time.time(), reason or "rejected by owner", row_id))
        self._db.commit()
        return {"ok": True, "rejected": True, "id": row_id}

    def stats(self) -> dict[str, Any]:
        rows = self._db.execute(
            "SELECT status, COUNT(*) AS n FROM lead_dm_queue"
            " GROUP BY status").fetchall()
        out = {"pending": 0, "sent": 0, "rejected": 0}
        for r in rows:
            out[str(r["status"])] = int(r["n"])
        return out


_QUEUE_CACHE: dict[str, LeadDMQueue] = {}


def get_lead_dm_queue(db_path: str | Path | None = None, *,
                      home: Path | str | None = None) -> LeadDMQueue:
    """Process-cached queue for one path."""
    p = Path(db_path) if db_path is not None \
        else default_lead_dm_path(home)
    key = str(p)
    queue = _QUEUE_CACHE.get(key)
    if queue is None:
        queue = LeadDMQueue(p)
        _QUEUE_CACHE[key] = queue
    return queue


# ── the sender ───────────────────────────────────────────────────

def gateway_dm_sender(
        send_fn: Callable[[str, str], Any]) -> Callable[[str, str, str], bool]:
    """Adapt a gateway send into a leads ``dm_sender``.

    ``send_fn(chat_key, text)`` is the ``social_send`` shape: it
    returns a dict with ``ok`` (or a bool). Chat keys are
    ``whatsapp:<phone>`` / ``telegram:<chat id>``. Platforms with
    no gateway DM path raise a plain ``RuntimeError`` naming the
    platform — ``handle_comment`` records the failure, it never
    silently counts as sent.
    """
    def sender(platform: str, contact: str, body: str) -> bool:
        platform = (platform or "").strip().lower()
        if platform not in _GATEWAY_DM_PLATFORMS:
            raise RuntimeError(
                f"no gateway DM path for {platform} — attach a "
                f"platform DM sender for {platform} or queue the DM "
                "for the owner to send by hand")
        result = send_fn(f"{platform}:{contact}", body)
        if isinstance(result, dict):
            return bool(result.get("ok"))
        return bool(result)

    return sender


# ── the wired entry point ────────────────────────────────────────

def process_comment(store: LeadStore, ev: CommentEvent, *,
                    queue: LeadDMQueue | None = None,
                    sender: Callable[[str, str, str], bool] | None = None,
                    profile: ShopProfile | None = None,
                    authority: AuthorityPolicy | None = None,
                    account_id: str = "",
                    dm_cap_per_day: int | None = None,
                    llm_fn: Any = None) -> list[dict[str, Any]]:
    """A comment arrived → trigger match → DM or owner review.

    The authority decides the path, per account (default SAFE):

    * ``dm`` allowed AND a sender is attached → the DM is sent now
      through ``handle_comment`` with that sender (the cap still
      applies: a capped trigger queues instead of sending).
    * anything else → the DM is queued on ``queue`` (or, when no
      queue is supplied, reported as ``queued`` with no send) for
      owner review; the lead is captured and the public reply /
      qualifier ride back exactly as in the auto path.

    Returns ``handle_comment``'s per-trigger results, with
    ``queued`` / ``queue_id`` added for queued DMs and the queue's
    reason in ``reason``. Never raises.
    """
    profile = profile or ShopProfile()
    authority = authority or profile.authority
    cap = dm_cap_per_day if dm_cap_per_day is not None \
        else authority.max_dm_per_day
    decision = authority.decide("dm", account_id=account_id)
    queue = queue or LeadDMQueue()
    queued: dict[str, dict[str, Any]] = {}

    def _queue_dm(payload: dict[str, Any]) -> dict[str, Any]:
        row = queue.enqueue(
            lead_id=str(payload.get("lead_id") or ""),
            trigger_id=str(payload.get("trigger_id") or ""),
            platform=str(payload.get("platform") or ""),
            post_id=str(payload.get("post_id") or ""),
            commenter=str(payload.get("commenter") or ""),
            contact=str(payload.get("contact") or ""),
            body=str(payload.get("body") or ""),
            public_reply=str(payload.get("public_reply") or ""),
            qualifier=str(payload.get("qualifier") or ""),
            reason=str(payload.get("reason") or "owner review"))
        queued[str(payload.get("trigger_id") or "")] = {
            "queue_id": row["id"], "reason": row["reason"]}
        return {"queue_id": row["id"], "reason": row["reason"]}

    auto = bool(decision.allowed and sender is not None)
    results = handle_comment(
        store, ev,
        dm_sender=sender if auto else None,
        llm_fn=llm_fn,
        dm_cap_per_day=cap,
        queue_dm=None if auto else _queue_dm,
        dry_run=False)
    for result in results:
        tid = str(result.get("trigger_id") or "")
        if tid in queued:
            result["queued"] = True
            result["queue_id"] = queued[tid]["queue_id"]
            result["reason"] = queued[tid]["reason"]
    return results


# ── chat ─────────────────────────────────────────────────────────

def control_lead_dm(tail: str, *, queue: LeadDMQueue | None = None,
                    store: LeadStore | None = None,
                    sender: Any = None, **kwargs: Any) -> str:
    """/leads dmqueue — the owner-review queue verbs.

    ``/leads dmqueue`` lists pending DMs; ``/leads dmapprove <id>``
    sends one (real send, then marks the lead DM'd);
    ``/leads dmreject <id>`` drops one. Never raises.
    """
    try:
        queue = queue or get_lead_dm_queue(
            kwargs.get("queue_path"), home=kwargs.get("home"))
        rest = (tail or "").strip()
        low = rest.lower()
        if low in ("", "list", "dmqueue"):
            pending = queue.pending()
            stats = queue.stats()
            if not pending:
                return (f"no DMs waiting for review "
                        f"(sent {stats['sent']} · "
                        f"rejected {stats['rejected']}).")
            lines = [f"📬 DMs waiting for owner review "
                     f"({len(pending)}):"]
            for row in pending:
                lines.append(
                    f"  • {row['id']} [{row['platform']}] "
                    f"{row['commenter']} ({row['contact']}) — "
                    f"{row['reason']}")
                lines.append(f"    “{row['body'][:120]}”")
            lines.append("approve: /leads dmapprove <id> · reject: "
                         "/leads dmreject <id>")
            return "\n".join(lines)
        if low.startswith("dmapprove "):
            row_id = rest[10:].strip().split()[0]
            sender = sender or kwargs.get("dm_sender")
            result = queue.approve(row_id, sender, store=store)
            if result.get("ok"):
                return f"DM {row_id} sent ✅ — lead marked DM'd."
            return f"couldn't send that DM: {result.get('error')}"
        if low.startswith("dmreject "):
            row_id = rest[9:].strip().split()[0]
            result = queue.reject(row_id)
            if result.get("ok"):
                return f"DM {row_id} rejected — it will not go out."
            return f"couldn't reject that DM: {result.get('error')}"
        return ("usage: /leads dmqueue | /leads dmapprove <id> | "
                "/leads dmreject <id>")
    except Exception as exc:  # noqa: BLE001 - chat never raises
        return f"lead-DM queue hiccup — try again ({exc})"
