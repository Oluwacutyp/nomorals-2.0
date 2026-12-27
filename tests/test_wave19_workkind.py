"""Wave 19 E: work-kind substrate (cpu / io / blocking).

Root bugs pinned here (all reproduced on base cdfa8d44):
explicit ``io`` routed to a sacrificial process; keyed and
unpicklable blocking work ran on a lane thread (unkillable
wedge); cooperative work was mislabelled ``io``; an unrelated
``work_kind="tv"`` attribute crashed classification; partials
lost declarations; unpicklable CPU ran inline on the submitting
thread; owner CPU queued behind background CPU in one FIFO;
sacrificial processes spawned unbounded; routed wall time was
counted as lane busy time.
"""
from __future__ import annotations

import functools
import threading
import time
from concurrent.futures import Future

import pytest

from nomorals.core.lanes import (
    INTERACTIVE,
    PriorityLaneExecutor,
    VirtualCPUFarm,
    audit_work_kind_declarations,
    classify_work,
    declare_work_kind,
    declared_work_kind,
    normalize_work_kind,
    register_mesh_borrower,
    route_declared_work,
    work_kind,
    work_routing_stats,
)


def _sleep_s(seconds=5.0):
    time.sleep(seconds)
    return "slept"


def _burn(n=2_000_000):
    total = 0
    for i in range(n):
        total += i * i
    return total


@work_kind("cpu")
def _declared_square(n):
    return n * n


@work_kind("blocking", timeout_s=5)
def _declared_blocking(seconds=0.01):
    time.sleep(seconds)
    return "native-ok"


# -- declarations -------------------------------------------------------

def test_declaration_decorator_aliases_partial_method():
    assert normalize_work_kind("blocking") == "blocking_native"
    assert declared_work_kind(_declared_square) == "cpu"
    assert classify_work(_declared_square)["off_lane"] is True
    assert classify_work(_declared_blocking)["kind"] == \
        "blocking_native"
    # Partial and bound method keep the declaration.
    assert declared_work_kind(
        functools.partial(_declared_square)) == "cpu"

    class Dept:
        @work_kind("io")
        def fetch(self):
            return 1
    assert declared_work_kind(Dept().fetch) == "io"
    assert classify_work(Dept().fetch)["route"] == "io-lane"
    assert classify_work(Dept().fetch)["off_lane"] is False
    # Typo fails at decoration time, not routing time.
    with pytest.raises(ValueError):
        work_kind("quantum")


def test_unrelated_work_kind_attribute_does_not_crash():
    class Placement:
        work_kind = "tv"

        def __call__(self):
            return 1
    result = classify_work(Placement())
    assert result["kind"] == "unknown" and result["routes"] is False
    # A valid plain attribute is still honoured.
    fn = lambda: 1  # noqa: E731
    fn.work_kind = "cpu"
    assert declared_work_kind(fn) == "cpu"


def test_declare_native_impl_routes_inprocess():
    def python_impl(n):
        return n + 1

    def native_impl(n):
        return n + 100
    declare_work_kind(python_impl, "cpu", native=native_impl)
    future, route = route_declared_work(python_impl, (1,))
    assert route == "native-inprocess"
    assert future.result(timeout=5) == 101
    # io / unknown: caller executes on its lane.
    future, route = route_declared_work(pow, (2, 3), kind="io")
    assert future is None and route == "io-lane"
    future, route = route_declared_work(pow, (2, 3), kind="unknown")
    assert future is None and route == "farm-lane"


# -- farm routing ---------------------------------------------------------

def test_explicit_io_stays_on_lane_never_sacrificial():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        assert farm.submit(pow, 2, 10,
                           work_kind="io").result(timeout=5) == 1024
        util = farm.utilization()
        assert util["actual_route_counts"].get("io-lane") == 1
        assert "sacrificial-process" not in util["actual_route_counts"]
        assert util["kind_route_counts"].get("io:io-lane") == 1
    finally:
        farm.shutdown()


def test_keyed_blocking_delegates_and_times_out():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        fut = farm.submit(_sleep_s, 30.0, work_kind="blocking",
                          key="mt5", timeout_s=0.3)
        with pytest.raises(TimeoutError):
            fut.result(timeout=10)
        util = farm.utilization()
        assert util["route_counts"].get("local-key-ordered") == 1
        assert util["actual_route_counts"].get(
            "sacrificial-process") == 1
        # Lane never wedged: owner instant afterwards.
        assert farm.submit_owner(lambda: "owner").result(
            timeout=2) == "owner"
    finally:
        farm.shutdown()


def test_unpicklable_blocking_refused_everywhere():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        ran = []
        fut = farm.submit(lambda: ran.append(1),
                          work_kind="blocking_native")
        with pytest.raises(TypeError):
            fut.result(timeout=5)
        assert ran == []  # never ran on a lane thread
        assert farm.utilization()["actual_route_counts"].get(
            "refused-unpicklable") == 1
    finally:
        farm.shutdown()
    pool = PriorityLaneExecutor(workers=1, department="w19refuse",
                                farm=False)
    try:
        with pytest.raises(TypeError):
            pool.submit(lambda: 1,
                        work_kind="blocking").result(timeout=5)
        assert pool.stats()["kind_route_counts"].get(
            "blocking_native:refused-unpicklable") == 1
    finally:
        pool.shutdown()


