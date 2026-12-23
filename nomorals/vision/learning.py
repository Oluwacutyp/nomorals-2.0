"""Vision learning/evolution: every outcome teaches the department.

The systemic gap was ``learning_evolution=0``: vision ran, succeeded
or failed, and nothing recorded it — so the system could not improve
from its own eyes. This module closes that loop for the vision
department:

- :func:`record_vision_outcome` is called on success AND failure by
  every vision path (native analyze, seer/model describe, capture,
  fusion, critique, pipeline stages). It writes to the department's
  durable ledger (:mod:`nomorals.vision.store`) and, when the shared
  contract has landed, forwards to
  ``nomorals.core.department_learning.record_outcome`` — imported
  lazily/optionally so vision works identically whether or not that
  module exists yet. One system: local ledger and shared contract
  are the same learning loop at two scopes.
- :func:`vision_learning_stats` merges local metrics with the shared
  ``department_learning_stats("vision")`` when available.
- :func:`adapt_backend_order` is the evolution pressure made concrete:
  strategy chains reorder toward backends that demonstrably succeed
  fast on *this* machine and away from ones that keep failing —
  feedback-driven adaptation. It only reorders scheduling preference;
  it never removes a backend or a capability, on Termux or anywhere
  (capability invariant). The owner can pin an order outright with
  ``NM_VISION_BACKEND_ORDER`` (comma-separated, unlimited override).
- :func:`failure_digest` surfaces what keeps failing so the
  evolution/failure organs (and the owner) see it plainly.

Everything here is fail-open: learning must never break seeing.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import Any, Iterable, Sequence

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "DEPARTMENT",
    "record_vision_outcome",
    "vision_learning_stats",
    "adapt_backend_order",
    "failure_digest",
    "outcome_timer",
    "record_many",
    "main",
]

#: Department name in the shared department-learning contract.
DEPARTMENT = "vision"

_shared_lock = threading.Lock()
_shared_module: Any = None
_shared_checked = False


def _shared() -> Any | None:
    """The shared department-learning module, or None if not landed.

    Lazy + optional by contract: imported on first use, cached, and
    any import failure simply means the local ledger carries the
    loop alone until the shared organ arrives.
    """
    global _shared_module, _shared_checked
    with _shared_lock:
        if not _shared_checked:
            _shared_checked = True
            try:
                # sys.modules first: an injected/absent entry wins over
                # the package attribute (which may hold a stale binding).
                if "nomorals.core.department_learning" in sys.modules:
                    _shared_module = sys.modules[
                        "nomorals.core.department_learning"]
                else:
                    from ..core import department_learning

                    _shared_module = department_learning
            except Exception as exc:  # noqa: BLE001 - optional organ
                _log.debug("department_learning not available yet: %s", exc)
                _shared_module = None
        return _shared_module


def _reset_shared_for_tests() -> None:
    """Forget the cached shared-module probe (tests inject fakes)."""
    global _shared_module, _shared_checked
    with _shared_lock:
        _shared_module, _shared_checked = None, False


def record_vision_outcome(action: str, success: bool, *,
                          detail: str = "",
                          latency_ms: float | None = None,
                          backend: str = "") -> dict[str, Any]:
    """Record one vision outcome into local + shared learning loops.

    Success and failure are both first-class: a failed capture or a
    model timeout teaches exactly as much as a clean describe. Never
    raises — returns where the outcome landed.
    """
    result: dict[str, Any] = {"department": DEPARTMENT, "action": action,
                              "success": bool(success),
                              "local": False, "shared": False}
    try:
        from .store import get_store

        landed = get_store().record_outcome(
            action, success, detail=detail, latency_ms=latency_ms,
            backend=backend)
        result["local"] = bool(landed.get("recorded"))
    except Exception as exc:  # noqa: BLE001 - fail-open
        _log.debug("vision local outcome record failed: %s", exc)
    shared = _shared()
    if shared is not None:
        try:
            shared_result = shared.record_outcome(
                "vision", action, bool(success), detail=detail,
                latency_ms=latency_ms)
            result["shared"] = True
            if isinstance(shared_result, dict):
                result["shared_result"] = shared_result
        except Exception as exc:  # noqa: BLE001 - shared loop fail-open
            _log.debug("shared department_learning record failed: %s", exc)
    return result


def vision_learning_stats() -> dict[str, Any]:
    """Merged learning stats: local ledger + shared contract if live."""
    stats: dict[str, Any] = {"department": DEPARTMENT}
    try:
        from .store import get_store

        store = get_store()
        stats["local"] = store.metrics()
        stats["backend_scores"] = store.backend_scores()
        stats["recent_failures"] = store.failure_digest(limit=10)
    except Exception as exc:  # noqa: BLE001
        stats["local"] = {"error": str(exc)}
    shared = _shared()
    stats["shared_available"] = shared is not None
    if shared is not None:
        try:
            stats["shared"] = shared.department_learning_stats("vision")
        except Exception as exc:  # noqa: BLE001
            stats["shared"] = {"error": str(exc)}
    return stats


def failure_digest(limit: int = 20) -> list[dict[str, Any]]:
    """What vision keeps failing at, grouped — failure learning input."""
    try:
        from .store import get_store

        return get_store().failure_digest(limit=limit)
    except Exception:  # noqa: BLE001
        return []


def adapt_backend_order(candidates: Sequence[str]) -> list[str]:
    """Order a strategy chain by learned evidence (never by removal).

    Declared order is the prior; backends with a strong learned score
    (success rate, then latency) move up, chronic failures move down,
    and every candidate stays in the chain — on a phone exactly as on
    a workstation. ``NM_VISION_BACKEND_ORDER`` pins the owner's order
    outright (listed names first, the rest keep declared order).
    """
    declared = list(dict.fromkeys(str(c) for c in candidates))
    pin = (os.environ.get("NM_VISION_BACKEND_ORDER") or "").strip()
    if pin:
        pinned = [p.strip() for p in pin.split(",") if p.strip()]
        front = [p for p in pinned if p in declared]
        return front + [c for c in declared if c not in front]
    try:
        from .store import get_store

        scores = get_store().backend_scores()
    except Exception:  # noqa: BLE001 - adaptation is best-effort
        return declared
    if not scores:
        return declared

    def rank(item: tuple[int, str]) -> tuple[float, int]:
        """Sort key: learned score first, declared order as tiebreak."""
        index, name = item
        info = scores.get(name)
        if not info or not info.get("samples"):
            # No evidence: neutral score, declared order preserved.
            return (-0.5, index)
        # Evidence weight grows with samples; a single failure does
        # not exile a backend, a pattern of them demotes it.
        weight = min(1.0, info["samples"] / 10.0)
        blended = 0.5 + (float(info["score"]) - 0.5) * weight
        return (-blended, index)

    return [name for _, name in sorted(enumerate(declared), key=rank)]


class outcome_timer:
    """Context manager timing an action and recording its outcome.

    Usage::

        with outcome_timer("analyze", backend="native"):
            ...  # success recorded on clean exit, failure on raise

    The exception always propagates; recording never masks it.
    """

    def __init__(self, action: str, *, backend: str = "",
                 detail: str = "") -> None:
        """Arm a timer for ``action`` (optionally naming its backend)."""
        self.action = action
        self.backend = backend
        self.detail = detail
        self._started = 0.0

    def __enter__(self) -> "outcome_timer":
        """Start the clock."""
        self._started = time.perf_counter()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        """Record success/failure with latency; never suppress."""
        latency_ms = (time.perf_counter() - self._started) * 1000.0
        if exc is None:
            record_vision_outcome(self.action, True, detail=self.detail,
                                  latency_ms=latency_ms,
                                  backend=self.backend)
        else:
            record_vision_outcome(
                self.action, False,
                detail=f"{type(exc).__name__}: {exc}"[:300],
                latency_ms=latency_ms, backend=self.backend)
        return False


def record_many(outcomes: Iterable[dict[str, Any]]) -> int:
    """Batch-record outcomes (pipeline stages); returns count landed."""
    landed = 0
    for item in outcomes:
        result = record_vision_outcome(
            str(item.get("action", "vision")), bool(item.get("success")),
            detail=str(item.get("detail", "")),
            latency_ms=item.get("latency_ms"),
            backend=str(item.get("backend", "")))
        landed += 1 if result.get("local") or result.get("shared") else 0
    return landed


def main(argv: list[str] | None = None) -> int:
    """Standalone entry: print vision learning stats as JSON."""
    import json

    print(json.dumps(vision_learning_stats(), indent=2, sort_keys=True,
                     default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
