"""Prototype adoption sandbox seam.

A prototype never touches production departments directly.  It runs
through this seam: the default sandbox executes an injected callable,
captures its result/metrics/errors and enforces a wall-clock budget;
the integrator may inject a stronger sandbox (subprocess, container,
scratch tenant, recorded-traffic replay) with the same shape.  A
prototype that errors or overruns is a *result*, recorded as such —
never silently adopted, never quarantined as a substitute for fixing
the route.
"""
from __future__ import annotations

import time
import traceback
from typing import Any, Callable


class Sandbox:
    """Default in-process sandbox.  ``runner`` may be injected to swap
    in isolation (process/container) without changing callers."""

    def __init__(self, runner: Callable[..., dict[str, Any]] | None = None,
                 *, budget_s: float = 30.0) -> None:
        self._runner = runner
        self.budget_s = budget_s
        self.runs: list[dict[str, Any]] = []

    def run(self, prototype_id: str,
            fn: Callable[[], Any] | None = None, *,
            context: dict[str, Any] | None = None) -> dict[str, Any]:
        started = time.monotonic()
        result: dict[str, Any] = {"prototype_id": prototype_id,
                                  "ok": False, "metrics": {},
                                  "output": None, "error": ""}
        try:
            if self._runner is not None:
                produced = self._runner(prototype_id, fn, context or {})
            elif fn is not None:
                produced = fn()
            else:
                produced = {"metrics": {}, "output": "dry-run: no callable"}
            if isinstance(produced, dict):
                result["metrics"] = dict(produced.get("metrics", {}))
                result["output"] = produced.get("output", produced)
            else:
                result["output"] = produced
            result["ok"] = True
        except Exception:  # prototype failure is data, not a crash
            result["error"] = traceback.format_exc(limit=5)
        result["duration_s"] = round(time.monotonic() - started, 6)
        if result["duration_s"] > self.budget_s:
            result["ok"] = False
            result["error"] = (result["error"] +
                               f"\nbudget exceeded: {result['duration_s']}s "
                               f"> {self.budget_s}s").strip()
        self.runs.append(result)
        return result
