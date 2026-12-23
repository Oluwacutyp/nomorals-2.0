"""MT5 bridge adapter — the second execution rung (shape only).

Devon's trading system executes on TWO rungs (owner's have-it-all
ruling): the Exness REST connector (``nomorals/connectors/exness.py``,
the working rung) and an MT5 bridge to a MetaTrader 5 terminal —
GoldenSwing's home turf. No MT5 terminal exists on the machines
Devon runs on today (EC2 runs the REST path; the terminal lives
with GoldenSwing's own stack, a separate product whose code is NOT
merged in), so this adapter is the honest shape of the rung:

- :func:`probe` reports whether a terminal is reachable — an
  ``MT5_TERMINAL_PATH`` setting, or an importable ``MetaTrader5``
  package. Absent both, the rung is unavailable and says why.
- :class:`MT5BridgeConnector` exposes the desk's connector protocol
  (snapshot / account details / candles / instrument conditions /
  open / close). Every method raises :class:`MT5Unavailable` with
  the probe's reason. There are NO simulated fills here and no
  fallback to another rung hidden inside: unavailability is the
  answer, and the execution engine journals it as a refusal.

When a terminal genuinely appears (the owner installs one and
points the setting at it), this module is where the real bridge
lands — the protocol below is the contract it must satisfy.

Feed validation (wave 14J): GoldenSwing (its own repo,
``Oluwacutyp/goldenswing``) owns the root-cause fix for its MT5
worker "dataframe spread absurd" failure — quarantining that
error is not a fix, there or here.  Nomorals' side of the
integration is correct units (MT5 candle ``spread`` is points,
not price — see ``finance.feed_validation.normalize_mt5_quote``,
exposed as :meth:`normalize_worker_frame`) plus honest error
surfacing: the signal engine over MT5 worker dataframes must
never die at startup because ONE symbol's frame is garbage.
:meth:`MT5BridgeConnector.start_signal_engine` routes
every symbol's frame through
``nomorals.finance.feed_validation`` — absurd spread / stale /
inverted / NaN / price-jump frames quarantine that symbol only,
the engine starts degraded-honest listing quarantined symbols with
plain reasons + retry/self-provision hints, quarantined symbols
auto-recover with hysteresis, and the owner can force-include
(override recorded).  This works on supplied worker frames even
while the execution rung itself is unavailable, and says so.

GoldenSwing supervision (wave 15): this module also carries the
adopted-supervision decision — supervised own-process with external
fallback, server/symbol config model, and fingerprint-coalesced
failure banners routed to the owner Notifier (see the GoldenSwing
section below).  The MT5 execution protocol above remains honestly
unavailable without a terminal; supervising GoldenSwing does not
pretend otherwise.
"""

from __future__ import annotations

import os
from typing import Any

__all__ = ["MT5Unavailable", "MT5BridgeConnector", "probe",
           "GoldenSwingConfig", "GoldenSwingSupervisor",
           "BannerCoalescer", "banner_fingerprint", "notifier_sink",
           "resolve_symbol"]


class MT5Unavailable(Exception):
    """The MT5 rung is not available on this machine — stated, never
    papered over with a simulated fill."""


def probe() -> dict[str, Any]:
    """Is an MT5 terminal reachable from this runtime?

    Checks, in order: the ``MT5_TERMINAL_PATH`` environment setting
    (a path that must exist), then an importable ``MetaTrader5``
    package (the official terminal binding). Returns
    ``{"available": bool, "reason": str, ...}``.
    """
    path = os.environ.get("MT5_TERMINAL_PATH", "").strip()
    if path:
        if os.path.exists(path):
            return {"available": True, "via": "MT5_TERMINAL_PATH",
                    "terminal_path": path,
                    "reason": "terminal path configured and present"}
        return {"available": False, "via": "MT5_TERMINAL_PATH",
                "terminal_path": path,
                "reason": (f"MT5_TERMINAL_PATH is set to {path!r} but "
                           f"nothing exists there")}
    try:
        import MetaTrader5  # noqa: F401 - presence probe only
    except ImportError:
        return {"available": False, "via": None,
                "reason": ("no MT5 terminal on this machine: "
                           "MT5_TERMINAL_PATH is unset and the "
                           "MetaTrader5 package is not installed — "
                           "the Exness REST rung is the working "
                           "execution home")}
    return {"available": True, "via": "MetaTrader5 package",
            "reason": "MetaTrader5 package importable"}


