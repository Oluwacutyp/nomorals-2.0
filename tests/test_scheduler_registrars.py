"""Registrar-churn / dead-registrar / reminder-wiring regressions.

Covers the follow-up audit: canonical ensure_job upsert (no boot
churn, user state + history preserved, cadence reconciliation),
formerly-dead registrars on the canonical engine, inbox + NL
reminders as canonical message jobs, disabled-scheduler surfacing,
disable-via-config removal, spaced-name add, tool_grant_mode
config/env, and routine-authority update keys.
"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from nomorals.agents.scheduler import Scheduler
from nomorals.scheduler.ensure import (
    canonical_spec,
    ensure_job,
    specs_equivalent,
)
from nomorals.storage.db import Database


def _sched(tmp_path=None, settings=None, **kw):
    db = Database(str(tmp_path / "s.db") if tmp_path else ":memory:")
    db.migrate()
    ctx = SimpleNamespace(
        db=db, settings=settings or SimpleNamespace(), extras={},
        tools=SimpleNamespace(
            call=lambda tool, capabilities=None, **a: SimpleNamespace(
                ok=True, value="ok", error=None)))
    kw.setdefault("min_interval_s", 0)
    kw.setdefault("retry_delay_floor_s", 0)
    sched = Scheduler(ctx, **kw)
    sched.notifier.publish = lambda *a, **k: {"delivered": True}
    return sched, db, ctx


def _by_name(sched, name):
    return [j for j in sched.list_jobs() if j["name"] == name]


def _payload(db, job_id):
    rows = db.query("SELECT payload FROM schedule_jobs WHERE id=?",
                    (job_id,))
    return rows[0]["payload"] if rows else ""


# ── canonical spec equivalence ──────────────────────────────────────

@pytest.mark.parametrize("a,b", [
    ("every 5m", "every 300s"),
    ("daily 09:00", "09:00"),
    ("0 3 * * *", "cron 0 3 * * *"),
    ("every 1h", "every 60m"),
])
def test_specs_equivalent(a, b):
    assert specs_equivalent(a, b), (a, b, canonical_spec(a), canonical_spec(b))


def test_specs_equivalent_stored_detail():
    assert specs_equivalent("every 5m", "300", kind_b="every")
    assert specs_equivalent("daily 09:00", "09:00", kind_b="daily")
    assert specs_equivalent("0 3 * * *", "0 3 * * *", kind_b="cron")


def test_specs_not_equivalent():
    assert not specs_equivalent("every 5m", "every 10m")
    assert not specs_equivalent("daily 09:00", "daily 10:00")


# ── ensure_job idempotence / preservation ───────────────────────────

def test_ensure_second_boot_same_id_disable_and_edits_survive():
    sched, db, _ = _sched()
    job = sched.ensure_job("x job", "every 5m", "tool",
                           {"tool": "t", "args": {}}, routine=True)
    assert job["status"] == "created"
    sched.set_enabled(job["id"], enabled=False)
    sched.update_job(job["id"], routine=False, overlap_policy="queue",
                     blackout_dates="2026-12-25")
    before = _by_name(sched, "x job")[0]
    again = sched.ensure_job("x job", "every 300s", "tool",
                             {"tool": "t", "args": {}}, routine=True,
                             overlap_policy="skip")
    assert again["status"] == "unchanged"
    assert again["id"] == job["id"]
    after = _by_name(sched, "x job")
    assert len(after) == 1
    row = after[0]
    assert row["enabled"] in (0, False)
    assert row["routine"] in (0, False)
    assert row["overlap_policy"] == "queue"
    assert "2026-12-25" in str(row.get("blackout_dates"))
    assert row["next_run"] == before["next_run"]


def test_ensure_spec_change_updates_in_place_history_preserved():
    sched, db, _ = _sched()
    job = sched.ensure_job("y job", "every 5m", "message",
                           {"text": "hi"})
    sched.run_now(job["id"])
    runs_before = db.query(
        "SELECT * FROM schedule_runs WHERE job_id=?", (job["id"],))
    assert runs_before
    sched.set_enabled(job["id"], enabled=False)
    upd = sched.ensure_job("y job", "every 10m", "message",
                           {"text": "hello"})
    assert upd["status"] == "updated"
    assert upd["id"] == job["id"]
    assert "spec" in upd["changed"] and "payload" in upd["changed"]
    assert len(_by_name(sched, "y job")) == 1
    runs_after = db.query(
        "SELECT * FROM schedule_runs WHERE job_id=?", (job["id"],))
    assert len(runs_after) == len(runs_before)
    assert _by_name(sched, "y job")[0]["enabled"] in (0, False)


def test_ensure_owned_fields_overwrite_user_preserved():
    sched, _, _ = _sched()
    job = sched.ensure_job("z job", "every 5m", "tool",
                           {"tool": "t", "args": {}},
                           overlap_policy="concurrent")
    sched.update_job(job["id"], overlap_policy="queue")
    upd = sched.ensure_job("z job", "every 5m", "tool",
                           {"tool": "t", "args": {}},
                           overlap_policy="skip",
                           owned_fields={"overlap_policy"})
    assert upd["status"] == "updated"
    assert _by_name(sched, "z job")[0]["overlap_policy"] == "skip"


def test_duck_ensure_job_on_fake_scheduler():
    class Fake:
        def __init__(self):
            self.jobs = []
            self.n = 0

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, **kw):
            self.n += 1
            job = {"id": str(self.n), "name": name, "spec": spec,
                   "kind": kind, "payload": payload, **kw}
            self.jobs.append(job)
            return job

        def remove(self, ref):
            self.jobs = [j for j in self.jobs if j["id"] != ref]

    fake = Fake()
    a = ensure_job(fake, "a job", "every 5m", "tool", {"tool": "t"})
    b = ensure_job(fake, "a job", "every 300s", "tool", {"tool": "t"})
    assert b["status"] == "unchanged" and b["id"] == a["id"]
    assert len(fake.jobs) == 1
    c = ensure_job(fake, "a job", "0 * * * *", "tool", {"tool": "t"})
    assert len(fake.jobs) == 1
    assert fake.jobs[0]["spec"] == "0 * * * *"
    assert c["id"] != a["id"]  # no update_job on fake: remove+add


def test_ensure_job_contract_is_equality_not_identity():
    """Slice 59: ``ensure_job`` promises a status dict, not the stored
    object.  The canonical scheduler builds a fresh dict literal on
    every return path (created/unchanged/updated) and the duck path
    returns a copy on create, so ``first is second`` can never hold —
    and no production caller relies on it (callers read
    ``job.get("status")`` / ``job.get("id")`` only).  Idempotence is
    same id + ``created`` -> ``unchanged`` + one stored job, on both
    paths.  Deliberately no ``assertIs`` anywhere in this file."""
    # Canonical path: real Scheduler over a temp DB.
    sched, _, _ = _sched()
    first = sched.ensure_job("contract job", "every 5m", "tool",
                             {"tool": "t", "args": {}}, routine=True)
    second = sched.ensure_job("contract job", "every 300s", "tool",
                              {"tool": "t", "args": {}}, routine=True)
    assert first["status"] == "created"
    assert second["status"] == "unchanged"
    assert second["id"] == first["id"]
    assert second["name"] == first["name"]
    assert len(_by_name(sched, "contract job")) == 1

    # Duck path: fake scheduler, same contract.
    class Fake:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, **kw):
            job = {"id": f"j{len(self.jobs)}", "name": name,
                   "spec": spec, "kind": kind, "payload": payload,
                   **kw}
            self.jobs.append(job)
            return job

        def remove(self, ref):
            self.jobs = [j for j in self.jobs if j["id"] != ref]

    fake = Fake()
    a = ensure_job(fake, "duck contract", "every 5m", "tool",
                   {"tool": "t"}, routine=True)
    b = ensure_job(fake, "duck contract", "every 300s", "tool",
                   {"tool": "t"}, routine=True)
    assert a["status"] == "created"
    assert b["status"] == "unchanged"
    assert b["id"] == a["id"]
    assert b["name"] == a["name"]
    assert len(fake.jobs) == 1


def test_duck_ensure_job_unchanged_returns_copy_not_stored_row():
    """Slice 66: the duck-path unchanged branch used to return the
    scheduler's stored row itself, stamping ``status`` /
    ``already_scheduled`` into storage and letting any caller mutate
    the row through the returned dict.  The create branch always
    returned ``dict(job)``; the unchanged branch must do the same:
    the stored row keeps no status keys, mutating the return leaves
    the row alone, and the return still carries the right status."""
    class Fake:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, **kw):
            job = {"id": f"j{len(self.jobs)}", "name": name,
                   "spec": spec, "kind": kind, "payload": payload,
                   **kw}
            self.jobs.append(job)
            return job

        def remove(self, ref):
            self.jobs = [j for j in self.jobs if j["id"] != ref]

    fake = Fake()
    a = ensure_job(fake, "duck copy", "every 5m", "tool",
                   {"tool": "t"}, routine=True)
    assert a["status"] == "created"
    assert "status" not in fake.jobs[0]
    assert "already_scheduled" not in fake.jobs[0]
    a["probe"] = True
    assert "probe" not in fake.jobs[0]

    b = ensure_job(fake, "duck copy", "every 300s", "tool",
                   {"tool": "t"}, routine=True)
    assert b["status"] == "unchanged"
    assert b["already_scheduled"] is True
    assert b["id"] == a["id"] and b["name"] == a["name"]
    assert b is not fake.jobs[0]
    assert "status" not in fake.jobs[0]
    assert "already_scheduled" not in fake.jobs[0]
    b["probe"] = True
    assert "probe" not in fake.jobs[0]
    # The stored row is exactly what add() stored, plus nothing.
    assert set(fake.jobs[0]) == {"id", "name", "spec", "kind",
                                 "payload", "routine"}


def test_duck_ensure_job_remove_failure_still_adds_new():
    """Broken delete path on a duck scheduler: stale row stays, the
    reconciled spec still lands (pre-ensure_job registrar behaviour)."""
    class Fake:
        def __init__(self):
            self.jobs = [{"id": "stale", "name": "a job",
                          "spec": "every 60s", "kind": "tool",
                          "payload": {"tool": "t"}}]

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, **kw):
            job = {"id": "new", "name": name, "spec": spec,
                   "kind": kind, "payload": payload, **kw}
            self.jobs.append(job)
            return job

        def remove(self, ref):
            raise RuntimeError("delete down")

    fake = Fake()
    out = ensure_job(fake, "a job", "every 5m", "tool", {"tool": "t"})
    assert out["status"] == "updated" and out["id"] == "new"
    assert out["remove_failed"] is True
    assert [j["id"] for j in fake.jobs] == ["stale", "new"]


# ── churn registrar regression: two simulated boots ─────────────────

def test_two_boots_no_churn_representative_registrars():
    from nomorals.agents.news_jobs import ensure_news_jobs
    from nomorals.finance.jobs import ensure_finance_jobs
    from nomorals.social.jobs import ensure_weekly_content_jobs

    sched, db, _ = _sched()
    for fn in (ensure_news_jobs, ensure_finance_jobs,
               ensure_weekly_content_jobs):
        fn(sched)
    first = {j["name"]: j["id"] for j in sched.list_jobs()}
    assert first
    # owner edits between boots
    victim = sched.list_jobs()[0]
    sched.set_enabled(victim["id"], enabled=False)
    for fn in (ensure_news_jobs, ensure_finance_jobs,
               ensure_weekly_content_jobs):
        fn(sched)
    second = {j["name"]: j["id"] for j in sched.list_jobs()}
    assert second == first
    row = [j for j in sched.list_jobs() if j["id"] == victim["id"]][0]
    assert row["enabled"] in (0, False)


# ── dead registrars now register on canonical engine ────────────────

DEAD = [
    ("nomorals.community.events", "community event reminders",
     "__community_event_reminders_tick__"),
    ("nomorals.legal.portfolio", "contracts portfolio",
     "__portfolio_check_tick__"),
    ("nomorals.legal.regulatory", "regulatory watch",
     "__regulatory_check_tick__"),
    ("nomorals.marketing.guardrails", "marketing guardrails daily",
     "__marketing_guardrails_tick__"),
    # Slice 43: the names above are the marketing/jobs.py
    # consolidation ("the single boot call"): guardrails' own
    # module constants still say "guardrails daily" /
    # "__guardrails_tick__" (used by nothing — slice 43 also
    # removed the scheduling.py __guardrails_tick__ copy, which
    # ran run_guardrails_once, a handler no job ever fired), but
    # ensure_schedule delegates to jobs.ensure_guardrails_job,
    # which registers the "marketing ..." job and tick. The entry
    # must name what ensure_schedule actually registers.
    ("nomorals.travel.watchers", "price watch",
     "__price_watch_tick__"),
    ("nomorals.triggers.saved_search", "saved search",
     "__saved_search_tick__"),
]


@pytest.mark.parametrize("mod_name,job_name,tool", DEAD)
def test_dead_registrars_register_canonical(mod_name, job_name, tool):
    import importlib

    mod = importlib.import_module(mod_name)
    sched, db, _ = _sched()
    assert mod.ensure_schedule(sched) is True
    rows = _by_name(sched, job_name)
    assert len(rows) == 1
    assert tool in _payload(db, rows[0]["id"])
    # second boot: no churn
    assert mod.ensure_schedule(sched) is True
    assert _by_name(sched, job_name)[0]["id"] == rows[0]["id"]


def test_tick_tools_registered():
    from nomorals.tools import autonomy
    from nomorals.tools.scheduling import register

    registered = {}

    class Registry:
        context = SimpleNamespace(extras={})

        def register(self, name, fn=None, **kw):
            registered[name] = kw

            def deco(fn):
                registered[name]["fn"] = fn
                return fn
            if fn is not None:
                registered[name]["fn"] = fn
                return fn
            return deco

    register(Registry())
    for _, _, tool in DEAD:
        if tool == "__price_watch_tick__":
            # Slice 42: the price-watch tick does NOT live in
            # scheduling — it lives in tools/autonomy.py beside
            # __flight_track_tick__ (the tick the travel watchers'
            # ensure_schedule names). Registering it here too was
            # a duplicate: autonomy registers first, so this copy
            # was dropped with a warning on every boot.
            continue
        if tool == "__marketing_guardrails_tick__":
            # Slice 43: same shape as the price-watch tick — the
            # guardrails tick does NOT live in scheduling, it lives
            # in marketing/tools.py beside the marketing organ (the
            # tick the marketing jobs' ensure_schedule names).
            # scheduling's own __guardrails_tick__ copy ran
            # run_guardrails_once, which no job ever fired, and
            # was removed as the orphan duplicate.
            continue
        assert tool in registered
    assert "__evergreen_tick__" in registered
    assert "__price_watch_tick__" not in registered
    assert "__guardrails_tick__" not in registered
    assert "__marketing_guardrails_tick__" not in registered

    autonomy_registered = {}

    class AutonomyRegistry(Registry):
        def register(self, name, fn=None, **kw):
            autonomy_registered[name] = kw

            def deco(fn):
                autonomy_registered[name]["fn"] = fn
                return fn
            if fn is not None:
                autonomy_registered[name]["fn"] = fn
                return fn
            return deco

    autonomy.register(AutonomyRegistry())
    assert "__price_watch_tick__" in autonomy_registered
    assert autonomy_registered["__price_watch_tick__"]["fn"] is not None

    from nomorals.marketing import tools as marketing_tools

    marketing_registered = {}

    class MarketingRegistry(Registry):
        def register(self, name, fn=None, **kw):
            marketing_registered[name] = kw

            def deco(fn):
                marketing_registered[name]["fn"] = fn
                return fn
            if fn is not None:
                marketing_registered[name]["fn"] = fn
                return fn
            return deco

    marketing_tools.register(MarketingRegistry())
    assert "__marketing_guardrails_tick__" in marketing_registered
    assert marketing_registered["__marketing_guardrails_tick__"][
        "fn"] is not None


def test_install_twins_delegate_canonical():
    from nomorals.agents.shorts_publisher import (
        install_shorts_publisher_job,
    )
    from nomorals.finance.alerts import ensure_alerts_job
    from nomorals.finance.digest import ensure_finance_digest_job
    from nomorals.social.content_pipeline import install_weekly_content_job
    from nomorals.social.voice import EvergreenQueue, install_evergreen_job

    sched, _, ctx = _sched()
    install_weekly_content_job(sched, "tech")
    install_shorts_publisher_job(sched)
    import asyncio

    assert asyncio.run(ensure_alerts_job(sched, ctx)) is True
    assert asyncio.run(ensure_finance_digest_job(sched, ctx)) is True
    install_evergreen_job(sched, EvergreenQueue(), lambda c, cat: None)
    names = {j["name"] for j in sched.list_jobs()}
    assert "evergreen repost" in names
    assert len(names) >= 3
    first = {j["name"]: j["id"] for j in sched.list_jobs()}
    install_evergreen_job(sched, EvergreenQueue(), lambda c, cat: None)
    assert {j["name"]: j["id"] for j in sched.list_jobs()} == first


def test_pulse_wrappers_delegate():
    from nomorals.agents import morning_pulse
    from nomorals.agents.afternoon_pulse import ensure_afternoon_pulse_job
    from nomorals.agents.evening_pulse import ensure_evening_pulse_job

    assert morning_pulse.ensure_slot_job is not None
    import inspect
    assert "ensure_slot_job" in inspect.getsource(ensure_afternoon_pulse_job)
    assert "ensure_slot_job" in inspect.getsource(ensure_evening_pulse_job)


# ── inbox @remind → canonical message job ───────────────────────────

def test_inbox_remind_creates_canonical_job(tmp_path):
    from nomorals.workspace.inbox import Inbox

    sched, db, ctx = _sched(tmp_path)
    inbox = Inbox(tmp_path, db=db, scheduler=sched, context=ctx)
    staging = tmp_path / "staging"
    staging.mkdir(exist_ok=True)
    src = staging / "todo.md"
    src.write_text("@remind friday 9am\ncall the accountant",
                   encoding="utf-8")
    item = inbox.intake(src)
    inbox.sweep()
    assert inbox.get_item(item.id).status == "done"
    reminders = [j for j in sched.list_jobs()
                 if j["name"].startswith("reminder:")]
    assert len(reminders) == 1
    assert "todo.md" in _payload(db, reminders[0]["id"])


# ── CoreMind NL reminder ────────────────────────────────────────────

def test_nl_remind_creates_job_and_confirms(tmp_path):
    from nomorals.agents.coremind import CoreMind, understand

    sched, db, ctx = _sched(tmp_path)
    ctx.extras["scheduler"] = sched
    ctx.settings = SimpleNamespace(
        resolve=lambda p: str(tmp_path / p))
    intents = understand("remind me in 5 minutes to call mum")
    assert intents and intents[0].kind == "schedule"
    assert intents[0].meta["delay_seconds"] == 300
    mind = CoreMind(ctx)
    reply = mind._dispatch(intents[0], "chat1", None)
    assert reply and "reminder set" in reply
    reminders = [j for j in sched.list_jobs()
                 if j["name"].startswith("reminder:")]
    assert len(reminders) == 1
    assert "call mum" in _payload(db, reminders[0]["id"])
    assert abs(reminders[0]["next_run"] - (time.time() + 300)) < 120


def test_nl_remind_no_delay_does_not_fake(tmp_path):
    from nomorals.agents.coremind import CoreMind, understand

    sched, db, ctx = _sched(tmp_path)
    ctx.extras["scheduler"] = sched
    ctx.settings = SimpleNamespace(resolve=lambda p: str(tmp_path / p))
    mind = CoreMind(ctx)
    for text in ("remind me when the build finishes",):
        intents = understand(text)
        for intent in intents:
            if intent.kind == "schedule":
                assert mind._dispatch_schedule(
                    intent, "j", "chat1", None) is None
    assert not [j for j in sched.list_jobs()
                if j["name"].startswith("reminder:")]


# ── disabled scheduler surfacing ────────────────────────────────────

def test_disabled_scheduler_health_and_note(monkeypatch):
    monkeypatch.setenv("NM_SCHEDULER_ENABLED", "0")
    sched, _, _ = _sched()
    assert sched.enabled is False
    assert sched.start() is False
    h = sched.health()
    assert h["ok"] is False
    assert h["loop_state"] == "disabled"
    assert any("disabled" in r.lower() for r in h["reasons"])
    assert "DISABLED" in sched.disabled_note()


def test_unstarted_scheduler_heartbeat_distinction():
    sched, db, _ = _sched()
    note = sched.disabled_note()
    assert "not running" in note
    hb = sched.daemon_heartbeat()
    assert hb["alive"] is False and hb["last_tick_at"] is None
    # a live daemon heartbeat silences the note
    sched._persist_heartbeat(time.time())
    assert sched.daemon_heartbeat()["alive"] is True
    assert sched.disabled_note() == ""
    h = sched.health()
    assert h["daemon_heartbeat"]["alive"] is True


def test_chat_add_reply_notes_disabled(monkeypatch):
    monkeypatch.setenv("NM_SCHEDULER_ENABLED", "0")
    from nomorals.agents.partner.runtime_schedule import (
        RuntimeScheduleMixin,
    )

    sched, _, ctx = _sched()

    class Host(RuntimeScheduleMixin):
        pass

    host = Host()
    host._scheduler = sched
    host.context = ctx
    reply = host._control_schedule(
        'add "my job" every 5m message hello there')
    text = reply if isinstance(reply, str) else reply.text
    assert "DISABLED" in text
    assert _by_name(sched, "my job")


# ── disable-via-config removes persisted job ────────────────────────

def test_cadence_disable_removes_job():
    from nomorals.memory.cadence import ensure_consolidation_job

    sched, _, ctx = _sched()
    ctx.memory = SimpleNamespace(context=SimpleNamespace(
        settings=SimpleNamespace(memory=SimpleNamespace(
            consolidation_interval_seconds=3600))))
    out = ensure_consolidation_job(
        ctx, scheduler_factory=lambda c: sched)
    assert _by_name(sched, "memory-consolidation")
    ctx.memory.context.settings.memory.consolidation_interval_seconds = 0
    out = ensure_consolidation_job(
        ctx, scheduler_factory=lambda c: sched)
    assert out["scheduled"] is False
    assert not _by_name(sched, "memory-consolidation")


# ── spaced-name add (chat + CLI grammar) ────────────────────────────

def test_parse_add_name_forms():
    from nomorals.agents.scheduler_surfaces import parse_add_name

    assert parse_add_name(["goodnight", "22:00"]) == (
        "goodnight", ["22:00"])
    assert parse_add_name(['"my', 'job"', "every", "5m"]) == (
        "my job", ["every", "5m"])
    assert parse_add_name(["'my job'", "22:00"]) == ("my job", ["22:00"])
    assert parse_add_name(['name="my', 'job"', "every"]) == (
        "my job", ["every"])
    assert parse_add_name(["name=backup", "every"]) == (
        "backup", ["every"])


def test_cli_add_spaced_name(tmp_path, capsys):
    from nomorals.cmdline.commands.schedule import _schedule_add

    sched, db, ctx = _sched(tmp_path)
    ctx.scheduler_facade = SimpleNamespace(agent_scheduler=sched)
    # facade.add_agent_job is used by CLI; wire a real facade
    from nomorals.agents.scheduler import parse_schedule_spec
    from nomorals.scheduler.facade import SchedulerFacade

    ctx.scheduler_facade = SchedulerFacade(
        agent_scheduler=sched, spec_parser=parse_schedule_spec,
        backend="agent")
    rc = _schedule_add(ctx, ["my job", "every", "5m", "message", "hi"])
    assert rc == 0
    assert _by_name(sched, "my job")
    assert "my job" in capsys.readouterr().out


# ── tool_grant_mode config/env + routine authority update ───────────

def test_tool_grant_mode_env_and_config(monkeypatch):
    monkeypatch.setenv("NM_SCHEDULER_TOOL_GRANT_MODE", "all")
    sched, _, _ = _sched(settings=SimpleNamespace(
        scheduler=SimpleNamespace(tool_grant_mode="minimal")))
    assert sched.tool_grant_mode == "all"  # env wins
    monkeypatch.delenv("NM_SCHEDULER_TOOL_GRANT_MODE")
    sched2, _, _ = _sched(settings=SimpleNamespace(
        scheduler=SimpleNamespace(tool_grant_mode="all")))
    assert sched2.tool_grant_mode == "all"  # config
    sched3, _, _ = _sched()
    assert sched3.tool_grant_mode == "minimal"  # default preserved
    monkeypatch.setenv("NM_SCHEDULER_TOOL_GRANT_MODE", "bogus")
    sched4, _, _ = _sched()
    assert sched4.tool_grant_mode == "minimal"  # invalid falls back


def test_routine_authority_update_via_engine_and_surfaces():
    from nomorals.agents.scheduler_surfaces import parse_update_args

    sched, db, _ = _sched()
    sched.ensure_job("auth job", "every 1h", "tool",
                           {"tool": "t", "args": {}}, routine=True)
    fields = parse_update_args([
        "auth", "job", "routine_mode=scoped",
        "path_scope=/tmp/a,/tmp/b", "routine_ttl=3600",
        "routine_max_uses=5"])
    # parse shape: (ref, fields) or dict — normalize
    if isinstance(fields, tuple):
        ref, fields = fields
    else:
        ref = fields.pop("ref", "auth job")
    sched.update_job(ref, **fields)
    row = _by_name(sched, "auth job")[0]
    assert row["routine_mode"] == "scoped"
    payload = _payload(db, row["id"])
    assert "scoped" in payload
    assert "/tmp/a" in payload
    assert "3600" in payload


def test_mining_routine_env_documented_in_runtime():
    import inspect

    from nomorals.agents.partner import runtime

    src = inspect.getsource(runtime)
    assert "NM_MINING_ROUTINE" in src
    assert '"mining session"' in src
