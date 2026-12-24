"""Energy ingest polling loop (Wave 28).

Wave 27 built the ledger (kWh integration, tariffs, anomalies, shed
plans) but nothing fed it: WeMo Insight ``current_power_mw`` and
Z-Wave meter watts were readable raw state and no loop sampled them.
This poller closes that:

* one sweep reads every registry device's best route (reads are open;
  the control gate is never consulted for a read), extracts watts from
  the explicit power keys backends publish, and records into the
  ledger under the registry uid + room, so per-device/room/home
  aggregation just works;
* a device with no power key is *skipped by name*, a failing read is a
  named error entry — one dead plug never kills the sweep, and an
  all-fail sweep is reported as such, never as zero watts;
* :meth:`EnergyPoller.run` is the loop: injected clock + sleeper +
  stop event, exponential backoff (capped) when every metered read
  fails, immediate reset on any success.  Tests drive it with a fake
  backend and a fake sleeper — no sockets, no real sleeping.
* critical loads (fridge/medical/network — registry group
  ``critical``, state flag, or freezer/medical type) are marked on
  ingest so load-shed plans protect them without extra wiring.
"""

from __future__ import annotations

import threading
import time
from typing import Any

__all__ = ["EnergyPoller", "extract_watts"]

#: Explicit watt keys, in preference order.  Bare ``power`` is *not*
#: read: its unit is backend-ambiguous (W vs mW vs %), and guessing a
#: unit corrupts the ledger silently.
_WATT_KEYS = ("power_w", "watts", "current_power_w", "power_watts")
_MILLIWATT_KEYS = ("current_power_mw", "power_mw")
_CRITICAL_TYPES = frozenset({"freezer", "fridge", "refrigerator",
                             "medical"})


def extract_watts(state: dict[str, Any]) -> float | None:
    """Watts from a backend state dict, or ``None`` when the device
    publishes no meter reading (a lamp is not a 0 W meter)."""
    for key in _WATT_KEYS:
        value = state.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return max(0.0, float(value))
    for key in _MILLIWATT_KEYS:
        value = state.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return max(0.0, float(value) / 1000.0)
    return None


class EnergyPoller:
    """Samples metered devices into an :class:`EnergyLedger`."""

    def __init__(self, hub: Any, *, interval_s: float = 60.0,
                 clock: Any = None, sleeper: Any = None,
                 max_backoff_s: float = 900.0) -> None:
        self._hub = hub
        self.interval_s = max(1.0, float(interval_s))
        self.max_backoff_s = max(self.interval_s, float(max_backoff_s))
        self._clock = clock or time.time
        self._sleeper = sleeper
        self.polls = 0
        self.samples = 0
        self.last_report: dict[str, Any] | None = None
        self._backoff_s = 0.0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # ── one sweep ────────────────────────────────────────────────────
    def poll_once(self, *, now: float | None = None) -> dict[str, Any]:
        now = self._clock() if now is None else now
        sampled: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        errors: dict[str, str] = {}
        for record in self._hub.registry.all():
            route = record.best_route()  # reads open: no gate consult
            if route is None:
                skipped.append({"uid": record.uid, "reason": "no_route"})
                continue
            backend = self._hub.backends.get(route.backend)
            if backend is None:
                errors[record.uid] = (
                    f"route backend {route.backend!r} not attached")
                continue
            try:
                state = backend.read_state(route.device_id)
            except Exception as exc:  # named, sweep continues
                errors[record.uid] = f"{type(exc).__name__}: {exc}"
                continue
            record.state.update(state)
            record.last_seen = now
            watts = extract_watts(state)
            if watts is None:
                skipped.append({"uid": record.uid,
                                "reason": "no_meter_reading"})
                continue
            critical = bool(
                state.get("critical") or "critical" in record.groups
                or record.device_type.lower() in _CRITICAL_TYPES)
            self._hub.energy.record(
                record.uid, watts, now=now, room=record.room,
                critical=critical)
            sampled.append({"uid": record.uid, "name": record.name,
                            "room": record.room, "watts": watts,
                            "critical": critical})
        self.polls += 1
        self.samples += len(sampled)
        report = {"at": now, "sampled": sampled, "skipped": skipped,
                  "errors": errors,
                  "total_watts": round(
                      sum(s["watts"] for s in sampled), 3),
                  "all_failed": bool(errors) and not sampled}
        self.last_report = report
        return report

    # ── the loop ─────────────────────────────────────────────────────
    def run(self, *, cycles: int | None = None,
            stop_event: threading.Event | None = None
            ) -> dict[str, Any]:
        """Poll → sleep → repeat.  ``cycles`` bounds it (tests, CLI
        one-shots); otherwise runs until ``stop_event``/``stop()``.
        All-fail sweeps back off exponentially to ``max_backoff_s``;
        any sampled device resets to the plain interval."""
        stop = stop_event or self._stop
        done = 0
        while cycles is None or done < cycles:
            if stop.is_set():
                break
            report = self.poll_once()
            done += 1
            if cycles is not None and done >= cycles:
                break
            if report["all_failed"]:
                self._backoff_s = min(
                    self.max_backoff_s,
                    self._backoff_s * 2 if self._backoff_s
                    else self.interval_s * 2)
                wait = self._backoff_s
            else:
                self._backoff_s = 0.0
                wait = self.interval_s
            if self._sleeper is not None:
                self._sleeper(wait)
            elif stop.wait(wait):  # interruptible by stop()
                break
        return self.status()

    def start(self) -> dict[str, Any]:
        """Background thread (daemon); idempotent while running."""
        if self._thread is not None and self._thread.is_alive():
            return {**self.status(), "already_running": True}
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self.run, kwargs={"stop_event": self._stop},
            name="home-energy-poll", daemon=True)
        self._thread.start()
        return self.status()

    def stop(self, *, timeout_s: float = 5.0) -> dict[str, Any]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout_s)
        return self.status()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def status(self) -> dict[str, Any]:
        return {"running": self.running, "interval_s": self.interval_s,
                "polls": self.polls, "samples": self.samples,
                "backoff_s": self._backoff_s,
                "last_report": self.last_report}
