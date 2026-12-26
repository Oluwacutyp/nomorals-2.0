"""Wave 47 Rich List card: generated SVG leaderboard (Neon/Royal/
Lagos Pop), PASS/ARCHITECT/GOV/PRES badges, land counts, FX
conversion, rank movement, Slots/Dice/Sportsbook buttons,
WA/TG/numbered packets with fake legs, and the privacy law —
display names only, phone numbers never rendered.  No network."""
import base64
import hashlib
import json
import xml.etree.ElementTree as ET
from decimal import Decimal
from types import SimpleNamespace

import pytest

from nomorals.arena.rich_list import (
    BADGE_CODES,
    RICH_LIST_ACTIONS,
    RichListError,
    audit_rich_list,
    build_rich_list_packet,
    catalog_entries,
    control_entries,
    convert_net_worth,
    deliver_rich_list_packet,
    derive_badges,
    handle_rich_list_button,
    land_count_of,
    normalize_fx,
    parse_rich_list_reply,
    rank_entries,
    redact_phones,
    render_rich_list_svg,
    rich_list_integrator_bundle,
    rich_list_parity_cells,
    safe_display_name,
)

NOW = 1767225600.0  # 2026-01-01 UTC
PHONE = "2348012345678"

ENTRIES = [
    {"display_name": "Adaeze", "member": f"{PHONE}@s.whatsapp.net",
     "phone": f"+{PHONE}", "net_worth": 2_500_000,
     "land": {"districts": {"Victoria Island": 4, "Lekki": 3}},
     "buildings": 5, "office": "president",
     "pass_tier": "executive", "previous_rank": 3,
     "prev_net_worth": 2_000_000},
    {"display_name": "Bola", "member": "bola-id",
     "net_worth": 900_000, "plots": 2, "office": "governor",
     "previous_rank": 1, "prev_net_worth": 1_000_000},
    {"display_name": "Chidi", "member": "chidi-id",
     "net_worth": 900_000, "land_count": 6, "badges": ["architect"]},
    {"member": "2349998887777", "net_worth": 50_000},
]


def _packet(**kw):
    kw.setdefault("now", NOW)
    return build_rich_list_packet(ENTRIES, tenant="whatsapp:arena-a",
                               edition=7, world_name="Empire", **kw)


# ── badges ───────────────────────────────────────────────────────

def test_badge_derivation_all_four_and_order():
    badges = derive_badges(ENTRIES[0], now=NOW)
    assert [b["code"] for b in badges] == list(BADGE_CODES)
    assert badges[0]["detail"] == "Executive"
    assert badges[1]["detail"] == "5 buildings"
    # presidency is a government office: PRES carries GOV too
    assert {b["code"] for b in badges} == set(BADGE_CODES)


def test_badge_rules_expired_pass_architect_threshold_gov():
    assert derive_badges({"pass_tier": "free"}, now=NOW) == []
    assert derive_badges(
        {"pass": {"tier": "plus", "expires_at": NOW - 1}},
        now=NOW) == []
    assert [b["code"] for b in derive_badges(
        {"pass": {"tier": "plus", "expires_at": NOW + 60}},
        now=NOW)] == ["PASS"]
    assert derive_badges({"buildings": 2}, now=NOW) == []
    assert [b["code"] for b in derive_badges(
        {"buildings": 3}, now=NOW)] == ["ARCHITECT"]
    assert [b["code"] for b in derive_badges(
        {"office": "minister"}, now=NOW)] == ["GOV"]
    assert [b["code"] for b in derive_badges(
        {"badges": ["PRES", "unknown-badge"]}, now=NOW)] == \
        ["GOV", "PRES"]


# ── FX ───────────────────────────────────────────────────────────

def test_fx_conversion_exact_and_spellings():
    fx = normalize_fx({"currency": "USD", "symbol": "$",
                       "sparks_per_unit": 1500})
    assert fx["source"] == "supplied"
    assert fx["label"] == "1 USD = 1,500 sparks"
    assert convert_net_worth(2_500_000, fx) == Decimal("1666.67")
    inverse = normalize_fx({"units_per_spark": 0.001})
    assert inverse["sparks_per_unit"] == 1000.0
    assert normalize_fx()["source"] == "default"
    moved = normalize_fx({"sparks_per_unit": 900},
                         previous={"sparks_per_unit": 1000})
    assert moved["movement_pct"] == 10.0  # sparks strengthened


