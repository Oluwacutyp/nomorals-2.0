"""Census #20: planning + commitments + decisions + focus standalone.

Probe: service → chat handler → brain tool → CLI, one implementation
each, over the same stores; dead pieces revived (commerce_logistics
via the commerce quote adapter, disruption_alerts via /planning
alerts); caps configurable with unlimited default; household
composition honest when the #15 layer is unmerged.
"""

import argparse
import json
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.commitments.service import (
    CommitmentService,
    buttons_for_commitments,
    handle_commitments_command,
)
from nomorals.decisions.service import (
    DecisionService,
    buttons_for_decisions,
    handle_decisions_command,
)
from nomorals.focus.service import (
    FocusService,
    buttons_for_focus,
    handle_focus_command,
)
from nomorals.planning.config import (
    cap_list,
    max_failures,
    mc_max_iterations,
    mc_max_steps,
)
from nomorals.planning.service import (
    PlanningService,
    handle_planning_command,
)
from nomorals.tools.commitments_standalone import commitments_tool
from nomorals.tools.decisions_standalone import decisions_tool
from nomorals.tools.focus_standalone import focus_tool
from nomorals.tools.planning_standalone import planning_tool


# ── fixtures ─────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Default-path organs (world graph, cost model) live under
    ~/.nomorals — point HOME/NOMORALS_HOME at tmp for the module."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "nmhome"))


@pytest.fixture()
def home(tmp_path):
    return tmp_path / "home"


@pytest.fixture()
def csvc(home):
    return CommitmentService(home=home)


@pytest.fixture()
def dsvc(home):
    return DecisionService(home=home)


@pytest.fixture()
def fsvc(home):
    return FocusService(home=home)


@pytest.fixture()
def psvc(tmp_path):
    from nomorals.planning.congestion import ContentionMonitor
    from nomorals.planning.estimates import EstimateStore
    from nomorals.planning.graph import WorldGraph
    from nomorals.planning.route import RoutePlanner

    return PlanningService(
        home=tmp_path / "home",
        graph=WorldGraph(db_path=str(tmp_path / "g.db")),
        route_planner=RoutePlanner(db_path=str(tmp_path / "r.db")),
        estimate_store=EstimateStore(db_path=str(tmp_path / "e.db")),
        monitor=ContentionMonitor(in_memory=True),
    )


def _ctx(home):
    settings = SimpleNamespace(home_path=home, home=str(home))
    return SimpleNamespace(settings=settings)


def _ns(**kw):
    return argparse.Namespace(**kw)


# ── commitments ──────────────────────────────────────────────────

def test_commitments_add_list_kept_reliability(csvc):
    c = csvc.add(what="Call Ada back", promisee="Ada")
    assert c.id.startswith("cm-")
    assert [r["what"] for r in csvc.unified_open()[0]] == ["Call Ada back"]
    csvc.mark("kept", c.id[:8], "called")
    rel = csvc.ledger.reliability()
    assert rel["kept"] == 1 and rel["rate"] == 1.0
    assert csvc.status()["open"] == 0


def test_commitments_chat_designed_and_copyable(csvc):
    out = handle_commitments_command(
        "add send the deck by Friday", csvc)
    assert "𝗖𝗢𝗠𝗠𝗜𝗧𝗠𝗘𝗡𝗧𝗦" in out
    assert "`/commitments kept " in out  # individually copyable
    assert "send the deck" in handle_commitments_command("list", csvc)
    assert "nothing overdue" in handle_commitments_command("overdue", csvc)
    assert "Ledger verified" in handle_commitments_command("verify", csvc)


def test_commitments_buttons_land_on_rows(csvc):
    c = csvc.add(what="Pay the rent")
    rows, _ok = csvc.unified_open()
    buttons = buttons_for_commitments("list", rows)
    flat = [b for row in buttons for b in row]
    assert any(cmd == f"commitments kept {c.id[:11]}"
               for _label, cmd in flat)
    assert all(len(cmd) <= 47 for _label, cmd in flat)


