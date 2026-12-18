"""Legal standalone: scheduler wiring, brain tool, caps, status.

Before this round ``portfolio.ensure_schedule`` /
``regulatory.ensure_schedule`` had no production caller (the daily
obligation/regulatory jobs never registered), there was no ``legal``
brain tool, and research variants + the failure ledger were
hard-capped. These tests pin the fixes.
"""

from __future__ import annotations

import os

import pytest

from nomorals.legal import limits
from nomorals.legal.chat import control_legal_full
from nomorals.legal.jobs import (
    PORTFOLIO_JOB,
    PORTFOLIO_TICK_TOOL,
    REGWATCH_JOB,
    REGWATCH_TICK_TOOL,
    ensure_legal_jobs,
    run_portfolio_tick_once,
    run_regulatory_tick_once,
)
from nomorals.legal.portfolio import ContractPortfolio
from nomorals.legal.portfolio import ensure_schedule as portfolio_ensure
from nomorals.legal.regulatory import RegulatoryWatch
from nomorals.legal.regulatory import ensure_schedule as regulatory_ensure
from nomorals.legal.research import expand_query


class FakeDurableScheduler:
    """The partner runtime's scheduler shape: add/list_jobs/remove."""

    def __init__(self):
        self.jobs = []
        self.adds = 0
        self.removes = 0

    def list_jobs(self):
        return list(self.jobs)

    def add(self, name, spec, kind, payload, routine=False):
        self.adds += 1
        job = {"id": str(self.adds), "name": name, "spec": spec,
               "kind": kind, "payload": payload, "routine": routine}
        self.jobs.append(job)
        return job

    def remove(self, job_id):
        self.removes += 1
        self.jobs = [j for j in self.jobs if j["id"] != job_id]


class FakeUnifiedScheduler:
    """The unified scheduler's async schedule_cron shape."""

    def __init__(self):
        self.scheduled = []

    def list_jobs(self):
        return [{"action": kw["action"]} for kw in self.scheduled]

    async def schedule_cron(self, **kwargs):
        self.scheduled.append(kwargs)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in list(limits.caps()):
        monkeypatch.delenv(key, raising=False)


# ── registrars: firing + churn-free ─────────────────────────────────

def test_ensure_legal_jobs_registers_both_routine_ticks():
    sched = FakeDurableScheduler()
    out = ensure_legal_jobs(sched)
    assert [o["scheduled"] for o in out] == [True, True]
    by_name = {j["name"]: j for j in sched.jobs}
    assert by_name[PORTFOLIO_JOB]["payload"]["tool"] == PORTFOLIO_TICK_TOOL
    assert by_name[REGWATCH_JOB]["payload"]["tool"] == REGWATCH_TICK_TOOL
    assert all(j["routine"] for j in sched.jobs)


def test_ensure_legal_jobs_churn_free_on_reboot():
    sched = FakeDurableScheduler()
    ensure_legal_jobs(sched)
    out = ensure_legal_jobs(sched)
    assert all(o.get("already_scheduled") for o in out)
    assert sched.adds == 2 and sched.removes == 0


def test_spec_change_replaces_exactly_once(monkeypatch):
    sched = FakeDurableScheduler()
    ensure_legal_jobs(sched)
    monkeypatch.setenv("NM_LEGAL_PORTFOLIO_SPEC", "daily 09:30")
    ensure_legal_jobs(sched)
    ensure_legal_jobs(sched)
    assert sched.adds == 3 and sched.removes == 1
    specs = {j["name"]: j["spec"] for j in sched.jobs}
    assert specs[PORTFOLIO_JOB] == "daily 09:30"


def test_job_off_removes_and_stays_off(monkeypatch):
    sched = FakeDurableScheduler()
    ensure_legal_jobs(sched)
    monkeypatch.setenv("NM_LEGAL_REGWATCH_JOB", "off")
    out = ensure_legal_jobs(sched)
    assert out[1]["removed"] is True
    assert [j["name"] for j in sched.jobs] == [PORTFOLIO_JOB]
    ensure_legal_jobs(sched)
    assert [j["name"] for j in sched.jobs] == [PORTFOLIO_JOB]