@pytest.mark.parametrize("bad", [
    {"sparks_per_unit": 0}, {"sparks_per_unit": -5},
    {"rate": "nan"}, {"rate": "inf"}, {"currency": "USD"},
    {"units_per_spark": 0}])
def test_fx_bad_rates_refused_loudly(bad):
    with pytest.raises(RichListError):
        normalize_fx(bad)


# ── land / ranking / movement ────────────────────────────────────

def test_land_count_every_spelling():
    assert land_count_of({"land_count": 3}) == 3
    assert land_count_of({"land": {"districts": {"a": 2, "b": 5}}}) == 7
    assert land_count_of({"properties": [{}, {}, {}]}) == 3
    assert land_count_of({"land": 4}) == 4
    assert land_count_of({"plots": 2, "land_count": 9}) == 9
    assert land_count_of({}) == 0


def test_ranking_ties_movement_and_dedupe():
    rows = rank_entries(ENTRIES + [
        # same person, other JID spelling: merge, never double-rank
        {"display_name": "Adaeze", "member": PHONE,
         "net_worth": 2_400_000, "land_count": 1}],
        fx={"sparks_per_unit": 1000}, now=NOW)
    assert [r["display_name"] for r in rows] == [
        "Adaeze", "Chidi", "Bola", "Anonymous Tycoon"]
    assert [r["rank"] for r in rows] == [1, 2, 2, 4]  # competition
    ada, bola = rows[0], rows[2]
    assert ada["land_count"] == 7 and ada["movement_label"] == "▲2"
    assert ada["net_worth_delta"] == 500_000
    assert ada["net_worth_delta_pct"] == 25.0
    assert bola["movement_label"] == "▼1"
    assert rows[1]["movement_label"] == "NEW"
    assert ada["fx_label"] == "$2.5K"
    assert ada["fx_label_full"] == "$2,500.00"


def test_previous_edition_and_markets_shape():
    previous = {"rich_list": [
        {"member": "bola-id", "net_worth": 800_000, "rank": 1},
        {"member": f"{PHONE}@c.us", "net_worth": 700_000, "rank": 2}]}
    rows = rank_entries({"rich_list": ENTRIES}, previous=previous,
                        now=NOW)
    ada = rows[0]
    assert ada["previous_rank"] == 3  # per-row wins over edition
    bola = next(r for r in rows if r["display_name"] == "Bola")
    assert bola["previous_rank"] == 1
    markets_only = rank_entries(
        {"rich_list": [{"member": "x", "display_name": "Xena",
                     "net_worth": 10_000, "movement": 2_500,
                     "tier": "Merchant 🧾"}]}, now=NOW)
    assert markets_only[0]["net_worth_delta"] == 2_500
    assert markets_only[0]["tier"] == "Merchant 🧾"


# ── privacy ──────────────────────────────────────────────────────

def test_privacy_phones_never_rendered_anywhere():
    packet = _packet(theme="royal")
    blob = json.dumps({k: v for k, v in packet.items()
                       if k != "image"}, default=str)
    for secret in (PHONE, "2349998887777", "bola-id", "chidi-id",
                   "@s.whatsapp.net"):
        assert secret not in blob
        assert secret not in packet["svg"]
    assert packet["privacy"] == {
        "display_names_only": True,
        "phone_numbers_rendered": False,
        "member_keys_rendered": False}
    assert all("member" not in r and "phone" not in r
               for r in packet["rows"])


def test_safe_display_name_redaction():
    assert safe_display_name(
        {"display_name": "Ada +234 801 234 5678"}) == "Ada"
    assert safe_display_name({"display_name": PHONE}) == \
        "Anonymous Tycoon"
    assert safe_display_name({"member": f"{PHONE}@lid"}) == \
        "Anonymous Tycoon"
    assert safe_display_name({"member": "queen-bee"}) == "queen-bee"
    assert PHONE not in redact_phones(f"call {PHONE} now")
    # hand-built rows cannot leak through the renderer either
    svg = render_rich_list_svg(
        [{"rank": 1, "display_name": PHONE, "net_worth": 5,
          "land_count": 0, "share_pct": 100.0, "badges": [],
          "movement_label": "NEW", "fx_label_full": "$0.01",
          "tier": "Hustler", "net_worth_delta": None}],
        fx=normalize_fx(), now=NOW)
    assert PHONE not in svg and "Anonymous Tycoon" in svg


