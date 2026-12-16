"""Ticket-relay configuration: every cap env-configurable.

Standing rule: no hard caps. These are display/cadence defaults,
each switchable off (``0`` = unlimited) with no code change:

===========================  ============  ========================
Env var                      Default       ``0`` means
===========================  ============  ========================
``NM_RELAY_COMMENT_PREVIEW`` 500 chars     whole comment rides back
``NM_RELAY_JOB_SPEC``        ``every 1h``  scheduler cadence
``NM_RELAY_REASON_CAP``      500 chars     whole failure reason kept
``NM_RELAY_BOARD_LIMIT``     0 (all)       every ticket on the board
===========================  ============  ========================
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Mapping

from ..core.limits import register_cap

__all__ = ["RelayConfig"]

# Registration only (slice 33): RelayConfig.from_env() already reads
# these knobs at call time; 0 = the whole list / reason / comment.
register_cap("NM_RELAY_BOARD_LIMIT", 0, area="relay",
             what="most tickets shown on the relay board (0 = unlimited)")
register_cap("NM_RELAY_REASON_CAP", 500, area="relay",
             what="most chars of a relay failure reason kept (0 = unlimited)")
register_cap("NM_RELAY_COMMENT_PREVIEW", 500, area="relay",
             what="most chars of a relay comment preview kept (0 = unlimited)")


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = str(env.get(name, "") or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(float(raw)))
    except ValueError:
        return default


@dataclass
class RelayConfig:
    """Resolved relay knobs. ``0`` on a cap means unlimited."""

    comment_preview: int = 500
    job_spec: str = "every 1h"
    reason_cap: int = 500
    board_limit: int = 0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "RelayConfig":
        env = os.environ if env is None else env
        return cls(
            comment_preview=_int(env, "NM_RELAY_COMMENT_PREVIEW", 500),
            job_spec=(str(env.get("NM_RELAY_JOB_SPEC", "") or "").strip()
                      or "every 1h"),
            reason_cap=_int(env, "NM_RELAY_REASON_CAP", 500),
            board_limit=_int(env, "NM_RELAY_BOARD_LIMIT", 0),
        )

    def clip_reason(self, reason: Any) -> str:
        text = str(reason or "")
        if self.reason_cap and len(text) > self.reason_cap:
            return text[:self.reason_cap]
        return text

    def clip_preview(self, text: str) -> str:
        if self.comment_preview and len(text) > self.comment_preview:
            return text[:self.comment_preview] + "…"
        return text

    def to_dict(self) -> dict[str, Any]:
        return {
            "comment_preview": self.comment_preview,
            "job_spec": self.job_spec,
            "reason_cap": self.reason_cap,
            "board_limit": self.board_limit,
        }
