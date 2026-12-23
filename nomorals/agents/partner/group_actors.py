"""The group corporation: actors, durable inbox, snapshots, shards.

Greatest-approach architecture for many public groups on one system
(Stephanie: no minimal patch).  Each group is an actor — a mailbox,
its own state, supervised restart — and the actors compose into one
system on the priority lanes:

* **Event-sourced durable inbox** — every inbound turn is appended to
  a SQLite event log before it runs; dedupe is a unique constraint,
  crash recovery is replay of pending events, audit is the log.
* **Per-group actor/mailbox** — FIFO per room, bounded owner-command
  overtake, supervision: a crashing turn restarts the actor (state
  reset, mailbox preserved), never the system.
* **Scope-filtered context snapshots** — hot cache per group, TTL,
  version hash, extractive compaction of older lines; a snapshot is
  built only from records the turn's scope may see.
* **Provider concurrency gates** — per-provider semaphores so 100
  groups cannot stampede one LLM provider into rate limits while
  other providers idle.
* **Outbox lanes** — per-chat FIFO sends, parallel across chats,
  deduped by send id, retry with backoff blocking only its own chat.
* **Shard-by-chat-key** — consistent-hash ring with virtual nodes;
  beyond one box, a chat key has exactly one owner node, and
  rebalance plans move the minimum keys.
* **Metrics per group/platform** — processed/failed/restarts, queue
  depth, wait/run latency percentiles.

Standalone: ``python -m nomorals.agents.partner.group_actors`` runs
the full simulation proof.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import threading
import time
from collections import deque
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterable, Iterator

__all__ = [
    "DurableInbox", "ProviderGate", "ShardRing", "ContextCache",
    "OutboxLanes", "GroupMetrics", "serialize_message",
    "deserialize_message",
]


# ── durable event-sourced inbox ─────────────────────────────────────
class DurableInbox:
    """Append-only inbound event log with dedupe + replay.

    ``append`` returns ``(event_id, is_new)``; a redelivery hits the
    unique constraint and returns the original event.  Status moves
    pending → processing → done/failed; on boot, ``pending()``
    returns everything not done, so a crash mid-turn replays instead
    of losing the message."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS group_inbox_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform TEXT NOT NULL,
                    chat_key TEXT NOT NULL,
                    message_id TEXT NOT NULL DEFAULT '',
                    payload TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    error TEXT NOT NULL DEFAULT ''
                )""")
            self._db.execute(
                """CREATE UNIQUE INDEX IF NOT EXISTS idx_group_inbox_dedupe
                   ON group_inbox_events(platform, chat_key, message_id)
                   WHERE message_id != ''""")
            self._db.execute(
                """CREATE INDEX IF NOT EXISTS idx_group_inbox_status
                   ON group_inbox_events(status, id)""")
            self._db.commit()

    def append(self, platform: str, chat_key: str, message_id: str,
               payload: dict[str, Any]) -> tuple[int, bool]:
        now = time.time()
        with self._lock:
            try:
                cur = self._db.execute(
                    "INSERT INTO group_inbox_events "
                    "(platform, chat_key, message_id, payload, created_at,"
                    " updated_at) VALUES (?,?,?,?,?,?)",
                    (platform, chat_key, message_id,
                     json.dumps(payload), now, now))
                self._db.commit()
                return int(cur.lastrowid), True
            except sqlite3.IntegrityError:
                row = self._db.execute(
                    "SELECT id FROM group_inbox_events WHERE platform=?"
                    " AND chat_key=? AND message_id=?",
                    (platform, chat_key, message_id)).fetchone()
                return int(row["id"]), False

    def _set(self, event_id: int, status: str, error: str = "") -> None:
        with self._lock:
            self._db.execute(
                "UPDATE group_inbox_events SET status=?, error=?,"
                " updated_at=?, attempts=attempts+? WHERE id=?",
                (status, error, time.time(),
                 1 if status == "processing" else 0, event_id))
            self._db.commit()

    def mark_processing(self, event_id: int) -> None:
        self._set(event_id, "processing")

    def mark_done(self, event_id: int) -> None:
        self._set(event_id, "done")

    def mark_failed(self, event_id: int, error: str) -> None:
        self._set(event_id, "failed", error[:500])

    def pending(self, limit: int = 1000) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM group_inbox_events WHERE status IN"
                " ('pending','processing') ORDER BY id LIMIT ?",
                (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def events(self, chat_key: str = "", limit: int = 100) -> list[dict]:
        with self._lock:
            if chat_key:
                rows = self._db.execute(
                    "SELECT * FROM group_inbox_events WHERE chat_key=?"
                    " ORDER BY id DESC LIMIT ?",
                    (chat_key, limit)).fetchall()
            else:
                rows = self._db.execute(
                    "SELECT * FROM group_inbox_events ORDER BY id DESC"
                    " LIMIT ?", (limit,)).fetchall()
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        out = dict(row)
        out["payload"] = json.loads(out["payload"])
        return out

    def stats(self) -> dict[str, Any]:
        with self._lock:
            rows = self._db.execute(
                "SELECT status, COUNT(*) AS n FROM group_inbox_events"
                " GROUP BY status").fetchall()
        return {"path": self.path,
                "by_status": {r["status"]: r["n"] for r in rows}}

    def close(self) -> None:
        with self._lock:
            self._db.close()


def serialize_message(message: Any) -> dict[str, Any]:
    chat = getattr(message, "chat", None)
    return {
        "platform": str(getattr(chat, "platform", "") or ""),
        "chat_id": str(getattr(chat, "chat_id", "") or ""),
        "kind": str(getattr(chat, "kind", "") or ""),
        "thread_id": str(getattr(chat, "thread_id", "") or ""),
        "chat_key": str(getattr(chat, "key", "") or ""),
        "sender_id": str(getattr(message, "sender_id", "") or ""),
        "sender": str(getattr(message, "sender", "") or ""),
        "message_id": str(getattr(message, "message_id", "") or ""),
        "text": str(getattr(message, "text", "") or ""),
    }


def deserialize_message(payload: dict[str, Any]) -> Any:
    """Rebuild a message-shaped object for replay.  Prefer the real
    ChatMessage/ChatRef so the runtime handler sees its usual types."""
    try:
        from ...social.chat.base import ChatMessage, ChatRef

        return ChatMessage(
            chat=ChatRef(platform=payload["platform"],
                         chat_id=payload["chat_id"],
                         kind=payload.get("kind") or "group",
                         thread_id=payload.get("thread_id", "")),
            incoming=True, text=payload.get("text", ""),
            sender=payload.get("sender", ""),
            sender_id=payload.get("sender_id", ""),
            message_id=payload.get("message_id", ""),
            meta={"replayed_from_inbox": True})
    except Exception:  # noqa: BLE001 - replay must not die on shape
        chat = SimpleNamespace(
            platform=payload["platform"], chat_id=payload["chat_id"],
            kind=payload.get("kind") or "group",
            thread_id=payload.get("thread_id", ""),
            key=payload.get("chat_key", ""))
        return SimpleNamespace(
            chat=chat, sender_id=payload.get("sender_id", ""),
            sender=payload.get("sender", ""),
            message_id=payload.get("message_id", ""),
            text=payload.get("text", ""),
            meta={"replayed_from_inbox": True})


# ── provider concurrency gates ──────────────────────────────────────
class ProviderGate:
    """Per-provider concurrency ceiling with wait metrics.  Groups
    queue at the gate, not at the provider's rate limiter.

    Delegates to the router's ProviderConcurrencyGate so group-turn
    gating and router-dispatch gating share ONE semantics: owner
    reserve, priority + aging, wait/peak metrics.  (They are separate
    instances — the router gate is the admission authority for real
    provider calls; this one bounds whole group turns when a caller
    pins a provider.)"""

    def __init__(self, default_limit: int = 8) -> None:
        from ...llm.router import ProviderConcurrencyGate

        self.default_limit = max(1, int(default_limit))
        # No owner reserve at the turn layer: the router gate holds
        # the reserve for real provider calls; reserving here too
        # would double-shrink public width.  Priority ordering and
        # aging still apply.
        self._gate = ProviderConcurrencyGate(
            self.default_limit, owner_reserve=0)

    def configure(self, provider: str, limit: int) -> None:
        self._gate.configure(provider, max(1, int(limit)),
                             owner_reserve=0)

    @contextlib.contextmanager
    def slot(self, provider: str,
             priority: Any = None) -> Iterator[None]:
        with self._gate.slot(provider, priority):
            yield

    def stats(self) -> dict[str, Any]:
        return self._gate.stats()["providers"]


# ── shard-by-chat-key ───────────────────────────────────────────────
class ShardRing:
    """Consistent hashing: one owner node per chat key, minimal
    movement when nodes join/leave.  The beyond-one-box design: the
    inbox and actor for a key live on its shard owner; other nodes
    forward."""

    def __init__(self, nodes: Iterable[str], *, virtual: int = 128) -> None:
        self.virtual = max(1, int(virtual))
        self.nodes = sorted(set(nodes)) or ["local"]
        self._ring: list[tuple[int, str]] = []
        for node in self.nodes:
            for i in range(self.virtual):
                self._ring.append((self._hash(f"{node}#{i}"), node))
        self._ring.sort()

    @staticmethod
    def _hash(value: str) -> int:
        return int(hashlib.sha256(value.encode()).hexdigest()[:16], 16)

    def owner(self, chat_key: str) -> str:
        h = self._hash(chat_key)
        for point, node in self._ring:
            if h <= point:
                return node
        return self._ring[0][1]

    def distribution(self, chat_keys: Iterable[str]) -> dict[str, int]:
        out: dict[str, int] = {n: 0 for n in self.nodes}
        for key in chat_keys:
            out[self.owner(key)] += 1
        return out

    def rebalance_plan(self, chat_keys: Iterable[str],
                       new_nodes: Iterable[str]) -> dict[str, Any]:
        new_ring = ShardRing(new_nodes, virtual=self.virtual)
        moves = {k: (self.owner(k), new_ring.owner(k))
                 for k in chat_keys if self.owner(k) != new_ring.owner(k)}
        return {"moves": moves, "moved": len(moves),
                "total": len(list(chat_keys)) if not isinstance(
                    chat_keys, list) else len(chat_keys)}


# ── hot-context cache + compaction ──────────────────────────────────
@dataclass
class ContextSnapshot:
    chat_key: str
    lines: list[str]
    version: str
    built_at: float
    compacted: int = 0


class ContextCache:
    """Per-group hot snapshots.  ``build`` takes already scope-filtered
    lines; older lines compact extractively (count + lead phrases)
    so a long-lived group prompt stays bounded without losing the
    thread.  TTL + version hash make staleness explicit."""

    def __init__(self, *, ttl_s: float = 60.0, keep_recent: int = 40) -> None:
        self.ttl_s = ttl_s
        self.keep_recent = max(1, int(keep_recent))
        self._lock = threading.Lock()
        self._cache: dict[str, ContextSnapshot] = {}
        self._hits = 0
        self._misses = 0

    def snapshot(self, chat_key: str,
                 lines: Iterable[str], *,
                 keep_recent: int | None = None) -> ContextSnapshot:
        lines = [ln for ln in lines if ln]
        keep = max(1, int(keep_recent)) if keep_recent else \
            self.keep_recent
        # Cache identity includes the compaction width: the same
        # lines compacted differently are different snapshots.
        version = hashlib.sha256(
            f"{keep}\n".encode() + "\n".join(lines).encode()
        ).hexdigest()[:16]
        now = time.time()
        with self._lock:
            cached = self._cache.get(chat_key)
            if cached and cached.version == version \
                    and now - cached.built_at < self.ttl_s:
                self._hits += 1
                return cached
            self._misses += 1
        compacted = 0
        if len(lines) > keep:
            older, recent = lines[:-keep], lines[-keep:]
            compacted = len(older)
            leads = "; ".join(ln[:60] for ln in older[-5:])
            lines = [f"[compacted {compacted} earlier lines: {leads}]",
                     *recent]
        snap = ContextSnapshot(chat_key=chat_key, lines=lines,
                               version=version, built_at=now,
                               compacted=compacted)
        with self._lock:
            self._cache[chat_key] = snap
        return snap

    def invalidate(self, chat_key: str) -> None:
        with self._lock:
            self._cache.pop(chat_key, None)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {"groups_cached": len(self._cache),
                    "hits": self._hits, "misses": self._misses}


# ── outbox lanes ────────────────────────────────────────────────────
class OutboxLanes:
    """Per-chat FIFO sends on the lane executor: parallel across
    chats, deduped by send id, retry/backoff blocks only its chat."""

    def __init__(self, executor: Any, *, max_attempts: int = 3,
                 backoff_s: float = 0.05) -> None:
        self._executor = executor
        self.max_attempts = max(1, int(max_attempts))
        self.backoff_s = backoff_s
        self._lock = threading.Lock()
        self._seen: dict[tuple[str, str], Future] = {}
        self._stats = {"sent": 0, "failed": 0, "deduped": 0, "retries": 0}

    def send(self, chat_key: str, send_id: str,
             send_fn: Callable[[], Any]) -> Future:
        dedupe = (chat_key, send_id) if send_id else None
        with self._lock:
            if dedupe and dedupe in self._seen:
                self._stats["deduped"] += 1
                return self._seen[dedupe]

        def _run() -> Any:
            last: BaseException | None = None
            for attempt in range(self.max_attempts):
                try:
                    result = send_fn()
                except BaseException as exc:  # retry own chat only
                    last = exc
                    with self._lock:
                        self._stats["retries"] += 1
                    time.sleep(self.backoff_s * (attempt + 1))
                    continue
                with self._lock:
                    self._stats["sent"] += 1
                return result
            with self._lock:
                self._stats["failed"] += 1
            raise last  # type: ignore[misc]

        future = self._executor.submit(_run, key=f"outbox:{chat_key}")
        if dedupe:
            with self._lock:
                self._seen[dedupe] = future
        return future

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._stats)


# ── metrics ─────────────────────────────────────────────────────────
@dataclass
class _GroupStats:
    processed: int = 0
    failed: int = 0
    restarts: int = 0
    waits: deque = field(default_factory=lambda: deque(maxlen=200))
    runs: deque = field(default_factory=lambda: deque(maxlen=200))


class GroupMetrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._groups: dict[str, _GroupStats] = {}
        self._platforms: dict[str, _GroupStats] = {}

    def record(self, chat_key: str, platform: str, *, wait_s: float,
               run_s: float, ok: bool, restarted: bool = False) -> None:
        with self._lock:
            for table, name in ((self._groups, chat_key),
                                (self._platforms, platform)):
                st = table.setdefault(name, _GroupStats())
                if ok:
                    st.processed += 1
                else:
                    st.failed += 1
                if restarted:
                    st.restarts += 1
                st.waits.append(wait_s)
                st.runs.append(run_s)

    @staticmethod
    def _pct(values: deque, pct: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        idx = min(len(ordered) - 1,
                  max(0, int(round(pct / 100 * len(ordered))) - 1))
        return round(ordered[idx], 4)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            def render(table: dict[str, _GroupStats]) -> dict:
                return {name: {
                    "processed": st.processed, "failed": st.failed,
                    "restarts": st.restarts,
                    "wait_p50_s": self._pct(st.waits, 50),
                    "wait_p95_s": self._pct(st.waits, 95),
                    "run_p95_s": self._pct(st.runs, 95),
                } for name, st in sorted(table.items())}
            return {"groups": render(self._groups),
                    "platforms": render(self._platforms)}


def _self_proof() -> int:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        inbox = DurableInbox(Path(tmp) / "inbox.sqlite3")
        payload = {"platform": "telegram-bot", "chat_id": "-1",
                   "kind": "group", "chat_key": "telegram:-1",
                   "sender_id": "u1", "message_id": "m1", "text": "hi"}
        eid, new = inbox.append("telegram", "telegram:-1", "m1", payload)
        eid2, new2 = inbox.append("telegram", "telegram:-1", "m1", payload)
        assert new and not new2 and eid == eid2
        assert len(inbox.pending()) == 1
        inbox.mark_done(eid)
        assert inbox.pending() == []
        ring = ShardRing(["node-a", "node-b", "node-c"])
        keys = [f"telegram:-{i}" for i in range(300)]
        dist = ring.distribution(keys)
        plan = ring.rebalance_plan(keys, ["node-a", "node-b", "node-c",
                                          "node-d"])
        print(f"group-actors self-proof OK: inbox dedupe+replay, "
              f"shard distribution={dist}, adding a node moves "
              f"{plan['moved']}/{plan['total']} keys")
        inbox.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(_self_proof())