def test_svg_escapes_names():
    packet = build_rich_list_packet(
        [{"display_name": "<script>alert(1)</script>",
          "net_worth": 5}], now=NOW)
    assert "<script>" not in packet["svg"]
    ET.fromstring(packet["svg"])


# ── generated card, three themes ─────────────────────────────────

@pytest.mark.parametrize("theme,display", [
    ("neon", "Neon Empire"), ("Royal", "Royal Ledger"),
    ("LagosPop", "Lagos Pop")])
def test_card_each_theme(theme, display):
    packet = _packet(theme=theme,
                     fx={"sparks_per_unit": 1500},
                     previous_fx={"sparks_per_unit": 1600})
    svg = packet["svg"]
    root = ET.fromstring(svg)
    assert root.attrib["width"] == "1080"
    assert packet["theme_display"] == display
    for needle in ("RICH LIST", "Adaeze", "PASS", "ARCHITECT", "GOV",
                   "PRES", "7 lands", "2,500,000 sparks",
                   "1 USD = 1,500 sparks", "▲2", "Slots", "Dice",
                   "Sportsbook", display):
        assert needle in svg, needle
    image = packet["image"]
    # wave 51: photo leg is the atelier render, flag replaced
    assert "rasterization_required_for_live" not in image
    assert packet["raster_status"] == image["raster_status"]
    assert image["svg_sha256"] == hashlib.sha256(
        svg.encode()).hexdigest()
    if image["format"] == "png":
        assert packet["raster_status"] == "png_ready"
        raw = base64.b64decode(image["b64"])
        assert raw[:8] == b"\x89PNG\r\n\x1a\n"
        assert image["sha256"] == hashlib.sha256(raw).hexdigest()
        assert base64.b64decode(
            image["data_uri"].split(",", 1)[1]) == raw
    else:
        assert packet["raster_status"].startswith(
            "raster_unavailable")


def test_card_deterministic_and_empty_board():
    assert _packet()["svg"] == _packet()["svg"]
    assert _packet()["packet_id"] == _packet()["packet_id"]
    empty = build_rich_list_packet([], now=NOW)
    assert "No tycoons ranked yet" in empty["svg"]
    assert empty["rows"] == [] and empty["totals"]["ranked"] == 0
    ET.fromstring(empty["svg"])


def test_totals_and_caption():
    packet = _packet()
    assert packet["totals"]["land_count"] == 15
    assert packet["totals"]["badge_counts"] == {
        "PASS": 1, "ARCHITECT": 2, "GOV": 2, "PRES": 1}
    assert "[PASS] [ARCHITECT] [GOV] [PRES]" in packet["caption"]
    assert "🏝7" in packet["caption"]


# ── buttons / packets / fake legs ────────────────────────────────

def test_buttons_slots_dice_sportsbook_all_surfaces():
    packet = _packet()
    assert [a["id"] for a in packet["actions"]] == [
        "rich_list_slots", "rich_list_dice", "rich_list_sportsbook"]
    wa = packet["whatsapp"]["buttons"]
    assert wa["kind"] == "buttons" and len(wa["buttons"]) == 3
    assert [b["id"] for b in wa["buttons"]] == [
        "arena:rich_list_slots", "arena:rich_list_dice",
        "arena:rich_list_sportsbook"]
    keyboard = packet["telegram"]["keyboard"]["keyboard"]
    flat = [b for row in keyboard for b in row]
    assert [b["callback_data"] for b in flat] == [
        "arena:rich_list_slots", "arena:rich_list_dice",
        "arena:rich_list_sportsbook"]
    assert all(len(b["callback_data"].encode()) <= 64 for b in flat)
    for label in ("1. 🎰 Slots", "2. 🎲 Dice", "3. 🏟 Sportsbook"):
        assert label in packet["numbered"]


