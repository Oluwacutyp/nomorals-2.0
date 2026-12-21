"""Games + economy branch (feat/games-economy): targeted coverage.

Every fix in this branch gets a test here: the game winner/score
holes, the shop fulfil/delist decisions, the gem faucet, the
per-group caps (unlimited by default), the earn-table wiring, the
tournament auto-advance, the double-mint surfacing, and the
season-close wiring. Existing suites cover the engines themselves;
this file covers what the branch CHANGED.
"""

from __future__ import annotations

import pytest

from nomorals.games.economy import GameEconomy
from nomorals.games.engine import GameEngine
from nomorals.games.players import Player
from nomorals.games.tournaments import Tournament
from nomorals.storage.db import Database


class Ctx:
    def __init__(self, db):
        self.db = db



def _patch_game_data_dirs():
    """Point the disk-backed game stores at a fresh tmp dir.

    Ghosts/invented designs/tournaments/seasons default to dirs
    INSIDE the repo (nomorals/games/data/...): unpatched, a finished
    game writes ghost files into the tree and the next engine loads
    invented designs a previous test saved — shared state leaking
    across tests (and into git status). Returns (tmp, patchers);
    _close_engine stops them.
    """
    import tempfile
    from pathlib import Path
    from unittest import mock

    from nomorals.games import ghosts as _ghosts
    from nomorals.games import invent as _invent
    from nomorals.games import tournaments as _tourn
    from nomorals.games import tournaments_seasons as _seasons

    tmp = tempfile.TemporaryDirectory(prefix="nm-games-data-")
    root = Path(tmp.name)
    for sub in ("ghosts", "invent", "tournaments", "seasons"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    patchers = [
        mock.patch.object(_ghosts, "ghost_dir",
                          return_value=root / "ghosts"),
        mock.patch.object(_invent, "invention_dir",
                          return_value=root / "invent"),
        mock.patch.object(_tourn, "tournament_dir",
                          return_value=root / "tournaments"),
        mock.patch.object(_seasons, "seasons_root",
                          lambda *a, **k: root / "seasons"),
    ]
    for p in patchers:
        p.start()
    return tmp, patchers


def _close_engine(engine):
    """Shutdown + close the db + stop data-dir patches.

    engine.shutdown() alone leaks the Database's write-agent pool
    (4 agent threads + watchdog per db, forever): a suite creating
    an engine per test accumulates hundreds of threads, the box
    starves, and unrelated tests flake (watchdog-reaped
    transactions, expired turn clocks). The test created the db;
    the test closes it.
    """
    try:
        engine.shutdown()
    finally:
        db = getattr(engine, "db", None)
        if db is not None:
            db.close()
        for p in getattr(engine, "_test_patchers", []):
            p.stop()
        tmp = getattr(engine, "_test_tmp", None)
        if tmp is not None:
            tmp.cleanup()



_ENGINES: list = []


@pytest.fixture(autouse=True)
def _close_engines():
    # Patch the disk-backed game stores for EVERY test in the file
    # (some build a Tournament directly, with no engine): unpatched
    # they write into nomorals/games/data/ inside the repo.
    tmp, patchers = _patch_game_data_dirs()
    yield
    while _ENGINES:
        _close_engine(_ENGINES.pop())
    for p in patchers:
        p.stop()
    tmp.cleanup()


def _ctx(tmp_path):
    tmp, patchers = _patch_game_data_dirs()
    db = Database(":memory:")
    db.migrate()
    sent: list[tuple[str, str]] = []
    engine = GameEngine(
        Ctx(db), send=lambda chat, text: sent.append((chat, text)))
    engine._test_tmp = tmp
    engine._test_patchers = patchers
    _ENGINES.append(engine)
    return db, engine, sent


def _start(engine, name, chat="g1", human="111"):
    host = Player.from_sender("telegram", human, f"P{human}")
    return engine.start(chat, name, host, kind="dm")


def _room(engine, chat="g1"):
    return engine.live(chat)


def _game(engine, name):
    return engine.games[name]


# ── winner / score holes ────────────────────────────────────────────

def test_snake_winner_house_on_low_score(tmp_path):
    _, engine, _ = _ctx(tmp_path)
    room, _ = _start(engine, "snake")
    game = _game(engine, "snake")
    # force a low-score loss: the walls win, never a draw
    room.state["score"] = 3
    room.state["alive"] = False
    assert game.is_over(room)
    winner = game.winner(room)
    assert winner is not None and winner != "draw"
    assert getattr(winner, "name", "") == "The Walls"


def test_laser_winner_human_at_line(tmp_path):
    _, engine, _ = _ctx(tmp_path)
    room, _ = _start(engine, "laser")
    game = _game(engine, "laser")
    room.state["score"] = 120
    room.state["over"] = True
    winner = game.winner(room)
    assert winner is not None
    assert winner != "draw"
    assert winner.name.startswith("P")


def test_2048_win_offers_finish_or_continue(tmp_path):
    _, engine, _ = _ctx(tmp_path)
    room, _ = _start(engine, "2048")
    game = _game(engine, "2048")
    room.state["won"] = True
    opts = game.describe_options(room)
    assert "finish" in opts and "continue" in opts
    assert not game.is_over(room)  # the choice is still open


def test_escape_coop_win_is_all_not_draw(tmp_path):
    _, engine, _ = _ctx(tmp_path)
    room, _ = _start(engine, "escape")
    game = _game(engine, "escape")
    room.state["lock"] = len(room.state["puzzles"])
    assert game.winner(room) == "all"


def test_spy_scores_and_wyrr_agreement(tmp_path):
    _, engine, _ = _ctx(tmp_path)
    room, _ = _start(engine, "spy")
    game = _game(engine, "spy")
    host = room.players[0]
    assert isinstance(game.score(room, host), (int, dict))
    room2, _ = _start(engine, "wyrr", chat="g2")
    game2 = _game(engine, "wyrr")
    assert isinstance(game2.score(room2, room2.players[0]),
                      (int, dict))


def test_world_retire_ends_game(tmp_path):
    _, engine, _ = _ctx(tmp_path)
    room, _ = _start(engine, "world")
    game = _game(engine, "world")
    room.state["retired"] = True
    assert game.is_over(room)


def test_mafia_one_human_scores(tmp_path):
    _, engine, _ = _ctx(tmp_path)
    host = Player.from_sender("telegram", "111", "P111")
    room, _ = engine.start("tg:1", "mafia", host, kind="group")
    game = _game(engine, "mafia")
    # one human is below mafia's human minimum: a waiting lobby,
    # and score/options must still answer on the lobby state.
    assert room.status == "waiting"
    assert isinstance(game.score(room, host), (int, dict))
    room.state["phase"] = "vote"
    assert game.describe_options(room)


# ── market rename + shop shadowing ──────────────────────────────────

def test_market_listed_shop_game_gone(tmp_path):
    _, engine, _ = _ctx(tmp_path)
    assert "market" in engine.games
    assert "shop" not in engine.games
    assert "/game market" in engine.list_games()


# ── gem shop: faucet + fulfilment ───────────────────────────────────

def test_gem_shop_lists_faucet_not_sale(tmp_path):
    db, _, _ = _ctx(tmp_path)
    from nomorals.games.economy import gem_shop_text
    text = gem_shop_text(db, "telegram:111")
    assert "achievement" in text.lower()
    assert "never sold" in text.lower()


def test_loot_reroll_reforges_latest_loot(tmp_path):
    import random as _random
    db, _, _ = _ctx(tmp_path)
    from nomorals.games import gear as _gear
    from nomorals.games.economy import grant_gems
    from nomorals.games.players import PlayerStore
    store = _gear.GearStore(db)
    econ = GameEconomy(PlayerStore(db), gear_store=store)
    loot = _gear.forge_loot("broadsword_common", 50,
                            rng=_random.Random(7))
    piece = _gear.grant_loot(store, "telegram:p1", loot)
    assert piece is not None
    before = dict(piece.affixes)
    grant_gems(db, "telegram:p1", 5, "test faucet")
    player = Player.from_sender("telegram", "p1", "P1")
    ok, msg = econ.purchase_gem(player, "loot_reroll")
    assert ok is True, msg
    after = store.latest_loot("telegram:p1")
    assert after is not None
    assert dict(after.affixes) != before


def test_streak_freeze_gem_buy_grants_freeze(tmp_path):
    db, _, _ = _ctx(tmp_path)
    from nomorals.games.daily import get_streak
    from nomorals.games.economy import grant_gems
    from nomorals.games.players import PlayerStore
    econ = GameEconomy(PlayerStore(db))
    grant_gems(db, "telegram:p1", 8, "test faucet")
    player = Player.from_sender("telegram", "p1", "P1")
    ok, msg = econ.purchase_gem(player, "streak_freeze")
    assert ok is True, msg
    assert get_streak(db, "telegram:p1")["freezes"] >= 1


def test_name_glow_gem_buy_applies_to_leaderboard(tmp_path):
    db, _, _ = _ctx(tmp_path)
    from nomorals.games.economy import gem_effect_active, grant_gems
    from nomorals.games.players import PlayerStore
    econ = GameEconomy(PlayerStore(db))
    grant_gems(db, "telegram:p1", 15, "test faucet")
    player = Player.from_sender("telegram", "p1", "P1")
    ok, msg = econ.purchase_gem(player, "name_glow")
    assert ok is True, msg
    assert gem_effect_active(db, "telegram:p1", "name_glow")


# ── group economy: caps unlimited by default ────────────────────────

def test_group_earn_caps_unlimited_by_default(tmp_path):
    from nomorals.community.group_economy import GroupEconomy
    econ = GroupEconomy(data_dir=str(tmp_path / "econ"))
    econ.verify_member("g1", "u1")
    limits = econ.get_limits("g1")
    assert limits["earn_daily"] is None
    assert limits["earn_weekly"] is None
    assert limits["game_double_mint"] is True
    assert limits["issuance_throttle"] is False
    # 300 sparks in one day: above the old 200 cap, must still land
    entry = econ.award("g1", "u1", 300, "test earn")
    assert entry is not None
    assert econ.balance("g1", "u1") == 300


def test_group_limit_can_be_set_and_cleared(tmp_path):
    from nomorals.community.group_economy import GroupEconomy
    econ = GroupEconomy(data_dir=str(tmp_path / "econ"))
    assert econ.set_limit("g1", "earn_daily", 50) is not None
    assert econ.limit("g1", "earn_daily") == 50
    assert econ.set_limit("g1", "earn_daily", None) is not None
    assert econ.limit("g1", "earn_daily") is None
    assert econ.set_limit("g1", "no_such_key", 1) is None


def test_close_season_skips_treasury(tmp_path):
    from nomorals.community.group_economy import GroupEconomy
    econ = GroupEconomy(data_dir=str(tmp_path / "econ"))
    econ.verify_member("g1", "u1")
    econ.award("g1", "u1", 100, "test")
    econ.treasury_bonus("g1", 500, "treasury seed")
    assert econ.treasury_balance("g1") == 500
    out = econ.close_season("g1", "2026-Q1")
    assert econ.balance("g1", "u1") == 0
    assert econ.treasury_balance("g1") == 500


def test_delisted_status_items_gone(tmp_path):
    from nomorals.community.group_economy import GroupEconomy
    econ = GroupEconomy(data_dir=str(tmp_path / "econ"))
    assert econ.buy_status("g1", "u1", "fast_pass") is None
    assert econ.buy_status("g1", "u1", "custom_sticker") is None
    assert econ.buy_status("g1", "u1", "party_theme_vote") is None


def test_nickname_roundtrip(tmp_path):
    from nomorals.community.group_economy import GroupEconomy
    econ = GroupEconomy(data_dir=str(tmp_path / "econ"))
    econ.set_nickname("g1", "u1", "Ada")
    assert econ.nickname("g1", "u1") == "Ada"


# ── token + math caps: unlimited by default ─────────────────────────

def test_token_earn_unlimited_by_default(tmp_path):
    from nomorals.community.token_economy import TokenEconomy
    econ = TokenEconomy("g1", data_dir=str(tmp_path / "tok"))
    econ.verify("u1", "u1")
    # 600 tokens: above the old daily cap of 500, must still land
    entry = econ.earn("u1", 600, "party", reason="test")
    assert entry is not None
    assert econ.balance("u1") == 600


def test_token_cap_opt_in_blocks(tmp_path):
    from nomorals.community.token_economy import TokenEconomy
    econ = TokenEconomy("g1", data_dir=str(tmp_path / "tok"))
    econ.verify("u1", "u1")
    econ.verify("u2", "u2")
    econ._economy.set_limit("g1", "token_earn_daily", 100)
    # a blocked earn flags the member, so use separate members
    assert econ.earn("u1", 200, "party", reason="test") is None
    assert econ.earn("u2", 50, "party", reason="test") is not None


def test_math_economy_unlimited_by_default():
    from nomorals.games.math_economy import MathEconomy
    econ = MathEconomy()
    econ.verify_member("p1")
    # 600 coins: above the old daily cap of 500, must still land
    entry = econ.credit("p1", 600, 10, "test")
    assert entry is not None


def test_math_upvote_cap_opt_in():
    from nomorals.games.math_economy import MathEconomy
    econ = MathEconomy(teach_upvote_cap=1)
    econ.verify_member("author")
    econ.verify_member("v1")
    econ.verify_member("v2")
    expl = econ.explain_solution("author", "prob1", "2+2=4")
    assert expl["ok"] is True
    expl_id = expl["explanation_id"]
    assert econ.upvote_explanation(expl_id, "v1")["paid"] is True
    assert econ.upvote_explanation(expl_id, "v2")["paid"] is False


# ── earn table wiring ───────────────────────────────────────────────

def test_party_activity_pays_event_host(tmp_path):
    import time
    from nomorals.community.group_economy import GroupEconomy
    from nomorals.community.parties import PartyManager, PartyStore
    econ = GroupEconomy(data_dir=str(tmp_path / "econ"))
    econ.verify_member("g1", "host1")
    mgr = PartyManager(
        store=PartyStore(data_dir=str(tmp_path / "parties")),
        activity_hook=lambda g, m, k: econ.record_activity(g, m, k))
    # the first 3 parties per group are rehearsals (dry-run economy),
    # so the host's event_host only pays from the 4th party on.
    party = None
    for i in range(4):
        party = mgr.create_party("g1", f"Friday {i}",
                                 time.time() + 3600, "host1")
        assert party is not None
    assert econ.balance("g1", "host1") == 40  # event_host


def test_thanks_pays_helpful_answer(tmp_path):
    from nomorals.community.group_economy import GroupEconomy
    econ = GroupEconomy(data_dir=str(tmp_path / "econ"))
    econ.verify_member("g1", "u1")
    entry = econ.record_activity("g1", "u1", "helpful_answer")
    assert entry is not None
    assert entry.amount == 15


# ── tournaments: auto-advance + pot ─────────────────────────────────

def test_tournament_record_match_advances(tmp_path):
    from nomorals.games.tournaments import MatchResult
    t = Tournament(id="t1", name="Cup", games=["ttt"],
                   players=["telegram:111", "telegram:222"],
                   rounds=2)
    assert t.current_round == 1
    t.record_match(MatchResult(game="ttt",
                               players=["telegram:111",
                                        "telegram:222"],
                               winner="telegram:111"))
    assert t.current_round == 2
    assert t.points["telegram:111"] == 3


def test_tournament_pay_pot_uses_real_profiles(tmp_path):
    from nomorals.games.players import PlayerStore
    from nomorals.games.tournaments import MatchResult
    db, engine, _ = _ctx(tmp_path)
    store = engine.store
    p1 = Player.from_sender("telegram", "111", "P111")
    p2 = Player.from_sender("telegram", "222", "P222")
    store.add_coins(p1, 100)
    store.add_coins(p2, 100)
    t = Tournament(id="t2", name="Cup", games=["ttt"],
                   players=["telegram:111", "telegram:222"],
                   rounds=1, stake=10)
    assert t.collect_antes(store) == []
    t.pot = t.stake * len(t.players)  # the runtime sets this at creation
    assert t.pot == 20
    t.record_match(MatchResult(game="ttt",
                               players=["telegram:111",
                                        "telegram:222"],
                               winner="telegram:111"))
    assert t.winner == "telegram:111"
    paid = t.pay_pot(store)
    assert "20" in paid
    assert store.get("telegram:111").coins == 110  # 100-10+20
    # no phantom profile was paid
    assert store.get("spine:telegram:111") is None \
        or store.get("spine:telegram:111").coins == 0


# ── seasons tick closes the sparks season ───────────────────────────

def test_season_tick_closes_sparks_season(tmp_path):
    import time
    from types import SimpleNamespace
    from nomorals.community.group_economy import GroupEconomy
    from nomorals.games.tournaments_seasons import (
        record_season_results, run_season_tick_once)
    # the tick's prize economy lives at <workspace>/data/social/
    # group_economy — point the context at the tmp workspace.
    ctx = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    econ = GroupEconomy(
        data_dir=str(tmp_path / "data" / "social" / "group_economy"))
    econ.verify_member("g1", "u1")
    econ.award("g1", "u1", 100, "test")
    # record results in a stale season, then tick into a new quarter
    old = time.time() - 400 * 86400
    record_season_results("g1", "ttt", [("Ada", "u1", 3, True)],
                          root=str(tmp_path / "seasons"), now=old)
    out = run_season_tick_once(context=ctx,
                               root=str(tmp_path / "seasons"),
                               now=time.time())
    assert out["closed"]
    # the sparks season closed (balances reset, badges minted) and
    # then the closed season's prizes paid: Ada's rank-1 prize (500)
    # lands after the reset, so the balance is the prize, not the old 100.
    assert out["season_closes"]
    assert econ.balance("g1", "u1") == 500


# ── economy health: wins recorded as sources ────────────────────────

def _solve_seed(want: str) -> int:
    import random
    return next(s for s in range(100_000)
                if random.Random(s).choice(
                    ["rock", "paper", "scissors"]) == want)


def test_game_win_records_ledger_source(tmp_path):
    import random
    from nomorals.games.economy import economy_health
    db, engine, _ = _ctx(tmp_path)
    ada = Player.from_sender("telegram", "111", "Ada")
    room, _ = engine.start("t:rps", "rps", ada, kind="dm")
    room.state["you"] = 2  # human one round from taking it
    room._rng_instance = random.Random(_solve_seed("scissors"))
    out = engine.move("t:rps", "rock", ada, kind="dm")
    assert engine.live("t:rps") is None  # finished
    health = economy_health(db)
    assert health["sources"] > 0, (
        "a game win must land in the ledger as a source; "
        f"health={health}, out={out}")


# ── fast_pass + time_freeze: the relisted coin items ─────────────────
# Buying one only banks it; /game use <item> spends it where it
# works — the queue for the pass, the turn clock for the freeze.
# Every refusal below must leave the item (and the coins) alone.

def _rich(engine, player, coins=1000):
    engine.store.add_coins(player, coins, "test")
    return engine.store.get_for(player)


def _stop_ticker(engine):
    # The engine's 1s ticker sweeps timeouts in the background;
    # these tests drive the sweep by hand, so park it.
    engine._stopping = True


def test_fast_pass_jumps_matchmaking_queue(tmp_path):
    import time

    db, engine, sent = _ctx(tmp_path)
    _stop_ticker(engine)
    ada = Player.from_sender("telegram", "111", "Ada")
    bo = Player.from_sender("telegram", "222", "Bo")
    _rich(engine, ada)
    ok, msg = engine.economy.purchase(ada, "fast_pass")
    assert ok, msg
    assert engine.store.get_for(ada).items.get("fast_pass") == 1
    assert engine.matchmaker.enqueue(ada, "q:a", "ttt").startswith("⏳")
    assert engine.matchmaker.enqueue(bo, "q:b", "ttt").startswith("⏳")
    # Bo sits far away in ELO: a fresh queue never pairs them.
    db.execute("UPDATE match_queue SET elo = 1600 WHERE player_key = ?",
               (bo.key,))
    assert engine.matchmaker.sweep() == 0
    ok, msg = engine.use_fast_pass(ada)
    assert ok, msg
    assert engine.store.get_for(ada).items.get("fast_pass") == 0
    from nomorals.games.matchmaking import match_status

    status = match_status(db, ada.key) or ""
    assert "Fast Pass" in status and "0 ahead" in status, status
    assert engine.matchmaker.sweep() == 1, \
        "a fast pass must pair on the next sweep"
    assert match_status(db, ada.key) is None
    assert match_status(db, bo.key) is None
    assert len(sent) == 2, "both chats hear about the match"


def test_fast_pass_refuses_when_not_queued(tmp_path):
    db, engine, _ = _ctx(tmp_path)
    _stop_ticker(engine)
    ada = Player.from_sender("telegram", "111", "Ada")
    _rich(engine, ada)
    assert engine.economy.purchase(ada, "fast_pass")[0]
    ok, msg = engine.use_fast_pass(ada)
    assert not ok and "not in the matchmaking queue" in msg, msg
    assert engine.store.get_for(ada).items.get("fast_pass") == 1


def test_fast_pass_refuses_when_already_burning(tmp_path):
    db, engine, _ = _ctx(tmp_path)
    _stop_ticker(engine)
    ada = Player.from_sender("telegram", "111", "Ada")
    _rich(engine, ada, coins=2000)
    assert engine.economy.purchase(ada, "fast_pass")[0]
    assert engine.economy.purchase(ada, "fast_pass")[0]
    assert engine.matchmaker.enqueue(ada, "q:a", "ttt").startswith("⏳")
    assert engine.use_fast_pass(ada)[0]
    ok, msg = engine.use_fast_pass(ada)
    assert not ok and "already burning" in msg, msg
    assert engine.store.get_for(ada).items.get("fast_pass") == 1, \
        "the second pass must not be spent on an active one"


def test_fast_pass_returns_on_dequeue(tmp_path):
    db, engine, _ = _ctx(tmp_path)
    _stop_ticker(engine)
    ada = Player.from_sender("telegram", "111", "Ada")
    _rich(engine, ada)
    assert engine.economy.purchase(ada, "fast_pass")[0]
    assert engine.matchmaker.enqueue(ada, "q:a", "ttt").startswith("⏳")
    assert engine.use_fast_pass(ada)[0]
    assert engine.store.get_for(ada).items.get("fast_pass") == 0
    out = engine.matchmaker.dequeue(ada.key)
    assert "back in your inventory" in out, out
    assert engine.store.get_for(ada).items.get("fast_pass") == 1


def _clock_room(engine, chat="g1"):
    """Two humans at a ttt table (60s turn clock), Ada to move."""
    import time

    ada = Player.from_sender("telegram", "111", "Ada")
    bo = Player.from_sender("telegram", "222", "Bo")
    room, _ = engine.start(chat, "ttt", ada, kind="group")
    assert engine.join(chat, bo)
    assert room.current.key == ada.key
    room.last_activity = time.time()
    return room, ada, bo


def test_time_freeze_pauses_turn_clock(tmp_path):
    import time

    db, engine, sent = _ctx(tmp_path)
    _stop_ticker(engine)
    room, ada, bo = _clock_room(engine)
    assert engine.games["ttt"].move_timeout == 60
    _rich(engine, ada)
    assert engine.economy.purchase(ada, "time_freeze")[0]
    # 10s left on the clock when the freeze lands.
    room.turn_started = time.time() - 50
    ok, msg = engine.use_time_freeze(ada, "g1")
    assert ok, msg
    assert engine.store.get_for(ada).items.get("time_freeze") == 0
    # The clock is now 40s OVERDUE — without the freeze the turn
    # would pass on the next sweep.
    room.turn_started = time.time() - 100
    engine._sweep_timeouts()
    assert engine.live("g1") is not None
    assert engine.live("g1").turn == 0, "a frozen turn must not pass"
    view = engine.table_view(room)
    assert view["frozen_until"] is not None
    assert view["deadline_at"] > time.time(), \
        "the frozen deadline must sit in the future"
    # Control: the same overdue room with NO freeze times out.
    room2, ada2, bo2 = _clock_room(engine, chat="g2")
    room2.turn_started = time.time() - 100
    engine._sweep_timeouts()
    assert engine.live("g2") is not None
    assert engine.live("g2").turn == 1, "an unfrozen clock must pass"
    # Expiry: the frozen minutes never counted — the clock resumes
    # with the time that was left when the freeze started.
    freeze = room.state["_time_freeze"]
    freeze["until"] = time.time() - 1
    freeze["started"] = freeze["until"] - 300
    before = room.turn_started
    engine._sweep_timeouts()
    assert engine.live("g1") is not None
    assert "_time_freeze" not in room.state
    assert room.turn_started > before + 250, \
        "expiry must shift turn_started forward by the frozen span"
    assert engine.live("g1").turn == 0


def test_time_freeze_ends_when_the_player_moves(tmp_path):
    import time

    db, engine, _ = _ctx(tmp_path)
    _stop_ticker(engine)
    room, ada, bo = _clock_room(engine)
    _rich(engine, ada)
    assert engine.economy.purchase(ada, "time_freeze")[0]
    assert engine.use_time_freeze(ada, "g1")[0]
    assert "_time_freeze" in room.state
    engine.move("g1", "pass", ada, kind="group")
    assert "_time_freeze" not in room.state, \
        "a freeze belongs to the turn it was bought on"
    assert engine.live("g1") is not None
    assert engine.live("g1").turn == 1


def test_time_freeze_refuses_off_turn_clockless_and_broke(tmp_path):
    import time

    db, engine, _ = _ctx(tmp_path)
    _stop_ticker(engine)
    room, ada, bo = _clock_room(engine)
    _rich(engine, ada)
    _rich(engine, bo)
    assert engine.economy.purchase(bo, "time_freeze")[0]
    ok, msg = engine.use_time_freeze(bo, "g1")
    assert not ok and "not your turn" in msg, msg
    assert engine.store.get_for(bo).items.get("time_freeze") == 1
    # No clock at all: WorldGame runs move_timeout=0.
    host2 = Player.from_sender("telegram", "333", "Cy")
    _rich(engine, host2)
    assert engine.economy.purchase(host2, "time_freeze")[0]
    engine.start("g2", "world", host2, kind="group")
    ok, msg = engine.use_time_freeze(host2, "g2")
    assert not ok and "no turn clock" in msg, msg
    assert engine.store.get_for(host2).items.get("time_freeze") == 1
    # Broke: no freeze owned, on your turn, clock running.
    ok, msg = engine.use_time_freeze(ada, "g1")
    assert not ok and "don't own" in msg, msg


def _game_rt(engine):
    from types import SimpleNamespace

    from nomorals.agents.partner.runtime_games import RuntimeGamesMixin

    class _RT(RuntimeGamesMixin):
        def __init__(self, eng):
            self._eng = eng
            self.context = SimpleNamespace(db=None)

        def _game_engine(self):
            return self._eng

    return _RT(engine)


def _verb_text(out):
    if isinstance(out, str):
        return out
    return str(getattr(out, "text", "") or out)


def test_game_use_verb_routes_to_engine(tmp_path):
    db, engine, _ = _ctx(tmp_path)
    _stop_ticker(engine)
    ada = Player.from_sender("telegram", "111", "Ada")
    bo = Player.from_sender("telegram", "222", "Bo")
    _rich(engine, ada)
    assert engine.economy.purchase(ada, "fast_pass")[0]
    assert engine.matchmaker.enqueue(ada, "q:a", "ttt").startswith("⏳")
    assert engine.matchmaker.enqueue(bo, "q:b", "ttt").startswith("⏳")
    db.execute("UPDATE match_queue SET elo = 1600 WHERE player_key = ?",
               (bo.key,))
    rt = _game_rt(engine)
    text = _verb_text(rt._control_game(
        "use fast_pass", "q:a", player=ada, kind="dm"))
    assert "FIRST in line" in text, text
    assert engine.store.get_for(ada).items.get("fast_pass") == 0


def test_game_freeze_alias_verb(tmp_path):
    db, engine, _ = _ctx(tmp_path)
    _stop_ticker(engine)
    room, ada, bo = _clock_room(engine)
    _rich(engine, ada)
    assert engine.economy.purchase(ada, "time_freeze")[0]
    rt = _game_rt(engine)
    text = _verb_text(rt._control_game(
        "freeze", "g1", player=ada, kind="dm"))
    assert "Time Freeze" in text and "frozen" in text, text
    assert "_time_freeze" in room.state


# ── party theme votes: ballots that pick the next party ─────────────

def test_party_theme_vote_double_counts_and_applies(tmp_path):
    from types import SimpleNamespace

    from nomorals.community.parties import _party_manager, control_party
    from nomorals.social.chat.base import ChatKind

    ctx = SimpleNamespace(settings=SimpleNamespace(
        community_dir=str(tmp_path)))
    mgr = _party_manager(ctx)
    gid = "telegram-bot:-1001"
    entry = mgr.cast_theme_vote(gid, "u1", "Afrobeats", weight=2)
    assert entry["weight"] == 2
    entry = mgr.cast_theme_vote(gid, "u1", "afrobeats", weight=2)
    assert entry["weight"] == 4, "same theme, case-insensitive"
    assert entry["name"] == "Afrobeats", "first-seen casing wins"
    mgr.cast_theme_vote(gid, "u2", "Throwback", weight=2)
    standings = mgr.theme_standings(gid)
    assert standings[0]["name"] == "Afrobeats"
    assert standings[1]["name"] == "Throwback"
    chat = SimpleNamespace(platform="telegram-bot", chat_id="-1001",
                           kind=ChatKind.GROUP)
    out = control_party("themes", context=ctx, chat=chat,
                        sender_id="u1", sender="Ada")
    assert "Afrobeats" in out and "4 vote(s)" in out, out
    # A new party with no theme of its own takes the winner —
    # and the ballot is spent on that one party.
    out = control_party("new Friday Night", context=ctx, chat=chat,
                        sender_id="u1", sender="Ada")
    assert "Afrobeats" in out, out
    party = mgr.store.load(gid)[-1]
    assert party.theme == "Afrobeats"
    assert mgr.theme_standings(gid) == []
    assert "no theme votes yet" in control_party(
        "themes", context=ctx, chat=chat, sender_id="u1", sender="Ada")
    # A host-named theme leaves the ballot for the next party.
    mgr.cast_theme_vote(gid, "u1", "Chill", weight=2)
    out = control_party("new Saturday | Throwback", context=ctx,
                        chat=chat, sender_id="u1", sender="Ada")
    assert mgr.store.load(gid)[-1].theme == "Throwback"
    assert mgr.theme_standings(gid), "explicit theme must not eat votes"


# ── group shop: sticker / emoji / theme vote ───────────────────────
# Driven through the real _control_gshop with a bare-runtime rig
# (both mixins, real GroupSurface + ExpressionLibrary, fake
# adapter that records media sends). The maker paths run for real.

_GKEY = "telegram-bot:-1001234567"


def _gshop_rig(tmp_path, *, gate=True):
    from pathlib import Path
    from types import SimpleNamespace

    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin)
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin
    from nomorals.social.chat.expression import ExpressionLibrary
    from nomorals.social.chat.group_surface import (
        GroupStore, GroupSurface)

    sent_media = []

    class _Adapter:
        def admin_member(self, chat, user_id):
            return {"status": "administrator"}

        def send_media(self, chat, ref, **kwargs):
            sent_media.append((chat, ref))
            return SimpleNamespace(ok=True, platform="telegram-bot",
                                   message_id="7", media_file_id="",
                                   error="")

    class _RT(RuntimeGroupMixin, RuntimeExpressionMixin):
        def _group_adapter(self, platform):
            return _Adapter()

        def _is_operator(self, message):
            return False

        def _game_engine(self):
            return SimpleNamespace(store=SimpleNamespace(),
                                   db=SimpleNamespace())

        def _group_gate(self, message, what):
            return gate

        def _expression_root(self):
            return Path(tmp_path) / "expr"

    rt = _RT()
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    rt._group_surface_obj = surface
    rt._expression_service_obj = SimpleNamespace(
        library=ExpressionLibrary(
            tmp_path / "expr" / "expression_library.json"))
    rt.context = SimpleNamespace(
        settings=SimpleNamespace(
            community_dir=str(tmp_path / "community"),
            workspace_dir=str(tmp_path)),
        db=None)
    return rt, surface, sent_media


