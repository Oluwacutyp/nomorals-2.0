"""Wave 50 design: Card Atelier generated card art.

SVG spec -> PNG via Pillow, three rotating themes, typography
pairing applied, WCAG audit, alt text, WA/TG/numbered packets,
fake legs only.  No network, no sends, no shared registry edits.
"""
import base64
import hashlib
from datetime import date

import pytest

from nomorals.designux.card_atelier import (
    CARD_KINDS,
    CardArtError,
    FakeCardArtTransport,
    atelier_integrator_bundle,
    audit_card_art,
    build_card_packet,
    cache_stats,
    card_art_for_day,
    clear_cache,
    deliver_card_art,
    land_card_art,
    pillow_status,
    render_png,
    render_svg,
    rich_list_card_art,
    scrub_name,
    tournament_card_art,
)
from nomorals.designux.typography import plain

LAND = {"name": "Victoria Island", "tier": "prime",
        "plots_total": 40, "plots_sold": 31, "list_price": 50000,
        "your_price": 62000, "duty_note": "18% anti-monopoly"}
RICH = [{"name": "Ada", "net_worth": 900000, "land_count": 12,
         "badges": ["PRES", "GOV"], "movement": 2},
        {"name": "Bola", "net_worth": 700000, "land_count": 8,
         "movement": -1},
        {"name": "Chidi", "net_worth": 700000, "land_count": 5}]
CUP = {"name": "Empire Cup", "prize_pool": 250000,
       "champion": "Ada",
       "rounds": [{"name": "Semi", "matches": [
           {"a": "Ada", "b": "Bola", "winner": "Ada",
            "score": "3-1"},
           {"a": "Chidi", "b": "Dara", "winner": "Dara",
            "score": "2-0"}]},
           {"name": "Final", "matches": [
               {"a": "Ada", "b": "Dara", "winner": "Ada",
                "score": "3-2"}]}]}
BUILDERS = {"land": lambda **kw: land_card_art(LAND, **kw),
            "rich_list": lambda **kw: rich_list_card_art(RICH, **kw),
            "tournament": lambda **kw: tournament_card_art(CUP, **kw)}


@pytest.fixture(autouse=True)
def _fresh_cache():
    clear_cache()
    yield
    clear_cache()


@pytest.mark.parametrize("kind", CARD_KINDS)
@pytest.mark.parametrize("theme", ["neon", "royal", "lagos_pop"])
def test_every_kind_every_theme_audits_clean(kind, theme):
    spec = BUILDERS[kind](theme=theme)
    audit = audit_card_art(spec, png=render_png(spec))
    assert audit["ok"], audit["findings"]
    assert audit["min_ratio"] >= 3.0
    assert spec.display in spec.alt_text
    assert spec.width == 1080 and spec.height > 600


@pytest.mark.parametrize("kind", CARD_KINDS)
def test_png_is_real_deterministic_and_matches_packet(kind):
    if not pillow_status()["available"]:
        pytest.skip("Pillow unavailable in this environment")
    spec = BUILDERS[kind](theme="neon")
    png1, png2 = render_png(spec), render_png(
        BUILDERS[kind](theme="neon"))
    assert png1[:8] == b"\x89PNG\r\n\x1a\n"
    assert hashlib.sha256(png1).hexdigest() == \
        hashlib.sha256(png2).hexdigest()
    packet = build_card_packet(spec)
    assert packet["raster_status"] == "png_ready"
    assert base64.b64decode(packet["image"]["b64"]) == png1
    assert packet["image"]["sha256"] == \
        hashlib.sha256(png1).hexdigest()


def test_svg_and_png_come_from_one_scene():
    spec = land_card_art(LAND, theme="royal")
    svg = render_svg(spec)
    assert svg.startswith("<svg") and "role='img'" in svg
    assert spec.alt_text.split(".")[0] in svg
    assert "Victoria Island Land" in svg
    # same scene -> same fingerprint; a changed fact changes it
    assert land_card_art(LAND, theme="royal").fingerprint == \
        spec.fingerprint
    changed = land_card_art({**LAND, "plots_sold": 32}, theme="royal")
    assert changed.fingerprint != spec.fingerprint


def test_typography_pairing_applied_caption_and_stacks():
    spec = rich_list_card_art(RICH, theme="royal")
    typ = spec.typography
    assert typ["header"] and typ["body"] and typ["accent"]
    assert typ["numeric"] == "monospace"
    assert all(typ["stacks"][r] for r in
               ("header", "body", "accent", "numeric"))
    head = spec.caption.split("\n")[0]
    assert "rich list" in plain(head).lower()      # styled, readable
    assert "900,000" in spec.caption               # money stays plain
    assert spec.plain_caption.split("\n")[0] == "Rich List"
    svg = render_svg(spec)
    assert typ["stacks"]["header"].split(",")[0] in svg


def test_accessible_pairing_raises_floors():
    spec = tournament_card_art(CUP, theme="neon", accessible=True)
    assert spec.typography["accessible"] is True
    assert audit_card_art(spec)["ok"]