def test_commitments_extract_only_explicit_promises(csvc):
    added = csvc.extract("I will send you the deck by Tuesday")
    assert len(added) == 1
    assert csvc.extract("I might send it, we'll see") == []
    assert csvc.extract("Will you send it?") == []
    # re-feeding the same promise does not duplicate it
    assert csvc.extract("I will send you the deck by Tuesday") == []


def test_commitments_household_honest_when_unmerged(csvc, monkeypatch):
    # The #15 household layer has since merged on main, so simulate
    # its absence (None in sys.modules makes the lazy import raise,
    # exactly as on the unmerged branch): unified view reports it
    # and household verbs refuse in words.
    monkeypatch.setitem(sys.modules, "nomorals.household.service", None)
    assert csvc.household_available() is False
    rows, ok = csvc.unified_open()
    assert ok is False
    assert "not merged yet" in handle_commitments_command("household", csvc)
    assert csvc.status()["household_available"] is False


def test_commitments_household_composes_when_merged(csvc, monkeypatch):
    # A stub household service (the #15 shape) composes read-only.
    stub = types.ModuleType("nomorals.household.service")

    class _StubHousehold:
        def __init__(self, *a, **k):
            pass

        @classmethod
        def at_root(cls, root):
            return cls()

        def list_kind(self, kind, actor=None, **kw):
            return {"rows": [{
                "id": "hh-1", "what": "Family dinner",
                "owner_person": "ada", "due": None, "status": "open"}],
                "total": 1, "truncated": False}

        def close(self):
            pass

    stub.HouseholdService = _StubHousehold
    monkeypatch.setitem(sys.modules, "nomorals.household.service", stub)
    rows, ok = csvc.unified_open()
    assert ok is True
    assert any(r["source"] == "household" and r["what"] == "Family dinner"
               for r in rows)
    assert "Family dinner" in handle_commitments_command("household", csvc)
    assert "🏠" in handle_commitments_command("list", csvc)


def test_commitments_tool_and_cli(csvc, home):
    out = commitments_tool("add", {"home": str(home), "what": "Book flights"})
    assert out["ok"] and out["commitment"]["what"] == "Book flights"
    cid = out["commitment"]["id"]
    kept = commitments_tool("kept", {"home": str(home), "id": cid})
    assert kept["ok"] and kept["commitment"]["status"] == "kept"
    listed = commitments_tool("list", {"home": str(home)})
    assert listed["ok"] and "𝗖𝗢𝗠𝗠𝗜𝗧𝗠𝗘𝗡𝗧𝗦" in listed["reply"]
    from nomorals.cmdline.commands.commitments import (
        _cmd_commitments,
        run_commitments_cli,
    )

    code, text = run_commitments_cli(["list"], home)
    assert code == 0 and "nothing open" in text
    ctx = _ctx(home)
    assert _cmd_commitments(
        _ns(commitments_action="add", commitments_rest=["Ship", "parcel"],
            json=False), ctx) == 0
    assert _cmd_commitments(
        _ns(commitments_action="list", commitments_rest=[], json=True),
        ctx) == 0


def test_commitments_status_verb_chat_cli_tool(csvc, home):
    # Census #20 boot probe: the brain tool's default action had no
    # chat or CLI twin — now all three surfaces agree.
    out = handle_commitments_command("status", csvc)
    assert "open:" in out and "reliability:" in out
    assert commitments_tool("status", {"home": str(home)})["ok"]
    from nomorals.cmdline.commands.commitments import (
        _cmd_commitments,
        run_commitments_cli,
    )

    code, text = run_commitments_cli(["status"], home)
    assert code == 0 and "open:" in text
    ctx = _ctx(home)
    assert _cmd_commitments(
        _ns(commitments_action="status", commitments_rest=[],
            json=True), ctx) == 0