# ── GoldenSwing adoption: config, banner coalescing, supervision ──
#
# Decision (wave 15): ADOPT supervised own-process with external
# fallback.  In supervised mode Devon launches GoldenSwing herself
# (registered own process: restart/backoff/circuit-breaker, fenced
# kill).  In external mode GoldenSwing runs outside Devon: never
# spawned, never killed, never restarted by her — but its failure
# banners still enter through the SAME fingerprint coalescer, so
# there is no half-state where identical failure banners repeat
# unfiltered.  Owner force/reset is unlimited; supervision is
# reliability machinery only, never content/moral filtering, and
# Devon autonomy/self-provisioning is preserved (she may reconfigure
# and relaunch; the circuit only stops a crash loop paging/spinning).

import hashlib
import re
import shlex
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

_GS_MODES = ("supervised", "external", "off")


def resolve_symbol(server: str = "", requested: str = "",
                   explicit_resolved: str = "") -> str:
    """Requested symbol -> the symbol the server actually lists.

    An explicit resolved symbol is the owner's word and is never
    second-guessed.  Known server rule (live-proven): Exness lists
    gold as ``XAUUSDm`` — a config asking ``XAUUSD`` on an Exness
    server resolves to ``XAUUSDm`` instead of hanging on a symbol
    that does not exist there.  Everything else passes through
    unchanged (no invented mappings)."""
    explicit = str(explicit_resolved or "").strip()
    if explicit:
        return explicit
    symbol = str(requested or "").strip()
    if symbol.upper() == "XAUUSD" and "exness" in str(
            server or "").strip().lower():
        return "XAUUSDm"
    return symbol


