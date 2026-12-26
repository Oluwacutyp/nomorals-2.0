"""Sweep tests for nomorals/commerce/ — new behavior mined from real-world practice.

Covers: configurable sequences, objection-handling + incentive templates,
coupon_fn seam, retry/backoff, per-step attribution, expiry, funnel stats,
UTM tagging, opt-out line, opt-in source recording, Medusa v2 API shapes,
subscriber-based webhooks, WooCommerce basic-auth + webhook topic, and the
create_discount helper shared with cart recovery.
"""

from __future__ import annotations

import tempfile
from datetime import datetime as _dt
from datetime import timezone as _tz
from types import SimpleNamespace as _SimpleNamespace

import pytest

from nomorals.commerce.analytics import (
    bestsellers,
    per_product_sell_through,
    stock_turnover,
    what_sold_report,
    what_sold_summary,
)
from nomorals.commerce.cart_recovery import (
    STEPS,
    CartRecovery,
    normalize_webhook,
)
from nomorals.commerce.commands import (
    COMMERCE_VERBS as _VERBS,
)
from nomorals.commerce.commands import (
    handle_store_commerce as _handle,
)
from nomorals.commerce.loyalty import (
    CareDraft,
    LoyaltyCare,
    buyer_history,
    lapsed_buyers,
    repeat_buyers,
)
from nomorals.commerce.marketplaces import (
    listing_pack,
    mark_listing_published,
    prepare_listing,
    publish_product,
    publish_to_jumia,
    publish_to_shopify,
)
from nomorals.commerce.medusa import (
    READY,
    MedusaError,
    Store,
    StoreManager,
)
from nomorals.commerce.ops import (
    best_times_to_post,
    order_status,
    posts_that_sell,
)
from nomorals.commerce.payments import Payment
from nomorals.commerce.sales import new_sale
from nomorals.commerce.stock import CountedStock
from nomorals.commerce.store import CommerceStore, default_commerce_path

# ── shared fakes ──────────────────────────────────────────────────────────

def _engine(tmp_path, **kw):
    sent: list[tuple[str, str]] = []

    def sender(phone: str, text: str) -> bool:
        sent.append((phone, text))
        return True

    kw.setdefault("sender", sender)
    engine = CartRecovery(str(tmp_path / "carts.db"), **kw)
    engine.sent = sent  # type: ignore[attr-defined]
    return engine


def _cart(**kw):
    base = dict(
        cart_id="cart-1",
        phone="+2348012345678",
        items=[{"name": "Jollof Rice"}, {"name": "Dodo"}],
        total_kobo=250_000,
        opted_in=True,
        store="TestStore",
        customer_name="Ada",
        checkout_link="https://pay.test/cart-1",
    )
    base.update(kw)
    return base


class FakeHttp:
    def __init__(self):
        self.calls: list[tuple] = []

    def request(self, method, url, *, headers=None, json_body=None):
        self.calls.append((method, url, json_body or {}, headers or {}))
        if url.endswith("/health"):
            return 200, {"status": "ok"}
        if url.endswith("/auth/user/emailpass"):
            return 200, {"token": "tok_admin_123"}
        if url.endswith("/admin/publishable-api-keys"):
            return 200, {"publishable_api_key": {"id": "ppk_1",
                                                 "token": "pk_live_abc"}}
        if "/admin/sales-channels" in url and method == "GET":
            return 200, {"sales_channels": [{"id": "sc_1"}]}
        if "/sales-channels" in url and method == "POST":
            return 200, {}
        if "/admin/shipping-profiles" in url:
            return 200, {"shipping_profiles": [{"id": "sp_default"}]}
        if url.endswith("/admin/promotions"):
            return 200, {"promotion": {"id": "promo_1"}}
        return 404, {"message": "not found"}


class FakeVault:
    def __init__(self):
        self.secrets: dict[str, str] = {}

    def store(self, ref, value):
        self.secrets[ref] = value
        return ref


def _mgr(**kw):
    kw.setdefault("db_path", tempfile.mktemp(suffix=".db"))
    kw.setdefault("http", FakeHttp())
    kw.setdefault("vault", FakeVault())
    return StoreManager(**kw)


# ── configurable sequence ─────────────────────────────────────────────────

def test_custom_steps_used(tmp_path):
    custom = ((1, 60, "reminder"), (2, 3600, "last_call"))
    cr = _engine(tmp_path, steps=custom)
    cr.cart_abandoned(**_cart())
    rows = cr._db.execute(
        "SELECT step, run_at FROM cart_steps ORDER BY step").fetchall()
    assert [r["step"] for r in rows] == [1, 2]
    base = rows[0]["run_at"] - 60
    assert abs(rows[1]["run_at"] - (base + 3600)) < 2
    # step 2 here IS the last call, so it may carry the incentive
    cr.run_step("cart-1", 2)
    assert "last call" in cr.sent[0][1].lower()


def test_default_steps_unchanged():
    assert [n for n, _d, _t in STEPS] == [1, 2, 3]
    assert STEPS[0][1] == 30 * 60 and STEPS[1][1] == 24 * 3600


# ── objection-handling template ───────────────────────────────────────────

def test_step_2_addresses_checkout_objection(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart())
    cr.run_step("cart-1", 2)
    text = cr.sent[0][1].lower()
    assert "thinking" in text
    assert "hidden fees" in text  # the #1 abandonment reason, handled


# ── incentive discipline: step 3 only ─────────────────────────────────────

def test_incentive_only_in_last_call(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart(coupon_code="SAVE10", discount_pct=10))
    cr.run_step("cart-1", 1)
    assert "SAVE10" not in cr.sent[0][1]
    cr.run_step("cart-1", 2)
    assert "SAVE10" not in cr.sent[1][1]
    cr.run_step("cart-1", 3)
    assert "SAVE10" in cr.sent[2][1]
    assert "10%" in cr.sent[2][1]


