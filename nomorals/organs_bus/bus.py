"""Persisted organ event bus — durable store + parallel dispatch.

:mod:`nomorals.organs` is a SQLite event store (``organ_events``
table, ``consumed`` flag).  This module is the durable file-backed
complement for callers that need a bus without a database: events
are appended to a JSONL log with ``fsync`` (a crash after
``publish`` returns cannot lose the event), consumption is tracked
in a sidecar state file, and poison messages go to a dead-letter
log instead of being retried forever.  It is one specialist of the
organs_bus department corporation (see
:mod:`nomorals.organs_bus.department` for specialists, pipeline,
metrics, learning, QA and the standalone proof).

Delivery semantics (honest, per-instance):

* :meth:`PersistedBus.drain` — exactly once *per bus state*: drained
  events are marked consumed in the sidecar before they are
  returned, so a second drain (even from a new instance on the same
  files) never re-delivers them.  A crash between the durable mark
  and the caller processing the event can still lose it — callers
  that cannot afford that use :meth:`drain_and_handle` or
  :meth:`dispatch`.
* :meth:`PersistedBus.drain_and_handle` — at-least-once processing
  with exactly-once *completion*, serially: an event is marked
  consumed only after its handler succeeds; a handler that keeps
  raising is retried across calls up to ``max_attempts``, then
  dead-lettered with its reason.
* :meth:`PersistedBus.dispatch` — the parallel pub/sub pipeline:
  pending events run on per-topic FIFO lanes
  (:mod:`nomorals.organs_bus.lanes`), topics concurrent, ordering
  inside a topic strict, one slow/poison topic never head-of-line
  blocks another, owner events use the reserved owner lane, retry
  with backoff, then dead-letter.  Completion marking is batched
  durably at the end, so a crash mid-dispatch redelivers
  (at-least-once), never loses.
* :meth:`dead_letter` / :meth:`dead_letter_review` /
  :meth:`replay_dead_letters` — poison messages land in
  ``<path>.dead.jsonl`` with their reason, can be reviewed, and can
  be re-driven (replay) once the cause is fixed, instead of
  wedging the bus.

Speed / no starvation: publish is one fsync append (``publish_many``
is one fsync for the whole batch); log/state reads are cached
against file signatures so repeated drains do not re-parse the
whole log, while external writes/corruption still invalidate the
cache (recovery degrades toward redelivery, never loss).
Backpressure is explicit: ``max_pending`` (env
``NM_ORGANS_BUS_MAX_PENDING``) bounds pending events and overflow
raises :class:`BusFull`; the default and the owner override are
unlimited (``0``), and owner events always bypass the bound.
Lane width is profile-aware via the department sizing hook;
capability never shrinks with the profile, only width adapts.

Learning: publish/dispatch/drain outcomes, success AND failure,
record into the department ledger and the injected shared
department-learning contract under true labels (see department.py);
learning is fail-open and never breaks delivery.

Concurrency: file operations hold one process-local lock and
rewrite the state sidecar atomically (tmp + ``os.replace`` +
fsync); dispatch handlers run outside the lock on lanes.
Cross-process writers are not claimed — one bus instance owns its
files, like one SQLite connection owns its database.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable

from ..tier0_rollback import record_promotion
from .department import record_outcome, resolve_workers
from .lanes import LaneFull, TopicLaneExecutor
from .specialists.routing import TopicRouter

_log = logging.getLogger(__name__)

__all__ = ["BusFull", "LaneFull", "PersistedBus", "register_promotion",
           "promotion_active"]

PROMOTION_NAME = "organs_bus"

_promotion_active = False


class BusFull(RuntimeError):
    """Backpressure: pending events reached ``max_pending``.

    Raised instead of silently dropping.  Owner override:
    ``max_pending=0`` (unlimited, the default) or publish with
    ``owner=True``.
    """


def promotion_active() -> bool:
    """True while the persisted-bus promotion is active (not rolled back)."""
    return _promotion_active


def register_promotion() -> None:
    """Record this wiring in the Tier 0 rollback registry."""
    global _promotion_active
    _promotion_active = True

    def _rollback() -> None:
        global _promotion_active
        _promotion_active = False

    record_promotion(
        PROMOTION_NAME, _rollback,
        description="persisted JSONL organ event bus (exactly-once drain, "
                    "parallel per-topic dispatch lanes)",
        metadata={"module": __name__},
    )


def _signature(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def _coerce_priority(value: Any) -> float:
    """Finite float priority; junk/NaN/inf become 0 (never crash
    dispatch, never starve other topics via broken comparisons)."""
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return number if number == number and abs(number) != float("inf") else 0.0


def _coerce_owner(value: Any, dst: Any) -> bool:
    """Owner flag: explicit booleans/owner dst; the string "false"
    is not owner work."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "owner")
    return bool(value) or dst == "owner"