def _gmsg(*, sender_id="55", sender="Bola", username="bola", text=""):
    from types import SimpleNamespace

    return SimpleNamespace(
        chat=SimpleNamespace(key=_GKEY, platform="telegram-bot",
                             kind="group", title="Builders",
                             chat_id="-1001234567"),
        sender_id=sender_id, sender=sender,
        sender_username=username, text=text, meta={},
        message_id="1", ts=None)


def _gfund(surface, amount=300, *, user_id="55"):
    from tests.frozen_clock import MIDDAY_TS

    surface.handle_message(_GKEY, user_id, username="bola",
                           name="Bola", text="hello group")
    base = MIDDAY_TS
    remaining, step = amount, 0
    while remaining > 0:
        chunk = min(190, remaining)
        surface.game_award(_GKEY, user_id, chunk, "ttt",
                           now=base - step * 8 * 86400)
        remaining -= chunk
        step += 1
    return surface.economy.balance(_GKEY, user_id)


def test_gshop_custom_sticker_sends_and_charges(tmp_path):
    rt, surface, sent_media = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy custom_sticker a laughing cat", _gmsg())
    assert "Custom sticker" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 80
    assert len(sent_media) == 1
    assert sent_media[0][1].kind == "sticker"


def test_gshop_custom_sticker_refunds_on_send_failure(tmp_path):
    rt, surface, sent_media = _gshop_rig(tmp_path)
    _gfund(surface)
    rt._emoji_sticker_and_send = lambda desc, msg: (
        "made the sticker, but the send failed here: boom")
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy custom_sticker a gold rocket", _gmsg())
    assert "refund" in out.lower(), out
    assert surface.economy.balance(_GKEY, "55") == before
    assert sent_media == []


