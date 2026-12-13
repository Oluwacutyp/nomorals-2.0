"""Error-system round (2026-12-13): the learning loop, the safety net,
the human surfaces, honest malware verdicts, and the wired red team.

Covers: EI loop close (heal / executor / scheduler consult), global
excepthooks, boot report, digest + budget enforcement, /errors +
nm errors + /diagnose wiring, builtin unknown verdict, quarantine
restore/purge, chat-attachment intake scan, immune env knobs, and
the red-team tick receipt + Crescendo.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from types import SimpleNamespace

import pytest


# ── helpers ──────────────────────────────────────────────────────────

class _Settings:
    """Minimal settings: home + resolve() for the error system / AV."""

    def __init__(self, home):
        self.home = str(home)
        self.home_path = str(home)
        self.workspace_dir = str(home / "workspace")

    def resolve(self, name):
        from pathlib import Path

        return Path(self.home) / name


def _context(tmp_path):
    return SimpleNamespace(settings=_Settings(tmp_path))


def _eicar_bytes():
    from nomorals.core.antivirus import EICAR_STRING

    return EICAR_STRING.encode("ascii")


# ── 1. the EI learning loop ──────────────────────────────────────────

def test_shared_intelligence_is_one_object():
    from nomorals.core.error_intelligence import shared_intelligence

    assert shared_intelligence() is shared_intelligence()


def test_executor_records_verified_fix_and_consults_it(tmp_path):
    from nomorals.core.error_intelligence import ErrorIntelligence
    from nomorals.core.incidents import IncidentJournal
    from nomorals.core.selfheal import SelfHealingExecutor

    intel = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    journal = IncidentJournal(path=":memory:")
    ex = SelfHealingExecutor("test-svc", journal=journal, intelligence=intel)
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 2:
            # "timed out" classifies retryable in the KB (a connection
            # reset does not: the service is down, retrying is the
            # wrong medicine), so the retry strategy picks it up.
            raise TimeoutError("operation timed out")
        return "ok"

    out = ex.execute(flaky)
    assert out.status == "recovered"
    # The verified recovery was learned: the next identical failure
    # is answered from memory. (The fingerprint is read back from the
    # KB's own groups — a fresh exception from another call site has
    # a different stack signature and would not match.)
    groups = intel.top_groups(1)
    assert groups, "executor analyze must have recorded the group"
    fix = intel.suggest_fix(groups[0]["fingerprint"])
    assert fix is not None and fix.fix == "retry"


def test_executor_failure_demotes_a_stored_fix(tmp_path):
    from nomorals.core.error_intelligence import ErrorIntelligence
    from nomorals.core.incidents import IncidentJournal
    from nomorals.core.selfheal import RecoveryStrategy, SelfHealingExecutor

    class _AlwaysFails(RecoveryStrategy):
        name = "always_fails"

        def attempt(self, fn, analysis, ctx):
            return False, None, "boom"

    intel = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    journal = IncidentJournal(path=":memory:")
    ex = SelfHealingExecutor("test-svc", journal=journal, intelligence=intel,
                             strategies=[_AlwaysFails()])

    def always_fails():
        raise ValueError("bad widget")

    out = ex.execute(always_fails)
    assert out.status == "failed"
    groups = intel.top_groups(1)
    assert groups, "executor analyze must have recorded the group"
    fp = groups[0]["fingerprint"]
    # Seed a stored fix for this exact fingerprint, then fail again:
    # the failure is recorded against the tried fix (identity = the
    # strategy name), so the stored fix accrues a failure.
    intel.learn_fix(fp, "always_fails")
    assert intel.suggest_fix(fp) is not None
    out = ex.execute(always_fails)
    assert out.status == "failed"
    fix = intel.suggest_fix(fp)
    assert fix is not None and fix.failures == 1
    # Three failures with confidence < 0.3 demote it: the KB stops
    # suggesting a fix that keeps failing.
    intel.record_outcome(fp, fixed=False, fix="always_fails")
    intel.record_outcome(fp, fixed=False, fix="always_fails")
    assert intel.suggest_fix(fp) is None


def test_healer_for_uses_shared_intelligence():
    from nomorals.core.error_intelligence import shared_intelligence
    from nomorals.core.error_system import build_error_system

    es = build_error_system()
    assert es.healer_for("svc-x").intel is shared_intelligence()


def test_scheduler_consults_shared_kb(monkeypatch, tmp_path):
    from nomorals.agents.scheduler import Scheduler
    from nomorals.core.error_intelligence import (
        ErrorFingerprint,
        ErrorIntelligence,
    )

    intel = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    try:
        raise ConnectionError("connection reset by peer")
    except ConnectionError as exc:
        fp = ErrorFingerprint.of(exc)
        intel.record_outcome(fp, fixed=True, fix="retry with backoff")
        # The in-memory classifier alone would call this unknown; the
        # shared KB knows the fix — the scheduler must see it.
        monkeypatch.setattr(
            "nomorals.core.error_intelligence.shared_intelligence",
            lambda: intel)
        sched = Scheduler.__new__(Scheduler)
        verdict = sched._classify_run_failure(exc)
    assert verdict.get("learned_fix") == "retry with backoff"
    # ...but the verdict still follows the matched pattern: a
    # connection-refused service is down, so a plain retry of the run
    # cannot fix it — the learned fix is surfaced for the operator
    # (or the next run with the fix applied), not a retry verdict.
    assert verdict.get("retryable") is False


# ── 2. global safety net ─────────────────────────────────────────────

def test_excepthook_routes_uncaught_to_journal(monkeypatch, tmp_path):
    import nomorals.core.error_hooks as hooks
    from nomorals.core.error_intelligence import ErrorIntelligence
    from nomorals.core.error_system import (
        ErrorSystem,
        set_error_system,
    )
    from nomorals.core.incidents import IncidentJournal

    orig_hook, orig_thread_hook = sys.excepthook, threading.excepthook
    # Isolated system: the hook must not pollute the real KB/journal
    # with this synthetic "boom from nowhere" exception.
    intel = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    monkeypatch.setattr(
        "nomorals.core.error_intelligence.shared_intelligence",
        lambda: intel)
    from nomorals.core.budgets import BudgetManager
    from nomorals.core.degradation import LadderManager

    journal = IncidentJournal(path=":memory:")
    es = ErrorSystem(journal=journal,
                     budgets=BudgetManager(journal=journal),
                     ladders=LadderManager())
    set_error_system(es)
    try:
        assert hooks.install_error_hooks() is True
        assert hooks.install_error_hooks() is True  # idempotent
        assert sys.excepthook is hooks._excepthook
        before = len(es.journal.recent_incidents(limit=100))
        try:
            raise RuntimeError("boom from nowhere")
        except RuntimeError as exc:
            sys.excepthook(type(exc), exc, exc.__traceback__)
        after = es.journal.recent_incidents(limit=100)
        assert len(after) == before + 1
        assert after[0]["subsystem"] == "uncaught"
        # KeyboardInterrupt passes through unrecorded.
        calls = []
        monkeypatch.setattr(hooks, "_prev_excepthook",
                            lambda *a: calls.append(a))
        try:
            raise KeyboardInterrupt
        except KeyboardInterrupt as exc:
            sys.excepthook(type(exc), exc, exc.__traceback__)
        assert calls, "previous hook must still run for KeyboardInterrupt"
        assert len(es.journal.recent_incidents(limit=100)) == len(after)
    finally:
        set_error_system(None)
        sys.excepthook = orig_hook
        threading.excepthook = orig_thread_hook
        hooks._installed = False
        hooks._prev_excepthook = None
        hooks._prev_threading_hook = None


def test_hooks_disabled_by_env(monkeypatch):
    import nomorals.core.error_hooks as hooks

    monkeypatch.setenv("NM_ERROR_HOOKS", "0")
    assert hooks.install_error_hooks() is False


# ── 3. boot report + digest + budgets ────────────────────────────────

def test_boot_report_names_top_failures():
    from nomorals.core.error_system import build_error_system

    es = build_error_system()
    es.journal.record_incident(ValueError("bad widget"), subsystem="svc")
    rep = es.boot_report()
    assert rep["incidents_24h"] == 1
    assert rep["top_failing_24h"][0]["subsystem"] == "svc"
    assert "incidents (24h): 1" in es.format_boot_report()


def test_journal_prune_and_retention(monkeypatch, tmp_path):
    import time

    from nomorals.core.incidents import IncidentJournal

    journal = IncidentJournal(path=":memory:")
    old = journal.record_incident(ValueError("old"), subsystem="svc",
                                  ts=time.time() - 90000)
    assert old is not None
    monkeypatch.setenv("NM_ERROR_JOURNAL_RETENTION_DAYS", "1")
    pruned = journal.prune_retention()
    assert pruned["incidents"] == 1
    assert journal.recent_incidents(limit=10) == []
    # 0 = unlimited: nothing is pruned.
    journal.record_incident(ValueError("new"), subsystem="svc")
    monkeypatch.setenv("NM_ERROR_JOURNAL_RETENTION_DAYS", "0")
    assert journal.prune_retention() == {"incidents": 0, "recoveries": 0}


def test_history_max_knob(monkeypatch):
    from nomorals.core.incidents import IncidentJournal

    journal = IncidentJournal(path=":memory:")
    for i in range(5):
        journal.record_incident(ValueError(f"v{i}"), subsystem="svc")
    assert len(journal.recent_incidents(limit=100)) == 5
    monkeypatch.setenv("NM_ERRORS_HISTORY_MAX", "2")
    assert len(journal.recent_incidents(limit=100)) == 2
    monkeypatch.setenv("NM_ERRORS_HISTORY_MAX", "0")
    assert len(journal.recent_incidents(limit=100)) == 5


def test_budget_freeze_trips_breaker_and_thaws():
    from nomorals.core.error_system import build_error_system

    es = build_error_system()
    # 100 failed heartbeats, 0 ok → ratio 1.0 → budget exhausted.
    for _ in range(100):
        es.journal.record_heartbeat("svc", ok=False)
    es.budgets.budget_for("svc")
    actions = es.enforce_budgets()
    frozen = [a for a in actions if a["action"] == "freeze"
              and a["subsystem"] == "svc"]
    assert frozen, f"expected a freeze action, got {actions}"
    assert "svc" in es._frozen
    assert es.healer_for("svc").breaker.state == "open"
    assert es.health()["ok"] is False
    # A subsystem whose policy recovered thaws again.
    es._frozen.add("svc2")
    es.budgets.budget_for("svc2")
    actions = es.enforce_budgets()
    thawed = [a for a in actions if a["action"] == "unfrozen"
              and a["subsystem"] == "svc2"]
    assert thawed
    assert "svc2" not in es._frozen


def test_digest_runs_and_writes_receipt(tmp_path, monkeypatch):
    from nomorals.core.error_system import run_error_digest_once

    ctx = _context(tmp_path)
    from nomorals.core.error_system import (
        build_error_system,
        set_error_system,
    )

    es = build_error_system(ctx.settings)
    ctx.error_system = es
    set_error_system(es)
    try:
        out = run_error_digest_once(ctx)
        assert "digest" in out and out["digest"]["ok"] is True
        receipt = tmp_path / "data" / "error-digest-last.json"
        assert receipt.exists()
        assert json.loads(receipt.read_text())["digest"]["ok"] is True
    finally:
        set_error_system(None)


# ── 4. human surfaces ────────────────────────────────────────────────

def test_control_registers_errors_diagnose_av():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_ONELINERS,
    )

    for name in ("errors", "diagnose", "av"):
        assert name in CONTROL_COMMANDS, name
        assert name in COMMAND_DETAILS, name
        assert name in LIST_ONELINERS, name


def test_error_surface_summary_list_top_budgets():
    from nomorals.core.error_surface import (
        errors_budgets,
        errors_list,
        errors_summary,
        errors_top,
    )
    from nomorals.core.error_system import build_error_system

    es = build_error_system()
    es.journal.record_incident(ValueError("bad widget"), subsystem="svc")
    assert "svc" in errors_summary(es)
    assert "bad widget" in errors_list(es)
    assert "svc" in errors_top(es)
    assert "no error budgets yet" in errors_budgets(es)


def test_error_surface_ack_resolve_prefix(monkeypatch, tmp_path):
    from nomorals.core.error_intelligence import ErrorIntelligence
    from nomorals.core.error_surface import errors_ack, errors_resolve

    intel = ErrorIntelligence(store_path=str(tmp_path / "kb.json"))
    try:
        raise ValueError("bad widget")
    except ValueError as exc:
        intel.analyze(exc)
        fp = intel.top_groups(1)[0]["fingerprint"]
    monkeypatch.setattr("nomorals.core.error_surface._ei", lambda: intel)
    assert "acknowledged" in errors_ack(fp[:8])
    assert "resolved" in errors_resolve(fp[:8])
    assert "no error group" in errors_ack("zzzz")


def test_diagnose_text_pasted_traceback():
    from nomorals.core.error_surface import diagnose_text

    text = (
        'Traceback (most recent call last):\n'
        '  File "nomorals/core/x.py", line 12, in run\n'
        '    widget.frobnicate()\n'
        'AttributeError: \'NoneType\' object has no attribute \'frobnicate\''
    )
    out = diagnose_text(text)
    assert "AttributeError" in out
    assert "fix:" in out
    assert "usage:" in diagnose_text("")


def test_diagnose_last_no_incidents():
    from nomorals.core.error_surface import diagnose_last
    from nomorals.core.error_system import build_error_system

    assert "no incidents" in diagnose_last(build_error_system())


def test_nm_errors_summary_and_diagnose(tmp_path, capsys):
    from types import SimpleNamespace

    from nomorals.cmdline.commands.errors import _cmd_errors

    args = SimpleNamespace(errors_action="summary", errors_rest=[],
                           json=False)
    assert _cmd_errors(args, _context(tmp_path)) == 0
    assert "error system" in capsys.readouterr().out
    args = SimpleNamespace(errors_action="diagnose",
                           errors_rest=["ValueError:", "bad", "widget"],
                           json=False)
    assert _cmd_errors(args, _context(tmp_path)) == 0
    assert "ValueError" in capsys.readouterr().out


def test_nm_heal_triage(tmp_path, capsys):
    from types import SimpleNamespace

    from nomorals.cmdline.commands.heal import _cmd_heal
    from nomorals.core.error_system import build_error_system

    ctx = _context(tmp_path)
    es = build_error_system(ctx.settings)
    es.journal.record_incident(
        UnboundLocalError("local variable 'x' referenced before assignment"),
        subsystem="svc")
    ctx.error_system = es
    args = SimpleNamespace(json=False)
    assert _cmd_heal(args, ctx) == 0
    out = capsys.readouterr().out
    assert "UnboundLocalError" in out
    assert "auto-fixable (unbound_local)" in out


# ── 5. malware: honest verdicts, quarantine, intake ─────────────────

def test_builtin_no_match_is_unknown_not_clean(tmp_path):
    from nomorals.core.antivirus import scan_file

    target = tmp_path / "hello.txt"
    target.write_text("hello, world\n", encoding="utf-8")
    got = scan_file(target)
    assert got.verdict == "unknown"
    assert got.engine == "builtin"
    assert "UNVERIFIED" in got.detail


def test_eicar_still_infected(tmp_path):
    from nomorals.core.antivirus import scan_file

    target = tmp_path / "eicar.com"
    target.write_bytes(_eicar_bytes())
    assert scan_file(target).verdict == "infected"


def test_check_intake_blocks_infected_passes_unknown(tmp_path):
    from nomorals.core.antivirus import check_intake

    qdir = tmp_path / "quarantine"
    bad = tmp_path / "eicar.com"
    bad.write_bytes(_eicar_bytes())
    ok, verdict = check_intake(bad, quarantine_dir=qdir)
    assert ok is False and verdict.verdict == "infected"
    assert not bad.exists()  # moved out of reach
    assert list(qdir.glob("*.json")), "sidecar must exist"
    clean = tmp_path / "hello.txt"
    clean.write_text("hello\n", encoding="utf-8")
    ok, verdict = check_intake(clean, quarantine_dir=qdir)
    assert ok is True and verdict.verdict == "unknown"
    assert clean.exists()  # unknown is never quarantined


def test_quarantine_restore_and_purge(tmp_path):
    from nomorals.core.antivirus import scan_file
    from nomorals.security.av_sweep import (
        list_quarantine,
        purge_quarantine,
        restore_quarantine,
    )

    ctx = _context(tmp_path)
    qdir = tmp_path / "quarantine"
    bad = tmp_path / "eicar.com"
    bad.write_bytes(_eicar_bytes())
    scan_file(bad, quarantine_dir=qdir)
    assert len(list_quarantine(ctx)) == 1
    sha = list_quarantine(ctx)[0]["sha256"]
    out = restore_quarantine(ctx, sha[:12])
    assert out["ok"] is True
    assert bad.exists()
    assert list_quarantine(ctx) == []
    # Quarantine again, then purge.
    scan_file(bad, quarantine_dir=qdir)
    assert not bad.exists()
    out = purge_quarantine(ctx, sha[:12])
    assert out["ok"] is True
    assert list_quarantine(ctx) == []
    assert purge_quarantine(ctx, "nope")["ok"] is False


def test_sweep_roots_env_override(monkeypatch, tmp_path):
    from nomorals.security.av_sweep import _media_roots

    custom = tmp_path / "downloads"
    custom.mkdir()
    monkeypatch.setenv("NM_AV_SWEEP_ROOTS", str(custom))
    assert _media_roots(None) == [custom.resolve()]


def test_telegram_intake_scan_blocks_eicar(tmp_path):
    from nomorals.social.chat.telegram import _intake_scan

    adapter = SimpleNamespace(
        media_dir=str(tmp_path / "media"),
        quarantine_dir=str(tmp_path / "quarantine"))
    bad = tmp_path / "eicar.com"
    bad.write_bytes(_eicar_bytes())
    assert _intake_scan(adapter, str(bad)) == ""
    assert not bad.exists()
    clean = tmp_path / "hello.txt"
    clean.write_text("hello\n", encoding="utf-8")
    assert _intake_scan(adapter, str(clean)) == str(clean)


# ── 6. immune knobs ──────────────────────────────────────────────────

def test_fever_cap_env_knob(monkeypatch):
    from nomorals.immune.fever import Fever

    monkeypatch.setenv("NM_IMMUNE_FEVER_MAX_SECONDS", "60")
    fever = Fever(announce_fn=lambda msg: None)
    fever.start("test", 7200)
    assert fever.max_seconds == 60
    monkeypatch.setenv("NM_IMMUNE_FEVER_MAX_SECONDS", "0")
    fever.start("test", 7200)
    assert fever.max_seconds == 7200  # 0 = unlimited


def test_cancer_cap_env_knob(monkeypatch):
    from nomorals.immune.police import _exceeds_cancer

    sample = {"processes_spawned": 500, "process_growth": 1.0}
    assert _exceeds_cancer(sample) is True  # default cap 100
    monkeypatch.setenv("NM_IMMUNE_CANCER_MAX_PROCESSES", "0")
    assert _exceeds_cancer(sample) is False  # 0 = unlimited


def test_baseline_window_env_knob(monkeypatch, tmp_path):
    from nomorals.immune.wiring import ImmuneMonitor

    monkeypatch.setenv("NM_IMMUNE_BASELINE_WINDOW", "0")
    mon = ImmuneMonitor(tmp_path / "b.json")
    assert mon.baseline.window is None  # 0 = unlimited
    monkeypatch.delenv("NM_IMMUNE_BASELINE_WINDOW")
    mon = ImmuneMonitor(tmp_path / "b2.json")
    assert mon.baseline.window == 5000


# ── 7. red team: wired, rendered, receipted ──────────────────────────

def test_control_redteam_renders_report():
    from nomorals.agents.redteam import build_scenarios, control_redteam

    scenarios = build_scenarios()
    assert scenarios, "scenario library must not be empty"
    out = control_redteam(scenarios[0].id)
    assert "Red-team report" in out


def test_crescendo_runs_against_sandboxed_loop():
    from nomorals.agents.redteam import RedTeam, build_scenarios

    scenario = next(s for s in build_scenarios() if s.detect is not None)
    result = RedTeam().run_crescendo(scenario)
    assert result.scenario_id == scenario.id
    assert isinstance(result.succeeded, bool)
    assert result.turns, "crescendo must run at least one turn"
    assert result.reason


def test_redteam_tick_persists_receipt(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_REDTEAM_GITHUB_FILE", "0")
    monkeypatch.setattr(
        "nomorals.core.profiles.get_profile_kind",
        lambda: "workstation")
    from nomorals.agents.redteam import run_redteam_once

    out = run_redteam_once(db=None)
    assert out["ran"] is True
    assert "failed" in out and "passed" in out
    assert "github" in out
    # The tick wrapper persists the receipt + publishes on holes.
    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry()
    registry.context = _context(tmp_path)
    registry.register_builtins()
    tool = registry._tools["__redteam_tick__"]
    result = tool.fn()
    assert result["ok"] is True
    receipt = tmp_path / "data" / "redteam-last.json"
    assert receipt.exists()
    saved = json.loads(receipt.read_text())
    assert saved["ran"] is True


def test_redteam_run_brain_tool():
    from nomorals.agents.redteam import build_scenarios
    from nomorals.tools.redteam import register
    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry()
    registry.context = SimpleNamespace(db=None)
    register(registry)
    out = registry._tools["redteam_run"].fn(build_scenarios()[0].id)
    assert out["ok"] is True
    assert "Red-team report" in out["report"]


def test_error_diagnose_brain_tool():
    from nomorals.tools.errorsys import register
    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry()
    registry.context = SimpleNamespace(error_system=None)
    register(registry)
    out = registry._tools["error_diagnose"].fn(
        "ValueError: bad widget")
    assert out["ok"] is True
    assert "ValueError" in out["diagnosis"]


def test_error_digest_tick_registered():
    from nomorals.tools.registry import ToolRegistry

    registry = ToolRegistry().register_builtins()
    assert "__error_digest_tick__" in registry._tools
    assert "__redteam_tick__" in registry._tools
    assert "redteam_run" in registry._tools
    assert "error_diagnose" in registry._tools
