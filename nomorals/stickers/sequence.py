"""Reaction sequence engine: capped, exactly-once, resumable.

A sequence reacts to one target message N times, cycling through a
selection of stickers/emojis.  Guarantees:

- **Caps on both paths**: the engine enforces ``config.max_sequence``
  (default 30, owner-configurable) no matter who calls it; the command
  parser pre-checks with the same config.  Reject by default, or clamp
  with an explicit flag + audit entry -- never silent.
- **Exactly-once, resumable**: a durable sqlite ledger in the
  NM_HOME-style dir records the plan and every step before sending.
  Completed steps are never resent after a restart; the one ambiguous
  step (crash between send and commit) is resent under the *same*
  idempotency key, so a deduping transport makes the effect
  exactly-once.  Re-submitting with the same caller idempotency key
  returns the existing sequence instead of creating a duplicate.
- **Cancel** between steps and during backoff/rate-limit sleeps.
- **Per-target lock**: one running sequence per target message;
  different targets proceed in parallel.
- **Rate-limit + backoff** on an injectable clock (tests never sleep).
- **Audit log** for every transition.
"""
from __future__ import annotations

import json
import random
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence

from .identity import Target
from .models import (CapExceededError, NotFoundError, StickerConfig,
                     StickerError, TargetBusyError, TransportError,
                     default_home, new_id)
