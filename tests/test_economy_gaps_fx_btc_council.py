"""Economy gaps: FX wallet button/door, BTC liquidation tick
hook, council-pool spend seam.

Audit findings these pin:
* FX was a deep-door label + plain word only — no Treasury
  Card packet leg, no wallet button, no markets-menu button,
  while sibling desks (crypto/stocks) were tappable.
* ``Arena.check_btc_liquidations`` named itself the tick hook
  but ``run_department_ticks`` never called it: crossed
  positions liquidated only on owner interaction.
* The paycheck-tax council pool was readable
  (``council_pool_status`` / ``arena_council``) with no spend
  door on that slice; the only councilspend governance sat on
  the septorch floor's separate pool.

Fake legs only; isolated tmp dirs; synthetic members.
"""
from datetime import datetime, timezone

import pytest

from nomorals.arena.careers import CareerBook
from nomorals.arena.commands import (
    dispatch, dispatch_menu_reply, parse_command_text)
from nomorals.arena.departments import DepartmentHub
from nomorals.arena.engine import Arena
from nomorals.arena.menu_pagination import paginate_menu
from nomorals.arena.menus import build_menu, render_telegram, \
    render_whatsapp
from nomorals.arena.treasury_card import QUICK_ACTIONS, DEEP_DOORS

T = "whatsapp:economy-gaps"
DAY = datetime(2026, 1, 5, 12, tzinfo=timezone.utc).timestamp()
NOW = 1_700_000_000.0


class FakePrice:
    def __init__(self, price=100_000.0, ts=NOW):
        self.price, self.ts, self.calls = price, ts, 0

    def __call__(self, symbol):
        assert symbol == "BTC"
        self.calls += 1
        return {"price": self.price, "source": "fake",
                "freshness": "fresh", "quote_ts": self.ts}


@pytest.fixture()
def arena(tmp_path):
    return Arena(data_dir=tmp_path / "arena",
                 economy_dir=tmp_path / "econ")


def fund(arena, member="alice", amount=100_000, op="fund-1"):
    arena.economy.verify_member(T, member)
    assert arena.economy.award(
        T, member, amount, "test fund", ref="test",
        now=DAY, op_id=op) is not None


# ── FX wallet button / door ───────────────────────────────────

def test_fx_is_a_wallet_quick_action_on_every_leg(arena):
    fund(arena)
    assert [a["id"] for a in QUICK_ACTIONS] == [
        "deposit_all", "crypto_desk", "stocks_desk",
        "fx_desk", "board_door"]
    assert "fx_desk" not in [d["id"] for d in DEEP_DOORS]
    out = dispatch(arena, T, "alice", "arena_wallet", (),
                   now=DAY, op_id="w1")
    assert out["ok"], out
    packet = out["result"]["treasury_card"]
    wa_ids = [r["id"]
              for r in packet["legs"]["whatsapp"]["rows"]]
    tg_ids = [b["callback_data"]
              for row in packet["legs"]["telegram"]
              ["reply_markup"]["inline_keyboard"] for b in row]
    assert wa_ids == tg_ids
    assert "arena:fx_desk" in wa_ids
    assert "FX desk" in packet["legs"]["numbered"]["text"]
    # wallet menu page 1 leads with the quick actions (FX
    # included); the 11-action menu paginates, nothing dropped
    assert out["result"]["actions"][:5] == [
        a["id"] for a in QUICK_ACTIONS]
    menu = build_menu("wallet", {})
    paged = paginate_menu(menu)
    assert paged.paginated
    assert [a.id for a in menu.actions] == [
        "deposit_all", "crypto_desk", "stocks_desk",
        "fx_desk", "board_door", "withdraw_all", "interest",
        "launder_all", "portfolio_door", "shield", "home"]
    for page in paged.pages:
        wa = render_whatsapp(page.menu)
        tg = render_telegram(page.menu)
        assert wa["omitted"] == [] and tg["omitted"] == []


def test_fx_tap_and_plain_word_open_forex_desk(arena):
    fund(arena)
    dispatch(arena, T, "alice", "arena_wallet", (),
             now=DAY, op_id="w1")
    tap = dispatch_menu_reply(arena, T, "alice", "4",
                              now=DAY, op_id="tap-fx")
    assert tap["ok"], tap
    assert tap["command"] == "arena_markets"
    assert {a["market"] for a in tap["result"]["assets"]} \
        == {"forex"}
    assert "FX desk" in tap["reply"]
    dispatch(arena, T, "alice", "arena_wallet", (),
             now=DAY, op_id="w2")
    button = dispatch_menu_reply(
        arena, T, "alice", "arena:fx_desk",
        now=DAY, op_id="tap-fx2")
    assert button["ok"] and button["result"]["market"] \
        == "forex"
    assert parse_command_text("fx")["args"] == ["forex"]
    # markets menu carries the same desks (buttons parity)
    markets = build_menu("markets_menu", {})
    assert {"crypto_desk", "fx_desk", "stocks_desk"} \
        <= set(markets.action_ids())
    assert render_whatsapp(markets)["omitted"] == []
    assert render_telegram(markets)["omitted"] == []