def test_unpicklable_cpu_async_not_inline():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        caller = threading.current_thread().name
        seen = {}

        def closure():
            seen["thread"] = threading.current_thread().name
            return 7
        assert farm.submit(closure,
                           work_kind="cpu").result(timeout=5) == 7
        assert seen["thread"] != caller
        assert farm.utilization()["actual_route_counts"].get(
            "local-unpicklable") == 1
    finally:
        farm.shutdown()


def test_declared_fn_routes_without_per_job_kind():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        assert farm.submit(_declared_square, 9).result(
            timeout=30) == 81
        assert farm.submit(_declared_blocking).result(
            timeout=10) == "native-ok"
        routes = farm.utilization()["actual_route_counts"]
        assert routes.get("process-pool", 0) >= 1
        assert routes.get("sacrificial-process", 0) >= 1
    finally:
        farm.shutdown()


def test_cooperative_kind_honest_and_blocking_refused():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        def gen():
            yield
            return 3
        assert farm.submit_cooperative(gen).result(timeout=5) == 3
        counts = farm.utilization()["work_kind_counts"]
        assert counts.get("unknown") == 1 and "io" not in counts
        with pytest.raises(ValueError):
            farm.submit_cooperative(gen, work_kind="blocking")
        with pytest.raises(ValueError):
            farm.submit_idle(gen, category="evals",
                             work_kind="blocking_native")
        assert farm.submit_idle(gen, category="evals",
                                work_kind="cpu").result(
                                    timeout=5) == 3
    finally:
        farm.shutdown()


def test_routed_wall_is_not_lane_busy():
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        assert farm.submit(_sleep_s, 0.4, work_kind="blocking",
                           timeout_s=5).result(timeout=10) == "slept"
        core = farm.stats()["cores"]["default"]
        assert core["routed_completed"] == 1
        assert core["routed_wall_s"] >= 0.4
        assert core["busy_s"] < 0.2  # lane thread never held it
    finally:
        farm.shutdown()


# -- owner reserve / mesh seam -------------------------------------------

def test_owner_cpu_uses_reserve_worker_not_background_fifo():
    farm = VirtualCPUFarm(physical_threads=2)
    try:
        background = [farm.submit(_burn, 4_000_000, work_kind="cpu")
                      for _ in range(4)]
        time.sleep(0.05)
        t0 = time.monotonic()
        assert farm.submit_owner(_declared_square, 11).result(
            timeout=30) == 121
        elapsed = time.monotonic() - t0
        assert all(f.result(timeout=60) > 0 for f in background)
        routes = farm.utilization()["actual_route_counts"]
        assert routes.get("process-pool-owner") == 1
        # Owner did not wait for 4 background burns to drain.
        assert elapsed < 5.0
        stats = work_routing_stats()
        assert stats["cpu_pool"]["owner_workers"] == 1
        assert stats["kind_route_matrix"][
            "cpu:process-pool-owner"]["completed"] >= 1
    finally:
        farm.shutdown()


def test_mesh_seam_non_owner_only_with_fallback():
    offered = []

    def borrower(fn, args, kwargs, meta):
        offered.append(meta)
        if meta["label"] == "decline":
            return None
        future = Future()
        future.set_result("borrowed-result")
        return future

    previous = register_mesh_borrower(borrower)
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        assert farm.submit(_declared_square, 3).result(
            timeout=5) == "borrowed-result"
        # Declined -> local process pool.
        assert farm.submit(_declared_square, 4,
                           label="decline").result(timeout=30) == 16
        # Owner never borrowed.
        assert farm.submit_owner(_declared_square, 5).result(
            timeout=30) == 25
        assert all(not m["owner"] for m in offered)
        mesh = work_routing_stats()["mesh"]
        assert mesh["accepted"] >= 1 and mesh["declined"] >= 1
        assert mesh["owner_never_borrowed"] >= 1
        assert farm.utilization()["actual_route_counts"].get(
            "mesh-borrowed") == 1
    finally:
        farm.shutdown()
        register_mesh_borrower(previous)


def test_sacrificial_cap_and_owner_reserve_slot():
    stats = work_routing_stats()["sacrificial"]
    assert stats["owner_reserve_slots"] == 1
    farm = VirtualCPUFarm(physical_threads=2)
    try:
        futs = [farm.submit(_sleep_s, 0.3, work_kind="blocking",
                            timeout_s=5) for _ in range(6)]
        assert [f.result(timeout=30) for f in futs] == ["slept"] * 6
        after = work_routing_stats()["sacrificial"]
        cap = after["background_cap"]
        assert cap is not None and cap >= 2
        assert after["peak_running"] <= cap + 1  # + owner reserve
        assert after["spawned"] >= 6
    finally:
        farm.shutdown()


