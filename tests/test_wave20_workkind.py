"""Wave 20 A: department work-kind declarations (agents/tools/accounts).

Wave 19 built the routing substrate; departments declared nothing.
This wave declares pool physics where homogeneous, honest unknown
where the door is generic/arbitrary, per-job ``work_kind=`` doors on
the generic submit APIs, and ``@work_kind`` on hot callables.  The
audit gains per-department coverage + observed-ratio
recommendations.  Pins: blocking closures are refused (never a lane
thread), cpu through a department door submits the picklable fn
itself (not the metrics wrapper closure), and explicit unknown is
not counted as routed coverage.
"""
from __future__ import annotations

import pytest

from nomorals.core.lanes import (
    audit_work_kind_declarations, classify_work, declared_work_kind,
)


def _square(n):
    return n * n


# -- hot callable declarations -------------------------------------------

def test_hot_callables_declare_physics():
    from nomorals.agents.search.jobs import _work
    from nomorals.tools.network import tcp_probe
    from nomorals.tools.osint_people import _probe_site
    from nomorals.tools.repo_index import _parse_job
    from nomorals.tools.speedtest import _download_once
    from nomorals.tools.vision import _vision_call

    assert declared_work_kind(tcp_probe) == "io"
    assert declared_work_kind(_probe_site) == "io"
    assert declared_work_kind(_download_once) == "io"
    assert declared_work_kind(_vision_call) == "io"
    assert declared_work_kind(_work) == "io"
    # AST parsing is real CPU work and _parse_job is module-level
    # picklable by design, so cpu routing can actually cross.
    assert declared_work_kind(_parse_job) == "cpu"
    assert classify_work(_parse_job)["off_lane"] is True
    assert classify_work(tcp_probe)["route"] == "io-lane"


def test_bound_method_declarations_survive():
    from nomorals.tools.proxy_rotation import RotationPool
    from nomorals.tools.proxylab import ProxyTester

    assert declared_work_kind(RotationPool._probe_one) == "io"
    assert declared_work_kind(ProxyTester.test_one) == "io"


# -- pool declarations -----------------------------------------------------

def test_command_lane_pool_kinds():
    from nomorals.agents.partner.command_lanes import (
        CommandLaneDispatcher)

    dispatcher = CommandLaneDispatcher()
    try:
        # Brain turns wait on models; deterministic commands are a
        # local mix and stay honest unknown (observed).
        assert dispatcher._brain.work_kind == "io"
        assert dispatcher._fast.work_kind == "unknown"
        assert dispatcher.submit(
            lambda: "ok", lane="brain").result(timeout=10) == "ok"
        # Per-job declaration forwards through the dispatcher.
        assert dispatcher.submit(
            _square, 7, lane="deterministic",
            work_kind="cpu").result(timeout=30) == 49
    finally:
        dispatcher.shutdown()


def test_partner_pipeline_work_kind_door():
    from nomorals.agents.partner.department import PartnerPipeline

    with PartnerPipeline(workers=4, owner_reserve=1) as pipe:
        assert pipe._lanes.work_kind == "unknown"  # generic door
        assert pipe.submit(lambda: "io-ok", chat_key="g1",
                           work_kind="io").result(timeout=10) == "io-ok"
        # cpu submits the picklable fn itself, not the wrapper
        # closure, so it can really leave the lane.
        assert pipe.submit(_square, 9, chat_key="g2",
                           work_kind="cpu").result(timeout=30) == 81
        # Blocking closure: refused honestly, never run on a lane.
        refused = pipe.submit(lambda: "wedge", chat_key="g3",
                              work_kind="blocking")
        with pytest.raises(TypeError):
            refused.result(timeout=10)
        with pytest.raises(ValueError):
            pipe.submit(lambda: None, work_kind="quantum")


def test_accounts_pipeline_work_kind_door():
    from nomorals.accounts.department import AccountsPipeline

    with AccountsPipeline(workers=4, owner_reserve=1) as pipe:
        assert pipe._executor.work_kind == "unknown"
        assert pipe.submit(lambda: "io-ok", account_key="a1",
                           work_kind="io", record=False,
                           ).result(timeout=10) == "io-ok"
        assert pipe.submit(_square, 5, account_key="a2",
                           work_kind="cpu", record=False,
                           ).result(timeout=30) == 25
        refused = pipe.submit(lambda: "wedge", account_key="a3",
                              work_kind="blocking", record=False)
        with pytest.raises(TypeError):
            refused.result(timeout=10)


