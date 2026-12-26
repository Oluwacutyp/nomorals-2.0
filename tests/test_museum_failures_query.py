"""Wave 261: museum_failures parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals import museum_failures as m
from nomorals.museum_failures.query import (
    format_museum_failures_query, museum_failures_is_write,
    museum_failures_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    m.clear_failures()
    yield
    m.clear_failures()


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = museum_failures_query("status", root=root)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["kept"] == 0
    assert out["stats"]["total_ever"] == 0
    assert out["stats"]["specialists"] == 8
    actions = museum_failures_query("actions", root=root, limit=2)
    assert actions["total"] == 32 and len(actions["items"]) == 2
    assert "Museum failures actions" in \
        format_museum_failures_query(actions)
    specialists = museum_failures_query(
        "specialists", root=root, limit=3)
    assert specialists["total"] == 8 and specialists["has_more"]
    caps = museum_failures_query("capabilities", root=root)
    assert caps["total"] == 10 and caps["specialists"] == 8
    assert not os.path.exists(tmp_path / "home")
    assert museum_failures_is_write("record")
    assert museum_failures_is_write("prune")
    assert not museum_failures_is_write("recent")
    assert not museum_failures_is_write(123)


def test_record_recent_query_groups_scoped_paged(tmp_path):
    root = str(tmp_path)
    unscoped = museum_failures_query("recent", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    for _ in range(3):
        rec = museum_failures_query(
            "record", root=root, site="museum.index",
            message="boom", **WHO)
        assert rec["ok"] and rec["durable"]
    museum_failures_query("record", root=root, site="museum.send",
                          message="nope", exc_type="KeyError",
                          **WHO)
    recent = museum_failures_query("recent", root=root, limit=2,
                                   **WHO)
    assert recent["ok"] and recent["total"] == 4
    assert len(recent["items"]) == 2 and recent["has_more"]
    assert recent["total_ever"] == 4
    found = museum_failures_query(
        "query", root=root, site="museum.index",
        contains="BOOM", **WHO)
    assert found["total"] == 3
    groups = museum_failures_query("groups", root=root, **WHO)
    assert groups["total"] == 2
    assert groups["items"][0]["count"] == 3
    assert groups["items"][0]["acknowledged"] is False
    count = museum_failures_query("count", root=root, **WHO)
    assert count["total_ever"] == 4
    status = museum_failures_query("status", root=root)
    assert status["stats"]["kept"] == 4
    assert status["stats"]["bound_here"] is True
    dumped = json.dumps(recent)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path) not in dumped


def test_analytics_reports_and_retention_plan(tmp_path):
    root = str(tmp_path)
    for i in range(5):
        museum_failures_query("record", root=root, site="a.site",
                              message=f"e{i % 2}", **WHO)
    trend = museum_failures_query(
        "trend", root=root, bucket_s=3600, buckets=4, **WHO)
    assert trend["ok"] and len(trend["trend"]["buckets"]) == 4
    assert trend["trend"]["in_window"] == 5
    alerts = museum_failures_query(
        "alerts", root=root, threshold=0, **WHO)
    assert alerts["ok"] and alerts["alert"]["firing"] is True
    assert alerts["alert"]["threshold"] == 0
    site = museum_failures_query("site_report", root=root,
                                 site="a.site", **WHO)
    assert site["ok"] and site["report"]["count"] == 5
    missing = museum_failures_query("site_report", root=root,
                                    site="no.site", **WHO)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    fp = museum_failures_query("groups", root=root, **WHO)[
        "items"][0]["fingerprint"]
    report = museum_failures_query(
        "fingerprint_report", root=root, fingerprint=fp, **WHO)
    assert report["ok"] and report["report"]["count"] >= 2
    plan = museum_failures_query(
        "retention_plan", root=root, keep_last=0, **WHO)
    assert plan["ok"] and plan["plan"]["would_remove"] == 5
    assert museum_failures_query(
        "count", root=root, **WHO)["total_ever"] == 5
    metrics = museum_failures_query("metrics", root=root, **WHO)
    assert metrics["metrics"]["total"] == 5
    assert metrics["metrics"]["kept"] == 5
    health = museum_failures_query("health", root=root, **WHO)
    assert health["ok"] and health["health"]["status"] in (
        "ok", "degraded")
    qa = museum_failures_query("qa", root=root, **WHO)
    assert qa["ok"] and qa["qa"]["ok"]
    writer = museum_failures_query("writer", root=root, **WHO)
    assert writer["ok"] and "pending" in writer["writer"]
    assert "store_last_error" not in json.dumps(writer)
    fmt = museum_failures_query("format", root=root, limit=2,
                                **WHO)
    assert "museum failures" in fmt["reply"]


def test_ack_export_import_prune_roundtrip(tmp_path):
    root = str(tmp_path)
    museum_failures_query("record", root=root, site="s",
                          message="one", **WHO)
    fp = museum_failures_query("groups", root=root, **WHO)[
        "items"][0]["fingerprint"]
    ack = museum_failures_query("acknowledge", root=root,
                                fingerprint=fp, **WHO)
    assert ack["ok"] and ack["acknowledged"]
    assert ack["persisted"] is False  # honest: memory + bundles
    acked = museum_failures_query("acknowledged", root=root, **WHO)
    assert acked["total"] == 1
    bundle = museum_failures_query("export", root=root, **WHO)
    assert bundle["ok"] and bundle["total"] == 1
    assert bundle["bundle"]["failures"][0]["message"] == "one"
    assert "path" not in bundle["bundle"]
    again = museum_failures_query(
        "import", root=root,
        rows=bundle["bundle"]["failures"], **WHO)
    assert again["ok"] and again["imported"] == 0
    assert again["skipped_duplicate"] == 1
    fresh = museum_failures_query(
        "import", root=root,
        rows=[{"ts": 1000.0, "site": "old", "exc_type": "E",
               "message": "imported"}, {"bogus": 1}], **WHO)
    assert fresh["imported"] == 1
    assert fresh["skipped_malformed"] == 1
    unack = museum_failures_query("unacknowledge", root=root,
                                  fingerprint=fp, **WHO)
    assert unack["ok"] and unack["acknowledged"] is False
    gone = museum_failures_query("unacknowledge", root=root,
                                 fingerprint=fp, **WHO)
    assert not gone["ok"] and gone["error_kind"] == "not_found"
    pruned = museum_failures_query("prune", root=root,
                                   keep_last=1, **WHO)
    assert pruned["ok"] and pruned["kept"] == 1
    assert pruned["total"] >= 2  # ever-count preserved
    flushed = museum_failures_query("flush", root=root, **WHO)
    assert flushed["ok"] and flushed["durable"]


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path / "home")
    cases = [
        {"action": 1},
        {"action": "nope"},
        {"action": "recent", "limit": 0, **WHO},
        {"action": "recent", "limit": "false", **WHO},
        {"action": "recent", "limit": False, **WHO},
        {"action": "prune", "keep_last": -1, **WHO},
        {"action": "prune", **WHO},
        {"action": "alerts", "threshold": "false", **WHO},
        {"action": "trend", "buckets": 0, **WHO},
        {"action": "trend", "bucket_s": 0, **WHO},
        {"action": "import", "rows": "bare-string", **WHO},
        {"action": "import", "rows": [{"ts": 1}], "dedup": "false",
         **WHO},
        {"action": "record", "site": "s", **WHO},
        {"action": "record", "site": 3, "message": "x", **WHO},
        {"action": "acknowledge", "fingerprint": 3, **WHO},
        {"action": "recent", "bogus_field": 1, **WHO},
        {"action": "recent", "tenant_id": "bad tenant",
         "owner_id": "alice"},
        {"action": "command", "text": "museum failures frobnicate",
         **WHO},
        {"action": "proof", "burst": 0, **WHO},
        {"action": "flush", "timeout_s": -1, **WHO},
    ]
    for case in cases:
        out = museum_failures_query(root=root, **case)
        assert not out["ok"], case
        assert out["error_kind"] == "bad_input", case
    assert not os.path.exists(tmp_path / "home")
    # Sibling laundering classes in the organ modules.
    assert m.Failure.from_dict(
        {"ts": True, "site": "s", "exc_type": "E",
         "message": "x"}) is None
    assert m.Failure.from_dict(
        {"ts": 1.0, "site": 3, "exc_type": "E",
         "message": "x"}) is None
    with pytest.raises(TypeError):
        m.import_failures("bare-string")
    with pytest.raises(TypeError):
        m.import_failures([], dedup="false")
    with pytest.raises(TypeError):
        m.acknowledge(3)
    with pytest.raises(TypeError):
        m.query(limit="false")
    with pytest.raises(TypeError):
        m.trend(buckets=1.5)
    with pytest.raises(TypeError):
        m.flush(timeout="false")
    with pytest.raises(TypeError):
        m.parallel_map(lambda n: n, [1], owner="false")
    with pytest.raises(TypeError):
        m.record_outcome("x", "false")
    from nomorals.museum_failures.corporation import main
    with pytest.raises(TypeError):
        main("health")


def test_corrupt_symlink_and_cross_home_refused(tmp_path):
    root = tmp_path / "corrupt-home"
    store = root / "failures" / "museum.json"
    store.parent.mkdir(parents=True)
    store.write_text("{not json", encoding="utf-8")
    out = museum_failures_query("status", root=str(root))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert store.read_text(encoding="utf-8") == "{not json"
    store.write_text(json.dumps(
        {"version": 1, "total": 1,
         "entries": [{"ts": "x", "site": "s", "exc_type": "E",
                      "message": "m"}]}), encoding="utf-8")
    out = museum_failures_query("recent", root=str(root), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    linked = tmp_path / "linked"
    linked.symlink_to(tmp_path, target_is_directory=True)
    out = museum_failures_query("status", root=str(linked))
    assert not out["ok"] and out["error_kind"] == "refused"
    # Bound to tmp_path by the fixture: another home is refused,
    # never answered from this ledger.
    museum_failures_query("record", root=str(tmp_path), site="s",
                          message="mine", **WHO)
    other = museum_failures_query(
        "recent", root=str(tmp_path / "other"), **WHO)
    assert not other["ok"] and other["error_kind"] == "refused"
    assert "mine" not in json.dumps(other)


def test_command_main_and_nm_home_seam(tmp_path, monkeypatch,
                                       capsys):
    root = str(tmp_path)
    plain = museum_failures_query(
        "command", root=root, text="museum failures groups",
        **WHO)
    assert plain["ok"] and plain["action"] == "groups"
    rec = museum_failures_query(
        "command", root=root,
        text="museum failures record cli.site hello world", **WHO)
    assert rec["ok"] and rec["failure"]["site"] == "cli.site"
    assert rec["failure"]["message"] == "hello world"
    from nomorals.museum_failures.__main__ import main
    assert main(["status", "--root", root]) == 0
    assert "Museum failures:" in capsys.readouterr().out
    assert main(["recent", "--root", root, "--limit", "2"]) == 0
    assert "Museum failures recent" in capsys.readouterr().out
    assert main(["record", "cli.two", "again", "--root", root]) == 0
    assert "Recorded" in capsys.readouterr().out
    # Legacy proof verbs keep their shapes with no query flags.
    assert main(["specialists"]) == 0
    assert "failure_ledger" in capsys.readouterr().out
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.failure_store import home_dir
    assert home_dir().name == ".nomorals"
    assert str(home_dir()) != "   "


def test_endpoint_get_post_honesty(tmp_path, monkeypatch):
    from nomorals.api.devon_endpoints import (
        DevonEndpoints, HttpError)
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    m.clear_failures()
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_museum_failures(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["specialists"] == 8
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_museum_failures(
            req("GET", query={"action": "recent"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_museum_failures(
            req("GET", query={"action": "status",
                              "site": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_museum_failures(
            req("POST", body={"action": "recent"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_museum_failures(req(
        "POST", body={"action": "record", "site": "ep.site",
                      "message": "via endpoint", **WHO}))
    assert status == 200 and json.loads(raw)["durable"]
    status, _ct, raw = service.h_devon_museum_failures(req(
        "POST", body={"action": "recent", **WHO}))
    payload = json.loads(raw)
    assert payload["total"] == 1
    assert payload["items"][0]["message"] == "via endpoint"
    assert "tenant-secret" not in raw.decode()
    with pytest.raises(HttpError) as exc:
        service.h_devon_museum_failures(req(
            "POST", body={"action": "site_report",
                          "site": "no.site", **WHO}))
    assert exc.value.status == 404


def test_proof_and_learning_scoped(tmp_path):
    root = str(tmp_path)
    museum_failures_query("record", root=root, site="keep",
                          message="real", **WHO)
    before = museum_failures_query(
        "count", root=root, **WHO)["total_ever"]
    proof = museum_failures_query("proof", root=root, burst=30,
                                  **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    after = museum_failures_query(
        "count", root=root, **WHO)["total_ever"]
    assert after == before  # net-zero
    learning = museum_failures_query("learning", root=root, **WHO)
    assert learning["ok"] and "local" in learning["learning"]
    assert str(tmp_path) not in json.dumps(learning)
