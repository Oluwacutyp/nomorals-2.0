"""Gapfix R2-28 — the health drift monitor runs on a schedule.

Failing-first: DriftMonitor itself is proven (tests/test_drift.py); what
never existed is the trigger — a durable daily tick that builds the monitor
over the timeline store and surfaces an "act" report, plus a morning
briefing provider for the "watch" half. Every test here fails until the
wiring lands.
"""

import time
from types import SimpleNamespace

import pytest

from nomorals.health import DriftMonitor, HealthTimeline
from tests.frozen_clock import MIDDAY_TS

# Clock reads in this file are frozen to MIDDAY_TS (tests.frozen_clock),
# except the three grandfathered reads (see the comments at the reads):
# every frozen seed is only ever compared as a window relative to the
# same frozen `now` — run_health_drift_tick_once takes `now` explicitly
# and passes it into monitor.check(now=...), which windows the last 3
# days against it (drift.py:367-368), so a frozen seed behaves exactly
# as a real-clock seed does. The never-raises test's instant is never
# read (HealthTimeline construction booms first).

DAY = 86400


# ── fixtures ─────────────────────────────────────────────────────────


@pytest.fixture()
def tl(tmp_path):
    t = HealthTimeline(db_path=str(tmp_path / "health.db"))
    yield t
    t.close()


@pytest.fixture()
def mon(tl, tmp_path):
    m = DriftMonitor(tl, db_path=str(tmp_path / "drift.db"))
    yield m
    m.close()


def _log_3days(tl, now, sleeps, moods):
    """One sleep + one mood per day for the last 3 days (oldest first)."""
    for i, (h, mood) in enumerate(zip(sleeps, moods, strict=True)):
        ts = now - (2 - i) * DAY - 3600
        tl.log("sleep", f"slept {h} hours", ts=ts)
        tl.log("mood", "day note", severity=mood, ts=ts + 3600)


class _Sched:
    """Minimal stand-in for agents.scheduler.Scheduler (digest pattern)."""

    def __init__(self):
        self.jobs = []

    def list_jobs(self):
        return list(self.jobs)

    def add(self, name, spec, kind, payload, routine=False):
        job = {"name": name, "spec": spec, "kind": kind,
               "payload": payload, "routine": routine}
        self.jobs.append(job)
        return job

    def remove(self, job_id):
        self.jobs = [j for j in self.jobs if j.get("id") != job_id]


class _Notifier:
    """Records publish() calls; never delivers."""

    def __init__(self):
        self.published = []

    def publish(self, kind, title="", body="", **kw):
        self.published.append({"kind": kind, "title": title, "body": body})
        return {"ok": True}


# ── job registration ─────────────────────────────────────────────────


def test_ensure_registers_durable_routine_tool_job():
    from nomorals.health.drift import (
        DRIFT_JOB,
        DRIFT_TOOL,
        ensure_health_drift_job,
    )

    sched = _Sched()
    job = ensure_health_drift_job(sched)
    assert job["name"] == DRIFT_JOB
    assert job["spec"] == "daily 07:00"
    assert job["kind"] == "tool"
    assert job["payload"] == {"tool": DRIFT_TOOL, "args": {}}
    assert job["routine"] is True
    assert len(sched.jobs) == 1


def test_ensure_is_idempotent():
    from nomorals.health.drift import ensure_health_drift_job

    sched = _Sched()
    first = ensure_health_drift_job(sched)
    second = ensure_health_drift_job(sched)
    # ensure_job returns a status dict, not the stored job (slice 59
    # contract, pinned in nomorals/scheduler/ensure.py): the first
    # call reports "created", the second "unchanged" — so whole-dict
    # equality across calls can never hold, on the fake or on the
    # canonical Scheduler (same id, same next_run, status differs).
    # Idempotency is the job fields + the status pair, not dict
    # equality: one stored job, same job, second call a no-op.
    assert first["status"] == "created"
    assert first["already_scheduled"] is False
    assert second["status"] == "unchanged"
    assert second["already_scheduled"] is True
    for key in ("name", "spec", "kind", "payload", "routine"):
        assert second[key] == first[key]
    assert len(sched.jobs) == 1


def test_ensure_replaces_stale_spec():
    from nomorals.health.drift import DRIFT_JOB, ensure_health_drift_job

    sched = _Sched()
    sched.jobs.append({"id": "old", "name": DRIFT_JOB, "spec": "every 6h"})
    job = ensure_health_drift_job(sched)
    assert job["spec"] == "daily 07:00"
    assert len(sched.jobs) == 1
    assert sched.jobs[0].get("id") != "old"


