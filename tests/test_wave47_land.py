"""Wave 47 land card: generated SVG header, unicode typography,
personalized anti-monopoly stamp duty (You: vs List:), scarcity
Left x/y + sold out, auto bank fallback split (never silent),
WA/TG/numbered packets with buttons and fake delivery legs.
Read-only land.py integration; no network, fake money in tmp."""
from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET

import pytest

from nomorals.arena.land import LandOffice
from nomorals.arena.land_card import (
    DEFAULT_POLICY,
    FakeLandCardTransport,
    StampDutyPolicy,
    audit_land_card,
    deliver_land_card,
    district_header_svg,
    duty_pct_for_share,
    land_card_quote,
    parse_land_card_reply,
    payment_split,
    quote_from_land_office,
    scarcity,
    settlement_legs,
    stamp_duty_quote,
)
from nomorals.community.group_economy import GroupEconomy

DAY = 1767225600.0  # 2026-01-01 00:00 UTC
T = "whatsapp:120363000000000000@g.us"
T2 = "telegram:-1002003004005"
DISTRICT = {"id": "victoria-island", "name": "Victoria Island",
            "tier": "prime", "zones": ["residential", "commercial"],
            "supply": 12, "available": 3}


def card(**over):
    kw = dict(tenant=T, member="ada", district=dict(DISTRICT),
              list_prices=[10_000], wallet=50_000, bank=0,
              theme="neon", season="festival")
    kw.update(over)
    return land_card_quote(**kw)


# ── stamp duty: anti-monopoly escalation ────────────────────────

def test_newcomer_pays_list_rate_exactly():
    q = stamp_duty_quote([10_000], holdings_in_district=0,
                         supply=12)
    assert q["you_total"] == q["list_total"] == 10_200
    assert q["delta"] == 0 and not q["escalated"]
    assert q["band"] == "newcomer"


def test_first_plot_always_base_even_in_tiny_district():
    # 1/4 = 25% share after, but a first plot is never surcharged
    assert duty_pct_for_share(0.25, supply=4) == \
        DEFAULT_POLICY.base_pct
    q = stamp_duty_quote([10_000], holdings_in_district=0, supply=4)
    assert q["delta"] == 0
    # the second plot in that district does escalate
    q2 = stamp_duty_quote([10_000], holdings_in_district=1,
                          supply=4)
    assert q2["delta"] > 0


def test_duty_escalates_monotonically_to_cap():
    pcts = [duty_pct_for_share(s / 20, supply=20)
            for s in range(1, 21)]
    assert pcts == sorted(pcts)
    assert pcts[0] == DEFAULT_POLICY.base_pct
    assert pcts[-1] == DEFAULT_POLICY.max_pct
    # baron territory is materially more than resident territory
    assert duty_pct_for_share(0.6, 20) > \
        3 * duty_pct_for_share(0.25, 20)


def test_bulk_prices_each_plot_at_share_after_it():
    q = stamp_duty_quote([10_000] * 6, holdings_in_district=0,
                         supply=12)
    pcts = [line["duty_pct"] for line in q["lines"]]
    assert pcts == sorted(pcts)
    assert pcts[0] == DEFAULT_POLICY.base_pct  # bought as newcomer
    assert pcts[-1] > pcts[0]                  # ends as landlord
    assert q["you_duty"] == sum(l["duty"] for l in q["lines"])
    assert q["share_after"] == 0.5 and q["band"] == "baron"


def test_citywide_holdings_count_at_half_weight():
    fresh = stamp_duty_quote([10_000], holdings_in_district=0,
                             supply=12, holdings_total=0,
                             total_supply=100)
    baron_elsewhere = stamp_duty_quote(
        [10_000], holdings_in_district=0, supply=12,
        holdings_total=60, total_supply=100)
    assert fresh["delta"] == 0
    # 60% of the city counts as 30% here: escalated, not maxed
    assert baron_elsewhere["delta"] > 0
    assert baron_elsewhere["lines"][0]["share_for_duty"] == \
        pytest.approx(0.305, abs=0.01)