# ── BTC liquidation tick hook ─────────────────────────────────

@pytest.fixture()
def desk(tmp_path):
    price = FakePrice()
    arena = Arena(data_dir=tmp_path / "arena",
                  economy_dir=tmp_path / "econ",
                  price_fn=price)
    arena.economy.verify_member(T, "ada")
    assert arena.economy.award(
        T, "ada", 100_000, "fund", ref="test", now=NOW,
        op_id="fund-ada") is not None
    arena.configure(T, "boss", "group_admin",
                    {"governance": {"tax_rate_pct": 0}},
                    now=NOW)
    return arena, price


def test_tick_liquidates_crossed_btc_exactly_once(desk):
    arena, price = desk
    opened = arena.btc_long(T, "ada", 1000, 10, now=NOW,
                            op_id="open-1")
    assert opened["ok"] and opened["liquidation_price"] \
        == 91_000
    price.price, price.ts = 91_000.0, NOW + 60
    tick = arena.tick(T, now=NOW + 60, op_id="tick-1")
    hook = tick["hooks"]["btc_liquidations"]
    assert hook["ok"] and hook["events"] == 1, tick["hooks"]
    assert hook["notify"] == 1
    events = [e for e in tick["events"]
              if e.get("kind") == "btc_liquidation"]
    assert len(events) == 1
    assert events[0]["payout"] == 9
    assert [n["kind"] for n in tick["notify"]] \
        .count("arena_btc_liquidation") == 1
    assert arena.btc_position_count(T, now=NOW + 60) == 0
    balance = arena.wallet(T, "ada", now=NOW + 60)["wallet"]
    assert balance == 100_000 - 1100 + 9
    # duplicate tick: receipt replay, nothing pays/notifies twice
    again = arena.tick(T, now=NOW + 60, op_id="tick-1")
    assert again["hooks"]["btc_liquidations"]["events"] == 0
    assert again["hooks"]["btc_liquidations"]["notify"] == 0
    assert arena.wallet(T, "ada", now=NOW + 60)["wallet"] \
        == balance


def test_tick_skips_btc_without_positions_or_fresh_quote(desk):
    arena, price = desk
    calls = price.calls
    tick = arena.tick(T, now=NOW, op_id="tick-flat")
    assert tick["hooks"]["btc_liquidations"]["skipped"] \
        == "no_positions"
    assert price.calls == calls  # no quote fetch when flat
    arena.btc_long(T, "ada", 1000, 10, now=NOW, op_id="open-1")
    # stale quote at a crossed price: named skip, no liquidation
    price.price, price.ts = 50_000.0, NOW - 3600
    tick = arena.tick(T, now=NOW + 60, op_id="tick-stale")
    assert tick["hooks"]["btc_liquidations"]["skipped"] \
        == "btc_price_stale"
    assert arena.btc_position_count(T, now=NOW + 60) == 1
    # next tick on a fresh quote settles it
    price.ts = NOW + 120
    tick = arena.tick(T, now=NOW + 120, op_id="tick-fresh")
    assert tick["hooks"]["btc_liquidations"]["events"] == 1
    assert arena.btc_position_count(T, now=NOW + 120) == 0


# ── council pool spend seam ───────────────────────────────────

def seeded_book():
    credits = []

    def credit(tenant, member, amount, reason, ref, now,
               op_id):
        if any(c["op_id"] == op_id for c in credits):
            return True  # ledger dedupe by leg op id
        credits.append({"member": member, "amount": amount,
                        "op_id": op_id})
        return True

    book = CareerBook(credit=credit)
    book.state(T)["council_pool"] = 5_000  # paycheck tax pooled
    return book, credits