def test_button_resolution_and_dispatch_specs():
    assert parse_rich_list_reply("arena:rich_list_dice") == "rich_list_dice"
    assert parse_rich_list_reply("ix:tok123:rich_list_slots") == \
        "rich_list_slots"
    assert parse_rich_list_reply("Sportsbook") == "rich_list_sportsbook"
    assert parse_rich_list_reply("2") is None  # chat numbers not eaten
    assert parse_rich_list_reply("2", menu_open=True) == "rich_list_dice"
    assert parse_rich_list_reply("hello") is None
    slots = handle_rich_list_button("arena:rich_list_slots")
    assert slots["dispatch"] == {"command": "arena_casino",
                                 "args": ["slots"]}
    book = handle_rich_list_button("arena:rich_list_sportsbook")
    assert book["dispatch"] == {"command": "arena_odds",
                                "args": ["books"]}
    dice = handle_rich_list_button("arena:rich_list_dice")
    assert dice["dispatch"]["command"] == "arena_dice"
    assert dice["target_status"] == "existing"  # dice leaf wired
    assert handle_rich_list_button("arena:checkin")["ok"] is False


class FakeLedger:
    def __init__(self):
        self.claimed = set()

    def claim(self, *, person, event_key, notification_class,
              surface, now=None):
        key = (person, event_key)
        if key in self.claimed:
            return SimpleNamespace(claimed=False, reason="duplicate")
        self.claimed.add(key)
        return SimpleNamespace(claimed=True, reason="claimed")


def test_delivery_fake_legs_pending_failed_exactly_once():
    packet = _packet()
    pending = deliver_rich_list_packet(packet, surface="whatsapp")
    assert pending["status"] == "pending" and not pending["ok"]

    sent = []
    ok = deliver_rich_list_packet(
        packet, surface="telegram",
        transport=lambda surface, leg: sent.append((surface, leg))
        or "msg-1")
    assert ok["status"] == "sent" and ok["message_id"] == "msg-1"
    assert sent[0][0] == "telegram"
    assert sent[0][1]["image"]["sha256"] == packet["image"]["sha256"]

    def boom(surface, leg):
        raise RuntimeError("bridge down")

    failed = deliver_rich_list_packet(packet, transport=boom)
    assert failed["status"] == "failed" and failed["retryable"]

    ledger, calls = FakeLedger(), []
    transport = lambda s, leg: calls.append(s) or "m"
    first = deliver_rich_list_packet(packet, transport=transport,
                                  ledger=ledger)
    second = deliver_rich_list_packet(packet, transport=transport,
                                   ledger=ledger)
    assert first["status"] == "sent"
    assert second["status"] == "duplicate"
    assert calls == ["whatsapp"]  # exactly once
    assert deliver_rich_list_packet(packet, surface="sms")["ok"] is False


# ── integrator surface / audit ───────────────────────────────────

def test_catalog_control_parity_audit():
    catalog = catalog_entries()
    assert [e["name"] for e in catalog] == ["arena_rich_list",
                                            "arena_dice"]
    assert catalog[0]["mutating"] is False
    assert [c["kind"] for c in control_entries()] == [
        "arena_rich_list", "arena_dice"]
    cells = rich_list_parity_cells()
    assert {c["surface"]: c["status"] for c in cells} == {
        "whatsapp": "degraded", "telegram": "degraded",
        "numbered": "works"}
    bundle = rich_list_integrator_bundle()
    assert bundle["shared_registries_edited"] is False
    audit = audit_rich_list()
    assert audit["badges"] == list(BADGE_CODES)
    assert audit["phone_never_rendered"] is True
    assert audit["button_targets"]["rich_list_dice"] == \
        "existing"  # dice leaf wired
    assert "owed" in audit["live_proof"]
    assert [a["id"] for a in RICH_LIST_ACTIONS] == [
        "rich_list_slots", "rich_list_dice", "rich_list_sportsbook"]


def test_negative_net_worth_and_phone_like_edition():
    packet = build_rich_list_packet(
        [{"display_name": "Debtor", "net_worth": -5000,
          "previous_rank": -2}],
        edition=PHONE, now=NOW)
    assert packet["rows"][0]["tier"] == "Hustler 🌱"
    assert packet["rows"][0]["movement_label"] == "NEW"
    assert packet["rows"][0]["fx_label"] == "-$5"
    assert PHONE not in packet["svg"]
    assert PHONE not in packet["caption"]
    assert PHONE not in packet["image"]["filename"]