@dataclass
class GoldenSwingConfig:
    """GoldenSwing integration config — no more config blindness:
    server and requested/resolved symbol are first-class, beside
    enabled/mode/command.  Defaults are OFF: nothing launches
    until the owner configures it."""

    enabled: bool = False
    mode: str = "off"  # supervised | external | off
    command: tuple = ()
    path: str = ""
    working_dir: str = ""
    server: str = ""
    symbol_requested: str = ""
    symbol_resolved: str = ""  # explicit override; "" = derive
    owner_override_unlimited: bool = True
    max_failures: int = 5
    failure_window_s: float = 600.0
    backoff_base_s: float = 2.0
    backoff_max_s: float = 300.0
    stable_after_s: float = 120.0
    banner_window_s: float = 600.0

    def __post_init__(self) -> None:
        mode = str(self.mode or "off").strip().lower()
        self.mode = mode if mode in _GS_MODES else "off"
        if isinstance(self.command, str):
            self.command = tuple(shlex.split(self.command))
        else:
            self.command = tuple(str(c) for c in (self.command or ()))

    @property
    def resolved_symbol(self) -> str:
        return resolve_symbol(self.server, self.symbol_requested,
                              self.symbol_resolved)

    def argv(self) -> list:
        if self.command:
            return list(self.command)
        path = str(self.path or "").strip()
        if not path:
            return []
        if path.endswith(".py"):
            return [sys.executable, path]
        return [path]

    def problems(self) -> list:
        out = []
        if self.enabled and self.mode == "supervised" \
                and not self.argv():
            out.append("supervised mode enabled but no command/path "
                       "configured (NM_GS_COMMAND or NM_GS_PATH)")
        if self.enabled and self.mode == "off":
            out.append("enabled but mode is off — set NM_GS_MODE to "
                       "supervised or external")
        return out

    def child_env(self, base: Mapping | None = None) -> dict:
        """Environment for a supervised launch: server + resolved
        symbol are handed over explicitly (never credentials —
        GoldenSwing reads its own)."""
        env = dict(os.environ if base is None else base)
        if self.server:
            env["NM_GS_SERVER"] = self.server
        if self.symbol_requested:
            env["NM_GS_SYMBOL_REQUESTED"] = self.symbol_requested
        if self.resolved_symbol:
            env["NM_GS_SYMBOL"] = self.resolved_symbol
            env["NM_GS_SYMBOL_RESOLVED"] = self.resolved_symbol
        return env

    def status(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled), "mode": self.mode,
            "command": list(self.command), "path": self.path,
            "argv": self.argv(), "working_dir": self.working_dir,
            "server": self.server,
            "symbol_requested": self.symbol_requested,
            "symbol_resolved": self.resolved_symbol,
            "symbol_explicit": bool(str(self.symbol_resolved).strip()),
            "owner_override_unlimited":
                bool(self.owner_override_unlimited),
            "problems": self.problems(),
        }

    @classmethod
    def from_env(cls, env: Mapping | None = None) -> "GoldenSwingConfig":
        e = os.environ if env is None else env

        def _get(*names: str) -> str:
            for name in names:
                value = str(e.get(name, "") or "").strip()
                if value:
                    return value
            return ""

        def _num(name: str, default: float) -> float:
            try:
                return float(_get(name) or default)
            except ValueError:
                return default

        enabled_raw = _get("NM_GS_ENABLED", "NM_GOLDENSWING_ENABLED")
        mode = _get("NM_GS_MODE", "NM_GOLDENSWING_MODE").lower()
        command = _get("NM_GS_COMMAND", "NM_GOLDENSWING_COMMAND")
        path = _get("NM_GS_PATH", "NM_GOLDENSWING_PATH")
        if not mode:
            mode = "supervised" if (command or path) else "off"
        enabled = enabled_raw.lower() in ("1", "true", "yes", "on") \
            if enabled_raw else mode != "off" and bool(command or path
                                                       or mode == "external")
        return cls(
            enabled=enabled, mode=mode, command=command, path=path,
            working_dir=_get("NM_GS_WORKING_DIR"),
            server=_get("NM_GS_SERVER", "NM_GOLDENSWING_SERVER",
                        "MT5_SERVER"),
            symbol_requested=_get("NM_GS_SYMBOL",
                                  "NM_GOLDENSWING_SYMBOL", "MT5_SYMBOL"),
            symbol_resolved=_get("NM_GS_SYMBOL_RESOLVED"),
            max_failures=int(_num("NM_GS_MAX_FAILURES", 5)),
            failure_window_s=_num("NM_GS_FAILURE_WINDOW_S", 600.0),
            backoff_base_s=_num("NM_GS_BACKOFF_BASE_S", 2.0),
            backoff_max_s=_num("NM_GS_BACKOFF_MAX_S", 300.0),
            stable_after_s=_num("NM_GS_STABLE_AFTER_S", 120.0),
            banner_window_s=_num("NM_GS_BANNER_WINDOW_S", 600.0),
        )


_VOLATILE = (
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f-]{27,}\b", re.I), "<uuid>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[ t]\d{2}:\d{2}(:\d{2})?\b"),
     "<ts>"),
    (re.compile(r"\b\d{2}:\d{2}:\d{2}\b"), "<time>"),
    (re.compile(r"\b0x[0-9a-f]+\b", re.I), "<hex>"),
    (re.compile(r"\bpid[= ]\d+\b", re.I), "pid <n>"),
    (re.compile(r"\b\d{6,}\b"), "<n>"),
)


