"""Wave 271: autonomy parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.autonomy.query import (
    autonomy_is_write, autonomy_query, format_autonomy_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = autonomy_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["capabilities"] >= 20
    actions = autonomy_query("actions", home=home, limit=2)
    assert actions["total"] == 33 and len(actions["items"]) == 2
    assert "Autonomy actions" in format_autonomy_query(actions)
    ladder = autonomy_query("ladder", home=home, limit=2)
    assert ladder["total"] == 5 and ladder["has_more"]
    assert ladder["items"][0]["priority"] == "safety"
    caps = autonomy_query("capabilities", home=home, limit=3)
    assert caps["total"] >= 20
    specialists = autonomy_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 15
    assert "Autonomy:" in format_autonomy_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert autonomy_is_write("why_record")
    assert autonomy_is_write("usage_used")
    assert not autonomy_is_write("why_list")
    assert not autonomy_is_write(123)


def test_why_record_list_explain_no_identity_echo(tmp_path):
    home = str(tmp_path / "home")
    unscoped = autonomy_query("why_list", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    empty = autonomy_query("why_last", home=home, **WHO)
    assert not empty["ok"] and empty["error_kind"] == "not_found"
    made = autonomy_query(
        "why_record", home=home, what_fired="presence digest",
        evidence={"signal": "idle"}, did="prepared briefing",
        happened="delivered", ts=0, **WHO)
    assert made["ok"] and made["firing_id"].startswith("fire-")
    last = autonomy_query("why_last", home=home, **WHO)
    assert last["ok"] and last["why"]["ts"] == 0
    assert "presence digest" in last["reply"]
    one = autonomy_query("why", home=home,
                         firing_id=made["firing_id"], **WHO)
    assert one["ok"]
    missing = autonomy_query("why", home=home,
                             firing_id="fire-nope", **WHO)
    assert missing["error_kind"] == "not_found"
    listed = autonomy_query("why_list", home=home, limit=1, **WHO)
    assert listed["ok"] and listed["total"] == 1
    filtered = autonomy_query(
        "why_list", home=home, contains="sekrit-zzz", **WHO)
    assert filtered["total"] == 0
    dumped = json.dumps(last)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_preemptions_and_ladder_verdicts(tmp_path):
    home = str(tmp_path / "home")
    verdict = autonomy_query(
        "should_preempt", home=home, current="background",
        incoming="safety", **WHO)
    assert verdict["ok"] and verdict["should_preempt"]
    equal = autonomy_query(
        "should_preempt", home=home, current="ambient",
        incoming="ambient", **WHO)
    assert not equal["should_preempt"]
    unknown = autonomy_query(
        "should_preempt", home=home, current="whenever",
        incoming="safety", **WHO)
    assert not unknown["ok"]  # named, never laundered to scheduled
    logged = autonomy_query(
        "preempt_log", home=home, victim="research tick",
        preempted_by="owner request", victim_priority="background",
        incoming_priority="owner-direct", ts=0, **WHO)
    assert logged["ok"]
    rows = autonomy_query("preemptions", home=home, **WHO)
    assert rows["total"] == 1
    assert rows["items"][0]["incoming_priority"] == "owner-direct"


def test_usage_prep_verdicts_immutable(tmp_path):
    home = str(tmp_path / "home")
    rate = autonomy_query("usage_rate", home=home, **WHO)
    assert rate["ok"] and rate["usage_rate"]["rate"] is None
    made = autonomy_query("usage_record", home=home,
                          title="morning briefing", kind="briefing",
                          **WHO)
    assert made["ok"] and made["item_id"].startswith("prep-")
    pending = autonomy_query("usage", home=home, state="pending",
                             **WHO)
    assert pending["total"] == 1
    used = autonomy_query("usage_used", home=home,
                          item_id=made["item_id"], **WHO)
    assert used["ok"] and used["usage_rate"]["rate"] == 1.0
    again = autonomy_query("usage_unused", home=home,
                           item_id=made["item_id"], **WHO)
    assert not again["ok"] and again["error_kind"] == "refused"
    missing = autonomy_query("usage_used", home=home,
                             item_id="prep-nope", **WHO)
    assert missing["error_kind"] == "not_found"


def test_rhythm_budget_interruption_evaluations(tmp_path):
    home = str(tmp_path / "home")
    rhythm = autonomy_query("rhythm", home=home, quiet_start=0,
                            quiet_end=0, intensity="high",
                            busy=True, now=0, **WHO)
    assert rhythm["ok"] and not rhythm["rhythm"]["quiet"]
    held = autonomy_query("should_fire", home=home,
                          priority="ambient", busy=True, **WHO)
    assert held["ok"] and not held["should_fire"]
    forced = autonomy_query("should_fire", home=home,
                            priority="ambient", busy=True,
                            force=True, **WHO)
    assert forced["should_fire"]
    safety = autonomy_query("should_fire", home=home,
                            priority="safety", busy=True, **WHO)
    assert safety["should_fire"]
    unlimited = autonomy_query(
        "budget_check", home=home, organ="research",
        ceiling_tokens=0, spent_tokens=10**9, **WHO)
    assert unlimited["ok"] and unlimited["budget"]["allowed"]
    capped = autonomy_query(
        "budget_check", home=home, organ="research",
        ceiling_tokens=100, spent_tokens=100, **WHO)
    assert not capped["budget"]["allowed"]
    owner = autonomy_query(
        "budget_check", home=home, organ="research",
        ceiling_tokens=100, spent_tokens=100,
        priority="owner-direct", **WHO)
    assert owner["budget"]["allowed"]
    quiet = autonomy_query(
        "interruption", home=home, priority="background",
        urgency=0, importance=0, interruptibility=0, now=0,
        **WHO)
    assert quiet["ok"]
    assert quiet["interruption"]["decision"] in ("defer", "drop")


def test_department_health_metrics_learning_sizing_qa(tmp_path):
    home = str(tmp_path / "home")
    dept = autonomy_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 15
    assert dept["department_status"]["registry"][
        "uncovered_modules"] == []
    health = autonomy_query("health", home=home, **WHO)
    assert health["ok"] and health["health"]["ok"]
    metrics = autonomy_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    learning = autonomy_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    sizing = autonomy_query("sizing", home=home, profile="termux",
                            **WHO)
    assert sizing["ok"] and sizing["sizing"]
    bad = autonomy_query("sizing", home=home, profile="toaster",
                         **WHO)
    assert not bad["ok"]
    qa = autonomy_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["qa"]["ok"] and qa["total"] >= 5
    store = autonomy_query("store", home=home, **WHO)
    assert store["ok"] and store["store"]["state"] == "missing"
    power = autonomy_query("power", home=home, **WHO)
    assert power["ok"] and "shed_level" in power


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"limit": "2"}), ("status", {"bogus": 1}),
        ("why_record", {"what_fired": "x", "evidence": "bare"}),
        ("why_record", {"what_fired": ["x"]}),
        ("should_fire", {"busy": "false"}),
        ("should_fire", {"force": 1}),
        ("rhythm", {"quiet_start": 24}),
        ("rhythm", {"quiet_start": True}),
        ("rhythm", {"intensity": "loud"}),
        ("budget_check", {"ceiling_tokens": -1}),
        ("budget_check", {"ceiling_tokens": "0"}),
        ("interruption", {"urgency": 2}),
        ("interruption", {"urgency": "0"}),
        ("usage", {"state": "maybe"}),
        ("why", {}), ("usage_used", {}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = autonomy_query(action, **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not autonomy_query(123, home=home)["ok"]
    assert not autonomy_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    root = home / "autonomy"
    root.mkdir(parents=True)
    why = root / "why.jsonl"
    why.write_text('{"id": "fire-1", "what_fired": "tick"}\n'
                   "not json\n", encoding="utf-8")
    store = autonomy_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    assert store["store"]["why"]["corrupt_lines"] == 1
    listed = autonomy_query("why_list", home=str(home), **WHO)
    assert listed["ok"] and listed["total"] == 1
    assert listed["corrupt_lines"] == 1
    write = autonomy_query("why_record", home=str(home),
                           what_fired="x", **WHO)
    assert not write["ok"]
    assert write["error_kind"] == "unavailable"
    assert "not json" in why.read_text(encoding="utf-8")
    usage = root / "usage.json"
    usage.write_text("{broken", encoding="utf-8")
    blocked = autonomy_query("usage_record", home=str(home),
                             title="x", **WHO)
    assert blocked["error_kind"] == "unavailable"
    assert usage.read_text(encoding="utf-8") == "{broken"
    assert not list(root.glob("*.corrupt-*"))
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = autonomy_query("why_list", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"
    # Sibling strictness in the organ itself.
    from nomorals.autonomy.rhythm import OwnerRhythm
    from nomorals.autonomy.usage import UsageTracker
    from nomorals.autonomy.why import WhyStore
    with pytest.raises(ValueError):
        OwnerRhythm(busy="false")
    with pytest.raises(ValueError):
        OwnerRhythm().set_busy("false")
    with pytest.raises(TypeError):
        UsageTracker().record_prep(["bare", "list"])
    ws = WhyStore(why)
    assert ws.corrupt_lines == 1 and ws.recent(limit=0) == []


def test_command_main_tool_and_endpoint(tmp_path, monkeypatch,
                                        capsys):
    home = str(tmp_path / "home")
    plain = autonomy_query("command", home=home,
                           text="autonomy ladder", limit=2, **WHO)
    assert plain["ok"] and plain["action"] == "ladder"
    dispatched = autonomy_query("dispatch", home=home,
                                text="usage_rate", **WHO)
    assert dispatched["ok"]
    from nomorals.autonomy.__main__ import main
    assert main(["status", "--home", home]) == 0
    assert "Autonomy:" in capsys.readouterr().out
    assert main(["ladder", "--home", home, "--limit", "2",
                 "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["total"] == 5
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.tools.autonomy_department import register
    captured = {}

    class _Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = fn
                return fn
            return deco

    register(_Registry())
    tool = captured["autonomy_department"]
    assert tool("health")["ok"]
    assert tool("ladder")["ok"]
    assert not tool("why_record")["ok"]  # writes named, not faked
    assert not tool(123)["ok"]
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/autonomy", "devon_autonomy") in ROUTES
    assert "GET /v1/devon/autonomy" in ROUTE_DOCS
    assert "POST /v1/devon/autonomy" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_autonomy(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["store_state"] == "missing"
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_autonomy(
            req("GET", query={"action": "why_record"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_autonomy(
            req("GET", query={"action": "status",
                              "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_autonomy(
            req("POST", body={"action": "why_list"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_autonomy(req(
        "POST", body={"action": "why_list", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 0
    assert "tenant-secret" not in raw.decode()