def test_legacy_registrars_speak_both_shapes():
    durable = FakeDurableScheduler()
    assert portfolio_ensure(durable) is True
    assert regulatory_ensure(durable) is True
    assert len(durable.jobs) == 2
    unified = FakeUnifiedScheduler()
    assert portfolio_ensure(unified) is True
    assert regulatory_ensure(unified) is True  # was False w/o a loop
    assert {kw["action"] for kw in unified.scheduled} == {
        "portfolio_check", "regulatory_check"}
    # idempotent on the unified shape too
    assert portfolio_ensure(unified) is True
    assert len(unified.scheduled) == 2
    assert portfolio_ensure(None) is False
    assert regulatory_ensure(object()) is False


def test_ticks_silent_when_quiet_and_publish_when_due(tmp_path):
    portfolio = ContractPortfolio(db_path=str(tmp_path / "p.db"))
    published = []

    class Notifier:
        def publish(self, kind, title, body, **kw):
            published.append((kind, title, body))

    out = run_portfolio_tick_once(notifier=Notifier(), portfolio=portfolio)
    assert out == {"ok": True, "alerts": 0, "days": 14.0}
    assert published == []

    contract = portfolio.add_raw(
        "Tenancy agreement. The tenant shall pay rent monthly. "
        "This agreement expires on 2020-01-01 and either party may "
        "terminate with one month notice to quit in writing.",
        name="Flat")
    assert contract is not None
    import time
    assert portfolio.track_obligation(
        contract[0].id, "renewal decision", time.time() - 86400)
    out = run_portfolio_tick_once(notifier=Notifier(), portfolio=portfolio)
    assert out["ok"] and out["alerts"] >= 1
    assert published and published[0][0] == "legal"

    reg = RegulatoryWatch(db_path=str(tmp_path / "r.db"))
    out = run_regulatory_tick_once(notifier=Notifier(), store=reg)
    assert out == {"ok": True, "alerts": 0, "fetcher_wired": False}


# ── brain tool ──────────────────────────────────────────────────────

class FakeRegistry:
    def __init__(self):
        self.context = object()
        self.tools = {}

    def register(self, name, **kwargs):
        def deco(fn):
            self.tools[name] = (fn, kwargs)
            return fn
        return deco


def test_brain_tool_actions_and_tick_tools():
    from nomorals.legal.tools import register
    reg = FakeRegistry()
    register(reg)
    assert {"legal", PORTFOLIO_TICK_TOOL, REGWATCH_TICK_TOOL} <= set(reg.tools)
    legal = reg.tools["legal"][0]
    caps = legal("caps")
    assert caps["ok"] and "NM_LEGAL_MAX_FAILURES" in caps["reply"]
    assert "not legal advice" in caps["reply"].lower()
    citations = legal("citations")
    assert "DoNotPay" in citations["reply"]
    aid = legal("aid", args="what is notice to quit?")
    assert aid["ok"] and aid["reply"]
    with pytest.raises(ValueError):
        legal("nonsense")


def test_brain_tool_registered_in_real_registry_source():
    import pathlib
    src = pathlib.Path("nomorals/tools/registry.py").read_text()
    assert 'import_module("nomorals.legal.tools")' in src
    runtime = pathlib.Path(
        "nomorals/agents/partner/runtime.py").read_text()
    assert "ensure_legal_jobs(self._scheduler)" in runtime
    from nomorals.core.policy import DEFAULT_ROUTINE_ALLOWLIST
    assert PORTFOLIO_TICK_TOOL in DEFAULT_ROUTINE_ALLOWLIST
    assert REGWATCH_TICK_TOOL in DEFAULT_ROUTINE_ALLOWLIST


# ── caps ────────────────────────────────────────────────────────────

def test_research_variants_unlimited_by_default(monkeypatch):
    variants = expand_query("contract debt loan business inherit")
    assert len(variants) > 7  # the old hard cap
    monkeypatch.setenv("NM_LEGAL_MAX_RESEARCH_VARIANTS", "3")
    assert len(expand_query("contract debt loan business")) == 3
    monkeypatch.setenv("NM_LEGAL_MAX_RESEARCH_VARIANTS", "junk")
    assert len(expand_query("contract debt loan business")) > 3