def _depths(pending: list[dict[str, Any]]) -> dict[str, int]:
    depths: dict[str, int] = {}
    for event in pending:
        key = str(event.get("dst"))
        depths[key] = depths.get(key, 0) + 1
    return depths


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


class PersistedBus:
    """Durable JSONL event bus: exactly-once drain, parallel
    per-topic dispatch lanes, dead letters + replay, metrics."""

    def __init__(
        self,
        path: str | Path,
        *,
        max_attempts: int = 3,
        dead_letter_path: str | Path | None = None,
        max_pending: int | None = None,
        workers: int | None = None,
        owner_reserve: int = 1,
        retry_backoff_s: float = 0.05,
    ) -> None:
        if not isinstance(path, (str, Path)) or not str(path).strip():
            raise ValueError("path must be a non-blank path string")
        for _name, _value in (("max_attempts", max_attempts),
                              ("max_pending", max_pending),
                              ("workers", workers),
                              ("owner_reserve", owner_reserve)):
            if _value is not None and (isinstance(_value, bool)
                                       or not isinstance(_value, int)):
                raise TypeError(f"{_name} must be an integer")
        if dead_letter_path is not None and (
                not isinstance(dead_letter_path, (str, Path))
                or not str(dead_letter_path).strip()):
            raise ValueError(
                "dead_letter_path must be a non-blank path string")
        if isinstance(retry_backoff_s, bool) or not isinstance(
                retry_backoff_s, (int, float)) or retry_backoff_s != retry_backoff_s or abs(retry_backoff_s) == float("inf"):
            raise TypeError("retry_backoff_s must be a finite number")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path = self.path.with_suffix(
            self.path.suffix + ".state.json")
        self.dead_path = (
            Path(dead_letter_path) if dead_letter_path is not None
            else self.path.with_suffix(self.path.suffix + ".dead.jsonl"))
        self.max_attempts = max(1, int(max_attempts))
        # Backpressure bound; 0 = unlimited (owner default/override).
        self.max_pending = max(0, int(
            max_pending if max_pending is not None
            else _env_int("NM_ORGANS_BUS_MAX_PENDING", 0)))
        self.workers = workers
        self.owner_reserve = max(0, int(owner_reserve))
        self.retry_backoff_s = max(0.0, float(retry_backoff_s))
        self._lock = threading.RLock()
        self._closed = False
        self._router = TopicRouter()
        self._log_cache: list[dict[str, Any]] | None = None
        self._log_sig: tuple[int, int] | None = None
        self._state_cache: dict[str, Any] | None = None
        self._state_sig: tuple[int, int] | None = None
        self._quarantined_sig: tuple[int, int] | None = None
        self._counters: dict[str, int] = {
            "published": 0, "drained": 0, "delivered": 0,
            "dead_lettered": 0, "retried": 0, "replayed": 0,
            "rejected_backpressure": 0, "compactions": 0, "duplicates": 0,
            "state_recoveries": 0, "dispatches": 0,
        }
        self._last_lane_stats: dict[str, Any] = {}

    # ── publish ──────────────────────────────────────────────────────────
    def _prepare(self, event: dict[str, Any] | None,
                 fields: dict[str, Any],
                 state: dict[str, Any]) -> dict[str, Any]:
        stored = dict(event or {})
        stored.update(fields)
        stored.setdefault("id", uuid.uuid4().hex)
        stored.setdefault("ts", time.time())
        stored.setdefault("kind", "event")
        stored.setdefault("src", "unknown")
        stored.setdefault("dst", "broadcast")
        stored.setdefault("payload", {})
        stored.setdefault("topic", stored["dst"])
        stored["priority"] = _coerce_priority(stored.get("priority", 0))
        stored["owner"] = _coerce_owner(stored.get("owner"),
                                         stored["dst"])
        # Global + per-topic sequence: ordering evidence that
        # survives reopen; derived from the log if state was reset
        # (corrupt-state recovery must not reuse sequences).
        if "_seq" in stored:
            try:
                supplied = int(stored["_seq"])
            except (TypeError, ValueError):
                supplied = 0
            if supplied > int(state.get("seq") or 0):
                state["seq"] = supplied
        if "_seq" not in stored:
            seq = int(state.get("seq") or 0)
            if seq == 0:
                seq = max((int(e.get("_seq") or 0)
                           for e in self._read_log()), default=0)
            seq += 1
            state["seq"] = seq
            stored["_seq"] = seq
            topic_seq = dict(state.get("topic_seq") or {})
            key = f"{stored['dst']}:{stored['kind']}"
            topic_seq[key] = int(topic_seq.get(key) or 0) + 1
            state["topic_seq"] = topic_seq
            stored["_topic_seq"] = topic_seq[key]
        return stored

    def _check_backpressure_locked(self, adding: int,
                                   owner: bool) -> None:
        if self.max_pending == 0 or owner:
            return
        pending = self._pending_count_locked()
        if pending + adding > self.max_pending:
            self._counters["rejected_backpressure"] += 1
            record_outcome(
                "organs_bus", "publish_backpressure", False,
                detail=f"denied: pending {pending} + {adding} > "
                       f"max_pending {self.max_pending}",
                status="denied")
            raise BusFull(
                f"organs bus full: {pending} pending + {adding} new "
                f"> max_pending={self.max_pending} (owner override: "
                "max_pending=0 is unlimited, or owner=True)")

    def publish(
        self,
        event: dict[str, Any] | None = None,
        **fields: Any,
    ) -> dict[str, Any]:
        """Append one event durably (JSONL + fsync). Returns the event.

        ``event`` may carry ``id`` / ``ts``; missing ones are
        generated.  ``kind`` defaults to ``"event"``; ``src``/``dst``
        default to ``"unknown"``/``"broadcast"``; ``topic`` defaults
        to ``dst``; ``priority``/``owner`` drive lane scheduling.
        Extra keyword fields merge in.
        """
        return self.publish_many([dict(event or {}, **fields)])[0]

    def publish_many(
            self, events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Append a batch with ONE fsync (batch pipeline stage).

        All-or-nothing against the backpressure bound; the batch
        lands in submission order with consecutive sequences.
        """
        if self._closed:
            raise RuntimeError("PersistedBus is closed")
        if isinstance(events, (str, bytes, dict)) or events is None:
            raise TypeError("events must be a list of event objects")
        batch = []
        for _event in events:
            if not isinstance(_event, dict):
                raise TypeError("events must be a list of event objects")
            batch.append(dict(_event))
        if not batch:
            return []
        started = time.perf_counter()
        with self._lock:
            # Idempotent publish: an explicit id already in the log
            # (or earlier in this batch) returns the stored event
            # instead of appending a duplicate that drain/dispatch
            # would collapse by id and silently lose.
            existing = {e["id"]: e for e in self._read_log()}
            fresh: list[dict[str, Any]] = []
            results: list[dict[str, Any] | None] = []
            seen: dict[Any, dict[str, Any]] = {}
            for event in batch:
                eid = event.get("id")
                if eid is not None and (eid in existing or eid in seen):
                    results.append(dict(existing.get(eid) or seen[eid]))
                    self._counters["duplicates"] = \
                        self._counters.get("duplicates", 0) + 1
                else:
                    results.append(None)
                    fresh.append(event)
                    if eid is not None:
                        seen[eid] = event
            owner = all(_coerce_owner(e.get("owner"), e.get("dst"))
                        for e in fresh) if fresh else True
            self._check_backpressure_locked(len(fresh), owner)
            state = self._load_state()
            stored = [self._prepare(e, {}, state) for e in fresh]
            if stored:
                with open(self.path, "a", encoding="utf-8") as fh:
                    for event in stored:
                        fh.write(json.dumps(event, default=str) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                if self._log_cache is not None:
                    self._log_cache.extend(dict(e) for e in stored)
                    self._log_sig = _signature(self.path)
                self._save_state(state)
                self._counters["published"] += len(stored)
            stored_iter = iter(stored)
            stored = [result if result is not None
                      else next(stored_iter) for result in results]
        record_outcome(
            "organs_bus", "publish", True,
            detail=f"published {len(stored)} event(s)",
            latency_ms=(time.perf_counter() - started) * 1000)
        return [dict(e) for e in stored]

    # ── state sidecar (cached, signature-invalidated) ────────────────────
    def _load_state(self) -> dict[str, Any]:
        sig = _signature(self.state_path)
        if self._state_cache is not None and sig == self._state_sig:
            return self._copy_state(self._state_cache)
        state: dict[str, Any] | None = None
        try:
            with open(self.state_path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                loaded.setdefault("consumed", [])
                loaded.setdefault("attempts", {})
                state = loaded
        except (OSError, ValueError) as exc:
            _log.debug("organs_bus._load_state failed", exc_info=True)
            if sig is not None:
                # Corrupt sidecar: quarantine a copy for audit, then
                # degrade toward redelivery (cursor reset), never
                # toward loss — the log is untouched.
                self._counters["state_recoveries"] += 1
                if sig != self._quarantined_sig:
                    self._quarantined_sig = sig
                    try:
                        shutil.copyfile(
                            self.state_path,
                            str(self.state_path) + ".corrupt")
                    except OSError:
                        pass
                record_outcome(
                    "organs_bus", "state_recovery", False,
                    detail=f"errored: corrupt state sidecar "
                           f"quarantined, cursor reset: {exc}",
                    status="errored")
        if state is None:
            state = {"consumed": [], "attempts": {}}
        self._state_cache = self._copy_state(state)
        self._state_sig = sig
        return self._copy_state(state)

    @staticmethod
    def _copy_state(state: dict[str, Any]) -> dict[str, Any]:
        copied = dict(state)
        copied["consumed"] = list(state.get("consumed") or [])
        copied["attempts"] = dict(state.get("attempts") or {})
        if isinstance(state.get("topic_seq"), dict):
            copied["topic_seq"] = dict(state["topic_seq"])
        return copied

    def _save_state(self, state: dict[str, Any]) -> None:
        tmp = self.state_path.with_name(
            f".{self.state_path.name}.tmp-{os.getpid()}-"
            f"{uuid.uuid4().hex[:8]}")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.state_path)
        self._state_cache = self._copy_state(state)
        self._state_sig = _signature(self.state_path)

    def _read_log(self) -> list[dict[str, Any]]:
        sig = _signature(self.path)
        if self._log_cache is not None and sig == self._log_sig:
            return [dict(e) for e in self._log_cache]
        events: list[dict[str, Any]] = []
        try:
            with open(self.path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue  # a torn line is skipped, never fatal
                    if isinstance(row, dict) and row.get("id") is not None:
                        events.append(row)
        except OSError as exc:
            _log.debug("organs_bus._read_log failed", exc_info=True)
        self._log_cache = [dict(e) for e in events]
        self._log_sig = sig
        return events

    def _pending(
        self, dst: str | None, state: dict[str, Any],
        kinds: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        consumed = set(state.get("consumed") or [])
        return [
            e for e in self._read_log()
            if e["id"] not in consumed
            and (dst is None or e.get("dst") == dst)
            and (not kinds or e.get("kind") in kinds)
        ]

    def _pending_count_locked(self, dst: str | None = None) -> int:
        return len(self._pending(dst, self._load_state()))

    # ── drain (exactly once per bus state) ───────────────────────────────
    def drain(
        self, dst: str | None = None, *, limit: int = 50,
        kinds: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Take up to ``limit`` pending events for ``dst`` (or all).

        Marks them consumed durably before returning — a second
        drain never re-delivers them.  Prefer
        :meth:`drain_and_handle` / :meth:`dispatch` when the caller
        cannot afford to lose an event to a crash between drain and
        processing.
        """
        if self._closed:
            raise RuntimeError("PersistedBus is closed")
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("limit must be an integer")
        if dst is not None and not isinstance(dst, str):
            raise TypeError("dst must be a string")
        if kinds is not None and (isinstance(kinds, (str, bytes))
                or not isinstance(kinds, (list, tuple))
                or any(not isinstance(k, str) for k in kinds)):
            raise TypeError("kinds must be a list of strings")
        if limit <= 0:
            return []
        started = time.perf_counter()
        with self._lock:
            state = self._load_state()
            pending = self._pending(dst, state, kinds)[:limit]
            if pending:
                consumed = set(state.get("consumed") or [])
                consumed.update(e["id"] for e in pending)
                state["consumed"] = sorted(consumed, key=str)
                self._save_state(state)
                self._counters["drained"] += len(pending)
        if pending:
            record_outcome(
                "organs_bus", "drain", True,
                detail=f"drained {len(pending)} event(s) for {dst}",
                latency_ms=(time.perf_counter() - started) * 1000)
        return [dict(e) for e in pending]

    def drain_and_handle(
        self,
        handler: Callable[[dict[str, Any]], Any],
        dst: str | None = None,
        *,
        limit: int = 50,
    ) -> dict[str, int]:
        """Serial drain through ``handler``: success → consumed;
        repeated failure → dead-lettered after ``max_attempts``
        attempts across calls.  For parallel topics use
        :meth:`dispatch`.

        The handler runs OUTSIDE the bus lock: a slow handler never
        blocks publish/owner work or other topics (no head-of-line
        blocking through the store lock).  Outcomes merge into the
        current state at the end, so publishes during handling are
        never clobbered.

        Returns ``{"delivered": n, "dead_lettered": n,
        "retried": n}`` where ``retried`` counts events that failed
        but still have attempts left (pending for the next call).
        """
        if self._closed:
            raise RuntimeError("PersistedBus is closed")
        if not callable(handler):
            raise TypeError("handler must be callable")
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("limit must be an integer")
        if dst is not None and not isinstance(dst, str):
            raise TypeError("dst must be a string")
        with self._lock:
            state = self._load_state()
            pending = self._pending(dst, state)[:max(0, limit)]
            attempts_snapshot = dict(state.get("attempts") or {})
        outcomes: dict[Any, tuple[str, str, int]] = {}
        last_error = ""
        for event in pending:
            try:
                handler(dict(event))
            except Exception as exc:  # noqa: BLE001 - poison path
                last_error = f"{type(exc).__name__}: {exc}"
                n = int(attempts_snapshot.get(event["id"], 0)) + 1
                outcomes[event["id"]] = (
                    "dead" if n >= self.max_attempts else "retried",
                    last_error, n)
            else:
                outcomes[event["id"]] = ("delivered", "", 0)
        delivered = dead = retried = 0
        with self._lock:
            state = self._load_state()
            consumed = set(state.get("consumed") or [])
            attempts = dict(state.get("attempts") or {})
            by_id = {e["id"]: e for e in pending}
            for event_id, (status, error, n) in outcomes.items():
                if event_id in consumed and status != "dead":
                    continue  # another drain completed it meanwhile
                if status == "delivered":
                    consumed.add(event_id)
                    attempts.pop(event_id, None)
                    delivered += 1
                elif status == "dead":
                    if event_id not in consumed:
                        self._dead_letter_locked(
                            by_id[event_id],
                            f"{error} (failed {n}/"
                            f"{self.max_attempts} attempts)")
                    consumed.add(event_id)
                    attempts[event_id] = n
                    dead += 1
                else:
                    attempts[event_id] = max(
                        n, int(attempts.get(event_id, 0)))
                    retried += 1
            state["consumed"] = sorted(consumed, key=str)
            state["attempts"] = attempts
            self._save_state(state)
            self._counters["delivered"] += delivered
            self._counters["dead_lettered"] += dead
            self._counters["retried"] += retried
        if delivered:
            record_outcome("organs_bus", "drain_and_handle", True,
                           detail=f"delivered {delivered} event(s)")
        if dead or retried:
            record_outcome(
                "organs_bus", "drain_and_handle", False,
                detail=f"errored: {dead} dead-lettered, {retried} "
                       f"retried; last: {last_error}",
                status="errored")
        return {"delivered": delivered, "dead_lettered": dead,
                "retried": retried}

    # ── subscribe + parallel dispatch pipeline ───────────────────────────
    def subscribe(self, dst: str,
                  handler: Callable[[dict[str, Any]], Any], *,
                  kind: str | None = None) -> Callable[[], None]:
        """Register a subscriber handler for ``dst`` (or ``"*"``),
        optionally only one ``kind``.  Returns an unsubscribe
        callable.  Routing rules live in the routing specialist
        (:mod:`nomorals.organs_bus.specialists.routing`)."""
        return self._router.subscribe(dst, handler, kind=kind)

    def _handlers_for(self, event: dict[str, Any],
                      explicit: Callable | None) -> list[Callable]:
        """Handlers for ``event`` via the routing specialist."""
        return self._router.handlers_for(event, explicit)

    def dispatch(
        self,
        handler: Callable[[dict[str, Any]], Any] | None = None,
        dst: str | None = None,
        *,
        limit: int = 1000,
        kinds: list[str] | None = None,
        workers: int | None = None,
        max_pending: int = 0,
    ) -> dict[str, Any]:
        """Parallel pub/sub dispatch on per-topic FIFO lanes.

        Topics (``dst``) run concurrently; events inside a topic
        run strictly in publish order; a slow or poison topic never
        head-of-line blocks another; ``owner`` events use the
        reserved owner lane; aging prevents starvation.  Each event
        retries with backoff until ``max_attempts`` (counting
        attempts persisted by earlier calls), then dead-letters.
        Events with no subscriber/handler stay pending and are
        reported ``unrouted`` — never silently dropped or counted
        as delivered.  Completion marks are saved durably at the
        end: a crash mid-dispatch redelivers, never loses.
        """
        if self._closed:
            raise RuntimeError("PersistedBus is closed")
        if handler is not None and not callable(handler):
            raise TypeError("handler must be callable")
        for _name, _value in (("limit", limit), ("workers", workers),
                              ("max_pending", max_pending)):
            if _value is not None and (isinstance(_value, bool)
                                       or not isinstance(_value, int)):
                raise TypeError(f"{_name} must be an integer")
        if dst is not None and not isinstance(dst, str):
            raise TypeError("dst must be a string")
        if kinds is not None and (isinstance(kinds, (str, bytes))
                or not isinstance(kinds, (list, tuple))
                or any(not isinstance(k, str) for k in kinds)):
            raise TypeError("kinds must be a list of strings")
        started = time.perf_counter()
        with self._lock:
            state = self._load_state()
            pending = self._pending(dst, state, kinds)[:max(0, limit)]
            attempts_snapshot = dict(state.get("attempts") or {})
            subscribers_snapshot = self._router.snapshot()
        if not pending:
            return {"delivered": 0, "dead_lettered": 0, "retried": 0,
                    "unrouted": 0, "pending": 0, "topics": 0,
                    "workers": 0, "elapsed_s": 0.0, "lanes": {}}
        topics = {str(e.get("dst")) for e in pending}
        width = resolve_workers(
            workers if workers is not None else self.workers,
            items=len(topics))
        outcomes: dict[Any, dict[str, Any]] = {}
        outcomes_lock = threading.Lock()

        def run_event(event: dict[str, Any]) -> None:
            handlers = self._router.handlers_for(
                event, handler, snapshot=subscribers_snapshot)
            if not handlers:
                with outcomes_lock:
                    outcomes[event["id"]] = {"status": "unrouted"}
                return
            attempts = int(attempts_snapshot.get(event["id"], 0))
            last_error = ""
            while attempts < self.max_attempts:
                try:
                    for fn in handlers:
                        fn(dict(event))
                except Exception as exc:  # noqa: BLE001 - poison path
                    attempts += 1
                    last_error = f"{type(exc).__name__}: {exc}"
                    if attempts < self.max_attempts \
                            and self.retry_backoff_s:
                        time.sleep(self.retry_backoff_s
                                   * (2 ** (attempts - 1)))
                    continue
                with outcomes_lock:
                    outcomes[event["id"]] = {
                        "status": "delivered", "attempts": attempts}
                return
            with outcomes_lock:
                outcomes[event["id"]] = {
                    "status": "dead", "attempts": attempts,
                    "error": last_error}

        lanes = TopicLaneExecutor(
            workers=width, owner_reserve=self.owner_reserve,
            max_pending=max_pending, name="organs-bus-dispatch")
        lanes.work_kind = "unknown"  # arbitrary handlers; leaf lane
        try:
            futures = [
                lanes.submit(
                    str(event.get("dst")), run_event, event,
                    priority=_coerce_priority(event.get("priority")),
                    owner=_coerce_owner(event.get("owner"),
                                        event.get("dst")))
                for event in pending
            ]
            for fut in futures:
                fut.result()
            lane_stats = lanes.stats()
        finally:
            lanes.shutdown(wait=True)
        self._last_lane_stats = lane_stats

        delivered = dead = retried = unrouted = 0
        last_error = ""
        with self._lock:
            # Merge into CURRENT state: publishes during dispatch
            # must not be clobbered by our snapshot.
            state = self._load_state()
            consumed = set(state.get("consumed") or [])
            attempts = dict(state.get("attempts") or {})
            by_id = {e["id"]: e for e in pending}
            for event_id, outcome in outcomes.items():
                if outcome["status"] == "delivered":
                    consumed.add(event_id)
                    attempts.pop(event_id, None)
                    delivered += 1
                    if outcome.get("attempts"):
                        retried += 1
                elif outcome["status"] == "dead":
                    last_error = outcome.get("error", "")
                    self._dead_letter_locked(
                        by_id[event_id],
                        f"{last_error} (failed "
                        f"{outcome['attempts']}/{self.max_attempts} "
                        "attempts)")
                    consumed.add(event_id)
                    attempts[event_id] = outcome["attempts"]
                    dead += 1
                else:
                    unrouted += 1
            state["consumed"] = sorted(consumed, key=str)
            state["attempts"] = attempts
            self._save_state(state)
            self._counters["delivered"] += delivered
            self._counters["dead_lettered"] += dead
            self._counters["retried"] += retried
            self._counters["dispatches"] += 1
            remaining = self._pending_count_locked(dst)
        elapsed = time.perf_counter() - started
        if delivered:
            record_outcome(
                "organs_bus", "dispatch", True,
                detail=f"delivered {delivered} event(s) across "
                       f"{len(topics)} topic(s) on {width} lane(s)",
                latency_ms=elapsed * 1000)
        if dead:
            record_outcome(
                "organs_bus", "dispatch", False,
                detail=f"errored: {dead} dead-lettered; last: "
                       f"{last_error}",
                status="errored", latency_ms=elapsed * 1000)
        if unrouted:
            record_outcome(
                "organs_bus", "dispatch_unrouted", False,
                detail=f"{unrouted} event(s) pending with no "
                       "subscriber (stale pending until routed)",
                status="stale")
        return {"delivered": delivered, "dead_lettered": dead,
                "retried": retried, "unrouted": unrouted,
                "pending": remaining, "topics": len(topics),
                "workers": width, "elapsed_s": round(elapsed, 4),
                "lanes": lane_stats}

    # ── dead letters: review + replay recovery ───────────────────────────
    def dead_letter(self, event: dict[str, Any], reason: str) -> None:
        """Move one event to the dead-letter log with a reason.

        Also marks it consumed so plain :meth:`drain` never returns
        it again.  Re-dead-lettering the same id is a no-op (the
        first reason stands).
        """
        if self._closed:
            raise RuntimeError("PersistedBus is closed")
        if not isinstance(event, dict):
            raise TypeError("event must be an object")
        if not isinstance(reason, str):
            raise TypeError("reason must be a string")
        with self._lock:
            if any(d.get("event", {}).get("id") == event.get("id")
                   for d in self._read_dead()):
                return
            self._dead_letter_locked(event, reason)
            state = self._load_state()
            consumed = set(state.get("consumed") or [])
            if event.get("id") is not None:
                consumed.add(event["id"])
            state["consumed"] = sorted(consumed, key=str)
            self._save_state(state)
            self._counters["dead_lettered"] += 1
        record_outcome("organs_bus", "dead_letter", False,
                       detail=f"errored: dead-lettered: {reason}",
                       status="errored")

    def _dead_letter_locked(
        self, event: dict[str, Any], reason: str
    ) -> None:
        entry = {"event": dict(event), "reason": str(reason),
                 "dead_at": time.time()}
        with open(self.dead_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, default=str) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def _read_dead(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        try:
            with open(self.dead_path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict):
                        out.append(row)
        except OSError as exc:
            _log.debug("organs_bus._read_dead failed", exc_info=True)
        return out

    def dead_letter_review(self) -> list[dict[str, Any]]:
        """Every dead-lettered event with its reason and ``dead_at``."""
        with self._lock:
            return [dict(d) for d in self._read_dead()]

    def replay_dead_letters(self, event_id: Any = None, *,
                            limit: int = 0) -> dict[str, Any]:
        """Recovery: re-drive dead-lettered events back to pending.

        The event keeps its id and payload (attempts reset), leaves
        the dead-letter log, and becomes dispatchable again.  This
        is the owner's recovery lever after fixing a poison cause —
        nothing is silently dropped or double-replayed.
        """
        if self._closed:
            raise RuntimeError("PersistedBus is closed")
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("limit must be an integer")
        with self._lock:
            dead = self._read_dead()
            state = self._load_state()
            consumed = set(state.get("consumed") or [])
            attempts = dict(state.get("attempts") or {})
            log_ids = {e["id"] for e in self._read_log()}
            kept: list[dict[str, Any]] = []
            replayed = 0
            reappend: list[dict[str, Any]] = []
            for entry in dead:
                event = entry.get("event") or {}
                eid = event.get("id")
                wanted = event_id is None or eid == event_id
                if (wanted and eid is not None
                        and (limit <= 0 or replayed < limit)):
                    if eid not in log_ids:
                        # Compaction removed the log line; replay
                        # re-appends the dead-lettered event itself
                        # instead of leaving it unreplayable forever.
                        reappend.append(dict(event))
                        log_ids.add(eid)
                    consumed.discard(eid)
                    attempts.pop(eid, None)
                    replayed += 1
                else:
                    kept.append(entry)
            if reappend:
                with open(self.path, "a", encoding="utf-8") as fh:
                    for event in reappend:
                        fh.write(json.dumps(event, default=str) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                if self._log_cache is not None:
                    self._log_cache.extend(dict(e) for e in reappend)
                    self._log_sig = _signature(self.path)
            if replayed:
                tmp = self.dead_path.with_name(
                    f".{self.dead_path.name}.tmp-{os.getpid()}-"
                    f"{uuid.uuid4().hex[:8]}")
                with open(tmp, "w", encoding="utf-8") as fh:
                    for entry in kept:
                        fh.write(json.dumps(entry, default=str) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, self.dead_path)
                state["consumed"] = sorted(consumed, key=str)
                state["attempts"] = attempts
                self._save_state(state)
                self._counters["replayed"] += replayed
        if replayed:
            record_outcome("organs_bus", "replay_dead_letters", True,
                           detail=f"replayed {replayed} dead letter(s)")
        return {"replayed": replayed,
                "remaining_dead": len(kept) if replayed else len(dead)}

    # ── compaction / inspection / lifecycle ──────────────────────────────
    def compact(self) -> dict[str, Any]:
        """Rewrite the log keeping only pending events (atomic).

        Consumed ids stay in the state sidecar, so compaction can
        never resurrect a delivered event; sequences keep counting
        from state.  Returns removed/kept/byte counts.
        """
        if self._closed:
            raise RuntimeError("PersistedBus is closed")
        with self._lock:
            state = self._load_state()
            log = self._read_log()
            pending = self._pending(None, state)
            # Prune consumed ids whose events leave the log, except
            # dead-lettered ids (replay still needs their marker
            # until re-driven).  State cannot grow without bound.
            kept_ids = {e["id"] for e in pending}
            dead_ids = {d.get("event", {}).get("id")
                        for d in self._read_dead()}
            state["consumed"] = sorted(
                (cid for cid in (state.get("consumed") or [])
                 if cid in kept_ids or cid in dead_ids), key=str)
            self._save_state(state)
            before = self.path.stat().st_size if self.path.exists() else 0
            tmp = self.path.with_name(
                f".{self.path.name}.tmp-{os.getpid()}-"
                f"{uuid.uuid4().hex[:8]}")
            with open(tmp, "w", encoding="utf-8") as fh:
                for event in pending:
                    fh.write(json.dumps(event, default=str) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            self._log_cache = [dict(e) for e in pending]
            self._log_sig = _signature(self.path)
            self._counters["compactions"] += 1
            after = self.path.stat().st_size if self.path.exists() else 0
            result = {"removed": len(log) - len(pending),
                      "kept": len(pending),
                      "bytes_before": before, "bytes_after": after}
        record_outcome("organs_bus", "compact", True,
                       detail=f"compacted log: {result}")
        return result

    def pending_count(self, dst: str | None = None,
                      kinds: list[str] | None = None) -> int:
        """Pending (unconsumed) events for ``dst`` (or all)."""
        with self._lock:
            return len(self._pending(dst, self._load_state(), kinds))

    def pending_by_topic(self) -> dict[str, int]:
        """Pending depth per topic (dst) — starvation observability."""
        with self._lock:
            depths: dict[str, int] = {}
            for event in self._pending(None, self._load_state()):
                key = str(event.get("dst"))
                depths[key] = depths.get(key, 0) + 1
            return depths

    def stats(self) -> dict[str, Any]:
        """Bus metrics/status: depths, counters, dead letters, lanes."""
        with self._lock:
            state = self._load_state()
            log = self._read_log()
            pending = self._pending(None, state)
            dead = self._read_dead()
            return {
                "path": str(self.path),
                "events_logged": len(log),
                "pending": len(pending),
                "pending_by_topic": _depths(pending),
                "consumed": len(state.get("consumed") or []),
                "dead_lettered": len(dead),
                "max_attempts": self.max_attempts,
                "max_pending": self.max_pending,
                "unlimited": self.max_pending == 0,
                "seq": int(state.get("seq") or 0),
                "counters": dict(self._counters),
                "subscribers": self._router.subscriptions(),
                "routing": self._router.stats(),
                "last_dispatch_lanes": self._last_lane_stats,
                "closed": self._closed,
            }

    def health(self) -> dict[str, Any]:
        """Health surface for this bus instance (never raises)."""
        try:
            stats = self.stats()
        except Exception as exc:  # noqa: BLE001
            return {"status": "degraded",
                    "error": f"{type(exc).__name__}: {exc}"}
        return {"status": "degraded-dead-letters"
                if stats["dead_lettered"] else "ok", **stats}

    def release(self, event_id: Any) -> bool:
        """Un-consume one event (handler failed; retry next drain).

        Returns True when the event was consumed and is pending
        again.  Attempts are tracked in the sidecar so a poison
        event can be dead-lettered by the caller after bounded
        retries.
        """
        with self._lock:
            state = self._load_state()
            consumed = set(state.get("consumed") or [])
            if event_id not in consumed:
                return False
            consumed.discard(event_id)
            attempts = dict(state.get("attempts") or {})
            attempts[event_id] = int(attempts.get(event_id, 0)) + 1
            state["consumed"] = sorted(consumed, key=str)
            state["attempts"] = attempts
            self._save_state(state)
            return True

    def attempts_for(self, event_id: Any) -> int:
        """Persisted attempt count for one event id."""
        with self._lock:
            return int((self._load_state().get("attempts") or {})
                       .get(event_id, 0))

    def audit(self) -> dict[str, Any]:
        """Integrity audit via the audit specialist (read-only)."""
        from .specialists.audit import audit_bus
        return audit_bus(self)

    def retention_plan(self) -> dict[str, Any]:
        """Compaction plan via the retention specialist."""
        from .specialists.retention import plan_compaction
        return plan_compaction(self)

    def triage_dead_letters(self) -> dict[str, Any]:
        """Dead-letter triage via the recovery specialist."""
        from .specialists.recovery import triage_dead_letters
        return triage_dead_letters(self)

    def close(self) -> None:
        """Mark closed. Files stay on disk — the bus reopens by path."""
        self._closed = True

    def __enter__(self) -> "PersistedBus":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


register_promotion()
