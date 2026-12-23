"""Wave-14 builders_proxy traffic: load-balancing department."""

from __future__ import annotations

import pytest

from nomorals.builders_proxy.traffic import balancing
from nomorals.builders_proxy.traffic.balancing import (
    Backend,
    BackendPool,
    NoBackendAvailable,
)


def _pool(strategy="round_robin", **kw):
    return BackendPool(
        [Backend("127.0.0.1", 8001), Backend("127.0.0.1", 8002),
         Backend("127.0.0.1", 8003)], strategy=strategy, **kw)


def test_round_robin_cycles_and_accounts():
    pool = _pool()
    picks = [pool.select().port for _ in range(6)]
    assert picks == [8001, 8002, 8003, 8001, 8002, 8003]
    assert pool.stats()["active_connections"] == 6
    for backend in pool.backends():
        pool.release(backend)
        pool.release(backend)  # two selects each
    assert pool.stats()["active_connections"] == 0
    assert pool.health()["status"] == "ok"


def test_weighted_canary_split():
    pool = BackendPool(
        [Backend("127.0.0.1", 8001, weight=9),
         Backend("127.0.0.1", 8002, weight=1)], strategy="weighted")
    picks = [pool.select().port for _ in range(10)]
    assert picks.count(8001) == 9 and picks.count(8002) == 1
    pool.set_weight("127.0.0.1:8002", 0)  # canary parked at 0%
    assert {pool.select().port for _ in range(5)} == {8001}


def test_least_connections_and_sticky():
    pool = _pool("least_connections")
    first = pool.select()
    second = pool.select()
    assert first.port != second.port  # load spreads
    sticky = _pool("sticky")
    assert sticky.select(sticky_key="client-a").port == \
        sticky.select(sticky_key="client-a").port


def test_drain_health_and_no_backend_honesty():
    pool = _pool()
    pool.drain("127.0.0.1:8001")
    pool.set_health("127.0.0.1:8002", False, error="probe failed")
    assert {pool.select().port for _ in range(3)} == {8003}
    assert pool.health()["status"] == "degraded"
    pool.drain("127.0.0.1:8003")
    with pytest.raises(NoBackendAvailable):
        pool.select()
    assert pool.health()["status"] == "down"
    pool.drain("127.0.0.1:8003", draining=False)
    with pool.connection() as backend:
        assert backend.port == 8003
    with pytest.raises(RuntimeError):
        with pool.connection():
            raise RuntimeError("boom")
    assert pool.get("127.0.0.1:8003").total_failed == 1


def test_unknown_strategy_is_loud_and_random_seeded():
    with pytest.raises(ValueError):
        BackendPool(strategy="chaos")
    a = _pool("random", seed=7)
    b = _pool("random", seed=7)
    assert [a.select().port for _ in range(8)] == \
        [b.select().port for _ in range(8)]
    assert set(balancing.STRATEGIES) >= {
        "round_robin", "weighted", "least_connections", "sticky"}