def test_gshop_custom_emoji_creates_tags_and_charges(tmp_path):
    rt, surface, sent_media = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy custom_emoji a laughing cat", _gmsg())
    assert "laughing_cat" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 80
    entry = rt._expression_library().custom_emoji.get("a_laughing_cat")
    assert entry is not None, "the bought emoji must be registered"
    assert entry.get("owner") == "55"
    assert entry.get("group") == _GKEY
    assert entry.get("unicode"), "a unicode fallback must exist"
    assert len(sent_media) == 1, \
        "no Telegram pack here — the emoji travels as a sticker"


def test_gshop_custom_emoji_refunds_on_creation_failure(tmp_path):
    rt, surface, sent_media = _gshop_rig(tmp_path)
    _gfund(surface)
    rt._emoji_create_and_send = lambda desc, msg: (
        "no emoji in the table covers that, and my own renderer "
        "failed too: boom")
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy custom_emoji a laughing cat", _gmsg())
    assert "refund" in out.lower(), out
    assert surface.economy.balance(_GKEY, "55") == before
    assert rt._expression_library().custom_emoji.names() == []
    assert sent_media == []


def test_gshop_theme_vote_casts_double_via_shop(tmp_path):
    from nomorals.community.parties import _party_manager

    rt, surface, _ = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy party_theme_vote Afrobeats", _gmsg())
    assert "Double vote" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 40
    mgr = _party_manager(rt.context)
    standings = mgr.theme_standings(_GKEY)
    assert standings and standings[0]["name"] == "Afrobeats"
    assert standings[0]["weight"] == 2
    rt._control_gshop("buy party_theme_vote Afrobeats", _gmsg())
    assert mgr.theme_standings(_GKEY)[0]["weight"] == 4


