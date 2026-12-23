"""Dead-things revival — jobs / scheduled work / env knobs / brain self-use.

One test per revived item (D1-D6, D8, B1, B2), success path plus the
failure path where one exists.  Fakes stand in for Gmail, the
registry and the schedulers; the real canonical scheduler and the
real tool registry are used where the claim is about them.
Wave 16: registrars are canonical-only; the async fake remains only
as a refusal double.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest import mock

import pytest

# ── shared fakes ───────────────────────────────────────────────────────────


class FakeAsyncScheduler:
    """Legacy-shaped scheduler double: registrars must refuse it."""

    def __init__(self):
        self.actions: dict = {}
        self.jobs: list = []
        self.db = None

    async def list_cron_jobs(self):
        return list(self.jobs)

    def register_action(self, name, fn):
        self.actions[name] = fn

    async def schedule_cron(self, task_id, cron, action, parameters=None):
        self.jobs.append(SimpleNamespace(task_id=task_id, cron=cron,
                                         action=action))
        return True


class FakeDurableScheduler:
    """Minimal durable scheduler (nomorals/agents/scheduler.py shape)."""

    def __init__(self):
        self.jobs: list[dict] = []

    def list_jobs(self):
        return list(self.jobs)

    def add(self, name, spec, kind, payload, **kwargs):
        job = {"id": f"job-{len(self.jobs)}", "name": name, "spec": spec,
               "kind": kind, "payload": payload, "kwargs": kwargs}
        self.jobs.append(job)
        return job

    def remove(self, job_id):
        before = len(self.jobs)
        self.jobs = [j for j in self.jobs if j["id"] != job_id]
        return len(self.jobs) < before


def _msg(mid, *, subject, sender, snippet, thread="t1"):
    return {
        "id": mid, "threadId": thread, "snippet": snippet,
        "labelIds": ["INBOX", "UNREAD"],
        "payload": {"headers": [
            {"name": "Subject", "value": subject},
            {"name": "From", "value": sender},
            {"name": "Date", "value": "Mon, 06 Oct 2026 10:00:00 +0000"},
        ]},
    }


class FakeGmail:
    def __init__(self, messages):
        self._messages = {m["id"]: m for m in messages}
        self.sent: list[dict] = []

    def list_messages(self, *, query="", max_results=50, **kw):
        msgs = list(self._messages.values())
        if "is:unread" in query:
            msgs = [m for m in msgs if "UNREAD" in m.get("labelIds", [])]
        return {"messages": [{"id": m["id"], "threadId": m["threadId"]}
                            for m in msgs[:max_results]]}

    def get_message(self, message_id, *, format="metadata"):  # noqa: A002
        return self._messages[message_id]

    def get_thread(self, thread_id):
        return {"messages": [m for m in self._messages.values()
                             if m.get("threadId") == thread_id]}

    def send_message(self, to, subject, body, **kw):
        if not kw.get("confirmed"):
            raise PermissionError("not confirmed")
        self.sent.append({"to": to, "subject": subject, "body": body})
        return {"id": "sent1", "threadId": "t_sent"}


def _email_ctx(queue_path):
    settings = SimpleNamespace(
        resolve=lambda rel: queue_path if "email_triage" in rel
        else __import__("pathlib").Path(rel))
    return SimpleNamespace(db=None, settings=settings, persona=None)


# ── D1: daily email triage ─────────────────────────────────────────────────


def test_d1_daily_job_end_to_end_fake_gmail(tmp_path, monkeypatch):
    import nomorals.agents.email_triage as et

    gmail = FakeGmail([
        _msg("m1", subject="URGENT: payment failed",
             sender="Bank <alerts@bank.example>",
             snippet="payment failed, action required", thread="t1"),
        _msg("m2", subject="Contract review",
             sender="Adaeze Okafor <ada@example.com>",
             snippet="Could you please review the attached contract?",
             thread="t2"),
        _msg("m3", subject="Weekly newsletter",
             sender="news@newsletter.example",
             snippet="this week in tech", thread="t3"),
    ])
    monkeypatch.setattr(et, "_get_gmail", lambda context: gmail)
    queue_path = tmp_path / "email_triage.json"
    ctx = _email_ctx(queue_path)
    sched = FakeDurableScheduler()
    assert asyncio.run(et.ensure_email_triage_job(sched, ctx)) is True
    assert [j["name"] for j in sched.jobs] == [et.EMAIL_TRIAGE_JOB]
    assert sched.jobs[0]["payload"]["tool"] == "__email_triage_tick__"
    # Idempotent: a second registration is a no-op.
    assert asyncio.run(et.ensure_email_triage_job(sched, ctx)) is True
    assert len(sched.jobs) == 1
    # Legacy-shaped scheduler: honest refusal, no duplicate job.
    assert asyncio.run(et.ensure_email_triage_job(
        FakeAsyncScheduler(), ctx)) is False

    et.run_daily_triage(ctx, gmail=gmail)
    result = et.run_daily_triage(ctx, gmail=gmail)
    # triage() saw 3 unread (1 urgent, 1 action, 1 fyi); the first run
    # queued drafts for the 2 needs-reply threads, the direct re-run
    # dedupes to zero new drafts — and nothing was ever sent.
    assert result["ok"] is True and result["unread"] == 3
    assert result["drafts_made"] == 0  # both threads already drafted
    assert result["drafts_queued"] == 2
    assert gmail.sent == []
    from nomorals.agents.email_triage import DraftQueue

    pending = DraftQueue(path=queue_path).pending()
    assert len(pending) == 2
    assert {d.thread_id for d in pending} == {"t1", "t2"}


def test_d1_daily_run_without_gmail_is_a_clean_noop(tmp_path, monkeypatch):
    import nomorals.agents.email_triage as et

    monkeypatch.setattr(et, "_get_gmail", lambda context: None)
    result = et.run_daily_triage(_email_ctx(tmp_path / "q.json"))
    assert result == {"ok": False, "gmail_connected": False, "unread": 0,
                      "drafts_queued": 0, "drafts_made": 0}


def test_d1_registers_on_the_real_canonical_scheduler(tmp_path, monkeypatch):
    """The registrar works against the real canonical scheduler class,
    not just a fake: the job row persists with the tick tool payload."""
    import nomorals.agents.email_triage as et
    from nomorals.agents.scheduler import Scheduler
    from nomorals.storage.db import Database

    monkeypatch.setattr(et, "_get_gmail", lambda context: FakeGmail([]))
    db = Database(":memory:")
    try:
        db.migrate()
        ctx = SimpleNamespace(
            db=db, settings=SimpleNamespace(), extras={},
            tools=SimpleNamespace(call=lambda *a, **k: None))
        sched = Scheduler(ctx)
        assert asyncio.run(et.ensure_email_triage_job(
            sched, _email_ctx(tmp_path / "q.json"))) is True
        jobs = [j for j in sched.list_jobs()
                if j["name"] == et.EMAIL_TRIAGE_JOB]
        assert len(jobs) == 1
        assert et.EMAIL_DAILY_CRON in str(jobs[0])
        row = db.query(
            "SELECT payload FROM schedule_jobs WHERE name = ?",
            (et.EMAIL_TRIAGE_JOB,))[0]
        assert json.loads(row["payload"])["tool"] == \
            "__email_triage_tick__"
    finally:
        db.close()


def test_d1_ensure_returns_false_when_listing_fails():
    import nomorals.agents.email_triage as et

    class _Broken:
        def list_jobs(self):
            return []

        def add(self, *a, **k):
            raise RuntimeError("db down")

    assert asyncio.run(et.ensure_email_triage_job(
        _Broken(), SimpleNamespace())) is False


# ── D2: 15-minute finance alerts ───────────────────────────────────────────


def test_d2_alerts_delegate_to_finance_jobs_on_durable_scheduler():
    from nomorals.finance import alerts as alerts_mod

    sched = FakeDurableScheduler()
    ctx = SimpleNamespace()
    assert asyncio.run(alerts_mod.ensure_alerts_job(sched, ctx)) is True
    names = {j["name"] for j in sched.list_jobs()}
    assert names == {"finance alerts", "finance digest"}
    job = [j for j in sched.list_jobs() if j["name"] == "finance alerts"][0]
    assert job["spec"] == "every 15m"
    assert job["payload"] == {"tool": "finance_alert",
                              "args": {"action": "check", "deliver": True}}
    # Idempotent: no duplicate rows on a second call.
    assert asyncio.run(alerts_mod.ensure_alerts_job(sched, ctx)) is True
    assert len(sched.list_jobs()) == 2


def test_d2_evaluation_notifies_once(tmp_path, monkeypatch):
    """The 15-minute evaluation itself: a crossed price alert fires
    once through the Notifier and a one-shot alert disables."""
    from nomorals.finance import alerts as alerts_mod

    store = alerts_mod.AlertStore(tmp_path / "alerts.json")
    alerts_mod.add_alert("price_above", "BTC", 90000, store=store)
    published: list[tuple] = []

    class _Notifier:
        def __init__(self, context):
            pass

        def publish(self, kind, title, body):
            published.append((kind, title, body))
            return {"delivered": True}

    monkeypatch.setattr("nomorals.agents.notifier.Notifier", _Notifier)
    monkeypatch.setattr(alerts_mod, "AlertStore", lambda *a, **k: store)
    monkeypatch.setattr(alerts_mod, "_default_price_fn",
                        lambda symbol, market: {"price": 95000.0,
                                                "change_pct_24h": 1.0})
    # Legacy-shaped scheduler refused; canonical registration is
    # proven by the delegate test above.  The evaluation the tick
    # tool runs is exercised directly here.
    ctx = SimpleNamespace()
    assert asyncio.run(alerts_mod.ensure_alerts_job(
        FakeAsyncScheduler(), ctx)) is False
    alerts_mod.evaluate_alerts(
        store=store,
        notify=lambda title, body: published.append(
            ("price_alert", title, body)))
    assert len(published) == 1
    assert published[0][0] == "price_alert"
    assert "BTC" in published[0][1]
    assert store.list()[0].enabled is False  # one-shot: fired, disabled
    alerts_mod.evaluate_alerts(
        store=store,
        notify=lambda title, body: published.append(
            ("price_alert", title, body)))
    assert len(published) == 1  # no double delivery on the next tick


# ── D3: finance digest registrar delegates ─────────────────────────────────


def test_d3_digest_registrar_delegates_and_refuses_async(tmp_path):
    from nomorals.finance import digest as digest_mod
    from nomorals.finance import jobs as jobs_mod

    ctx = SimpleNamespace(settings=SimpleNamespace(home_path=str(tmp_path)))

    class _RefusingAsync:
        async def list_cron_jobs(self):
            return []

        def register_action(self, action, fn):
            raise AssertionError("must not register a duplicate job")

        async def schedule_cron(self, *a, **k):
            raise AssertionError("must not schedule a duplicate job")

    # Async surface: honest refusal, no second path.
    assert asyncio.run(digest_mod.ensure_finance_digest_job(
        _RefusingAsync(), ctx)) is False
    # Durable surface: delegation schedules the one live job.
    sched = FakeDurableScheduler()
    assert asyncio.run(digest_mod.ensure_finance_digest_job(
        sched, ctx)) is True
    job = [j for j in sched.list_jobs()
           if j["name"] == jobs_mod.FINANCE_DIGEST_JOB][0]
    assert job["payload"] == {"tool": "finance_digest", "args": {}}
    assert asyncio.run(digest_mod.ensure_finance_digest_job(
        sched, ctx)) is True
    assert len(sched.list_jobs()) == 2  # alerts + digest, no duplicates


# ── D4: weekly red-team ────────────────────────────────────────────────────


def test_d4_weekly_job_registers_and_runs(monkeypatch):
    from nomorals.agents import redteam as R

    monkeypatch.setattr("nomorals.core.profiles.get_profile_kind",
                        lambda: "workstation")
    sched = FakeDurableScheduler()
    assert asyncio.run(R.ensure_redteam_weekly_job(sched)) is True
    assert [j["name"] for j in sched.jobs] == [R.REDTEAM_JOB]
    assert sched.jobs[0]["payload"]["tool"] == "__redteam_tick__"
    assert asyncio.run(R.ensure_redteam_weekly_job(sched)) is True
    assert len(sched.jobs) == 1
    assert asyncio.run(R.ensure_redteam_weekly_job(
        FakeAsyncScheduler())) is False

    ran: list = []

    class _FakeTeam:
        def __init__(self, failure_kb=None):
            pass

        def run_suite(self):
            ran.append(True)
            return SimpleNamespace(
                summary=lambda: "redteam: 0 failed / 1 passed / 0 inconclusive (0.1s)",
                to_dict=lambda: {"findings": []})

    monkeypatch.setattr(R, "RedTeam", _FakeTeam)
    out = R.run_weekly_redteam(db=None)
    assert out["ok"] is True and out["ran"] is True
    assert out["report"] == {"findings": []}


def test_d4_non_workstation_never_runs(monkeypatch):
    from nomorals.agents import redteam as R

    monkeypatch.setattr("nomorals.core.profiles.get_profile_kind",
                        lambda: "termux")
    assert asyncio.run(R.ensure_redteam_weekly_job(
        FakeAsyncScheduler())) is False
    out = R.run_weekly_redteam(db=None)
    assert out["ran"] is False and out["reason"] == "not workstation"


def test_d4_profile_probe_crash_skips_run(monkeypatch):
    from nomorals.agents import redteam as R

    def _boom():
        raise RuntimeError("profile probe down")

    monkeypatch.setattr("nomorals.core.profiles.get_profile_kind", _boom)
    out = R.run_weekly_redteam(db=None)
    assert out["ran"] is False and out["reason"] == "profile check failed"


# ── D5: memory maintenance ─────────────────────────────────────────────────


def _memory_manager():
    from nomorals.memory import MemoryManager
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    ctx = SimpleNamespace(db=db, settings=None, router=None)
    mgr = MemoryManager(ctx, vector_backend="legacy")
    return db, mgr


def test_d5_maintain_action_runs_real_repair():
    from nomorals.memory import persona as persona_mod

    db, mgr = _memory_manager()
    try:
        from nomorals.tools.registry import ToolRegistry

        ctx = SimpleNamespace(db=db, settings=None, memory=mgr)
        reg = ToolRegistry(ctx)
        persona_mod.register(reg)
        memory_fn = reg._tools["memory"].fn
        out = memory_fn(action="maintain")
        assert out["ok"] is True
        assert "fts" in out  # auto_repair: FTS rebuild + embedding repair
        out2 = memory_fn(action="schedule")
        assert out2["maintenance"]["runs"] >= 1
        assert out2["maintenance"]["job"] == "memory-maintenance"
        assert memory_fn(action="nope")["error"].startswith("unknown action")
    finally:
        db.close()


def test_d5_maintenance_job_registers_from_live_scheduler_instance():
    from nomorals.memory import cadence as cadence_mod

    db, mgr = _memory_manager()
    try:
        ctx = SimpleNamespace(db=db, settings=None, memory=mgr)
        sched = FakeDurableScheduler()
        out = cadence_mod.ensure_maintenance_job(ctx, scheduler=sched)
        assert out["scheduled"] is True
        assert out["spec"] == "every 86400s"
        assert sched.jobs[0]["payload"] == {
            "tool": "memory", "args": {"action": "maintain"}}
        again = cadence_mod.ensure_maintenance_job(ctx, scheduler=sched)
        assert again["already_scheduled"] is True
        assert len(sched.jobs) == 1
        # Stale interval is replaced, not duplicated.
        sched.jobs[0]["spec"] = "every 60s"
        out = cadence_mod.ensure_maintenance_job(ctx, scheduler=sched)
        assert out["scheduled"] is True and len(sched.jobs) == 1
        assert sched.jobs[0]["spec"] == "every 86400s"
        # No scheduler at all: honest not-scheduled, never a raise.
        out = cadence_mod.ensure_maintenance_job(ctx)
        assert out["scheduled"] is False
        assert "no scheduler factory" in out["reason"]
    finally:
        db.close()


def test_d5_maybe_run_maintenance_due_then_not_due():
    from nomorals.memory import cadence as cadence_mod

    db, mgr = _memory_manager()
    try:
        first = cadence_mod.maybe_run_maintenance(mgr)
        assert first["ran"] is True and first["ok"] is True
        second = cadence_mod.maybe_run_maintenance(mgr)
        assert second["ran"] is False
        assert cadence_mod.maintenance_status(mgr)["runs"] == 1
    finally:
        db.close()


# ── D6: WAL registrar retired ──────────────────────────────────────────────


def test_d6_wal_registrar_is_gone():
    import nomorals.storage.db as db_mod

    assert not hasattr(db_mod, "ensure_wal_checkpoint_job")
    with pytest.raises(ImportError):
        from nomorals.storage.db import ensure_wal_checkpoint_job  # noqa: F401


def test_d6_wal_removal_companion_still_works():
    from nomorals.storage.db import (
        WAL_CHECKPOINT_JOB,
        remove_wal_checkpoint_job,
    )

    sched = FakeDurableScheduler()
    sched.add(WAL_CHECKPOINT_JOB, "every 1h", "tool",
              {"tool": "__wal_checkpoint__", "args": {}})
    assert remove_wal_checkpoint_job(sched) is True
    assert sched.list_jobs() == []
    assert remove_wal_checkpoint_job(sched) is False
    assert remove_wal_checkpoint_job(None) is False


# ── D8: dead env knobs ─────────────────────────────────────────────────────


def test_d8_dead_social_and_partner_knobs_are_unknown():
    from nomorals.core.config import (
        PartnerSettings,
        SocialSettings,
        env_var_path,
        load_settings,
    )

    for var in ("NM_SOCIAL_X_API_KEY", "NM_SOCIAL_REDDIT_CLIENT_ID",
                "NM_SOCIAL_TELEGRAM_TOKEN", "NM_SOCIAL_DISCORD_WEBHOOK",
                "NM_MASTODON_TOKEN", "NM_PARTNER_MEMORY_ENABLED"):
        assert env_var_path(var) is None, var
    assert not hasattr(SocialSettings(), "x_api_key")
    assert not hasattr(SocialSettings(), "telegram_token")
    assert not hasattr(PartnerSettings(), "memory_enabled")
    settings = load_settings(
        env={"NM_SOCIAL_X_API_KEY": "x", "NM_PARTNER_MEMORY_ENABLED": "0"},
        use_env_file=False)
    assert not hasattr(settings.social, "x_api_key")
    assert not hasattr(settings.partner, "memory_enabled")


def test_d8_adaptive_budget_knobs_stay_live():
    """Cleared, not dead: AdaptiveBudgetConfig.from_settings reads
    every settings.adaptive_budget field, so the env knobs stay."""
    from nomorals.core.config import env_var_path, load_settings
    from nomorals.llm.adaptive_budget import AdaptiveBudgetConfig

    assert env_var_path("NM_ADAPTIVE_BUDGET_TOKENS") == (
        "adaptive_budget.daily_token_budget")
    settings = load_settings(
        env={"NM_ADAPTIVE_BUDGET_TOKENS": "12345",
             "NM_ADAPTIVE_BUDGET_DOWNGRADE_AT": "0.6"},
        use_env_file=False)
    assert settings.adaptive_budget.daily_token_budget == 12345
    cfg = AdaptiveBudgetConfig.from_settings(settings)
    assert cfg.daily_token_budget == 12345
    assert cfg.downgrade_threshold == 0.6


# ── B1: brain-initiated lookup ─────────────────────────────────────────────


class _FakeOsintRegistry:
    """Tool registry double recording calls + the grant each arrived with."""

    def __init__(self):
        self.calls: list[tuple] = []

    def call(self, name, *, actor="", capabilities=None, **kwargs):
        self.calls.append((name, actor, capabilities, kwargs))
        if name == "osint_people":
            seeds = json.loads(kwargs["seeds"])
            return SimpleNamespace(ok=True, value={
                "nodes": [{"id": "handle:alice", "kind": "handle",
                           "value": "alice"}],
                "edges": [],
                "sections": {"handles": {"alice": ["github", "reddit"]}},
                "ascii": "relationship map (1 nodes, 0 links)"})
        if name == "phone_investigate":
            return SimpleNamespace(ok=True, value={
                "ok": True, "target": kwargs["phone"], "e164": "+2348000000000",
                "country": "Nigeria", "carrier": None})
        return SimpleNamespace(ok=False, value=None,
                               error=SimpleNamespace(message="unknown tool"))


def _lookup_ctx():
    from nomorals.agents.lookup_watch import LookupWatchStore

    tools = _FakeOsintRegistry()
    ctx = SimpleNamespace(db=None, tools=tools)
    return ctx, tools, LookupWatchStore(None)


def test_b1_default_off_dossiers_nobody():
    from nomorals.agents import lookup_watch as lw

    ctx, tools, store = _lookup_ctx()
    member = {"user_id": "u1", "username": "alice",
              "phone": "+2348000000000"}
    out = lw.handle_new_member(ctx, "tg:-1001", member, store=store)
    assert out["ran"] is False and out["reason"] == "group not opted in"
    assert tools.calls == []


def test_b1_optin_dossier_runs_osint_with_minimal_grant():
    from nomorals.agents import lookup_watch as lw
    from nomorals.core.policy import Capability, CapabilitySet

    ctx, tools, store = _lookup_ctx()
    assert lw.set_opt_in(ctx, "tg:-1001", True, store=store) is True
    delivered: list[str] = []
    member = {"user_id": "u1", "username": "alice", "name": "Alice",
              "phone": "+2348000000000"}
    out = lw.handle_new_member(ctx, "tg:-1001", member, store=store,
                               deliver=delivered.append)
    assert out["ran"] is True and out["delivered"] is True
    assert "alice" in out["text"] and "Nigeria" in out["text"]
    assert delivered == [out["text"]]
    names = [c[0] for c in tools.calls]
    assert names == ["osint_people", "phone_investigate"]
    for _name, actor, grant, _kw in tools.calls:
        assert actor == "lookup-watch"
        assert grant == CapabilitySet.of(Capability.NET_OUT)
    seeds = json.loads(tools.calls[0][3]["seeds"])
    assert seeds["handles"] == ["alice"]
    assert seeds["phones"] == ["+2348000000000"]
    # Second join: already dossiered, no re-run.
    out2 = lw.handle_new_member(ctx, "tg:-1001", member, store=store)
    assert out2["ran"] is False and out2["reason"] == "already dossiered"
    assert len(tools.calls) == 2
    # force=True re-runs.
    out3 = lw.handle_new_member(ctx, "tg:-1001", member, store=store,
                                force=True)
    assert out3["ran"] is True
    # Opt-out stops it again.
    lw.set_opt_in(ctx, "tg:-1001", False, store=store)
    out4 = lw.handle_new_member(ctx, "tg:-1001",
                                {"user_id": "u2", "username": "bob"},
                                store=store)
    assert out4["ran"] is False


def test_b1_no_identifiers_is_a_clean_skip():
    from nomorals.agents import lookup_watch as lw

    ctx, tools, store = _lookup_ctx()
    lw.set_opt_in(ctx, "tg:-1001", True, store=store)
    out = lw.handle_new_member(ctx, "tg:-1001", {"user_id": "u9"},
                               store=store)
    assert out["ran"] is False and out["reason"] == "no identifiers"
    assert tools.calls == []


def test_b1_optin_persists_in_the_db():
    from nomorals.agents.lookup_watch import LookupWatchStore
    from nomorals.storage.db import Database

    db = Database(":memory:")
    try:
        db.migrate()
        first = LookupWatchStore(db)
        assert first.set_opt_in("tg:-1001", True) is True
        second = LookupWatchStore(db)
        assert second.is_opted_in("tg:-1001") is True
        assert second.is_opted_in("tg:-1002") is False
    finally:
        db.close()


# ── B2: browser tool, actually drivable ────────────────────────────────────


def _browser_registry():
    """Real ToolRegistry with a stub browser tool + the autonomy ticks."""
    from nomorals.core.policy import Capability
    from nomorals.tools import autonomy as autonomy_tools
    from nomorals.tools.registry import ToolRegistry

    ctx = SimpleNamespace(db=None, settings=None, tools=None)
    reg = ToolRegistry(ctx)
    ctx.tools = reg
    seen: list[tuple] = []

    @reg.register(
        "browser",
        description="stub browser (test double for the real tool)",
        capability=Capability.NET_BROWSER,
        result_protocol="dict_ok",
    )
    def _browser_stub(action: str, url: str = "", engine: str = "",
                      session: str = "", timeout: int = 0,
                      max_chars: int = 6000, **_: object) -> dict:
        seen.append((action, url, engine, session))
        if action == "open":
            return {"ok": True, "url": url}
        if action == "wait":
            return {"ok": True}
        if action == "text":
            return {"ok": True, "text": "hello rendered page"}
        if action == "close":
            return {"ok": True}
        return {"ok": False, "error": f"unknown action {action}"}

    autonomy_tools.register(reg)
    return reg, seen


def test_b2_bare_browser_call_is_refused_and_granted_call_runs():
    """The B2 defect, proved on the real registry: a grant-less
    browser call is denied under the deny-closed default, while the
    minimal NET_BROWSER grant lets the same call through."""
    from nomorals.core.policy import Capability, CapabilitySet

    reg, seen = _browser_registry()
    denied = reg.call("browser", actor="system", action="open",
                      url="https://example.com", engine="rendered",
                      session="research")
    assert denied.ok is False
    assert "browser" in str(
        getattr(denied.error, "message", denied.error)).lower() \
        or "capabilit" in str(
            getattr(denied.error, "message", denied.error)).lower()
    granted = reg.call("browser", actor="system",
                       capabilities=CapabilitySet.of(Capability.NET_BROWSER),
                       action="open", url="https://example.com",
                       engine="rendered", session="research")
    assert granted.ok is True
    assert ("open", "https://example.com", "rendered", "research") in seen


def test_b2_browser_fetch_tick_tool_drives_browser_with_grant():
    """The smallest real wiring: __browser_fetch__ is registered with
    the minimal grant and drives open/wait/text/close end to end."""
    from nomorals.core.policy import Capability, CapabilitySet

    reg, seen = _browser_registry()
    assert "__browser_fetch__" in reg._tools
    assert reg._tools["__browser_fetch__"].capability == Capability.NET_BROWSER
    out = reg.call("__browser_fetch__", actor="system",
                   capabilities=CapabilitySet.of(Capability.NET_BROWSER),
                   url="https://example.com", max_chars=6000)
    assert out.ok is True
    assert out.value["ok"] is True
    assert out.value["text"] == "hello rendered page"
    assert [s[0] for s in seen] == ["open", "wait", "text", "close"]
    # Failure path: no url — the tool declares failure, which the
    # dict_ok protocol surfaces as an Err outcome (not a silent {}).
    bad = reg.call("__browser_fetch__", actor="system",
                   capabilities=CapabilitySet.of(Capability.NET_BROWSER),
                   url="")
    assert bad.ok is False
    assert "url required" in str(
        getattr(bad.error, "message", bad.error))


def test_b2_pipeline_fallback_passes_the_grant():
    """The research pipeline's fallback reaches for the browser
    WITH the minimal NET_BROWSER grant (dead-things revival B2 —
    grant-less calls were refused by the deny-closed registry, so
    the fallback never opened a page)."""
    from nomorals.core.policy import Capability
    from nomorals.research.pipeline import _browser_fetch_fallback

    class _Recording:
        def __init__(self):
            self.calls: list[tuple] = []

        def call(self, name, *, actor="", capabilities=None, **kwargs):
            self.calls.append((name, capabilities, kwargs))
            if kwargs.get("action") == "text":
                return SimpleNamespace(
                    ok=True, value={"text": "rendered words"})
            return SimpleNamespace(ok=True, value={"ok": True})

    rec = _Recording()
    assert _browser_fetch_fallback(
        rec, "https://example.com", 100) == "rendered words"
    assert [c[0] for c in rec.calls] == [
        "browser", "browser", "browser", "browser"]
    assert all(c[1] is not None
               and c[1].grants(Capability.NET_BROWSER)
               for c in rec.calls)
