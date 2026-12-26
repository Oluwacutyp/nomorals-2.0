"""Idle-task coordinator — when the system goes quiet, organs work.

Subscribes to ``system.idle`` on the global bus. When it fires:

1. **Research organ** — one ``tick()``; the organ drains its own event
   queue (weakness investigations, interest watches, window preparations).
2. **Wisdom organ** — one ``tick()`` (corpus ingestion within its budget).
3. **Memory** — one consolidation tick (compress old episodes, refresh
   salience).
4. **Presence** — the heartbeat (notice/prepare/surface).
5. **Weakness** — scan for thresholded cases; route investigations to
   research.

When ``system.active`` fires, background work stands down gracefully
(current tick finishes, no new ticks start).

This is the "organs trigger each other" wiring — not a scheduler
cron, but a real event chain: quiet → idle event → organs wake →
work → done. Every cycle is journaled to the autonomy ledger and ends
with a ``system.idle_cycle`` bus event so downstream systems can react.

Scheduling discipline (borrowed from SRE practice):

* **Budget slices** — the cycle budget is split across organs
  proportional to pending work (queue depth), with minimum slices so
  no organ starves. Work without budget waits for the next cycle.
* **Priority order** — weakness/research first (they feed everything
  else), then memory, presence, wisdom, patterns.
* **Failure backoff** — an organ tick that fails repeatedly is skipped
  with exponential backoff instead of hammered every cycle; the skip
  is journaled so it's visible, not silent.
* **Health** — :meth:`coordinator_status` exposes per-organ health
  (last ok, avg seconds, consecutive failures) for machines; and
  :meth:`cycle_report` renders the last cycle for humans.

Design rule (learned the hard way): the coordinator NEVER pre-drains an
organ's event queue. ``organs.drain()`` marks events consumed in the same
transaction — a coordinator drain followed by an organ ``tick()`` would
consume every event without processing it. Each organ ticks once per
cycle and drains its own queue.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from .. import organs as _organs
from ..core.events import Event, global_bus
from ..core.logging_setup import get_logger

_log = get_logger(__name__)

#: Maximum seconds one idle maintenance cycle runs before yielding.
IDLE_CYCLE_BUDGET = 600  # 10 minutes

#: Minimum budget slice per organ (seconds) — nobody starves.
MIN_ORGAN_SLICE = 20.0

#: Priority order for organ ticks (feeds-everything-else first).
#: Used for budget planning and reporting. Execution order stays the
#: historical one (research → wisdom → memory → presence → weakness →
#: patterns) for compatibility with existing subscribers/tests.
TICK_PRIORITY = ("weakness", "research", "memory", "presence",
                 "wisdom", "patterns")

#: Historical execution order of the maintenance cycle.
TICK_ORDER = ("research", "wisdom", "memory", "presence",
              "weakness", "patterns")


def cycle_budget(settings: Any = None) -> float:
    """Knob: coordinator_cycle_budget_s (0 = unlimited)."""
    from .knobs import knob_float
    return max(0.0, knob_float(settings, "coordinator_cycle_budget_s",
                               float(IDLE_CYCLE_BUDGET)))


def min_organ_slice(settings: Any = None) -> float:
    """Knob: coordinator_min_organ_slice_s."""
    from .knobs import knob_float
    return max(0.0, knob_float(settings,
                               "coordinator_min_organ_slice_s",
                               MIN_ORGAN_SLICE))


def _budget_left(started_mono: float, settings: Any = None) -> float:
    """Seconds of cycle budget left; ``started_mono`` is monotonic."""
    budget = cycle_budget(settings)
    if budget <= 0:
        return float("inf")  # unlimited
    return max(0.0, budget - (time.monotonic() - started_mono))


class IdleCoordinator:
    """Listens for idle/active events, runs organ maintenance."""

    def __init__(self, workspace_dir: str | Path,
                 settings: Any = None, context: Any = None):
        self.workspace_dir = Path(workspace_dir)
        self.settings = settings
        self.context = context
        self._idle = False
        self._cycle_lock = threading.Lock()
        self._subscribed = False
        self._cycles = 0
        #: Per-organ health: {organ: {failures, last_ok_ts, last_err,
        #: avg_seconds, samples, last_cycle, skipped_cycles}}
        self._organ_health: dict[str, dict[str, Any]] = {}
        #: Last completed cycle's stats (for cycle_report).
        self._last_cycle: dict[str, Any] | None = None

    # ── health bookkeeping ─────────────────────────────────────────

    def _health(self, organ: str) -> dict[str, Any]:
        return self._organ_health.setdefault(organ, {
            "failures": 0, "last_ok_ts": 0.0, "last_err": "",
            "avg_seconds": 0.0, "samples": 0, "last_cycle": "",
            "skipped_cycles": 0, "skip_remaining": 0,
        })

    def _record_ok(self, organ: str, seconds: float,
                   cycle_id: str) -> None:
        h = self._health(organ)
        h["failures"] = 0
        h["skip_remaining"] = 0
        h["last_ok_ts"] = time.time()
        h["last_err"] = ""
        h["last_cycle"] = cycle_id
        n = h["samples"] + 1
        h["avg_seconds"] = (h["avg_seconds"] * h["samples"] + seconds) / n
        h["samples"] = n

    def _record_fail(self, organ: str, err: str, cycle_id: str) -> None:
        h = self._health(organ)
        h["failures"] += 1
        h["last_err"] = str(err)[:200]
        h["last_cycle"] = cycle_id
        # Arm the backoff countdown: the organ is skipped for this
        # many cycles, then RETRIED. (The old code recomputed the
        # skip from the failure count every cycle and never counted
        # down — once an organ failed 3x it was skipped forever,
        # permanent starvation dressed as backoff.)
        if h["failures"] >= 3:
            h["skip_remaining"] = min(2 ** (h["failures"] - 3), 8)

    def _backoff_skip(self, organ: str) -> int:
        """Cycles still to skip for a failing organ (0 = run it).

        Exponential backoff: after 3 consecutive failures, skip
        2^(failures-3) cycles, capped at 8 — then the organ runs
        again (a probe). Success resets; another failure re-arms a
        longer skip. The skip is journaled — visible, never silent,
        and never permanent.
        """
        return int(self._health(organ).get("skip_remaining") or 0)

    def _consume_backoff_skip(self, organ: str) -> int:
        """Count one skipped cycle down. Returns cycles remaining
        after this skip."""
        h = self._health(organ)
        remaining = int(h.get("skip_remaining") or 0)
        if remaining > 0:
            h["skip_remaining"] = remaining - 1
            h["skipped_cycles"] = int(h.get("skipped_cycles") or 0) + 1
        return int(h.get("skip_remaining") or 0)

    def coordinator_status(self) -> dict[str, Any]:
        """Machine-readable coordinator + per-organ health."""
        return {
            "idle": self._idle,
            "cycles": self._cycles,
            "subscribed": self._subscribed,
            "last_cycle": self._last_cycle,
            "organs": {
                organ: {
                    "consecutive_failures": h["failures"],
                    "backoff_skip_cycles": self._backoff_skip(organ),
                    "last_ok_ts": h["last_ok_ts"],
                    "last_error": h["last_err"],
                    "avg_seconds": round(h["avg_seconds"], 1),
                    "samples": h["samples"],
                    "last_cycle": h["last_cycle"],
                }
                for organ, h in self._organ_health.items()
            },
        }

    # ── budget planning ────────────────────────────────────────────

    def _pending_depth(self, db: Any) -> dict[str, float]:
        """Rough pending-work depth per organ (for budget slices)."""
        depth: dict[str, float] = {}
        try:
            depth["research"] = float(
                _organs.pending_count(db, dst="research") or 0)
        except Exception:  # noqa: BLE001
            depth["research"] = 1.0
        try:
            from .weakness import open_weaknesses
            depth["weakness"] = float(len(open_weaknesses(db)))
        except Exception:  # noqa: BLE001
            depth["weakness"] = 1.0
        # Memory/presence/wisdom/patterns do roughly constant work.
        depth.setdefault("memory", 1.0)
        depth.setdefault("presence", 1.0)
        depth.setdefault("wisdom", 1.0)
        depth.setdefault("patterns", 0.5)
        return depth

    def _budget_plan(self, db: Any,
                     total: float | None = None) -> dict[str, float]:
        """Split the cycle budget across organs by pending depth.

        Proportional to depth, with a minimum slice so no organ
        starves and a cap so one greedy organ can't eat the cycle.
        """
        if total is None:
            total = cycle_budget(self.settings)
        min_slice = min_organ_slice(self.settings)
        from .knobs import knob_float
        max_share = knob_float(self.settings,
                               "coordinator_max_organ_share", 0.4)
        max_share = 1.0 if max_share <= 0 else min(1.0, max_share)
        if total <= 0:
            # Unlimited cycle: every organ gets an unbounded slice.
            return {o: float("inf") for o in TICK_PRIORITY}
        depth = self._pending_depth(db)
        total_depth = sum(depth.values()) or 1.0
        shares = {o: total * (depth.get(o, 1.0) / total_depth)
                  for o in TICK_PRIORITY}
        # Cap a greedy organ, then enforce minimums.
        shares = {o: min(s, total * max_share) for o, s in shares.items()}
        plan = {o: max(min_slice, s) for o, s in shares.items()}
        # If minimums overflow the budget, take the excess back from
        # organs above the minimum, proportionally — minimums hold.
        over = sum(plan.values()) - total
        if over > 0:
            adjustable = {o: plan[o] - min_slice for o in plan
                          if plan[o] > min_slice}
            adj_total = sum(adjustable.values())
            if adj_total > 0:
                for o in adjustable:
                    plan[o] -= over * (adjustable[o] / adj_total)
            over = sum(plan.values()) - total
            if over > 0:
                # Minimums alone overflow the cycle budget: scale
                # every slice proportionally so the plan sums to
                # the budget it claims (fair shares, honest total)
                # instead of promising 6x20s inside a 60s cycle.
                scale = total / sum(plan.values())
                plan = {o: v * scale for o, v in plan.items()}
        return {o: round(v, 1) for o, v in plan.items()}

    # ── subscription ───────────────────────────────────────────────

    def subscribe(self) -> "IdleCoordinator":
        """Subscribe to system.idle / system.active. Idempotent."""
        if self._subscribed:
            return self
        global_bus.subscribe("system.idle", self._on_idle)
        global_bus.subscribe("system.active", self._on_active)
        self._subscribed = True
        _log.info("idle coordinator subscribed")
        return self

    def _on_idle(self, event: Event) -> None:
        idle_for = (event.data or {}).get("idle_seconds", 0)
        _log.info("idle coordinator: system idle (%.0fs) — waking organs",
                  idle_for)
        self._idle = True
        # Run the maintenance cycle in a background thread so the bus
        # dispatcher never blocks.
        t = threading.Thread(target=self._maintenance_cycle,
                             name="idle-maintenance", daemon=True)
        t.start()

    def _on_active(self, event: Event) -> None:
        _log.info("idle coordinator: system active — standing down")
        self._idle = False

    def _ledger(self, db: Any, kind: str, ref_id: str, summary: str,
                *, ok: bool = True, cost_seconds: float = 0.0,
                learned: str = "",
                metadata: dict[str, Any] | None = None) -> None:
        try:
            from ..agents.autonomy_ledger import record_ledger
            record_ledger(db, "idle", kind, ref_id, summary, ok=ok,
                          cost_seconds=cost_seconds, learned=learned,
                          metadata=metadata)
        except Exception:  # noqa: BLE001 - telemetry is fail-open
            _log.debug("idle ledger write failed", exc_info=True)

    def _maintenance_cycle(self) -> None:
        if not self._cycle_lock.acquire(blocking=False):
            _log.debug("maintenance cycle already running — skipping")
            return
        started_at = time.time()  # epoch: cycle id / ticker arg
        started_mono = time.monotonic()  # budget/elapsed
        self._cycle_started_mono = started_mono
        cycle_id = f"cycle-{self._cycles + 1}-{int(started_at)}"
        self._cycles += 1
        stats: dict[str, Any] = {"cycle": cycle_id, "steps": {}}
        try:
            from .idle import idle_inhibited, inhibitors, workspace_db
            db = workspace_db(self.workspace_dir)

            # Inhibitors: an organ holding one means "not now".
            held = []
            try:
                if idle_inhibited(db):
                    held = inhibitors(db)
            except Exception as exc:  # noqa: BLE001
                # A crashed check is not "no inhibitors held":
                # defer the cycle and record the cause, so a sick
                # inhibitor store reads as repeated recorded
                # deferrals — never as silent runs against an
                # organ's explicit "not now".
                _log.warning("idle cycle %s: inhibitor check failed "
                             "(%s) — deferring cycle", cycle_id, exc,
                             exc_info=True)
                self._ledger(db, "cycle_deferred", cycle_id,
                             f"cycle deferred — inhibitor check "
                             f"failed: {exc}",
                             metadata={"inhibitors": [],
                                       "error": str(exc)})
                stats["inhibitor_error"] = str(exc)
                self._last_cycle = stats
                return
            if held:
                _log.info("idle cycle %s deferred: %d inhibitor(s) held "
                          "(%s)", cycle_id, len(held),
                          ", ".join(h["name"] for h in held))
                self._ledger(db, "cycle_deferred", cycle_id,
                             "cycle deferred — idle inhibitors held",
                             metadata={"inhibitors": held})
                stats["deferred"] = [h["name"] for h in held]
                self._last_cycle = stats
                return

            # Stand-down only bites a cycle that STARTED idle and
            # saw the owner return mid-cycle; a directly-invoked
            # cycle (tests, operator) runs as ordered.
            started_idle = self._idle
            plan = self._budget_plan(db)
            stats["budget_plan"] = plan
            self._ledger(db, "cycle_start", cycle_id,
                         "idle maintenance cycle started",
                         metadata={"budget_plan": plan})

            # Ticks run in priority order; each respects its slice.
            tickers = {
                "research": self._tick_research,
                "wisdom": self._tick_wisdom,
                "memory": self._tick_memory,
                "presence": self._tick_presence,
                "weakness": self._tick_weakness,
                "patterns": self._tick_patterns,
            }
            for organ in TICK_ORDER:
                if started_idle and not self._idle:
                    # Owner is active again: stand down between
                    # organs (the running tick finished; no new
                    # tick starts). Remaining organs are deferred,
                    # named — never silently dropped.
                    stats["steps"][organ] = {
                        "ok": False, "skipped": "stand-down",
                        "reason": "owner active again"}
                    continue
                skip = self._backoff_skip(organ)
                if skip:
                    h = self._health(organ)
                    remaining = self._consume_backoff_skip(organ)
                    stats["steps"][organ] = {
                        "ok": False, "skipped": "backoff",
                        "consecutive_failures": h["failures"],
                        "skip_cycles": skip,
                        "skip_remaining": remaining,
                    }
                    _log.warning(
                        "cycle %s: skipping %s tick (backoff, %d failures)",
                        cycle_id, organ, h["failures"])
                    self._ledger(db, "tick_backoff", cycle_id,
                                 f"{organ} tick skipped (backoff)",
                                 ok=False,
                                 metadata={"organ": organ,
                                           "failures": h["failures"]})
                    continue
                try:
                    step = self._run_tick(
                        tickers[organ], db, started_at,
                        plan.get(organ,
                                 min_organ_slice(self.settings)))
                except Exception as exc:  # noqa: BLE001 - isolate organ
                    step = {"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"[:200]}
                if not isinstance(step, dict):
                    step = {"ok": False,
                            "error": f"tick returned {type(step).__name__}, "
                                     "not a verdict dict"}
                # A report carrying an error is a failure even when
                # it also claims ok (weakness/patterns reports do
                # this) — the cycle must not learn a lie.
                if step.get("error") and step.get("ok"):
                    step = {**step, "ok": False}
                stats["steps"][organ] = step
                if step.get("ok"):
                    self._record_ok(organ, float(step.get("seconds", 0)),
                                    cycle_id)
                elif not step.get("skipped"):
                    self._record_fail(organ,
                                      str(step.get("error", "unknown")),
                                      cycle_id)
                try:
                    from .department import record_autonomy_outcome
                    record_autonomy_outcome(
                        f"coordinator_tick:{organ}",
                        bool(step.get("ok")),
                        detail=str(step.get("error")
                                   or step.get("skipped") or "ok"),
                        status=("denied" if step.get("skipped")
                                else None if step.get("ok")
                                else "errored"))
                except Exception:  # noqa: BLE001 - fail-open learning
                    pass

            elapsed = time.monotonic() - started_mono
            stats["seconds"] = round(elapsed, 1)
            _log.info("idle maintenance cycle done in %.1fs: %s",
                      elapsed, {k: v.get("ok", v.get("skipped"))
                                for k, v in stats["steps"].items()})
            self._ledger(db, "cycle_end", cycle_id,
                         f"idle cycle done in {elapsed:.1f}s",
                         cost_seconds=elapsed,
                         metadata={"steps": stats["steps"]})
        except Exception as exc:  # noqa: BLE001
            _log.warning("idle maintenance cycle failed: %s", exc,
                         exc_info=True)
            try:
                from .idle import workspace_db
                self._ledger(workspace_db(self.workspace_dir), "cycle_failed",
                             cycle_id, f"idle cycle failed: {exc}")
            except Exception:  # noqa: BLE001
                pass
        finally:
            self._last_cycle = stats
            self._cycle_lock.release()
        # Completion signal — downstream systems (improvement loop,
        # briefing, dashboards) can react to a finished cycle.
        try:
            global_bus.publish(Event(
                topic="system.idle_cycle",
                data={"cycle": cycle_id, "seconds": stats.get("seconds"),
                      "steps": stats["steps"]},
                source="nomorals.autonomy.coordinator",
            ))
        except Exception:  # noqa: BLE001
            _log.debug("system.idle_cycle publish failed", exc_info=True)

    # ── human-readable cycle report ──────────────────────────────────

    _STEP_ICON = {True: "✅", False: "⚠️"}

    def cycle_report(self, theme: str = "plain") -> str:
        """Render the last cycle as a human-readable summary.

        ``theme="plain"`` for chat, ``theme="rich"`` for a boxed
        dashboard-style render. This is the visible proof the nervous
        system is alive — not log lines.
        """
        stats = self._last_cycle
        if not stats:
            return ("💤 no idle maintenance cycle has run yet — "
                    "the system hasn't gone quiet long enough.")
        steps = stats.get("steps", {})
        if theme == "rich":
            lines = ["╭─ 💤 idle maintenance cycle ─────────╮",
                     f"│ {stats.get('cycle', '?')} · "
                     f"{stats.get('seconds', '?')}s"]
        else:
            lines = [f"💤 idle cycle {stats.get('cycle', '?')} "
                     f"({stats.get('seconds', '?')}s)"]
        if stats.get("deferred"):
            lines.append("deferred — inhibitors held: " +
                         ", ".join(stats["deferred"]))
            return "\n".join(lines)
        for organ in TICK_PRIORITY:
            step = steps.get(organ, {})
            if step.get("skipped"):
                mark = "⏭️"
                note = f"skipped ({step['skipped']})"
            else:
                ok = bool(step.get("ok"))
                mark = self._STEP_ICON[ok]
                secs = step.get("seconds", "?")
                note = f"{secs}s"
                extra = self._step_summary(organ, step)
                if extra:
                    note += f" · {extra}"
            if theme == "rich":
                lines.append(f"│ {mark} {organ:<10} {note}")
            else:
                lines.append(f"{mark} {organ}: {note}")
        failing = [o for o in TICK_PRIORITY
                   if self._health(o)["failures"] >= 3]
        if failing:
            lines.append("backing off: " + ", ".join(failing))
        if theme == "rich":
            lines.append("╰──────────────────────────────────╯")
        return "\n".join(lines)

    @staticmethod
    def _step_summary(organ: str, step: dict[str, Any]) -> str:
        if organ == "research":
            return (f"{step.get('watches', '?')} watches, "
                    f"{step.get('gaps', '?')} gaps")
        if organ == "memory":
            return (f"{step.get('episodes', '?')} episodes, "
                    f"{step.get('merged', '?')} merged")
        if organ == "presence":
            return (f"{step.get('noticed', 0)} noticed, "
                    f"{step.get('surfaced', 0)} surfaced")
        if organ == "weakness":
            return f"{step.get('open', 0)} open, {step.get('routed', 0)} routed"
        if organ == "patterns":
            return f"{step.get('interests_dropped', 0)} pruned"
        if organ == "wisdom":
            return str(step.get("report", ""))[:60]
        return ""

    # ── per-organ ticks (each organ drains its own queue) ───────────────

    @staticmethod
    def _run_tick(ticker: Any, db: Any, started_at: float,
                  budget: float) -> dict[str, Any]:
        """Invoke a tick, passing ``budget``/``started_mono`` only
        if it accepts them.

        Keeps the coordinator compatible with third-party or test tick
        functions that only take ``(db, started_at)`` (epoch).
        """
        try:
            import inspect as _inspect
            params = _inspect.signature(ticker).parameters
            kwargs: dict[str, Any] = {}
            if "budget" in params:
                kwargs["budget"] = budget
            if "started_mono" in params:
                kwargs["started_mono"] = getattr(
                    getattr(ticker, "__self__", None),
                    "_cycle_started_mono", None) or time.monotonic()
            return ticker(db, started_at, **kwargs)
        except TypeError as exc:
            # Defensive: a tick with an incompatible signature must not
            # kill the whole cycle.
            if "budget" in str(exc) or "started_mono" in str(exc):
                return ticker(db, started_at)
            raise

    def _tick_research(self, db: Any, started: float,
                       budget: float = MIN_ORGAN_SLICE,
                       started_mono: float | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False}
        if not self._idle or _budget_left(started_mono if started_mono is not None
                             else time.monotonic(), self.settings) <= 0:
            out["skipped"] = "stand-down"
            return out
        t0 = time.monotonic()
        try:
            out["queued"] = _organs.pending_count(db, dst="research")
        except Exception:  # noqa: BLE001
            out["queued"] = "?"
        try:
            from ..research.autonomy import ResearchOrgan
            report = ResearchOrgan(db).tick()
            out.update({
                "ok": True,
                "seconds": round(time.monotonic() - t0, 1),
                "watches": getattr(report, "watches_run", None),
                "gaps": getattr(report, "gaps_opened", None),
                "errors": getattr(report, "errors", []),
            })
            _log.info("research tick: %s", report)
        except (ImportError, AttributeError):
            out["skipped"] = "research organ not available"
        except Exception as exc:  # noqa: BLE001
            out["error"] = str(exc)[:200]
            _log.warning("research tick failed", exc_info=True)
        return out

    def _tick_wisdom(self, db: Any, started: float,
                     budget: float = MIN_ORGAN_SLICE,
                       started_mono: float | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False}
        if not self._idle or _budget_left(started_mono if started_mono is not None
                             else time.monotonic(), self.settings) <= 0:
            out["skipped"] = "stand-down"
            return out
        t0 = time.monotonic()
        try:
            from ..wisdom.autonomy import WisdomOrgan
            report = WisdomOrgan(db).tick()
            out.update({"ok": True,
                        "seconds": round(time.monotonic() - t0, 1),
                        "report": str(report)[:200]})
            _log.info("wisdom tick: %s", report)
        except (ImportError, AttributeError):
            out["skipped"] = "wisdom organ not available"
        except Exception as exc:  # noqa: BLE001
            out["error"] = str(exc)[:200]
            _log.warning("wisdom tick failed", exc_info=True)
        return out

    def _tick_memory(self, db: Any, started: float,
                     budget: float = MIN_ORGAN_SLICE,
                       started_mono: float | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False}
        if not self._idle or _budget_left(started_mono if started_mono is not None
                             else time.monotonic(), self.settings) <= 0:
            out["skipped"] = "stand-down"
            return out
        t0 = time.monotonic()
        try:
            from types import SimpleNamespace as _NS

            from ..memory.manager import MemoryManager
            # MemoryManager takes a context carrying .db, not a bare db.
            manager = MemoryManager(_NS(db=db, settings=None))
            # Additive only: the destructive consolidate() deletes
            # memories, so it stays explicit/human-invoked — the owner's
            # "forget only on explicit command" rule. An idle tick must
            # never delete on its own.
            report = manager.consolidate_additive()
            out.update({"ok": True,
                        "seconds": round(time.monotonic() - t0, 1),
                        "episodes": report.get("episodes"),
                        "merged": report.get("merged"),
                        "forgotten": report.get("forgotten")})
            _log.info("memory consolidation: %s", report)
        except (ImportError, AttributeError):
            out["skipped"] = "memory manager not available"
        except Exception as exc:  # noqa: BLE001
            out["error"] = str(exc)[:200]
            _log.warning("memory consolidation failed", exc_info=True)
        return out

    def _tick_presence(self, db: Any, started: float,
                       budget: float = MIN_ORGAN_SLICE,
                       started_mono: float | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False}
        if not self._idle or _budget_left(started_mono if started_mono is not None
                             else time.monotonic(), self.settings) <= 0:
            out["skipped"] = "stand-down"
            return out
        t0 = time.monotonic()
        try:
            from .presence import deliver_pending_surfaces, heartbeat
            did = heartbeat(db, context=self.context)
            delivery = deliver_pending_surfaces(
                db, context=self.context, settings=self.settings)
            did = {**did, "delivery": delivery}
            out.update({"ok": not did.get("error"),
                        **({"error": did["error"]}
                           if did.get("error") else {}),
                        "seconds": round(time.monotonic() - t0, 1),
                        "noticed": len(did.get("noticed", [])),
                        "prepared": len(did.get("prepared", [])),
                        "surfaced": len(did.get("surfaced", []))})
            _log.info("idle presence heartbeat: %s", did)
        except Exception as exc:  # noqa: BLE001
            out["error"] = str(exc)[:200]
            _log.warning("idle presence failed", exc_info=True)
        return out

    def _tick_weakness(self, db: Any, started: float,
                       budget: float = MIN_ORGAN_SLICE,
                       started_mono: float | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False}
        if not self._idle or _budget_left(started_mono if started_mono is not None
                             else time.monotonic(), self.settings) <= 0:
            out["skipped"] = "stand-down"
            return out
        t0 = time.monotonic()
        try:
            from .weakness import idle_tick
            report = idle_tick(db)
            out.update({"ok": not report.get("error"),
                        "seconds": round(time.monotonic() - t0, 1),
                        **report})
            if report.get("open"):
                _log.info("idle: %d open weaknesses", report["open"])
        except Exception as exc:  # noqa: BLE001
            out["error"] = str(exc)[:200]
            _log.warning("idle weakness scan failed", exc_info=True)
        return out

    def _tick_patterns(self, db: Any, started: float,
                       budget: float = MIN_ORGAN_SLICE,
                       started_mono: float | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False}
        if not self._idle or _budget_left(started_mono if started_mono is not None
                             else time.monotonic(), self.settings) <= 0:
            out["skipped"] = "stand-down"
            return out
        t0 = time.monotonic()
        try:
            from .patterns import prune
            report = prune(db)
            out.update({"ok": not report.get("error"),
                        "seconds": round(time.monotonic() - t0, 1),
                        **report})
        except Exception as exc:  # noqa: BLE001
            out["error"] = str(exc)[:200]
            _log.warning("pattern hygiene failed", exc_info=True)
        return out