def test_decisions_status_and_show_cli(dsvc, home):
    # Same parity gap, decisions side: status + show were tool-only.
    out = handle_decisions_command("status", dsvc)
    assert "open:" in out and "resolved:" in out
    assert decisions_tool("status", {"home": str(home)})["ok"]
    d = dsvc.record(decision="Go or stay", chosen="Go",
                    prediction="It works", confidence=0.6)
    shown = handle_decisions_command(f"show {d.id}", dsvc)
    assert "Go or stay" in shown
    from nomorals.cmdline.commands.decisions import _cmd_decisions

    ctx = _ctx(home)
    assert _cmd_decisions(
        _ns(decisions_action="status", decisions_rest=[], json=False),
        ctx) == 0
    assert _cmd_decisions(
        _ns(decisions_action="show", decisions_rest=[d.id], json=True),
        ctx) == 0
    assert _cmd_decisions(
        _ns(decisions_action="show", decisions_rest=[d.id], json=False),
        ctx) == 0


def test_commitments_list_cap_reports_truncation(csvc, monkeypatch):
    for i in range(3):
        csvc.add(what=f"Task {i}")
    monkeypatch.setenv("NM_COMMITMENTS_MAX_LIST", "2")
    out = handle_commitments_command("list", csvc)
    assert "2 more" not in out  # 3 rows, cap 2 -> 1 more
    assert "1 more" in out and "NM_COMMITMENTS_MAX_LIST" in out
    monkeypatch.delenv("NM_COMMITMENTS_MAX_LIST")
    assert "more" not in handle_commitments_command("list", csvc)


# ── decisions ────────────────────────────────────────────────────

def test_decisions_record_resolve_calibrate(dsvc):
    d = dsvc.record(decision="Ship the trading bot",
                    chosen="Paper-trade a month",
                    prediction="Paper trading will reveal one real bug.",
                    confidence=0.7,
                    options=["Ship now", "Paper-trade a month"])
    assert d.id.startswith("dc-")
    resolved = dsvc.resolve(d.id[:8], outcome="Found two bugs.",
                            success=True)
    assert resolved.status == "resolved"
    assert "100% accurate" in (dsvc.journal.calibration_sentence() or "")
    assert dsvc.status()["resolved"] == 1


def test_decisions_chat_designed_and_copyable(dsvc):
    out = handle_decisions_command(
        "add Ship it | Ship now | It will work | 80%", dsvc)
    assert "𝗗𝗘𝗖𝗜𝗦𝗜𝗢𝗡𝗦" in out
    assert "`/decisions resolve " in out
    assert "no open decisions" not in handle_decisions_command("list", dsvc)
    assert "Calibration" in handle_decisions_command("calibration", dsvc)
    row = dsvc.show(dsvc.journal.open_decisions()[0].id)
    assert row["decision"] == "Ship it"
    assert "Decision" in handle_decisions_command(
        f"show {row['id']}", dsvc)


def test_decisions_buttons_whatif(dsvc):
    d = dsvc.record(decision="Pick a venue",
                    options=["Hall A", "Hall B"])
    buttons = buttons_for_decisions(
        "list", [{"id": d.id, "decision": d.decision, "status": "open",
                  "options": list(d.options)}])
    flat = [b for row in buttons for b in row]
    assert any(cmd == f"decisions whatif {d.id}" for _l, cmd in flat)
    assert all(len(cmd) <= 47 for _l, cmd in flat)


def test_decisions_whatif_readonly(dsvc, tmp_path, monkeypatch):
    # What-if never writes: journal untouched, graph un-disrupted.
    # HOME is pointed at tmp so the default-path world graph stays
    # hermetic.
    monkeypatch.setenv("HOME", str(tmp_path))
    d = dsvc.record(decision="Pick a venue", options=["Hall A", "Hall B"])
    text = dsvc.whatif_block(d.decision, list(d.options))
    assert isinstance(text, str) and text
    assert len(dsvc.journal.open_decisions()) == 1


