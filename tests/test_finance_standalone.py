"""Census #14: finance standalone surface, caps, CLI-ready verbs.

Offline.  Settings homes are tmp dirs; price/FX are injected.
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.finance.alerts import AlertStore, add_alert
from nomorals.finance.budgets import BudgetStore, finance_paths
from nomorals.finance.goals import GoalStore
from nomorals.finance.ledger import Ledger
from nomorals.finance.mandate import MandateStore
from nomorals.finance.standalone import (
    BRAIN_TOOLS,
    EXPECTED_JOBS,
    finance_status,
    ledger_cli_help,
    render_finance_status,
    run_alert_tick,
    run_digest_tick,
    run_ledger_cli,
)
from nomorals.finance.tools import register as register_finance_tools


def _settings(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(home_path=tmp_path)


def _ctx(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(settings=_settings(tmp_path))


def _seed_ledger(tmp_path: Path, n: int = 0) -> Ledger:
    ledger_path, _ = finance_paths(_settings(tmp_path))
    ledger = Ledger(ledger_path)
    now = time.time()
    for i in range(n):
        ledger.log(100_00 + i, category="food",
                   note=f"netflix charge {i}", ts=now - i * 3600)
    return ledger


# ── ledger round-trip via CLI surface ──────────────────────────────

def test_cli_ledger_round_trip(tmp_path):
    settings = _settings(tmp_path)
    code, out = run_ledger_cli(
        ["log", "5k", "on", "food", "mama", "put"], settings=settings)
    assert code == 0 and "₦5,000" in out
    code, out = run_ledger_cli(["income", "200k", "salary"],
                               settings=settings)
    assert code == 0 and "₦200,000" in out
    code, out = run_ledger_cli(["search", "mama"], settings=settings)
    assert code == 0 and "1 match" in out
    code, out = run_ledger_cli(["summary", "month"], settings=settings)
    assert code == 0
    code, out = run_ledger_cli(["budget", "set", "food", "50k"],
                               settings=settings)
    assert code == 0 and "budget set" in out
    code, out = run_ledger_cli(["digest"], settings=settings)
    assert code == 0 and "weekly money digest" in out
    code, out = run_ledger_cli(["bogus"], settings=settings)
    assert code == 2 and "nm ledger" in out
    assert "nm finance" in ledger_cli_help()  # decoy named, avoided


# ── search unlimited ───────────────────────────────────────────────

def test_search_unlimited_beyond_old_100_clamp(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_FINANCE_SEARCH_MAX", raising=False)
    ledger = _seed_ledger(tmp_path, 150)
    assert len(ledger.search("netflix", limit=0)) == 150
    assert len(ledger.search("netflix", limit=None)) == 150
    assert len(ledger.search("netflix", limit=1000)) == 150
    assert len(ledger.search("netflix", limit=10)) == 10


def test_search_env_cap_reimposes_ceiling(tmp_path, monkeypatch):
    ledger = _seed_ledger(tmp_path, 30)
    monkeypatch.setenv("NM_FINANCE_SEARCH_MAX", "7")
    assert len(ledger.search("netflix", limit=0)) == 7
    monkeypatch.setenv("NM_FINANCE_SEARCH_MAX", "0")  # 0 = unlimited
    assert len(ledger.search("netflix", limit=0)) == 30


def test_finance_search_tool_no_100_clamp(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_FINANCE_SEARCH_MAX", raising=False)
    _seed_ledger(tmp_path, 120)
    tools = _registered_tools()
    result = tools["finance_search"](_ctx(tmp_path), query="netflix",
                                     limit=0)
    assert result["ok"] and result["count"] == 120
    result = tools["finance_search"](_ctx(tmp_path), query="netflix",
                                     limit=500)
    assert result["count"] == 120


def _registered_tools() -> dict:
    tools: dict = {}

    class _Registry:
        def register(self, name, **_kwargs):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register_finance_tools(_Registry())
    return tools


def test_brain_tools_registered_including_status():
    tools = _registered_tools()
    assert set(BRAIN_TOOLS) <= set(tools)
    assert len(BRAIN_TOOLS) == 17  # 16 ledger tools + finance_status


# ── status honesty ─────────────────────────────────────────────────

def test_status_honesty_empty_and_seeded(tmp_path):
    settings = _settings(tmp_path)
    status = finance_status(settings=settings)
    assert status["ok"]
    assert status["ledger"]["transactions"] == 0
    assert status["ledger"]["exists"] is False
    # No scheduler handle: presence unknown, never claimed.
    assert status["jobs"]["scheduler_handle"] is False
    assert "unknown" in status["jobs"]["presence"]
    assert len(status["jobs"]["expected"]) == len(EXPECTED_JOBS)
    # Rails unprobed without a vault: unknown, not not_connected/0.
    for rail in status["backends"]["rails"].values():
        assert rail["configured"] is None
        assert "unknown" in rail["status"]
    # Data caps: unset = unlimited.  The two alert validation
    # ceilings keep legacy defaults (unit-mistake guard), labelled.
    caps = status["caps"]["caps"]
    assert caps["search_max"]["unlimited"] is True
    assert caps["alert_budget_pct_max"]["effective"] == 5.0
    assert caps["alert_budget_pct_max"]["legacy_default"] == 5.0
    assert status["backends"]["bank_auto_import"]["configured"] is False

    _seed_ledger(tmp_path, 3)
    BudgetStore(finance_paths(settings)[1]).set_budget("food", 50_000_00)
    status = finance_status(settings=settings)
    assert status["ledger"]["transactions"] == 3
    assert status["ledger"]["total_spent_kobo"] > 0
    assert status["counts"]["budgets_this_month"] == 1
    text = render_finance_status(status)
    assert "3 txn" in text


def test_status_jobs_checked_with_scheduler(tmp_path):
    class _Sched:
        def list_jobs(self):
            return [{"name": "finance alerts", "enabled": True},
                    {"name": "finance digest", "enabled": False}]

    status = finance_status(settings=_settings(tmp_path),
                            scheduler=_Sched(), include_backends=False)
    by_name = {j["name"]: j for j in status["jobs"]["expected"]}
    assert by_name["finance alerts"]["present"] is True
    assert by_name["finance digest"]["enabled"] == [False]
    assert by_name["trading pipeline"]["present"] is False


def test_status_tool_round_trip(tmp_path):
    _seed_ledger(tmp_path, 2)
    tools = _registered_tools()
    result = tools["finance_status"](_ctx(tmp_path))
    assert result["ok"] and result["ledger"]["transactions"] == 2
    assert "standalone status" in result["text"]


def test_settings_threaded_stores_share_one_dir(tmp_path):
    """Alerts/goals/mandates created via settings land beside the
    ledger (the pre-census split-brain wrote ~/.nomorals)."""
    settings = _settings(tmp_path)
    base = tmp_path / "finance"
    add_alert("price_above", "BTC", 90000,
              store=AlertStore(settings=settings))
    assert (base / "alerts.json").exists()
    assert AlertStore(settings=settings).path.parent == base
    assert GoalStore(settings=settings).path.parent == base
    assert MandateStore(settings=settings).path.parent == base
    status = finance_status(settings=settings, include_backends=False)
    assert status["counts"]["alerts"] == 1
    assert status["stores"]["alerts.json"]["exists"] is True


# ── alert / digest tick handlers on seeded data ────────────────────

def test_alert_tick_fires_on_seeded_data(tmp_path):
    settings = _settings(tmp_path)
    add_alert("price_above", "BTC", 100.0,
              store=AlertStore(settings=settings))
    fired: list[str] = []
    result = run_alert_tick(
        settings=settings,
        notify=lambda title, body: fired.append(body),
        price_fn=lambda symbol, market: {"price": 150.0,
                                         "change_pct_24h": 1.0},
        fx_fn=lambda base: None)
    assert result["checked"] == 1 and result["fired"] == 1
    assert fired and "BTC" in fired[0]
    # One-shot: second tick does not re-fire.
    result = run_alert_tick(
        settings=settings,
        price_fn=lambda symbol, market: {"price": 150.0},
        fx_fn=lambda base: None)
    assert result["fired"] == 0


def test_alert_tick_no_data_is_not_a_fire(tmp_path):
    settings = _settings(tmp_path)
    add_alert("price_above", "BTC", 100.0,
              store=AlertStore(settings=settings))
    result = run_alert_tick(settings=settings,
                            price_fn=lambda s, m: None,
                            fx_fn=lambda base: None)
    assert result["checked"] == 1 and result["fired"] == 0


def test_digest_tick_on_seeded_data(tmp_path):
    _seed_ledger(tmp_path, 5)
    result = run_digest_tick(_ctx(tmp_path))
    assert result["ok"] and "weekly money digest" in result["text"]
    # delivered mirrors the Notifier publish outcome (a bare context
    # still publishes to the local notifier store in this codebase).
    assert isinstance(result["delivered"], bool)


# ── caps: windows / thresholds ─────────────────────────────────────

def test_insights_window_not_clamped_to_365(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_FINANCE_WINDOW_MAX_DAYS", raising=False)
    _seed_ledger(tmp_path, 2)
    code, out = run_ledger_cli(["insights", "4000"],
                               settings=_settings(tmp_path))
    assert code == 0 and "4000" in out
    monkeypatch.setenv("NM_FINANCE_WINDOW_MAX_DAYS", "30")
    code, out = run_ledger_cli(["insights", "4000"],
                               settings=_settings(tmp_path))
    assert code == 0 and "30 days" in out


def test_alert_threshold_caps_env_gated(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    # Explicit 0 removes the validation ceilings entirely.
    monkeypatch.setenv("NM_FINANCE_ALERT_BUDGET_PCT_MAX", "0")
    monkeypatch.setenv("NM_FINANCE_ALERT_BILL_DUE_MAX_DAYS", "0")
    add_alert("budget_pct", "food", 7.5,
              store=AlertStore(settings=settings))
    add_alert("bill_due", "netflix", 120,
              store=AlertStore(settings=settings))
    monkeypatch.setenv("NM_FINANCE_ALERT_BUDGET_PCT_MAX", "5")
    # ...and unset keeps the legacy default ceiling.
    with pytest.raises(ValueError):
        add_alert("budget_pct", "food", 7.5,
                  store=AlertStore(settings=settings))