def test_gshop_new_items_ask_for_arg_without_arg(tmp_path):
    # A bare ``buy <item>`` on an arg-gated item is NOT a refusal:
    # the shop asks for the argument (pending ask) and the buyer's
    # plain-text reply completes the buy — see _control_gshop's
    # _ARG_PROMPTS branch.  The buy must still take no sparks until
    # the argument arrives.  (Was
    # test_gshop_new_items_refuse_without_arg, pinned to the
    # superseded "needs …" refusal wording that the pending-ask
    # branch shadowed into dead code; slice 159.)
    rt, surface, _ = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    prompts = (
        ("buy custom_sticker", "custom_sticker",
         "what should the sticker show?"),
        ("buy custom_emoji", "custom_emoji",
         "what should the emoji be?"),
        ("buy party_theme_vote", "party_theme_vote",
         "which party theme gets your double vote?"),
    )
    for tail, item_id, prompt in prompts:
        out = rt._control_gshop(tail, _gmsg())
        assert prompt in out, out
        assert f"/gshop buy {item_id} <your answer>" in out, out
        ask = surface._extras(_GKEY).get("pending_ask") or {}
        assert ask.get("kind") == "gshop_arg", ask
        assert ask.get("item_id") == item_id, ask
        assert ask.get("by") == "55", ask
    assert surface.economy.balance(_GKEY, "55") == before
    # The prompt is completable, not a dead end: the buyer's
    # plain-text reply finishes the pending buy (last tail above
    # left a party_theme_vote ask) through the shop's own gates.
    out = rt._resolve_pending_ask(surface, _GKEY,
                                  _gmsg(text="Afrobeats"))
    assert out is not None and "Double vote" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 40


