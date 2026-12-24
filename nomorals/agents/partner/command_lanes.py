"""Command lanes: no command ever queues behind a brain turn.

The audit this organ answers (wave-3, file evidence in the worker
report): slash commands used to ride the same queues as everything
else — a group command waited behind the group's running brain turn
(actor-per-group FIFO), a DM command waited behind its (chat, sender)
lane's running turn (bounded overtake only jumps *queued* turns), a
non-owner deterministic command had no overtake at all outside
``/help|/ping|/list``, and the pool fallback serialised a whole chat
behind one pump.  A deterministic ``/status`` therefore waited on
provider latency it never needed.

The department model, as an executor pair:

* **Fast department** — deterministic commands (derived standalone /
  brain-admin kinds from ``brain_dispatch``; the derivation is the
  existing needs-brain classification, never a pasted list) run on
  their own pool.  Group turns, missions, scheduler jobs and brain
  turns live on other pools and *cannot occupy these workers*, so a
  deterministic command never waits behind their backlog.
* **Brain department** — needs-brain / brain-adjacent commands run on
  a second dedicated pool: they still get the full brain pass inside
  the handler (the lane changes scheduling, never semantics, depth
  or features), and group/mission saturation cannot starve them.
  Aging inside the lane means a queued brain command steadily gains
  priority — delayed under load, never starved forever.
* **Owner reserve** — in each department the owner rides
  ``INTERACTIVE`` and non-owner work is submitted at ``BACKGROUND``
  priority *inside that department's executor*, which is exactly the
  shape ``core.lanes`` reserves workers for: non-owner work may
  never occupy the last ``reserve`` workers, so an owner command
  always finds a free department worker even when every other
  worker is saturated.  The owner lane is unbounded (no artificial
  limit on the owner).
* **Per-resource ordering** — commands sharing a key (default: the
  conversation; an explicit ``resource`` narrows it) run FIFO and
  never overlap; different keys run in parallel.  Command-vs-command
  order inside one conversation is preserved; a deterministic or
  owner command overtaking an earlier *chat* turn is the point of
  the lane (intake already recorded that turn in arrival order, so
  context is never lost).
* **Profile-aware width, never profile-reduced capability** —
  pool widths/reserves size from ``core.runtune.RuntimeTune``
  (termux/mobile/embedded/vps/pc/workstation) plus any sizing
  envelope / live signals the tune carries (consumed defensively
  via ``getattr``; absent fields fall back to the tune's current
  fields).  A small profile shrinks the *brain/background width*
  first and never the owner reserve (floor >= 1 whenever the pool
  has >= 2 workers) and never the command surface: every command,
  full depth, on every profile.  Speed comes from architecture —
  separate departments, parallelism, reserve, aging — not from
  designing down.  Explicit owner/env override always wins.

Standalone: ``python -m nomorals.agents.partner.command_lanes``
runs the saturation self-proof (slow group/mission/brain backlog on
separate pools, deterministic + owner latency measured) at a small
(termux) and a large (workstation) tune and prints the numbers.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any, Callable

from ...core.lanes import BACKGROUND, INTERACTIVE, PriorityLaneExecutor
from ...core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "CommandLaneDispatcher", "CommandLaneSizing", "command_lane_sizing",
    "classify_command_lane", "DETERMINISTIC", "BRAIN",
]

DETERMINISTIC = "deterministic"
BRAIN = "brain"

#: brain_dispatch modes that need no model: the handler's reply is
#: built deterministically (standalone) or is brain-admin control
#: plane that must run with no brain up.
_DETERMINISTIC_MODES = frozenset({"standalone", "brain_admin"})


# ── classification (derived, cached per dispatch-chain mtime) ──────

_CLASSIFY_CACHE: dict[str, str] = {}
_CLASSIFY_MTIME: float | None = None
_CLASSIFY_LOCK = threading.Lock()
# Wave 44: last mtime recheck (monotonic).  Classification is on
# every command submit; stat()-ing runtime.py + taking the lock
# per command serialised the fast lane on filesystem metadata.
# The cache is revalidated at most once a second — a runtime.py
# edit is picked up within that bound, commands never pay a
# syscall on the hot path.
_CLASSIFY_CHECKED_AT: float = 0.0


def classify_command_lane(kind: str, *, registry: Any = None) -> str:
    """``DETERMINISTIC`` or ``BRAIN`` for a slash-command kind.

    Derived live from ``brain_dispatch`` (kind -> handler parsed
    from the dispatch chain, handler classified by the needs-brain
    rule) — the same derivation the brain gate uses, so lane and
    gate can never disagree about what needs a brain.  Unknown
    kinds fail closed to the brain department (they still run, in
    full; they just don't claim the fast lane unproven).  Cached
    per runtime.py mtime: classification walks handler source, and
    no command should pay that twice.  The cache holds only the
    scheduling lane — the handler itself, its brain pass and the
    living-learning promotion inside ``consult_brain`` are untouched.
    """
    global _CLASSIFY_MTIME, _CLASSIFY_CHECKED_AT
    kind = str(kind or "").strip().lower()
    if not kind:
        return BRAIN
    # Fast path: cached verdict, revalidation still fresh.  Dict
    # get is atomic under the GIL; a racing clear just falls
    # through to the locked path below.
    if time.monotonic() - _CLASSIFY_CHECKED_AT < 1.0:
        cached = _CLASSIFY_CACHE.get(kind)
        if cached is not None:
            return cached
    try:
        from pathlib import Path
        mtime = (Path(__file__).resolve().parent / "runtime.py") \
            .stat().st_mtime
    except OSError:
        mtime = None
    with _CLASSIFY_LOCK:
        _CLASSIFY_CHECKED_AT = time.monotonic()
        if mtime != _CLASSIFY_MTIME:
            _CLASSIFY_CACHE.clear()
            _CLASSIFY_MTIME = mtime
        cached = _CLASSIFY_CACHE.get(kind)
        if cached is not None:
            return cached
    lane = BRAIN
    try:
        from .brain_dispatch import (
            classify_command, dispatch_kind_handlers, resolve_handler)
        handler_name = dispatch_kind_handlers().get(kind, "")
        if handler_name:
            handler = resolve_handler(handler_name)
            decision = classify_command(kind, handler, registry=registry)
            lane = DETERMINISTIC if decision.mode in _DETERMINISTIC_MODES \
                else BRAIN
    except Exception:  # noqa: BLE001 - classification never breaks dispatch
        _log.debug("command lane classify failed for %r", kind,
                   exc_info=True)
        lane = BRAIN
    with _CLASSIFY_LOCK:
        if len(_CLASSIFY_CACHE) > 4096:
            _CLASSIFY_CACHE.clear()
        _CLASSIFY_CACHE[kind] = lane
    return lane


# ── profile-aware sizing ────────────────────────────────────────────

@dataclass(frozen=True)
class CommandLaneSizing:
    """Widths for the two command departments + provenance."""

    fast_workers: int
    fast_reserve: int
    brain_workers: int
    brain_reserve: int
    aging_s: float
    profile_kind: str = "pc"
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fast_workers": self.fast_workers,
            "fast_reserve": self.fast_reserve,
            "brain_workers": self.brain_workers,
            "brain_reserve": self.brain_reserve,
            "aging_s": self.aging_s,
            "profile_kind": self.profile_kind,
            "notes": list(self.notes),
        }


#: kind -> (fast, fast_reserve, brain, brain_reserve, aging_s).
#: Width only — the command surface and depth are identical on
#: every row.  Small profiles shrink brain width first; the owner
#: reserve floor (>=1) is never the thing that gives.
_KIND_BASE: dict[str, tuple[int, int, int, int, float]] = {
    "embedded":    (2, 1, 2, 1, 2.0),
    "termux":      (3, 1, 2, 1, 2.0),
    "mobile":      (3, 1, 2, 1, 2.0),
    "vps":         (4, 1, 3, 1, 3.0),
    "pc":          (6, 2, 4, 1, 5.0),
    "workstation": (12, 2, 8, 2, 5.0),
}


def _env_int(env: Any, name: str) -> int | None:
    raw = str(env.get(name, "") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _envelope_value(tune: Any, *names: str) -> Any:
    """Read a sizing-envelope / live-signal field defensively.

    The envelope API is landing in ``core.runtune`` concurrently;
    consume whatever shape is present — a ``sizing_envelope()`` /
    ``envelope()`` callable, an ``envelope``/``sizing`` dict or
    object, or a direct attribute — and treat absence as "not
    provided", never as an error and never as a hard dependency.
    """
    if tune is None:
        return None
    for name in names:
        value = getattr(tune, name, None)
        if value is not None and not callable(value):
            return value
    for holder_name in ("sizing", "sizing_envelope", "envelope",
                        "live", "live_signals", "signals"):
        holder = getattr(tune, holder_name, None)
        if holder is None:
            continue
        try:
            if callable(holder):
                holder = holder()
        except Exception:  # noqa: BLE001 - advisory signals only
            continue
        if holder is None:
            continue
        for name in names:
            if isinstance(holder, dict):
                if holder.get(name) is not None:
                    return holder[name]
            elif getattr(holder, name, None) is not None:
                return getattr(holder, name)
    return None


def command_lane_sizing(tune: Any = None, *, settings: Any = None,
                        env: Any = None) -> CommandLaneSizing:
    """Size the command departments from a RuntimeTune.

    Resolution per knob, first wins: explicit env
    (``NM_COMMAND_FAST_WORKERS`` / ``NM_COMMAND_BRAIN_WORKERS`` /
    ``NM_COMMAND_OWNER_RESERVE``) → explicit settings
    (``runtime.command_fast_workers`` etc.) → tune sizing envelope
    (when present) → profile-kind base scaled by the tune's live
    fields (threads, parallel chats, memory pressure, load).
    Live pressure shrinks brain width only — never the fast lane,
    never the owner reserve, never the command surface.
    """
    env = os.environ if env is None else env
    notes: list[str] = []
    profile = getattr(tune, "profile", None)
    kind = str(getattr(profile, "kind", "") or
               _envelope_value(tune, "profile_kind", "kind") or "pc")
    kind = kind.strip().lower()
    if kind not in _KIND_BASE:
        kind = "pc"
    fast, fast_reserve, brain, brain_reserve, aging = _KIND_BASE[kind]
    notes.append(f"base={kind} fast={fast} brain={brain}")

    # Scale up on big machines from the tune's own fields: a
    # workstation tune with many threads / parallel chats earns a
    # wider fast department; a small tune never drops below base.
    threads = getattr(tune, "threads", None)
    chats = getattr(tune, "max_parallel_chats", None)
    _has_envelope_width = _envelope_value(
        tune, "command_fast_lane_width") is not None
    if not _has_envelope_width and isinstance(threads, (int, float)) \
            and threads >= 24:
        fast = max(fast, min(16, int(threads) // 2))
        brain = max(brain, min(12, int(threads) // 3))
        notes.append(f"scaled up from threads={int(threads)}")
    if not _has_envelope_width and isinstance(chats, (int, float)) \
            and chats > 4:
        fast = max(fast, min(16, int(chats) * 2))
        notes.append(f"scaled up from max_parallel_chats={int(chats)}")

    # Envelope values (core.runtune SizingEnvelope, consumed
    # defensively): command_fast_lane_width is the parallel
    # deterministic width; the owner reserve rides on top of it so
    # deterministic work can never occupy the owner's worker.
    # Brain width scales with the envelope scale factor (capped);
    # aging comes from the envelope.  Capability is invariant —
    # only scheduling width adapts.
    reserve_env = _envelope_value(
        tune, "owner_reserve", "lane_interactive_reserve",
        "command_owner_reserve", "interactive_reserve")
    if isinstance(reserve_env, (int, float)) and reserve_env > 0:
        fast_reserve = brain_reserve = int(reserve_env)
        notes.append(f"reserve={int(reserve_env)} (tune envelope)")
    width_env = _envelope_value(
        tune, "command_fast_lane_width", "command_fast_workers",
        "fast_lane_workers", "command_workers")
    if isinstance(width_env, (int, float)) and width_env > 0:
        fast = int(width_env) + fast_reserve
        notes.append(
            f"fast={fast} (command_fast_lane_width={int(width_env)}"
            f" + owner reserve {fast_reserve}, tune envelope)")
    brain_env = _envelope_value(
        tune, "command_brain_workers", "brain_lane_workers")
    if isinstance(brain_env, (int, float)) and brain_env > 0:
        brain = int(brain_env)
        notes.append(f"brain={brain} (tune envelope)")
    else:
        scale = _envelope_value(tune, "scale_factor")
        if isinstance(scale, (int, float)) and scale > 1.0:
            brain = max(brain, min(12, round(brain * float(scale))))
            notes.append(f"brain scaled by envelope x{scale:.2f}")
    aging_env = _envelope_value(tune, "aging_s")
    if isinstance(aging_env, (int, float)) and aging_env > 0:
        aging = float(aging_env)

    # Live pressure: shrink background/brain width, never command
    # or owner reserve.  Signals consumed defensively.
    pressure = str(getattr(tune, "memory_pressure", "") or
                   _envelope_value(tune, "memory_pressure") or "")
    load = _envelope_value(tune, "cpu_load", "load", "load_fraction",
                           "load_per_cpu")
    env_pressure = str(_envelope_value(tune, "pressure") or "")
    if env_pressure in ("moderate", "heavy") \
            and kind in ("vps", "pc", "workstation"):
        brain = max(2, brain - 1)
        notes.append(f"live pressure={env_pressure}: brain width -1 "
                     "(fast/reserve untouched)")
    if pressure == "aggressive" and kind in ("vps", "pc", "workstation"):
        brain = max(2, brain - 1)
        notes.append("memory_pressure=aggressive: brain width -1 "
                     "(fast/reserve untouched)")
    if isinstance(load, (int, float)) and load > 0.9:
        brain = max(2, brain - 1)
        aging = min(aging, 2.0)
        notes.append(f"live load={load:.2f}: brain width -1, "
                     "aging tightened (fast/reserve untouched)")

    # Explicit settings, then env — owner override always wins.
    runtime_cfg = getattr(settings, "runtime", None)
    for attr, label in (("command_fast_workers", "fast"),
                        ("command_brain_workers", "brain"),
                        ("command_owner_reserve", "reserve")):
        value = getattr(runtime_cfg, attr, None)
        if isinstance(value, (int, float)) and value > 0:
            if label == "fast":
                fast = int(value)
            elif label == "brain":
                brain = int(value)
            else:
                fast_reserve = brain_reserve = int(value)
            notes.append(f"{label}={int(value)} (settings runtime.{attr})")
    width_override = _env_int(env, "NM_COMMAND_FAST_LANE_WIDTH")
    if width_override is not None and width_override > 0:
        fast = width_override + fast_reserve
        notes.append(f"fast={fast} (env NM_COMMAND_FAST_LANE_WIDTH="
                     f"{width_override} + reserve {fast_reserve})")
    for name, label in (("NM_COMMAND_FAST_WORKERS", "fast"),
                        ("NM_COMMAND_BRAIN_WORKERS", "brain"),
                        ("NM_COMMAND_OWNER_RESERVE", "reserve")):
        value = _env_int(env, name)
        if value is not None and value > 0:
            if label == "fast":
                fast = value
            elif label == "brain":
                brain = value
            else:
                fast_reserve = brain_reserve = value
            notes.append(f"{label}={value} (env {name})")

    # Floors: reserve >= 1 whenever the pool can hold one; fast
    # floor 2 (one reserve + one deterministic worker) unless the
    # owner explicitly overrode the width above.
    fast = max(1, fast)
    brain = max(1, brain)
    fast_reserve = max(1, fast_reserve) if fast >= 2 else 0
    brain_reserve = max(1, brain_reserve) if brain >= 2 else 0
    fast_reserve = min(fast_reserve, fast - 1) if fast >= 2 else 0
    brain_reserve = min(brain_reserve, brain - 1) if brain >= 2 else 0
    # The envelope reserve sizes the big lane pool; in the smaller
    # brain department cap it at a quarter of the pool (floor 1) so
    # fair brain throughput is never halved by the reserve.
    if brain >= 2:
        brain_reserve = min(brain_reserve, max(1, brain // 4))
    return CommandLaneSizing(
        fast_workers=fast, fast_reserve=fast_reserve,
        brain_workers=brain, brain_reserve=brain_reserve,
        aging_s=aging, profile_kind=kind, notes=tuple(notes))


def sizing_from_settings(settings: Any) -> CommandLaneSizing:
    """Build the tune (``core.runtune.build_tune``) and size from it.

    A tune already stashed on ``settings``/context extras by the
    caller is preferred by the runtime; this is the direct path.
    Fail-open: any tune failure sizes from the pc base rather than
    breaking command dispatch.
    """
    tune = None
    try:
        from ...core.runtune import build_tune
        tune = build_tune(settings)
    except Exception:  # noqa: BLE001 - sizing never breaks dispatch
        _log.debug("build_tune failed; pc-base command sizing",
                   exc_info=True)
    return command_lane_sizing(tune, settings=settings)


# ── the dispatcher ──────────────────────────────────────────────────

class CommandLaneDispatcher:
    """Two command departments on ``core.lanes`` executors.

    ``submit(fn, kind=..., owner=..., chat_key=..., resource=...)``
    routes by derived lane: deterministic → fast department,
    needs-brain → brain department; owner → INTERACTIVE with the
    reserve guarantee in whichever department the command belongs
    to.  ``lane=`` overrides classification (CLI dispatch, tests).
    """

    def __init__(self, sizing: CommandLaneSizing | None = None, *,
                 settings: Any = None, tune: Any = None) -> None:
        if sizing is None:
            sizing = (command_lane_sizing(tune, settings=settings)
                      if tune is not None
                      else sizing_from_settings(settings))
        self.sizing = sizing
        self._fast = PriorityLaneExecutor(
            workers=sizing.fast_workers,
            interactive_reserve=sizing.fast_reserve,
            aging_s=sizing.aging_s, thread_name_prefix="nm-cmd-fast",
            # Deterministic commands: local state/db/io mix, short;
            # honest unknown (observed), per-job work_kind can route.
            work_kind="unknown")
        self._brain = PriorityLaneExecutor(
            workers=sizing.brain_workers,
            interactive_reserve=sizing.brain_reserve,
            aging_s=sizing.aging_s, thread_name_prefix="nm-cmd-brain",
            work_kind="io")  # brain turns wait on model/network
        self._counts = {DETERMINISTIC: 0, BRAIN: 0, "owner": 0}
        self._counts_lock = threading.Lock()
        self._shutdown = False

    def submit(self, fn: Callable[..., Any], *args: Any,
               kind: str = "", lane: str | None = None,
               owner: bool = False, chat_key: str = "",
               resource: str = "", registry: Any = None,
               work_kind: str = "", **kwargs: Any) -> Future:
        """Queue one command; returns its Future.

        Ordering key: explicit ``resource`` wins, else the
        conversation (``chat_key``), else unkeyed (fully parallel).
        Same key = FIFO serial inside its department; the owner
        reserve and the fast/brain split hold regardless of key.
        """
        if lane is None:
            lane = classify_command_lane(kind, registry=registry)
        executor = self._fast if lane == DETERMINISTIC else self._brain
        # Non-owner work rides BACKGROUND *inside its department*:
        # that is the priority core.lanes reserves workers against,
        # so the owner (INTERACTIVE) always finds a free worker.
        # Aging lifts queued work toward interactive over time, so
        # non-owner commands are delayed under load, never starved.
        priority = INTERACTIVE if owner else BACKGROUND
        if resource:
            key: str | None = f"res:{resource}"
        elif chat_key:
            key = f"chat:{chat_key}"
        else:
            key = None
        with self._counts_lock:
            self._counts[lane] = self._counts.get(lane, 0) + 1
            if owner:
                self._counts["owner"] += 1
        return executor.submit(fn, *args, priority=priority, key=key,
                               work_kind=work_kind, **kwargs)

    def run(self, fn: Callable[..., Any], *args: Any,
            timeout: float | None = None, **submit_kwargs: Any) -> Any:
        """Submit and wait — the synchronous caller shape."""
        return self.submit(fn, *args, **submit_kwargs).result(
            timeout=timeout)

    def stats(self) -> dict[str, Any]:
        with self._counts_lock:
            counts = dict(self._counts)
        return {"sizing": self.sizing.to_dict(), "submitted": counts,
                "fast": self._fast.stats(), "brain": self._brain.stats()}

    def shutdown(self, wait: bool = True) -> None:
        if self._shutdown:
            return
        self._shutdown = True
        self._fast.shutdown(wait=wait)
        self._brain.shutdown(wait=wait)

    def __enter__(self) -> "CommandLaneDispatcher":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


# ── standalone saturation proof ─────────────────────────────────────

def _saturation_proof(kind: str) -> dict[str, Any]:
    """Saturate group/mission/brain pools; measure command latency.

    Baseline = the old shape: the deterministic command queued in
    the same serial lane behind slow turns.  Lanes = this organ.
    """
    from types import SimpleNamespace

    from ...core.profile import EnvironmentProfile
    from ...core.runtune import build_tune

    profile = EnvironmentProfile(
        kind=kind, min_vcpus=1, target_vcpus=2, max_vcpus=4,
        cpu=4 if kind == "termux" else 32,
        memory_mb=4096 if kind == "termux" else 65536,
        detail=f"{kind} proof profile")
    from ...core.config import Settings
    settings = Settings()
    try:
        from ...core.profile import LiveSignals
        tune = build_tune(settings, profile=profile,
                          live=LiveSignals(pressure="none"),
                          environ={})
    except Exception:  # noqa: BLE001 - proof falls back to kind base
        tune = SimpleNamespace(profile=profile, threads=4,
                               max_parallel_chats=2,
                               memory_pressure="aggressive")
    sizing = command_lane_sizing(tune, settings=settings, env={})

    slow_s = 0.30
    # Baseline: one serial queue, slow turns ahead of the command.
    baseline_start = time.monotonic()
    for _ in range(6):
        time.sleep(slow_s / 6)  # 6 queued turns, compressed proof
    baseline_s = time.monotonic() - baseline_start

    # Saturation: group + mission + brain-turn pools fully busy
    # with slow work that is NOT command work.
    backlog = PriorityLaneExecutor(
        workers=6, interactive_reserve=0, thread_name_prefix="proof-bg",
        work_kind="io")  # proof backlog sleeps (io physics)
    release = threading.Event()
    for _ in range(24):
        backlog.submit(lambda: release.wait(5), priority=BACKGROUND)
    time.sleep(0.05)  # let the backlog occupy its workers

    latencies: dict[str, float] = {}
    with CommandLaneDispatcher(sizing) as dispatcher:
        # Saturate the brain department with slow brain commands too.
        for i in range(sizing.brain_workers * 3):
            dispatcher.submit(lambda: time.sleep(slow_s),
                              lane=BRAIN, chat_key=f"brain-{i}")
        time.sleep(0.05)
        # Deterministic command while group/mission backlog and the
        # whole brain department are saturated: its own department
        # is free, so it answers immediately.
        start = time.monotonic()
        dispatcher.run(lambda: "ok", timeout=10, lane=DETERMINISTIC,
                       chat_key="proof-det")
        latencies["deterministic"] = time.monotonic() - start
        # Now saturate the fast department's non-owner slots with
        # slow deterministic handlers from other conversations; the
        # owner reserve must still answer instantly.
        for i in range(sizing.fast_workers * 2):
            dispatcher.submit(lambda: time.sleep(slow_s),
                              lane=DETERMINISTIC, chat_key=f"det-{i}")
        time.sleep(0.05)
        for label, kwargs in (
                ("owner_deterministic",
                 dict(lane=DETERMINISTIC, owner=True,
                      chat_key="proof-owner")),
                ("owner_brain", dict(lane=BRAIN, owner=True,
                                     chat_key="proof-owner-brain")),
                ("brain", dict(lane=BRAIN, chat_key="proof-brain"))):
            start = time.monotonic()
            dispatcher.run(lambda: "ok", timeout=10, **kwargs)
            latencies[label] = time.monotonic() - start
    release.set()
    backlog.shutdown(wait=False)
    return {"profile": kind, "sizing": sizing.to_dict(),
            "baseline_queued_s": round(baseline_s, 3),
            "latency_ms": {k: round(v * 1000, 1)
                           for k, v in latencies.items()}}


def _self_proof() -> int:
    for kind in ("termux", "workstation"):
        result = _saturation_proof(kind)
        print(f"command-lanes proof [{kind}]: sizing="
              f"fast{result['sizing']['fast_workers']}"
              f"/reserve{result['sizing']['fast_reserve']} "
              f"brain{result['sizing']['brain_workers']}"
              f"/reserve{result['sizing']['brain_reserve']} "
              f"baseline_queued={result['baseline_queued_s']}s "
              f"latency_ms={result['latency_ms']}")
        assert result["latency_ms"]["deterministic"] < 100, result
        assert result["latency_ms"]["owner_deterministic"] < 100, result
        assert result["latency_ms"]["owner_brain"] < 100, result
    print("command-lanes self-proof OK: owner + deterministic "
          "commands answer in <100ms while group/mission/brain "
          "backlog saturates its own pools, at termux and "
          "workstation tunes alike")
    return 0


if __name__ == "__main__":
    raise SystemExit(_self_proof())
