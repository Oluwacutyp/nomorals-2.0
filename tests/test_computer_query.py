"""Wave 288: computer parity query."""
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.computer.query import (
    computer_is_write, computer_query, format_computer_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def _seed(home):
    comp = home / "computer"
    comp.mkdir(parents=True)
    (comp / "sessions.json").write_text(json.dumps({
        "schema": "nomorals.computer.sessions/v1",
        "sessions": {"desk-secret": {
            "id": "desk-secret", "mode": "host",
            "display": ":99-secret", "state": "open",
            "created": 1.0, "last_activity": 2.0,
            "mission": "mission-secret", "width": 1280,
            "height": 1024, "xvfb_pid": 0,
            "auth_path": str(home / "auth-secret"),
            "owner_stop": True, "takeover": False,
            "takeover_by": "", "note": "note-secret"}}}),
        encoding="utf-8")
    (comp / "journal.jsonl").write_text(
        json.dumps({"ts": 1, "session": "desk-secret",
                    "event": "run_started",
                    "goal": "goal-secret"}) + "\n"
        + json.dumps({"ts": 2, "session": "desk-secret",
                      "event": "action_refused"}) + "\n",
        encoding="utf-8")
    failures = home / "failures"
    failures.mkdir()
    (failures / "computer.json").write_text(json.dumps({
        "version": 1, "total": 1, "entries": [{
            "ts": 1.0, "site": "sessions act",
            "exc_type": "DriverError",
            "message": "secret-path-message"}]}),
        encoding="utf-8")


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = computer_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 12
    actions = computer_query("actions", home=home, limit=2)
    assert actions["total"] == 38 and len(actions["items"]) == 2
    assert "Computer actions" in format_computer_query(actions)
    specialists = computer_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 12 and specialists["has_more"]
    caps = computer_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 12
    assert "Computer:" in format_computer_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert computer_is_write("act")
    assert computer_is_write("run")
    assert computer_is_write("stop")
    assert not computer_is_write("perceive")
    assert not computer_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = computer_query("sessions", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    for action in ("store", "sessions", "journal", "failures",
                   "health", "metrics", "learning",
                   "availability"):
        out = computer_query(action, home=home, **WHO)
        assert out["ok"], (action, out)
    store = computer_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    avail = computer_query("availability", home=home, **WHO)
    assert avail["availability"]["available"] is None
    assert avail["availability"]["probed"] is False
    for action, fields in (("perceive", {}), ("windows", {}),
                           ("act", {"kind": "click",
                                    "args": {"x": 0, "y": 0}}),
                           ("run", {"goal": "goal-secret",
                                    "max_steps": 0})):
        out = computer_query(action, home=home, **fields, **WHO)
        assert not out["ok"], (action, out)
        assert out["error_kind"] == "unavailable"
        assert "goal-secret" not in json.dumps(out)
    assert not os.path.exists(tmp_path / "home")


def test_seeded_sessions_redacted_aggregates_only(tmp_path):
    home = tmp_path / "home"
    _seed(home)
    out = computer_query("sessions", home=str(home), **WHO)
    assert out["ok"] and out["total"] == 1
    assert out["items"][0]["owner_stop"] is True
    assert out["items"][0]["gate"] == ["owner_stop"]
    assert out["by_state"] == {"open": 1}
    journal = computer_query("journal", home=str(home), **WHO)
    assert journal["total"] == 2
    failures = computer_query("failures", home=str(home), **WHO)
    assert failures["items"][0]["count"] == 1
    dumped = json.dumps([out, journal, failures])
    for secret in ("desk-secret", "mission-secret", ":99-secret",
                   "note-secret", "goal-secret",
                   "secret-path-message", "tenant-secret",
                   "alice-secret", str(home)):
        assert secret not in dumped


def test_owner_gate_binds_hands_never_faked(tmp_path):
    home = tmp_path / "home"
    _seed(home)
    act = computer_query("act", home=str(home), kind="click",
                         args={"x": 0, "y": 0}, **WHO)
    assert not act["ok"] and act["error_kind"] == "refused"
    assert act["gate"] == ["owner_stop"]
    run = computer_query("run", home=str(home),
                         goal="goal-secret", max_steps=0, **WHO)
    assert not run["ok"] and run["error_kind"] == "refused"
    assert "goal-secret" not in json.dumps(run)
    resumed = computer_query("resume", home=str(home),
                             session="desk-secret", **WHO)
    assert resumed["ok"]
    assert resumed["session_summary"]["owner_stop"] is False
    assert "desk-secret" not in json.dumps(resumed)
    taken = computer_query("takeover", home=str(home),
                           session="desk-secret", **WHO)
    assert taken["ok"] and taken["gate"] == ["owner_takeover"]
    act = computer_query("act", home=str(home), kind="type",
                         args={"text": "typed-secret"}, **WHO)
    assert act["error_kind"] == "refused"
    assert "typed-secret" not in json.dumps(act)
    handed = computer_query("handback", home=str(home),
                            session="desk-secret", **WHO)
    assert handed["ok"] and handed["gate"] == []
    closed = computer_query("close", home=str(home),
                            session="desk-secret", **WHO)
    assert closed["ok"]
    assert closed["session_summary"]["state"] == "closed"


def test_department_sizing_protocol_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    dept = computer_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 12
    assert dept["catalog"]["pipeline"]
    sizing = computer_query("sizing", home=home, workers=0, **WHO)
    assert sizing["ok"] and sizing["sizing"]["workers"] >= 1
    assert sizing["sizing"]["capability_invariant"] is True
    protocol = computer_query("protocol", home=home, limit=2,
                              **WHO)
    assert protocol["ok"] and protocol["total"] >= 10
    kinds = computer_query("action_kinds", home=home, **WHO)
    assert any(i["kind"] == "click" for i in kinds["items"])
    pipeline = computer_query("pipeline", home=home, limit=2,
                              **WHO)
    assert pipeline["total"] == 10
    health = computer_query("health", home=home, **WHO)
    assert health["health"]["status"] == "ok"
    qa = computer_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 10
    doctor = computer_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor


def test_outcome_learning_targets_speed_and_proof(tmp_path):
    home = str(tmp_path / "home")
    made = computer_query("outcome_record", home=home,
                          name="act", success=False,
                          detail="boom", latency_ms=0, **WHO)
    assert made["ok"] and made["recorded"]
    learning = computer_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    targets = computer_query("targets", home=home, limit=2, **WHO)
    assert targets["ok"]
    assert "last_error" not in json.dumps(targets)
    speed = computer_query("speed_proof", home=home, items=4,
                           **WHO)
    assert speed["ok"] and speed["speed_proof"]["ok"]
    assert speed["speed_proof"]["per_session_ordering"] is True
    proof = computer_query("proof", home=home, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    assert proof["proof"]["loop_status"] == "completed"
    assert "not a live desktop" in proof["reply"]


def test_garbage_named_before_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("status", {"limit": 0}), ("status", {"limit": True}),
        ("status", {"bogus": 1}),
        ("outcome_record", {"name": "x", "success": "false"}),
        ("outcome_record", {"name": "x"}),
        ("act", {"kind": "click", "args": "x=0"}),
        ("act", {"kind": "click", "args": {"x": "false"}}),
        ("act", {"kind": "click", "args": {"x": True}}),
        ("act", {"kind": "launch", "args": {"argv": "xterm"}}),
        ("act", {"kind": "launch", "args": {"argv": []}}),
        ("act", {"kind": "type", "args": {"text": 123}}),
        ("act", {"kind": "wait", "args": {"seconds": 0}}),
        ("act", {"kind": "explode", "args": {}}),
        ("run", {"goal": "x", "max_steps": "false"}),
        ("run", {"goal": "x", "max_steps": -1}),
        ("run", {}),
        ("speed_proof", {"items": 0}),
        ("speed_proof", {"items": 1}),
        ("sessions", {"state": "bogus"}),
        ("status", {"workers": -1}),
        ("status", {"home": "   "}),
        ("status", {"home": 123}),
    ]
    for action, fields in cases:
        out = computer_query(action,
                             **{"home": home, **WHO, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] == "bad_input", (action, fields)
    assert not computer_query(123, home=home)["ok"]
    assert not computer_query("nope", home=home)["ok"]
    assert not os.path.exists(tmp_path / "home")
    # Sibling strictness in the organ itself.
    from nomorals.computer.department import (
        record_computer_outcome, resolve_workers, speed_proof)
    from nomorals.computer.failures import recent_failures
    from nomorals.computer.loop import parse_action_reply
    from nomorals.computer.protocol import DriverClient
    with pytest.raises(ValueError):
        record_computer_outcome("act", "false")
    with pytest.raises(ValueError):
        resolve_workers(True)
    with pytest.raises(ValueError):
        speed_proof(items=0)
    with pytest.raises(ValueError):
        recent_failures("false")
    with pytest.raises(ValueError):
        DriverClient("bridge --flag")
    with pytest.raises(Exception):
        parse_action_reply('{"done": "false"}')
    with pytest.raises(Exception):
        parse_action_reply(
            '{"action": {"kind": "click", "args": "x=0"}}')


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    comp = home / "computer"
    comp.mkdir(parents=True)
    store_file = comp / "sessions.json"
    store_file.write_text("{corrupt-secret", encoding="utf-8")
    store = computer_query("store", home=str(home), **WHO)
    assert store["store"]["state"] == "corrupt"
    for action, fields in (
            ("sessions", {}),
            ("act", {"kind": "click", "args": {"x": 0}}),
            ("outcome_record", {"name": "x", "success": True}),
            ("qa", {})):
        out = computer_query(action, home=str(home),
                             **fields, **WHO)
        assert not out["ok"], (action, out)
        assert out["error_kind"] == "unavailable"
    assert store_file.read_text(
        encoding="utf-8") == "{corrupt-secret"
    assert not (comp / "sessions.json.corrupt").exists()
    link_home = tmp_path / "link-home"
    link_home.symlink_to(home, target_is_directory=True)
    refused = computer_query("store", home=str(link_home), **WHO)
    assert refused["error_kind"] == "refused"


def test_command_main_legacy_tool_and_cmdline(tmp_path, capsys):
    home = str(tmp_path / "home")
    _seed(tmp_path / "home")
    plain = computer_query("command", home=home,
                           text="computer sessions", **WHO)
    assert plain["ok"] and plain["action"] == "sessions"
    dispatched = computer_query("dispatch", home=home,
                                text="specialists", **WHO)
    assert dispatched["ok"]
    structured = computer_query("command", home=home,
                                text="computer act click", **WHO)
    assert not structured["ok"]
    from nomorals.computer.__main__ import _main
    assert _main(["status", "--home", home]) == 0
    assert "Computer:" in capsys.readouterr().out
    assert _main(["sessions", "--home", home, "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["total"] == 1
    assert "desk-secret" not in json.dumps(payload)
    assert _main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "computer"
    # Brain tool parity delegation, legacy shapes preserved.
    from nomorals.tools.computer import register

    class _Registry:
        context = None

        def __init__(self):
            self.fns = {}

        def register(self, name, **kwargs):
            def deco(fn):
                self.fns[name] = fn
                return fn
            return deco

    registry = _Registry()
    register(registry)
    tool = registry.fns["computer"]
    tool_out = tool("specialists", limit=2, home=home)
    assert tool_out["ok"] and tool_out["total"] >= 12
    legacy_tool = tool("metrics")
    assert legacy_tool["ok"] and "metrics" in legacy_tool
    assert tool("act", kind="click",
                args={"x": 0, "y": 0}, home=home)["ok"] is False
    assert tool("run", goal="x", max_steps="false")["ok"] is False
    # nm computer handler delegation + legacy route.
    from nomorals.cmdline.commands.computer import _cmd_computer
    args = SimpleNamespace(computer_action="specialists",
                           json=True, limit=2, home=home)
    assert _cmd_computer(args, None) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    calls = []
    context = SimpleNamespace(tools=SimpleNamespace(
        call=lambda name, **kw: calls.append((name, kw))
        or SimpleNamespace(
            ok=True, value={"text": "computer: legacy"})))
    args = SimpleNamespace(computer_action="status", json=False)
    assert _cmd_computer(args, context) == 0
    assert calls and calls[0][0] == "computer"
    assert "legacy" in capsys.readouterr().out


def test_endpoint_get_catalog_post_scoped_gate(tmp_path,
                                              monkeypatch):
    home = tmp_path / "home"
    _seed(home)
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    monkeypatch.setenv("NM_HOME", str(home))
    from nomorals.api.devon_endpoints import (
        ROUTE_DOCS, DevonEndpoints, HttpError)
    from nomorals.api.devon_endpoints import ROUTES as EP_ROUTES
    assert ("GET", "/v1/devon/computer",
            "devon_computer") in EP_ROUTES
    assert "GET /v1/devon/computer" in ROUTE_DOCS
    assert "POST /v1/devon/computer" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_computer(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["sessions"] == 1
    assert "reply" not in payload and "items" not in payload
    assert "desk-secret" not in raw.decode()
    with pytest.raises(HttpError) as exc:
        service.h_devon_computer(req("GET", query={
            "action": "act"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_computer(req("GET", query={
            "action": "status", "session": "desk-secret"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_computer(req("POST", body={
            "action": "sessions"}))
    assert exc.value.status == 400  # unscoped
    with pytest.raises(HttpError) as exc:
        service.h_devon_computer(req("POST", body={
            "action": "act", "kind": "click",
            "args": {"x": 0, "y": 0}, **WHO}))
    assert exc.value.status == 403  # owner stop gate
    status, _ct, raw = service.h_devon_computer(req(
        "POST", body={"action": "sessions", **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 1
    assert "tenant-secret" not in raw.decode()
    assert "desk-secret" not in raw.decode()
