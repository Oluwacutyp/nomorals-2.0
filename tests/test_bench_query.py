"""Wave 142: bench_query + /v1/devon/bench. Fake organ leg."""
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools import bench as bt
from nomorals.tools.bench import bench_query, format_bench_query


def _organ(calls):
    def run(name, **kw):
        calls.append((name, kw))
        if name == "department_status":
            return {"department": "bench",
                    "metrics": {"runs_recorded": 5}}
        if name == "metrics":
            return {"runs_recorded": 5, "honest_runs": 4,
                    "baseline_present": True}
        if name == "learning_stats":
            return {"known": True, "total": 9}
        if name == "doctor":
            return {"ok": False, "checks": [
                {"check": f"c{i}", "ok": i % 2 == 0,
                 "detail": "d"} for i in range(5)]}
        if name == "run_history":
            runs = [{"honest": True, "errors": []}
                    for _ in range(5)]
            return {"runs": runs[:kw.get("limit", 20)],
                    "total": 5, "corrupt_lines": 1,
                    "path": "/x/history.jsonl"}
        if name == "department_speed_proofs":
            return {"ok": True, "proofs": {
                d: {"ok": True} for d in
                ("core", "tools", "agents", "media")}}
        raise AssertionError(name)
    return run


def test_home_sections_paging_no_touch():
    calls = []
    for a in ("home", "sections"):
        out = bench_query(a, limit=2, organ=_organ(calls))
        assert out["ok"] and out["total"] == 6 and out["has_more"]
    assert calls == []
    seen, offset = [], 0
    while True:
        page = bench_query("sections", limit=2, offset=offset)
        seen += [s["name"] for s in page["sections"]]
        if not page["has_more"]:
            break
        offset += 2
    assert len(seen) == len(set(seen)) == 6
    assert "doctor —" in format_bench_query(bench_query("home"))


def test_validation_before_touch():
    calls = []
    organ = _organ(calls)
    assert bench_query("bogus", organ=organ)["error_kind"] \
        == "bad_input"
    assert bench_query("status", limit=True,
                       organ=organ)["error_kind"] == "bad_input"
    assert bench_query("status", offset=-1,
                       organ=organ)["error_kind"] == "bad_input"
    assert bench_query("status", limit=0,
                       organ=organ)["error_kind"] == "bad_input"
    assert bench_query("status", organ=42)["error_kind"] \
        == "bad_input"
    assert calls == []


def test_status_metrics_learning():
    out = bench_query("status", organ=_organ([]))
    assert out["ok"] and "5 runs" in format_bench_query(out)
    out = bench_query("metrics", organ=_organ([]))
    assert "4 honest" in format_bench_query(out)
    out = bench_query("learning", organ=_organ([]))
    assert out["learning"]["total"] == 9
    bad = bench_query("learning", organ=lambda n, **k: {
        "known": False, "error": "ledger down"})
    assert "ledger down" in format_bench_query(bad)


def test_doctor_paging_honest_fail():
    out = bench_query("doctor", limit=2, offset=4,
                      organ=_organ([]))
    assert out["doctor_ok"] is False and out["total"] == 5
    assert len(out["checks"]) == 1 and not out["has_more"]
    text = format_bench_query(bench_query("doctor",
                                          organ=_organ([])))
    assert "found problems" in text and "FAIL c1" in text


def test_history_paging_corrupt_counted():
    seen, offset = [], 0
    while True:
        page = bench_query("history", limit=2, offset=offset,
                           organ=_organ([]))
        seen += page["runs"]
        assert page["corrupt_lines"] == 1
        if not page["has_more"]:
            break
        offset += 2
    assert len(seen) == 5
    empty = bench_query("history", organ=lambda n, **k: {
        "runs": [], "total": 0, "corrupt_lines": 0, "path": "/x"})
    assert format_bench_query(empty) == \
        "No bench runs recorded yet."


def test_speed_proofs_alias_and_paging():
    calls = []
    out = bench_query("dept-speed", limit=3, organ=_organ(calls))
    assert out["ok"] and out["action"] == "speed_proofs"
    assert out["write"] is True and out["total"] == 4
    assert calls == [("department_speed_proofs", {})]
    text = format_bench_query(bench_query("speed_proofs",
                                          organ=_organ([])))
    assert "core: ok" in text and "media: ok" in text


def _req(method, query=None, body=None):
    return SimpleNamespace(handler=SimpleNamespace(command=method),
                           query=query or {}, json=lambda: body or {})


def test_endpoint_get_post_and_error_kinds(monkeypatch):
    import nomorals.bench as organ_mod
    fake = _organ([])
    for name in ("department_status", "metrics", "learning_stats",
                 "doctor", "run_history",
                 "department_speed_proofs"):
        monkeypatch.setattr(
            organ_mod, name,
            (lambda n: lambda **kw: fake(n, **kw))(name))
    ep = DevonEndpoints.__new__(DevonEndpoints)
    status, _, body = ep.h_devon_bench(
        _req("GET", {"action": "sections", "limit": "2",
                     "offset": "2"}))
    assert status == 200 and b'"total": 6' in body
    status, _, body = ep.h_devon_bench(
        _req("GET", {"action": "history", "limit": "2"}))
    assert status == 200 and b'"corrupt_lines": 1' in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_bench(_req("GET", {"action": "speed_proofs"}))
    assert e.value.status == 400
    status, _, body = ep.h_devon_bench(_req(
        "POST", body={"action": "speed_proofs"}))
    assert status == 200 and b'"proofs_ok": true' in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_bench(_req("GET", {"action": "bogus"}))
    assert e.value.status == 400
    with pytest.raises(HttpError) as e:
        ep.h_devon_bench(_req("GET", {"action": "status",
                                      "limit": "x"}))
    assert e.value.status == 400
    assert bt.BENCH_QUERY_ACTIONS[0] == "status"
