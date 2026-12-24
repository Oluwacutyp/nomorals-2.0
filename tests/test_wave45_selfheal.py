"""Wave 45 builder D: wise self-heal + error intelligence, ALL
modules/classes connected.

Synthetic multi-department package + a real slice of nomorals/core.
Fake callables only; no network, no shared wiring, no source edits.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from nomorals.core.error_intelligence import (
    Alternative,
    ErrorIntelligence,
    Primitive,
    WiseErrorIntelligence,
)
from nomorals.core.selfheal import PredictiveHealer, SelfHealingExecutor
from nomorals.core.wise_selfheal import (
    HealAction,
    WiseSelfHealer,
    scan_system,
    source_repair_action,
)


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


@pytest.fixture()
def pkg(tmp_path):
    root = tmp_path / "devon"
    _write(root, "__init__.py", "")
    _write(root, "alpha/__init__.py", "")
    _write(root, "alpha/engine.py",
           "import json\n"
           "from devon.shared import ledger\n\n"
           "class Engine:\n"
           "    def send(self):\n"
           "        raise ConnectionError('alpha engine down')\n"
           "    class Inner:\n"
           "        pass\n")
    _write(root, "beta/__init__.py", "")
    _write(root, "beta/announcer.py",
           "from devon.alpha.engine import Engine\n"
           "from devon.shared import ledger\n\n"
           "class Announcer(Engine):\n"
           "    def announce(self):\n"
           "        return 'announced'\n")
    _write(root, "shared.py",
           "class Ledger:\n"
           "    def heal(self):\n"
           "        return True\n"
           "ledger = Ledger()\n")
    _write(root, "gamma/__init__.py", "")
    _write(root, "gamma/broken.py", "class Broken(:\n")
    return root


@pytest.fixture()
def healer(pkg, tmp_path):
    ei = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    h = WiseSelfHealer(WiseErrorIntelligence(ei))
    h.scan(pkg)
    return h


def _boom(msg="down"):
    def fn():
        raise ConnectionError(msg)
    return fn


# -- ALL modules/classes connected ---------------------------------------

def test_scan_maps_every_department_module_class(healer):
    cov = healer.coverage()
    assert cov["departments"] == 4  # devon, alpha, beta, gamma
    assert cov["modules"] == 8
    assert cov["classes"] == 4  # Engine, Engine.Inner, Announcer, Ledger
    assert cov["parse_errors"] == ["devon.gamma.broken"]
    g = healer.graph
    assert "class:devon.alpha.engine.Engine.Inner" in g.nodes
    assert "department:beta" in g.nodes
    # cross-department dependency + inheritance + shared external
    edges = {(s, k, d) for (s, k, d) in g.edges}
    assert ("module:devon.beta.announcer", "depends_on",
            "module:devon.alpha.engine") in edges
    assert ("class:devon.beta.announcer.Announcer", "depends_on",
            "class:devon.alpha.engine.Engine") in edges
    assert ("module:devon.alpha.engine", "depends_on",
            "dependency:json") in edges


def test_blast_crosses_departments_and_siblings_share_root(healer):
    blast = {b["node_id"]: b for b in
             healer.blast("module:devon.shared")}
    # shared ledger failure reaches alpha + beta (both import it)
    assert "module:devon.alpha.engine" in blast
    assert "module:devon.beta.announcer" in blast
    assert blast["module:devon.beta.announcer"]["department"] == "beta"
    sibs = healer.sibling_modules("devon.alpha.engine")
    assert any(s["module"] == "devon.beta.announcer"
               and "devon.shared" in s["shared"] for s in sibs)


def test_scan_cache_incremental_and_diff(pkg, tmp_path):
    cache = tmp_path / "map.json"
    first = scan_system(pkg, cache_path=cache)
    assert first.reparsed == 8 and first.from_cache == 0
    second = scan_system(pkg, cache_path=cache)
    assert second.from_cache == 8 and second.reparsed == 0
    _write(pkg, "beta/newmod.py", "class NewThing:\n    pass\n")
    _write(pkg, "shared.py", "class Ledger:\n    pass\n"
                             "class Extra:\n    pass\n")
    third = scan_system(pkg, cache_path=cache)
    assert third.added == ["devon.beta.newmod"]
    assert third.changed == ["devon.shared"]
    assert third.class_count == first.class_count + 2


def test_real_core_slice_connected(tmp_path):
    core = Path(__file__).resolve().parent.parent / "nomorals" / "core"
    ei = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    h = WiseSelfHealer(WiseErrorIntelligence(ei))
    cov = h.scan(core.parent, departments={"core"})
    assert cov["modules"] >= 90
    for node in ("module:nomorals.core.selfheal",
                 "module:nomorals.core.error_intelligence",
                 "module:nomorals.core.wise_selfheal",
                 "class:nomorals.core.selfheal.SelfHealingExecutor",
                 "class:nomorals.core.error_intelligence."
                 "WiseErrorIntelligence",
                 "class:nomorals.core.wise_selfheal.WiseSelfHealer"):
        assert node in h.graph.nodes, node
    blast = {b["node_id"] for b in
             h.blast("module:nomorals.core.error_intelligence")}
    assert "module:nomorals.core.selfheal" in blast
    assert "module:nomorals.core.wise_selfheal" in blast


def test_runtime_component_beyond_coded_kinds(healer):
    healer.register_component(
        "holodeck:stage1", "holodeck",
        depends_on=["module:devon.shared"], department="alpha",
        provides=["perform"])
    blast = {b["node_id"] for b in healer.blast("module:devon.shared")}
    assert "holodeck:stage1" in blast


# -- identify -------------------------------------------------------------

def test_identify_locates_owner_roots_blast_siblings(healer):
    ctx = {"module": "devon.alpha.engine", "class": "Engine",
           "operation": "send", "dependency": "tg_api"}
    ident = healer.identify(ConnectionError("tg_api timeout"),
                            context=ctx, capability="send_message")
    assert ident.owner_module == "devon.alpha.engine"
    assert ident.owner_department == "alpha"
    assert ident.owner_class == "class:devon.alpha.engine.Engine"
    roots = [r["node_id"] for r in ident.report.root_candidates]
    assert "dependency:tg_api" in roots
    assert ident.sibling_modules  # beta shares the family
    assert ident.report.improvised  # strategies even before healing
    d = ident.to_dict()
    assert d["report"]["investigation"]["hypotheses"]


def test_identify_from_traceback_frame(healer, pkg):
    # Raise from a function whose file maps to a scanned module by
    # simulating the frame filename via a compiled module file.
    src = pkg / "alpha" / "engine.py"
    code = compile("def go():\n    raise ValueError('frame fault')\n",
                   str(src), "exec")
    ns: dict = {}
    exec(code, ns)
    try:
        ns["go"]()
    except ValueError as exc:
        ident = healer.identify(exc)
    assert ident.owner_module == "devon.alpha.engine"
    assert ident.owner_department == "alpha"
    assert "engine.py" in ident.frame


# -- verified heal / rollback ----------------------------------------------

def test_verified_root_fix_heals_and_learns(healer):
    state = {"capability": 0.2}
    healer.register_action(HealAction(
        "fix_ledger", kind="root_fix", target="module:devon.shared",
        apply=lambda: state.update(capability=0.95) or "fixed",
        rollback=lambda: state.update(capability=0.2)))
    out = healer.heal(
        ConnectionError("ledger wedged"), primary=_boom(),
        capability="send_message",
        context={"module": "devon.alpha.engine",
                 "operation": "send"},
        verifier=lambda r: r == "fixed",
        capability_probe=lambda: state["capability"])
    assert out.success and out.status == "healed" and out.verified
    assert out.route_used == "fix_ledger"
    assert out.root_fix_owed == ""  # root actually fixed
    assert healer.actions["fix_ledger"].successes == 1
    edge = healer.graph.edges[("action:fix_ledger", "mitigates",
                               "module:devon.shared")]
    assert edge.successes == 1


def test_unverified_heal_rolled_back_next_route_wins(healer):
    state = {"mode": "broken"}
    healer.register_action(HealAction(
        "liar_fix", kind="root_fix", predicted_delta=0.99,
        apply=lambda: state.update(mode="pretending") or "ack",
        rollback=lambda: state.update(mode="broken")))
    healer.register_action(HealAction(
        "honest_fix", kind="root_fix", predicted_delta=0.5,
        apply=lambda: state.update(mode="fixed") or "effect",
        rollback=lambda: state.update(mode="broken")))
    out = healer.heal(
        ConnectionError("down"), primary=_boom(),
        verifier=lambda r: r == "effect" and state["mode"] == "fixed")
    assert out.success and out.route_used == "honest_fix"
    liar = next(a for a in out.attempts if a.name == "liar_fix")
    assert liar.outcome == "failed" and liar.rolled_back
    assert "ack not trusted" in liar.detail
    assert healer.actions["liar_fix"].failures == 1


def test_no_verifier_no_probe_is_not_success(healer):
    applied = []
    healer.register_action(HealAction(
        "unproven", apply=lambda: applied.append(1) or "done",
        rollback=lambda: applied.append(-1)))
    out = healer.heal(ConnectionError("down"), primary=_boom())
    assert not out.success and out.status == "escalated"
    assert applied == [1, -1]  # applied, unproven, rolled back
    assert out.escalation["identification"]


def test_apply_raising_rolls_back_and_escalates_picture(healer):
    rolled = []
    healer.register_action(HealAction(
        "exploding_fix", apply=_boom("apply died"),
        rollback=lambda: rolled.append(True)))
    out = healer.heal(ConnectionError("primary down"),
                      primary=_boom(), verifier=lambda r: True,
                      context={"module": "devon.alpha.engine"})
    assert not out.success and rolled == [True]
    esc = out.escalation
    assert esc["coverage"]["modules"] == 8
    assert "quarantine is not on this list" in esc["next"]


def test_quarantine_refused_containment_with_plan_owed(healer):
    healer.register_action(HealAction(
        "quarantine_alpha", kind="quarantine",
        apply=lambda: "hidden", predicted_delta=0.99))
    healer.register_action(HealAction(
        "contain_with_plan", kind="quarantine",
        apply=lambda: "contained", predicted_delta=0.5,
        root_fix="fix duplicate-send ledger at source"))
    out = healer.heal(ConnectionError("spam"), primary=_boom(),
                      verifier=lambda r: r == "contained")
    assert out.success and out.route_used == "contain_with_plan"
    assert "duplicate-send ledger" in out.root_fix_owed
    refused = next(a for a in out.attempts
                   if a.name == "quarantine_alpha")
    assert refused.outcome == "rejected"
    assert "not healing" in refused.detail


def test_owner_sovereignty_source_edit_needs_approval(healer):
    healer.register_action(source_repair_action(
        "repair_engine_source", lambda: "patched",
        target="module:devon.alpha.engine"))
    healer.register_action(HealAction(
        "runtime_fix", apply=lambda: "ok", predicted_delta=0.4))
    out = healer.heal(ConnectionError("bug"), primary=_boom(),
                      verifier=lambda r: True)
    assert out.route_used == "runtime_fix"  # safe proceeded alone
    assert any(a.outcome == "skipped_needs_owner_approval"
               for a in out.attempts)
    out2 = healer.heal(ConnectionError("bug"), primary=_boom(),
                       verifier=lambda r: r == "patched",
                       approve=lambda name, act: True)
    assert out2.route_used == "repair_engine_source"


def test_alternative_route_recovers_root_fix_still_owed(healer):
    healer.register_alternative(Alternative(
        "whatsapp_route", "send_message", fn=lambda: "sent",
        kind="route"))
    out = healer.heal(
        ConnectionError("tg down"), primary=_boom(),
        capability="send_message",
        context={"module": "devon.alpha.engine",
                 "dependency": "tg_api", "operation": "send"},
        verifier=lambda r: r == "sent")
    assert out.success and out.status == "recovered"
    assert out.route_used == "whatsapp_route"
    assert "root-fix" in out.root_fix_owed


def test_invented_action_beyond_coded_kept_and_verified(healer):
    def maker(report, ctx):
        # Invent from the connected picture: target the top root.
        roots = report["report"]["root_candidates"]
        target = roots[0]["node_id"] if roots else ""
        return HealAction(
            "invented_recreate_state", kind="recreate_state",
            target=target, apply=lambda: "recreated",
            rollback=lambda: "undone")
    healer.register_action_maker("workshop", maker)
    out = healer.heal(
        FileNotFoundError("[Errno 2] state.jsonl missing"),
        primary=_boom("missing"), capability="load_state",
        context={"module": "devon.shared", "operation": "load"},
        verifier=lambda r: r == "recreated")
    assert out.success and out.route_used == "invented_recreate_state"
    assert "invented_recreate_state" in healer.actions  # kept
    assert any("invented heal" in note for note in out.learned)


def test_synthesized_tool_and_primitive_paths(healer):
    healer.register_tool_maker(
        "forge", lambda cap, ctx: (lambda: f"made:{cap}"))
    out = healer.heal(ConnectionError("no tool"), primary=_boom(),
                      capability="brand_new_cap",
                      verifier=lambda r: r == "made:brand_new_cap")
    assert out.success and "synthesized" in out.route_used

    healer.register_primitive(Primitive(
        "serve_from_cache", ("wedged_dependency",),
        ("serve cached while dependency recovers",),
        fn=lambda: "cached"))
    out2 = healer.heal(
        ConnectionError("dependency timeout, wedged, no response"),
        primary=_boom(), capability="send_message",
        context={"dependency": "tg_api", "operation": "send"},
        verifier=lambda r: r == "cached")
    assert out2.success and "serve_from_cache" in out2.route_used


def test_dry_run_plans_without_applying(healer):
    applied = []
    healer.register_action(HealAction(
        "planned_fix", apply=lambda: applied.append(1) or "x"))
    out = healer.heal(ConnectionError("down"), dry_run=True,
                      context={"module": "devon.alpha.engine"})
    assert out.status == "dry_run" and applied == []
    assert out.escalation["plan"] == ["planned_fix"]


def test_budget_stops_attempts(healer):
    for i in range(5):
        healer.register_action(HealAction(
            f"fail_{i}", apply=_boom(f"no {i}"),
            rollback=lambda: None))
    out = healer.heal(ConnectionError("down"), primary=_boom(),
                      verifier=lambda r: True, max_attempts=2)
    tried = [a for a in out.attempts if a.phase == "action"
             and a.outcome == "failed"]
    assert len(tried) == 1  # primary consumed one of the budget
    assert any(a.outcome == "skipped_budget" for a in out.attempts)


def test_single_flight_dedupes_concurrent_heal(healer):
    calls = []
    def slow_fix():
        calls.append(1)
        time.sleep(0.25)
        return "fixed"
    healer.register_action(HealAction("slow_fix", apply=slow_fix))
    results = []
    def run():
        results.append(healer.heal(
            ConnectionError("same fault"), capability="send_message",
            verifier=lambda r: r == "fixed"))
    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(results) == 2 and all(r.success for r in results)
    assert calls == [1]  # one execution, one deduplicated share
    assert sum(1 for r in results if r.deduplicated) == 1


def test_degraded_labelled_honestly(healer):
    healer.register_action(HealAction(
        "text_only", kind="reroute", degraded=True,
        apply=lambda: "plain"))
    out = healer.heal(ConnectionError("rich down"), primary=_boom(),
                      verifier=lambda r: r == "plain")
    assert out.success and out.status == "degraded" and out.degraded
    assert out.root_fix_owed  # degraded is not the root fix


# -- anticipation + preempt -------------------------------------------------

def test_anticipation_across_departments_and_preempt(healer):
    t = [1000.0]
    healer._clock = lambda: t[0]
    healer.graph._clock = lambda: t[0]
    healer.wise._clock = lambda: t[0]
    for i, v in enumerate([10, 30, 55, 85]):
        t[0] = 1000.0 + i * 60
        healer.record_signal("devon.shared", "spread", v,
                             threshold=100)
    preds = healer.anticipate()
    assert preds and preds[0].node_id == "module:devon.shared"
    assert any("announcer" in a or "engine" in a
               for a in preds[0].affected)
    state = {"cap": 0.3}
    healer.register_action(HealAction(
        "prewarm_ledger", kind="root_fix",
        target="module:devon.shared",
        apply=lambda: state.update(cap=0.9) or "prewarmed",
        rollback=lambda: state.update(cap=0.3)))
    outcomes = healer.preempt(
        verifier=lambda r: r == "prewarmed",
        capability_probe=lambda: state["cap"], min_risk=0.3)
    assert outcomes and outcomes[0].success
    assert state["cap"] == 0.9


def test_anticipation_quiet_when_healthy(healer):
    t = [0.0]
    healer.graph._clock = lambda: t[0]
    for i, v in enumerate([10, 11, 10, 11]):
        t[0] = i * 60.0
        healer.record_signal("devon.shared", "latency", v,
                             threshold=100)
    assert healer.anticipate() == []


# -- learning persists -------------------------------------------------------

def test_learned_state_persists_and_map_merges(healer, pkg, tmp_path):
    healer.register_action(HealAction(
        "fix_ledger", target="module:devon.shared",
        apply=lambda: "fixed"))
    healer.heal(ConnectionError("wedged"), primary=_boom(),
                verifier=lambda r: r == "fixed",
                context={"module": "devon.alpha.engine"})
    path = str(tmp_path / "wise_selfheal.json")
    healer.save_state(path)

    ei2 = ErrorIntelligence(store_path=str(tmp_path / "kb2.json"))
    h2 = WiseSelfHealer(WiseErrorIntelligence(ei2))
    h2.scan(pkg)
    h2.register_action(HealAction(
        "fix_ledger", target="module:devon.shared",
        apply=lambda: "fixed"))
    h2.load_state(path)
    assert h2.actions["fix_ledger"].successes == 1
    # map still wired after load-merge
    assert "module:devon.beta.announcer" in {
        b["node_id"] for b in h2.blast("module:devon.shared")}
    assert h2.coverage()["modules"] == 8


def test_learned_ranking_prefers_proven_action(healer):
    healer.register_action(HealAction(
        "proven", apply=lambda: "ok", predicted_delta=0.5))
    healer.register_action(HealAction(
        "shiny", apply=_boom("shiny fails"), predicted_delta=0.9,
        rollback=lambda: None))
    for _ in range(3):
        healer.heal(ConnectionError("down"), primary=_boom(),
                    verifier=lambda r: r == "ok")
    ranked, _ = healer.plan_actions()
    assert ranked[0].name == "proven"


# -- adapters -----------------------------------------------------------------

def test_executor_strategy_adapter(healer, tmp_path):
    healer.register_action(HealAction(
        "fix_it", apply=lambda: "recovered-result"))
    ex = SelfHealingExecutor(
        "alpha", intelligence=healer.wise.ei,
        strategies=[healer.executor_strategy(
            "send_message", verifier=lambda r: r == "recovered-result")])
    out = ex.execute(_boom("tg down"),
                     context={"operation": "send_message",
                              "module": "devon.alpha.engine"})
    assert out.ok and out.result == "recovered-result"
    assert out.strategy_used == "wise_selfheal"


def test_predictive_healer_adapter(healer):
    state = {"cap": 0.2}
    act = HealAction(
        "drain_and_fix", kind="root_fix",
        apply=lambda: state.update(cap=0.9),
        rollback=lambda: state.update(cap=0.2))
    decision = PredictiveHealer(max_autonomy=1).heal(
        interventions=[healer.as_intervention(act)],
        capability_probe=lambda: state["cap"], force=True)
    assert decision.verified and state["cap"] == 0.9
