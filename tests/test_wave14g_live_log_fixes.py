"""Wave-14G live-log fixes (Stephanie's pasted runtime logs).

1. finance.trading_journal: tail-bounded reads, one aggregated
   rate-limited corrupt-line warning (not one per line per read),
   inspect/quarantine/repair/restore verbs that never delete owner
   data, equity_curve included.
2. core.error_intelligence + sync tick: "no sync peer configured"
   is a known configuration state (exact NM_HUB_URL remedy, no
   escalation), and the background tick degrades to a labelled
   skip instead of a job failure.
3. agents.scheduler fencing: a stolen claim's loser completion is
   correct fencing — INFO provenance, winner stands, loser outcome
   recorded as fenced_out, no phantom retry. Detached retry
   completion fences on the dispatch stamp too.
"""
from __future__ import annotations

import json
import logging
import time
from types import SimpleNamespace

import pytest

from nomorals.finance import trading_journal as tj


def _write(path, lines):
    path.write_bytes(b"".join(
        (line if isinstance(line, bytes) else line.encode()) + b"\n"
        for line in lines))
    return path


def _rec(event, **kw):
    return json.dumps({"event": event, "ts": 1.0, **kw})


# ── 1. trading journal ───────────────────────────────────────────────

def test_read_events_aggregates_corrupt_warning_once_per_read(
        tmp_path, caplog, monkeypatch):
    learned = []
    import nomorals.finance.department as dept
    monkeypatch.setattr(
        dept, "record_outcome",
        lambda action, success, **kw: learned.append((action, success, kw)))
    path = _write(tmp_path / "j.jsonl", [
        _rec("a", n=1), "{torn", _rec("a", n=2), "[1,2]", "not json",
        _rec("a", n=3)])
    with caplog.at_level(logging.WARNING, logger=tj.__name__):
        records = tj.read_events(limit=50, path=path)
    assert [r["n"] for r in records] == [3, 2, 1]
    warnings = [r for r in caplog.records
                if r.levelno >= logging.WARNING]
    assert len(warnings) == 1  # aggregated, not one per corrupt line
    msg = warnings[0].getMessage()
    assert "3 corrupt line(s)" in msg
    assert "2, 4, 5" in msg  # line numbers named
    assert learned and learned[0][0] == "trading_journal_corrupt_lines"
    assert learned[0][1] is False
    assert learned[0][2].get("status") == "errored"


