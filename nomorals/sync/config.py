"""Sync configuration: every cap is user-configurable, env-driven.

Standing rule for NoMorals: no hard caps. The numbers below are
*batching / paging defaults* (they keep one request or one screen
bounded), never limits on what may replicate — each one can be
raised, lowered, or switched off entirely (``0`` = unlimited)
through the environment, with no code change:

==============================  ============  ==========================
Env var                         Default       ``0`` means
==============================  ============  ==========================
``NM_SYNC_PUSH_MAX_BYTES``      512 KiB       no split: one batch
``NM_SYNC_PULL_LIMIT``          500           page until hub exhausted
``NM_SYNC_PREVIEW_KEY_CAP``     50            show every key
``NM_SYNC_CHUNK_SIZE``          500           one chunk, no checkpointing
``NM_SYNC_TOMBSTONE_GRACE_DAYS`` 90           GC eligible immediately*
``NM_SYNC_TIMEOUT_S``           hub setting   no client timeout
``NM_SYNC_RETRIES``             3             single attempt (no retry)
``NM_SYNC_RETRY_BASE_S``        1.0           retry immediately
``NM_SYNC_RETRY_MAX_S``         60.0          (base is the floor)
``NM_SYNC_HISTORY_LIMIT``       20            whole history
``NM_SYNC_KEYS_DISPLAY``        20            every key on screen
``NM_SYNC_VALUE_DISPLAY``       4000 chars    whole value on screen
``NM_SYNC_MODE``                ``interval``  ``off`` | ``interval`` | ``live``
``NM_SYNC_JOB_SPEC``            ``every 15m`` scheduler cadence (interval)
``NM_SYNC_AUTOSYNC_INTERVAL_S`` 300           (live polling cadence)
``NM_SYNC_AUTOSYNC_DEBOUNCE_S`` 2.0           sync on every write burst
``NM_SYNC_AUTOSYNC_BACKOFF_BASE_S`` 5.0       —
``NM_SYNC_AUTOSYNC_BACKOFF_MAX_S``  900       —
``NM_SYNC_DEVICE_ID``           hostname      this device's sync identity
==============================  ============  ==========================

* Tombstone GC still only runs when asked (``/sync gc apply``);
  the grace period only decides eligibility. GC'ing a tombstone a
  peer has not seen yet lets that peer resurrect the key — the
  grace period is the safety margin, so ``0`` is allowed but the
  operator owns the consequence.

Note the hub side has its own guards (request body size, pull page
ceiling) in :mod:`nomorals.hub.server`; those protect the hub from
any client and are configured there, not here. A single record
larger than the hub body guard still cannot push — batching cannot
split one record.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Mapping

__all__ = ["SyncConfig", "SYNC_MODES"]

SYNC_MODES = ("off", "interval", "live")


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = str(env.get(name, "") or "").strip()
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = str(env.get(name, "") or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass
class SyncConfig:
    """Resolved sync knobs. ``0`` on a cap means unlimited."""

    push_max_bytes: int = 512 * 1024
    pull_limit: int = 500
    preview_key_cap: int = 50
    chunk_size: int = 500
    tombstone_grace_days: float = 90.0
    timeout_s: float = 0.0          # 0 = fall back to hub setting
    retries: int = 3
    retry_base_s: float = 1.0
    retry_max_s: float = 60.0
    history_limit: int = 20
    keys_display: int = 20
    value_display: int = 4000
    mode: str = "interval"          # off | interval | live
    job_spec: str = "every 15m"
    autosync_interval_s: float = 300.0
    autosync_debounce_s: float = 2.0
    autosync_backoff_base_s: float = 5.0
    autosync_backoff_max_s: float = 900.0
    device_id: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "SyncConfig":
        env = os.environ if env is None else env
        mode = str(env.get("NM_SYNC_MODE", "") or "").strip().lower()
        if mode not in SYNC_MODES:
            mode = "interval"
        return cls(
            push_max_bytes=max(0, _int(env, "NM_SYNC_PUSH_MAX_BYTES",
                                       512 * 1024)),
            pull_limit=max(0, _int(env, "NM_SYNC_PULL_LIMIT", 500)),
            preview_key_cap=max(0, _int(env, "NM_SYNC_PREVIEW_KEY_CAP", 50)),
            chunk_size=max(0, _int(env, "NM_SYNC_CHUNK_SIZE", 500)),
            tombstone_grace_days=max(
                0.0, _float(env, "NM_SYNC_TOMBSTONE_GRACE_DAYS", 90.0)),
            timeout_s=max(0.0, _float(env, "NM_SYNC_TIMEOUT_S", 0.0)),
            retries=max(0, _int(env, "NM_SYNC_RETRIES", 3)),
            retry_base_s=max(0.0, _float(env, "NM_SYNC_RETRY_BASE_S", 1.0)),
            retry_max_s=max(0.0, _float(env, "NM_SYNC_RETRY_MAX_S", 60.0)),
            history_limit=max(0, _int(env, "NM_SYNC_HISTORY_LIMIT", 20)),
            keys_display=max(0, _int(env, "NM_SYNC_KEYS_DISPLAY", 20)),
            value_display=max(0, _int(env, "NM_SYNC_VALUE_DISPLAY", 4000)),
            mode=mode,
            job_spec=(str(env.get("NM_SYNC_JOB_SPEC", "") or "").strip()
                      or "every 15m"),
            autosync_interval_s=max(
                1.0, _float(env, "NM_SYNC_AUTOSYNC_INTERVAL_S", 300.0)),
            autosync_debounce_s=max(
                0.0, _float(env, "NM_SYNC_AUTOSYNC_DEBOUNCE_S", 2.0)),
            autosync_backoff_base_s=max(
                0.0, _float(env, "NM_SYNC_AUTOSYNC_BACKOFF_BASE_S", 5.0)),
            autosync_backoff_max_s=max(
                0.0, _float(env, "NM_SYNC_AUTOSYNC_BACKOFF_MAX_S", 900.0)),
            device_id=str(env.get("NM_SYNC_DEVICE_ID", "") or "").strip(),
        )

    @property
    def tombstone_grace_s(self) -> float:
        return self.tombstone_grace_days * 86400.0



    def to_dict(self) -> dict[str, Any]:
        return {
            "push_max_bytes": self.push_max_bytes,
            "pull_limit": self.pull_limit,
            "preview_key_cap": self.preview_key_cap,
            "chunk_size": self.chunk_size,
            "tombstone_grace_days": self.tombstone_grace_days,
            "timeout_s": self.timeout_s,
            "retries": self.retries,
            "retry_base_s": self.retry_base_s,
            "retry_max_s": self.retry_max_s,
            "history_limit": self.history_limit,
            "keys_display": self.keys_display,
            "value_display": self.value_display,
            "mode": self.mode,
            "job_spec": self.job_spec,
            "autosync_interval_s": self.autosync_interval_s,
            "autosync_debounce_s": self.autosync_debounce_s,
            "autosync_backoff_base_s": self.autosync_backoff_base_s,
            "autosync_backoff_max_s": self.autosync_backoff_max_s,
            "device_id": self.device_id,
        }

# ── caps registry (hard-cap sweep) ─────────────────────────────────────
# Every knob above is already env-driven via from_env(); registering
# the specs here (no resolution — from_env() stays the reader) makes
# them visible in the caps-status view (/core caps, nm core caps).
# Batching/paging defaults keep one request or one screen bounded;
# none of them limits what may replicate, so none is protective.
# Deliberately NOT registered: NM_SYNC_TIMEOUT_S (0 = "use the hub
# setting", not unlimited) and NM_SYNC_AUTOSYNC_INTERVAL_S (a cadence
# floored at 1.0s in from_env(), not a cap) — neither has 0 =
# unlimited semantics, so the caps view must not claim they do.
_SYNC_CAP_SPECS: tuple[tuple[str, int | float, str], ...] = (
    ("NM_SYNC_PUSH_MAX_BYTES", 512 * 1024, "max JSON bytes per push batch"),
    ("NM_SYNC_PULL_LIMIT", 500, "records per pull page"),
    ("NM_SYNC_PREVIEW_KEY_CAP", 50, "keys shown in a preview"),
    ("NM_SYNC_CHUNK_SIZE", 500, "records per push chunk"),
    ("NM_SYNC_TOMBSTONE_GRACE_DAYS", 90.0, "tombstone grace, days"),
    ("NM_SYNC_RETRIES", 3, "push/pull retries"),
    ("NM_SYNC_RETRY_BASE_S", 1.0, "retry backoff base, seconds"),
    ("NM_SYNC_RETRY_MAX_S", 60.0, "retry backoff ceiling, seconds"),
    ("NM_SYNC_HISTORY_LIMIT", 20, "history entries shown"),
    ("NM_SYNC_KEYS_DISPLAY", 20, "keys shown on screen"),
    ("NM_SYNC_VALUE_DISPLAY", 4000, "value chars shown on screen"),
    ("NM_SYNC_AUTOSYNC_DEBOUNCE_S", 2.0, "autosync debounce, seconds"),
    ("NM_SYNC_AUTOSYNC_BACKOFF_BASE_S", 5.0, "autosync backoff base, seconds"),
    ("NM_SYNC_AUTOSYNC_BACKOFF_MAX_S", 900.0, "autosync backoff ceiling, seconds"),
)

for _key, _default, _what in _SYNC_CAP_SPECS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_key, _default, area="sync", what=_what)
del _key, _default, _what, _register_cap