def test_ensure_none_scheduler_returns_none():
    from nomorals.health.drift import ensure_health_drift_job

    assert ensure_health_drift_job(None) is None


def test_ensure_broken_scheduler_returns_none():
    from nomorals.health.drift import ensure_health_drift_job

    class _Boom:
        def list_jobs(self):
            raise RuntimeError("scheduler down")

    assert ensure_health_drift_job(_Boom()) is None


# ── the tick ───────────────────────────────────────────────────────


def test_tick_stable_timeline_stays_silent(tl, mon):
    from nomorals.health.drift import run_health_drift_tick_once

    now = MIDDAY_TS
    _log_3days(tl, now, [7.5, 8.0, 7.0], [4, 4, 5])
    notifier = _Notifier()
    out = run_health_drift_tick_once(
        timeline=tl, monitor=mon, notifier=notifier, now=now)
    assert out["ok"] is True
    assert out["drift"] is False
    assert notifier.published == []


def test_tick_act_report_pings_once_then_caps(tl, mon):
    from nomorals.health.drift import run_health_drift_tick_once

    now = MIDDAY_TS
    _log_3days(tl, now, [4.5, 4.5, 4.5], [4, 4, 4])
    notifier = _Notifier()
    out = run_health_drift_tick_once(
        timeline=tl, monitor=mon, notifier=notifier, now=now)
    assert out["ok"] is True
    assert out["drift"] is True
    assert out["severity"] == "act"
    assert out["notified"] is True
    assert len(notifier.published) == 1
    assert notifier.published[0]["kind"] == "health-drift"
    assert "4.5h" in notifier.published[0]["body"]
    # Second tick the same day: the 1/day cap holds — nothing re-sent.
    out2 = run_health_drift_tick_once(
        timeline=tl, monitor=mon, notifier=notifier, now=now)
    assert out2["notified"] is False
    assert len(notifier.published) == 1


def test_tick_watch_report_never_pings(tl, mon):
    from nomorals.health.drift import run_health_drift_tick_once

    now = MIDDAY_TS
    _log_3days(tl, now, [6.0, 5.8, 5.6], [4, 4, 4])
    notifier = _Notifier()
    out = run_health_drift_tick_once(
        timeline=tl, monitor=mon, notifier=notifier, now=now)
    assert out["ok"] is True
    assert out["drift"] is True
    assert out["severity"] == "watch"
    assert out["notified"] is False
    assert notifier.published == []
    # ... but the report still reaches the caller (the briefing's half).
    assert "sleep" in out["message"].lower()
    assert out["plan"], "a watch report still carries suggestions"


def test_tick_without_notifier_returns_payload(tl, mon):
    from nomorals.health.drift import run_health_drift_tick_once

    now = MIDDAY_TS
    _log_3days(tl, now, [4.5, 4.5, 4.5], [4, 4, 4])
    out = run_health_drift_tick_once(timeline=tl, monitor=mon, now=now)
    assert out["ok"] is True
    assert out["drift"] is True
    assert out["severity"] == "act"
    assert out["notified"] is False
    assert "4.5h" in out["message"]


def test_tick_records_report_row(tl, mon, tmp_path):
    from nomorals.health.drift import run_health_drift_tick_once

    now = MIDDAY_TS
    _log_3days(tl, now, [4.5, 4.5, 4.5], [4, 4, 4])
    out = run_health_drift_tick_once(
        timeline=tl, monitor=mon, notifier=_Notifier(), now=now)
    assert out["drift"] is True
    rows = mon._db.query("SELECT day, severity, kinds FROM drift_reports")
    assert len(rows) == 1
    assert rows[0]["severity"] == "act"
    assert "sleep_debt" in rows[0]["kinds"]


def test_tick_illness_watch_rides_in_payload(tl, mon):
    from nomorals.health.drift import run_health_drift_tick_once

    now = MIDDAY_TS
    _log_3days(tl, now, [7.5, 8.0, 7.0], [4, 4, 5])
    out = run_health_drift_tick_once(
        timeline=tl, monitor=mon, notifier=_Notifier(), now=now)
    assert out["ok"] is True
    assert "illness_watch" in out
    assert out["illness_watch"]["active"] is False


# ── briefing provider ──────────────────────────────────────────────


