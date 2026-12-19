"""Census #14: marketing standalone — registrars, caps, honesty, tool.

Probes:
* ensure_marketing_jobs on a fake durable scheduler (add/list_jobs/
  remove): registers 3 jobs, second call churn-free, stale spec
  replaced exactly once; legacy schedule_cron shape still works.
* tick handlers run: AEO skips without brand, guardrails evaluate
  recorded metrics and report not-executed, send drain refuses with
  no backend and leaves the queue untouched.
* caps env behaviour: attempts unlimited by default / finite when
  set, batch 0 = all, rate 0 = unlimited, failure ledger cap,
  cooldown env, metric-history retention.
* status honesty + brain-tool dispatch with no backends configured.
"""

from __future__ import annotations

import os

import pytest

from nomorals.marketing import failures as failures_mod
from nomorals.marketing.aeo import ensure_weekly
from nomorals.marketing.guardrails import (
    GuardrailStore, Rule, ensure_schedule, evaluate, parse_rule,
    record_metrics,
)
from nomorals.marketing.jobs import (
    AEO_JOB, GUARDRAILS_JOB, SEND_DRAIN_JOB, ensure_marketing_jobs,
    run_aeo_tick_once, run_guardrails_tick_once, run_send_drain_tick_once,
)
from nomorals.marketing.send import SendEngine, backend_status
from nomorals.marketing.standalone import format_status, marketing_status
from nomorals.marketing.tools import marketing_action, register