def banner_fingerprint(source: str, kind: str, title: str,
                       body: str = "") -> str:
    """Stable identity of a failure banner: volatile bits (times,
    uuids, pids, long numbers) normalised away so the SAME failure
    re-firing fingerprints identically, while a different failure
    (different words/symbol/server) does not."""
    text = f"{source}\n{kind}\n{title}\n{body}".lower()
    for pattern, replacement in _VOLATILE:
        text = pattern.sub(replacement, text)
    text = re.sub(r"\s+", " ", text).strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def notifier_sink(notifier_or_publish: Any) -> Callable:
    """Adapt the owner Notifier (``agents/notifier.py``) — or any
    publish callable — to the coalescer sink shape.  Failure
    banners go through ``Notifier.publish`` and inherit its dedupe
    choke as a second line; the coalescer in front of it carries
    the count/first/last/recovery semantics Notifier alone lacks."""
    publish = getattr(notifier_or_publish, "publish",
                      notifier_or_publish)

    def _sink(kind: str, title: str, body: str,
              meta: dict) -> Any:
        critical = bool(meta.get("critical"))
        try:
            return publish(kind, title, body, critical=critical)
        except TypeError:
            return publish(kind, title, body)

    return _sink


class BannerCoalescer:
    """Fingerprint dedupe/coalescing for failure banners.

    First occurrence delivers immediately.  Identical repeats
    inside ``window_s`` are suppressed and counted (first/last
    kept).  When the window lapses with suppressed repeats, one
    summary delivers (count + first/last) via :meth:`flush` or the
    next repeat.  :meth:`recover` delivers one recovery notice for
    an active failure and clears it — a later identical failure is
    a fresh first occurrence.  Nothing is content-filtered: every
    distinct fingerprint delivers; only exact repeats coalesce."""

    def __init__(self, sink: Callable | None = None, *,
                 window_s: float = 600.0,
                 clock: Callable[[], float] | None = None) -> None:
        self._sink = sink
        self.window_s = float(window_s)
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._active: dict[str, dict[str, Any]] = {}
        self.delivered: list[dict[str, Any]] = []

    def _deliver(self, kind: str, title: str, body: str,
                 meta: dict) -> Any:
        record = {"kind": kind, "title": title, "body": body,
                  **meta}
        self.delivered.append(record)
        if self._sink is None:
            return {"delivered": True, "via": "recorded"}
        return self._sink(kind, title, body, meta)

    def ingest(self, source: str, kind: str, title: str,
               body: str = "", *, critical: bool = True) -> dict:
        now = float(self._clock())
        fingerprint = banner_fingerprint(source, kind, title, body)
        with self._lock:
            entry = self._active.get(fingerprint)
            if entry is None:
                self._active[fingerprint] = {
                    "fingerprint": fingerprint, "source": source,
                    "kind": kind, "title": title, "body": body,
                    "count": 1, "suppressed": 0,
                    "first_seen": now, "last_seen": now,
                    "window_start": now}
                result = self._deliver(
                    kind, title, body,
                    {"fingerprint": fingerprint, "source": source,
                     "count": 1, "first_seen": now, "last_seen": now,
                     "critical": critical, "coalesced": False})
                return {"delivered": True, "suppressed": False,
                        "fingerprint": fingerprint, "count": 1,
                        "first_seen": now, "last_seen": now,
                        "sink_result": result}
            entry["count"] += 1
            entry["last_seen"] = now
            if now - entry["window_start"] >= self.window_s:
                return self._summary(entry, now, critical=critical)
            entry["suppressed"] += 1
            return {"delivered": False, "suppressed": True,
                    "fingerprint": fingerprint,
                    "count": entry["count"],
                    "suppressed_count": entry["suppressed"],
                    "first_seen": entry["first_seen"],
                    "last_seen": now}

    def _summary(self, entry: dict, now: float, *,
                 critical: bool = True) -> dict:
        body = (f"{entry['body']}\n\nRepeated {entry['count']} times "
                f"(first {entry['first_seen']:.0f}, last "
                f"{entry['last_seen']:.0f}; identical repeats were "
                f"coalesced, fingerprint {entry['fingerprint']}).")
        result = self._deliver(
            entry["kind"], entry["title"], body,
            {"fingerprint": entry["fingerprint"],
             "source": entry["source"], "count": entry["count"],
             "first_seen": entry["first_seen"],
             "last_seen": entry["last_seen"], "critical": critical,
             "coalesced": True})
        entry["window_start"] = now
        entry["suppressed"] = 0
        return {"delivered": True, "suppressed": False,
                "coalesced_summary": True,
                "fingerprint": entry["fingerprint"],
                "count": entry["count"],
                "first_seen": entry["first_seen"],
                "last_seen": entry["last_seen"],
                "sink_result": result}

    def flush(self) -> list:
        """Deliver summaries for windows that lapsed with repeats."""
        now = float(self._clock())
        out = []
        with self._lock:
            for entry in list(self._active.values()):
                if entry["suppressed"] and now - entry[
                        "window_start"] >= self.window_s:
                    out.append(self._summary(entry, now))
        return out

    def recover(self, source: str = "", kind: str = "",
                title: str = "", body: str = "", *,
                fingerprint: str = "",
                note: str = "") -> dict:
        """One recovery notice for an active failure; clears it."""
        now = float(self._clock())
        fp = fingerprint or banner_fingerprint(source, kind, title,
                                               body)
        with self._lock:
            entry = self._active.pop(fp, None)
            if entry is None:
                return {"delivered": False, "recovered": False,
                        "fingerprint": fp,
                        "reason": "no active failure with that "
                                  "fingerprint"}
            text = (note or f"{entry['title']} — recovered.")
            text += (f"\nFailure occurred {entry['count']} time(s), "
                     f"first {entry['first_seen']:.0f}, last "
                     f"{entry['last_seen']:.0f} "
                     f"(fingerprint {fp}).")
            result = self._deliver(
                "goldenswing_recovery",
                f"Recovered: {entry['title']}", text,
                {"fingerprint": fp, "source": entry["source"],
                 "count": entry["count"],
                 "first_seen": entry["first_seen"],
                 "last_seen": entry["last_seen"],
                 "critical": False, "recovery": True})
            return {"delivered": True, "recovered": True,
                    "fingerprint": fp, "count": entry["count"],
                    "sink_result": result}

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {"window_s": self.window_s,
                    "active_failures": [
                        {k: v for k, v in e.items() if k != "body"}
                        for e in self._active.values()],
                    "delivered_count": len(self.delivered)}


