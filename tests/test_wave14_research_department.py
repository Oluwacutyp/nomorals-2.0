"""Wave-14 research: department organ + parallel dispatch fallback.

Hermetic: fake registry, no network, no credentials.
"""

from __future__ import annotations

import threading
import time

import nomorals.research.department as dept
from nomorals.research.pipeline import _dispatch_calls


def test_department_registry_covers_every_capability():
    registry = dept.specialist_registry()
    assert registry["specialists"]
    matrix = dept.capability_matrix()
    assert registry["unowned_capabilities"] == []
    assert registry["uncovered_modules"] == []
    # Capability invariant: identical capability set on every profile.
    assert matrix["capability_invariant_holds"] is True


def test_department_health_and_status():
    health = dept.health()
    assert health["department"] == "research"
    assert isinstance(health["checks"], list) and health["checks"]
    status = dept.department_status()
    assert status["schema"] == dept.SCHEMA
    assert status["specialists"] >= 5


def test_department_learning_stats_shape():
    stats = dept.learning_stats()
    assert stats["department"] == "research"
    assert "local_metrics" in stats


class _LegacyRegistry:
    """Registry predating call_many: only single ``call``."""

    def __init__(self, delay: float = 0.15) -> None:
        self.delay = delay
        self.lock = threading.Lock()
        self.in_flight = 0
        self.peak = 0
        self.grants = []

    def call(self, name, *, actor="system", capabilities=None, **kw):
        with self.lock:
            self.in_flight += 1
            self.peak = max(self.peak, self.in_flight)
            self.grants.append(capabilities)
        try:
            time.sleep(self.delay)
            if kw.get("fail"):
                raise RuntimeError(f"boom {kw['n']}")
            return {"name": name, "n": kw["n"], "actor": actor}
        finally:
            with self.lock:
                self.in_flight -= 1


def test_legacy_registry_dispatch_is_parallel_and_ordered():
    registry = _LegacyRegistry()
    calls = [("web_search", {"n": i}) for i in range(6)]
    started = time.perf_counter()
    out = _dispatch_calls(registry, calls, actor="research")
    elapsed = time.perf_counter() - started
    assert [row["n"] for row in out] == list(range(6))
    assert all(row["actor"] == "research" for row in out)
    assert registry.peak >= 2, "fallback must not queue one-by-one"
    assert elapsed < 6 * registry.delay * 0.8
    assert all(g is not None for g in registry.grants)


def test_legacy_registry_failure_is_first_in_input_order():
    registry = _LegacyRegistry(delay=0.01)
    calls = [("web_search", {"n": 0, "fail": True}),
             ("web_fetch", {"n": 1, "fail": True})]
    try:
        _dispatch_calls(registry, calls)
    except RuntimeError as exc:
        assert "boom 0" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected failure to surface")
