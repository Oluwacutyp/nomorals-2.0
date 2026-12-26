"""Wave 283: craft parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.craft.query import craft_is_write, craft_query
from nomorals.craft.query import format_craft_query

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = craft_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 5
    assert out["stats"]["seed_domains"] >= 5
    actions = craft_query("actions", home=home, limit=2)
    assert actions["total"] == 28 and len(actions["items"]) == 2
    assert "Craft actions" in format_craft_query(actions)
    specialists = craft_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 5 and specialists["has_more"]
    caps = craft_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 5
    assert "Craft:" in format_craft_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert craft_is_write("outcome_record")
    assert craft_is_write("proof")
    assert not craft_is_write("compose")
    assert not craft_is_write(123)


def test_missing_ledger_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = craft_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = craft_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    backends = craft_query("backends", home=home, **WHO)
    assert backends["ok"] and backends["backends"]["seed_domains"] >= 5
    assert not os.path.exists(tmp_path / "home")


def test_levels_level_and_derive_honesty(tmp_path):
    home = str(tmp_path / "home")
    levels = craft_query("levels", home=home, limit=2, **WHO)
    assert levels["ok"] and levels["total"] == 6
    assert levels["items"][0]["level"] == "L0"
    level = craft_query("level", home=home, text="l3", **WHO)
    assert level["ok"] and level["level"] == "L3"
    assert level["handoff"] is False and level["grade"] is not None
    handoff = craft_query("level", home=home, level="L5", **WHO)
    assert handoff["handoff"] is True and handoff["grade"] is None
    bad = craft_query("level", home=home, text="L9-secret", **WHO)
    assert not bad["ok"] and "L9-secret" not in json.dumps(bad)
    none = craft_query("derive", home=home, **WHO)
    assert none["ok"] and none["level"] is None
    earned = craft_query("derive", home=home, live_knowledge=True,
                         produced=True, **WHO)
    assert earned["level"] == "L1" and earned["basis"]
    dumped = json.dumps(earned)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_seed_taxonomy_paged_and_not_found(tmp_path):
    home = str(tmp_path / "home")
    domains = craft_query("seed_domains", home=home, limit=2, **WHO)
    assert domains["ok"] and domains["total"] >= 5
    assert domains["has_more"]
    first = domains["items"][0]["id"]
    domain = craft_query("seed_domain", home=home, domain=first,
                         limit=2, **WHO)
    assert domain["ok"] and domain["total"] >= 1
    occs = craft_query("occupations", home=home, domain=first,
                       **WHO)
    assert occs["ok"] and occs["total"] == domain["total"]
    occ = craft_query("occupation", home=home, domain=first,
                      occupation=occs["items"][0]["id"], **WHO)
    assert occ["ok"] and occ["occupation"]["roles"]
    missing = craft_query("seed_domain", home=home,
                          domain="nope-secret", **WHO)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    assert "nope-secret" not in json.dumps(missing)


def test_presets_and_compose_preview(tmp_path):
    home = str(tmp_path / "home")
    presets = craft_query("presets", home=home, **WHO)
    assert presets["ok"] and presets["total"] >= 3
    preset = craft_query("preset", home=home, preset="pipeline",
                         **WHO)
    assert preset["ok"] and preset["total"] >= 2
    bad = craft_query("preset", home=home, preset="nope-secret",
                      **WHO)
    assert not bad["ok"] and "nope-secret" not in json.dumps(bad)
    plan = craft_query("compose", home=home,
                       goal="build a site", preset="pipeline",
                       writes=["site/index.html"], **WHO)
    assert plan["ok"] and plan["total"] == preset["total"]
    assert "nothing opened" in plan["reply"]
    assert not os.path.exists(tmp_path / "home")


def test_outcome_record_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = craft_query("outcome_record", home=home, name="compose",
                       success=False, detail="boom", latency_ms=0,
                       **WHO)
    assert made["ok"] and made["recorded"]
    learning = craft_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    store = craft_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_department_health_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    dept = craft_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 5
    health = craft_query("health", home=home, **WHO)
    assert health["ok"] and health["health"]["ok"]
    doctor = craft_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    qa = craft_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("compose", {}),
        ("compose", {"goal": 123}),
        ("compose", {"goal": "x", "writes": "abc"}),
        ("compose", {"goal": "x", "writes": ["ok", 3]}),
        ("derive", {"produced": "false"}),
        ("level", {}),
        ("seed_domain", {}),
        ("occupation", {"domain": "software"}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = craft_query(action, **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not craft_query(123, home=home)["ok"]
    assert not craft_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.craft.composer import ComposerError, compose_plan
    from nomorals.craft.department import record_craft_outcome
    with pytest.raises(ValueError):
        record_craft_outcome("compose", "false")
    with pytest.raises(ComposerError):
        compose_plan("goal", writes="abc")
    with pytest.raises(ComposerError):
        compose_plan(123)


def test_corrupt_and_symlink_ledger_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = craft_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = craft_query("outcome_record", home=str(home), name="x",
                        success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = craft_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path, monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = craft_query("command", home=home, text="craft health",
                        **WHO)
    assert plain["ok"] and plain["action"] == "health"
    plain_level = craft_query("command", home=home,
                              text="craft level L2", **WHO)
    assert plain_level["ok"] and plain_level["level"] == "L2"
    dispatched = craft_query("dispatch", home=home,
                             text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.craft.__main__ import main
    assert main(["status", "--home", home]) == 0
    assert "Craft:" in capsys.readouterr().out
    assert main(["specialists", "--home", home, "--limit", "2",
                 "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "specialists"
    assert main(["demo"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["seed_domains"] >= 5
    # Brain tool parity delegation, legacy shape preserved.
    from nomorals.tools.craft_department import register

    class _Registry:
        def __init__(self):
            self.fn = None

        def register(self, *a, **k):
            def deco(fn):
                self.fn = fn
                return fn
            return deco

    registry = _Registry()
    register(registry)
    tool_out = registry.fn("level", text="L4", home=home)
    assert tool_out["ok"] and tool_out["handoff"] is True
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/craft", "devon_craft") in ROUTES
    assert "GET /v1/devon/craft" in ROUTE_DOCS
    assert "POST /v1/devon/craft" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_craft(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    # health above recorded a true-label outcome into the ledger
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_craft(req("GET", query={"action": "compose"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_craft(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_craft(req("POST", body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_craft(req(
        "POST", body={"action": "compose", "goal": "build a site",
                      "preset": "pipeline", **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] >= 2
    assert "tenant-secret" not in raw.decode()
