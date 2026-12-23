"""Away parity — same home, local or remote, online or not (Wave 27).

Audit gap: control assumed a live local path.  Away from home (or
with the hub/internet down) there was no command queue, no
idempotency (a retried "toggle" toggles twice), no TTL (a stale
"unlock" arriving hours later), and no state-sync/conflict model —
while HA remote, HomeKit hubs and Alexa/Google cloud all define one.

Model:
* :class:`CommandQueue` — idempotency-keyed commands with TTL and
  priority; draining is ordered, expired commands are dropped and
  *reported* (never executed late, never silently), duplicates are
  deduplicated by key, failures keep a retry budget.
* :class:`StateSync` — versioned per-device state (lamport clock +
  origin tiebreak) so a phone, the hub and a cloud cache converge;
  merges report conflicts instead of silently overwriting.
* The hub exposes the identical control API for ``origin="local"``
  and ``origin="remote"``; away is a routing fact, not a lesser API.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

__all__ = ["Command", "CommandQueue", "StateSync"]


@dataclass
class Command:
    target: str
    action: str
    params: dict[str, Any] = field(default_factory=dict)
    principal: str = "owner"
    origin: str = "remote"  # local | remote
    idempotency_key: str = ""
    ttl_s: float = 300.0
    priority: int = 50  # lower drains first
    enqueued_at: float = 0.0
    retries: int = 0
    seq: int = 0

    def __post_init__(self) -> None:
        if not self.idempotency_key:
            self.idempotency_key = uuid.uuid4().hex


class CommandQueue:
    def __init__(self, *, clock: Any = None, max_retries: int = 3) -> None:
        self._clock = clock or time.time
        self.max_retries = max_retries
        self._pending: dict[str, Command] = {}
        self._done_keys: set[str] = set()
        self._seq = 0

    def enqueue(self, command: Command, *,
                now: float | None = None) -> dict[str, Any]:
        now = self._clock() if now is None else now
        key = command.idempotency_key
        if key in self._pending or key in self._done_keys:
            return {"queued": False, "duplicate": True, "key": key}
        self._seq += 1
        command.seq, command.enqueued_at = self._seq, now
        self._pending[key] = command
        return {"queued": True, "duplicate": False, "key": key,
                "position": len(self._pending)}

    def drain(self, executor: Callable[[Command], dict[str, Any]], *,
              now: float | None = None) -> dict[str, Any]:
        """Execute pending commands in priority+order.  Expired
        commands are dropped and reported — a late unlock must never
        fire.  Failures retry until the budget, then dead-letter."""
        now = self._clock() if now is None else now
        report: dict[str, Any] = {"executed": [], "expired": [],
                                  "failed": [], "dead_letter": []}
        for cmd in sorted(self._pending.values(),
                          key=lambda c: (c.priority, c.seq)):
            if now - cmd.enqueued_at > cmd.ttl_s:
                report["expired"].append(cmd.idempotency_key)
                del self._pending[cmd.idempotency_key]
                self._done_keys.add(cmd.idempotency_key)
                continue
            try:
                result = executor(cmd)
            except Exception as exc:
                cmd.retries += 1
                if cmd.retries > self.max_retries:
                    report["dead_letter"].append(
                        {"key": cmd.idempotency_key,
                         "error": f"{type(exc).__name__}: {exc}"})
                    del self._pending[cmd.idempotency_key]
                    self._done_keys.add(cmd.idempotency_key)
                else:
                    report["failed"].append(
                        {"key": cmd.idempotency_key,
                         "retries": cmd.retries,
                         "error": f"{type(exc).__name__}: {exc}"})
                continue
            report["executed"].append({"key": cmd.idempotency_key,
                                       "target": cmd.target,
                                       "action": cmd.action,
                                       "result": result})
            del self._pending[cmd.idempotency_key]
            self._done_keys.add(cmd.idempotency_key)
        report["pending"] = len(self._pending)
        return report

    def status(self) -> dict[str, Any]:
        return {"pending": len(self._pending),
                "commands": [{"key": c.idempotency_key,
                              "target": c.target, "action": c.action,
                              "origin": c.origin, "priority": c.priority}
                             for c in sorted(
                                 self._pending.values(),
                                 key=lambda c: (c.priority, c.seq))]}


class StateSync:
    """Versioned device state for hub/phone/cloud convergence."""

    def __init__(self, origin: str = "hub") -> None:
        self.origin = origin
        self._clock = 0
        self._state: dict[str, dict[str, Any]] = {}

    def set(self, uid: str, state: dict[str, Any]) -> dict[str, Any]:
        self._clock += 1
        entry = {"uid": uid, "state": dict(state),
                 "version": self._clock, "origin": self.origin}
        self._state[uid] = entry
        return dict(entry)

    def snapshot(self) -> list[dict[str, Any]]:
        return [dict(e) for e in sorted(self._state.values(),
                                         key=lambda e: e["uid"])]

    def merge(self, remote: list[dict[str, Any]]) -> dict[str, Any]:
        """Higher version wins; ties break by origin name (both sides
        compute the same winner).  Divergent same-version states are
        reported as conflicts, with the winner named."""
        applied, conflicts = [], []
        for entry in remote:
            uid = entry["uid"]
            self._clock = max(self._clock, int(entry["version"]))
            local = self._state.get(uid)
            if local is None or entry["version"] > local["version"]:
                self._state[uid] = dict(entry)
                applied.append(uid)
            elif entry["version"] == local["version"] \
                    and entry["state"] != local["state"]:
                winner = max(local, entry, key=lambda e: e["origin"])
                conflicts.append({"uid": uid,
                                  "local_origin": local["origin"],
                                  "remote_origin": entry["origin"],
                                  "winner": winner["origin"]})
                self._state[uid] = dict(winner)
                if winner is entry:
                    applied.append(uid)
        return {"applied": applied, "conflicts": conflicts,
                "clock": self._clock}

    @staticmethod
    def diff(before: list[dict[str, Any]],
             after: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What changed between two snapshots (for notifications)."""
        old = {e["uid"]: e["state"] for e in before}
        out = []
        for entry in after:
            if old.get(entry["uid"]) != entry["state"]:
                out.append({"uid": entry["uid"],
                            "from": old.get(entry["uid"]),
                            "to": entry["state"]})
        return out
