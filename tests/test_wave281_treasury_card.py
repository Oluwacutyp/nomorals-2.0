"""Wave 281 Treasury Card: wallet text+image card, quick
actions carrying leaf args, plain words, TG/WA/numbered
parity, exactly-once deposit-all, no phone numbers, tenant
fail-closed, corrupt named never emptied.

Fake legs only; isolated tmp dirs; synthetic members.
"""
import json
import re
from datetime import date, datetime, timezone

import pytest

from nomorals.arena import QUICK_ACTIONS, PLAIN_HINTS
from nomorals.arena.binding import classify_arena_verb
from nomorals.arena.commands import (
    dispatch, dispatch_menu_reply, parse_command_text)
from nomorals.arena.engine import Arena, ArenaError
from nomorals.arena.menus import build_menu, render_telegram, \
    render_whatsapp
from nomorals.arena.treasury_card import (
    TreasuryCardError, build_treasury_packet, core_snapshot,
    living_wallet_state, scrub_display)

T = "whatsapp:arena-a"
T2 = "telegram:arena-b"
DAY = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
PHONE = re.compile(r"\+?\d[\d\s().-]{6,}\d")


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


def fund(arena, tenant, member, amount, op="fund-1"):
    arena.economy.verify_member(tenant, member)
    assert arena.economy.award(
        tenant, member, amount, "test fund", ref="test",
        now=DAY, op_id=op) is not None


def test_wallet_card_text_image_quick_actions(arena):
    fund(arena, T, "alice", 5000)
    out = dispatch(arena, T, "alice", "arena_wallet", (),
                   now=DAY, op_id="w1")
    assert out["ok"], out
    reply = out["reply"]
    for needle in ("Treasury Card", "Net worth", "Bank vault",
                   "Crypto / FX / stocks", "heat",
                   "Deposit all", "Crypto desk", "Stocks",
                   "Board", "Say: work"):
        assert needle in reply, needle
    packet = out["result"]["treasury_card"]
    assert packet["image"]["format"] in ("png", "svg")
    assert packet["svg"].startswith("<svg")
    assert packet["alt_text"]
    assert set(packet["legs"]) == {"whatsapp", "telegram",
                                   "numbered"}
    wa_ids = [r["id"] for r in packet["legs"]["whatsapp"]["rows"]]
    tg_ids = [b["callback_data"]
              for row in packet["legs"]["telegram"]
              ["reply_markup"]["inline_keyboard"] for b in row]
    assert wa_ids == tg_ids == [f"arena:{a['id']}"
                                for a in QUICK_ACTIONS]
    # native menu legs ride the same result (TG keyboard, WA list)
    assert out["result"]["telegram"]["kind"] == "inline_keyboard"
    assert out["result"]["whatsapp"]["kind"] == "list"
    assert out["result"]["actions"][:len(QUICK_ACTIONS)] == [
        a["id"] for a in QUICK_ACTIONS]


def test_deposit_all_tap_exactly_once(arena):
    fund(arena, T, "alice", 5000)
    dispatch(arena, T, "alice", "arena_wallet", (),
             now=DAY, op_id="w1")
    first = dispatch_menu_reply(arena, T, "alice", "1",
                                now=DAY, op_id="tap-1")
    assert first["ok"] and first["command"] == "arena_deposit"
    assert first["result"]["amount"] == 5000
    # same message id redelivered: nothing moves twice
    again = dispatch_menu_reply(arena, T, "alice", "1",
                                now=DAY, op_id="tap-1")
    wallet = arena.wallet(T, "alice", now=DAY)
    assert wallet["bank"] == 5000 and wallet["wallet"] == 0
    assert not again["ok"] or again["result"].get("duplicate")


def test_crypto_and_stocks_desks_filter(arena):
    fund(arena, T, "alice", 1000)
    dispatch(arena, T, "alice", "arena_wallet", (),
             now=DAY, op_id="w1")
    crypto = dispatch_menu_reply(arena, T, "alice", "2",
                                 now=DAY, op_id="tap-c")
    assert crypto["ok"]
    assert {a["market"] for a in crypto["result"]["assets"]} \
        == {"crypto"}
    assert "Crypto desk" in crypto["reply"]
    dispatch(arena, T, "alice", "arena_wallet", (),
             now=DAY, op_id="w2")
    stocks = dispatch_menu_reply(arena, T, "alice", "3",
                                 now=DAY, op_id="tap-s")
    assert {a["market"] for a in stocks["result"]["assets"]} \
        == {"stocks"}


def test_plain_words_and_hints_resolve():
    assert parse_command_text("crypto")["args"] == ["crypto"]
    assert parse_command_text("fx")["args"] == ["forex"]
    assert parse_command_text("stocks")["command"] \
        == "arena_markets"
    assert parse_command_text("deposit all")["command"] \
        == "arena_deposit"
    for hint in PLAIN_HINTS:
        head = hint.split()[0]
        assert parse_command_text(hint) is not None \
            or classify_arena_verb(
                hint.replace(" ", "_")) is not None, hint