def test_gshop_dj_request_asks_for_arg_without_arg(tmp_path):
    # Slice 176: the slice-159 leftover — ``dj_request`` shares
    # the same _ARG_PROMPTS pending-ask branch as the three tails
    # pinned above.  A bare ``buy dj_request`` asks for the track
    # and takes no sparks; the buyer's plain-text reply completes
    # the buy (50 sparks, one DJ token banked — no live party in
    # this rig, so the track cannot queue and the token is the
    # value).  One-shot: a second reply is ordinary chat.
    from nomorals.community.parties import _party_manager

    rt, surface, _ = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy dj_request", _gmsg())
    assert "which track should jump the party queue?" in out, out
    assert "/gshop buy dj_request <your answer>" in out, out
    ask = surface._extras(_GKEY).get("pending_ask") or {}
    assert ask.get("kind") == "gshop_arg", ask
    assert ask.get("item_id") == "dj_request", ask
    assert ask.get("by") == "55", ask
    assert surface.economy.balance(_GKEY, "55") == before
    out = rt._resolve_pending_ask(surface, _GKEY,
                                  _gmsg(text="Midnight City"))
    assert out is not None and "DJ Request" in out, out
    assert "banked" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 50
    mgr = _party_manager(rt.context)
    assert mgr.store.dj_token_count(_GKEY, "55") == 1
    assert not (surface._extras(_GKEY).get("pending_ask") or {})
    assert rt._resolve_pending_ask(
        surface, _GKEY, _gmsg(text="Midnight City")) is None
    assert surface.economy.balance(_GKEY, "55") == before - 50
    assert mgr.store.dj_token_count(_GKEY, "55") == 1