def test_decisions_tool_and_cli(dsvc, home):
    out = decisions_tool("add", {"home": str(home), "decision": "Go or stay",
                                 "chosen": "Go", "confidence": 0.6,
                                 "options": ["Go", "Stay"]})
    assert out["ok"] and "whatif" in out
    did = out["decision"]["id"]
    res = decisions_tool("resolve", {"home": str(home), "id": did,
                                     "outcome": "Went well", "success": "good"})
    assert res["ok"] and "100% accurate" in (res["calibration"] or "")
    assert decisions_tool("calibration", {"home": str(home)})["ok"]
    from nomorals.cmdline.commands.decisions import _cmd_decisions

    ctx = _ctx(home)
    assert _cmd_decisions(
        _ns(decisions_action="list", decisions_rest=[], json=True),
        ctx) == 0


def test_decisions_rfc_passthrough(dsvc):
    out = handle_decisions_command("rfc list", dsvc)
    assert isinstance(out, str)
    assert decisions_tool("rfc", {"home": str(dsvc.home),
                                  "text": "list"})["ok"]


# ── focus ────────────────────────────────────────────────────────

def test_focus_session_lifecycle(fsvc):
    s = fsvc.start(label="Deep work")
    assert s.status == "active"
    assert fsvc.pause().status == "paused"
    assert fsvc.resume().status == "active"
    fsvc.interrupt(note="doorbell")
    assert fsvc.timer.active().interruptions == 1
    done = fsvc.stop(note="done")
    assert done.status == "done"
    assert fsvc.status()["state"] == "idle"
    assert fsvc.today()["sessions"] == 1


def test_focus_chat_designed_and_copyable(fsvc):
    out = handle_focus_command("start Deep work", fsvc)
    assert "𝗙𝗢𝗖𝗨𝗦" in out and "`/focus pause`" in out
    assert "Interruption logged" in handle_focus_command(
        "interrupt doorbell", fsvc)
    assert "Stopped" in handle_focus_command("stop", fsvc)
    assert "today:" in handle_focus_command("today", fsvc)
    week = handle_focus_command("week", fsvc)
    assert "week" in week.lower()


def test_focus_buttons_follow_state(fsvc):
    assert buttons_for_focus("status", None)[0][0][1] == "focus start"
    fsvc.start(label="Work")
    running = buttons_for_focus("status", fsvc.status()["active"])
    assert any(cmd == "focus pause" for row in running for _l, cmd in row)
    fsvc.pause()
    paused = buttons_for_focus("status", fsvc.status()["active"])
    assert any(cmd == "focus resume" for row in paused for _l, cmd in row)


def test_focus_tool_and_cli(fsvc, home):
    out = focus_tool("start", {"home": str(home), "label": "Writing"})
    assert out["ok"] and out["session"]["status"] == "active"
    assert focus_tool("interrupt", {"home": str(home),
                                    "note": "ping"})["ok"]
    from nomorals.cmdline.commands.focus import _cmd_focus

    ctx = _ctx(home)
    assert _cmd_focus(_ns(focus_action="interrupt", focus_rest=["x"],
                          json=True), ctx) == 0
    assert focus_tool("stop", {"home": str(home)})["ok"]
    assert focus_tool("status", {"home": str(home)})["ok"]
    assert focus_tool("today", {"home": str(home)})["ok"]
    assert _cmd_focus(_ns(focus_action="status", focus_rest=[],
                          json=False), ctx) == 0


# ── planning ─────────────────────────────────────────────────────

def test_planning_graph_route_eta_congestion(psvc):
    g = psvc.graph()
    node = g.add_node("schedule", "Lagos flight")
    assert node is not None
    shown = handle_planning_command(f"graph show {node.node_id}", psvc)
    assert "Lagos flight" in shown
    assert "1 nodes" in handle_planning_command("graph show", psvc)
    assert "no resources registered yet" in handle_planning_command(
        "congestion status", psvc)
    assert psvc.status()["alert_count"] == 0
    assert psvc.alerts() == []


def test_planning_disruption_alerts_revived(psvc, home):
    # Disrupted node + open commitment sharing a word -> a real alert.
    g = psvc.graph()
    flight = g.add_node("schedule", "Lagos flight")
    CommitmentService(home=home).add(what="Catch the Lagos flight")
    g.mark_disrupted(flight.node_id, note="cancelled")
    svc = PlanningService(home=home, graph=g,
                          route_planner=psvc.route_planner(),
                          estimate_store=psvc.estimate_store(),
                          monitor=psvc.congestion_monitor())
    alerts = svc.alerts()
    assert alerts, "disruption_alerts had no production consumer before"
    assert "Lagos flight" in alerts[0] or "flight" in alerts[0].lower()
    assert "⚠️" in handle_planning_command("alerts", svc)