def test_rotation_decides_when_theme_is_none():
    spec = card_art_for_day("land", LAND, tenant="group-1",
                            day=date(2026, 12, 24))
    assert spec.theme in ("neon", "royal", "lagos_pop")
    again = card_art_for_day("land", LAND, tenant="group-1",
                             day=date(2026, 12, 24))
    assert again.theme == spec.theme
    assert again.fingerprint == spec.fingerprint
    with pytest.raises(CardArtError):
        card_art_for_day("poster", LAND)


def test_land_scarcity_bands_and_sold_out_buttons():
    sold_out = land_card_art({**LAND, "plots_sold": 40},
                             theme="neon")
    assert "sold out" in sold_out.alt_text
    assert all(bid != "arena_land_buy" for bid, _ in sold_out.buttons)
    open_card = land_card_art({**LAND, "plots_sold": 2}, theme="neon")
    assert "open" in open_card.alt_text
    assert ("arena_land_buy", "Buy a plot") in open_card.buttons


def test_rich_list_ranking_ties_cap_and_movement_words():
    many = [{"name": f"T{i}", "net_worth": 1000 - i}
            for i in range(14)]
    spec = rich_list_card_art(many, theme="lagos_pop")
    assert "showing top 10 of 14" in spec.plain_caption
    tied = rich_list_card_art(RICH, theme="neon")
    assert "#2 Bola" in tied.alt_text and "#2 Chidi" in tied.alt_text
    assert "up 2" in tied.alt_text and "down 1" in tied.alt_text
    assert "NEW" in tied.alt_text          # no invented arrow
    with pytest.raises(CardArtError):
        rich_list_card_art([], theme="neon")


def test_tournament_undecided_is_to_play_never_invented():
    open_cup = {"name": "Open Cup", "rounds": [
        {"name": "Final", "matches": [{"a": "Ada", "b": "Bola"}]}]}
    spec = tournament_card_art(open_cup, theme="royal")
    assert "to play" in spec.alt_text
    assert "Champion" not in spec.alt_text
    with pytest.raises(CardArtError):
        tournament_card_art({"name": "Empty", "rounds": []})


def test_privacy_phones_never_reach_any_surface():
    spec = rich_list_card_art(
        [{"name": "+234 801 234 5678", "net_worth": 5},
         {"name": "Ada +2348012345678", "net_worth": 4}],
        theme="neon")
    packet = build_card_packet(spec)
    blob = packet["svg"] + packet["caption"] + packet["alt_text"]
    assert "801" not in blob and "234" not in blob
    assert "Anonymous Tycoon" in spec.alt_text
    assert scrub_name("123@s.whatsapp.net") == "Anonymous"


def test_packets_wa_tg_numbered_shapes_and_caps():
    spec = land_card_art(LAND, theme="neon")
    packet = build_card_packet(spec)
    wa, tg, num = (packet["legs"]["whatsapp"],
                   packet["legs"]["telegram"],
                   packet["legs"]["numbered"])
    assert wa["kind"] == "image" and len(wa["buttons"]) <= 3
    assert wa["image"]["alt_text"] == spec.alt_text
    assert tg["kind"] == "photo"
    for row in tg["reply_markup"]["inline_keyboard"]:
        for btn in row:
            assert len(btn["callback_data"].encode()) <= 64
    assert "1. Buy a plot" in num["text"]
    many = land_card_art(LAND, theme="neon", buttons=[
        (f"act_{i}", f"Action {i}") for i in range(6)])
    leg = build_card_packet(many)["legs"]["whatsapp"]
    assert leg["kind"] == "image_list" and len(leg["rows"]) == 6
    with pytest.raises(CardArtError):
        build_card_packet(spec, channels=("sms",))


def test_fake_legs_dedupe_pending_and_failed():
    packet = build_card_packet(land_card_art(LAND, theme="neon"))
    transport = FakeCardArtTransport()
    legs = deliver_card_art(packet, transport, recipient="g1")
    assert [leg["status"] for leg in legs] == ["sent"] * 3
    again = deliver_card_art(packet, transport, recipient="g1")
    assert [leg["status"] for leg in again] == ["deduped"] * 3
    assert len(transport.legs) == 3
    pending = deliver_card_art(packet, None)
    assert all(leg["status"] == "pending" for leg in pending)
    failing = FakeCardArtTransport(fail=("telegram",))
    legs = deliver_card_art(packet, failing, recipient="g2")
    by_channel = {leg["channel"]: leg["status"] for leg in legs}
    assert by_channel == {"whatsapp": "sent", "telegram": "failed",
                          "numbered": "sent"}


def test_cache_hits_and_bundle():
    spec = land_card_art(LAND, theme="neon")
    render_svg(spec)
    render_svg(spec)
    stats = cache_stats()
    assert stats["hits"] >= 1 and stats["entries"] >= 1
    bundle = atelier_integrator_bundle()
    assert bundle["kinds"] == list(CARD_KINDS)
    assert bundle["themes"] == ["neon", "royal", "lagos_pop"]
    assert bundle["pillow"]["available"] == \
        pillow_status()["available"]