class GoldenSwingSupervisor:
    """Adopted GoldenSwing supervision (supervised own-process,
    external fallback, off).  See module decision note above."""

    def __init__(self, config: GoldenSwingConfig | None = None, *,
                 registry: Any = None, spawn_fn: Callable | None = None,
                 clock: Callable[[], float] | None = None,
                 banner_sink: Callable | None = None,
                 coalescer: BannerCoalescer | None = None) -> None:
        self.config = config or GoldenSwingConfig.from_env()
        self._clock = clock or time.time
        self.coalescer = coalescer or BannerCoalescer(
            banner_sink, window_s=self.config.banner_window_s,
            clock=self._clock)
        self._registry = registry
        self._spawn_fn = spawn_fn
        self._process: Any = None
        self._state = "off" if self.config.mode == "off" else "idle"
        self._active_fingerprints: list[str] = []
        self._overrides: list[dict[str, Any]] = []
        self._monitor: threading.Thread | None = None
        self._monitor_stop = threading.Event()

    # -- process events -> coalesced banners -------------------------

    def _on_process_event(self, event: dict) -> None:
        kind = event.get("kind")
        cfg = self.config
        where = (f"server {cfg.server or '?'}, symbol "
                 f"{cfg.symbol_requested or '?'} -> "
                 f"{cfg.resolved_symbol or '?'}")
        if kind == "exited":
            out = self.coalescer.ingest(
                "goldenswing-supervised", "goldenswing_failure",
                "GoldenSwing exited unexpectedly",
                f"GoldenSwing (supervised own process, {where}) "
                f"exited with code {event.get('exit_code')} after "
                f"{event.get('ran_for_s')}s. Restart with backoff "
                f"is automatic; owner force/reset is unlimited.")
            if out["fingerprint"] not in self._active_fingerprints:
                self._active_fingerprints.append(out["fingerprint"])
        elif kind == "circuit_open":
            out = self.coalescer.ingest(
                "goldenswing-supervised", "goldenswing_circuit_open",
                "GoldenSwing circuit open — crash loop stopped",
                f"GoldenSwing ({where}) failed "
                f"{event.get('failures')} times in the window; "
                f"automatic restart is paused by the circuit-"
                f"breaker. Owner force-start/reset reopens it at "
                f"any time, without limit.")
            if out["fingerprint"] not in self._active_fingerprints:
                self._active_fingerprints.append(out["fingerprint"])
        elif kind == "started" and int(event.get("starts") or 0) > 1:
            for fp in list(self._active_fingerprints):
                self.coalescer.recover(
                    fingerprint=fp,
                    note=f"GoldenSwing restarted and is running "
                         f"again ({where}).")
            self._active_fingerprints = []

    def _build_process(self) -> Any:
        from ..core.own_processes import (SupervisedProcess,
                                          SupervisionPolicy)

        cfg = self.config
        popen_kwargs: dict[str, Any] = {"env": cfg.child_env()}
        if cfg.working_dir:
            popen_kwargs["cwd"] = cfg.working_dir
        return SupervisedProcess(
            cfg.argv(), label="goldenswing",
            spawned_by="goldenswing-supervisor",
            policy=SupervisionPolicy(
                max_failures=cfg.max_failures,
                window_s=cfg.failure_window_s,
                backoff_base_s=cfg.backoff_base_s,
                backoff_max_s=cfg.backoff_max_s,
                stable_after_s=cfg.stable_after_s),
            registry=self._registry, spawn_fn=self._spawn_fn,
            clock=self._clock, on_event=self._on_process_event,
            popen_kwargs=popen_kwargs)

    # -- control -------------------------------------------------------

    def start(self, *, force: bool = False, by: str = "",
              monitor_interval_s: float | None = None) -> dict:
        cfg = self.config
        if force:
            self._overrides.append(
                {"ts": float(self._clock()),
                 "by": str(by or "owner"), "action": "force_start",
                 "mode": cfg.mode, "enabled": cfg.enabled})
        if cfg.mode == "external" and not (
                force and cfg.argv()):
            if not cfg.enabled and not force:
                return {**self.status(), "started": False,
                        "reason": "GoldenSwing integration disabled"}
            # External fallback: observe banners, own nothing.
            self._state = "external"
            if monitor_interval_s:
                self.start_monitor(monitor_interval_s)
            return {**self.status(), "started": True,
                    "owned": False,
                    "reason": ("external mode: GoldenSwing runs "
                               "outside Devon — not spawned, not "
                               "killed, not restarted by her; its "
                               "banners are fingerprint-coalesced")}
        if cfg.mode == "off" and not force:
            return {**self.status(), "started": False,
                    "reason": "GoldenSwing mode is off"}
        if not cfg.enabled and not force:
            return {**self.status(), "started": False,
                    "reason": "GoldenSwing integration disabled"}
        if not cfg.argv():
            return {**self.status(), "started": False,
                    "reason": ("supervised launch needs a command/"
                               "path (NM_GS_COMMAND or NM_GS_PATH)")}
        if self._process is None:
            self._process = self._build_process()
        out = self._process.start(force=force, by=by)
        self._state = self._process.status()["state"]
        if monitor_interval_s:
            self.start_monitor(monitor_interval_s)
        return {**self.status(), "started": bool(out.get("started")
                                                 or out.get(
                                                     "already_running")),
                "process": out}

    def start_monitor(self, interval_s: float = 2.0) -> threading.Thread:
        """Daemon tick driver: restart checks (supervised) and
        coalesced-banner summary flushes (every mode)."""
        if self._monitor is not None and self._monitor.is_alive():
            return self._monitor
        self._monitor_stop.clear()

        def _loop() -> None:
            while not self._monitor_stop.wait(max(0.05, float(interval_s))):
                try:
                    self.tick()
                except Exception:  # noqa: BLE001 - monitor never dies
                    pass

        self._monitor = threading.Thread(
            target=_loop, name="goldenswing-supervisor", daemon=True)
        self._monitor.start()
        return self._monitor

    def stop(self, *, by: str = "") -> dict:
        self._monitor_stop.set()
        if self._process is not None:
            self._process.stop_monitor()
            out = self._process.stop(by=by)
            self._state = "stopped"
            return {**self.status(), "stopped": True, "process": out}
        # External/off: nothing owned, nothing touched (the fence).
        self._state = "stopped" if self.config.mode != "off" else "off"
        return {**self.status(), "stopped": True, "owned": False,
                "reason": "no owned GoldenSwing process to stop; "
                          "external processes are never touched"}

    def reset_circuit(self, *, by: str = "") -> dict:
        self._overrides.append(
            {"ts": float(self._clock()), "by": str(by or "owner"),
             "action": "reset_circuit"})
        if self._process is not None:
            self._process.reset_circuit(by=by)
        return self.status()

    def tick(self) -> dict:
        self.coalescer.flush()
        if self._process is not None:
            out = self._process.tick()
            self._state = out["state"]
        return self.status()

    # -- banners (both modes, same coalescing) -------------------------

    def ingest_banner(self, title: str, body: str = "", *,
                      kind: str = "goldenswing_failure",
                      source: str = "") -> dict:
        src = source or (f"goldenswing-{self.config.mode}"
                         if self.config.mode != "off"
                         else "goldenswing-external")
        out = self.coalescer.ingest(src, kind, title, body)
        if out["fingerprint"] not in self._active_fingerprints:
            self._active_fingerprints.append(out["fingerprint"])
        return out

    def report_recovery(self, title: str = "", body: str = "", *,
                        kind: str = "goldenswing_failure",
                        source: str = "", fingerprint: str = "",
                        note: str = "") -> dict:
        src = source or (f"goldenswing-{self.config.mode}"
                         if self.config.mode != "off"
                         else "goldenswing-external")
        out = self.coalescer.recover(
            src, kind, title, body, fingerprint=fingerprint,
            note=note)
        if out.get("recovered") and out["fingerprint"] in \
                self._active_fingerprints:
            self._active_fingerprints.remove(out["fingerprint"])
        return out

    # -- health ----------------------------------------------------------

    def status(self) -> dict[str, Any]:
        cfg = self.config
        process = self._process.status() if self._process else None
        state = process["state"] if process else self._state
        owned = bool(process and process.get("owned"))
        healthy: Any = (bool(process["healthy"]) if process
                        else (None if state == "external" else False))
        return {
            "goldenswing": True,
            "config": cfg.status(),
            "mode": cfg.mode, "enabled": bool(cfg.enabled),
            "state": state, "healthy": healthy, "owned": owned,
            "server": cfg.server,
            "symbol_requested": cfg.symbol_requested,
            "symbol_resolved": cfg.resolved_symbol,
            "process": process,
            "circuit_open": bool(process and process["circuit_open"]),
            "restarts": process["restarts"] if process else 0,
            "banners": self.coalescer.status(),
            "owner_overrides": list(self._overrides),
            "owner_override_unlimited":
                bool(cfg.owner_override_unlimited),
        }

    health = status