def test_planning_logistics_revived(psvc):
    out = psvc.logistics("Ship order", origin="Lagos, Ikeja",
                         destination="Abuja", weight_kg=2.5,
                         distance_km=700, carrier="gig")
    assert out["quote_source"] == "commerce rate_quote/eta"
    assert out["text"].startswith("🚚 Ship order")
    assert "estimated" in out
    assert "Logistics" in handle_planning_command(
        "logistics Ship order | Lagos, Ikeja | Abuja | 2.5 | 700 | gig",
        psvc)


def test_planning_logistics_fallback_is_labelled(psvc, monkeypatch):
    # Commerce unavailable -> the planning fallback, honestly labelled.
    stub = types.ModuleType("nomorals.commerce.logistics")
    monkeypatch.setitem(sys.modules, "nomorals.commerce.logistics", stub)
    import nomorals.planning.service as _svc_mod

    real_import = __import__

    def _blocked(name, *a, **k):
        if name == "nomorals.commerce.logistics":
            raise ImportError("commerce unavailable in test")
        return real_import(name, *a, **k)

    monkeypatch.setattr("builtins.__import__", _blocked)
    out = psvc.logistics("Ship order", origin="Lagos", destination="Abuja",
                         weight_kg=1.0)
    assert out["estimated"] is True
    assert out["quote_source"] == "planning fallback"


def test_planning_whatif_montecarlo_pert(psvc):
    # Options match real graph nodes, so the recommendation is real.
    psvc.graph().add_node("schedule", "Ship now")
    psvc.graph().add_node("schedule", "Wait a week")
    res = psvc.whatif("Launch now", ["Ship now", "Wait a week"])
    assert res["recommendation"]
    assert "what-if" in res["text"].lower() or "What-if" in res["text"]
    mc = psvc.montecarlo("Launch", [
        {"id": "a", "label": "Build", "optimistic": 5,
         "most_likely": 10, "pessimistic": 20}])
    assert mc["ok"] is True
    pert = psvc.pert("Launch", 5, 10, 20)
    assert "text" in pert and pert["text"]


def test_planning_chat_status_and_buttons(psvc):
    out = handle_planning_command("status", psvc)
    assert "𝗣𝗟𝗔𝗡𝗡𝗜𝗡𝗚" in out
    assert "`/planning alerts`" in out
    assert "Usage" in handle_planning_command("bogus-verb", psvc)
    from nomorals.planning.service import buttons_for_planning

    flat = [b for row in buttons_for_planning() for b in row]
    assert all(len(cmd) <= 47 for _l, cmd in flat)


def test_planning_tool_and_cli(psvc, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "nmhome"))
    out = planning_tool("pert", {"task": "Launch", "optimistic": 5,
                                 "most_likely": 10, "pessimistic": 20})
    assert out["ok"] and "text" in out
    mc = planning_tool("montecarlo", {
        "task": "Launch",
        "steps": [{"id": "a", "optimistic": 5, "most_likely": 10,
                   "pessimistic": 20}]})
    assert mc["ok"] is True
    log = planning_tool("logistics", {
        "name": "Ship order", "origin": "Lagos", "destination": "Abuja",
        "weight_kg": 2.5, "distance_km": 700, "carrier": "gig"})
    assert log["ok"] and log["text"].startswith("🚚")
    assert planning_tool("failures", {"limit": 5})["ok"]
    from nomorals.cmdline.commands.planning import (
        _cmd_planning,
        run_planning_cli,
    )

    code, text = run_planning_cli(["pert", "Launch", "5", "10", "20"],
                                  tmp_path / "home")
    assert code == 0 and text
    ctx = _ctx(tmp_path / "home")
    assert _cmd_planning(
        _ns(planning_action="status", planning_rest=[], json=True),
        ctx) == 0