def test_mixed_doors_accept_caller_declaration():
    from nomorals.agents.fanout import map_reduce
    from nomorals.tools.trace_view import _run_with_timeout

    result = map_reduce([1, 2, 3, 4],
                        lambda chunk, i: sum(chunk),
                        lambda outs: sum(outs),
                        k=2, work_kind="io")
    assert result.reduced == 10
    value, error = _run_with_timeout(lambda: "span", 5.0,
                                     work_kind="io")
    assert (value, error) == ("span", None)
    with pytest.raises(ValueError):
        _run_with_timeout(lambda: "x", 5.0, work_kind="quantum")


# -- audit: coverage + observed recommendations ---------------------------

def test_audit_per_department_coverage(tmp_path):
    pkg = tmp_path / "nomorals"
    (pkg / "agents").mkdir(parents=True)
    (pkg / "tools").mkdir(parents=True)
    (pkg / "agents" / "a.py").write_text(
        'pool = PriorityLaneExecutor(work_kind="io")\n'
        'pool2 = PriorityLaneExecutor(work_kind="unknown")\n'
        '# pool3 = PriorityLaneExecutor(work_kind="cpu")\n'
        'pool.submit(fn)\n')
    (pkg / "tools" / "b.py").write_text(
        '@work_kind("cpu")\n'
        'def parse(job): ...\n'
        'pool = ThreadPoolExecutor(work_kind="io")\n'
        'pool.submit(parse, job)\n')
    audit = audit_work_kind_declarations(root=str(pkg))
    agents = audit["by_top_level"]["agents"]
    tools = audit["by_top_level"]["tools"]
    # Comment-only line excluded: 2 executor sites, not 3.
    assert agents["executor_sites"] == 2
    assert agents["declarations_by_kind"] == {"io": 1, "unknown": 1}
    assert agents["non_unknown_declarations"] == 1
    assert agents["unknown_declarations"] == 1
    # Explicit unknown is not routed coverage.
    assert agents["routed_declaration_coverage_of_executor_sites"] \
        == 0.5
    assert tools["declarations_by_kind"] == {"cpu": 1, "io": 1}
    assert tools["routed_declaration_coverage_of_executor_sites"] \
        == 1.0
    assert audit["observed_recommendations"] == []


def test_audit_observed_recommendations():
    stats = {
        "observed_work": {
            "unknown": {"observed_cpu_ratio": 0.95, "wall_s": 12.0,
                        "slices": 40},
            "io": {"observed_cpu_ratio": 0.9, "wall_s": 3.0,
                   "slices": 10},
            "cpu": {"observed_cpu_ratio": 0.05, "wall_s": 2.0,
                    "slices": 5},
        },
        "tools": {"observed_work": {
            "unknown": {"observed_cpu_ratio": 0.1, "wall_s": 8.0,
                        "slices": 20},
            # Too little evidence: must not recommend.
            "io": {"observed_cpu_ratio": 0.99, "wall_s": 0.001,
                   "slices": 1},
        }},
    }
    audit = audit_work_kind_declarations(root=".", observed_stats=stats)
    recs = audit["observed_recommendations"]
    assert audit["observed_source"] == "caller-supplied observed_stats"
    by_key = {(r["department"], r["kind"]): r for r in recs}
    assert "declare cpu" in by_key[("farm", "unknown")][
        "recommendation"]
    assert "misdeclared" in by_key[("farm", "io")]["recommendation"]
    assert "mostly waits" in by_key[("farm", "cpu")]["recommendation"]
    assert "declare io" in by_key[("tools", "unknown")][
        "recommendation"]
    assert ("tools", "io") not in by_key
    assert all(r["approximate"] is True for r in recs)
    # Sorted by observed wall, biggest first.
    assert recs[0]["wall_s"] == 12.0


def test_real_departments_declare():
    audit = audit_work_kind_declarations()
    for dept in ("agents", "tools", "accounts"):
        bucket = audit["by_top_level"][dept]
        assert bucket["non_unknown_declarations"] >= 3, bucket
        assert bucket["executor_sites"] > 0
        assert bucket[
            "routed_declaration_coverage_of_executor_sites"] > 0
    # The wave-19 gap (zero department declarations) is closed for
    # these three departments; tv/film stay unrelated.
    assert audit["call_site_declarations"] >= 40
