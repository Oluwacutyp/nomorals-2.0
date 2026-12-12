"""Commerce standalone census #14: caps env behaviour, honest status,
dunning/cart probes. No real charge, no real send — fakes only."""

from __future__ import annotations

import os

import pytest

from nomorals.commerce import limits
from nomorals.commerce.cart_recovery import CartRecovery
from nomorals.commerce.commands import COMMERCE_VERBS, handle_store_commerce
from nomorals.commerce.dunning import run_dunning_tick_once
from nomorals.commerce.payments import PaymentGateway
from nomorals.commerce.standalone import (
    TOOL_ACTIONS,
    format_status,
    run_tool_action,
    status,
)
from nomorals.commerce.store import CommerceStore, default_commerce_path

NM_KEYS = [k for k in os.environ if k.startswith("NM_COMMERCE_")]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("NM_COMMERCE_") or key.endswith("_SECRET_KEY") \
                or key == "MPESA_CONSUMER_SECRET":
            monkeypatch.delenv(key, raising=False)


# ── caps ─────────────────────────────────────────────────────────────

def test_cap_defaults_are_protective_and_named(monkeypatch):
    assert limits.cart_max_messages() == 3
    assert limits.cart_max_retries() == 2
    assert limits.dunning_max_retries() == 3
    assert limits.dunning_schedule_days() == (1, 3, 7)
    assert limits.dunning_journal_limit() == 50


def test_cap_zero_is_unlimited(monkeypatch):
    monkeypatch.setenv("NM_COMMERCE_CART_MAX_MESSAGES", "0")
    monkeypatch.setenv("NM_COMMERCE_CART_MAX_RETRIES", "unlimited")
    monkeypatch.setenv("NM_COMMERCE_DUNNING_MAX_RETRIES", "0")
    assert limits.cart_max_messages() is None
    assert limits.cart_max_retries() is None
    assert limits.dunning_max_retries() is None


def test_cap_explicit_and_invalid(monkeypatch):
    monkeypatch.setenv("NM_COMMERCE_CART_MAX_MESSAGES", "5")
    assert limits.cart_max_messages() == 5
    monkeypatch.setenv("NM_COMMERCE_CART_MAX_MESSAGES", "banana")
    assert limits.cart_max_messages() == 3  # invalid -> named default


def test_truncate_names_itself():
    out = limits.truncate("x" * 100, 10, label="ticket message")
    assert "truncated ticket message" in out and "10 of 100" in out
    assert limits.truncate("x" * 100, None) == "x" * 100
    assert limits.truncate("short", 10) == "short"


# ── cart recovery probes ─────────────────────────────────────────────

def _recovery(tmp_path, sent, *, now, ok=True, **kwargs):
    def sender(phone, text):
        sent.append((phone, text))
        return ok
    return CartRecovery(db_path=str(tmp_path / "cart.db"), sender=sender,
                        now=lambda: now[0], **kwargs)


def _abandon(rec, cart_id="c1"):
    return rec.cart_abandoned(
        cart_id, "+2348000000000", [{"name": "Suya"}], 250_000, True,
        store="Test Store", customer_name="Ada",
        checkout_link="https://example.test/cart", opt_in_source="checkout")


def test_cart_default_cap_three_steps(tmp_path):
    now = [1_000_000.0]
    sent = []
    rec = _recovery(tmp_path, sent, now=now)
    _abandon(rec)
    assert sorted(d["step"] for d in rec._step_docs("c1")) == [1, 2, 3]
    now[0] += 100 * 3600
    assert rec.run_due_steps() == 3
    assert len(sent) == 3


