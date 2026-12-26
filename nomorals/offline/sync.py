"""Sync engine: merge queued offline actions on reconnect.

The host calls ``sync()`` when it knows connectivity is back — this
engine never polls, never retries on its own, and never assumes it
is online.

Merge semantics, in FIFO order:

* Action with ``base_version is None`` → apply unconditionally
  (the action does not depend on prior state).
* Action with ``base_version == current_versions[entity]`` → apply,
  then bump the entity's version to ``base_version + 1``.
* Action with ``base_version != current`` → CONFLICT: the world
  moved while offline. The action is NOT applied, NOT dropped — it
  is recorded in ``conflicts.json`` with status ``conflict`` so a
  human (or a merge policy) can resolve it. Sync continues with the
  remaining actions.
* An applier that raises → action marked ``failed`` with the error
  recorded; sync continues. Nothing is silently dropped.

The applier is an injected callable ``applier(action) -> Any`` and
the version map is owned by the caller (or this engine, starting
empty). The engine never touches the network or any real store
itself — it is the merge discipline, not the transport.

Wave-14 completion:

* **Parallel lanes, per-entity FIFO** — ``sync(workers=N)`` runs
  independent entities in parallel (one slow entity never starves
  the rest) while actions for the SAME entity keep exact FIFO
  order and version discipline.  Default ``workers=1`` preserves
  the original global-FIFO contract byte-for-byte for hosts whose
  applier is not thread-safe; the owner opts into width.
* **Batch persistence** — a drain persists mutated actions in one
  queue transaction per entity lane, not one fsync per action.
* **Conflict resolution** — ``resolve_conflict(action_id, how)``
  with ``retry`` (rebase onto current version, back to pending),
  ``force`` (apply unconditionally next drain) or ``drop`` (named,
  recorded, never silent).  ``preview()`` shows what a drain
  would do without applying anything.
* **Retry with backoff** — ``sync(retries=K, backoff_s=...)``
  re-attempts a failing applier inside the drain (owner-tunable;
  default 0 = one attempt, the host's next drain retries).
* **Learning + metrics** — every drain records true-label
  department learning (applied = success, failed/conflict =
  failure slices, never dressed as success) and ``stats()``
  exposes drain counters.  Fail-open: learning never breaks sync.
* Conflicts file gets the same atomic-write + backup recovery as
  the queue; corrupt conflict bytes quarantine, never crash.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from .queue import OfflineAction, OfflineQueue

__all__ = ["Conflict", "SyncEngine", "SyncResult", "RESOLUTIONS"]

RESOLUTIONS = ("retry", "force", "drop")


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Unique tmp + fsync + replace (durable conflicts write)."""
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


