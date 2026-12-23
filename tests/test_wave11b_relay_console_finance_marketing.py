"""Wave 11B: relay / console / finance / marketing to God tier.

Finance corporation organ (department.py + __main__ + README +
tool module), parallel deduped alert fetching, hedged FX racing,
money-rounding and category-case bug fixes, relay store
cross-instance freshness, marketing 0=unlimited width fixes,
guardrail preview parallel prefetch, console slash completion /
discovery copies / bounded event history.
"""

from __future__ import annotations

import json
import os
import threading
import time
from decimal import Decimal
from pathlib import Path

import pytest


# ---------------------------------------------------------------- finance

def test_money_rounds_half_up_never_truncates():
    from nomorals.finance.ledger import naira_to_kobo, parse_amount

    assert naira_to_kobo(Decimal("1.999")) == 200
    assert naira_to_kobo(Decimal("-1.005")) == -101
    assert naira_to_kobo(Decimal("0.1")) + naira_to_kobo(Decimal("0.2")) \
        == naira_to_kobo(Decimal("0.3")) == 30
    assert parse_amount("₦1.999") == 200
    assert parse_amount("5k") == 500_000


def test_ledger_category_filter_case_insensitive(tmp_path):
    from nomorals.finance.ledger import Ledger

    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.log(200_000, category="Food", note="mama put")
    assert ledger.total_spent(category="FOOD") == 200_000
    assert ledger.total_spent(category=" food ") == 200_000
    assert len(ledger.transactions(category="Food")) == 1


def test_finance_department_qa_and_specialists():
    from nomorals.finance import department

    assert department.DEPARTMENT == "finance"
    assert department.WORKERS_ENV == "NM_FINANCE_WORKERS"
    assert {"ledger", "alerts", "fx", "pipeline", "corporation"} \
        <= set(department.SPECIALISTS)
    qa = department.qa_self_check()
    assert qa["ok"], qa["checks"]
    spec = department.tool_spec()
    assert spec["name"] == "finance_department"
    assert spec["tool_module"] == "nomorals.tools.finance_department"


def test_finance_log_many_order_and_isolation(tmp_path):
    from nomorals.finance import department
    from nomorals.finance.ledger import Ledger

    ledger = Ledger(tmp_path / "ledger.jsonl")
    results = department.log_many(ledger, [
        {"amount": "1k", "note": "uber"},
        {"amount": "garbage", "note": "bad"},
        {"amount": "2k", "note": "bolt"},
    ])
    assert [r["ok"] for r in results] == [True, False, True]
    notes = [t.note for t in ledger.transactions()]
    assert notes == ["uber", "bolt"]  # input order preserved
    audit = department.audit_ledger(ledger)
    assert audit["ok"] and audit["transactions"] == 2


def test_alert_fetch_dedup_and_parallel(tmp_path):
    from nomorals.finance.alert_store import AlertStore
    from nomorals.finance.alerts import add_alert, evaluate_alerts

    store = AlertStore(tmp_path / "alerts.json")
    for i in range(6):
        add_alert("price_above", "BTC", 100.0 + i, store=store)
    add_alert("price_above", "ETH", 10.0, store=store)
    fetches: list[str] = []
    lock = threading.Lock()

    def price_fn(symbol, market):
        with lock:
            fetches.append(symbol)
        time.sleep(0.05)
        return {"price": 1.0, "change_pct_24h": 0.0}

    started = time.perf_counter()
    outcome = evaluate_alerts(store=store, price_fn=price_fn,
                              fx_fn=lambda base: None)
    elapsed = time.perf_counter() - started
    assert sorted(fetches) == ["BTC", "ETH"]  # deduped, not 7 fetches
    assert outcome["checked"] == 7 and outcome["fired"] == 0
    assert elapsed < 0.3  # parallel, not 7 x 50ms serial