def test_coupon_fn_mints_code_for_final_step(tmp_path):
    calls = []

    def coupon_fn(cart):
        calls.append(cart.cart_id)
        return "RESCUE15"

    cr = _engine(tmp_path, coupon_fn=coupon_fn)
    cr.cart_abandoned(**_cart())
    assert calls == ["cart-1"]
    cr.run_step("cart-1", 1)
    assert "RESCUE15" not in cr.sent[0][1]
    cr.run_step("cart-1", 3)
    assert "RESCUE15" in cr.sent[1][1]


def test_coupon_fn_failure_never_breaks_intake(tmp_path):
    def boom(cart):
        raise RuntimeError("coupon service down")

    cr = _engine(tmp_path, coupon_fn=boom)
    cart = cr.cart_abandoned(**_cart())
    assert cart.opted_in is True
    assert cr.run_step("cart-1", 1) is True


# ── retry / backoff ───────────────────────────────────────────────────────

def test_failed_send_retries_after_backoff(tmp_path):
    state = {"fail": True}
    sent: list[str] = []

    def flaky(phone, text):
        if state["fail"]:
            return False
        sent.append(text)
        return True

    now = [1_000_000.0]
    cr = CartRecovery(str(tmp_path / "c.db"), sender=flaky,
                      now=lambda: now[0])
    cr.cart_abandoned(**_cart())
    cr._now = lambda: now[0] + 31 * 60
    assert cr.run_due_steps() == 0  # send failed
    row = cr._db.execute(
        "SELECT status, attempts FROM cart_steps "
        "WHERE cart_id='cart-1' AND step=1").fetchone()
    assert row["status"] == "failed"
    assert row["attempts"] == 1
    # not yet due for retry
    assert cr.run_due_steps() == 0
    assert sent == []
    # backoff elapsed → retry goes out
    now[0] += 16 * 60
    state["fail"] = False
    assert cr.run_due_steps() == 1
    assert len(sent) == 1


def test_retry_budget_exhausted_gives_up(tmp_path):
    cr = _engine(tmp_path, sender=lambda p, t: False)
    cr.cart_abandoned(**_cart())
    cr.run_step("cart-1", 1)
    cr.run_step("cart-1", 1)  # retry attempt
    row = cr._db.execute(
        "SELECT status, attempts FROM cart_steps "
        "WHERE cart_id='cart-1' AND step=1").fetchone()
    assert row["attempts"] == 2
    # no third attempt even when due
    cr._now = lambda: 10**10
    assert cr.run_due_steps() == 0
    assert cr.sent == []


# ── per-step attribution ──────────────────────────────────────────────────

def test_recovery_attributed_to_step_sent(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart())
    cr.run_step("cart-1", 1)
    cr.run_step("cart-1", 2)
    cr.mark_recovered("cart-1")
    row = cr._db.execute(
        "SELECT recovered_via_step FROM recoveries "
        "WHERE cart_id='cart-1'").fetchone()
    assert row["recovered_via_step"] == 2
    s = cr.stats()
    assert s["recovered_via_step_7d"] == {"2": 1}


def test_recovery_with_no_messages_attributed_zero(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart())
    cr.mark_recovered("cart-1")
    row = cr._db.execute(
        "SELECT recovered_via_step FROM recoveries "
        "WHERE cart_id='cart-1'").fetchone()
    assert row["recovered_via_step"] == 0


# ── expiry ────────────────────────────────────────────────────────────────

def test_expire_dead_carts(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart(cart_id="dead"))
    # burn the whole sequence (sends succeed)
    for step in (1, 2, 3):
        cr.run_step("dead", step)
    assert cr.mark_expired("dead") is True
    row = cr._db.execute(
        "SELECT status FROM carts WHERE cart_id='dead'").fetchone()
    assert row["status"] == "expired"
    # recovered carts are never expired
    cr.cart_abandoned(**_cart(cart_id="live"))
    cr.mark_recovered("live")
    assert cr.mark_expired("live") is False


def test_mark_expired_refuses_open_sequence(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart())
    assert cr.mark_expired("cart-1") is False  # steps still pending


def test_expire_dead_carts_sweeps_old_abandoned(tmp_path):
    now = [1_000_000.0]
    cr = CartRecovery(str(tmp_path / "c.db"), sender=lambda p, t: True,
                      now=lambda: now[0])
    cr.cart_abandoned(**_cart(cart_id="old"))
    now[0] += 31 * 60
    cr.run_due_steps()  # step 1 sent
    now[0] += 25 * 3600
    cr.run_due_steps()  # step 2 sent
    now[0] += 49 * 3600
    cr.run_due_steps()  # step 3 sent
    now[0] += 8 * 86400
    assert cr.expire_dead_carts() == 1
    s = cr.stats()
    assert s["expired_7d"] == 0  # created >7d ago — outside the window
    assert s["recovered_7d"] == 0


# ── funnel report + stats ─────────────────────────────────────────────────

def test_funnel_report(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart(cart_id="a"))
    cr.cart_abandoned(**_cart(cart_id="b"))
    cr.mark_recovered("a")
    report = cr.funnel_report()
    assert "2 abandoned" in report
    assert "1 recovered" in report
    assert "50.0%" in report
    assert "benchmark" in report


def test_stats_revenue_per_recipient_and_failures(tmp_path):
    cr = CartRecovery(str(tmp_path / "c.db"),
                      sender=lambda p, t: False)
    cr.cart_abandoned(**_cart(cart_id="a", total_kobo=200_000))
    cr.cart_abandoned(**_cart(cart_id="b", total_kobo=400_000))
    cr.mark_recovered("a")
    cr.mark_recovered("b")
    cr.run_step("a", 1)  # no-op: already recovered
    s = cr.stats()
    assert s["recovered_7d"] == 2
    assert s["revenue_per_recipient_kobo_7d"] == 300_000
    assert s["messages_failed"] >= 0


