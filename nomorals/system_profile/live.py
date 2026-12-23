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

Corporation depth: reads never block behind a scan (detection runs
outside the lock; snapshot serves the last good profile while a
refresh is in flight), concurrent refreshes coalesce single-flight
instead of queueing duplicate scans, the watcher backs off
exponentially after failures and recovers on success
(supervision), and every refresh outcome — success AND failure —
records into department learning with latency metrics.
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


def _env_float(name: str, default: float) -> float:
    """Owner env float, fail-open: a typo must not kill the watcher."""
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    """Owner env int, fail-open: a typo must not kill the watcher."""
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default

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


#: Jitter floors: disk free space and battery % move constantly in
#: normal operation. Reporting every wobble as "change" spammed the
#: change history and fired on_change every poll, burying real moves
#: (kind/hostname/IP). Below these deltas it is jitter, not change;
#: owner env can tighten/loosen (0 = report every wobble).
def _disk_jitter_bytes() -> float:
    return max(0.0, _env_float("NM_SYSPROFILE_DISK_JITTER_MB", 256.0)) \
        * 1024 * 1024


def _battery_jitter_pct() -> float:
    return max(0.0, _env_float("NM_SYSPROFILE_BATTERY_JITTER_PCT", 2.0))


def _diff(old: dict[str, Any],
          new: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    changed: dict[str, tuple[Any, Any]] = {}
    for key in set(old) | set(new):
        before, after = old.get(key), new.get(key)
        if before == after:
            continue
        if key == "disk_free" and isinstance(before, dict) \
                and isinstance(after, dict) \
                and set(before) == set(after):
            floor = _disk_jitter_bytes()
            if floor and all(
                    isinstance(before[m], (int, float))
                    and isinstance(after[m], (int, float))
                    and abs(after[m] - before[m]) < floor
                    for m in before):
                continue  # free-space jitter, not a change
        if key == "battery_pct" and isinstance(before, (int, float)) \
                and isinstance(after, (int, float)):
            floor = _battery_jitter_pct()
            if floor and abs(after - before) < floor:
                continue  # battery wobble, not a change
        changed[key] = (before, after)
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
            refresh_interval_s = _env_float(
                "NM_SYSPROFILE_REFRESH_S", 60.0)
        if history_max is None:
            history_max = _env_int("NM_SYSPROFILE_HISTORY_MAX", 0)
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
        self._refreshing = False
        self._refresh_done = threading.Event()
        self._refresh_done.set()
        self._refresh_count = 0
        self._failure_count = 0
        self._consecutive_failures = 0
        self._last_refresh_ms: float | None = None
        self._last_refresh_at: float | None = None
        self._last_changed: dict[str, tuple[Any, Any]] = {}

    # -- state ---------------------------------------------------------
    @property
    def changes(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._changes)

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._error

    def status(self) -> dict[str, Any]:
        """Watcher health/metrics without triggering a scan."""
        with self._lock:
            return {
                "watching": self._thread is not None
                and self._thread.is_alive(),
                "refresh_interval_s": self.refresh_interval_s,
                "refreshing": self._refreshing,
                "refresh_count": self._refresh_count,
                "failure_count": self._failure_count,
                "consecutive_failures": self._consecutive_failures,
                "last_error": self._error,
                "last_refresh_ms": self._last_refresh_ms,
                "last_refresh_at": self._last_refresh_at,
                "changes_recorded": len(self._changes),
                "has_snapshot": self._profile is not None,
                "detected_kind": (self._profile.detected_kind
                                  if self._profile else None),
            }

    def snapshot(self) -> SystemProfile:
        """Latest profile, detecting fresh on first call.

        Never blocks behind an in-flight refresh: once a snapshot
        exists it is served immediately (honestly stale until the
        refresh lands) — owner-interactive reads never queue
        behind background scans.
        """
        with self._lock:
            profile = self._profile
        if profile is not None:
            return profile
        # First call single-flight: concurrent first readers share
        # one detect instead of stampeding duplicate scans (the old
        # shape let every racing caller detect, last writer won —
        # possibly an older result overwriting a newer one).
        return self._first_detect()

    def _first_detect(self) -> SystemProfile:
        """Coalesced first detect; followers share the leader result."""
        with self._lock:
            if self._profile is not None:
                return self._profile
            if self._refreshing:
                done, leader = self._refresh_done, False
            else:
                self._refreshing = True
                self._refresh_done = threading.Event()
                done, leader = self._refresh_done, True
        if not leader:
            done.wait(timeout=self._follower_timeout())
            with self._lock:
                if self._profile is not None:
                    return self._profile
            return self._first_detect()
        try:
            detected = self._detect()
            with self._lock:
                if self._profile is None:
                    self._profile = detected
                    self._fingerprint = _fingerprint(detected)
                return self._profile
        finally:
            with self._lock:
                self._refreshing = False
            done.set()

    @staticmethod
    def _follower_timeout() -> float | None:
        """How long a coalesced follower waits for the leader.

        ``NM_SYSPROFILE_FOLLOWER_TIMEOUT_S`` (default 120; ``0`` =
        wait forever, owner override). A hung detector must not
        hang every reader behind it forever.
        """
        value = _env_float("NM_SYSPROFILE_FOLLOWER_TIMEOUT_S", 120.0)
        return value if value > 0 else None

    def snapshot_dict(self) -> dict[str, Any]:
        data = self.snapshot().to_dict()
        with self._lock:
            changes = len(self._changes)
            watching = self._thread is not None \
                and self._thread.is_alive()
            error = self._error
        data["live"] = {
            "refresh_interval_s": self.refresh_interval_s,
            "history_max": self.history_max,
            "changes": changes,
            "watching": watching,
            "last_error": error,
            "status": self.status(),
        }
        return data

    # -- refresh -------------------------------------------------------
    def refresh(self) -> dict[str, tuple[Any, Any]]:
        """Force a re-detect now; returns the changed keys ({} = same).

        Detection runs outside the lock (readers never block).
        Concurrent refreshes coalesce single-flight: a second
        caller waits for the in-flight scan and shares its result
        instead of queueing a duplicate scan behind it.
        """
        with self._lock:
            if self._refreshing:
                done = self._refresh_done
                leader = False
            else:
                self._refreshing = True
                self._refresh_done = threading.Event()
                done = self._refresh_done
                leader = True
        if not leader:
            if not done.wait(timeout=self._follower_timeout()):
                # Leader hung: serve the last known change set
                # (honestly stale) instead of hanging every caller.
                with self._lock:
                    return dict(self._last_changed)
            with self._lock:
                return dict(self._last_changed)
        started = time.perf_counter()
        changed: dict[str, tuple[Any, Any]] = {}
        new: SystemProfile | None = None
        error: str | None = None
        try:
            try:
                new = self._detect_fn()
            except Exception as exc:  # noqa: BLE001 — keep last good
                error = f"{type(exc).__name__}: {exc}"
                with self._lock:
                    new = self._profile
                if new is None:
                    raise
            with self._lock:
                old_fp = self._fingerprint
                new_fp = _fingerprint(new)
                changed = _diff(old_fp or {}, new_fp) if not error else {}
                self._profile = new
                self._fingerprint = new_fp
                self._error = error
                self._refresh_count += 1
                self._last_refresh_at = time.time()
                self._last_refresh_ms = round(
                    (time.perf_counter() - started) * 1000, 3)
                if error:
                    self._failure_count += 1
                    self._consecutive_failures += 1
                else:
                    self._consecutive_failures = 0
                if changed:
                    self._record_change_locked(changed)
                self._last_changed = dict(changed)
                cb = self._on_change
            self._record_learning(error, changed, started)
            if not error:
                self._record_durable_summary(new, changed)
            if changed and cb is not None:
                with contextlib.suppress(Exception):  # noqa: BLE001
                    cb(changed, new)
            return changed
        finally:
            with self._lock:
                self._refreshing = False
            done.set()

    def _record_learning(self, error: str | None,
                         changed: dict[str, Any],
                         started: float) -> None:
        from .department import record_outcome, suppress_learning

        latency = (time.perf_counter() - started) * 1000
        if error:
            record_outcome("live_refresh", False,
                           detail=f"errored: {error}",
                           latency_ms=latency)
        else:
            record_outcome(
                "live_refresh", True,
                detail=f"refreshed; {len(changed)} key(s) changed",
                latency_ms=latency)
        _ = suppress_learning  # detect fn records its own verb

    @staticmethod
    def _record_durable_summary(
            profile: SystemProfile,
            changed: dict[str, tuple[Any, Any]]) -> None:
        """Persist a privacy-minimal summary to the durable ledger."""
        try:
            from .state import record_snapshot

            d = profile.to_dict()
            record_snapshot({
                "detected_kind": profile.detected_kind,
                "tuning_kind": profile.tuning_kind,
                "cloud": profile.cloud,
                "cpu_model": (d.get("cpu") or {}).get("model"),
                "memory_total_mb": (d.get("memory") or {}).get(
                    "total_mb"),
                "gaps": len(profile.gaps()),
                "changed_keys": sorted(changed),
            })
        except Exception:  # noqa: BLE001 — state is fail-open
            pass

    def _record_change_locked(self, changed: dict[str, tuple[Any, Any]]
                              ) -> None:
        self._changes.append({"ts": time.time(), "changed": changed})
        if self.history_max > 0:
            while len(self._changes) > self.history_max:
                self._changes.pop(0)

    def _detect(self) -> SystemProfile:
        """Detect with error bookkeeping; re-raises only when no
        last-good snapshot exists to fall back on."""
        try:
            prof = self._detect_fn()
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._error = f"{type(exc).__name__}: {exc}"
                last = self._profile
            if last is not None:
                return last
            raise
        with self._lock:
            self._error = None
        return prof

    # -- watcher -------------------------------------------------------
    def start(self) -> LiveSystemProfile:
        """Start the background re-detect thread (no-op when the
        interval is 0 or the watcher is already running)."""
        if self.refresh_interval_s <= 0:
            return self
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                # Already watching (or stopping mid-scan): one
                # watcher, ever — never a duplicate.
                if self._stop.is_set():
                    self._stop.clear()  # owner restarted: keep it
                return self
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._watch, name="sysprofile-watcher",
                daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        """Stop the watcher; never orphan a still-living thread.

        The old shape dropped the thread reference after a 2s join
        even when the watcher was still alive (mid-scan), so a
        following ``start()`` spawned a second watcher and both
        refreshed forever. Now the reference is kept until the
        thread actually exits, and ``start()`` refuses to duplicate.
        """
        self._stop.set()
        with self._lock:
            thread = self._thread
        if thread is not None and thread.is_alive() \
                and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        with self._lock:
            if self._thread is thread and (
                    thread is None or not thread.is_alive()):
                self._thread = None

    def _watch(self) -> None:
        # Supervision: exponential backoff after consecutive
        # failures (interval x2^n, owner env caps the multiplier),
        # reset on success — a dead detector never hot-loops, and
        # recovery is automatic when it heals.
        try:
            max_mult = float(os.environ.get(
                "NM_SYSPROFILE_BACKOFF_MAX_MULT", "16") or 16)
        except ValueError:
            max_mult = 16.0
        while True:
            with self._lock:
                failures = self._consecutive_failures
            mult = min(max_mult, 2.0 ** failures) if failures else 1.0
            if self._stop.wait(self.refresh_interval_s * mult):
                return
            try:
                self.refresh()
            except Exception:  # noqa: BLE001 - watcher never dies loudly
                with self._lock:
                    self._consecutive_failures += 1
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