def test_alert_firing_semantics_unchanged(tmp_path):
    from nomorals.finance.alert_store import AlertStore
    from nomorals.finance.alerts import add_alert, evaluate_alerts

    store = AlertStore(tmp_path / "alerts.json")
    add_alert("price_above", "BTC", 100.0, store=store)
    add_alert("price_above", "BTC", 200.0, store=store)
    notified = []
    outcome = evaluate_alerts(
        store=store,
        price_fn=lambda s, m: {"price": 150.0, "change_pct_24h": 0.0},
        fx_fn=lambda base: None,
        notify=lambda title, body: notified.append(title))
    assert outcome["fired"] == 1 and len(notified) == 1
    # Second pass: one-shot fired alert disabled, other still clear.
    outcome2 = evaluate_alerts(
        store=store,
        price_fn=lambda s, m: {"price": 150.0, "change_pct_24h": 0.0},
        fx_fn=lambda base: None)
    assert outcome2["fired"] == 0


def test_fx_hedged_race_beats_slow_primary(tmp_path, monkeypatch):
    from nomorals.finance import fx_rates
    from nomorals.finance.fx_rates import FxRates, RatesTable

    def slow(base, timeout):
        time.sleep(1.0)
        return RatesTable(base=base, rates={"NGN": 1.0},
                          source="slow", rate_date="")

    def fast(base, timeout):
        return RatesTable(base=base, rates={"NGN": 1500.0},
                          source="fast", rate_date="")

    monkeypatch.setattr(fx_rates, "_ENDPOINTS", (slow, fast))
    monkeypatch.setenv("NM_FINANCE_FX_HEDGE_MS", "50")
    fx = FxRates(cache_path=tmp_path / "fx.json")
    started = time.perf_counter()
    conv = fx.convert(100, "USD", "NGN")
    elapsed = time.perf_counter() - started
    assert conv.result == 150_000.0 and conv.source == "fast"
    assert elapsed < 0.8  # did not queue behind the 1s primary


def test_fx_convert_many_parallel_isolated(tmp_path):
    from nomorals.finance import department
    from nomorals.finance.fx_rates import FxRates, RatesTable

    def fake(base):
        time.sleep(0.05)
        return RatesTable(base=base, rates={"NGN": 1500.0},
                          source="fake", rate_date="")

    fx = FxRates(cache_path=tmp_path / "fx.json", fetcher=fake)
    started = time.perf_counter()
    results = department.convert_many(
        [(100, "USD", "NGN"), (50, "EUR", "NGN"), (1, "USD", "XXX")],
        source=fx)
    assert time.perf_counter() - started < 0.35
    assert results[0].result == 150_000.0
    assert results[1].result == 75_000.0
    assert results[2]["ok"] is False


def test_finance_workers_env_zero_unlimited(monkeypatch):
    from nomorals.finance import department

    monkeypatch.setenv("NM_FINANCE_WORKERS", "0")
    assert department.resolve_workers(items=24) == 24
    monkeypatch.setenv("NM_FINANCE_WORKERS", "1")
    assert department.resolve_workers(items=24) == 1


# ------------------------------------------------------------------ relay

def test_relay_store_cross_instance_no_lost_update(tmp_path):
    from nomorals.relay.store import TicketLink, TicketRelayStore

    path = tmp_path / "tickets.json"
    a = TicketRelayStore(path)
    b = TicketRelayStore(path)
    a.add(TicketLink(ref="T-aaaa", repo="o/r", title="one"))
    assert b.get("T-aaaa") is not None  # b loads
    a.add(TicketLink(ref="T-bbbb", repo="o/r", title="two"))
    # b's cached list is stale; its save must not erase T-bbbb.
    b.add(TicketLink(ref="T-cccc", repo="o/r", title="three"))
    refs = {t.ref for t in TicketRelayStore(path).list_all()}
    assert refs == {"T-aaaa", "T-bbbb", "T-cccc"}