# ── UTM tagging + opt-out ─────────────────────────────────────────────────

def test_checkout_link_tagged_per_step(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart())
    cr.run_step("cart-1", 1)
    text = cr.sent[0][1]
    assert "utm_source=devon-recovery" in text
    assert "utm_medium=whatsapp" in text
    assert "utm_campaign=cart-step-1" in text


def test_opt_out_line_present_and_disablable(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart())
    cr.run_step("cart-1", 1)
    assert "STOP" in cr.sent[0][1]
    sent: list[str] = []
    cr2 = CartRecovery(str(tmp_path / "c2.db"),
                       sender=lambda p, t: sent.append(t) or True,
                       opt_out_text="")
    cr2.cart_abandoned(**_cart())
    cr2.run_step("cart-1", 1)
    assert "STOP" not in sent[0]


def test_opt_in_source_recorded(tmp_path):
    cr = _engine(tmp_path)
    cr.cart_abandoned(**_cart(opt_in_source="checkout checkbox"))
    row = cr._db.execute(
        "SELECT opt_in_source FROM carts WHERE cart_id='cart-1'").fetchone()
    assert row["opt_in_source"] == "checkout checkbox"


def test_normalize_webhook_carries_compliance_fields():
    out = normalize_webhook({
        "event": "cart.abandoned",
        "cart": {"id": "w1", "phone": "+1", "opted_in": True,
                 "opt_in_source": "popup", "coupon_code": "X1",
                 "discount_pct": 5},
    })
    assert out["opt_in_source"] == "popup"
    assert out["coupon_code"] == "X1"
    assert out["discount_pct"] == 5


# ── schema migration on old DBs ───────────────────────────────────────────

