"""Museum failures model department: the Failure record.

One recorded failure — where, what, and when — with a stable
fingerprint (site + type + message digest) computed once, a
schema-versioned dict shape for the durable store, and tolerant
coercion of persisted rows (malformed rows are skipped, never
fatal). Pure data: no I/O, no locks, standalone-testable.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from typing import Any

__all__ = ["FAILURE_SCHEMA", "Failure"]

FAILURE_SCHEMA = 1

@dataclass(frozen=True)
class Failure:
    """One recorded failure: where, what, and when."""

    ts: float
    site: str
    exc_type: str
    message: str
    _fingerprint: str = field(default="", repr=False, compare=False)

    def __post_init__(self) -> None:
        """Compute the fingerprint once (aggregation is hot)."""
        if not self._fingerprint:
            digest = hashlib.sha1(
                self.message.encode("utf-8", "replace")
            ).hexdigest()[:12]
            object.__setattr__(
                self, "_fingerprint",
                f"{self.site}:{self.exc_type}:{digest}")

    @property
    def fingerprint(self) -> str:
        """Stable group key: site + type + message digest."""
        return self._fingerprint

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready row (the persisted schema plus fingerprint)."""
        return {"schema": FAILURE_SCHEMA, "ts": self.ts,
                "site": self.site, "exc_type": self.exc_type,
                "message": self.message,
                "fingerprint": self.fingerprint}

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> "Failure" | None:
        """Coerce a persisted row; None when malformed (never raises)."""
        try:
            if not isinstance(row, dict):
                return None
            raw_ts = row["ts"]
            if isinstance(raw_ts, bool) or not isinstance(
                    raw_ts, (int, float)):
                return None
            ts = float(raw_ts)
            if not isinstance(row["site"], str) or not isinstance(
                    row["exc_type"], str):
                return None
            site = row["site"].strip()
            exc_type = row["exc_type"].strip()
            message = row["message"]
            if not math.isfinite(ts) or not site or not exc_type \
                    or not isinstance(message, str):
                return None
            return cls(ts=ts, site=site, exc_type=exc_type,
                       message=message)
        except (KeyError, TypeError, ValueError):
            return None