def test_gshop_dj_request_jumps_queue_without_token_roundtrip(tmp_path):
    # Slice 204: the live inline handler queued the track WITHOUT
    # priority=True, so the jump depended on the banked token
    # round-tripping through the store (request_track spends it via
    # take_dj_token).  When the grant never lands, the buyer paid
    # 50 sparks for a jump that never happens — the reply still
    # claims "jumps the party queue!" while the track sits behind
    # a voted rival.  priority=True makes the jump unconditional.
    # The token count is unchanged either way: on the success path
    # no token is banked (the queue IS the value), exactly as the
    # removed _gshop_dj_request did.
    # Slice 229: the party's starts_at seed is MIDDAY_TS + 60, not
    # the live clock — production only checks starts_at <= 0
    # (create_party, parties.py:661; create_event, events.py:448)
    # and no driven path compares it to the real clock (start_party
    # / request_track / vote_track / queue_ranked / store.live and
    # the dj_request handler read state, not starts_at), so the
    # frozen seed cannot change the outcome.
    from unittest import mock

    from nomorals.community import parties as parties_mod
    from nomorals.community.parties import _party_manager
    from tests.frozen_clock import MIDDAY_TS

    rt, surface, _ = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    mgr = _party_manager(rt.context)
    party = mgr.create_party(_GKEY, "Friday Party", MIDDAY_TS + 60,
                             host="host1")
    assert party is not None and mgr.start_party(party)
    rival = mgr.request_track(party, "99", "Rival Song")
    assert rival is not None
    assert mgr.vote_track(party, "55", rival["id"])
    assert mgr.vote_track(party, "77", rival["id"])
    with mock.patch.object(parties_mod, "grant_dj_request_token",
                           lambda *a, **k: 0):
        out = rt._control_gshop("buy dj_request Midnight City", _gmsg())
    assert "jumps the party queue!" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 50
    party = mgr.store.live(_GKEY)
    mine = [t for t in party.queue if t.get("by") == "55"]
    assert len(mine) == 1
    assert mine[0].get("priority") is True, \
        "the paid track must jump the queue even when the token grant never lands"
    assert party.queue_ranked()[0].get("by") == "55"
    assert mgr.store.dj_token_count(_GKEY, "55") == 0