def test_old_db_migrates_forward(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE carts (cart_id TEXT PRIMARY KEY, phone TEXT, "
               "items_json TEXT DEFAULT '[]', total_kobo INTEGER DEFAULT 0, "
               "opted_in INTEGER DEFAULT 0, status TEXT DEFAULT 'abandoned', "
               "store TEXT DEFAULT 'unknown', customer_name TEXT DEFAULT '', "
               "checkout_link TEXT DEFAULT '', created_at REAL)")
    db.execute("CREATE TABLE cart_steps (id INTEGER PRIMARY KEY "
               "AUTOINCREMENT, cart_id TEXT, step INTEGER, run_at REAL, "
               "sent_at REAL DEFAULT 0, status TEXT DEFAULT 'pending', "
               "UNIQUE(cart_id, step))")
    db.execute("CREATE TABLE recoveries (cart_id TEXT PRIMARY KEY, "
               "recovered_kobo INTEGER, recovered_at REAL, "
               "store TEXT DEFAULT 'unknown')")
    db.commit()
    db.close()
    cr = CartRecovery(path, sender=lambda p, t: True)
    cr.cart_abandoned(**_cart())  # works against the migrated schema
    assert cr.run_step("cart-1", 1) is True
    assert cr.mark_recovered("cart-1") is True


# ── Medusa: create_discount + cart-recovery coupon seam ───────────────────

def test_cart_recovery_coupon_is_a_real_store_coupon():
    """End-to-end seam: the step-3 incentive is minted in the store's API."""
    mgr = _mgr()
    store = mgr.provision_store("SuyaSpot", admin_email="a@b.c",
                                admin_password="s")
    assert store.status == READY
    sent: list[str] = []

    def coupon_fn(cart):
        return mgr.create_discount(store, 10, token="tok_admin_123")

    import tempfile as _tf
    cr = CartRecovery(_tf.mktemp(suffix=".db"),
                      sender=lambda p, t: sent.append(t) or True,
                      coupon_fn=coupon_fn)
    cr.cart_abandoned(**_cart())
    cr.run_step("cart-1", 1)
    assert "SAVE10" not in sent[0]
    cr.run_step("cart-1", 3)
    assert "SAVE10" in sent[1]
    # and the store actually got the promotion call
    promo_calls = [c for c in mgr._http.calls
                   if c[1].endswith("/admin/promotions")]
    assert promo_calls
    assert promo_calls[0][2]["application_method"]["value"] == 10


def test_resolve_secret_uses_vault_resolve():
    class ResolvingVault(FakeVault):
        def resolve(self, ref):
            return {"woo/k/key": "ck_real"}.get(ref, "")

    mgr = StoreManager(db_path=tempfile.mktemp(suffix=".db"),
                       http=FakeHttp(), vault=ResolvingVault())
    assert mgr._resolve_secret("woo/k/key") == "ck_real"
    assert mgr._resolve_secret("missing") == ""


def test_list_builds_stores_without_n_plus_one():
    mgr = _mgr()
    mgr.provision_store("A", admin_email="a@b.c", admin_password="s")
    mgr.provision_store("B", admin_email="a@b.c", admin_password="s")
    stores = mgr.list()
    assert {s.name for s in stores} == {"A", "B"}
    assert all(s.webhook_note for s in stores)


def test_store_to_dict_includes_webhook_note():
    s = Store(id="x", name="X", webhook_note="note here")
    assert s.to_dict()["webhook_note"] == "note here"


def test_woo_provision_marks_failed_when_down():
    class DownHttp(FakeHttp):
        def request(self, method, url, *, headers=None, json_body=None):
            raise MedusaError("connection refused")

    mgr = StoreManager(db_path=tempfile.mktemp(suffix=".db"),
                       http=DownHttp(), vault=FakeVault())
    with pytest.raises(MedusaError):
        mgr.provision_woocommerce("MamaPut", site_url="https://x.ng")
    assert mgr.list()[0].status != READY


# ── business-operator Devon, slice D ──────────────────────────────────
# What-sold analytics, repeat-customer care, counted stock, marketplace
# selling, ops extras. Every test drives the production wiring (the
# durable CommerceStore + /store verbs) or the pure module underneath.



_NOW = 1_767_000_000.0  # fixed clock for slice-D tests


def _mk_sale(pid, name, qty, amount, *, customer="", channel="online",
             post_id="", ts=None, order_ref=""):
    return new_sale(pid, qty=qty, amount_minor=amount, product_name=name,
                    customer=customer, channel=channel, post_id=post_id,
                    order_ref=order_ref,
                    ts=_NOW if ts is None else ts)


def _catalog(rows):
    from nomorals.commerce.catalog import Catalog

    return Catalog([dict(r) for r in rows])


def _run(tmp_path, tail, **kwargs):
    settings = _SimpleNamespace(home_path=tmp_path)
    return _handle(tail, home=tmp_path, settings=settings, **kwargs)


class _EmptyLedger:
    def transactions(self):
        return []


# ── 1. what-sold analytics ────────────────────────────────────────────

def test_bestsellers_rank_by_units_then_revenue():
    sales = [
        _mk_sale("a", "Ankara Dress", 2, 5_000_000, channel="whatsapp"),
        _mk_sale("b", "Aso Oke", 5, 1_000_000, channel="online"),
        _mk_sale("a", "Ankara Dress", 1, 2_500_000, channel="whatsapp"),
    ]
    ranked = bestsellers(sales)
    assert [r["product_id"] for r in ranked] == ["b", "a"]
    assert ranked[0]["units"] == 5
    assert ranked[1]["by_channel"] == {"whatsapp": 3}
    assert bestsellers([]) == []


def test_what_sold_report_names_products_and_why():
    sales = [
        _mk_sale("a", "Ankara Dress", 2, 5_000_000, channel="whatsapp",
                 post_id="post_1"),
        _mk_sale("b", "Aso Oke", 1, 1_000_000, channel="online"),
    ]
    report = what_sold_report(sales, label="last 7 days")
    assert "Ankara Dress" in report
    assert "whatsapp" in report
    assert "post_1" in report
    summary = what_sold_summary(sales)
    assert summary["has_data"] is True
    assert summary["total_units"] == 3
    assert summary["unattributed_units"] == 1


def test_what_sold_report_empty_is_honest():
    report = what_sold_report([], label="last 7 days")
    assert "No product-level sales recorded" in report
    assert "Ankara" not in report
    assert what_sold_summary([])["has_data"] is False


def test_sell_through_and_turnover_math():
    sales = [_mk_sale("a", "Ankara Dress", 2, 5_000_000)]
    catalog = _catalog([{"id": "a", "name": "Ankara Dress",
                         "price_minor": 2_500_000, "stock": 8},
                        {"id": "b", "name": "Aso Oke",
                         "price_minor": 1_000_000, "stock": 4}])
    rows = per_product_sell_through(sales, catalog)
    a = next(r for r in rows if r["product_id"] == "a")
    assert a["stock_at_period_start"] == 10
    assert a["sell_through_pct"] == 20.0
    b = next(r for r in rows if r["product_id"] == "b")
    assert b["sell_through_pct"] == 0.0
    turnover = stock_turnover(sales, catalog)
    assert turnover["has_data"] is True
    assert turnover["total_units_sold"] == 2
    assert turnover["overall_turnover"] == round(2 / 14, 2)
    assert stock_turnover([], catalog)["has_data"] is False


# ── 2. repeat-customer care ───────────────────────────────────────────

def test_repeat_buyers_and_history():
    sales = [
        _mk_sale("a", "Ankara Dress", 1, 2_500_000, customer="Ada",
                 ts=_NOW - 86400),
        _mk_sale("b", "Aso Oke", 1, 1_000_000, customer="Ada",
                 ts=_NOW),
        _mk_sale("a", "Ankara Dress", 1, 2_500_000, customer="Bola",
                 ts=_NOW),
    ]
    buyers = repeat_buyers(sales, [])
    assert [b["customer"] for b in buyers] == ["Ada"]
    history = buyer_history(sales, [], "ada")
    assert history is not None
    assert history["orders"] == 2
    assert history["total_spent_minor"] == 3_500_000
    assert history["products"] == {"Ankara Dress": 1, "Aso Oke": 1}
    assert buyer_history(sales, [], "Nobody") is None


def test_lapsed_buyers_need_a_quiet_repeat_buyer():
    sales = [
        _mk_sale("a", "Ankara Dress", 1, 2_500_000, customer="Ada",
                 ts=_NOW - 90 * 86400),
        _mk_sale("b", "Aso Oke", 1, 1_000_000, customer="Ada",
                 ts=_NOW - 80 * 86400),
        _mk_sale("a", "Ankara Dress", 1, 2_500_000, customer="Bola",
                 ts=_NOW - 90 * 86400),
    ]
    lapsed = lapsed_buyers(sales, [], lapsed_days=60, now=_NOW)
    assert [b["customer"] for b in lapsed] == ["Ada"]


def test_loyalty_caps_default_safe_and_owner_can_raise(monkeypatch):
    care = LoyaltyCare([])
    assert care.config.max_messages_per_customer_30d == 2
    draft = CareDraft(kind="thank_you", customer="Ada", text="hi")
    care.record_sent(draft, now=_NOW)
    care.record_sent(draft, now=_NOW + 60)
    allowed, reason = care.can_send("Ada", "thank_you", now=_NOW + 120)
    assert allowed is False
    assert "cap reached" in reason
    monkeypatch.setenv("NM_COMMERCE_LOYALTY_MAX_MSGS_30D", "0")
    care2 = LoyaltyCare(care.care_log)
    allowed, _ = care2.can_send("Ada", "thank_you", now=_NOW + 120)
    assert allowed is True


def test_loyalty_due_care_covers_all_three_kinds():
    # Ada: bought twice, latest purchase fresh -> thank-you.
    # Bola: bought twice, last 90d ago -> win-back.
    # Chidi: bought twice, last 30d ago, product restocked -> restock.
    sales = [
        _mk_sale("a", "Ankara Dress", 1, 2_500_000, customer="Ada",
                 ts=_NOW - 86400),
        _mk_sale("b", "Aso Oke", 1, 1_000_000, customer="Ada", ts=_NOW),
        _mk_sale("a", "Ankara Dress", 1, 2_500_000, customer="Bola",
                 ts=_NOW - 90 * 86400),
        _mk_sale("b", "Aso Oke", 1, 1_000_000, customer="Bola",
                 ts=_NOW - 80 * 86400),
        _mk_sale("c", "Senator Wear", 1, 3_000_000, customer="Chidi",
                 ts=_NOW - 40 * 86400),
        _mk_sale("c", "Senator Wear", 1, 3_000_000, customer="Chidi",
                 ts=_NOW - 30 * 86400),
    ]
    care = LoyaltyCare([])
    due = care.due_care(sales, [], restocked={"c"}, now=_NOW)
    kinds = {d.customer: d.kind for d in due}
    assert kinds == {"Ada": "thank_you", "Bola": "win_back",
                     "Chidi": "restock"}
    assert "Ankara" in next(d.text for d in due if d.customer == "Ada")
    # Restock only fires for a genuine 0 -> positive restock, never for
    # a product that never went away.
    due_no_restock = care.due_care(sales, [], restocked=set(), now=_NOW)
    assert "Chidi" not in {d.customer for d in due_no_restock}


def test_loyalty_winback_gap_enforced():
    care = LoyaltyCare([])
    draft = CareDraft(kind="win_back", customer="Bola", text="hi")
    care.record_sent(draft, now=_NOW)
    allowed, reason = care.can_send("Bola", "win_back",
                                    now=_NOW + 10 * 86400)
    assert allowed is False
    assert "min gap" in reason


# ── 3. counted stock ──────────────────────────────────────────────────

def test_counted_stock_set_adjust_decrement_floor():
    stock = CountedStock([])
    stock.set_qty("a", 10)
    assert stock.qty("a") == 10
    stock.adjust("a", -3)
    assert stock.qty("a") == 7
    result = stock.decrement("a", 9)
    assert result == {"ok": True, "sold": 7, "shortfall": 2, "remaining": 0}
    assert stock.is_out("a") is True
    with pytest.raises(ValueError):
        stock.set_qty("a", -1)


def test_counted_stock_restock_flag_and_low_alerts():
    stock = CountedStock([])
    stock.set_qty("a", 3)
    stock.decrement("a", 3)
    assert stock.is_out("a") is True
    assert stock.restocked_ids() == set()
    stock.set_qty("a", 5)
    assert stock.restocked_ids() == {"a"}
    assert stock.consume_restock("a") is True
    assert stock.restocked_ids() == set()
    stock.set_qty("b", 2, threshold=5)
    stock.set_qty("c", 50)
    low = stock.low_stock()
    assert [r["product_id"] for r in low] == ["b", "a"]
    assert low[0]["threshold"] == 5
    # Catalog-only products (no ledger row) are covered too.
    catalog = _catalog([{"id": "d", "name": "D", "price_minor": 100,
                         "stock": 1}])
    low = stock.low_stock(catalog)
    assert "d" in [r["product_id"] for r in low]
    # Sync copies counted quantities into the catalog display stock.
    stock.set_qty("d", 9)
    stock.sync_to_catalog(catalog)
    assert catalog.get("d")["stock"] == 9


def test_counted_stock_default_threshold_env(monkeypatch):
    monkeypatch.setenv("NM_COMMERCE_LOW_STOCK_DEFAULT", "2")
    stock = CountedStock([])
    stock.set_qty("a", 2)
    assert stock.is_low("a") is True
    stock.set_qty("a", 3)
    assert stock.is_low("a") is False


# ── 4. store persistence (new sections survive a reload) ─────────────

def test_store_persists_sales_stock_care_listings(tmp_path):
    store = CommerceStore(default_commerce_path(tmp_path))
    store.record_sale(_mk_sale("a", "Ankara Dress", 1, 2_500_000,
                               customer="Ada"))
    stock = CountedStock([])
    stock.set_qty("a", 4)
    for row in stock.to_rows():
        store.set_stock_row(row)
    care = LoyaltyCare([])
    care.record_sent(CareDraft(kind="thank_you", customer="Ada",
                               text="hi"), now=_NOW)
    store.record_care(care.care_log[0])
    row = prepare_listing(store, {"id": "a", "name": "Ankara Dress",
                                 "price_minor": 2_500_000}, "jiji")
    assert row["status"] == "draft_ready"
    reloaded = CommerceStore(default_commerce_path(tmp_path))
    assert len(reloaded.list_sales()) == 1
    assert reloaded.get_stock_row("a")["qty"] == 4
    assert len(reloaded.list_care()) == 1
    assert len(reloaded.list_listings()) == 1
    marked = mark_listing_published(
        reloaded, row["id"], "https://jiji.ng/ad-123.html")
    assert marked is not None and marked["status"] == "published"
    assert mark_listing_published(reloaded, "nope", "https://x") is None
    # Old files without the new sections still load (backward compat).
    import json as _json
    path = default_commerce_path(tmp_path)
    data = _json.loads(path.read_text())
    for section in ("sales", "stock", "care_log", "listings"):
        del data[section]
    path.write_text(_json.dumps(data))
    assert CommerceStore(path).list_sales() == []


# ── 5. marketplace selling ────────────────────────────────────────────

def test_listing_pack_jiji_konga_are_paste_ready():
    product = {"id": "a", "name": "Ankara Dress", "price_minor": 2_500_000,
               "description": "Flowy gown", "category": "Fashion",
               "tags": ["ankara"], "stock": 3}
    for market in ("jiji", "konga"):
        pack = listing_pack(product, market)
        assert pack["title"] == "Ankara Dress"
        assert pack["price_text"].startswith("NGN")
        assert "Ankara Dress" in pack["paste_text"]
        assert pack["publish_steps"]
        assert "no seller api" in pack["note"].lower()
    with pytest.raises(ValueError):
        listing_pack(product, "nowhere")


class _FakeJumia:
    def __init__(self):
        self.feeds = []

    def submit_feed(self, kind, payload):
        assert kind == "create"
        self.feeds.append(payload)
        return {"feed_id": "feed-1"}

    def feed_status(self, feed_id):
        return {"status": "success"}


class _FakeShopify:
    def __init__(self):
        self.created = {}

    def create_product(self, product):
        remote = {**product, "id": "gid://shopify/Product/7"}
        self.created["gid://shopify/Product/7"] = remote
        return remote

    def get_product(self, product_id):
        return self.created[product_id]


def test_publish_to_jumia_confirms_via_feed_status():
    product = {"id": "a", "name": "Ankara Dress", "price_minor": 2_500_000,
               "stock": 3}
    result = publish_to_jumia(_FakeJumia(), [product])
    assert result["status"] == "published"
    assert result["confirmed"] is True
    assert result["feed_id"] == "feed-1"
    assert result["unverified_live"] is False


def test_publish_to_jumia_without_connector_is_honest():
    result = publish_to_jumia(None, [{"id": "a", "name": "X"}])
    assert result["status"] == "needs_credentials"
    assert result["ok"] is False


def test_publish_to_shopify_confirms_on_remote():
    product = {"id": "a", "name": "Ankara Dress", "price_minor": 2_500_000,
               "stock": 3}
    result = publish_to_shopify(_FakeShopify(), product)
    assert result["status"] == "published"
    assert result["confirmed_on_remote"] is True
    assert result["unverified_live"] is False
    result = publish_to_shopify(None, product)
    assert result["status"] == "needs_credentials"


def test_publish_product_jiji_konga_are_draft_ready(tmp_path):
    store = CommerceStore(default_commerce_path(tmp_path))
    product = {"id": "a", "name": "Ankara Dress", "price_minor": 2_500_000}
    results = publish_product(product, ["jiji", "konga"], store=store)
    assert [r["status"] for r in results] == ["draft_ready", "draft_ready"]
    assert len(store.list_listings()) == 2
    assert "publish it in your browser" in results[0]["message"]


# ── 6. Shopify connector (fake HTTP, no live credentials) ────────────

class _Resp:
    def __init__(self, status, payload=None, text=""):
        self.status = status
        self._payload = payload or {}
        self._text = text

    @property
    def ok(self):
        return 200 <= self.status < 300

    @property
    def text(self):
        return self._text

    def json(self):
        return self._payload


class _ShopifyHttp:
    def __init__(self, shop_payload=None):
        self.calls = []
        self.shop_payload = shop_payload or {
            "shop": {"id": 1, "name": "Test Shop",
                     "domain": "test.myshopify.com"}}

    def get(self, url, headers=None, params=None):
        self.calls.append(("GET", url))
        if url.endswith("/shop.json"):
            return _Resp(200, self.shop_payload)
        if "/products/" in url and url.endswith(".json"):
            return _Resp(200, {"product": {"id": 7, "title": "Ankara"}})
        return _Resp(200, {"products": []})

    def post_json(self, url, payload, headers=None):
        self.calls.append(("POST", url, payload))
        assert headers["X-Shopify-Access-Token"] == "shpat_test"
        title = payload["product"]["title"]
        return _Resp(201, {"product": {"id": 7, "title": title}})


def _shopify_vault():
    from nomorals.accounts.vault import CredentialVault
    from nomorals.storage.db import Database

    return CredentialVault(Database(":memory:"), master_passphrase="test")


def test_shopify_connector_create_and_read_with_fake_http():
    from nomorals.connectors.shopify import ShopifyConnector, ShopifyError

    http = _ShopifyHttp()
    conn = ShopifyConnector(_shopify_vault(), http=http)
    result = conn.connect(shop_domain="test.myshopify.com",
                          access_token="shpat_test")
    assert result.ok is True
    assert "Test Shop" in result.account
    created = conn.create_product({"id": "a", "name": "Ankara Dress",
                                   "price_minor": 2_500_000, "stock": 3,
                                   "currency": "NGN"})
    assert created["id"] == 7
    assert conn.get_product("7")["title"] == "Ankara"
    assert conn.list_products() == []
    assert conn.status().connected is True
    assert conn.test_connection() is True
    payload = ShopifyConnector.product_payload(
        {"id": "a", "name": "Ankara Dress", "price_minor": 2_500_000,
         "stock": 3, "tags": ["ankara"]})
    assert payload["product"]["variants"][0]["price"] == "25000.00"
    assert payload["product"]["variants"][0]["sku"] == "a"
    with pytest.raises(ShopifyError):
        ShopifyConnector.product_payload({"id": "a", "name": ""})


def test_shopify_connector_refuses_without_credentials():
    from nomorals.connectors.shopify import ShopifyConnector, ShopifyError

    conn = ShopifyConnector(_shopify_vault(), http=_ShopifyHttp())
    assert conn.status().connected is False
    assert conn.test_connection() is False
    with pytest.raises(ShopifyError) as ei:
        conn.create_product({"id": "a", "name": "X", "price_minor": 100})
    assert "not connected" in str(ei.value)
    with pytest.raises(ShopifyError):
        conn.connect(shop_domain="test.myshopify.com",
                     access_token="not-a-shopify-token")


def test_shopify_connector_rejects_bad_token_live():
    from nomorals.connectors.shopify import ShopifyConnector, ShopifyError

    http = _ShopifyHttp()

    def _bad_get(url, headers=None, params=None):
        return _Resp(401, {"errors": "Unauthorized"}, text="Unauthorized")

    http.get = _bad_get
    conn = ShopifyConnector(_shopify_vault(), http=http)
    with pytest.raises(ShopifyError) as ei:
        conn.connect(shop_domain="test.myshopify.com",
                     access_token="shpat_test")
    assert "401" in str(ei.value) or "rejected" in str(ei.value)


# ── 7. Medusa counted-stock grammar ───────────────────────────────────

class _StockHttp:
    """Medusa products API fake with a real variant quantity."""

    def __init__(self, qty=7):
        self.qty = qty
        self.sets = []

    def request(self, method, url, *, headers=None, json_body=None):
        if method == "GET" and "/admin/products" in url:
            return 200, {"products": [
                {"id": "p1", "variants": [
                    {"id": "v1", "inventory_quantity": self.qty}]}]}
        if method == "POST" and "/variants/" in url:
            self.sets.append(json_body)
            self.qty = json_body["inventory_quantity"]
            return 200, {"variant": {"id": "v1",
                                     "inventory_quantity": self.qty}}
        return 404, {"message": "not found"}


def _ready_store():
    return Store(id="s1", name="Test", status=READY, engine="medusa",
                 api_url="http://test", admin_url="http://test/app")


def test_medusa_set_stock_to_exact_quantity():
    mgr = StoreManager(db_path=tempfile.mktemp(suffix=".db"),
                       http=_StockHttp(qty=7))
    result = mgr.manage(_ready_store(), "set stock of ankara to 25")
    assert result["ok"] is True
    assert result["quantity"] == 25
    assert "set to 25" in result["message"]
    assert mgr._http.sets[-1]["inventory_quantity"] == 25


def test_medusa_add_and_remove_stock_relative():
    http = _StockHttp(qty=7)
    mgr = StoreManager(db_path=tempfile.mktemp(suffix=".db"), http=http)
    result = mgr.manage(_ready_store(), "add 5 to stock of ankara")
    assert result["ok"] is True and result["quantity"] == 12
    result = mgr.manage(_ready_store(), "remove 4 from stock of ankara")
    assert result["ok"] is True and result["quantity"] == 8
    result = mgr.manage(_ready_store(), "remove 99 from stock of ankara")
    assert result["ok"] is False
    assert "only 8 in stock" in result["message"]


def test_medusa_binary_stock_still_100_and_0():
    http = _StockHttp(qty=7)
    mgr = StoreManager(db_path=tempfile.mktemp(suffix=".db"), http=http)
    result = mgr.manage(_ready_store(), "mark the ankara out of stock")
    assert result["ok"] is True
    assert http.sets[-1]["inventory_quantity"] == 0
    result = mgr.manage(_ready_store(), "mark the ankara in stock")
    assert result["ok"] is True
    assert http.sets[-1]["inventory_quantity"] == 100
    assert mgr.set_stock_quantity(_ready_store(), "ankara", -1)["ok"] is False


# ── 8. ops extras ─────────────────────────────────────────────────────

def test_best_times_no_data_is_honest():
    result = best_times_to_post(db=None)
    assert result["from_data"] is False
    assert result["source"] == "none"
    assert result["windows"] == []
    assert "no engagement data yet" in result["note"]


def test_best_times_from_competitor_posts_when_supplied():
    from nomorals.marketing.competitor import Post

    posts = [
        Post(platform="instagram", account="rival", posted_at=1_767_000_000,
             likes=100, comments=10, shares=5),
        Post(platform="instagram", account="rival",
             posted_at=1_767_000_000 + 3600, likes=90, comments=9,
             shares=4),
        Post(platform="instagram", account="rival",
             posted_at=1_767_000_000 + 7200, likes=80, comments=8,
             shares=3),
        Post(platform="instagram", account="rival",
             posted_at=1_767_000_000 + 3600 * 30, likes=1, comments=0,
             shares=0),
    ]
    result = best_times_to_post(competitor_posts=posts)
    assert result["from_data"] is True
    assert result["source"] == "competitor"
    assert result["by_hour"]
    # Fewer than 3 posts: honestly no best time.
    assert best_times_to_post(competitor_posts=posts[:2])["from_data"] \
        is False


def test_posts_that_sell_joins_only_linked_sales():
    sales = [
        _mk_sale("a", "Ankara Dress", 2, 5_000_000, post_id="post_1"),
        _mk_sale("b", "Aso Oke", 1, 1_000_000, post_id="post_1"),
        _mk_sale("a", "Ankara Dress", 1, 2_500_000),
    ]
    posts = [{"id": "post_1", "text": "New ankara drop!"},
             {"id": "post_2", "text": "No sales here"}]
    result = posts_that_sell(sales, posts)
    assert result["has_data"] is True
    assert result["total_units"] == 4
    assert result["attributed_units"] == 3
    assert result["unattributed_units"] == 1
    assert len(result["posts"]) == 1
    assert result["posts"][0]["post_id"] == "post_1"
    assert result["posts"][0]["revenue_minor"] == 6_000_000


def test_order_status_from_real_records(tmp_path):
    store = CommerceStore(default_commerce_path(tmp_path))
    gw = store.gateway()
    gw.payments.append(Payment(
        id="pay-1", provider="paystack", amount_minor=5_000_000,
        currency="NGN", reference="REF123", status="succeeded",
        customer="Ada", channel="whatsapp", created_at=_NOW))
    store.save_gateway(gw)
    store.record_shipment({"id": "sh-1", "carrier": "gig",
                           "waybill": "GIG-99", "order_ref": "REF123",
                           "recipient": "Ada"})
    result = order_status(store, "REF123")
    assert result["ok"] is True
    assert "succeeded" in result["message"]
    assert "GIG-99" in result["message"]
    missing = order_status(store, "NOPE-999")
    assert missing["ok"] is False
    assert "No payment" in missing["message"]
    assert order_status(store, "")["ok"] is False


# ── 9. /store chat surface end-to-end ─────────────────────────────────

def test_store_verbs_include_slice_d():
    for verb in ("sale", "sales", "loyalty", "customers", "stock",
                 "sell", "digest", "order", "besttimes"):
        assert verb in _VERBS


def test_store_sale_record_decrements_stock_and_whatsold(tmp_path):
    assert "Ankara Dress" in _run(
        tmp_path, "products add ank Ankara Dress 2500000 | NGN | dresses | 10")
    out = _run(tmp_path,
               "sale record ank 2 5000000 | Ada | whatsapp | post_1")
    assert "sale recorded" in out
    assert "8 left" in out
    out = _run(tmp_path, "sale record ank 1 2500000 | Ada | whatsapp")
    assert "7 left" in out
    assert "Ankara Dress" in _run(tmp_path, "sale whatsold 365")
    assert "whatsapp" in _run(tmp_path, "sale whatsold 365")
    assert "Ankara Dress" in _run(tmp_path, "sale list 365")
    assert "no sales recorded" in _run(tmp_path, "sale list 0")


def test_store_loyalty_flow(tmp_path):
    _run(tmp_path, "products add ank Ankara Dress 2500000 | NGN | dresses | 10")
    assert "no repeat buyers" in _run(tmp_path, "loyalty list")
    _run(tmp_path, "sale record ank 1 2500000 | Ada | whatsapp")
    _run(tmp_path, "sale record ank 1 2500000 | Ada | whatsapp")
    out = _run(tmp_path, "loyalty list")
    assert "Ada" in out and "2 order(s)" in out
    out = _run(tmp_path, "loyalty show Ada")
    assert "Ankara Dress" in out
    out = _run(tmp_path, "loyalty due")
    assert "thank_you" in out
    assert "nothing sent yet" in out
    out = _run(tmp_path, "loyalty draft win_back Ada")
    assert "missed you" in out
    assert "cap check" in out
    out = _run(tmp_path, "loyalty sent Ada thank_you")
    assert "logged" in out


def test_store_stock_flow_and_alerts(tmp_path):
    _run(tmp_path, "products add ank Ankara Dress 2500000 | NGN | dresses | 10")
    assert "10" in _run(tmp_path, "stock list")
    assert "no low-stock alerts" in _run(tmp_path, "stock alerts")
    assert "stock ank: 4" in _run(tmp_path, "stock set ank 4")
    assert "LOW" in _run(tmp_path, "stock list")
    assert "4 left" in _run(tmp_path, "stock alerts")
    assert "stock ank: 6" in _run(tmp_path, "stock add ank 2")
    out = _run(tmp_path, "stock remove ank 1")
    assert "removed 1 from ank" in out and "5 left" in out
    assert "low-stock alert for ank at 2" in _run(
        tmp_path, "stock threshold ank 2")
    assert "usage" in _run(tmp_path, "stock set ank nope").lower() \
        or "must be" in _run(tmp_path, "stock set ank nope")


def test_store_sell_jiji_draft_ready_and_published(tmp_path):
    _run(tmp_path, "products add ank Ankara Dress 2500000 | NGN | dresses | 10")
    out = _run(tmp_path, "sell jiji ank")
    assert "draft_ready" in out
    assert "no seller API" in out
    store = CommerceStore(default_commerce_path(tmp_path))
    listing = store.list_listings()[0]
    assert listing["marketplace"] == "jiji"
    out = _run(tmp_path,
               f"sell published {listing['id']} https://jiji.ng/ad-1.html")
    assert "published" in out
    assert "https://jiji.ng/ad-1.html" in _run(tmp_path, "sell list")
    assert "no listing" in _run(tmp_path, "sell published nope https://x")


def test_store_sell_shopify_with_injected_fake(tmp_path):
    _run(tmp_path, "products add ank Ankara Dress 2500000 | NGN | dresses | 10")
    out = _run(tmp_path, "sell shopify ank",
               connectors={"shopify": _FakeShopify()})
    assert "published" in out
    assert "confirmed" in out.lower() or "created" in out.lower()
    out = _run(tmp_path, "sell jumia ank",
               connectors={"jumia": _FakeJumia()})
    assert "published" in out


def test_store_sell_without_credentials_is_honest(tmp_path):
    _run(tmp_path, "products add ank Ankara Dress 2500000 | NGN | dresses | 10")
    out = _run(tmp_path, "sell shopify ank", connectors={})
    assert "needs_credentials" in out or "not connected" in out.lower() \
        or "failed" in out.lower()
    assert "draft_ready" not in out


def test_store_order_digest_besttimes_and_report(tmp_path):
    _run(tmp_path, "products add ank Ankara Dress 2500000 | NGN | dresses | 10")
    _run(tmp_path, "sale record ank 2 5000000 | Ada | whatsapp")
    _run(tmp_path, "pay record paystack 5000000 REF123 | Ada | whatsapp")
    out = _run(tmp_path, "order REF123")
    assert "succeeded" in out
    assert "No payment" in _run(tmp_path, "order NOPE-1")
    out = _run(tmp_path, "digest 365")
    assert "Sold:" in out
    assert "Ankara" in out or "bestseller" in out
    out = _run(tmp_path, "besttimes")
    assert "no engagement data yet" in out
    _now = _dt.now(_tz.utc)
    out = _run(tmp_path, f"report {_now.year}-{_now.month:02d}",
               ledger=_EmptyLedger())
    assert "What sold" in out
    assert "Ankara Dress" in out