@dataclass
class Conflict:
    """A queued action that lost the race with newer state."""

    action_id: str
    kind: str
    entity: str
    base_version: int | None
    current_version: int | None
    detected_ts: float = field(default_factory=time.time)
    payload: dict[str, Any] = field(default_factory=dict)
    resolution: str = ""  # "" open | retry | force | drop

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe row (the persisted shape)."""
        return {"action_id": self.action_id, "kind": self.kind,
                "entity": self.entity, "base_version": self.base_version,
                "current_version": self.current_version,
                "detected_ts": self.detected_ts, "payload": self.payload,
                "resolution": self.resolution}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Conflict":
        """Rebuild from a persisted row."""
        return cls(action_id=str(data["action_id"]), kind=str(data["kind"]),
                   entity=str(data.get("entity", "")),
                   base_version=data.get("base_version"),
                   current_version=data.get("current_version"),
                   detected_ts=float(data.get("detected_ts", 0.0) or 0.0),
                   payload=dict(data.get("payload", {})),
                   resolution=str(data.get("resolution", "") or ""))


@dataclass
class SyncResult:
    """Outcome of one ``sync()`` run. Always complete, never partial-hidden."""

    applied: list[str] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    failed: list[dict[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True only when everything applied (honest verdict)."""
        return not self.conflicts and not self.failed

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe summary for tools/briefings."""
        return {"ok": self.ok, "applied": list(self.applied),
                "conflicts": [c.to_dict() for c in self.conflicts],
                "failed": list(self.failed)}


class SyncEngine:
    """Drain an OfflineQueue through an injected applier + version map."""

    def __init__(self, queue: OfflineQueue,
                 applier: Callable[[OfflineAction], Any],
                 versions: dict[str, int] | None = None) -> None:
        self.queue = queue
        self.applier = applier
        self.versions: dict[str, int] = dict(versions or {})
        self._lock = threading.RLock()
        self._drains = 0
        self._applied_total = 0
        self._failed_total = 0
        self._conflict_total = 0

    # ── conflicts persistence ────────────────────────────────────
    def _conflicts_path(self) -> Path:
        """The conflicts file path."""
        return self.queue.root / "conflicts.json"

    def _load_conflicts(self) -> list[Conflict]:
        """Recorded conflicts; corrupt bytes quarantine, never crash."""
        path = self._conflicts_path()
        for candidate in (path, path.with_suffix(".json.bak")):
            if not candidate.exists():
                continue
            try:
                rows = json.loads(candidate.read_text(encoding="utf-8"))
                return [Conflict.from_dict(row) for row in rows
                        if isinstance(row, dict) and row.get("action_id")]
            except (OSError, ValueError, KeyError, TypeError):
                if candidate == path:
                    try:
                        path.replace(self.queue.root
                                     / "conflicts.json.corrupt")
                    except OSError:
                        pass
                continue
        return []

    def _save_conflicts(self, conflicts: list[Conflict]) -> None:
        """Persist conflicts atomically + backup mirror."""
        payload = [c.to_dict() for c in conflicts]
        _atomic_write_json(self._conflicts_path(), payload)
        try:
            _atomic_write_json(
                self._conflicts_path().with_suffix(".json.bak"), payload)
        except OSError:
            pass

    def conflicts(self, *, open_only: bool = False) -> list[Conflict]:
        """All recorded conflicts, oldest first."""
        rows = self._load_conflicts()
        if open_only:
            rows = [c for c in rows if not c.resolution]
        return rows

    # ── preview / resolution ─────────────────────────────────────
    def preview(self) -> dict[str, Any]:
        """What a drain would do, without applying or mutating.

        Each pending action classified ``apply`` / ``conflict``
        against the CURRENT version map (versions simulated forward
        in FIFO order, so a chain of same-entity actions previews
        exactly as the drain would merge it).
        """
        versions = dict(self.versions)
        plan: list[dict[str, Any]] = []
        for action in self.queue.pending():
            current = versions.get(action.entity) if action.entity else None
            if (action.entity and action.base_version is not None
                    and current is not None
                    and current != action.base_version):
                verdict = "conflict"
            else:
                verdict = "apply"
                if action.entity:
                    versions[action.entity] = \
                        (action.base_version or 0) + 1 \
                        if action.base_version is not None \
                        else versions.get(action.entity, 0) + 1
            plan.append({"action_id": action.id, "kind": action.kind,
                         "entity": action.entity, "verdict": verdict,
                         "base_version": action.base_version,
                         "current_version": current})
        return {"plan": plan,
                "would_apply": sum(1 for p in plan
                                   if p["verdict"] == "apply"),
                "would_conflict": sum(1 for p in plan
                                      if p["verdict"] == "conflict")}

    def resolve_conflict(self, action_id: str, how: str) -> dict[str, Any]:
        """Resolve one open conflict: retry | force | drop.

        ``retry`` rebases the action onto the entity's current
        version and returns it to pending; ``force`` clears the
        base version so the next drain applies unconditionally
        (owner override, stated); ``drop`` marks it synced-shaped
        terminal ``failed``-free: status ``synced`` is NOT used —
        the action is removed from pending as ``conflict`` with the
        resolution recorded, and pruned only by explicit prune.
        Every path records the resolution on the conflict row.
        """
        how = str(how or "").strip().lower()
        if how not in RESOLUTIONS:
            raise ValueError(
                f"unknown resolution {how!r} (one of {', '.join(RESOLUTIONS)})")
        with self._lock:
            action = self.queue.get(action_id)
            if action is None:
                raise KeyError(f"no queued action {action_id!r}")
            stored = self._load_conflicts()
            target = None
            for conflict in stored:
                if conflict.action_id == action_id \
                        and not conflict.resolution:
                    target = conflict
            if target is None and action.status != "conflict":
                raise ValueError(
                    f"action {action_id!r} has no open conflict")
            if how == "retry":
                action.base_version = self.versions.get(action.entity)
                action.status = "pending"
                action.error = ""
            elif how == "force":
                action.base_version = None
                action.status = "pending"
                action.error = ""
            else:  # drop: terminal, named, stays visible in history
                action.status = "conflict"
                action.error = "dropped by owner resolution"
            self.queue.update(action)
            if target is not None:
                target.resolution = how
                self._save_conflicts(stored)
            self._learn(f"resolve_conflict:{how}", True)
            return {"ok": True, "action_id": action_id, "resolution": how,
                    "status": action.status,
                    "base_version": action.base_version}

    # ── learning / metrics ───────────────────────────────────────
    def _learn(self, action: str, success: bool, *,
               detail: str = "", status: str | None = None) -> None:
        """True-label department learning, fail-open (never breaks sync)."""
        try:
            from .department import record_outcome

            record_outcome(action, success, detail=detail[:200],
                           status=status)
        except Exception:  # noqa: BLE001 — learning is fail-open
            pass

    def stats(self) -> dict[str, Any]:
        """Drain counters + queue posture (observability)."""
        with self._lock:
            return {"drains": self._drains,
                    "applied_total": self._applied_total,
                    "failed_total": self._failed_total,
                    "conflict_total": self._conflict_total,
                    "versions": dict(self.versions),
                    "open_conflicts": len(self.conflicts(open_only=True)),
                    "queue": self.queue.stats()}

    # ── drain ────────────────────────────────────────────────────
    def _apply_one(self, action: OfflineAction, versions: dict[str, int],
                   retries: int, backoff_s: float,
                   ) -> tuple[str, Conflict | None, str]:
        """Merge one action against ``versions`` (mutated in place).

        Returns (verdict, conflict, error): verdict in
        applied|conflict|failed.  The action row is mutated; the
        caller persists it (batch transaction per lane).
        """
        action.attempts += 1
        current = versions.get(action.entity) if action.entity else None
        if (action.entity and action.base_version is not None
                and current is not None and current != action.base_version):
            conflict = Conflict(
                action_id=action.id, kind=action.kind,
                entity=action.entity, base_version=action.base_version,
                current_version=current, payload=dict(action.payload))
            action.status = "conflict"
            action.error = (f"version moved: base {action.base_version} "
                            f"!= current {current}")
            return "conflict", conflict, action.error
        attempt = 0
        while True:
            attempt += 1
            try:
                self.applier(action)
                break
            except Exception as exc:  # noqa: BLE001 — recorded, not hidden
                if attempt <= retries:
                    if backoff_s > 0:
                        time.sleep(backoff_s * (2 ** (attempt - 1)))
                    action.attempts += 1
                    continue
                action.status = "failed"
                action.error = f"{type(exc).__name__}: {exc}"
                return "failed", None, action.error
        action.status = "synced"
        action.error = ""
        if action.entity:
            versions[action.entity] = (action.base_version or 0) + 1 \
                if action.base_version is not None \
                else versions.get(action.entity, 0) + 1
        return "applied", None, ""

    def sync(self, *, workers: int = 1, retries: int = 0,
             backoff_s: float = 0.05) -> SyncResult:
        """Merge every pending action. See module docstring.

        ``workers=1`` (default) is exact global FIFO.  ``workers>1``
        (or ``0`` = a lane per entity, owner-unlimited) drains
        independent entities in parallel with per-entity FIFO and
        identical merge verdicts; unversioned actions (no entity)
        each ride their own lane only in parallel mode — the owner
        choosing width accepts that ordering trade, stated here.
        ``retries`` re-attempts a failing applier with exponential
        backoff inside the drain.
        """
        started = time.perf_counter()
        pending = self.queue.pending()
        result = SyncResult()
        if not pending:
            with self._lock:
                self._drains += 1
            return result
        width = int(workers)
        if width == 0:
            width = max(1, len({a.entity or a.id for a in pending}))
        if width <= 1 or len(pending) == 1:
            lanes: list[list[OfflineAction]] = [pending]
        else:
            grouped: dict[str, list[OfflineAction]] = {}
            for action in pending:  # FIFO inside each entity lane
                grouped.setdefault(action.entity or action.id,
                                   []).append(action)
            lanes = list(grouped.values())
            width = min(width, len(lanes))

        def drain_lane(lane: list[OfflineAction],
                       ) -> list[tuple[OfflineAction, str,
                                       Conflict | None, str]]:
            # Each lane owns its entities exclusively, so its slice
            # of the version map is private — no lock, no race.
            versions = {a.entity: self.versions[a.entity]
                        for a in lane if a.entity in self.versions}
            out = []
            for action in lane:
                verdict, conflict, error = self._apply_one(
                    action, versions, max(0, int(retries)), backoff_s)
                out.append((action, verdict, conflict, error))
            self.queue.update_many([a for a, *_ in out])
            with self._lock:
                self.versions.update(versions)
            return out

        if len(lanes) == 1:
            lane_results = [drain_lane(lanes[0])]
        else:
            with ThreadPoolExecutor(
                    max_workers=width,
                    thread_name_prefix="offline-sync", work_kind="io") as pool:
                lane_results = list(pool.map(drain_lane, lanes))
        # Reassemble in original FIFO order: the result reads exactly
        # as the serial drain's would, however the lanes finished.
        verdicts = {a.id: (verdict, conflict, error)
                    for lane in lane_results
                    for a, verdict, conflict, error in lane}
        stored_conflicts = self._load_conflicts()
        for action in pending:
            verdict, conflict, error = verdicts[action.id]
            if verdict == "applied":
                result.applied.append(action.id)
            elif verdict == "conflict" and conflict is not None:
                stored_conflicts.append(conflict)
                result.conflicts.append(conflict)
            else:
                result.failed.append({"action_id": action.id,
                                      "error": error})
        self._save_conflicts(stored_conflicts)
        with self._lock:
            self._drains += 1
            self._applied_total += len(result.applied)
            self._failed_total += len(result.failed)
            self._conflict_total += len(result.conflicts)
        latency = (time.perf_counter() - started) * 1000
        self._learn("sync", result.ok,
                    detail=f"applied={len(result.applied)} "
                           f"conflicts={len(result.conflicts)} "
                           f"failed={len(result.failed)} "
                           f"latency_ms={latency:.1f}",
                    status=None if result.ok else "errored")
        if result.conflicts:
            self._learn("sync_conflicts", False,
                        detail=f"{len(result.conflicts)} version conflicts",
                        status="errored")
        return result