def test_net_worth_includes_holdings_and_property(arena):
    fund(arena, T, "alice", 100000)
    bought = dispatch(arena, T, "alice", "arena_buy",
                      ("DVN", "2"), now=DAY, op_id="buy-1")
    assert bought["ok"], bought
    prop = dispatch(arena, T, "alice", "arena_property",
                    ("buy", "studio"), now=DAY, op_id="prop-1")
    assert prop["ok"], prop
    wallet = arena.wallet(T, "alice", now=DAY)
    assert wallet["properties_value"] == 800
    assert wallet["rent_per_day"] == 25
    assert wallet["upkeep_per_day"] == 3
    assert wallet["markets_value"] > 0
    assert wallet["net_worth"] == pytest.approx(
        wallet["wallet"] + wallet["bank"]
        + wallet["markets_value"] + 800, abs=1)
    assert wallet["season"] is not None
    assert wallet["tax_rate_pct"] is not None


def test_no_phone_numbers_anywhere(arena):
    member = "2348012345678@s.whatsapp.net"
    fund(arena, T, member, 7000)
    out = arena.treasury_packet(
        T, member, now=DAY,
        display_name="Call +234 801 234 5678 now")
    blob = json.dumps(out, default=str)
    assert "2348012345678" not in blob
    assert "801 234" not in blob
    assert "@s.whatsapp.net" not in blob
    assert scrub_display("+2348012345678") == "Citizen"
    assert scrub_display("Ada Lovelace") == "Ada Lovelace"


def test_tenant_fail_closed_and_isolation(arena):
    fund(arena, T, "alice", 5000)
    fund(arena, T2, "alice", 900, op="fund-2")
    assert arena.wallet(T, "alice", now=DAY)["wallet"] == 5000
    assert arena.wallet(T2, "alice", now=DAY)["wallet"] == 900
    with pytest.raises(TreasuryCardError):
        core_snapshot("not-a-tenant", "alice",
                      {"ok": True, "clean": 1, "dirty": 0,
                       "bank": 0, "wallet": 1})
    with pytest.raises(Exception):
        arena.wallet("bogus", "alice", now=DAY)


def test_corrupt_section_named_never_emptied(arena):
    with pytest.raises(TreasuryCardError, match="bank_vault"):
        core_snapshot(T, "alice",
                      {"ok": True, "clean": 10, "dirty": 0,
                       "bank": "lots", "wallet": 10})
    with pytest.raises(TreasuryCardError, match="wallet_clean"):
        core_snapshot(T, "alice",
                      {"ok": True, "clean": -5, "dirty": 0,
                       "bank": 0, "wallet": 0})
    # corrupt arena state file: named error, file untouched
    fund(arena, T, "alice", 100)
    path = arena._path(T)
    arena.wallet(T, "alice", now=DAY)
    dispatch(arena, T, "alice", "arena_wallet", (),
             now=DAY, op_id="w9")
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ArenaError, match="unreadable"):
        arena.wallet(T, "alice", now=DAY)
    assert path.read_text(encoding="utf-8") == "{not json"


def test_living_state_generated_not_preset(arena):
    fund(arena, T, "alice", 5000)
    snap = arena.wallet(T, "alice", now=DAY)["treasury"]
    states = [living_wallet_state(
        snap, day=date(2026, 1, d), theme="neon",
        season_name="Season 3") for d in range(1, 15)]
    assert len({s["headline"] + s["mood"] for s in states}) > 1
    same = living_wallet_state(snap, day=date(2026, 1, 5),
                               theme="neon",
                               season_name="Season 3")
    assert same == states[4]
    # state drives next moves: clean money -> deposit all
    assert states[0]["next_moves"][0]["plain"] == "deposit all"
    # themes rotate in the packet identity
    displays = set()
    for theme in ("neon", "royal", "lagos_pop"):
        packet = build_treasury_packet(
            snap, day=date(2026, 1, 5), theme=theme,
            theme_display=theme)
        assert packet["living"]["theme"] == theme
        displays.add(packet["svg"][:400])
    assert len(displays) == 3


def test_wallet_menu_wa_tg_numbered_parity():
    # Economy-gaps: FX desk joined the quick actions, so the
    # wallet menu is 11 actions and paginates — parity is per
    # page (WA/TG/numbered walk identical pages, no omission),
    # not a 10-action truncation.
    from nomorals.arena.menu_pagination import paginate_menu
    menu = build_menu("wallet", {})
    assert "fx_desk" in menu.action_ids()
    paged = paginate_menu(menu)
    assert paged.paginated
    seen = []
    for page in paged.pages:
        wa = render_whatsapp(page.menu)
        tg = render_telegram(page.menu)
        assert wa["omitted"] == [] and tg["omitted"] == []
        tg_ids = [b["callback_data"] for row in tg["keyboard"]
                  for b in row]
        assert tg_ids == [f"arena:{a.id}"
                          for a in page.menu.actions]
        assert all(len(i.encode()) <= 47 for i in tg_ids)
        seen += list(page.action_ids)
    assert seen == menu.action_ids()
    deposit = menu.actions[0]
    assert deposit.id == "deposit_all"
    assert deposit.args == ("all",)