def test_duty_floors_like_land_py_and_policy_validates():
    q = stamp_duty_quote([999], holdings_in_district=0, supply=12)
    assert q["list_duty"] == int(999 * 2.0 // 100) == 19
    with pytest.raises(ValueError):
        StampDutyPolicy(base_pct=95)
    with pytest.raises(ValueError):
        StampDutyPolicy(free_share=1.0)
    with pytest.raises(ValueError):
        stamp_duty_quote([0], holdings_in_district=0, supply=12)
    with pytest.raises(ValueError):
        stamp_duty_quote([100], holdings_in_district=-1, supply=12)


# ── scarcity ────────────────────────────────────────────────────

def test_scarcity_bands_bar_and_sold_out():
    assert scarcity(12, 12)["band"] == "open"
    assert scarcity(3, 12) == {**scarcity(3, 12),
                               "label": "Left 3/12",
                               "band": "low", "sold": 9}
    assert scarcity(1, 12)["band"] == "critical"
    assert scarcity(2, 40)["band"] == "critical"
    out = scarcity(0, 12)
    assert out["sold_out"] and out["label"] == "Left 0/12"
    assert out["bar"] == "░" * 10
    assert scarcity(6, 12)["bar"] == "▓" * 5 + "░" * 5
    with pytest.raises(ValueError):
        scarcity(13, 12)
    with pytest.raises(ValueError):
        scarcity(1, 0)


# ── auto bank fallback: split shown, never silent ───────────────

def test_payment_wallet_only_touches_no_bank():
    p = payment_split(10_200, wallet=50_000, bank=90_000)
    assert p["mode"] == "wallet_only" and p["bank_leg"] == 0
    assert not p["fallback_triggered"]
    assert not p["requires_confirmation"] and p["affordable"]


def test_payment_fallback_split_is_exact():
    p = payment_split(11_450, wallet=3_000, bank=90_000)
    assert (p["wallet_leg"], p["bank_leg"]) == (3_000, 8_450)
    assert p["mode"] == "wallet_plus_bank"
    assert p["fallback_triggered"] and p["requires_confirmation"]
    assert p["wallet_shortfall"] == 8_450 and p["affordable"]


def test_payment_bank_only_and_reserve_floor():
    p = payment_split(5_000, wallet=0, bank=9_000)
    assert p["mode"] == "bank_only" and p["bank_leg"] == 5_000
    kept = payment_split(5_000, wallet=0, bank=9_000,
                         bank_reserve=5_000)
    assert kept["bank_leg"] == 4_000 and kept["uncovered"] == 1_000
    assert kept["mode"] == "insufficient" and not kept["affordable"]


def test_payment_fallback_off_names_the_bank_route():
    p = payment_split(10_000, wallet=3_000, bank=90_000,
                      allow_bank_fallback=False)
    assert p["mode"] == "wallet_short_bank_available"
    assert p["bank_leg"] == 0 and not p["affordable"]


def test_payment_insufficient_and_clean_money():
    p = payment_split(10_000, wallet=3_000, bank=4_000)
    assert p["mode"] == "insufficient" and p["uncovered"] == 3_000
    dirty = payment_split(10_000, wallet=50_000, bank=0,
                          clean_balance=4_000)
    assert dirty["clean_shortfall"] == 6_000
    assert not dirty["affordable"]
    # bank leg is clean by construction and closes the gap
    covered = payment_split(10_000, wallet=4_000, bank=90_000,
                            clean_balance=4_000)
    assert covered["clean_shortfall"] == 0 and covered["affordable"]


# ── generated district imagery ──────────────────────────────────

def _svg(**over):
    kw = dict(tenant=T, district_id="victoria-island",
              district_name="Victoria Island", tier="prime",
              available=3, supply=12, theme="neon",
              season="festival", zones=["residential"])
    kw.update(over)
    return district_header_svg(**kw)


def test_svg_deterministic_and_input_sensitive():
    a, b = _svg(), _svg()
    assert a["svg"] == b["svg"] and a["sha256"] == b["sha256"]
    assert a["sha256"] == hashlib.sha256(
        a["svg"].encode()).hexdigest()
    for changed in ({"district_id": "lekki",
                     "district_name": "Lekki"},
                    {"season": "winter"}, {"theme": "royal"},
                    {"theme": "lagos_pop"}, {"tenant": T2},
                    {"available": 2}, {"tier": "frontier"}):
        assert _svg(**changed)["sha256"] != a["sha256"], changed


def test_svg_is_valid_xml_with_badge_plot_map_and_alt():
    header = _svg()
    root = ET.fromstring(header["svg"])  # parses, no broken markup
    assert root.tag.endswith("svg")
    assert "Left 3/12" in header["svg"]
    assert "Victoria Island" in header["alt_text"]
    assert "Left 3/12" in header["alt_text"]
    # wave 51: header is SVG, card packet rasterizes (atelier)
    assert "needs_rasterize" not in header
    assert header["raster_status"] == \
        "svg_header_card_packet_rasterizes"
    assert header["data_uri"].startswith(
        "data:image/svg+xml;base64,")
    # plot map: 9 sold cells filled + 3 available outlined
    assert header["svg"].count("height='44'") == 12


def test_svg_sold_out_stamp_and_aggregation():
    out = _svg(available=0)
    assert "SOLD OUT" in out["svg"] and "Left 0/12" in \
        out["alt_text"] or "Sold out" in out["alt_text"]
    big = _svg(available=40, supply=100)
    assert "aggregated" in big["svg"]
    assert big["svg"].count("height='44'") == 60
    # never paints sold-out while plots remain
    nearly = _svg(available=1, supply=100)
    assert "SOLD OUT" not in nearly["svg"]


def test_svg_escapes_district_name_and_rejects_bad_theme():
    evil = _svg(district_name="<script>alert(1)</script>")
    assert "<script>" not in evil["svg"]
    assert "&lt;script&gt;" in evil["svg"]
    ET.fromstring(evil["svg"])
    with pytest.raises(ValueError):
        _svg(theme="not-a-theme")
    # theme aliases resolve to Stephanie's three
    assert _svg(theme="Neon Empire")["theme"] == "neon"
    assert _svg(theme="Lagos Pop")["theme"] == "lagos_pop"
    assert _svg(theme="Royal Ledger")["theme"] == "royal"
    # unknown season degrades to neutral, never crashes the card
    assert _svg(season="monsoon-ish")["season"] == "neutral"


def test_every_theme_and_season_renders():
    for theme in ("neon", "royal", "lagos_pop"):
        for season in ("spring", "summer", "autumn", "winter",
                       "rainy", "dry", "festival", "neutral"):
            header = _svg(theme=theme, season=season)
            ET.fromstring(header["svg"])
            assert header["theme"] == theme


# ── caption: unicode typography, You: vs List: ──────────────────

def test_caption_unicode_header_you_vs_list_and_plain_twin():
    c = card(holdings_in_district=4, holdings_total=4,
             total_supply=100, wallet=3_000, bank=90_000)
    caption = c["caption"]
    assert "VICTORIA ISLAND" not in caption  # styled, not plain
    assert "Victoria Island" in caption      # plain twin line
    assert "Left 3/12" in caption
    assert "List: ✦10,200" in caption
    assert caption.count("You: ✦") == 1
    assert c["pricing"]["you_total"] > c["pricing"]["list_total"]
    assert "anti-monopoly" in caption
    assert "you hold 4/12" in caption
    assert "auto bank fallback" in caption
    assert "wallet" in caption and "bank" in caption
    # plain twin carries every fact without styled glyphs
    assert "You: ✦" in c["plain_text"]
    assert "Left 3/12" in c["plain_text"]
    assert audit_land_card(c)["ok"], audit_land_card(c)


def test_caption_newcomer_says_no_surcharge():
    c = card()
    assert "List: ✦10,200" in c["caption"]
    assert "You: ✦10,200" in c["caption"]
    assert "no surcharge" in c["caption"]
    assert "bank untouched" in c["caption"]


@pytest.mark.parametrize("theme", ["neon", "royal", "lagos_pop"])
def test_each_theme_wears_its_own_font(theme):
    c = card(theme=theme)
    assert c["theme"] == theme
    assert c["theme_display"] in c["caption"]
    assert "VICTORIA ISLAND" not in c["caption"]


# ── packets, buttons, fake legs ─────────────────────────────────

def test_packets_all_surfaces_buttons_within_budgets():
    c = card(wallet=3_000, bank=90_000,
             holdings_in_district=4, total_supply=100)
    wa, tg, numbered = (c["packets"]["whatsapp"],
                        c["packets"]["telegram"],
                        c["packets"]["numbered"])
    assert wa["kind"] == "image_buttons"
    # wave 51: photo leg is the atelier render, header SVG apart
    assert wa["image"]["sha256"] == c["image"]["sha256"]
    assert wa["image"]["fingerprint"] == \
        c["card_art"]["fingerprint"]
    assert "needs_rasterize" not in wa["image"]
    assert wa["buttons"]["kind"] in ("buttons", "list")
    assert len(c["buttons"]) <= 3  # WA reply-button budget
    buy = c["buttons"][0]
    assert "wallet+bank" in buy["label"]
    assert "bank" in buy["hint"]  # split named on the button too
    for row in tg["reply_markup"]:
        for btn in row:
            assert len(btn["callback_data"].encode()) <= 64
    assert "1. " in numbered["text"]
    assert "Left 3/12" in numbered["text"]
    assert wa["numbered_fallback"] == numbered["text"]


def test_parse_reply_tap_number_label_and_ordinary_chat():
    c = card()
    buy_id = c["buttons"][0]["id"]
    assert parse_land_card_reply(f"arena:{buy_id}", c)["intent"] \
        == "buy"
    assert parse_land_card_reply("1", c)["intent"] == "buy"
    assert parse_land_card_reply(c["buttons"][1]["label"], c)[
        "intent"] == "districts"
    assert parse_land_card_reply("hello everyone", c) is None
    assert parse_land_card_reply("9", c) is None
    assert parse_land_card_reply("", c) is None


def test_sold_out_card_offers_alternatives_not_buy():
    c = card(district={**DISTRICT, "available": 0},
             list_prices=[])
    assert c["status"] == "sold_out"
    assert "SOLD OUT" in c["caption"]
    intents = [v["intent"] for v in c["action_map"].values()]
    assert "buy" not in intents
    assert "listings" in intents and "blackmarket" in intents
    assert settlement_legs(c) == []
    assert audit_land_card(c)["ok"]


def test_unaffordable_card_has_no_buy_button():
    c = card(wallet=100, bank=200)
    assert c["status"] == "insufficient_funds"
    assert "still short" in c["caption"]
    intents = [v["intent"] for v in c["action_map"].values()]
    assert "buy" not in intents and "withdraw" in intents
    off = card(wallet=100, bank=90_000, allow_bank_fallback=False)
    assert off["status"] == "wallet_short_bank_available"
    assert "fallback is off" in off["caption"]


def test_asking_for_more_than_left_quotes_all_left_loudly():
    c = card(list_prices=[10_000, 10_500, 11_000, 11_500],
             requested_count=4, wallet=90_000)
    assert c["quoted_count"] == 3
    assert c["status"] == "quoted_all_left"
    assert any("asked for 4" in d for d in c["disclosures"])
    assert "Buy all 3 left" in c["buttons"][0]["label"]


def test_settlement_legs_plan_bank_first_and_sum_to_you():
    c = card(wallet=3_000, bank=90_000, holdings_in_district=4,
             total_supply=100)
    legs = settlement_legs(c)
    assert legs[0]["leg"] == "bank_withdraw"
    assert legs[0]["amount"] == c["payment"]["bank_leg"]
    assert legs[0]["disclosed"] is True
    paid = sum(l["amount"] for l in legs
               if l["leg"] != "bank_withdraw")
    assert paid == c["pricing"]["you_total"]
    assert all(l["op_id"].startswith(c["quote_id"])
               for l in legs)
    assert audit_land_card(c)["checks"]["legs_sum_to_you_total"]


def test_fake_transport_legs_dedupe_per_surface_member_quote():
    transport = FakeLandCardTransport()
    c = card()
    receipts = deliver_land_card(c, transport)
    assert [r["surface"] for r in receipts] == [
        "whatsapp", "telegram", "numbered"]
    assert all(r["ok"] and not r["duplicate"] for r in receipts)
    again = deliver_land_card(c, transport)
    assert all(r["duplicate"] for r in again)
    assert len(transport.legs) == 3  # replay recorded nothing new
    # a re-priced quote is a new leg; another member too
    repriced = card(list_prices=[12_000])
    assert repriced["quote_id"] != c["quote_id"]
    deliver_land_card(repriced, transport,
                      surfaces=("whatsapp",))
    assert len(transport.legs) == 4
    bad = deliver_land_card(c, transport, surfaces=("sms",))
    assert bad[0]["ok"] is False


def test_quote_id_stable_for_same_inputs_only():
    assert card()["quote_id"] == card()["quote_id"]
    assert card(member="bola")["quote_id"] != card()["quote_id"]
    assert card(tenant=T2)["quote_id"] != card()["quote_id"]


# ── read-only land.py integration ───────────────────────────────

@pytest.fixture()
def office(tmp_path):
    return LandOffice(GroupEconomy(tmp_path / "econ"),
                      data_dir=tmp_path / "arena")


def fund(office, member="ada", amount=2_000_000, tenant=T):
    office.economy.verify_member(tenant, member)
    office.economy.wager_credit(
        tenant, member, amount, "seed", now=DAY,
        op_id=f"seed:{tenant}:{member}:{amount}")


def test_office_card_priced_by_land_py_read_only(office, tmp_path):
    fund(office)
    office.economy.bank_deposit(T, "ada", 500_000, now=DAY,
                                op_id="bank-seed")
    wallet_before = office.economy.balance(T, "ada")
    bank_before = office.economy.bank_balance(T, "ada")
    state_files = {p: hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in (tmp_path / "arena").rglob("*.json")}
    c = quote_from_land_office(office, T, "ada", "harbourfront",
                               1, theme="royal", season="autumn",
                               now=DAY)
    assert c["ok"] and c["status"] == "ok"
    live = office.quote_buy(T, "ada", "harbourfront", 1, now=DAY)
    assert c["pricing"]["subtotal"] == live["subtotal"]
    assert c["pricing"]["list_total"] == live["total"]
    assert c["pricing"]["you_total"] == live["total"]  # newcomer
    assert c["scarcity"]["label"] == "Left 12/12"
    assert c["theme"] == "royal" and c["season"] == "autumn"
    assert c["source"] == "land_office_read_only"
    # read-only: balances and land state byte-identical
    assert office.economy.balance(T, "ada") == wallet_before
    assert office.economy.bank_balance(T, "ada") == bank_before
    assert {p: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (tmp_path / "arena").rglob("*.json")} == \
        state_files
    assert audit_land_card(c)["ok"]


def test_office_holdings_escalate_you_price(office):
    fund(office)
    bought = office.buy_plot(T, "ada", "harbourfront", 4, now=DAY,
                             op_id="buy-4")
    assert bought["ok"], bought
    c = quote_from_land_office(office, T, "ada", "harbourfront",
                               1, theme="neon", season="winter",
                               now=DAY)
    assert c["scarcity"]["label"] == "Left 8/12"
    assert c["pricing"]["holdings_in_district"] == 4
    assert c["pricing"]["you_total"] > c["pricing"]["list_total"]
    assert "You:" in c["caption"] and "List:" in c["caption"]
    assert "anti-monopoly" in c["caption"]


def test_office_bank_fallback_split_from_real_balances(office):
    fund(office, amount=100_000)
    office.economy.bank_deposit(T, "ada", 95_000, now=DAY,
                                op_id="bank-most")
    # wallet now 5,000; a prime plot costs far more
    c = quote_from_land_office(office, T, "ada", "harbourfront",
                               1, theme="lagos_pop",
                               season="dry", now=DAY)
    assert c["payment"]["wallet"] == 5_000
    assert c["payment"]["fallback_triggered"]
    assert c["payment"]["wallet_leg"] == 5_000
    assert c["payment"]["bank_leg"] == \
        c["pricing"]["you_total"] - 5_000
    assert "auto bank fallback" in c["caption"]
    assert c["settlement_legs"][0]["leg"] == "bank_withdraw"


def test_office_sold_out_and_quoted_all_left(office):
    fund(office)
    fund(office, member="bola")
    office.configure(
        T, "boss", "group_owner",
        {"land": {"districts": [{
            "name": "Testville", "tier": "frontier", "plots": 3,
            "zones": ["residential"]}]}},
        now=DAY, op_id="cfg-tiny")
    assert office.buy_plot(T, "bola", "testville", 2, now=DAY,
                           op_id="bola-2")["ok"]
    greedy = quote_from_land_office(office, T, "ada", "testville",
                                    3, theme="neon",
                                    season="neutral", now=DAY)
    assert greedy["status"] == "quoted_all_left"
    assert greedy["quoted_count"] == 1
    assert greedy["scarcity"]["label"] == "Left 1/3"
    assert office.buy_plot(T, "bola", "testville", 1, now=DAY,
                           op_id="bola-3")["ok"]
    out = quote_from_land_office(office, T, "ada", "testville",
                                 1, theme="neon",
                                 season="neutral", now=DAY)
    assert out["status"] == "sold_out"
    assert "SOLD OUT" in out["caption"]
    assert "SOLD OUT" in out["header"]["svg"]
    intents = [v["intent"] for v in out["action_map"].values()]
    assert "buy" not in intents


def test_office_unknown_district_refuses_without_card(office):
    fund(office)
    result = quote_from_land_office(office, T, "ada", "atlantis",
                                    1, now=DAY)
    assert result["ok"] is False
    assert result["reason"] == "unknown_district"
    assert result["card"] is None
    assert "harbourfront" in result["districts"]


def test_office_defaults_theme_rotation_and_season(office):
    fund(office)
    c = quote_from_land_office(office, T, "ada", "old-town", 1,
                               now=DAY)
    assert c["theme"] in ("neon", "royal", "lagos_pop")
    assert c["season"] == "winter"  # 2026-01-01, tenant-local
    # tenant isolation: another tenant, another quote identity
    fund(office, tenant=T2)
    other = quote_from_land_office(office, T2, "ada", "old-town",
                                   1, now=DAY)
    assert other["quote_id"] != c["quote_id"]
    assert other["tenant"] == T2
