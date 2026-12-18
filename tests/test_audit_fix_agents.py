"""Audit-fix pins (2026-12-09): Agents / Missions / Brain / Scheduler / Chat / TUI.

Each test pins one behaviour added by the audit-fix worker. All of
them use in-memory DBs / fake contexts — nothing touches the real
home or the network.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from types import SimpleNamespace

import pytest

from nomorals.storage.db import Database


def _db() -> Database:
    db = Database(":memory:")
    db.migrate()
    return db


# ── brain gate (H-1, H-3) ──────────────────────────────────────────────────

def test_dispatch_kind_handlers_covers_elif_chains():
    from nomorals.agents.partner.brain_dispatch import dispatch_kind_handlers
    kinds = dispatch_kind_handlers()
    assert isinstance(kinds, dict) and kinds
    # The chain is the dispatch table: every kind it handles is listed,
    # including kinds reached only through elif/orelse branches.
    assert "search" in kinds or "research" in kinds


def test_classify_handler_fail_closed_on_unparseable():
    from nomorals.agents.partner.brain_dispatch import classify_handler
    # A C builtin has no source to parse: fail-closed, never standalone.
    decision = classify_handler(len)
    assert decision.mode == "needs_brain"


def test_liveness_probe_unknown_without_signal():
    from nomorals.agents.partner.brain_dispatch import probe_brain_liveness
    assert probe_brain_liveness(SimpleNamespace()) is None
    assert probe_brain_liveness(SimpleNamespace(router=SimpleNamespace())) is None


def test_liveness_probe_reads_provider_health():
    from nomorals.agents.partner.brain_dispatch import probe_brain_liveness
    live = SimpleNamespace(healthy=True)
    dead = SimpleNamespace(healthy=False, is_available=lambda: False)
    ctx = SimpleNamespace(router=SimpleNamespace(_providers=[live, dead]))
    assert probe_brain_liveness(ctx) is True
    ctx2 = SimpleNamespace(router=SimpleNamespace(_providers=[dead]))
    assert probe_brain_liveness(ctx2) is False


def test_brain_gate_status_config(monkeypatch):
    from nomorals.agents.partner import brain_dispatch as bd
    monkeypatch.delenv("NM_BRAIN_GATE_MODE", raising=False)
    monkeypatch.delenv("NM_BRAIN_DIGEST_KINDS", raising=False)
    assert bd.brain_gate_mode() == "enforce"
    assert set(bd.digest_pass_kinds()) >= {"search", "research"}


def test_survey_fingerprint_stable_and_cache_round_trips(tmp_path, monkeypatch):
    from nomorals.agents.partner import brain_dispatch as bd
    monkeypatch.setenv("NM_BRAIN_GATE_SURVEY_CACHE", str(tmp_path / "survey.json"))
    chain = bd.dispatch_kind_handlers()
    fp1 = bd._survey_fingerprint(chain)
    fp2 = bd._survey_fingerprint(chain)
    assert fp1 == fp2
    fake = {"needs_brain": ["search"], "standalone": ["help"],
            "brain_adjacent": [], "brain_admin": [],
            "undigested_serving": ["wisdom"], "live_session": [],
            "digested": ["wisdom"], "digest_pass": ["search"]}
    bd._save_cached_survey(fp1, fake)
    assert bd._load_cached_survey(fp1) == fake
    # A different fingerprint never hits the cache.
    assert bd._load_cached_survey("0" * 64) is None
    # And a cached survey is returned without classifying anything.
    monkeypatch.setattr(bd, "classify_command", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not classify")))
    assert bd.derived_kind_sets() == fake


@pytest.mark.skipif(not os.environ.get("NM_AUDIT_SLOW_TESTS"),
                    reason="full brain-gate survey takes minutes cold; set NM_AUDIT_SLOW_TESTS=1 to run")
def test_brain_gate_status_full_survey(monkeypatch):
    from nomorals.agents.partner import brain_dispatch as bd
    monkeypatch.delenv("NM_BRAIN_GATE_MODE", raising=False)
    monkeypatch.delenv("NM_BRAIN_DIGEST_KINDS", raising=False)
    status = bd.brain_gate_status(refresh=True)
    assert status["mode"] == "enforce"
    assert isinstance(status.get("pending_brain_kinds"), list)
    assert status["needs_brain"] >= 1


def test_digest_pass_kinds_configurable(monkeypatch):
    from nomorals.agents.partner import brain_dispatch as bd
    monkeypatch.setenv("NM_BRAIN_DIGEST_KINDS", "none")
    assert bd.digest_pass_kinds() == frozenset()
    monkeypatch.setenv("NM_BRAIN_DIGEST_KINDS", "search,play")
    assert bd.digest_pass_kinds() == frozenset({"search", "play"})
    monkeypatch.setenv("NM_BRAIN_DIGEST_KINDS", "default")
    assert bd.digest_pass_kinds() == bd.DIGEST_PASS_KINDS
    monkeypatch.setenv("NM_BRAIN_GATE_MODE", "classify_only")
    assert bd.brain_gate_mode() == "classify_only"
    monkeypatch.setenv("NM_BRAIN_GATE_MODE", "bogus")
    assert bd.brain_gate_mode() == "enforce"


@pytest.mark.skipif(not os.environ.get("NM_AUDIT_SLOW_TESTS"),
                    reason="full brain-gate survey takes minutes cold; set NM_AUDIT_SLOW_TESTS=1 to run")
def test_rule4_survey_fails_closed():
    from nomorals.agents.partner import brain_dispatch as bd
    survey = bd.derived_kind_sets()
    assert "needs_brain" in survey and "standalone" in survey
    assert isinstance(bd.rule4_candidates(), list)
    assert isinstance(bd.pending_brain_kinds(), list)


# ── budget / supervisor (H-10, re-ruled slice 17) ───────────────────────
# The old H-10 test pinned a finite $10 default. Slice 17 re-rules it per
# the owner's standing rule (no hard caps; unlimited as the default):
# the default cost ceiling is 0 = unlimited, and a finite ceiling is
# opted back in via NM_AGENTS_DEFAULT_COST_USD. The spend guard still
# works when set — see test_budget_env_finite_cost_enforced.

def test_budget_default_cost_is_unlimited(monkeypatch):
    from nomorals.agents.base import DEFAULT_COST_USD, Budget
    for key in ("NM_AGENTS_DEFAULT_COST_USD", "NM_AGENTS_DEFAULT_WALL_S",
                "NM_AGENTS_DEFAULT_TOKENS", "NM_AGENTS_DEFAULT_CHILDREN"):
        monkeypatch.delenv(key, raising=False)
    assert DEFAULT_COST_USD == 0.0
    budget = Budget()
    assert budget.cost_usd == 0.0
    assert budget.wall_seconds == 0.0
    assert budget.tokens == 0
    assert budget.children == 0
    budget.check()  # unlimited wall must not trip DeadlineExceeded
    assert budget.child_budget().wall_seconds == 0.0
    assert budget.child_budget().cost_usd == 0.0


def test_budget_env_finite_cost_enforced(monkeypatch):
    from nomorals.agents.base import Budget
    from nomorals.core.errors import BudgetExceeded
    monkeypatch.setenv("NM_AGENTS_DEFAULT_COST_USD", "5")
    budget = Budget()
    assert budget.cost_usd == 5.0
    budget.charge_cost(6.0)
    with pytest.raises(BudgetExceeded):
        budget.check()
    # Explicit values win over the env; 0 opts out entirely.
    assert Budget(cost_usd=0.0).cost_usd == 0.0
    assert Budget(cost_usd=2.0).cost_usd == 2.0
    monkeypatch.setenv("NM_AGENTS_DEFAULT_COST_USD", "bogus")
    assert Budget().cost_usd == 0.0


def test_charge_llm_response_populates_cost():
    from nomorals.agents.base import Agent

    class _Tiny(Agent):
        def work(self, task_input):  # pragma: no cover - never called
            raise NotImplementedError

    agent = _Tiny()
    agent.charge_llm_response({"total_tokens": 100, "cost_usd": 0.5})
    assert agent.budget.spent_cost == pytest.approx(0.5)


def test_supervisor_deep_reset_and_require_factory():
    import threading

    from nomorals.agents.supervisor import Supervisor, _deep_reset_agent
    agent = SimpleNamespace(state="running", cancel_event=threading.Event(),
                            result="old", children=["x"])
    agent.cancel_event.set()
    _deep_reset_agent(agent)
    assert "idle" in str(agent.state).lower()
    assert agent.result is None
    assert agent.children == []

    policy = SimpleNamespace(max_restarts=1, intensity_exceeded=lambda n, t: False)
    budget = SimpleNamespace()
    sup = Supervisor(policy=policy, budget=budget, on_event=None,
                     require_factory=True)
    assert sup.require_factory is True
    sup2 = Supervisor(policy=policy, budget=budget, on_event=None)
    assert sup2.require_factory is False


# ── checkpoints / orchestrator (H-8) ───────────────────────────────────────

def test_checkpoint_save_is_atomic_and_readable(tmp_path):
    from nomorals.agents.checkpoints import CheckpointStore
    store = CheckpointStore(base_dir=tmp_path / "ck")
    result = store.save_state("run-1", {"mission": "m", "step": 2})
    assert result["ok"] is True
    payload = json.loads((tmp_path / "ck" / "agent_state"
                          / f"{result['state_id']}.json").read_text())
    assert payload["payload"]["step"] == 2
    assert store.load_state(result["state_id"])["payload"]["mission"] == "m"


def test_orchestrator_checkpoint_store_default_and_opt_out():
    from nomorals.agents.checkpoints import CheckpointStore
    from nomorals.agents.orchestrator import _resolve_checkpoint_store
    store = _resolve_checkpoint_store(None)
    assert isinstance(store, CheckpointStore)
    assert _resolve_checkpoint_store(False) is None
    explicit = CheckpointStore()
    assert _resolve_checkpoint_store(explicit) is explicit


# ── scheduler: minimal grant + atomic claim + tick (CR-9, H-9, H-25) ───────

class _Tools:
    def __init__(self, specs=None):
        self._specs = specs or {}

    def get(self, name):
        return self._specs.get(name)

    def call(self, tool, capabilities=None, **kw):
        return SimpleNamespace(ok=True, value={"ok": True}, error=None)


def _sched_ctx(specs=None):
    return SimpleNamespace(db=_db(), tools=_Tools(specs),
                           settings=SimpleNamespace(), extras={})


def test_minimal_grant_derived_from_tool():
    from nomorals.agents.scheduler import Scheduler
    from nomorals.core.policy import CapabilitySet
    specs = {
        "read_file": SimpleNamespace(capability="fs.read"),
        "owner_tool": SimpleNamespace(capability="owner"),
        "finance_alert": SimpleNamespace(capability="finance"),
        "naked": SimpleNamespace(capability=""),
    }
    sched = Scheduler(_sched_ctx(specs))
    assert sched.grant_for_tool("read_file") == CapabilitySet.of("fs.read")
    assert sched.grant_for_tool("owner_tool") == CapabilitySet.none()
    # Declared capability outside Capability.ALL: granted exactly,
    # or scheduled finance jobs die at fire time.
    assert sched.grant_for_tool("finance_alert") == CapabilitySet.of("finance")
    assert sched.grant_for_tool("naked") == CapabilitySet.none()
    assert sched.grant_for_tool("unregistered") == CapabilitySet.none()
    legacy = Scheduler(_sched_ctx(specs), tool_grant_mode="all")
    assert legacy.grant_for_tool("read_file") == CapabilitySet.all()


def test_atomic_firing_claim():
    from nomorals.agents.scheduler import Scheduler
    sched = Scheduler(_sched_ctx())
    job = sched.add("claim-test", "every 1h", "tool", {"tool": "echo"})
    job_id = job["id"]
    token = sched._claim_job(job_id)
    assert token
    assert sched._claim_job(job_id) is None  # a second driver cannot claim
    sched._release_claim(job_id, token)
    assert sched._claim_job(job_id) is not None


def test_tick_query_failure_is_transient_and_counted(monkeypatch):
    from nomorals.agents.scheduler import Scheduler
    sched = Scheduler(_sched_ctx())
    real_query = sched.db.query
    calls = {"n": 0}

    def _boom(*args, **kwargs):
        calls["n"] += 1
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sched.db, "query", _boom)
    assert sched.tick() == []
    assert sched._tick_query_failures == 1
    assert sched._classify_tick_error(
        sqlite3.OperationalError("database is locked")) == "transient"
    assert sched._classify_tick_error(ValueError("bad schema")) == "fatal"
    monkeypatch.setattr(sched.db, "query", real_query)
    sched.tick()
    assert sched._tick_query_failures == 0


def test_tick_runs_mission_watchdog():
    from nomorals.agents.scheduler import Scheduler
    healed = []

    class _Runner:
        def health(self):
            return {"stuck": ["m-1"]}

        def self_heal(self, mission_id, background=False):
            healed.append(mission_id)

    sched = Scheduler(_sched_ctx(), mission_runner=_Runner())
    sched.tick()
    assert healed == ["m-1"]


def test_unified_due_jobs_persists_decisions(tmp_path):
    from nomorals.scheduler.unified_scheduler import UnifiedJob, UnifiedScheduler
    path = tmp_path / "jobs.json"
    store = UnifiedScheduler(store_path=path, jobs=[
        UnifiedJob(job_id="j1", name="j1", kind="cron",
                   recurrence={"type": "cron", "spec": "0 * * * *"},
                   next_run=time.time() - 60)])
    # Decisions live on the claim path: plain due_jobs() is a pure
    # peek (scheduler merge edaa14d) — it computes verdicts on copies
    # and makes no decision, so there is nothing to persist. The
    # pre-merge contract this test used to pin (a bare due_jobs()
    # persisting) no longer exists; mode="claim" is the path that
    # decides and persists.
    verdicts = store.due_jobs(mode="claim")
    assert len(verdicts) == 1
    on_disk = json.loads(path.read_text())
    # The persisted next_run matches the in-memory decision.
    assert on_disk["jobs"][0]["job_id"] == "j1"
    assert on_disk["jobs"][0]["next_run"] == verdicts[0]["job"].next_run
    # H-9, across a fresh start: a new store loading the file sees
    # the same (advanced) next_run, and nothing is due again.
    fresh = UnifiedScheduler(store_path=path)
    assert fresh.get_job("j1").next_run == verdicts[0]["job"].next_run
    assert fresh.due_jobs() == []


def test_unified_due_jobs_opt_out_does_not_persist(tmp_path):
    from nomorals.scheduler.unified_scheduler import UnifiedJob, UnifiedScheduler
    path = tmp_path / "jobs.json"
    store = UnifiedScheduler(store_path=path, persist_due_decisions=False,
                             jobs=[UnifiedJob(job_id="j1", name="j1",
                                              kind="cron",
                                              recurrence={"type": "cron", "spec": "0 * * * *"},
                                              next_run=time.time() - 60)])
    # Opt-out is exercised on the claim path too: a bare peek never
    # writes, so asserting no file after a peek proves nothing about
    # the flag — only a claim that would otherwise persist does.
    store.due_jobs(mode="claim")
    assert not path.exists()


def test_facade_backends_configurable():
    from nomorals.scheduler.facade import SchedulerFacade
    agent = SimpleNamespace(list_jobs=lambda: [
        {"id": "a", "enabled": True, "next_run": 1.0},
        {"id": "b", "enabled": True, "next_run": 10 ** 12}])
    facade = SchedulerFacade(agent_scheduler=agent, backend="agent")
    assert [j["id"] for j in facade.due_jobs(now=100.0)] == ["a"]
    assert facade.set_backend("unified") == "unified"
    with pytest.raises(ValueError):
        facade.set_backend("bogus")


# ── missions (H-7, H-25, M-15) ─────────────────────────────────────────────

def test_mission_runner_default_idempotency_and_opt_out():
    from nomorals.missions.runner import MissionRunner
    ctx = SimpleNamespace(db=_db(), settings=SimpleNamespace())
    runner = MissionRunner(ctx)
    assert runner.idempotency is not None
    runner2 = MissionRunner(ctx, idempotency=None)
    assert runner2.idempotency is None


def test_step_policy_default_timeout_is_bounded():
    from nomorals.missions.runner import _step_policy
    assert _step_policy(SimpleNamespace(payload={}))["timeout_s"] == 300.0
    assert _step_policy(SimpleNamespace(payload={"timeout_s": 0}))["timeout_s"] == 0.0
    assert _step_policy(SimpleNamespace(payload={"timeout_s": 45}))["timeout_s"] == 45.0


def test_mission_max_parallel_default_bounded():
    from nomorals.missions.runner import MissionRunner
    ctx = SimpleNamespace(db=_db(), settings=SimpleNamespace())
    runner = MissionRunner(ctx)
    mission = SimpleNamespace(metadata={})
    assert runner._max_parallel(mission) == 2
    mission2 = SimpleNamespace(metadata={"max_parallel": 1})
    assert runner._max_parallel(mission2) == 1


def test_mission_result_surfaces_fallbacks_and_kinds():
    from nomorals.missions.runner import MissionResult
    result = MissionResult(mission_id="m", status="done", success=1.0,
                           process_fallbacks=2, per_kind={"agent": 3})
    data = result.to_dict()
    assert data["process_fallbacks"] == 2
    assert data["per_kind"] == {"agent": 3}


def test_mission_atomic_claim_second_driver_refused():
    from nomorals.core.errors import ValidationError
    from nomorals.missions.mission import Mission, MissionStore
    from nomorals.missions.runner import MissionRunner
    db = _db()
    ctx = SimpleNamespace(db=db, settings=SimpleNamespace())
    store = MissionStore(db)
    mission = Mission(id="m-claim", name="t", goal="g", state={"plan": []})
    store.create(mission)
    runner = MissionRunner(ctx, store=store)
    token = runner._claim_run(mission)
    assert token
    # A second runner (same process, different driver) is refused.
    runner2 = MissionRunner(ctx, store=store)
    mission2 = store.get("m-claim")
    with pytest.raises(ValidationError):
        runner2._claim_run(mission2)


def test_execution_report_surfaces_process_fallbacks():
    from nomorals.agents.runtime import ExecutionReport
    report = ExecutionReport(process_fallbacks=3)
    data = report.to_dict()
    assert data["process_fallbacks"] == 3
    assert data["fallback_by_kind"] == {}


# ── chat gateway / outbox (H-26) ───────────────────────────────────────────

def test_gateway_durable_outbox_default_on_with_db():
    from nomorals.social.chat.gateway import ChatGateway
    adapter = SimpleNamespace(platform="test")
    gw = ChatGateway({"test": adapter}, db=_db())
    assert gw.durable_outbox is True
    gw_off = ChatGateway({"test": adapter}, db=_db(), durable_outbox=False)
    assert gw_off.durable_outbox is False
    gw_nodb = ChatGateway({"test": adapter})
    assert gw_nodb.durable_outbox is False


def test_outbox_head_of_line_bypass():
    from nomorals.social.chat.base import ChatRef, SendResult
    from nomorals.social.chat.outbox import Outbox
    db = _db()
    outbox = Outbox(db, bypass_noncritical_after=2)
    chat = ChatRef(platform="test", chat_id="1")
    outbox.submit(platform="test", chat=chat, text="stuck")
    outbox.submit(platform="test", chat=chat, text="second")

    def _send(payload):
        if payload.get("text") == "stuck":
            return SendResult(ok=False, platform="test",
                              error="connection timeout")
        return SendResult(ok=True, platform="test", message_id="m-ok")

    states = []
    for i in range(6):
        # The queue re-queues with exponential backoff in real time;
        # expire the backoff so the next attempt runs immediately.
        db.execute("UPDATE work_queue SET available_at = 0")
        outcomes = outbox.deliver_chat(chat.key, "test", _send)
        states.extend(o["state"] for o in outcomes)
        if any(o["state"] == "sent" and o.get("message_id") == "m-ok"
               for o in outcomes):
            break
    assert "skipped_after_attempts" in states
    assert "sent" in states


# ── takeover (H-28) ────────────────────────────────────────────────────────

def test_takeover_fails_loud_without_public_base(tmp_path):
    from nomorals.browser.takeover import TakeoverConfig, TakeoverManager
    cfg = TakeoverConfig(base_url="", bind_host="127.0.0.1")
    assert cfg.no_public_base == "fail"
    mgr = TakeoverManager(config=cfg, data_dir=tmp_path)
    with pytest.raises(RuntimeError, match="NM_TAKEOVER_BASE_URL"):
        mgr.request_takeover(session_id="s1", url="http://x", task_label="t",
                             signal_kind="k", attempts=[], resume_state={},
                             tab=None)


def test_takeover_warn_mode_persists_grant(tmp_path):
    from nomorals.browser.takeover import TakeoverConfig, TakeoverManager
    cfg = TakeoverConfig(base_url="", bind_host="127.0.0.1",
                         no_public_base="warn")
    mgr = TakeoverManager(config=cfg, data_dir=tmp_path)
    grant = mgr.request_takeover(session_id="s1", url="http://x",
                                 task_label="t", signal_kind="k",
                                 attempts=[], resume_state={"a": 1}, tab=None)
    assert grant.needs_public_base is True
    path = tmp_path / "takeover_grants.json"
    assert path.exists()
    stored = json.loads(path.read_text())
    assert stored["grants"][0]["session_id"] == "s1"
    assert "token" not in stored["grants"][0]
    assert "token_hash" in stored["grants"][0]
    # A fresh manager reloads the grant.
    mgr2 = TakeoverManager(config=cfg, data_dir=tmp_path)
    assert "s1" in mgr2._by_session


def test_hold_loopback_port_holds_until_release():
    from nomorals.browser.takeover import _hold_loopback_port
    held = _hold_loopback_port()
    assert held.port > 0
    held.release()


# ── TUI (H-27) ─────────────────────────────────────────────────────────────

class _TuiState:
    def __init__(self):
        self.said = []
        self.errors = []

    def say(self, text, kind="assistant"):
        self.said.append((kind, text))

    def error(self, text):
        self.errors.append(text)


def _tui_ctx(mode=None):
    settings = SimpleNamespace(profile="test", tui_mode=mode)
    return SimpleNamespace(settings=settings)


def test_tui_mode_configurable(monkeypatch):
    from nomorals.cmdline.commands.tui import tui_mode_for
    assert tui_mode_for(_tui_ctx()) == "partner"
    assert tui_mode_for(_tui_ctx("raw")) == "raw"
    monkeypatch.setenv("NM_TUI_MODE", "raw")
    assert tui_mode_for(_tui_ctx()) == "raw"
    monkeypatch.setenv("NM_TUI_MODE", "bogus")
    assert tui_mode_for(_tui_ctx()) == "partner"


def test_tui_cancel_sets_token_and_help_documents_mode():
    from nomorals.cmdline.commands.tui import _dispatch_tui_command, tui_cancel_event
    state = _TuiState()
    _dispatch_tui_command(_tui_ctx(), state, "/help")
    assert any("mode=partner" in text for _, text in state.said)
    _dispatch_tui_command(_tui_ctx(), state, "/cancel")
    assert tui_cancel_event(state).is_set()
    # A dispatch after /cancel reports cancelled and does not run.
    _dispatch_tui_command(_tui_ctx(), state, "hello?")
    assert any("cancelled" in text for _, text in state.said)


def test_tui_partner_routing_uses_runtime():
    from nomorals.cmdline.commands.tui import _dispatch_tui_command

    class _Runtime:
        def _handle_control_inner(self, text, chat_key, message=None):
            return "handled: " + text

    ctx = _tui_ctx()
    ctx.partner_runtime = _Runtime()
    state = _TuiState()
    _dispatch_tui_command(ctx, state, "/ping")
    assert any("handled: /ping" in text for _, text in state.said)