def test_gshop_dj_request_never_loses_paid_buy_to_failure(tmp_path):
    # Slice 204: the live inline handler had no try/except at all,
    # so a raise from the token-banking step (or the queue attempt)
    # escaped _control_gshop AFTER the 50 sparks were charged —
    # the buyer paid and got no reply and no token.  The fallback
    # is the removed _gshop_dj_request's shape: re-grant the token
    # via a fresh store (best effort) and return the banked reply.
    # Slice 229: the leg-2 party's starts_at seed is MIDDAY_TS + 60
    # (same freeze-safe shape as the jumps-queue test above —
    # production only checks starts_at <= 0, no driven path
    # compares it to the real clock).
    from unittest import mock

    from nomorals.community import parties as parties_mod
    from nomorals.community.parties import _party_manager
    from tests.frozen_clock import MIDDAY_TS

    def _boom(*a, **k):
        raise RuntimeError("token store exploded")

    # Leg 1: the banking step itself raises (no live party).
    rt, surface, _ = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    with mock.patch.object(parties_mod, "grant_dj_request_token", _boom):
        out = rt._control_gshop("buy dj_request Midnight City", _gmsg())
    assert out is not None and "banked" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 50
    mgr = _party_manager(rt.context)
    assert mgr.store.dj_token_count(_GKEY, "55") == 1, \
        "the fallback must still bank the paid token"

    # Leg 2: the queue attempt raises (live party) — same fallback.
    # (Fresh subdir: leg 1 already banked one token in tmp_path.)
    rt, surface, _ = _gshop_rig(tmp_path / "leg2")
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    mgr = _party_manager(rt.context)
    party = mgr.create_party(_GKEY, "Friday Party", MIDDAY_TS + 60,
                             host="host1")
    assert party is not None and mgr.start_party(party)
    with mock.patch.object(parties_mod.PartyManager, "request_track",
                           side_effect=RuntimeError("queue exploded")):
        out = rt._control_gshop("buy dj_request Midnight City", _gmsg())
    assert out is not None and "banked" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 50
    assert mgr.store.dj_token_count(_GKEY, "55") == 1


