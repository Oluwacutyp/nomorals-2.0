"""Offline action queue: persisted, FIFO, survives restarts.

Actions taken while offline are appended to ``queue.json`` under
``~/.devon/offline/`` on EVERY mutation — a crash or restart loses
nothing. Each action carries an entity + base version so the sync
engine can detect conflicts instead of clobbering newer state.

Statuses: ``pending`` → ``synced`` | ``conflict`` | ``failed``.
``failed`` actions stay in the queue with an error recorded, so a
failed sync is visible, never silently dropped; ``requeue_failed``
puts them back to ``pending`` for the next reconnect drain.

Durability / recovery posture (wave 14):

* Every write is atomic (unique tmp + fsync + replace + dir fsync)
  and a ``queue.json.bak`` mirror is kept, so a torn write or a
  corrupt main file recovers from the backup instead of crashing
  the drain or silently emptying the queue.  Unreadable bytes with
  no usable backup are quarantined to ``queue.json.corrupt`` and
  saves then REFUSE rather than overwriting them (the storeguard
  family rule) — the owner decides, nothing is silently lost.
* One lock per queue root, shared across instances in this
  process: parallel lanes enqueueing at once lose nothing
  (load-modify-save is one critical section).  Reads never queue
  behind unrelated departments; the lock is per-root, not global.
* ``idempotency_key`` dedupes re-enqueues (a send retried by two
  surfaces queues once); ``enqueue_many`` commits a batch in ONE
  load-modify-save transaction with per-row error isolation.
* ``stats`` / ``doctor`` expose counts by status/kind, oldest
  pending age and recovery state — observability, not guessing.

Stdlib only (offline is layer L0).
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

__all__ = ["OfflineAction", "OfflineQueue", "OfflineQueueError",
           "STATUSES", "default_offline_root"]

STATUSES = ("pending", "synced", "conflict", "failed")

# One lock per queue root, shared across instances in this process.
_ROOT_LOCKS: dict[str, threading.RLock] = {}
_ROOT_LOCKS_GUARD = threading.Lock()


def _root_lock(root: Path) -> threading.RLock:
    """The shared per-root lock (parallel enqueues lose nothing)."""
    key = str(root.resolve()) if root.exists() else str(root)
    with _ROOT_LOCKS_GUARD:
        return _ROOT_LOCKS.setdefault(key, threading.RLock())


class OfflineQueueError(RuntimeError):
    """A queue operation refused in words (unreadable state, bad row)."""


def default_offline_root() -> Path:
    """Offline state root. Queue + conflicts live under this, always."""
    return Path.home() / ".devon" / "offline"


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Unique tmp + fsync + replace + dir fsync (durable write)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:12]}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=2, sort_keys=True))
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    try:
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


@dataclass
class OfflineAction:
    """One action recorded while offline, awaiting sync."""

    id: str
    kind: str
    payload: dict[str, Any] = field(default_factory=dict)
    entity: str = ""
    base_version: int | None = None
    created_ts: float = field(default_factory=time.time)
    status: str = "pending"  # pending | synced | conflict | failed
    attempts: int = 0
    error: str = ""
    idempotency_key: str = ""

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe row (the persisted shape)."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OfflineAction":
        """Rebuild from a persisted row; corrupt fields degrade."""
        status = str(data.get("status", "pending"))
        return cls(
            id=str(data["id"]), kind=str(data["kind"]),
            payload=dict(data.get("payload", {})),
            entity=str(data.get("entity", "")),
            base_version=data.get("base_version"),
            created_ts=float(data.get("created_ts", 0.0) or 0.0),
            status=status if status in STATUSES else "pending",
            attempts=int(data.get("attempts", 0) or 0),
            error=str(data.get("error", "")),
            idempotency_key=str(data.get("idempotency_key", "") or ""),
        )


class OfflineQueue:
    """File-backed FIFO queue. Every mutation persists immediately."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else default_offline_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = _root_lock(self.root)
        #: Set when the last load found unreadable bytes with no
        #: usable backup; while set, saves refuse (quarantine rule).
        self._unreadable: BaseException | None = None
        #: True when the last load recovered from the .bak mirror.
        self.recovered_from_backup = False

    # ── persistence ──────────────────────────────────────────────
    def _path(self) -> Path:
        """The queue file path."""
        return self.root / "queue.json"

    def _backup_path(self) -> Path:
        """The backup mirror path."""
        return self.root / "queue.json.bak"

    def _read_rows(self, path: Path) -> list[OfflineAction] | None:
        """Rows from ``path``; None when missing, raise when corrupt."""
        if not path.exists():
            return None
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError("queue file is not a list of actions")
        out: list[OfflineAction] = []
        for row in rows:
            if isinstance(row, dict) and row.get("id") and row.get("kind"):
                out.append(OfflineAction.from_dict(row))
        return out

    def _load(self) -> list[OfflineAction]:
        """Load actions, recovering from backup / quarantining rot."""
        try:
            rows = self._read_rows(self._path())
        except (OSError, ValueError) as exc:
            try:
                backup = self._read_rows(self._backup_path())
            except (OSError, ValueError):
                backup = None
            if backup is not None:
                self._unreadable = None
                self.recovered_from_backup = True
                try:
                    _atomic_write_json(
                        self._path(), [a.to_dict() for a in backup])
                except OSError:
                    pass
                return backup
            # Quarantine the unreadable bytes; saves refuse until a
            # fresh instance (or a restored file) restarts the queue.
            try:
                self._path().replace(
                    self.root / "queue.json.corrupt")
            except OSError:
                pass
            self._unreadable = exc
            return []
        if rows is not None:
            self._unreadable = None
            return rows
        return []

    def _save(self, actions: list[OfflineAction]) -> None:
        """Persist atomically + mirror to backup; refuse over rot."""
        if self._unreadable is not None:
            raise OfflineQueueError(
                f"offline queue {self._path()} is unreadable "
                f"({self._unreadable}); original bytes quarantined "
                "to queue.json.corrupt — refusing to overwrite them")
        payload = [a.to_dict() for a in actions]
        _atomic_write_json(self._path(), payload)
        if (os.environ.get("NM_OFFLINE_BACKUP") or "1").strip() \
                not in ("0", "false", "no"):
            try:
                _atomic_write_json(self._backup_path(), payload)
            except OSError:
                pass  # insurance, not the save itself

    # ── enqueue ──────────────────────────────────────────────────
    def _make_action(self, kind: str, payload: dict[str, Any] | None,
                     entity: str, base_version: int | None,
                     idempotency_key: str) -> OfflineAction:
        """Validate + build one action (payload must be JSON-safe)."""
        kind = str(kind or "").strip()
        if not kind:
            raise OfflineQueueError("an offline action needs a kind")
        body = dict(payload or {})
        try:
            json.dumps(body)
        except (TypeError, ValueError) as exc:
            raise OfflineQueueError(
                f"payload for {kind!r} is not JSON-safe: {exc}") from exc
        return OfflineAction(
            id=f"q_{uuid.uuid4().hex[:12]}", kind=kind, payload=body,
            entity=str(entity or ""), base_version=base_version,
            idempotency_key=str(idempotency_key or ""))

    def enqueue(self, kind: str, payload: dict[str, Any] | None = None, *,
                entity: str = "", base_version: int | None = None,
                idempotency_key: str = "") -> OfflineAction:
        """Append an action. Returns the stored action (with id).

        With ``idempotency_key``, re-enqueueing the same key while
        the original is still live (pending/failed/conflict) returns
        the original instead of queueing a duplicate delivery.
        """
        with self._lock:
            actions = self._load()
            if idempotency_key:
                for existing in actions:
                    if existing.idempotency_key == idempotency_key \
                            and existing.status != "synced":
                        return existing
            action = self._make_action(kind, payload, entity,
                                       base_version, idempotency_key)
            actions.append(action)
            self._save(actions)
            return action

    def enqueue_many(self, rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
        """Batch enqueue in ONE transaction, per-row error isolation.

        Each row: ``{kind, payload?, entity?, base_version?,
        idempotency_key?}``.  A bad row is named in ``errors`` and
        never sinks the batch; duplicates by idempotency key are
        named in ``deduped``.  This is the fast path for a surface
        queueing many actions at once — one fsync, not N.
        """
        added: list[dict[str, Any]] = []
        deduped: list[str] = []
        errors: list[dict[str, Any]] = []
        with self._lock:
            actions = self._load()
            live_keys = {a.idempotency_key: a for a in actions
                         if a.idempotency_key and a.status != "synced"}
            for i, row in enumerate(rows or []):
                try:
                    if not isinstance(row, dict):
                        raise OfflineQueueError("row must be a mapping")
                    key = str(row.get("idempotency_key") or "")
                    if key and key in live_keys:
                        deduped.append(live_keys[key].id)
                        continue
                    action = self._make_action(
                        str(row.get("kind") or ""), row.get("payload"),
                        str(row.get("entity") or ""),
                        row.get("base_version"), key)
                    actions.append(action)
                    if key:
                        live_keys[key] = action
                    added.append(action.to_dict())
                except Exception as exc:  # noqa: BLE001 — isolate row
                    errors.append({"index": i,
                                   "error": f"{type(exc).__name__}: {exc}"})
            if added:
                self._save(actions)
        return {"ok": not errors, "added": added, "deduped": deduped,
                "errors": errors}

    # ── reads ────────────────────────────────────────────────────
    def pending(self) -> list[OfflineAction]:
        """Pending actions in FIFO (enqueue) order."""
        with self._lock:
            return [a for a in self._load() if a.status == "pending"]

    def all(self) -> list[OfflineAction]:
        """Every action ever queued, in enqueue order."""
        with self._lock:
            return self._load()

    def get(self, action_id: str) -> OfflineAction | None:
        """One action by id, or None."""
        with self._lock:
            for action in self._load():
                if action.id == action_id:
                    return action
        return None

    def count_pending(self) -> int:
        """How many actions await sync."""
        return len(self.pending())

    def by_status(self, status: str) -> list[OfflineAction]:
        """Actions in one status, enqueue order."""
        if status not in STATUSES:
            raise OfflineQueueError(
                f"unknown status {status!r} (one of {', '.join(STATUSES)})")
        with self._lock:
            return [a for a in self._load() if a.status == status]

    # ── mutation ─────────────────────────────────────────────────
    def update(self, action: OfflineAction) -> OfflineAction:
        """Persist a mutated action (status/attempts/error)."""
        with self._lock:
            actions = self._load()
            for i, existing in enumerate(actions):
                if existing.id == action.id:
                    actions[i] = action
                    self._save(actions)
                    return action
        raise KeyError(f"no queued action {action.id!r}")

    def update_many(self, updates: Iterable[OfflineAction]) -> int:
        """Persist many mutated actions in ONE transaction.

        The sync engine's fast path: a drain of N actions costs one
        load-modify-save for the batch, not N.  Unknown ids are
        skipped and counted honestly in the return's complement.
        """
        rows = list(updates or [])
        if not rows:
            return 0
        with self._lock:
            actions = self._load()
            index = {a.id: i for i, a in enumerate(actions)}
            done = 0
            for action in rows:
                pos = index.get(action.id)
                if pos is not None:
                    actions[pos] = action
                    done += 1
            if done:
                self._save(actions)
            return done

    def requeue_failed(self, *, max_attempts: int | None = None) -> int:
        """Failed → pending for the next drain. Returns how many.

        ``max_attempts`` (owner-tunable; None = unlimited retries,
        the owner decides) leaves actions that exhausted it failed —
        a poison action must not retry forever by default posture
        of the caller, but the cap is the owner's, never baked in.
        """
        with self._lock:
            actions = self._load()
            moved = 0
            for action in actions:
                if action.status != "failed":
                    continue
                if max_attempts is not None \
                        and action.attempts >= max_attempts:
                    continue
                action.status = "pending"
                action.error = ""
                moved += 1
            if moved:
                self._save(actions)
            return moved

    def clear_synced(self) -> int:
        """Drop synced actions from the file. Returns how many dropped."""
        with self._lock:
            actions = self._load()
            kept = [a for a in actions if a.status != "synced"]
            if len(kept) != len(actions):
                self._save(kept)
            return len(actions) - len(kept)

    def prune(self, *, keep_statuses: Iterable[str] = ("pending",),
              older_than_s: float | None = None,
              now: float | None = None) -> dict[str, Any]:
        """Drop terminal history by policy; pending is never pruned
        unless the owner explicitly omits it from ``keep_statuses``
        AND sets an age.  Returns counts by dropped status."""
        keep = set(keep_statuses or ())
        now_f = time.time() if now is None else float(now)
        with self._lock:
            actions = self._load()
            kept: list[OfflineAction] = []
            dropped: dict[str, int] = {}
            for action in actions:
                aged = older_than_s is None or \
                    (now_f - action.created_ts) >= older_than_s
                if action.status not in keep and aged:
                    dropped[action.status] = \
                        dropped.get(action.status, 0) + 1
                else:
                    kept.append(action)
            if dropped:
                self._save(kept)
            return {"dropped": dropped, "kept": len(kept)}

    # ── observability ────────────────────────────────────────────
    def stats(self, *, now: float | None = None) -> dict[str, Any]:
        """Counts by status/kind + oldest pending age (metrics)."""
        now_f = time.time() if now is None else float(now)
        with self._lock:
            actions = self._load()
        by_status = {s: 0 for s in STATUSES}
        by_kind: dict[str, int] = {}
        oldest_pending: float | None = None
        for action in actions:
            by_status[action.status] = by_status.get(action.status, 0) + 1
            by_kind[action.kind] = by_kind.get(action.kind, 0) + 1
            if action.status == "pending" and (
                    oldest_pending is None
                    or action.created_ts < oldest_pending):
                oldest_pending = action.created_ts
        return {
            "total": len(actions), "by_status": by_status,
            "by_kind": dict(sorted(by_kind.items())),
            "pending": by_status["pending"],
            "oldest_pending_age_s": (
                round(now_f - oldest_pending, 3)
                if oldest_pending is not None else None),
            "recovered_from_backup": self.recovered_from_backup,
            "unreadable": str(self._unreadable) if self._unreadable else None,
        }

    def doctor(self) -> dict[str, Any]:
        """Queue health: stats + file/backup presence + recovery."""
        return {"ok": self._unreadable is None,
                "root": str(self.root),
                "queue_exists": self._path().exists(),
                "backup_exists": self._backup_path().exists(),
                **self.stats()}