class MT5BridgeConnector:
    """Desk-protocol connector for the MT5 rung.

    Construction never raises (the execution engine must be able to
    hold the rung and report it); every protocol method raises
    :class:`MT5Unavailable` until a real terminal bridge lands.
    """

    def __init__(self, feed_engine: Any = None, *,
                 goldenswing_config: Any = None,
                 goldenswing_supervisor: Any = None,
                 banner_sink: Any = None) -> None:
        self._probe = probe()
        self._feed_engine = feed_engine
        # Construction never launches anything: config is read
        # (env by default, disabled unless configured) and the
        # supervisor only acts on an explicit start().
        self._gs_supervisor = goldenswing_supervisor or \
            GoldenSwingSupervisor(
                goldenswing_config or GoldenSwingConfig.from_env(),
                banner_sink=banner_sink)

    def _engine(self) -> Any:
        if self._feed_engine is None:
            from ..finance.feed_validation import default_engine

            self._feed_engine = default_engine()
        return self._feed_engine

    def status(self) -> dict[str, Any]:
        """The rung's honest availability report (+ feed quarantine)."""
        out: dict[str, Any] = {"rung": "mt5_bridge", **self._probe,
                               "goldenswing":
                                   self._gs_supervisor.status()}
        if self._feed_engine is not None:
            out["feed"] = self._feed_engine.status()
            out["feed_rendered"] = self._feed_engine.render_status()
        return out

    # ── signal-engine feed gate (per-symbol quarantine) ──────────

    def start_signal_engine(self, symbols: Any, *,
                            frames: Any = None,
                            provider: Any = None) -> dict[str, Any]:
        """Start the signal feed over worker frames, degraded-honest.

        Never raises for per-symbol data/provider problems: a bad
        symbol (absurd spread, stale, inverted, NaN, jump) is
        quarantined with a plain reason and the rest start.  The
        execution rung's own availability is reported alongside —
        validating frames does not pretend a terminal exists.
        """
        report = self._engine().start(
            list(symbols), frames=frames, provider=provider)
        return {**report, "rung": "mt5_bridge",
                "rung_available": self._probe.get("available"),
                "rung_reason": self._probe.get("reason")}

    def normalize_worker_frame(self, symbol: str, frame: Any, *,
                               spec: Any = None, now: Any = None) -> dict[str, Any]:
        """Worker dataframe -> correct-units quote (points->price).

        Sane XAUUSD spread=30 points becomes 0.30 price / ~1.1 bps
        and passes; only genuinely absurd-after-conversion data is
        labelled, with a plain reason.
        """
        from ..finance.feed_validation import normalize_mt5_quote

        return normalize_mt5_quote(symbol, frame, spec=spec, now=now)

    def feed_status(self) -> dict[str, Any]:
        engine = self._engine()
        return {**engine.status(),
                "rendered": engine.render_status()}

    def force_include_symbol(self, symbol: str, *,
                             by: str = "owner",
                             reason: str = "") -> dict[str, Any]:
        """Owner override: include a quarantined symbol (recorded)."""
        return self._engine().force_include(
            symbol, by=by, reason=reason)

    def retry_symbol(self, symbol: str, *, frame: Any = None,
                     provider: Any = None) -> dict[str, Any]:
        """Self-provisioning retry for one quarantined symbol."""
        return self._engine().retry(
            symbol, frame=frame, provider=provider)

    # ── GoldenSwing supervision surface ─────────────────────────

    @property
    def goldenswing(self) -> GoldenSwingSupervisor:
        return self._gs_supervisor

    def goldenswing_status(self) -> dict[str, Any]:
        return self._gs_supervisor.status()

    def goldenswing_start(self, **kw: Any) -> dict[str, Any]:
        return self._gs_supervisor.start(**kw)

    def goldenswing_stop(self, **kw: Any) -> dict[str, Any]:
        return self._gs_supervisor.stop(**kw)

    def ingest_goldenswing_banner(self, title: str, body: str = "",
                                  **kw: Any) -> dict[str, Any]:
        """External (or supervised) failure banner in — always
        fingerprint-coalesced, never relayed unfiltered."""
        return self._gs_supervisor.ingest_banner(title, body, **kw)

    def _unavailable(self) -> MT5Unavailable:
        return MT5Unavailable(
            f"MT5 bridge unavailable: {self._probe.get('reason')}")

    # ── the desk's connector protocol (all unavailable for now) ──

    def get_snapshot(self) -> dict[str, Any]:
        raise self._unavailable()

    def get_account_details(self) -> dict[str, Any]:
        raise self._unavailable()

    def get_candles(self, instrument: str, timeframe: str = "H1",
                    count: int = 200) -> list[dict[str, Any]]:
        raise self._unavailable()

    def get_instrument_condition(self, instrument: str) -> dict[str, Any]:
        raise self._unavailable()

    def open_position(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise self._unavailable()

    def close_position(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise self._unavailable()
