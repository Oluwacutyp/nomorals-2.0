"""Registry incidents ledger: append-only, deduped, gapless.

Every registration anomaly the registry absorbs — a duplicate name, a
deliberate override, a skipped community adoption, a module that only
partly loaded — is recorded here exactly once per distinct cause, with
an occurrence count for repeats. The ledger is the single source of
truth behind ``ToolRegistry.incidents()`` and the legacy
``failed_modules()`` view; nothing is recorded anywhere else, so the
census can pin a clean boot as an empty ledger.

Entries are frozen dataclasses handed out as an immutable snapshot
tuple. Deduplication keys on the kind, the tool or module name, the
existing/incoming identities, and a discriminator: the stated reason
for overrides (two different deliberate replacements are two events)
and an error fingerprint for failure kinds (the same module failing
the same way is one event, failing differently is a new one).
"""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass, replace

INCIDENT_KINDS = (
    "duplicate",
    "override",
    "community-skip",
    "partial-module",
    "custom-collision",
    "adoption-skip",
)

# Kinds that describe a module failing to load or register. These are
# the entries the legacy ``failed_modules()`` view is derived from, and
# the kinds whose dedupe discriminator is the error fingerprint.
FAILURE_KINDS = (
    "community-skip",
    "partial-module",
    "custom-collision",
)


def error_fingerprint(error: str) -> str:
    """Stable short fingerprint of an error string.

    Whitespace is collapsed first so the same failure re-reported with
    incidental spacing differences still dedupes, while a genuinely
    different error produces a different fingerprint.
    """
    normalized = " ".join(str(error).split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Incident:
    """One deduped registration incident.

    ``seq`` is gapless from 1 in first-occurrence order. ``count`` is
    how many times this exact incident has occurred; ``ts``/``mono``
    stamp the first occurrence (wall clock and monotonic), and
    ``last_seen`` the most recent. ``existing``/``incoming`` carry
    ``module.qualname`` identities for duplicate/override incidents.
    ``fingerprint`` is set for failure kinds only.
    """

    seq: int
    kind: str
    name: str
    reason: str
    existing: str = ""
    incoming: str = ""
    fingerprint: str = ""
    count: int = 1
    ts: float = 0.0
    mono: float = 0.0
    last_seen: float = 0.0


class IncidentsLedger:
    """Thread-safe append-only ledger of :class:`Incident` entries."""

    def __init__(self) -> None:
        self._items: list[Incident] = []
        self._index: dict[tuple[str, str, str, str, str], int] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _dedupe_key(
        kind: str,
        name: str,
        reason: str,
        existing: str,
        incoming: str,
        fingerprint: str,
    ) -> tuple[str, str, str, str, str]:
        if kind == "override":
            discriminator = reason
        elif kind in FAILURE_KINDS:
            discriminator = fingerprint
        else:
            discriminator = ""
        return (kind, name, existing, incoming, discriminator)

    def record(
        self,
        kind: str,
        name: str,
        reason: str,
        existing: str = "",
        incoming: str = "",
    ) -> Incident:
        """Record an incident, deduping repeats into ``count``.

        Returns the stored entry (the pre-existing one, with its count
        incremented, when this occurrence dedupes).
        """
        if kind not in INCIDENT_KINDS:
            raise ValueError(f"unknown incident kind {kind!r}")
        reason = str(reason or "").strip()
        if not reason:
            raise ValueError("incident reason required")
        name = str(name)
        fingerprint = (
            error_fingerprint(reason) if kind in FAILURE_KINDS else ""
        )
        key = self._dedupe_key(
            kind, name, reason, existing, incoming, fingerprint
        )
        with self._lock:
            position = self._index.get(key)
            if position is not None:
                previous = self._items[position]
                updated = replace(
                    previous,
                    count=previous.count + 1,
                    last_seen=time.time(),
                )
                self._items[position] = updated
                return updated
            now = time.time()
            incident = Incident(
                seq=len(self._items) + 1,
                kind=kind,
                name=name,
                reason=reason,
                existing=existing,
                incoming=incoming,
                fingerprint=fingerprint,
                count=1,
                ts=now,
                mono=time.monotonic(),
                last_seen=now,
            )
            self._index[key] = len(self._items)
            self._items.append(incident)
            return incident

    def snapshot(self, kind: str | None = None) -> tuple[Incident, ...]:
        """Immutable snapshot of entries, optionally filtered by kind."""
        with self._lock:
            return tuple(
                incident
                for incident in self._items
                if kind is None or incident.kind == kind
            )

    def counts(self) -> dict[str, int]:
        """Total occurrences per kind, counting deduped repeats."""
        with self._lock:
            out: dict[str, int] = {}
            for incident in self._items:
                out[incident.kind] = out.get(incident.kind, 0) + incident.count
            return out


__all__ = [
    "FAILURE_KINDS",
    "INCIDENT_KINDS",
    "Incident",
    "IncidentsLedger",
    "error_fingerprint",
]