# ── caps: configurable, unlimited by default ─────────────────────

def test_caps_unlimited_by_default(monkeypatch):
    for name in ("NM_PLANNING_MAX_MC_ITERATIONS",
                 "NM_PLANNING_MAX_MC_STEPS",
                 "NM_PLANNING_MAX_FAILURES",
                 "NM_PLANNING_MAX_LIST"):
        monkeypatch.delenv(name, raising=False)
    assert mc_max_iterations() == 0
    assert mc_max_steps() == 0
    assert max_failures() == 0
    assert cap_list([1, 2, 3]) == ([1, 2, 3], False)


def test_mc_caps_honoured_when_set(monkeypatch):
    from nomorals.planning.estimates import monte_carlo

    monkeypatch.setenv("NM_PLANNING_MAX_MC_ITERATIONS", "150")
    monkeypatch.setenv("NM_PLANNING_MAX_MC_STEPS", "1")
    steps = [{"id": "a", "optimistic": 1, "most_likely": 2,
              "pessimistic": 3}]
    res = monte_carlo("T", steps, iterations=10_000)
    assert res.iterations == 150
    res2 = monte_carlo("T", steps * 2, iterations=100)
    assert res2.ok is False and "max 1" in (res2.reason or "")
    monkeypatch.delenv("NM_PLANNING_MAX_MC_ITERATIONS")
    monkeypatch.delenv("NM_PLANNING_MAX_MC_STEPS")
    res3 = monte_carlo("T", steps, iterations=200_000)
    assert res3.iterations == 200_000  # unlimited default: no clamp


def test_failure_ring_configurable(monkeypatch):
    from nomorals.planning import failures as _failures

    monkeypatch.setenv("NM_PLANNING_MAX_FAILURES", "5")
    _failures.refresh_cap()
    assert _failures._ledger.maxlen == 5
    monkeypatch.delenv("NM_PLANNING_MAX_FAILURES")
    _failures.refresh_cap()
    assert _failures._ledger.maxlen is None  # unlimited default


# ── registry + surfaces ──────────────────────────────────────────

def test_tools_register_in_registry(home):
    # #15 pattern: register each standalone module on a fresh
    # registry and call it through the registry, like Devon does.
    from nomorals.tools.commitments_standalone import (
        register as register_commitments,
    )
    from nomorals.tools.decisions_standalone import (
        register as register_decisions,
    )
    from nomorals.tools.focus_standalone import register as register_focus
    from nomorals.tools.planning_standalone import (
        register as register_planning,
    )
    from nomorals.tools.registry import ToolRegistry

    ctx = SimpleNamespace(
        settings=SimpleNamespace(home_path=home, home=str(home)))
    reg = ToolRegistry(ctx, default_grant_mode="all")
    for register in (register_commitments, register_decisions,
                     register_focus, register_planning):
        register(reg)
    params = {"home": str(home)}
    for name in ("commitments", "decisions", "focus", "planning"):
        outcome = reg.call(name, actor="test", action="status",
                           params=params)
        assert outcome.ok, (name, outcome.error)
        assert outcome.value["ok"] is True
    # The deferred registry list must not report our modules as failed.
    failed = reg.failed_modules()
    assert "commitments_standalone" not in [f["module"] for f in failed]
    assert "planning_standalone" not in [f["module"] for f in failed]


def test_chat_commands_registered():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_ONELINERS,
    )

    for name in ("commitments", "decisions", "focus", "planning",
                 "graph", "route", "eta", "congestion"):
        assert name in CONTROL_COMMANDS
        assert name in COMMAND_DETAILS
        assert name in LIST_ONELINERS
    assert "interrupt" in LIST_ONELINERS["focus"]
    assert "household" in LIST_ONELINERS["commitments"]


def test_cli_commands_registered():
    from nomorals.cmdline.dispatch import _COMMANDS

    for name in ("commitments", "planning", "decisions", "focus"):
        assert name in _COMMANDS