# -- adapters --------------------------------------------------------------

def test_lane_pool_level_declaration_and_override():
    pool = PriorityLaneExecutor(workers=2, department="w19pool",
                                farm=False, work_kind="io")
    try:
        assert pool.work_kind == "io"
        assert pool.submit(pow, 2, 5).result(timeout=5) == 32
        # Callable declaration beats pool; explicit beats both.
        assert pool.submit(_declared_square, 6).result(
            timeout=30) == 36
        assert pool.submit(pow, 2, 4, work_kind="io").result(
            timeout=5) == 16
        stats = pool.stats()
        assert stats["kind_route_counts"].get("io:io-lane") == 2
        assert stats["kind_route_counts"].get(
            "cpu:process-pool") == 1
        assert pool.map(_declared_square, [1, 2, 3]) == [1, 4, 9]
    finally:
        pool.shutdown()


def test_farm_threadpool_io_and_initializer_conflict():
    from nomorals.core.farm_executor import FarmThreadPoolExecutor
    farm = VirtualCPUFarm(physical_threads=2)
    try:
        with FarmThreadPoolExecutor(
                max_workers=2, thread_name_prefix="nm-w19io",
                farm=farm, work_kind="io") as pool:
            assert pool.submit(pow, 3, 3).result(timeout=5) == 27
            assert list(pool.map(pow, [2, 3], [3, 3],
                                 work_kind="cpu")) == [8, 27]
            stats = pool.stats()
            assert stats["kind_route_counts"].get("io:io-lane") == 1
            assert stats["kind_route_counts"].get(
                "cpu:process-pool") == 2
        with pytest.raises(ValueError):
            FarmThreadPoolExecutor(
                max_workers=1, farm=farm, work_kind="cpu",
                initializer=lambda: None)
    finally:
        farm.shutdown()


def test_owner_priority_lane_cpu_route():
    pool = PriorityLaneExecutor(workers=2, department="w19owner",
                                farm=False)
    try:
        assert pool.submit(_declared_square, 7,
                           priority=INTERACTIVE).result(
                               timeout=30) == 49
        assert pool.stats()["kind_route_counts"].get(
            "cpu:process-pool-owner") == 1
    finally:
        pool.shutdown()


# -- polyglot declarations ---------------------------------------------------

def test_polyglot_contract_and_hotpath_declarations():
    from nomorals.polyglot import (
        MATRIX,
        make_request,
        recommend_for_work_kind,
        scan_text,
        validate_request,
        validate_response,
    )
    from nomorals.polyglot.contract import (
        ContractError,
        run_subprocess_tool,
    )
    req = make_request("scan", {"x": 1}, work_kind="blocking")
    assert req["work_kind"] == "blocking_native"
    assert validate_request(req)["work_kind"] == "blocking_native"
    with pytest.raises(ContractError):
        make_request("scan", work_kind="quantum")
    resp = {"contract": "nomorals.tool/1", "id": req["id"],
            "ok": True, "result": 1, "work_kind": "cpu",
            "impl": {"language": "rust", "name": "scan"}}
    assert validate_response(resp, expect_id=req["id"])[
        "work_kind"] == "cpu"
    assert declared_work_kind(run_subprocess_tool) == \
        "blocking_native"
    assert declared_work_kind(scan_text) == "cpu"
    assert all(row.work_kind in ("cpu", "io", "blocking_native",
                                 "unknown") for row in MATRIX)
    assert recommend_for_work_kind("cpu")[0][0] in (
        "c", "rust", "cuda", "cpp")
    assert recommend_for_work_kind("io")[0][0] == "go"


def test_polyglot_scan_routes_native_through_farm():
    from nomorals.polyglot import scan_text
    farm = VirtualCPUFarm(physical_threads=1)
    try:
        result = farm.submit(
            scan_text, b"hello hello world\n").result(timeout=10)
        assert result.tokens == 3 and result.unique_tokens == 2
        assert result.impl in ("c-native", "python-fallback")
        assert farm.utilization()["actual_route_counts"].get(
            "native-inprocess") == 1
    finally:
        farm.shutdown()


# -- audit -------------------------------------------------------------------

def test_audit_counts_declarations(tmp_path):
    pkg = tmp_path / "nomorals"
    (pkg / "dept").mkdir(parents=True)
    (pkg / "dept" / "a.py").write_text(
        'pool.submit(fn, work_kind="cpu")\n'
        'pool.submit(fn, work_kind="tv")\n'
        '@work_kind("io")\n'
        'def fetch(): ...\n')
    audit = audit_work_kind_declarations(root=str(pkg))
    assert audit["declarations_by_kind"]["cpu"] == 1
    assert audit["declarations_by_kind"]["io"] == 1
    assert audit["unrelated_work_kind_literals"] == {"tv": 1}
    assert audit["call_site_declarations"] == 2
    assert audit["submit_sites"] == 2