def test_provider_stable_timeline_returns_none(tl, mon):
    from nomorals.health.drift import DriftBriefingProvider

    # Grandfathered (H41): stays on the real clock —
    # DriftBriefingProvider ignores its `since` arg and calls
    # monitor.check() with no now (drift.py:933), so check()
    # windows the last 3 days against time.time()
    # (drift.py:367-368). A frozen MIDDAY seed sits ~35 days
    # stale and falls outside the window, so check() returns
    # None for "not enough data" and this test would pass
    # vacuously instead of proving a stable timeline produces
    # no section. Threading a now seam through the provider
    # would be a production API change in a hygiene lane for a
    # non-regression (H21 precedent).
    now = time.time()
    _log_3days(tl, now, [7.5, 8.0, 7.0], [4, 4, 5])
    provider = DriftBriefingProvider(timeline=tl, monitor=mon)
    assert provider.collect(SimpleNamespace(), now) is None


def test_provider_drift_returns_section_with_suggestions(tl, mon):
    from nomorals.health.drift import DriftBriefingProvider

    # Grandfathered (H41): stays on the real clock — same
    # shape as the stable-provider test above: the provider
    # calls monitor.check() with no now (drift.py:933), so a
    # frozen MIDDAY seed falls outside the 3-day window and
    # check() returns None for "not enough data" — collect()
    # would return None and the section assertion would fail
    # outright (proven: frozen seeds + real-now check() ->
    # None, while check(now=MIDDAY_TS) -> ('act',
    # ['sleep_debt'])).
    now = time.time()
    _log_3days(tl, now, [4.5, 4.5, 4.5], [4, 4, 4])
    provider = DriftBriefingProvider(timeline=tl, monitor=mon)
    section = provider.collect(SimpleNamespace(), now)
    assert section is not None
    assert section.name == "health-drift"
    text = "\n".join(section.lines)
    assert "4.5h" in text
    assert "wind-down" in text or "bedtime" in text


def test_provider_never_raises(monkeypatch):
    from nomorals.health import timeline as timeline_module
    from nomorals.health.drift import DriftBriefingProvider

    def _boom(*a, **k):
        raise RuntimeError("timeline down")

    monkeypatch.setattr(timeline_module, "HealthTimeline", _boom)
    provider = DriftBriefingProvider()
    assert provider.collect(SimpleNamespace(), MIDDAY_TS) is None


# ── scheduler tool ─────────────────────────────────────────────────


def _registry(ctx):
    captured = {}

    class _Registry:
        def __init__(self):
            self.context = ctx

        def register(self, name, fn=None, **kw):
            if fn is None:
                def _deco(f):
                    captured[name] = f
                    return f
                return _deco
            captured[name] = fn
            return fn

    return _Registry(), captured


def test_tool_registered_and_runs_one_tick(monkeypatch, tl, mon):
    from nomorals.health import drift as drift_module
    from nomorals.health import timeline as timeline_module
    from nomorals.tools import autonomy as autonomy_tools

    monkeypatch.setattr(timeline_module, "HealthTimeline", lambda *a, **k: tl)
    monkeypatch.setattr(
        drift_module, "DriftMonitor", lambda *a, **k: mon)
    reg, captured = _registry(SimpleNamespace(workspace=None))
    autonomy_tools.register(reg)
    assert "__health_drift_tick__" in captured
    # Grandfathered (H41): stays on the real clock — the
    # __health_drift_tick__ tool calls
    # run_health_drift_tick_once with no now
    # (tools/autonomy.py:1071-1072), so the tick windows the
    # last 3 days against time.time(). A frozen MIDDAY seed
    # sits ~35 days stale and falls outside the window, so
    # check() returns None and the tick reports drift False
    # for "no data" instead of for the stable timeline it is
    # meant to prove.
    now = time.time()
    _log_3days(tl, now, [7.5, 8.0, 7.0], [4, 4, 5])
    out = captured["__health_drift_tick__"]()
    assert out.get("ok") is True
    assert out["drift"] is False


def test_tool_never_raises(monkeypatch):
    from nomorals.health import timeline as timeline_module
    from nomorals.tools import autonomy as autonomy_tools

    def _boom(*a, **k):
        raise RuntimeError("drift down")

    monkeypatch.setattr(timeline_module, "HealthTimeline", _boom)
    reg, captured = _registry(SimpleNamespace(workspace=None))
    autonomy_tools.register(reg)
    out = captured["__health_drift_tick__"]()
    assert out.get("ok") is False
    assert "error" in out