def test_corrupt_warning_rate_limited_per_file_state(
        tmp_path, caplog, monkeypatch):
    monkeypatch.delenv("NM_FINANCE_JOURNAL_WARN_SUPPRESS_S",
                       raising=False)
    path = _write(tmp_path / "j.jsonl", ["{torn", _rec("a", n=1)])
    with caplog.at_level(logging.WARNING, logger=tj.__name__):
        for _ in range(10):  # the live-log spam shape: 10x in 7s
            tj.read_events(limit=50, path=path)
    warnings = [r for r in caplog.records
                if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    # A changed file state warns again immediately.
    with path.open("a", encoding="utf-8") as fh:
        fh.write("{also torn\n")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=tj.__name__):
        tj.read_events(limit=50, path=path)
    warnings = [r for r in caplog.records
                if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert "2 corrupt line(s)" in warnings[0].getMessage()


def test_corrupt_warning_suppress_zero_is_owner_override(
        tmp_path, caplog, monkeypatch):
    monkeypatch.setenv("NM_FINANCE_JOURNAL_WARN_SUPPRESS_S", "0")
    path = _write(tmp_path / "j.jsonl", ["{torn", _rec("a", n=1)])
    with caplog.at_level(logging.WARNING, logger=tj.__name__):
        tj.read_events(limit=50, path=path)
        tj.read_events(limit=50, path=path)
    warnings = [r for r in caplog.records
                if r.levelno >= logging.WARNING]
    assert len(warnings) == 2  # one aggregated warning per read


def test_read_events_limit_is_tail_bounded(tmp_path, caplog):
    # Corrupt line far outside the tail window: never scanned, so
    # no warning and no whole-file parse on a limit=5 read.
    lines = ["{ancient torn"] + [_rec("a", n=i) for i in range(500)]
    path = _write(tmp_path / "j.jsonl", lines)
    with caplog.at_level(logging.WARNING, logger=tj.__name__):
        records = tj.read_events(limit=5, path=path)
    assert [r["n"] for r in records] == [499, 498, 497, 496, 495]
    assert not [r for r in caplog.records
                if r.levelno >= logging.WARNING]


def test_read_events_event_filter_tail_correctness(tmp_path):
    lines = []
    for i in range(100):
        lines.append(_rec("equity_observation", equity=float(i)))
        lines.append(_rec("noise", n=i))
    path = _write(tmp_path / "j.jsonl", lines)
    records = tj.read_events(limit=3, event="equity_observation",
                             path=path)
    assert [r["equity"] for r in records] == [99.0, 97.0, 95.0] or \
        [r["equity"] for r in records] == [99.0, 98.0, 97.0]


def test_equity_curve_tail_and_corrupt_provenance(tmp_path):
    lines = [_rec("equity_observation", equity=float(i))
             for i in range(50)]
    lines.insert(48, "{torn near tail")
    path = _write(tmp_path / "j.jsonl", lines)
    curve = tj.equity_curve(limit=5, path=path)
    assert curve["points"] == [45.0, 46.0, 47.0, 48.0, 49.0]
    assert curve["last"] == 49.0
    assert curve["count"] == 5
    assert curve["corrupt_skipped"] == 1


def test_inspect_quarantine_restore_round_trip(tmp_path):
    path = _write(tmp_path / "j.jsonl", [
        _rec("a", n=1), "{torn", _rec("a", n=2), b"\xff\xfe bad utf8"])
    report = tj.inspect_journal(path=path)
    assert report["valid"] == 2
    assert report["corrupt_count"] == 2
    assert [c["line"] for c in report["corrupt"]] == [2, 4]
    assert report["corrupt"][1]["reason"] == "invalid_utf8"

    out = tj.quarantine_corrupt(path=path)
    assert out["ok"] and out["changed"]
    assert out["quarantined"] == 2 and out["repaired"] == 0
    # Journal clean, owner data preserved byte-exact in the sidecar.
    assert [r["n"] for r in tj.read_events(limit=50, path=path)] == [2, 1]
    assert tj.inspect_journal(path=path)["corrupt_count"] == 0
    sidecar = out["quarantine_path"]
    entries = [json.loads(line) for line in
               open(sidecar, encoding="utf-8")]
    assert entries[0]["raw"] == "{torn"
    assert "raw_b64" in entries[1]

    restored = tj.restore_quarantine(sidecar, path=path)
    assert restored["ok"] and restored["restored"] == 2
    assert tj.inspect_journal(path=path)["corrupt_count"] == 2
    raw = path.read_bytes()
    assert b"{torn\n" in raw and b"\xff\xfe bad utf8\n" in raw


def test_quarantine_no_corrupt_is_noop(tmp_path):
    path = _write(tmp_path / "j.jsonl", [_rec("a", n=1)])
    out = tj.quarantine_corrupt(path=path)
    assert out["ok"] and out["changed"] is False
    assert out["quarantine_path"] is None


def test_repair_salvages_and_quarantines_rest(tmp_path):
    path = _write(tmp_path / "j.jsonl", [
        _rec("a", n=1),
        '{"event": "a", "n": 2},',                 # trailing comma
        'debris {"event": "a", "n": 3} more',       # embedded object
        "{'event': 'a', 'n': 4}",                   # python literal
        "utterly unrecoverable {{{",
    ])
    out = tj.repair_journal(path=path)
    assert out["ok"] and out["changed"]
    assert out["repaired"] == 3
    assert out["quarantined"] == 1
    assert [r["n"] for r in tj.read_events(limit=50, path=path)] == \
        [4, 3, 2, 1]
    entries = [json.loads(line) for line in
               open(out["quarantine_path"], encoding="utf-8")]
    assert {e["disposition"] for e in entries} == \
        {"repaired", "quarantined"}
    # Original raw lines preserved for every disposition.
    assert all("raw" in e for e in entries)
    # Restore skips repaired (already in journal), restores the rest.
    restored = tj.restore_quarantine(out["quarantine_path"], path=path)
    assert restored["restored"] == 1
    assert restored["skipped"] == 3


def test_latest_event_corrupt_aggregated(tmp_path, caplog):
    path = _write(tmp_path / "j.jsonl", [
        _rec("target", n=1), "{torn1", "{torn2"])
    with caplog.at_level(logging.WARNING, logger=tj.__name__):
        found = tj.latest_event("target", path=path)
    assert found["n"] == 1
    warnings = [r for r in caplog.records
                if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert "2 corrupt line(s)" in warnings[0].getMessage()


# ── 2. error intelligence + sync tick ────────────────────────────────

def _intel(monkeypatch):
    from nomorals.core.error_intelligence import ErrorIntelligence
    learned = []
    import nomorals.core.department_learning as dl
    monkeypatch.setattr(
        dl, "record_outcome",
        lambda dept, action, success, **kw: learned.append(
            (dept, action, success, kw)))
    return ErrorIntelligence(store_path=""), learned


def test_sync_peer_not_configured_is_known_config_state(monkeypatch):
    from nomorals.core.error_intelligence import (
        ErrorCategory, ErrorSeverity)
    intel, learned = _intel(monkeypatch)
    exc = RuntimeError(
        "tool __sync_tick__ failed: no sync peer configured — set "
        "NM_HUB_URL (device hub), or pass --peer-db <path> / "
        "--hub-url <url>")
    analysis = intel.analyze(exc, context={"operation": "sync_tick"})
    assert analysis.category is ErrorCategory.CONFIGURATION
    assert analysis.severity is ErrorSeverity.LOW
    assert analysis.config_missing is True
    assert analysis.remedy_env_var == "NM_HUB_URL"
    assert "NM_HUB_URL" in analysis.suggested_fix
    assert "NM_SYNC_MODE=off" in analysis.suggested_fix
    assert analysis.needs_escalation is False
    assert analysis.retryable is False
    assert analysis.error_code == "sync_peer_not_configured"
    assert analysis.to_dict()["config_missing"] is True
    # Learning: pending true label, once per fingerprint.
    assert learned and learned[0][1] == "error_config_missing"
    assert learned[0][2] is False
    assert learned[0][3].get("status") == "pending"
    intel.analyze(exc)
    assert len(learned) == 1


def test_config_missing_spike_never_bumps_severity(monkeypatch):
    from nomorals.core.error_intelligence import ErrorSeverity
    intel, _learned = _intel(monkeypatch)
    exc = RuntimeError("no sync peer configured — set NM_HUB_URL")
    for _ in range(8):
        analysis = intel.analyze(exc)
    assert analysis.severity is ErrorSeverity.LOW
    assert analysis.needs_escalation is False


def test_generic_config_missing_names_env_var(monkeypatch):
    intel, _learned = _intel(monkeypatch)
    analysis = intel.analyze(
        RuntimeError("widget relay not configured — set NM_WIDGET_URL"))
    assert analysis.config_missing is True
    assert analysis.remedy_env_var == "NM_WIDGET_URL"
    assert "NM_WIDGET_URL" in analysis.suggested_fix
    assert analysis.needs_escalation is False


def test_permission_denied_setting_env_stays_permission(monkeypatch):
    from nomorals.core.error_intelligence import ErrorCategory
    intel, _learned = _intel(monkeypatch)
    analysis = intel.analyze(RuntimeError(
        "permission denied while trying to set NM_WIDGET_URL"))
    assert analysis.category is ErrorCategory.PERMISSION
    assert analysis.config_missing is False


def test_unknown_error_still_escalates(monkeypatch):
    intel, _learned = _intel(monkeypatch)
    analysis = intel.analyze(RuntimeError("frobnicate exploded sideways"))
    assert analysis.config_missing is False
    assert analysis.needs_escalation is True


def _sync_ctx():
    from nomorals.storage.db import Database
    return SimpleNamespace(
        db=Database(":memory:"),
        settings=SimpleNamespace(
            hub=SimpleNamespace(url="", token="",
                                request_timeout=5.0),
            home_path=None),
        device_id="dev-a", extras={})


def test_sync_tick_not_configured_is_labelled_skip(monkeypatch):
    from nomorals.sync import surface
    learned = []
    import nomorals.sync.department as sync_dept
    monkeypatch.setattr(
        sync_dept, "record_outcome",
        lambda dept, action, success, **kw: learned.append(
            (dept, action, success, kw)))
    out = surface.run_sync_tick(_sync_ctx())
    assert out["ok"] is True
    assert out["skipped"] is True
    assert out["status"] == "not_configured"
    assert out["config_missing"] is True
    assert out["remedy_env_var"] == "NM_HUB_URL"
    assert "NM_HUB_URL" in out["remedy"]
    assert learned and learned[0][1] == "sync_tick"
    assert learned[0][3].get("status") == "pending"


def test_explicit_sync_not_configured_is_honest_failure():
    from nomorals.sync import surface
    session = surface.build_session(_sync_ctx())
    out = surface.run_sync(session, "both")
    assert out["ok"] is False
    assert out["status"] == "not_configured"
    assert "NM_HUB_URL" in out["error"]


def test_scheduler_tool_labelled_skip_is_silent_not_failure():
    from nomorals.agents.job_reports import noop_reason
    from nomorals.agents.scheduler import Scheduler, _DeclaredFailure
    value = {"ok": False, "skipped": True, "status": "not_configured",
             "error": "no sync peer configured — set NM_HUB_URL"}
    assert noop_reason("__sync_tick__", {**value, "ok": True}) == \
        "skipped — not_configured"

    def make_sched(result):
        ctx = SimpleNamespace(
            db=None, settings=SimpleNamespace(), extras={},
            tools=SimpleNamespace(
                call=lambda tool, capabilities=None, **kw:
                SimpleNamespace(ok=True, value=result, error=None)))
        return Scheduler.__new__(Scheduler), ctx

    sched, ctx = make_sched(value)
    sched.context = ctx
    sched.routine_authority = lambda *a, **kw: {}
    # grant_for_tool(tool, args) — capability grants are args-aware
    # now (scheduler.py); the double mirrors the real signature.
    sched.grant_for_tool = lambda tool, args=None: None
    sched._job_call_context = lambda job_context: None
    text, doc, silent = sched._run_tool_report(
        {"tool": "__sync_tick__", "args": {}})
    assert silent == "skipped — not_configured"
    assert "no sync peer" in text

    # A bare ok=False still declares failure exactly as before.
    sched2, ctx2 = make_sched({"ok": False, "error": "boom"})
    sched2.context = ctx2
    sched2.routine_authority = lambda *a, **kw: {}
    sched2.grant_for_tool = lambda tool, args=None: None
    sched2._job_call_context = lambda job_context: None
    with pytest.raises(_DeclaredFailure):
        sched2._run_tool_report({"tool": "x", "args": {}})


# ── 3. scheduler fencing ─────────────────────────────────────────────

def _scheduler_with_stealing_tool(result, *, outcome_ok=True):
    from nomorals.agents.scheduler import Scheduler
    from nomorals.storage.db import Database
    db = Database(":memory:")
    db.migrate()
    holder = {}

    def call(tool, capabilities=None, **kw):
        # Simulate the winner: claim stolen after the stale window,
        # winner outcome already standing on the job row.
        db.execute(
            "UPDATE schedule_jobs SET firing_claim = ?, "
            "last_result = ?, next_run = ?, retry_count = ? "
            "WHERE id = ?",
            (f"winnerclaim:{time.time():.3f}", "winner result",
             9999999999.0, 7, holder["job_id"]))
        if not outcome_ok:
            return SimpleNamespace(
                ok=False, value=None,
                error=SimpleNamespace(message="machinery boom"))
        return SimpleNamespace(ok=True, value=result, error=None)

    ctx = SimpleNamespace(
        db=db, settings=SimpleNamespace(), extras={},
        tools=SimpleNamespace(call=call))
    sched = Scheduler(ctx)
    return sched, db, holder


def test_stolen_claim_loser_fenced_info_winner_stands(caplog):
    sched, db, holder = _scheduler_with_stealing_tool("loser result")
    job = sched.add("fence-me", "every 1h", "tool",
                    {"tool": "x", "args": {}}, overlap_policy="skip")
    holder["job_id"] = job["id"]
    row = sched._find(job["id"])
    with caplog.at_level(logging.INFO, logger="nomorals.agents.scheduler"):
        out = sched._execute(row, trigger_source="tick")
    assert out["fenced_out"] is True
    assert out["ok"] is True  # loser payload outcome, honestly kept
    assert out["will_retry"] is False
    assert out["winner_claim"].startswith("winnerclaim:")
    assert out["claim"] and not out["claim"].startswith("winnerclaim")
    assert out["next_run"] == 9999999999.0
    current = sched._find(job["id"])
    assert current["last_result"] == "winner result"  # winner stands
    runs = sched.recent_runs(job["id"])
    assert runs and runs[0]["status"] == "fenced_out"
    assert runs[0]["ok"] in (1, True)
    assert "fenced out" in runs[0]["result"]
    fenced_logs = [r for r in caplog.records
                   if "fenced out" in r.getMessage()]
    assert fenced_logs
    assert all(r.levelno == logging.INFO for r in fenced_logs)
    assert "winnerclaim" in fenced_logs[-1].getMessage()


def test_stolen_claim_loser_failure_no_phantom_retry(caplog):
    # Machinery failure (not declared): retry policy would schedule
    # a retry — the phantom-retry shape fencing must not claim.
    sched, db, holder = _scheduler_with_stealing_tool(
        None, outcome_ok=False)
    job = sched.add("fence-fail", "every 1h", "tool",
                    {"tool": "x", "args": {}}, overlap_policy="skip",
                    max_retries=3, retry_delay=60)
    holder["job_id"] = job["id"]
    row = sched._find(job["id"])
    with caplog.at_level(logging.INFO, logger="nomorals.agents.scheduler"):
        out = sched._execute(row, trigger_source="tick")
    assert out["fenced_out"] is True
    assert out["ok"] is False
    # The fenced retry UPDATE never landed: no retry may be claimed.
    assert out["will_retry"] is False
    assert "retry NOT scheduled" in out["result"]
    current = sched._find(job["id"])
    assert current["last_result"] == "winner result"
    assert current["next_run"] == 9999999999.0
    assert int(current["retry_count"]) == 7  # winner's, untouched
    runs = sched.recent_runs(job["id"])
    assert runs[0]["status"] == "fenced_out"
    assert runs[0]["ok"] in (0, False)


def test_detached_stale_completion_fenced_no_clobber():
    from nomorals.agents.scheduler import Scheduler
    from nomorals.storage.db import Database
    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(
        db=db, settings=SimpleNamespace(), extras={},
        tools=SimpleNamespace(
            call=lambda tool, capabilities=None, **kw:
            SimpleNamespace(ok=True, value="ok", error=None)))
    sched = Scheduler(ctx)
    job = sched.add("detached-fence", "every 1h", "tool",
                    {"tool": "x", "args": {}}, overlap_policy="skip",
                    max_retries=3, detached=True)
    row = sched._find(job["id"])
    started = time.time() - 100
    # A newer dispatch owns the row (last_run moved past our stamp).
    db.execute(
        "UPDATE schedule_jobs SET last_run = ?, last_result = ?, "
        "next_run = ? WHERE id = ?",
        (started + 50, "newer dispatch result", 9999999999.0,
         job["id"]))
    sched._active_inc(job["id"])
    sched._reserve_detached_slot()
    attempt = sched._begin_attempt(job["id"], started,
                                   row.get("next_run"), 0, "tick")
    sched._finish_detached(
        row, started, {"error": RuntimeError("stale boom")}, "tick",
        attempt=attempt, consume=True)
    current = sched._find(job["id"])
    assert current["last_result"] == "newer dispatch result"
    assert current["next_run"] == 9999999999.0  # retry did not clobber
    runs = sched.recent_runs(job["id"])
    assert runs[0]["status"] == "fenced_out"
    assert "retry NOT scheduled" in runs[0]["result"]
