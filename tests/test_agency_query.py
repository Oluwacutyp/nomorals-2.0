"""Wave 293: agency parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.agency.query import (
    agency_is_write, agency_query, format_agency_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = agency_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 20
    actions = agency_query("actions", home=home, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Agency actions" in format_agency_query(actions)
    specialists = agency_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 20 and specialists["has_more"]
    caps = agency_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 20
    leads = agency_query("lead_states", home=home, limit=2)
    assert leads["total"] == 11 and leads["lead_states_total"] == 11
    assert agency_query("modules", home=home)["total"] >= 20
    assert "Agency:" in format_agency_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert agency_is_write("outcome_record")
    assert agency_is_write("proof")
    assert not agency_is_write("gig")
    assert not agency_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = agency_query("health", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = agency_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    metrics = agency_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    assert not os.path.exists(tmp_path / "home")


def test_gig_deal_social_zero_honoured(tmp_path):
    home = str(tmp_path / "home")
    gig = agency_query("gig", home=home, advertised_payout=100,
                       win_probability=0.5, **WHO)
    assert gig["ok"] and gig["gig"]["expected_net"] == 50.0
    zero = agency_query("gig", home=home, advertised_payout=0,
                        win_probability=0, costs=0, hours=0, **WHO)
    assert zero["ok"] and zero["gig"]["expected_net"] == 0
    assert zero["gig"]["recommendation"] == "skip"
    deal = agency_query("deal", home=home, needed=True,
                        discount_pct=60, price=40, landed_price=45,
                        historical_low=50, **WHO)
    assert deal["deal"]["is_saving"] is True
    unneeded = agency_query("deal", home=home, needed=False,
                            discount_pct=60, price=40,
                            landed_price=45, historical_low=50,
                            **WHO)
    assert unneeded["deal"]["is_saving"] is False
    social = agency_query("social", home=home, unanswered=0,
                          promised_replies=0, milestones=0, **WHO)
    assert social["ok"]
    assert social["social"]["next_action"].startswith("silence")
    promised = agency_query("social", home=home, promised_replies=1,
                            **WHO)
    assert "promised" in promised["social"]["next_action"]
    dumped = json.dumps(gig)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped
    assert not os.path.exists(tmp_path / "home")


def test_department_health_qa_doctor_sizing(tmp_path):
    home = str(tmp_path / "home")
    dept = agency_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 20
    assert agency_query("health", home=home, **WHO)["health"]["ok"]
    assert agency_query("doctor", home=home, **WHO)["ok"]
    qa = agency_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 1
    sizing = agency_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["requested_workers"] == 0


def test_outcome_proof_and_learning(tmp_path):
    home = str(tmp_path / "home")
    made = agency_query("outcome_record", home=home, name="gig",
                        success=False, detail="boom",
                        latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = agency_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    proof = agency_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    store = agency_query("store", home=home, **WHO)
    assert store["store"]["state"] in ("ready", "missing")


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("gig", {"advertised_payout": "false",
                 "win_probability": 0.5}),
        ("gig", {"advertised_payout": 100,
                 "win_probability": True}),
        ("gig", {"advertised_payout": 100,
                 "win_probability": 1.5}),
        ("gig", {"advertised_payout": -1,
                 "win_probability": 0.5}),
        ("deal", {"needed": "false", "discount_pct": 60,
                  "price": 40, "landed_price": 45,
                  "historical_low": 50}),
        ("deal", {"needed": True, "discount_pct": 60,
                  "price": "false", "landed_price": 45,
                  "historical_low": 50}),
        ("social", {"unanswered": "false"}),
        ("social", {"unanswered": -1}),
        ("social", {"stop_signal": "false"}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}), ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = agency_query(action,
                           **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not agency_query(123, home=home)["ok"]
    assert not agency_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.agency.department import (
        agency_sizing, record_agency_outcome,
        run_agency_department, speed_proof)
    from nomorals.agency.domains import (
        advance_lead, evaluate_deal, score_gig,
        social_next_action)
    assert score_gig(advertised_payout=0,
                     win_probability=0)["expected_net"] == 0
    with pytest.raises(ValueError):
        score_gig(advertised_payout="false", win_probability=0.5)
    with pytest.raises(ValueError):
        score_gig(advertised_payout=100, win_probability=0.5,
                  scam_indicators="unlock fee")
    with pytest.raises(ValueError):
        evaluate_deal(needed="false", discount_pct=60, price=40,
                      landed_price=45, historical_low=50)
    with pytest.raises(ValueError):
        social_next_action(unanswered="false", promised_replies=0,
                           milestones=0)
    with pytest.raises(ValueError):
        advance_lead(123, "qualified")
    with pytest.raises(ValueError):
        record_agency_outcome("gig", "false")
    with pytest.raises(ValueError):
        agency_sizing(123)
    with pytest.raises(ValueError):
        speed_proof(initiatives=0)
    assert run_agency_department(123)["ok"] is False


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    journal = home / "department_learning" / "journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("not json at all\n", encoding="utf-8")
    store = agency_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    write = agency_query("outcome_record", home=str(home),
                         name="x", success=True, **WHO)
    assert not write["ok"] and write["error_kind"] == "unavailable"
    assert journal.read_text(encoding="utf-8") == "not json at all\n"
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = agency_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(tmp_path,
                                               monkeypatch,
                                               capsys):
    home = str(tmp_path / "home")
    plain = agency_query("command", home=home,
                         text="agency specialists deliberation",
                         **WHO)
    assert plain["ok"] and plain["action"] == "specialists"
    assert plain["total"] >= 1
    dispatched = agency_query("dispatch", home=home,
                              text="specialists", **WHO)
    assert dispatched["ok"]
    from nomorals.agency.__main__ import _main
    assert _main(["actions", "--home", home, "--limit", "2"]) == 0
    assert "Agency actions" in capsys.readouterr().out
    assert _main(["gig", "--advertised-payout", "100",
                  "--win-probability", "0.5",
                  "--home", home, "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["gig"]["expected_net"] == 50.0
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["ok"] is True
    from nomorals.tools.agency_department import register

    class _Registry:
        def __init__(self):
            self.fns = {}

        def register(self, name, **kwargs):
            def deco(fn):
                self.fns[name] = fn
                return fn
            return deco

    registry = _Registry()
    register(registry)
    tool = registry.fns["agency_department"]
    tool_out = tool("gig", advertised_payout=100,
                    win_probability=0.5, home=home)
    assert tool_out["ok"] and tool_out["gig"]["expected_net"] == 50.0
    legacy_tool = tool("metrics")
    assert legacy_tool["ok"] is True
    assert tool(123)["ok"] is False
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/agency",
            "devon_agency") in EP_ROUTES
    assert ("POST", "/v1/devon/agency",
            "devon_agency") in EP_ROUTES
    assert "GET /v1/devon/agency" in ROUTE_DOCS
    assert "POST /v1/devon/agency" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_agency(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] in ("missing", "ready")
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_agency(req("GET",
                                   query={"action": "gig"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_agency(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_agency(req("POST",
                                   body={"action": "health"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_agency(req(
        "POST", body={"action": "gig", "advertised_payout": 0,
                      "win_probability": 0, **WHO}))
    payload = json.loads(raw)
    assert status == 200
    assert payload["gig"]["expected_net"] == 0
    assert "tenant-secret" not in raw.decode()
