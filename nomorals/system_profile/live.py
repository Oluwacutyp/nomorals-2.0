"""Keep a system profile live: detect once, re-detect on change.

A :class:`LiveSystemProfile` holds the latest
:class:`~nomorals.system_profile.profile.SystemProfile`, re-detects
it on a configurable poll interval, and records what changed between
snapshots (kind, hostname, CPU model, memory, interfaces, public IP,
battery state, disk free) so a caller can ask "what moved?" instead
of diffing dumps by hand.

Configuration (all env, all optional):

* ``NM_SYSPROFILE_REFRESH_S`` — poll interval in seconds (default
  ``60``; ``0`` disables the background watcher — manual refresh
  only). No upper bound is imposed.
* ``NM_SYSPROFILE_HISTORY_MAX`` — how many change records to keep
  (default ``0`` = unlimited, per the owner's no-caps rule; a caller
  may opt into a cap by setting a positive number).

The watcher is a daemon thread: it never blocks boot and never keeps
a process alive. Detection itself never raises — a failed re-detect
leaves the last good snapshot in place and records the failure as a
change entry with ``error`` set.
"""
from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Callable
from typing import Any

from .profile import SystemProfile, detect_system_profile

__all__ = ["LiveSystemProfile", "live_profile"]

#: Snapshot keys compared to decide "what changed".
_FINGERPRINT_KEYS = (
    "detected_kind", "tuning_kind", "cloud", "detail",
)


def _fingerprint(profile: SystemProfile) -> dict[str, Any]:
    d = profile.to_dict()
    fp: dict[str, Any] = {k: d.get(k) for k in _FINGERPRINT_KEYS}
    fp["hostname"] = (d["network"] or {}).get("hostname")
    fp["cpu_model"] = (d["cpu"] or {}).get("model")
    fp["memory_total_mb"] = (d["memory"] or {}).get("total_mb")
    fp["local_ips"] = (d["network"] or {}).get("local_ips")
    fp["public_ip"] = (d["network"] or {}).get("public_ip")
    fp["battery_pct"] = (d["power"] or {}).get("battery_pct")
    fp["thermal_state"] = (d["power"] or {}).get("thermal_state")
    fp["disk_free"] = {m.get("mountpoint"): m.get("free_bytes")
                       for m in (d["disks"] or {}).get("mounts") or []}
    return fp


def _diff(old: dict[str, Any],
          new: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    changed: dict[str, tuple[Any, Any]] = {}
    for key in set(old) | set(new):
        if old.get(key) != new.get(key):
            changed[key] = (old.get(key), new.get(key))
    return changed


class LiveSystemProfile:
    """A system profile that stays live across re-detects."""

    def __init__(
            self, *,
            refresh_interval_s: float | None = None,
            history_max: int | None = None,
            detect_fn: Callable[[], SystemProfile] | None = None,
            on_change: Callable[[dict[str, tuple[Any, Any]],
                                 SystemProfile], None] | None = None,
    ) -> None:
        if refresh_interval_s is None:
            refresh_interval_s = float(
                os.environ.get("NM_SYSPROFILE_REFRESH_S", "60") or 60)
        if history_max is None:
            history_max = int(
                os.environ.get("NM_SYSPROFILE_HISTORY_MAX", "0") or 0)
        # No caps by default: 0 means unlimited history. A caller may
        # opt into a cap with a positive number; it is never imposed.
        self.refresh_interval_s = max(0.0, float(refresh_interval_s))
        self.history_max = max(0, int(history_max))
        self._detect_fn = detect_fn or detect_system_profile
        self._on_change = on_change
        self._lock = threading.Lock()
        self._profile: SystemProfile | None = None
        self._fingerprint: dict[str, Any] | None = None
        self._changes: list[dict[str, Any]] = []
        self._error: str | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # -- state ---------------------------------------------------------
    @property
    def changes(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._changes)

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._error

    def snapshot(self) -> SystemProfile:
        """Latest profile, detecting fresh on first call."""
        with self._lock:
            if self._profile is None:
                self._profile = self._detect_locked()
                self._fingerprint = _fingerprint(self._profile)
            return self._profile

    def snapshot_dict(self) -> dict[str, Any]:
        data = self.snapshot().to_dict()
        data["live"] = {
            "refresh_interval_s": self.refresh_interval_s,
            "history_max": self.history_max,
            "changes": len(self._changes),
            "watching": self._thread is not None
            and self._thread.is_alive(),
            "last_error": self._error,
        }
        return data

    # -- refresh -------------------------------------------------------
    def refresh(self) -> dict[str, tuple[Any, Any]]:
        """Force a re-detect now; returns the changed keys ({} = same)."""
        with self._lock:
            new = self._detect_locked()
            old_fp = self._fingerprint
            new_fp = _fingerprint(new)
            changed = _diff(old_fp or {}, new_fp)
            self._profile = new
            self._fingerprint = new_fp
            if changed:
                self._record_change_locked(changed)
            cb = self._on_change
        if changed and cb is not None:
            with contextlib.suppress(Exception):  # noqa: BLE001 - callback must not break us
                cb(changed, new)
        return changed

    def _record_change_locked(self, changed: dict[str, tuple[Any, Any]]
                              ) -> None:
        self._changes.append({"ts": time.time(), "changed": changed})
        if self.history_max > 0:
            while len(self._changes) > self.history_max:
                self._changes.pop(0)

    def _detect_locked(self) -> SystemProfile:
        try:
            prof = self._detect_fn()
            self._error = None
            return prof
        except Exception as exc:  # noqa: BLE001 - keep last good snapshot
            self._error = f"{type(exc).__name__}: {exc}"
            if self._profile is not None:
                return self._profile
            raise

    # -- watcher -------------------------------------------------------
    def start(self) -> LiveSystemProfile:
        """Start the background re-detect thread (no-op when the
        interval is 0 or the watcher is already running)."""
        if self.refresh_interval_s <= 0:
            return self
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._watch, name="sysprofile-watcher",
                daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None

    def _watch(self) -> None:
        while not self._stop.wait(self.refresh_interval_s):
            try:
                self.refresh()
            except Exception:  # noqa: BLE001 - watcher never dies loudly
                continue


#: Process-level live profile (started lazily by the tool/CLI when
#: they ask for the live view; never started at import time).
_live: LiveSystemProfile | None = None
_live_lock = threading.Lock()


def live_profile() -> LiveSystemProfile:
    """The process-level live profile (created once, watcher started
    on first use unless ``NM_SYSPROFILE_REFRESH_S=0``)."""
    global _live
    with _live_lock:
        if _live is None:
            _live = LiveSystemProfile().start()
        return _live
