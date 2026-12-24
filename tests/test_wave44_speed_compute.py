"""Wave 44 speed/compute: O(1) farm-pool dispatch, caches, native
zero-copy buffers.

Regression targets:
* FarmThreadPoolExecutor dispatch rescanned + rebuilt the whole
  queue on every submit/completion (O(n^2) Future.cancelled()
  lock acquisitions on a saturated pool).  Two seq-ordered deques
  + cancel done-callbacks make dispatch/help O(1) amortized with
  exact pending/cancelled accounting and identical ordering
  (global FIFO when a cap slot is free, nested-overflow jumps a
  saturated cap).
* Explicit work_kind classification and host-capacity probing are
  cached (counted hits/misses), never stale-routed.
* native.topk/dot no longer copy an already-packed array('f')
  (storage/vectors caches that form precisely to avoid repacking);
  normalize still copies because its kernel mutates in place.
"""
from __future__ import annotations

import array
import threading
import time

import pytest

from nomorals.core.farm_executor import (
    FarmThreadPoolExecutor, farm_thread_pool_stats)


def _job(i):
    return i


def test_saturated_pool_submit_is_not_quadratic():
    gate = threading.Event()
    pool = FarmThreadPoolExecutor(max_workers=1,
                                  thread_name_prefix="nm-w44",
                                  farm=False)
    try:
        pool.submit(gate.wait)
        start = time.perf_counter()
        futures = [pool.submit(_job, i) for i in range(3000)]
        elapsed = time.perf_counter() - start
        # Old scan: ~7.2s for 2,000 queued submits on this host
        # class; O(1) dispatch is tens of ms.  Generous bound so
        # the test proves complexity, not machine speed.
        assert elapsed < 2.0, f"3000 queued submits took {elapsed:.2f}s"
        stats = pool.stats()
        assert stats["pending"] == 3000
        gate.set()
        assert [f.result(timeout=10) for f in futures] == list(range(3000))
    finally:
        gate.set()
        pool.shutdown(wait=True)


def test_cancelled_queued_jobs_counted_once_and_pending_exact():
    gate = threading.Event()
    pool = FarmThreadPoolExecutor(max_workers=1,
                                  thread_name_prefix="nm-w44",
                                  farm=False)
    try:
        pool.submit(gate.wait)
        futures = [pool.submit(_job, i) for i in range(10)]
        for fut in futures[::2]:
            assert fut.cancel()
        stats = pool.stats()
        assert stats["pending"] == 5
        assert stats["cancelled"] == 5
        gate.set()
        assert [f.result(timeout=5) for f in futures[1::2]] == [1, 3, 5, 7, 9]
        pool.shutdown(wait=True)
        stats = pool.stats()
        assert stats["pending"] == 0
        assert stats["cancelled"] == 5  # not double-counted on drain
        assert stats["completed"] == 6  # gate job + 5 survivors
    finally:
        gate.set()
        pool.shutdown(wait=True)


def test_shutdown_cancel_futures_counts_each_once():
    gate = threading.Event()
    pool = FarmThreadPoolExecutor(max_workers=1,
                                  thread_name_prefix="nm-w44",
                                  farm=False)
    pool.submit(gate.wait)
    futures = [pool.submit(_job, i) for i in range(5)]
    assert futures[0].cancel()
    pool.shutdown(wait=False, cancel_futures=True)
    assert all(f.cancelled() for f in futures)
    assert pool.stats()["cancelled"] == 5
    assert pool.stats()["pending"] == 0
    gate.set()


def test_nested_overflow_still_jumps_saturated_cap():
    pool = FarmThreadPoolExecutor(max_workers=1,
                                  thread_name_prefix="nm-w44",
                                  farm=False)
    try:
        def nested():
            inner = pool.submit(_job, 42)
            return inner.result(timeout=5)
        assert pool.submit(nested).result(timeout=5) == 42
        assert pool.stats()["nested_overflow"] >= 1
    finally:
        pool.shutdown(wait=True)


def test_fifo_order_preserved_when_cap_frees():
    gate = threading.Event()
    order = []
    pool = FarmThreadPoolExecutor(max_workers=1,
                                  thread_name_prefix="nm-w44",
                                  farm=False)
    try:
        pool.submit(gate.wait)
        futures = [pool.submit(lambda i=i: order.append(i))
                   for i in range(50)]
        gate.set()
        for fut in futures:
            fut.result(timeout=5)
        assert order == list(range(50))
    finally:
        gate.set()
        pool.shutdown(wait=True)


def test_explicit_work_kind_classification_cached():
    pool = FarmThreadPoolExecutor(max_workers=2,
                                  thread_name_prefix="nm-w44",
                                  farm=False)
    try:
        assert list(pool.map(_job, range(20), work_kind="io")) == \
            list(range(20))
        cache = pool.stats()["classification_cache"]
        assert cache == {"hits": 19, "misses": 1, "entries": 1}
        with pytest.raises(ValueError):
            pool.submit_kind(_job, 1, work_kind="bogus-kind")
        # Failures are never cached.
        assert pool.stats()["classification_cache"]["entries"] == 1
    finally:
        pool.shutdown(wait=True)


def test_host_capacity_cache_hits_and_copy_isolation():
    first = farm_thread_pool_stats()
    second = farm_thread_pool_stats()
    cache = second["host_capacity_cache"]
    assert cache["cached"] is True
    assert cache["hits"] >= 1
    assert first["host_capacity"]["effective_cpus"] == \
        second["host_capacity"]["effective_cpus"]
    # Mutating a returned copy must not poison the cache.
    second["host_capacity"]["provenance"].append("poison")
    third = farm_thread_pool_stats()
    assert "poison" not in third["host_capacity"]["provenance"]


def test_native_zero_copy_paths_and_normalize_ownership():
    from nomorals import native
    vec = array.array("f", [1.0, 2.0, 3.0])
    assert native.dot(vec, vec) == pytest.approx(14.0)
    normalized = native.normalize(vec)
    assert list(vec) == [1.0, 2.0, 3.0]  # caller buffer untouched
    assert normalized[0] == pytest.approx(1.0 / 14.0 ** 0.5, rel=1e-5)

    flat = array.array("f", [1, 0, 0, 1, 1, 1])
    expected = native.topk([[1, 0], [0, 1], [1, 1]], [1, 0], 2)
    assert native.topk(flat, [1, 0], 2) == expected
    assert native.topk_flat(flat, 2, [1, 0], 2) == expected
    assert native.topk_flat(bytearray(flat.tobytes()), 2, [1, 0], 2) == \
        expected
    assert native.topk(flat.tobytes(), [1, 0], 2) == expected
    # Trailing partial row in a packed array is ignored, not read.
    ragged = array.array("f", [1, 0, 0, 1, 9])
    assert native.topk_flat(ragged, 2, [1, 0], 2) == \
        native.topk_flat(array.array("f", [1, 0, 0, 1]), 2, [1, 0], 2)
