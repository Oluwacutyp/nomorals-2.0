"""Wave 262: tier0_rollback parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals import tier0_rollback as t
from nomorals.tier0_rollback.query import (
    format_tier0_rollback_query, tier0_rollback_is_write,
    tier0_rollback_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_TIER0_JOURNAL_PATH", raising=False)
    monkeypatch.delenv("NM_TIER0_JOURNAL", raising=False)
    t.clear_registry()
    yield
    t.clear_registry()


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = tier0_rollback_query("status", root=root)
    assert out["ok"] and out["stats"]["journal_state"] == "missing"
    assert out["stats"]["last_known"] == 0
    assert out["stats"]["specialists"] == 9
    assert out["stats"]["registry_promotions"] is None
    actions = tier0_rollback_query("actions", root=root, limit=2)
    assert actions["total"] == 32 and len(actions["items"]) == 2
    assert "Tier0 rollback actions" in \
        format_tier0_rollback_query(actions)
    specialists = tier0_rollback_query(
        "specialists", root=root, limit=3)
    assert specialists["total"] == 9 and specialists["has_more"]
    caps = tier0_rollback_query("capabilities", root=root)
    assert caps["total"] == 10 and caps["specialists"] == 9
    assert not os.path.exists(tmp_path / "home")
    assert tier0_rollback_is_write("rollback")
    assert tier0_rollback_is_write("compact-journal")
    assert not tier0_rollback_is_write("list")
    assert not tier0_rollback_is_write(123)


def test_list_promotion_plan_graph_scoped_paged(tmp_path):
    root = str(tmp_path)
    unscoped = tier0_rollback_query("list", root=root)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    t.record_promotion("base", lambda: None,
                       description="foundation",
                       metadata={"api_key": "sekrit", "keep": 1})
    t.record_promotion("top", lambda: None, depends_on=["base"])
    t.record_promotion("side", lambda: None)
    listed = tier0_rollback_query("list", root=root, limit=2,
                                  **WHO)
    assert listed["ok"] and listed["total"] == 3
    assert len(listed["items"]) == 2 and listed["has_more"]
    assert "sekrit" not in json.dumps(listed)
    active = tier0_rollback_query(
        "list", root=root, status="active", contains="found",
        **WHO)
    assert active["total"] == 1
    assert active["items"][0]["name"] == "base"
    one = tier0_rollback_query("promotion", root=root,
                               name="top", **WHO)
    assert one["ok"] and one["promotion"]["depends_on"] == ["base"]
    missing = tier0_rollback_query("promotion", root=root,
                                   name="ghost", **WHO)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    plan = tier0_rollback_query("plan", root=root, **WHO)
    assert plan["ok"] and plan["total"] == 3
    assert plan["items"].index("top") < plan["items"].index("base")
    graph = tier0_rollback_query("graph", root=root, limit=2,
                                 **WHO)
    assert graph["total"] == 3 and graph["edges_total"] == 1
    audit = tier0_rollback_query("audit", root=root, **WHO)
    assert audit["ok"] and audit["audit"]["promotions"] == 3
    status = tier0_rollback_query("status", root=root)
    assert status["stats"]["bound_here"] is True
    assert status["stats"]["registry_promotions"] == 3
    assert "base" not in json.dumps(status["stats"])
    dumped = json.dumps(listed)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path) not in dumped


def test_rollback_cascade_batch_retry_and_failure_truth(tmp_path):
    root = str(tmp_path)
    order = []
    t.record_promotion("base", lambda: order.append("base"))
    t.record_promotion("top", lambda: order.append("top"),
                       depends_on=["base"])
    out = tier0_rollback_query("rollback", root=root, name="base",
                               cascade=True, **WHO)
    assert out["ok"] and order == ["top", "base"]
    assert out["promotion"]["status"] == "rolled_back"
    again = tier0_rollback_query("rollback", root=root,
                                 name="base", **WHO)
    assert again["ok"]  # idempotent, fn ran exactly once
    assert order == ["top", "base"]
    ghost = tier0_rollback_query("rollback", root=root,
                                 name="ghost", **WHO)
    assert not ghost["ok"] and ghost["error_kind"] == "not_found"

    def boom():
        raise RuntimeError("kaboom")

    t.record_promotion("bad", boom)
    t.record_promotion("good", lambda: None)
    failed = tier0_rollback_query("rollback", root=root,
                                  name="bad", **WHO)
    assert not failed["ok"]
    assert failed["error_kind"] == "rollback_failed"
    assert failed["promotion"]["status"] == "rollback_failed"
    batch = tier0_rollback_query(
        "rollback_many", root=root, names=["bad", "good"],
        workers=0, **WHO)
    assert batch["ok"] and batch["rolled_back"] == 1
    assert batch["failed"] == 1
    assert batch["all_rolled_back"] is False
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("transient")

    t.record_promotion("flaky", flaky)
    retried = tier0_rollback_query(
        "retry", root=root, name="flaky", attempts=0,
        backoff_s=0, max_backoff_s=0, **WHO)
    assert retried["ok"]
    assert retried["promotion"]["rollback_attempts"] == 3
    workers = tier0_rollback_query("workers", root=root,
                                   workers=0, names=["a", "b"],
                                   **WHO)
    assert workers["ok"] and workers["unlimited"] is True
    assert workers["workers"] == 2


def test_journal_history_recover_verify_compact_export(tmp_path):
    root = str(tmp_path)
    t.record_promotion("one", lambda: None)
    tier0_rollback_query("rollback", root=root, name="one",
                         **WHO)
    t.record_promotion("two", lambda: None)
    history = tier0_rollback_query("history", root=root, limit=2,
                                   **WHO)
    assert history["ok"] and history["total"] >= 3
    assert len(history["items"]) == 2 and history["has_more"]
    mine = tier0_rollback_query("history", root=root, name="one",
                                **WHO)
    assert all(r["name"] == "one" for r in mine["items"])
    verify = tier0_rollback_query("verify_journal", root=root,
                                  **WHO)
    assert verify["ok"] and verify["verification"]["ok"]
    assert "journal" not in verify["verification"]
    stats = tier0_rollback_query("journal", root=root, **WHO)
    assert stats["journal_stats"]["enabled"] is True
    assert "path" not in stats["journal_stats"]
    recovered = tier0_rollback_query("recover", root=root, **WHO)
    assert recovered["ok"] and recovered["total"] == 2
    assert recovered["recovery"]["orphan_count"] == 0
    exported = tier0_rollback_query("export", root=root,
                                    history_limit=0, **WHO)
    assert exported["ok"] and exported["total"] == 2
    assert exported["export"]["history"] == []
    assert exported["export"]["history_total"] == 0
    assert str(tmp_path) not in json.dumps(exported)
    compacted = tier0_rollback_query("compact_journal",
                                     root=root, **WHO)
    assert compacted["ok"]
    assert compacted["compaction"]["backup_present"] is True
    assert compacted["compaction"]["events_after"] == 2
    assert str(tmp_path) not in json.dumps(compacted)
    after = tier0_rollback_query("recover", root=root, **WHO)
    assert after["total"] == 2  # recover-identical
    forgotten = tier0_rollback_query("forget", root=root,
                                     name="two", **WHO)
    assert forgotten["ok"] and forgotten["forgotten"] is True
    pruned = tier0_rollback_query("prune", root=root,
                                  keep_last=0, **WHO)
    assert pruned["ok"] and pruned["total"] == 1
    assert pruned["items"] == ["one"]
    metrics = tier0_rollback_query("metrics", root=root, **WHO)
    assert metrics["ok"]
    assert "path" not in json.dumps(
        metrics["metrics"]["journal_stats"])
    health = tier0_rollback_query("health", root=root, **WHO)
    assert health["ok"] and health["health"]["status"] in (
        "ok", "degraded")
    qa = tier0_rollback_query("qa", root=root, **WHO)
    assert qa["ok"] and qa["qa"]["ok"]
    stuck = tier0_rollback_query("stuck", root=root,
                                 stuck_after_s=0, **WHO)
    assert stuck["ok"] and stuck["total"] == 0


def test_record_named_unavailable_never_faked(tmp_path):
    root = str(tmp_path)
    journal = tmp_path / "tier0_rollback" / "journal.jsonl"
    before = journal.read_bytes() if journal.exists() else None
    out = tier0_rollback_query(
        "record", root=root, name="json-promo",
        description="no callable here", **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "callable" in out["error"]
    assert t.promotion_status("json-promo") is None
    after = journal.read_bytes() if journal.exists() else None
    assert after == before  # refused record journaled nothing


def test_garbage_named_before_touch(tmp_path):
    root = str(tmp_path / "home")
    cases = [
        {"action": 1},
        {"action": "nope"},
        {"action": "list", "limit": 0, **WHO},
        {"action": "list", "limit": "false", **WHO},
        {"action": "list", "limit": False, **WHO},
        {"action": "list", "status": "bogus", **WHO},
        {"action": "rollback", "name": "x", "cascade": "false",
         **WHO},
        {"action": "rollback", "name": 3, **WHO},
        {"action": "rollback_many", "names": "bare-string",
         **WHO},
        {"action": "rollback_many", "names": ["x", 3], **WHO},
        {"action": "prune", "keep_last": -1, **WHO},
        {"action": "prune", **WHO},
        {"action": "prune", "statuses": "rolled_back", **WHO},
        {"action": "retry", "name": "x", "attempts": "false",
         **WHO},
        {"action": "rollback", "name": "x", "timeout_s": -1,
         **WHO},
        {"action": "proof", "jobs": 0, **WHO},
        {"action": "list", "bogus_field": 1, **WHO},
        {"action": "list", "tenant_id": "bad tenant",
         "owner_id": "alice"},
        {"action": "command",
         "text": "tier0 rollback frobnicate", **WHO},
        {"action": "record", "depends_on": "base", **WHO},
    ]
    for case in cases:
        out = tier0_rollback_query(root=root, **case)
        assert not out["ok"], case
        assert out["error_kind"] == "bad_input", case
    assert not os.path.exists(tmp_path / "home")
    # Sibling laundering classes in the organ modules.
    with pytest.raises(TypeError):
        t.record_promotion("x", lambda: None, force="false")
    with pytest.raises(TypeError):
        t.record_promotion("x", lambda: None, description=3)
    with pytest.raises(ValueError):
        t.record_promotion("x", lambda: None, depends_on=[3])
    with pytest.raises(TypeError):
        t.rollback("x", cascade="false")
    with pytest.raises(ValueError):
        t.rollback("x", timeout="false")
    with pytest.raises(TypeError):
        t.rollback_many(["x"], force="false")
    with pytest.raises(TypeError):
        t.rollback_plan("bare-string")
    with pytest.raises(TypeError):
        t.rollback_plan([3])
    with pytest.raises(TypeError):
        t.prune_registry(statuses="rolled_back")
    with pytest.raises(TypeError):
        t.prune_registry(keep_last="false")
    with pytest.raises(TypeError):
        t.history(limit="false")
    with pytest.raises(TypeError):
        t.record_outcome("x", "false")
    with pytest.raises(TypeError):
        t.rollback_with_retry("x", backoff_s="false")
    with pytest.raises(TypeError):
        t.compact_journal(backup="false")
    with pytest.raises(TypeError):
        t.export_registry(3)
    from nomorals.tier0_rollback.corporation import main
    with pytest.raises(TypeError):
        main("health")


def test_corrupt_symlink_and_cross_home_refused(tmp_path):
    root = tmp_path / "corrupt-home"
    journal = root / "tier0_rollback" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("{not json\n", encoding="utf-8")
    out = tier0_rollback_query("status", root=str(root))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "{not json\n"
    # Scoped verify still names the damage, read-only.
    verify = tier0_rollback_query("verify_journal",
                                  root=str(root), **WHO)
    assert verify["ok"]
    assert verify["verification"]["ok"] is False
    assert verify["verification"]["corrupt_lines"] == 1
    compact = tier0_rollback_query("compact_journal",
                                   root=str(root), **WHO)
    assert not compact["ok"]
    assert journal.read_text(encoding="utf-8") == "{not json\n"
    # Checksum tamper is corrupt too, never compacted over.
    t.clear_registry()
    good = tmp_path / "good"
    t.record_promotion("mine", lambda: None)
    # Bound to tmp_path by the code-surface record: another home
    # is refused, never answered from this registry.
    other = tier0_rollback_query("list", root=str(good), **WHO)
    assert not other["ok"] and other["error_kind"] == "refused"
    assert "mine" not in json.dumps(other)
    linked = tmp_path / "linked"
    linked.symlink_to(tmp_path, target_is_directory=True)
    out = tier0_rollback_query("status", root=str(linked))
    assert not out["ok"] and out["error_kind"] == "refused"


def test_command_main_brain_tool_and_nm_home_seam(
        tmp_path, monkeypatch, capsys):
    root = str(tmp_path)
    t.record_promotion("cli-promo", lambda: None)
    plain = tier0_rollback_query(
        "command", root=root, text="tier0 rollback list", **WHO)
    assert plain["ok"] and plain["action"] == "list"
    assert plain["total"] == 1
    from nomorals.tier0_rollback.__main__ import main
    assert main(["status", "--root", root]) == 0
    assert "Tier0 rollback:" in capsys.readouterr().out
    assert main(["list", "--root", root, "--limit", "2"]) == 0
    assert "Tier0 rollback list" in capsys.readouterr().out
    assert main(["rollback", "cli-promo", "--root", root]) == 0
    assert "Rolled back cli-promo" in capsys.readouterr().out
    # Legacy proof verbs keep their shapes with no query flags.
    assert main(["specialists"]) == 0
    assert "parity_query" in capsys.readouterr().out
    # Brain tool: legacy shapes + query reads, writes refused.
    from nomorals.tools import tier0_rollback as tool_mod
    registered = {}

    class _Registry:
        def register(self, name, **kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    tool = tool_mod.register(_Registry())
    assert tool("health")["ok"]
    listed = tool("list", **WHO)
    assert listed["ok"] and listed["total"] == 1
    refused = tool("rollback", name="cli-promo", **WHO)
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.tier0_rollback.journal import _journal_path
    assert _journal_path().parent.parent.name == ".nomorals"


def test_endpoint_get_post_honesty_and_proof(tmp_path,
                                              monkeypatch):
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/tier0-rollback",
            "devon_tier0_rollback") in ROUTES
    assert "GET /v1/devon/tier0-rollback" in ROUTE_DOCS
    assert "POST /v1/devon/tier0-rollback" in ROUTE_DOCS
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    t.clear_registry()
    t.record_promotion("ep-promo", lambda: None)
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_tier0_rollback(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["specialists"] == 9
    assert "reply" not in payload and "items" not in payload
    assert "ep-promo" not in raw.decode()
    with pytest.raises(HttpError) as exc:
        service.h_devon_tier0_rollback(
            req("GET", query={"action": "list"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_tier0_rollback(
            req("GET", query={"action": "status",
                              "name": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_tier0_rollback(
            req("POST", body={"action": "list"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_tier0_rollback(req(
        "POST", body={"action": "list", **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 1
    assert payload["items"][0]["name"] == "ep-promo"
    assert "tenant-secret" not in raw.decode()
    status, _ct, raw = service.h_devon_tier0_rollback(req(
        "POST", body={"action": "rollback", "name": "ep-promo",
                      **WHO}))
    assert status == 200
    assert json.loads(raw)["promotion"]["status"] == "rolled_back"
    with pytest.raises(HttpError) as exc:
        service.h_devon_tier0_rollback(req(
            "POST", body={"action": "promotion", "name": "ghost",
                          **WHO}))
    assert exc.value.status == 404
    proof = tier0_rollback_query("proof", root=str(tmp_path),
                                 jobs=4, sleep_s=0.01, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    learning = tier0_rollback_query("learning",
                                    root=str(tmp_path), **WHO)
    assert learning["ok"] and "local" in learning["learning"]
    assert str(tmp_path) not in json.dumps(learning)