BACKEND_ENV = (
    "DEVON_SMTP_HOST", "DEVON_SMTP_USER", "DEVON_SMTP_PASSWORD",
    "DEVON_SMTP_FROM", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
    "DEVON_SES_FROM", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
    "TWILIO_FROM", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY", "PERPLEXITY_API_KEY", "NM_MARKETING_AEO_BRAND",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith("NM_MARKETING_"):
            monkeypatch.delenv(name, raising=False)
    for name in BACKEND_ENV:
        monkeypatch.delenv(name, raising=False)
    yield


class FakeDurableScheduler:
    """agents/scheduler shape: add/list_jobs/remove, dict jobs."""

    def __init__(self):
        self.jobs = []
        self.adds = 0
        self.removes = 0
        self._next = 1

    def list_jobs(self):
        return [dict(j) for j in self.jobs]

    def add(self, name, spec, payload_kind, payload, *, routine=None):
        self.adds += 1
        job = {"id": self._next, "name": name, "spec": spec,
               "payload_kind": payload_kind, "payload": payload,
               "routine": routine}
        self._next += 1
        self.jobs.append(job)
        return dict(job)

    def remove(self, ref):
        self.removes += 1
        self.jobs = [j for j in self.jobs if j["id"] != ref]
        return True


def _engine(tmp_path, name="send.db"):
    return SendEngine(db_path=str(tmp_path / name))


# ── registrar ─────────────────────────────────────────────────────────

def test_ensure_marketing_jobs_registers_all_three():
    sched = FakeDurableScheduler()
    out = ensure_marketing_jobs(sched)
    assert [o["name"] for o in out] == [AEO_JOB, GUARDRAILS_JOB,
                                        SEND_DRAIN_JOB]
    assert all(o["ok"] and o["scheduled"] for o in out)
    by_name = {j["name"]: j for j in sched.jobs}
    assert by_name[AEO_JOB]["spec"] == "cron 0 9 * * MON"
    assert by_name[AEO_JOB]["payload"] == {
        "tool": "__marketing_aeo_tick__", "args": {}}
    assert by_name[GUARDRAILS_JOB]["spec"] == "cron 0 6 * * *"
    assert by_name[SEND_DRAIN_JOB]["spec"] == "every 15m"


def test_ensure_marketing_jobs_churn_free_and_replaces_stale(monkeypatch):
    sched = FakeDurableScheduler()
    ensure_marketing_jobs(sched)
    adds = sched.adds
    out = ensure_marketing_jobs(sched)  # identical -> untouched
    assert sched.adds == adds and sched.removes == 0
    assert all(o["already_scheduled"] for o in out)
    monkeypatch.setenv("NM_MARKETING_AEO_SPEC", "cron 0 10 * * MON")
    out = ensure_marketing_jobs(sched)  # stale spec -> replace once
    assert sched.removes == 1 and sched.adds == adds + 1
    assert out[0]["replaced"] is True
    assert [j for j in sched.jobs if j["name"] == AEO_JOB][0]["spec"] \
        == "cron 0 10 * * MON"
    ensure_marketing_jobs(sched)  # settled again
    assert sched.removes == 1


def test_ensure_weekly_and_schedule_on_durable_scheduler():
    sched = FakeDurableScheduler()
    assert ensure_weekly(sched) is True
    assert ensure_schedule(sched) is True
    assert {j["name"] for j in sched.jobs} == {AEO_JOB, GUARDRAILS_JOB}
    assert ensure_weekly(None) is False
    assert ensure_schedule(object()) is False


def test_legacy_schedule_cron_shape_still_works():
    calls = []

    class Legacy:
        def list_jobs(self):
            return []

        async def schedule_cron(self, **kw):
            calls.append(kw)

    assert ensure_weekly(Legacy()) is True
    assert ensure_schedule(Legacy()) is True
    assert [c["action"] for c in calls] == ["aeo_weekly_check",
                                            "guardrails.run"]


# ── tick handlers ─────────────────────────────────────────────────────

def test_aeo_tick_skips_without_brand_and_runs_with(monkeypatch):
    out = run_aeo_tick_once()
    assert out["ok"] is True and "NM_MARKETING_AEO_BRAND" in out["skipped"]

    class FakeTracker:
        def track_visibility(self, brand, prompts):
            from types import SimpleNamespace
            return SimpleNamespace(brand=brand, share=0.5, total_pairs=4,
                                   confirmed_pairs=[("a", "b")], gaps=["g"])

    out = run_aeo_tick_once(tracker=FakeTracker(), brand="Acme")
    assert out["ok"] and out["share"] == 0.5 and out["confirmed"] == 1


def test_guardrails_tick_evaluates_recorded_metrics_honestly(tmp_path):
    store = GuardrailStore(db_path=str(tmp_path / "gr.db"))
    rule = parse_rule("alert if ctr < 0.5 on adset1")
    store.add_rule(rule)
    record_metrics(store, "adset1", {"ctr": 0.1})
    out = run_guardrails_tick_once(store=store)
    assert out["ok"] and len(out["fired"]) == 1
    # No executor wired: fired-but-not-executed, said out loud.
    assert out["fired"][0]["ok"] is False
    assert "no alert channel" in out["fired"][0]["reason"] \
        or "executor" in out["fired"][0]["reason"]


def test_send_drain_tick_refuses_without_backend(tmp_path):
    eng = _engine(tmp_path)
    eng.save_template("hello", "hi {{ name }}")
    eng.register_provider("mail", kind="smtp")  # no DEVON_SMTP_HOST
    assert eng.enqueue("a@x.com", "hello", {}, "mail")
    out = run_send_drain_tick_once(engine=eng)
    assert out["ok"] is True and "no send backend" in out["skipped"]
    assert eng.queue_depth() == 1  # untouched, no attempt burned
    # process() itself also defers instead of failing/fake-sending.
    stats = eng.process()
    assert stats["sent"] == 0 and stats["deferred"] == 1
    assert eng.queue_depth() == 1 and eng.queue_depth("dead") == 0


def test_mock_never_counts_as_configured_backend(tmp_path):
    eng = _engine(tmp_path)
    eng.register_provider("m", kind="mock")
    status = eng.provider_backend_status()
    assert status[0]["configured"] is False
    assert backend_status("mock")["configured"] is False
    assert backend_status("whatsapp")["configured"] is False
    assert backend_status("smtp")["missing_env"] == ["DEVON_SMTP_HOST"]


def test_provider_survives_restart_when_backend_configured(
        tmp_path, monkeypatch):
    # Providers persist in DB; callables don't. A fresh engine over
    # the same DB must resolve the built-in sender from kind+env.
    monkeypatch.setenv("DEVON_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("DEVON_SMTP_FROM", "me@example.com")
    eng = _engine(tmp_path)
    eng.save_template("hello", "hi")
    eng.register_provider("mail", kind="smtp")
    eng.enqueue("a@x.com", "hello", {}, "mail")
    fresh = _engine(tmp_path)  # simulated restart: no _callables
    assert fresh._callables == {}
    sent = []
    monkeypatch.setattr(
        "nomorals.marketing.send.BUILTIN_PROVIDERS",
        {**__import__("nomorals.marketing.send", fromlist=["x"])
         .BUILTIN_PROVIDERS,
         "smtp": lambda to, subject, body: sent.append(to) or True})
    stats = fresh.process()
    assert stats["sent"] == 1 and sent == ["a@x.com"]


# ── caps ──────────────────────────────────────────────────────────────

def _failing_engine(tmp_path):
    eng = _engine(tmp_path)
    eng.save_template("hello", "hi")
    eng.register_provider("flaky", kind="mock", rate_per_minute=0,
                          sender=lambda to, s, b: False)
    eng.enqueue("a@x.com", "hello", {}, "flaky")
    return eng


def _force_due(eng):
    eng._db.execute("UPDATE send_queue SET next_attempt_at = 0")
    eng._db.commit()


def test_send_attempts_unlimited_by_default(tmp_path):
    eng = _failing_engine(tmp_path)
    for _ in range(8):  # old cap was 5 -> dead
        eng.process()
        _force_due(eng)
    assert eng.queue_depth("dead") == 0
    assert eng.queue_depth() == 1


def test_send_attempts_finite_when_env_set(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_MARKETING_SEND_MAX_ATTEMPTS", "2")
    eng = _failing_engine(tmp_path)
    eng.process(); _force_due(eng)
    eng.process()
    assert eng.queue_depth("dead") == 1


def test_batch_env_zero_drains_all(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_MARKETING_SEND_BATCH", "0")
    eng = _engine(tmp_path, )
    assert eng.batch_size == 0
    eng.save_template("hello", "hi")
    sent = []
    eng.register_provider("p", kind="mock", rate_per_minute=0,
                          sender=lambda to, s, b: sent.append(to) or True)
    for i in range(30):
        eng.enqueue(f"u{i}@x.com", "hello", {}, "p")
    stats = eng.process()
    assert stats["sent"] == 30


def test_batch_profile_envelope_is_default(tmp_path):
    assert SendEngine(db_path=str(tmp_path / "a.db"),
                      profile="termux").batch_size == 10
    assert SendEngine(db_path=str(tmp_path / "b.db"),
                      profile="workstation").batch_size == 1000


def test_rate_zero_is_unlimited(tmp_path):
    eng = _engine(tmp_path)
    eng.save_template("hello", "hi")
    eng.register_provider("p", kind="mock", rate_per_minute=0,
                          sender=lambda to, s, b: True)
    for i in range(5):
        eng.enqueue(f"u{i}@x.com", "hello", {}, "p")
    assert eng.process(limit=5)["sent"] == 5


def test_failure_ledger_cap_env(monkeypatch):
    failures_mod.clear_failures()
    monkeypatch.setenv("NM_MARKETING_FAILURE_LEDGER", "3")
    for i in range(5):
        failures_mod.record_failure(f"probe.{i}", RuntimeError("x"))
    assert len(failures_mod.recent_failures(0)) == 3
    monkeypatch.setenv("NM_MARKETING_FAILURE_LEDGER", "0")  # unlimited
    for i in range(5):
        failures_mod.record_failure(f"probe2.{i}", RuntimeError("x"))
    assert len(failures_mod.recent_failures(0)) == 8
    failures_mod.clear_failures()


def test_guardrail_cooldown_env(monkeypatch):
    assert Rule().cooldown_s == 86400  # protective default
    monkeypatch.setenv("NM_MARKETING_GUARDRAIL_COOLDOWN_S", "0")
    assert Rule().cooldown_s == 0
    monkeypatch.setenv("NM_MARKETING_GUARDRAIL_COOLDOWN_S", "60")
    assert Rule().cooldown_s == 60
    assert Rule(cooldown_s=5).cooldown_s == 5  # explicit wins


def test_metric_history_kept_forever_by_default(tmp_path, monkeypatch):
    import time as _time
    store = GuardrailStore(db_path=str(tmp_path / "gr.db"))
    record_metrics(store, "adset1", {"ctr": 0.1})
    # Age the snapshot 90 days, then record another: no prune by default.
    store._db.execute("UPDATE metric_history SET ts = ?",
                      (_time.time() - 90 * 86400,))
    store._db.commit()
    record_metrics(store, "adset1", {"ctr": 0.2})
    assert len(store.metric_history_json("adset1", 0.0)) == 2
    monkeypatch.setenv("NM_MARKETING_METRIC_HISTORY_DAYS", "60")
    record_metrics(store, "adset1", {"ctr": 0.3})
    assert len(store.metric_history_json("adset1", 0.0)) == 2  # old pruned


def test_evaluate_no_executor_is_not_fake_fired(tmp_path):
    store = GuardrailStore(db_path=str(tmp_path / "gr.db"))
    store.add_rule(parse_rule("label if ctr < 0.5 on adset1"))
    fired = evaluate(store, lambda a: {"ctr": 0.1}, None)
    assert len(fired) == 1 and fired[0].ok is False
    assert "not executed" in fired[0].reason


# ── status + brain tool ───────────────────────────────────────────────

def test_status_honesty_no_backends(tmp_path):
    eng = _engine(tmp_path)
    st = marketing_status(
        engine=eng,
        guardrail_store=GuardrailStore(db_path=str(tmp_path / "g.db")),
        competitor_store=__import__(
            "nomorals.marketing.competitor", fromlist=["x"]
        ).CompetitorStore(db_path=str(tmp_path / "c.db")),
        brief_store=__import__(
            "nomorals.marketing.briefs", fromlist=["x"]
        ).BriefStore(db_path=str(tmp_path / "b.db")),
        aeo_tracker=__import__(
            "nomorals.marketing.aeo", fromlist=["x"]
        ).AEOTracker(db_path=str(tmp_path / "a.db")),
    )
    assert st["ok"] is True
    assert st["modules"]["send"]["can_send"] is False
    assert st["modules"]["aeo"]["engines_configured"] == 0
    assert st["modules"]["aeo"]["weekly_tick_ready"] is False
    assert st["modules"]["guardrails"]["executor_configured"] is False
    assert st["modules"]["competitor"]["scrape_fn_wired"] is False
    assert "NOT configured" in format_status(st)
    # env names only — no secret values anywhere in the dict
    assert "DEVON_SMTP_HOST" in str(st)


def test_brain_tool_dispatch_no_backends(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    out = marketing_action("status")
    assert out["ok"] is True and out["status"]["package"] == "marketing"
    out = marketing_action("send", "process")
    assert out["ok"] is False and "refusing to fake-send" in out["error"]
    out = marketing_action("send-queue")
    assert out["ok"] is True  # tick: honest skip, queue untouched
    out = marketing_action("guardrails", "list")
    assert out["ok"] is True and "no guardrails" in out["reply"]
    out = marketing_action("competitor", "list")
    assert out["ok"] is True
    out = marketing_action("aeo", "report")
    assert out["ok"] is True
    out = marketing_action("brief", "help")
    assert out["ok"] is True
    out = marketing_action("content", "calendar")
    assert out["ok"] is True
    with pytest.raises(ValueError):
        marketing_action("nope")


def test_register_wires_brain_tool_and_ticks():
    registered = {}

    class FakeRegistry:
        context = None

        def register(self, name, **kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(FakeRegistry())
    assert set(registered) == {
        "marketing", "__marketing_aeo_tick__",
        "__marketing_guardrails_tick__", "__marketing_send_drain_tick__"}
    # Tick handlers actually run through the registered callables.
    assert registered["__marketing_aeo_tick__"]()["ok"] is True
    assert registered["marketing"]("help")["ok"] is True


def test_marketing_default_dbs_honour_nm_home(monkeypatch, tmp_path):
    """Slice 163: the aeo / briefs / send default DBs honour NM_HOME.

    Before the fix each resolved its default at call time with
    ``expanduser("~/.nomorals/marketing/...")``, ignoring ``NM_HOME``,
    so a default ``AEOTracker()`` / ``BriefStore()`` / ``SendEngine()``
    read/wrote the real home even in an isolated-home drive. The
    defaults now resolve lazily through the home seam, so a home set
    after import is still honoured, and the location is unchanged
    when ``NM_HOME`` is unset.
    """
    from nomorals.core.paths import nm_path
    from nomorals.marketing import aeo as aeo_mod
    from nomorals.marketing import send as send_mod
    from nomorals.marketing.aeo import AEOTracker
    from nomorals.marketing.briefs import BriefStore

    home = tmp_path / "nmhome"
    # NM_HOME set AFTER import: laziness — every default must follow
    # the new home, not the import-time one.
    monkeypatch.setenv("NM_HOME", str(home))
    assert aeo_mod._default_db() == str(nm_path("marketing", "aeo.db"))
    assert aeo_mod._default_db() == str(home / "marketing" / "aeo.db")
    assert send_mod._default_db() == str(
        nm_path("marketing", "send_queue.db"))
    assert send_mod._default_db() == str(
        home / "marketing" / "send_queue.db")
    AEOTracker()
    assert (home / "marketing" / "aeo.db").is_file()
    BriefStore()
    assert (home / "marketing" / "briefs.db").is_file()
    SendEngine()
    assert (home / "marketing" / "send_queue.db").is_file()
    # Default locations unchanged when NM_HOME is unset.
    monkeypatch.delenv("NM_HOME")
    assert aeo_mod._default_db() == str(nm_path("marketing", "aeo.db"))
    assert aeo_mod._default_db().endswith(
        os.path.join(".nomorals", "marketing", "aeo.db"))
    assert send_mod._default_db() == str(
        nm_path("marketing", "send_queue.db"))
    assert send_mod._default_db().endswith(
        os.path.join(".nomorals", "marketing", "send_queue.db"))
