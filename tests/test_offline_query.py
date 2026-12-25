"""Wave 144: offline_query + /v1/devon/offline. Fake organ leg."""
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.offline import format_offline_query, offline_query


def _organ(calls):
    def run(action, **kw):
        calls.append(action)
        if action == "status":
            return {"ok": True,
                    "queue": {"pending": 2, "failed": 1, "synced": 3,
                              "total": 6, "rows": []},
                    "sync_job": {"scheduled": True},
                    "braingate": {"episodes": 0},
                    "matrix": [{"feature": f"f{i}", "level": "full",
                                "notes": "n"} for i in range(5)],
                    "live_connectivity": "unknown from here"}
        if action == "queue":
            rows = [{"id": i, "kind": "send", "entity": "e",
                     "status": "pending" if i % 2 else "failed",
                     "error": ""} for i in range(5)]
            return {"ok": True, "rows": rows, "pending": 2,
                    "failed": 3, "synced": 0, "total": 5}
        if action == "matrix":
            return {"ok": True, "matrix": [
                {"feature": "a", "level": "full", "notes": "x"},
                {"feature": "b", "level": "degraded", "notes": "y"},
                {"feature": "c", "level": "unavailable", "notes": "z"}]}
        if action == "sync":
            return {"ok": True, "drained": 2, "summary": "drained 2"}
        raise AssertionError(action)
    return run


def _explainer(feature):
    if feature == "chat_reply":
        return {"feature": feature, "level": "full", "allowed": True,
                "known": True, "notes": "local"}
    return {"feature": feature, "level": "unavailable",
            "allowed": False, "known": False, "notes": "unlisted"}


def test_home_actions_paging_no_touch():
    calls = []
    for a in ("home", "actions"):
        out = offline_query(a, limit=2, organ=_organ(calls))
        assert out["ok"] and out["total"] == 5 and out["has_more"]
    assert calls == []
    seen, offset = [], 0
    while True:
        page = offline_query("actions", limit=2, offset=offset)
        seen += [s["name"] for s in page["catalogue"]]
        if not page["has_more"]:
            break
        offset += 2
    assert len(seen) == len(set(seen)) == 5
    assert "sync —" in format_offline_query(offline_query("home"))


def test_validation_before_touch():
    calls = []
    organ = _organ(calls)
    for kw in ({"action": "bogus"}, {"action": "queue", "limit": True},
               {"action": "queue", "offset": -1},
               {"action": "matrix", "level": "half"},
               {"action": "queue", "status": "lost"},
               {"action": "explain"},
               {"action": "queue", "level": 3}):
        out = offline_query(organ=organ, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert calls == []


def test_status_paged_matrix_honest_unknown():
    out = offline_query("status", limit=2, offset=2,
                        organ=_organ([]))
    assert out["ok"] and out["total"] == 5 and out["has_more"]
    assert [r["feature"] for r in out["matrix"]] == ["f2", "f3"]
    assert "unknown" in out["live_connectivity"]
    assert "2 pending" in format_offline_query(out)


def test_queue_filter_and_paging():
    out = offline_query("queue", status="pending", limit=1,
                        organ=_organ([]))
    assert out["ok"] and out["total"] == 2 and out["has_more"]
    assert out["rows"][0]["status"] == "pending"
    assert "payload" not in str(out["rows"])
    page2 = offline_query("queue", status="pending", limit=1,
                          offset=1, organ=_organ([]))
    assert page2["rows"][0]["id"] != out["rows"][0]["id"]


def test_matrix_level_filter():
    out = offline_query("matrix", level="degraded", organ=_organ([]))
    assert out["ok"] and out["total"] == 1
    assert out["matrix"][0]["feature"] == "b"
    assert "b: degraded" in format_offline_query(out)


def test_explain_known_and_unknown():
    out = offline_query("explain", feature="chat_reply",
                        explainer=_explainer)
    assert out["ok"] and out["explain"]["allowed"]
    assert "may run" in format_offline_query(out)
    out = offline_query("explain", feature="nope",
                        explainer=_explainer)
    assert not out["ok"] and out["error_kind"] == "not_found"
    assert out["explain"]["known"] is False


def test_sync_and_upstream_and_endpoint(monkeypatch):
    out = offline_query("sync", organ=_organ([]))
    assert out["ok"] and out["write"] and out["result"]["drained"] == 2
    assert "drained 2" in format_offline_query(out)

    def boom(action, **kw):
        raise RuntimeError("queue store gone")
    out = offline_query("queue", organ=boom)
    assert not out["ok"] and out["error_kind"] == "upstream"

    import nomorals.tools.offline as ot
    monkeypatch.setattr(ot, "offline", _organ([]))
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    code, _, body = ep.h_devon_offline(
        req("GET", {"action": "matrix", "level": "full"}))
    assert code == 200 and b'"total": 1' in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_offline(req("GET", {"action": "sync"}))
    assert e.value.status == 400
    code, _, body = ep.h_devon_offline(req("POST", body={"action": "sync"}))
    assert code == 200 and b"drained" in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_offline(req("GET", {"action": "matrix",
                                       "level": "half"}))
    assert e.value.status == 400