def test_relay_store_corrupt_entry_and_duplicate_ref(tmp_path):
    from nomorals.relay.store import TicketRelayStore

    path = tmp_path / "tickets.json"
    path.write_text(json.dumps({"schema": "junk", "tickets": [
        {"ref": "T-aaaa", "repo": "o/r", "issue_number": "NaN",
         "created_at": "whenever"},
        {"ref": "T-aaaa", "repo": "o/r", "title": "duplicate"},
        "not-a-dict",
        {"ref": "T-bbbb", "repo": "o/r"},
    ]}), encoding="utf-8")
    store = TicketRelayStore(path)
    refs = [t.ref for t in store.list_all()]
    assert refs == ["T-aaaa", "T-bbbb"]
    assert store.get("t-aa").ref == "T-aaaa"  # case-insensitive prefix


def test_relay_store_one_lock_through_symlink(tmp_path):
    from nomorals.relay.store import _path_lock

    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    assert _path_lock(real / "tickets.json") \
        is _path_lock(link / "tickets.json")


# -------------------------------------------------------------- marketing

def test_marketing_zero_workers_means_unlimited():
    from nomorals.marketing.aeo import _aeo_workers
    from nomorals.marketing.send import SendEngine

    assert _aeo_workers(0, 24) == 24
    assert _aeo_workers(-1, 24) == 24
    assert _aeo_workers(1, 24) == 1
    engine = SendEngine.__new__(SendEngine)
    engine._db_path = "/tmp/queue.db"
    assert engine._drain_width(0, 24) == 24
    assert engine._drain_width(1, 24) == 1


def test_guardrail_preview_parallel_dedup():
    from types import SimpleNamespace

    from nomorals.marketing.guardrails import preview

    rules = [SimpleNamespace(
        rule_id=f"r{i}", adset_id=f"ad{i % 3}", action="pause",
        streak=0, days=1, cond_op="and", conditions=[],
        metric="cpa", op=">", threshold=100.0, threshold_raw="100",
        last_fired_at=0, cooldown_s=0) for i in range(9)]
    store = SimpleNamespace(list_rules=lambda active_only=True: rules)
    fetches: list[str] = []
    lock = threading.Lock()

    def metrics_fn(adset_id):
        with lock:
            fetches.append(adset_id)
        time.sleep(0.05)
        return {"cpa": 50.0}

    started = time.perf_counter()
    rows = preview(store, metrics_fn)
    elapsed = time.perf_counter() - started
    assert len(rows) == 9
    assert sorted(fetches) == ["ad0", "ad1", "ad2"]  # deduped
    assert elapsed < 0.3  # parallel, not 9 x 50ms


# ---------------------------------------------------------------- console

def test_console_slash_completion():
    from nomorals.console.commands import complete
    from nomorals.console.discovery import CommandRegistry

    assert "/dashboard" in complete("/da")
    assert "dashboard" in complete("da")
    registry = CommandRegistry()
    registry.load_from_console()
    assert "/dashboard" in registry.complete("/da")
    assert "dashboard" in registry.search("/dash")
    assert "/dashboard" not in registry.search("/dash")


def test_discovery_search_entries_are_copies():
    from nomorals.console.discovery import CommandRegistry

    registry = CommandRegistry()
    registry.register_command("dashboard", "show status")
    entries = registry.search_entries("dash")
    assert entries and entries[0].name == "dashboard"
    entries[0].usage_count = 999
    entries[0].help = "mutated"
    fresh = registry.search_entries("dash")
    assert fresh[0].usage_count == 0
    assert fresh[0].help == "show status"


def test_event_buffer_retained_history_bounded():
    from nomorals.console.godconsole import EventBuffer

    buf = EventBuffer(max_events=10, max_pending=50)
    for round_ in range(50):
        buf.push(f"owner-{round_}", owner=True)
        buf.drain()
    stats = buf.stats()
    assert stats["retained"] <= 10
    assert stats["owner_pushed"] == 50
    drained = buf.drain()
    assert "owner-49" in drained  # newest owner event kept


def test_console_history_true_numbering():
    from nomorals.console.commands import ConsoleCommands
    from nomorals.console.palette import strip_ansi

    handler = ConsoleCommands(lambda: {})
    for i in range(25):
        handler._record(f"cmd-{i}")
    text = strip_ansi(handler._handle_history())
    assert "25 cmd-24" in text
    assert "6 cmd-5" in text