def test_cart_cap_below_base_truncates_sequence(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_COMMERCE_CART_MAX_MESSAGES", "1")
    now = [1_000_000.0]
    sent = []
    rec = _recovery(tmp_path, sent, now=now)
    _abandon(rec)
    assert [d["step"] for d in rec._step_docs("c1")] == [1]
    now[0] += 100 * 3600
    assert rec.run_due_steps() == 1


def test_cart_cap_above_base_extends_sequence(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_COMMERCE_CART_MAX_MESSAGES", "5")
    now = [1_000_000.0]
    sent = []
    rec = _recovery(tmp_path, sent, now=now)
    _abandon(rec)
    assert sorted(d["step"] for d in rec._step_docs("c1")) == [1, 2, 3, 4, 5]
    now[0] += 1000 * 3600
    assert rec.run_due_steps() == 5
    assert len(sent) == 5


def test_cart_unlimited_chains_past_base(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_COMMERCE_CART_MAX_MESSAGES", "0")
    monkeypatch.setenv("NM_COMMERCE_CART_EXTRA_STEP_INTERVAL_S", "3600")
    now = [1_000_000.0]
    sent = []
    rec = _recovery(tmp_path, sent, now=now)
    _abandon(rec)
    assert sorted(d["step"] for d in rec._step_docs("c1")) == [1, 2, 3]
    now[0] += 100 * 3600
    assert rec.run_due_steps() == 3  # step 4 chained by step 3's send
    assert 4 in [d["step"] for d in rec._step_docs("c1")]
    now[0] += 2 * 3600
    assert rec.run_due_steps() == 1  # step 4 sends, chains step 5
    assert len(sent) == 4
    rec.mark_recovered("c1")
    now[0] += 100 * 3600
    assert rec.run_due_steps() == 0  # recovery still cancels


def test_cart_retry_cap_and_unlimited_retries(tmp_path, monkeypatch):
    now = [1_000_000.0]
    sent = []
    rec = _recovery(tmp_path, sent, now=now, ok=False)
    _abandon(rec)
    now[0] += 3600
    rec.run_due_steps()          # step 1 attempt 1 fails
    now[0] += 3600
    rec.run_due_steps()          # step 1 attempt 2 fails -> cap hit
    attempts = [d for d in rec._step_docs("c1") if d["step"] == 1][0]
    assert attempts["attempts"] == 2
    now[0] += 3600
    rec.run_due_steps()          # no third attempt under default cap
    attempts = [d for d in rec._step_docs("c1") if d["step"] == 1][0]
    assert attempts["attempts"] == 2

    monkeypatch.setenv("NM_COMMERCE_CART_MAX_RETRIES", "0")
    now[0] += 3600
    rec.run_due_steps()          # unlimited: retries again
    attempts = [d for d in rec._step_docs("c1") if d["step"] == 1][0]
    assert attempts["attempts"] == 3


# ── dunning probes ───────────────────────────────────────────────────

class _Ctx:
    def __init__(self, home):
        self.settings = type("S", (), {"home": str(home)})()
        self.extras = {}


def _seed_overdue(tmp_path, *, now, provider="paystack"):
    store = CommerceStore(default_commerce_path(tmp_path))
    gw = store.gateway(keys={"paystack": "seed-only"}, now=lambda: now)
    sub = gw.create_subscription(provider, "ada", 50_000)
    sub.failed_attempts = 1
    sub.next_retry_at = now - 60  # overdue
    store.save_gateway(gw)
    return sub


def test_dunning_tick_no_key_skips_without_burning_retry(tmp_path):
    now = 1_700_000_000.0
    sub = _seed_overdue(tmp_path, now=now)
    result = run_dunning_tick_once(_Ctx(tmp_path), http=lambda *a: (200, {}),
                                   now=lambda: now)
    assert result["ok"] and result["attempted"] == 1
    assert result["skipped_no_key"] == 1 and result["charged"] == 0
    store = CommerceStore(default_commerce_path(tmp_path))
    reloaded = store.gateway().subscriptions[0]
    assert reloaded.failed_attempts == 1  # retry not burned
    journal = store.list_dunning_attempts(limit=0)
    assert journal[0]["outcome"] == "skipped_no_key"
    assert "PAYSTACK_SECRET_KEY" in journal[0]["reason"]
    assert sub.id == reloaded.id


def test_dunning_tick_charges_with_fake_http(tmp_path, monkeypatch):
    monkeypatch.setenv("PAYSTACK_SECRET_KEY", "test-key-not-real")
    now = 1_700_000_000.0
    _seed_overdue(tmp_path, now=now)
    calls = []

    def fake_http(method, url, headers, body):
        calls.append((method, url, body))
        return 200, {"status": True, "data": {"reference": body["reference"]}}

    result = run_dunning_tick_once(_Ctx(tmp_path), http=fake_http,
                                   now=lambda: now)
    assert result["charged"] == 1 and len(calls) == 1
    store = CommerceStore(default_commerce_path(tmp_path))
    reloaded = store.gateway().subscriptions[0]
    assert reloaded.failed_attempts == 0 and reloaded.status == "active"


def test_dunning_retry_cap_env_and_unlimited(monkeypatch):
    gw = PaymentGateway(keys={"paystack": "seed-only"}, now=lambda: 1000.0)
    sub = gw.create_subscription("paystack", "ada", 50_000)
    for _ in range(3):
        gw.record_failed_charge(sub)
        assert sub.status == "active"
    gw.record_failed_charge(sub)
    assert sub.status == "past_due"  # protective default 3 retries

    monkeypatch.setenv("NM_COMMERCE_DUNNING_MAX_RETRIES", "0")
    gw2 = PaymentGateway(keys={"paystack": "seed-only"}, now=lambda: 1000.0)
    sub2 = gw2.create_subscription("paystack", "ada", 50_000)
    for _ in range(10):
        gw2.record_failed_charge(sub2)
    assert sub2.status == "active" and sub2.next_retry_at > 1000.0

    monkeypatch.setenv("NM_COMMERCE_DUNNING_SCHEDULE_DAYS", "2,4")
    monkeypatch.delenv("NM_COMMERCE_DUNNING_MAX_RETRIES")
    gw3 = PaymentGateway(keys={"paystack": "seed-only"}, now=lambda: 1000.0)
    sub3 = gw3.create_subscription("paystack", "ada", 50_000)
    gw3.record_failed_charge(sub3)
    assert sub3.next_retry_at == 1000.0 + 2 * 86400


def test_dunning_journal_limit_env(tmp_path, monkeypatch):
    store = CommerceStore(default_commerce_path(tmp_path))
    for i in range(5):
        store.record_dunning_attempt({"id": f"dun_{i}", "ts": float(i)})
    assert len(store.list_dunning_attempts()) == 5
    monkeypatch.setenv("NM_COMMERCE_DUNNING_JOURNAL_LIMIT", "2")
    assert len(store.list_dunning_attempts()) == 2
    assert len(store.list_dunning_attempts(limit=0)) == 5


# ── status honesty ───────────────────────────────────────────────────

def test_status_honest_when_nothing_configured(tmp_path):
    report = status(tmp_path, environ={})
    assert report["any_provider_configured"] is False
    assert report["live_charges_possible"] is False
    for provider in report["providers"]:
        assert provider["configured"] is False
        assert provider["env_key"] in provider["fix"]
    assert report["stores"]["exists"] is False
    assert "provision" in report["stores"]["fix"]
    assert report["durable_store"]["exists"] is False
    assert report["caps"]["NM_COMMERCE_CART_MAX_MESSAGES"] == 3
    text = format_status(report)
    assert "not configured" in text and "PAYSTACK_SECRET_KEY" in text
    # status creates nothing
    assert not (tmp_path / "data" / "commerce.json").exists()
    assert not (tmp_path / "commerce").exists()


def test_status_never_leaks_key_values(tmp_path):
    report = status(tmp_path, environ={"PAYSTACK_SECRET_KEY": "sk_live_x"})
    assert report["any_provider_configured"] is True
    assert "sk_live_x" not in str(report)
    assert "sk_live_x" not in format_status(report)


def test_status_reports_dunning_and_cart_state(tmp_path):
    now = 1_700_000_000.0
    _seed_overdue(tmp_path, now=now)
    report = status(tmp_path, environ={}, now=now)
    assert report["dunning"]["due"] == 1
    assert report["durable_store"]["subscriptions"] == 1


def test_tool_surface_and_chat_verbs(tmp_path):
    assert "status" in TOOL_ACTIONS and "status" in COMMERCE_VERBS
    assert "cart" in COMMERCE_VERBS
    out = run_tool_action("status", home=tmp_path)
    assert out["ok"] and "commerce status" in out["report"]
    assert run_tool_action("nope", home=tmp_path)["ok"] is False
    assert "commerce status" in handle_store_commerce(
        "status", home=tmp_path)
    assert "no cart-recovery db" in handle_store_commerce(
        "cart stats", home=tmp_path)
    assert "NG" in handle_store_commerce("tax list", home=tmp_path)
    assert "address problems" in handle_store_commerce(
        "ship validate | Ikeja | Lagos", home=tmp_path)
    assert "address structure ok" in handle_store_commerce(
        "ship validate 1 Allen Ave | Ikeja | Lagos", home=tmp_path)