def test_failure_ledger_cap_configurable(monkeypatch):
    from nomorals.legal import failures
    failures.clear_failures()
    try:
        monkeypatch.setenv("NM_LEGAL_MAX_FAILURES", "5")
        for i in range(9):
            failures.record_failure(f"site{i}", ValueError("x"))
        assert len(failures.recent_failures(100)) == 5
        assert failures.failure_count() == 9
        monkeypatch.setenv("NM_LEGAL_MAX_FAILURES", "0")  # unlimited
        for i in range(9, 15):
            failures.record_failure(f"site{i}", ValueError("x"))
        assert len(failures.recent_failures(100)) == 11
    finally:
        failures.clear_failures()


def test_doc_chars_unlimited_by_default(monkeypatch, tmp_path):
    portfolio = ContractPortfolio(db_path=str(tmp_path / "p.db"))
    big = ("Tenancy agreement between landlord and tenant. "
           "Rent is payable monthly. " * 8000)  # >200k chars
    assert len(big) > 200_000
    contract = portfolio.add_raw(big, name="Big")
    stored = portfolio.search_contracts("payable monthly")
    assert contract is not None and stored
    monkeypatch.setenv("NM_LEGAL_MAX_DOC_CHARS", "1000")
    assert limits.clip_doc(big) == big[:1000]
    monkeypatch.delenv("NM_LEGAL_MAX_DOC_CHARS")
    assert limits.clip_doc(big) == big


def test_caps_surface_and_config_map():
    caps = limits.caps()
    assert caps["NM_LEGAL_MAX_RESEARCH_VARIANTS"] == 0
    assert caps["NM_LEGAL_MAX_FAILURES"] == limits.PROTECTIVE_MAX_FAILURES
    import pathlib
    config = pathlib.Path("nomorals/core/config.py").read_text()
    for key in caps:
        assert f'"{key}": "direct:nomorals/legal/limits.py"' in config


# ── chat / CLI parity + honest status ───────────────────────────────

def test_chat_status_and_caps_verbs(tmp_path):
    sched = FakeDurableScheduler()
    ensure_legal_jobs(sched)
    status = control_legal_full("status", scheduler=sched)
    assert "Legal — status" in status
    assert f"Job {PORTFOLIO_JOB}: registered" in status
    assert "/legal caps" in status  # own copyable line
    caps = control_legal_full("caps")
    assert "0 (unlimited)" in caps
    assert "not legal advice" in caps.lower()
    usage = control_legal_full("help")
    assert "/legal status" in usage and "/legal caps" in usage


def test_status_unknown_scheduler_is_honest():
    from nomorals.legal.status import legal_status
    import tempfile, os
    with tempfile.TemporaryDirectory() as td:
        status = legal_status(
            portfolio=ContractPortfolio(db_path=os.path.join(td, "p.db")),
            regwatch=RegulatoryWatch(db_path=os.path.join(td, "r.db")))
    assert status["contracts"] == 0
    assert "unknown" in status["jobs"]["registered"]


def test_regulatory_default_db_honours_nm_home(monkeypatch, tmp_path):
    """Slice 160: the regulatory default DB honours NM_HOME — the
    same import-time freeze as the portfolio's, same organ, same
    fix (lazy, via nm_path)."""
    import nomorals.legal.regulatory as regulatory_mod
    from nomorals.core.paths import nm_path

    home = tmp_path / "nmhome"
    # NM_HOME set AFTER import: laziness — the resolved default must
    # follow the new home, not the import-time one.
    monkeypatch.setenv("NM_HOME", str(home))
    default = regulatory_mod._DEFAULT_DB
    assert default == str(nm_path("legal", "regulatory.db"))
    assert default == str(home / "legal" / "regulatory.db")
    RegulatoryWatch()
    assert (home / "legal" / "regulatory.db").is_file()
    # Default location unchanged when NM_HOME is unset.
    monkeypatch.delenv("NM_HOME")
    default = regulatory_mod._DEFAULT_DB
    assert default == str(nm_path("legal", "regulatory.db"))
    assert default.endswith(
        os.path.join(".nomorals", "legal", "regulatory.db"))