def test_gshop_nickname_change_asks_for_arg_without_arg(tmp_path):
    # Slice 176: the slice-159 leftover — ``nickname_change``
    # shares the same _ARG_PROMPTS pending-ask branch.  A bare
    # ``buy nickname_change`` asks for the name and takes no
    # sparks; the buyer's plain-text reply completes the buy
    # (20 sparks, nickname set for a week).  One-shot: a second
    # reply is ordinary chat and neither charges nor renames.
    rt, surface, _ = _gshop_rig(tmp_path)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy nickname_change", _gmsg())
    assert "what should your group nickname be?" in out, out
    assert "/gshop buy nickname_change <your answer>" in out, out
    ask = surface._extras(_GKEY).get("pending_ask") or {}
    assert ask.get("kind") == "gshop_arg", ask
    assert ask.get("item_id") == "nickname_change", ask
    assert ask.get("by") == "55", ask
    assert surface.economy.balance(_GKEY, "55") == before
    assert surface.economy.nickname(_GKEY, "55") == ""
    out = rt._resolve_pending_ask(surface, _GKEY,
                                  _gmsg(text="DJ Bola"))
    assert out is not None and "DJ Bola" in out, out
    assert surface.economy.balance(_GKEY, "55") == before - 20
    assert surface.economy.nickname(_GKEY, "55") == "DJ Bola"
    assert not (surface._extras(_GKEY).get("pending_ask") or {})
    assert rt._resolve_pending_ask(
        surface, _GKEY, _gmsg(text="DJ Bola")) is None
    assert surface.economy.balance(_GKEY, "55") == before - 20
    assert surface.economy.nickname(_GKEY, "55") == "DJ Bola"


def test_gshop_sticker_refuses_when_room_unclaimed(tmp_path):
    rt, surface, sent_media = _gshop_rig(tmp_path, gate=False)
    _gfund(surface)
    before = surface.economy.balance(_GKEY, "55")
    out = rt._control_gshop("buy custom_sticker a gold rocket", _gmsg())
    assert "not spent" in out, out
    assert surface.economy.balance(_GKEY, "55") == before
    assert sent_media == []