def test_council_spend_governance_and_exactly_once():
    book, credits = seeded_book()
    status = book.council_pool(T)
    assert status["council_pool"] == 5_000
    assert status["council_pool_open_proposals"] == []
    prop = book.propose_council_spend(
        T, "ada", 1200, "street lights", recipient="bola",
        now=DAY, op_id="prop-1")
    assert prop["ok"], prop
    pid = prop["proposal"]["id"]
    # replayed proposal mints no second proposal
    replay = book.propose_council_spend(
        T, "ada", 1200, "street lights", recipient="bola",
        now=DAY, op_id="prop-1")
    assert replay["duplicate"] is True
    assert len(book.council_pool(T)
               ["council_pool_open_proposals"]) == 1
    # consent: no self-approve, no unauthorized approve
    self_ok = book.approve_council_spend(
        T, "ada", pid, role="group_admin", now=DAY,
        op_id="appr-self")
    assert self_ok["reason"] == "council_self_approve"
    stranger = book.approve_council_spend(
        T, "mallory", pid, role="member", now=DAY,
        op_id="appr-stranger")
    assert stranger["reason"] == "not_authorized"
    bare_owner = book.approve_council_spend(
        T, "mallory", pid, role="owner", now=DAY,
        op_id="appr-owner")
    assert bare_owner["reason"] == "not_authorized"
    assert book.council_pool(T)["council_pool"] == 5_000
    assert credits == []
    # seated council member consents: pool debits, recipient
    # credits under the proposal-scoped leg, exactly once
    done = book.approve_council_spend(
        T, "councillor", pid, council_members=("councillor",),
        now=DAY, op_id="appr-1")
    assert done["ok"] and done["spent"] == 1200, done
    assert done["council_pool"] == 3_800
    assert credits == [{"member": "bola", "amount": 1200,
                        "op_id": f"council-spend:{pid}"}]
    again = book.approve_council_spend(
        T, "councillor", pid, council_members=("councillor",),
        now=DAY, op_id="appr-1")
    assert again["duplicate"] is True
    second = book.approve_council_spend(
        T, "boss", pid, role="group_admin", now=DAY,
        op_id="appr-2")
    assert second["reason"] == "council_proposal_not_open"
    assert len(credits) == 1
    status = book.council_pool(T)
    assert status["council_pool"] == 3_800
    assert status["council_pool_spent_total"] == 1200
    assert status["council_pool_spend_entries"] == 1
    assert status["council_pool_open_proposals"] == []
    # member ids stay out of the reader view
    assert "ada" not in str(status)
    assert "bola" not in str(status)


def test_council_spend_refusals_and_reject():
    book, credits = seeded_book()
    over = book.propose_council_spend(
        T, "ada", 99_999, "moon", now=DAY, op_id="prop-over")
    assert over["reason"] == "council_pool_insufficient"
    prop = book.propose_council_spend(
        T, "ada", 500, "festival", now=DAY, op_id="prop-1")
    pid = prop["proposal"]["id"]
    stranger = book.reject_council_spend(
        T, "mallory", pid, now=DAY, op_id="rej-stranger")
    assert stranger["reason"] == "not_authorized"
    rejected = book.reject_council_spend(
        T, "ada", pid, now=DAY, op_id="rej-1")
    assert rejected["ok"]
    assert book.council_pool(T)["council_pool"] == 5_000
    assert credits == []
    # sink spend (no recipient) settles under admin consent
    prop2 = book.propose_council_spend(
        T, "ada", 500, "festival", now=DAY, op_id="prop-2")
    done = book.approve_council_spend(
        T, "boss", prop2["proposal"]["id"],
        role="group_admin", now=DAY, op_id="appr-1")
    assert done["ok"] and done["council_pool"] == 4_500
    assert credits == []


def test_council_spend_hub_surface_and_buttons(arena):
    fund(arena, "ada", 10_000, op="fund-ada")
    hub = DepartmentHub(arena)
    hub.careers.state(T)["council_pool"] = 5_000
    pool = hub.dispatch("arena_council", T, "ada", ["pool"],
                        op_id="council-pool", now=DAY)
    assert pool["ok"], pool
    assert pool["result"]["council_pool"] == 5_000
    assert "council pool" in pool["reply"]
    assert "council_pool" in [
        a["id"] for a in pool["result"]["menu_actions"]]
    prop = hub.dispatch(
        "arena_council", T, "ada",
        ["spend", "propose", "1200", "to", "bola",
         "street", "lights"],
        op_id="prop-1", now=DAY)
    assert prop["ok"], prop
    pid = prop["result"]["proposal"]["id"]
    # approve/reject buttons ride WA + TG + numbered alike
    actions = prop["result"]["menu_actions"]
    approve_id = f"council_spend_approve_{pid.lower()}"
    assert approve_id in [a["id"] for a in actions]
    wa_ids = [r["id"] for r in
              prop["result"]["whatsapp"]["rows"]]
    tg_ids = [b["callback_data"] for row in
              prop["result"]["telegram"]["keyboard"]
              for b in row]
    assert wa_ids == tg_ids
    assert f"arena:{approve_id}" in wa_ids
    assert pid in prop["reply"]
    # proposer tap cannot self-approve through the button leaf
    self_tap = hub.handle_menu_text(
        f"arena:{approve_id}", T, "ada", role="group_admin",
        op_id="tap-self", now=DAY)
    assert not self_tap["ok"]
    assert self_tap["result"]["reason"] \
        == "council_self_approve"
    # admin approves by typed words; recipient is credited once
    before = arena.economy.balance(T, "bola")
    done = hub.dispatch(
        "arena_council", T, "boss",
        ["spend", "approve", pid], role="group_admin",
        op_id="appr-1", now=DAY)
    assert done["ok"], done
    assert done["result"]["council_pool"] == 3_800
    assert arena.economy.balance(T, "bola") == before + 1200
    replay = hub.dispatch(
        "arena_council", T, "boss",
        ["spend", "approve", pid], role="group_admin",
        op_id="appr-1", now=DAY)
    assert replay.get("duplicate")
    assert arena.economy.balance(T, "bola") == before + 1200
    assert hub.careers.council_pool(T)["council_pool"] == 3_800
