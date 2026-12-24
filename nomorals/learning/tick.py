"""The continuous, open-ended learning tick.

One durable hourly job (default; configurable via
``NM_LEARN_TICK_SPEC``) that runs open-ended learning passes.  It
picks the next capability area itself — never from a fixed topic
list, never only from what a user asked for:

* module-registered learning interests (``learn_modules``), least
  recently attempted first, so every plugged-in module's frontier
  gets its turn; and
* its own research frontier (``learn_frontier``): neighbouring areas
  discovered while researching — a search result whose title shares
  almost nothing with the area it came from.

With no registered interests and an empty frontier the tick does
nothing and says so honestly — an idle tick is a fact, not a
failure, and it never invents a topic to fill the silence.
"""

from __future__ import annotations

import time
from typing import Any

from ..core.logging_setup import get_logger
from .config import learn_config
from .learner import UniversalLearner, get_learner
from .registry import LearnedRegistry, sync_modules

__all__ = [
    "LEARN_TICK_JOB",
    "LEARN_TICK_TOOL",
    "choose_next_area",
    "run_learning_tick",
    "ensure_learn_tick_job",
]

_log = get_logger(__name__)

LEARN_TICK_JOB = "universal learning tick"
LEARN_TICK_TOOL = "__learn_tick__"


def choose_next_area(db: Any) -> dict[str, Any] | None:
    """Pick the next capability area, or None when there is none.

    Module interests first (least recently attempted), then the
    research frontier (most recently discovered).  Returns
    ``{"area": str, "module": str, "source": "interest"|"frontier"}``.
    """
    registry = LearnedRegistry(db)
    # Module interests, least recently attempted first (per
    # interest, so a module rotates through its frontier).  An
    # interest attempted within the last hour is skipped so one
    # tick never re-learns the same area back to back.
    now = time.time()
    attempts = registry.attempt_map()  # one query, not N+1
    candidates: list[tuple[float, str, str]] = []
    for reg in registry.modules():
        for interest in reg.interests:
            last = attempts.get((reg.name, interest), 0.0)
            if now - last < 3600:
                continue
            candidates.append((last, interest, reg.name))
    if candidates:
        candidates.sort(key=lambda c: (c[0], c[1]))
        _, area, module = candidates[0]
        return {"area": area, "module": module, "source": "interest"}
    for row in registry.frontier(limit=10):
        return {"area": row["area"], "module": "",
                "source": "frontier"}
    return None


def run_learning_tick(db: Any = None, *, researcher: Any = None,
                      learner: UniversalLearner | None = None) -> dict:
    """One open-ended pass: pick an area, learn it, report honestly.

    ``researcher``/``learner`` are injection seams for tests.  The
    report always names the area picked (or that there was none)
    and the outcome counts — a tick that learned nothing says so.
    """
    started = time.monotonic()
    if learner is None:
        if db is not None:
            sync_modules(db)
        learner = get_learner(db, researcher=researcher)
    picked = choose_next_area(learner.db)
    if picked is None:
        return {
            "ok": True, "area": "", "module": "", "source": "",
            "researched": 0, "extracted": 0, "learned": 0,
            "rejected": 0, "seconds": round(time.monotonic() - started, 2),
            "note": "no module interests registered and the research "
                    "frontier is empty — nothing to learn. Plug a "
                    "module in (register_module) or teach an area "
                    "(/learn system teach <area>).",
        }
    area = picked["area"]
    module = picked["module"]
    if module:
        learner.registry.note_attempt(module, area)
    elif picked["source"] == "frontier":
        # Rotation: a frontier area that taught nothing goes to the
        # back of the queue instead of being re-picked forever.
        learner.registry.note_frontier_attempt(area)
    report = learner.learn(area, module=module)
    return {
        "ok": True, "area": area, "module": module,
        "source": picked["source"],
        "researched": report["researched"],
        "extracted": report["extracted"],
        "learned": report["learned"],
        "rejected": report["rejected"],
        "skills": report["skills"],
        "refused": report["refused"],
        "seconds": round(time.monotonic() - started, 2),
    }


def ensure_learn_tick_job(scheduler: Any, *,
                          spec: str | None = None) -> Any:
    """Durable open-ended learning job (living-learning shape).

    ``spec`` defaults to ``NM_LEARN_TICK_SPEC`` (``every 1h``); an
    empty spec disables the tick.  Idempotent; best-effort.
    """
    if scheduler is None:
        return None
    spec = spec if spec is not None else learn_config()["tick_spec"]
    if not str(spec or "").strip():
        return None
    try:
        from ..scheduler.ensure import ensure_job
        return ensure_job(scheduler, LEARN_TICK_JOB, str(spec), "tool",
                          {"tool": LEARN_TICK_TOOL, "args": {}},
                          routine=True)
    except Exception as exc:  # noqa: BLE001 - wiring degrades honestly
        _log.debug("learn tick ensure job failed: %s", exc)
        return None