from .store import AuditLog

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sequences (
    id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    target_lock_key TEXT NOT NULL,
    target_json TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    total INTEGER NOT NULL,
    capped INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    actor TEXT,
    scope TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sequence_steps (
    sequence_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    item_json TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    receipt_json TEXT,
    PRIMARY KEY (sequence_id, idx)
);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL, event TEXT NOT NULL, scope TEXT, actor TEXT,
    detail_json TEXT NOT NULL
);
"""


class Clock(Protocol):
    def now(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


class ManualClock:
    """Injectable test clock: sleep() just advances time and records."""

    def __init__(self, start: float = 0.0) -> None:
        self.t = start
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            self.sleeps.append(seconds)
            self.t += seconds


def cycling_plan(selection: Sequence[Any], count: int, *,
                 start_offset: int = 0, shuffle_seed: int | None = None
                 ) -> list[Any]:
    """Round-robin selection for ``count`` steps.  With a seed, cycles
    are shuffled bags (each item once per bag, deterministic)."""
    if isinstance(selection, (str, bytes)) or not selection:
        raise StickerError("sequence selection is empty")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise StickerError("sequence count must be >= 1")
    if isinstance(start_offset, bool) \
            or not isinstance(start_offset, int):
        raise StickerError("start_offset must be an integer")
    if shuffle_seed is not None and (isinstance(shuffle_seed, bool)
            or not isinstance(shuffle_seed, int)):
        raise StickerError("shuffle_seed must be an integer")
    items = list(selection)
    if shuffle_seed is None:
        offset = start_offset % len(items)
        return [items[(offset + i) % len(items)] for i in range(count)]
    rng = random.Random(shuffle_seed)
    plan: list[Any] = []
    while len(plan) < count:
        bag = items[:]
        rng.shuffle(bag)
        plan.extend(bag)
    return plan[:count]


@dataclass
class SequenceResult:
    sequence_id: str
    status: str  # completed|cancelled|failed|running|pending
    total: int
    sent: int
    capped: bool = False
    requested: int = 0
    error: str | None = None
    receipts: list[dict[str, Any]] = field(default_factory=list)


# A step sender performs one send for one plan item and returns a
# receipt.  The service layer builds it from transport+payload+store.
StepSender = Callable[[Target, Any, str], dict[str, Any]]


class SequenceEngine:
    def __init__(self, home: Path | str | None = None,
                 config: StickerConfig | None = None,
                 clock: Clock | None = None,
                 audit: AuditLog | None = None,
                 rng: random.Random | None = None) -> None:
        self.home = Path(home) if home is not None else default_home()
        self.root = self.home / "stickers"
        self.root.mkdir(parents=True, exist_ok=True)
        self.config = config or StickerConfig()
        self.clock = clock or SystemClock()
        self._rng = rng or random.Random()
        self._lock = threading.RLock()
        self._target_locks: dict[str, threading.Lock] = {}
        self._conn = sqlite3.connect(str(self.root / "sequences.db"),
                                     check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        self.audit = audit or AuditLog(self._conn, self._lock)
        self._last_send_at: float | None = None

    # -- planning -----------------------------------------------------
    def check_cap(self, count: int) -> tuple[int, bool]:
        """(effective_count, capped).  Raises in reject mode.  Called by
        the engine on every path and by the command parser up front."""
        if isinstance(count, bool) or not isinstance(count, int) \
                or count < 1:
            raise StickerError("sequence count must be >= 1")
        if count <= self.config.max_sequence:
            return count, False
        if self.config.on_cap_exceed == "clamp":
            return self.config.max_sequence, True
        raise CapExceededError(count, self.config.max_sequence)

    def create(self, target: Target, selection: Sequence[Any], count: int, *,
               actor: str | None = None, scope: str | None = None,
               idempotency_key: str | None = None,
               shuffle_seed: int | None = None) -> SequenceResult:
        """Persist plan + steps durably before any send happens."""
        if isinstance(selection, (str, bytes)) or not selection:
            raise StickerError("sequence selection is empty")
        if idempotency_key is not None and (
                not isinstance(idempotency_key, str)
                or not idempotency_key.strip()
                or len(idempotency_key) > 128):
            raise StickerError("idempotency_key is not valid")
        effective, capped = self.check_cap(count)
        plan = cycling_plan(selection, effective, shuffle_seed=shuffle_seed)
        with self._lock:
            if idempotency_key:
                row = self._conn.execute(
                    "SELECT id FROM sequences WHERE idempotency_key=?",
                    (idempotency_key,)).fetchone()
                if row:
                    return self.result(row[0])  # dedupe: same sequence
            seq_id = new_id("seq")
            now = time.time()
            target_json = json.dumps({
                "surface": target.surface.value,
                "remote_jid": target.remote_jid,
                "message_id": target.message_id,
                "participant": target.participant,
                "from_me": target.from_me,
                "channel_code": target.channel_code,
                "lock_key": target.lock_key})
            self._conn.execute(
                "INSERT INTO sequences VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (seq_id, idempotency_key, target.lock_key, target_json,
                 json.dumps(plan, default=str), effective, int(capped),
                 "pending", actor, scope, now, now))
            self._conn.executemany(
                "INSERT INTO sequence_steps(sequence_id, idx, item_json,"
                " idempotency_key) VALUES (?,?,?,?)",
                [(seq_id, i, json.dumps(item, default=str),
                  f"{seq_id}:{i}") for i, item in enumerate(plan)])
            self._conn.commit()
        self.audit.record("sequence_created", scope=scope, actor=actor,
                          sequence_id=seq_id, target=target.lock_key,
                          total=effective, requested=count, capped=capped)
        if capped:
            self.audit.record("sequence_capped", scope=scope, actor=actor,
                              sequence_id=seq_id, requested=count,
                              cap=self.config.max_sequence)
        return SequenceResult(seq_id, "pending", effective, 0,
                              capped=capped, requested=count)

    # -- status / cancel ----------------------------------------------
    def _row(self, seq_id: str) -> tuple:
        row = self._conn.execute(
            "SELECT id,status,total,capped FROM sequences WHERE id=?",
            (seq_id,)).fetchone()
        if row is None:
            raise NotFoundError("sequence not found")
        return row

    def result(self, seq_id: str) -> SequenceResult:
        with self._lock:
            _id, status, total, capped = self._row(seq_id)
            rows = self._conn.execute(
                "SELECT status, receipt_json FROM sequence_steps"
                " WHERE sequence_id=? ORDER BY idx", (seq_id,)).fetchall()
        sent = sum(1 for s, _ in rows if s == "sent")
        receipts = [json.loads(r) for s, r in rows if s == "sent" and r]
        return SequenceResult(seq_id, status, total, sent,
                              capped=bool(capped), requested=total,
                              receipts=receipts)

    def cancel(self, seq_id: str, *, actor: str | None = None) -> SequenceResult:
        with self._lock:
            _id, status, _total, _capped = self._row(seq_id)
            if status in ("completed", "cancelled", "failed"):
                return self.result(seq_id)
            self._conn.execute(
                "UPDATE sequences SET status='cancelled', updated_at=?"
                " WHERE id=?", (time.time(), seq_id))
            self._conn.commit()
        self.audit.record("sequence_cancelled", actor=actor,
                          sequence_id=seq_id)
        return self.result(seq_id)

    def _is_cancelled(self, seq_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT status FROM sequences WHERE id=?",
                (seq_id,)).fetchone()
        return bool(row) and row[0] == "cancelled"

    # -- running --------------------------------------------------------
    def _target_lock(self, lock_key: str) -> threading.Lock:
        with self._lock:
            return self._target_locks.setdefault(lock_key, threading.Lock())

    def run(self, seq_id: str, target: Target, sender: StepSender, *,
            actor: str | None = None) -> SequenceResult:
        """Run/resume a sequence.  Safe to call again after a crash or
        failure: sent steps are skipped, pending steps continue."""
        lock = self._target_lock(target.lock_key)
        if not lock.acquire(blocking=False):
            raise TargetBusyError(
                "a sequence is already running for that target")
        try:
            return self._run_locked(seq_id, target, sender, actor=actor)
        finally:
            lock.release()

    def _set_status(self, seq_id: str, status: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE sequences SET status=?, updated_at=? WHERE id=?",
                (status, time.time(), seq_id))
            self._conn.commit()

    def _sleep_cancellable(self, seq_id: str, seconds: float) -> bool:
        """Sleep in slices; False if cancelled meanwhile."""
        deadline = self.clock.now() + seconds
        while True:
            if self._is_cancelled(seq_id):
                return False
            remaining = deadline - self.clock.now()
            if remaining <= 0:
                return True
            self.clock.sleep(min(remaining, 0.25))

    def _rate_limit(self, seq_id: str) -> bool:
        if self._last_send_at is None:
            return True
        wait = self.config.min_send_interval_s - (
            self.clock.now() - self._last_send_at)
        if wait <= 0:
            return True
        return self._sleep_cancellable(seq_id, wait)

    def _run_locked(self, seq_id: str, target: Target, sender: StepSender,
                    *, actor: str | None) -> SequenceResult:
        with self._lock:
            _id, status, total, capped = self._row(seq_id)
            steps = self._conn.execute(
                "SELECT idx, item_json, idempotency_key, status, attempts"
                " FROM sequence_steps WHERE sequence_id=? ORDER BY idx",
                (seq_id,)).fetchall()
        if status == "cancelled":
            return self.result(seq_id)
        if status == "completed":
            return self.result(seq_id)
        self._set_status(seq_id, "running")
        self.audit.record("sequence_started", actor=actor,
                          sequence_id=seq_id, target=target.lock_key,
                          total=total,
                          already_sent=sum(1 for s in steps if s[3] == "sent"))
        for idx, item_json, idem_key, step_status, attempts in steps:
            if step_status == "sent":
                continue  # exactly-once: never resend a committed step
            if self._is_cancelled(seq_id):
                return self.result(seq_id)
            item = json.loads(item_json)
            attempt = attempts
            while True:
                if not self._rate_limit(seq_id):
                    return self.result(seq_id)
                attempt += 1
                with self._lock:
                    self._conn.execute(
                        "UPDATE sequence_steps SET status='sending',"
                        " attempts=? WHERE sequence_id=? AND idx=?",
                        (attempt, seq_id, idx))
                    self._conn.commit()
                try:
                    receipt = sender(target, item, idem_key)
                except TransportError as exc:
                    self._last_send_at = self.clock.now()
                    with self._lock:
                        self._conn.execute(
                            "UPDATE sequence_steps SET status='pending'"
                            " WHERE sequence_id=? AND idx=?", (seq_id, idx))
                        self._conn.commit()
                    if not exc.retryable or attempt >= self.config.max_step_attempts:
                        self._set_status(seq_id, "failed")
                        self.audit.record(
                            "sequence_failed", actor=actor, sequence_id=seq_id,
                            step=idx, attempts=attempt, error=str(exc))
                        result = self.result(seq_id)
                        result.error = str(exc)
                        return result
                    backoff = min(
                        self.config.backoff_max_s,
                        self.config.backoff_base_s * (2 ** (attempt - 1)))
                    backoff += self._rng.uniform(0, backoff * 0.1)
                    self.audit.record(
                        "sequence_retry", actor=actor, sequence_id=seq_id,
                        step=idx, attempt=attempt, backoff_s=backoff,
                        error=str(exc))
                    if not self._sleep_cancellable(seq_id, backoff):
                        return self.result(seq_id)
                    continue
                self._last_send_at = self.clock.now()
                with self._lock:
                    self._conn.execute(
                        "UPDATE sequence_steps SET status='sent',"
                        " receipt_json=? WHERE sequence_id=? AND idx=?",
                        (json.dumps(receipt, default=str), seq_id, idx))
                    self._conn.commit()
                self.audit.record("sequence_step_sent", actor=actor,
                                  sequence_id=seq_id, step=idx,
                                  idempotency_key=idem_key)
                break
        if self._is_cancelled(seq_id):
            return self.result(seq_id)
        self._set_status(seq_id, "completed")
        result = self.result(seq_id)
        self.audit.record("sequence_completed", actor=actor,
                          sequence_id=seq_id, sent=result.sent, total=total)
        return result

    def pending_sequences(self) -> list[str]:
        """Sequences a restart should resume (pending/running/failed)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM sequences WHERE status IN"
                " ('pending','running','failed') ORDER BY created_at"
            ).fetchall()
        return [r[0] for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
