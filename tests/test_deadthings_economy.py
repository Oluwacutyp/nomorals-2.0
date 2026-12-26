"""Dead-things revival — shop / reward ladder / economy / quests / tokens.

One test per revived behaviour, with the refusal-before-spending
and refund paths alongside the success paths:

- D-1 ladder prestige stored + rendered (not display-only)
- D-2 the two ungrantable achievements (+ raid_mvp title)
- D-3 achievement progress fed from the grant path + rendered
- D-4 TokenEconomy transfer/admin surface + /tokens command
- B-1 game gems ⇄ estate gems conversion leg
- B-3 DM read-only balance listing per group
- C-1 the economy tool for the brain
- C-3 group-quest cycle paying a quiet group (scheduled form)
- C-4 Devon's own wallet (earns/spends as herself)
"""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

from nomorals.community.group_exchange import (
    GemExchange,
    gem_forward_estate,
    gem_reverse_game,
    render_gem_purses,
)
from nomorals.community.token_economy import TokenEconomy
from nomorals.games import achievements as ach
from nomorals.games import economy as game_econ
from nomorals.games.reward_ladder import (
    apply_reward,
    prestige_badges,
    prestige_line,
    prestige_title,
    reward_for,
)
from nomorals.games.titles import TitleStore, unlock_title_for_achievement
from nomorals.social.chat.group_surface import GroupStore, GroupSurface
from nomorals.storage.db import Database
from tests.frozen_clock import MIDDAY_TS

KEY = "telegram-bot:-1001234567"
KEY2 = "telegram-bot:-1007654321"
NOW = MIDDAY_TS


# ── rigs ─────────────────────────────────────────────────────────────

def _memdb() -> Database:
    db = Database(":memory:")
    db.migrate()
    return db


def _surface(tmp_path: Path) -> GroupSurface:
    return GroupSurface(GroupStore(tmp_path / "g.json").load())


class _Adapter:
    def __init__(self, admins=()):
        self.admins = set(admins)

    def admin_member(self, chat, user_id):
        return {"status": "administrator"
                if str(user_id) in self.admins else "member"}


def _rt(tmp_path: Path, *, admins=("99",)):
    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin

    class _RT(RuntimeGroupMixin):
        def _group_adapter(self, platform):
            return _Adapter(admins)

        def _is_operator(self, message):
            return False

    rt = _RT()
    rt._group_surface_obj = _surface(tmp_path)
    return rt, rt._group_surface_obj


def _msg(*, key=KEY, sender_id="55", sender="Bola", username="bola",
         kind="group", platform="telegram-bot"):
    return SimpleNamespace(
        chat=SimpleNamespace(key=key, platform=platform,
                             kind=kind, title="Builders"),
        sender_id=sender_id, sender=sender,
        sender_username=username, text="", meta={},
        message_id="1")


def _seed(surface, amount=300, *, key=KEY, user_id="55", name="Bola",
          username="bola") -> int:
    """Presence + game awards across past weeks (earn caps are real)."""
    surface.handle_message(key, user_id, username=username,
                           name=name, text="hello group")
    base = MIDDAY_TS
    remaining, step = amount, 0
    while remaining > 0:
        chunk = min(190, remaining)
        surface.game_award(key, user_id, chunk, "ttt",
                           now=base - step * 8 * 86400)
        remaining -= chunk
        step += 1
    return surface.economy.balance(key, user_id)


def _token(tmp_path: Path, surface, key=KEY) -> TokenEconomy:
    return TokenEconomy(key, data_dir=surface.economy.data_dir)


def _verified_token(tmp_path: Path, surface, member="55",
                    key=KEY) -> TokenEconomy:
    tok = _token(tmp_path, surface, key)
    tok.verify(member, f"id-{member}")
    return tok


class _FakeRegistry:
    """Minimal registry: captures @register decorators."""

    def __init__(self, context):
        self.context = context
        self.tools: dict[str, object] = {}

    def register(self, name, description="", capability=None,
                 confirm=False):
        def deco(fn):
            self.tools[name] = fn
            return fn
        return deco


def _economy_tool(tmp_path: Path, db):
    """(tool fn, context surface) for nomorals/tools/economy.py."""
    from nomorals.tools import economy as econ_tool
    context = SimpleNamespace(
        db=db,
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    registry = _FakeRegistry(context)
    econ_tool.register(registry)
    surface = econ_tool._surface(context)
    return registry.tools["economy"], surface, econ_tool


def _engine(db):
    from nomorals.games.engine import GameEngine

    class Ctx:
        pass

    ctx = Ctx()
    ctx.db = db
    return GameEngine(ctx, send=lambda chat, text: None)


# ── D-1: ladder prestige is real ─────────────────────────────────────

def test_d1_impossible_prestige_stored_and_rendered():
    db = _memdb()
    reward = reward_for("impossible")
    out = apply_reward(db, "telegram:55", reward, player_name="Bola")
    assert out["badges_new"] == ["Impossible Mind"]
    assert out["title_new"] == "Grandmaster of the Impossible"
    assert out["shoutout"] is True
    assert out["shoutout_text"] is not None
    assert "Bola" in out["shoutout_text"]
    assert "Impossible Mind" in out["shoutout_text"]
    assert prestige_badges(db, "telegram:55") == ["Impossible Mind"]
    assert prestige_title(db, "telegram:55") \
        == "Grandmaster of the Impossible"
    line = prestige_line(db, "telegram:55")
    assert "🏅 Impossible Mind" in line
    assert "👑 Grandmaster of the Impossible" in line


def test_d1_reapply_is_idempotent():
    db = _memdb()
    reward = reward_for("impossible")
    apply_reward(db, "telegram:55", reward)
    again = apply_reward(db, "telegram:55", reward)
    assert again["badges_new"] == []
    assert again["title_new"] is None
    assert prestige_badges(db, "telegram:55") == ["Impossible Mind"]


def test_d1_master_badge_only_no_shoutout():
    db = _memdb()
    out = apply_reward(db, "telegram:55", reward_for("master"))
    assert out["badges_new"] == ["Master of Numbers"]
    assert out["title_new"] is None
    assert out["shoutout"] is False
    assert out["shoutout_text"] is None
    assert prestige_title(db, "telegram:55") == ""


def test_d1_easy_grants_no_prestige():
    db = _memdb()
    out = apply_reward(db, "telegram:55", reward_for("easy"))
    assert out["badges_new"] == [] and out["title_new"] is None
    assert prestige_line(db, "telegram:55") == ""


def test_d1_streak_badge_stored_too():
    db = _memdb()
    out = apply_reward(db, "telegram:55",
                       reward_for("hard", streak_days=30))
    assert "Month of Fire" in out["badges_new"]
    assert "Month of Fire" in prestige_badges(db, "telegram:55")


# ── D-2: the two ungrantable achievements ────────────────────────────

def test_d2_pvp_streak_grants_at_three_only():
    db = _memdb()
    assert ach.check_pvp_streak(db, "p1", 2) == []
    assert ach.check_pvp_streak(db, "p1", 3) == ["Duel Master"]
    assert {a["id"] for a in ach.get_achievements(db, "p1")} \
        == {"arena_pvp_streak_3"}
    # a fourth straight win re-grants nothing
    assert ach.check_pvp_streak(db, "p1", 4) == []


def test_d2_raid_mvp_top_dealer_and_title():
    db = _memdb()
    results = [{"player_key": "a", "damage": 50},
               {"player_key": "b", "damage": 120},
               {"player_key": "c", "damage": 30}]
    assert ach.award_raid_mvp(db, results) == "b"
    assert {a["id"] for a in ach.get_achievements(db, "b")} \
        == {"arena_raid_mvp"}
    assert {a["id"] for a in ach.get_achievements(db, "a")} == set()
    # the knock-on title unlocks with the achievement
    assert "raid_mvp" in TitleStore(db).unlocked("b")
    assert "raid_mvp" not in TitleStore(db).unlocked("a")


def test_d2_raid_mvp_no_damage_is_none():
    db = _memdb()
    assert ach.award_raid_mvp(db, []) is None
    assert ach.award_raid_mvp(
        db, [{"player_key": "a", "damage": 0}]) is None
    assert ach.get_achievements(db, "a") == []


def test_d2_raid_mvp_tie_goes_to_first_listed():
    db = _memdb()
    results = [{"player_key": "first", "dmg": 90},
               {"player_key": "second", "damage_dealt": 90}]
    assert ach.award_raid_mvp(db, results) == "first"


def test_d2_title_helper_is_explicit_and_idempotent():
    db = _memdb()
    assert unlock_title_for_achievement(
        db, "p1", "arena_raid_mvp") == ["Raid MVP"]
    assert unlock_title_for_achievement(
        db, "p1", "arena_raid_mvp") == []


# ── D-3: progress fed + rendered ─────────────────────────────────────

def test_d3_feed_progress_unlocks_and_bars():
    db = _memdb()
    newly = ach.feed_progress(
        db, "p1", games_played=10, wins=25, arena_streak=7,
        dual_casts=10)
    assert "Game Night" in newly
    assert "Winner Circle" in newly
    assert "On Fire" in newly
    assert "Weaver" in newly
    assert ach.get_progress(db, "p1", "arena_streak_10") == (7, 10)
    bar = ach.progress_text(db, "p1", "arena_streak_10")
    assert bar.startswith("Unstoppable")
    assert "7/10" in bar and "█" in bar and "░" in bar
    assert ach.get_progress(db, "p1", "arena_streak_20") == (7, 20)


def test_d3_direct_grant_feeds_progress_table():
    db = _memdb()
    assert ach.get_progress(db, "p1", "wins_25") == (0, 25)
    assert ach.unlock_achievement(db, "p1", "wins_25") is True
    assert ach.get_progress(db, "p1", "wins_25") == (25, 25)
    assert "25/25" in ach.progress_text(db, "p1", "wins_25")


def test_d3_feed_is_cumulative_not_double_counting():
    db = _memdb()
    ach.feed_progress(db, "p1", games_played=6)
    assert ach.get_progress(db, "p1", "games_10") == (6, 10)
    ach.feed_progress(db, "p1", games_played=10)
    assert ach.get_progress(db, "p1", "games_10") == (10, 10)
    # re-feeding the same total adds nothing
    ach.feed_progress(db, "p1", games_played=10)
    assert ach.get_progress(db, "p1", "games_10") == (10, 10)


def test_d3_render_progress_marks_unlocked():
    db = _memdb()
    ach.feed_progress(db, "p1", games_played=10)
    text = ach.render_progress(db, "p1", "Bola")
    assert "Bola" in text
    assert "Game Night" in text and "✅" in text
    assert "War Machine" in text and "0/20" in text
    lines = ach.progress_lines(db, "p1")
    assert len(lines) == len(ach.TRACKED_ACHIEVEMENTS) == 16


# ── B-1: gem conversion ──────────────────────────────────────────────

def _gem_rig(tmp_path: Path):
    db = _memdb()
    surface = _surface(tmp_path)
    return db, surface


def test_b1_gem_convert_game_to_estate(tmp_path):
    db, surface = _gem_rig(tmp_path)
    gx = GemExchange(db, surface.estate)
    game_econ.grant_gems(db, "telegram:55", 5, reason="test")
    assert gem_forward_estate(2, 10) == 20
    out = gx.convert_game_to_estate(KEY, "55", "telegram:55", 2)
    assert out["ok"], out
    assert out["estate_credited"] == 20
    assert out["game_gems"] == 3 and out["estate_gems"] == 20


def test_b1_gem_round_trip_always_loses(tmp_path):
    db, surface = _gem_rig(tmp_path)
    gx = GemExchange(db, surface.estate)
    surface.estate.credit_gems(KEY, "55", 100, source="rent",
                               reason="test")
    out = gx.convert_estate_to_game(KEY, "55", "telegram:55", 100)
    assert out["ok"], out
    # 100 estate → 10 whole game gems, minus the 15% spread → 8
    assert out["game_credited"] == gem_reverse_game(100, 10, {
        "gem_spread_bps": 1500}) == 8
    back = gx.convert_game_to_estate(KEY, "55", "telegram:55", 8)
    assert back["ok"] and back["estate_credited"] == 80
    assert back["estate_credited"] < 100  # the round trip lost 20


def test_b1_gem_convert_refusals_move_nothing(tmp_path):
    db, surface = _gem_rig(tmp_path)
    gx = GemExchange(db, surface.estate)
    game_econ.grant_gems(db, "telegram:55", 3, reason="test")
    surface.estate.credit_gems(KEY, "55", 40, source="rent",
                               reason="test")
    # insufficient game gems
    out = gx.convert_game_to_estate(KEY, "55", "telegram:55", 9)
    assert not out["ok"] and "not 9" in out["error"]
    assert game_econ.gem_balance(db, "telegram:55") == 3
    assert surface.estate.gems_balance(KEY, "55") == 40
    # too small to buy one game gem back (needs 10 estate pre-spread)
    out = gx.convert_estate_to_game(KEY, "55", "telegram:55", 5)
    assert not out["ok"]
    assert surface.estate.gems_balance(KEY, "55") == 40
    # disabled leg
    out = gx.convert_game_to_estate(
        KEY, "55", "telegram:55", 1, {"gem_enabled": False})
    assert not out["ok"] and "off" in out["error"]
    # weekly cap: 2 game gems/week, unlimited is NOT the cap here
    cfg = {"gem_max_per_week": 2}
    out = gx.convert_game_to_estate(KEY, "55", "telegram:55", 3, cfg)
    assert not out["ok"] and "cap" in out["error"]
    assert gx.convert_game_to_estate(
        KEY, "55", "telegram:55", 2, cfg)["ok"]
    assert not gx.convert_game_to_estate(
        KEY, "55", "telegram:55", 1, cfg)["ok"]
    # the default (0) really is unlimited
    assert gx.quote(KEY, "55", "telegram:55",
                    {"gem_max_per_week": 0})["cap_left"] is None


def test_b1_gem_purses_labelled_distinctly(tmp_path):
    db, surface = _gem_rig(tmp_path)
    game_econ.grant_gems(db, "telegram:55", 7, reason="test")
    surface.estate.credit_gems(KEY, "55", 11, source="rent",
                               reason="test")
    text = render_gem_purses(db, surface.estate, KEY, "55",
                             "telegram:55")
    assert "game 💎: 7" in text
    assert "estate 💎: 11" in text
    assert text.count("💎") >= 2


# ── D-4: TokenEconomy surface ────────────────────────────────────────

def test_d4_token_transfer_moves_both_legs(tmp_path):
    surface = _surface(tmp_path)
    sender = _verified_token(tmp_path, surface, "55")
    _verified_token(tmp_path, surface, "77")
    sender.earn("55", 400, "quest", reason="test")
    assert sender.balance("55") == 400
    assert sender.transfer("55", "77", 150, reason="thanks") is True
    assert sender.balance("55") == 250
    assert sender.balance("77") == 150
    kinds = [e.kind for e in sender.entries("55")]
    assert "transfer_out" in kinds


def test_d4_token_transfer_insufficient_refused_intact(tmp_path):
    surface = _surface(tmp_path)
    tok = _verified_token(tmp_path, surface, "55")
    _verified_token(tmp_path, surface, "77")
    tok.earn("55", 50, "quest", reason="test")
    assert tok.transfer("55", "77", 100) is False
    assert tok.balance("55") == 50
    assert tok.balance("77") == 0


def test_d4_token_flagged_account_cannot_transfer_until_cleared(tmp_path):
    surface = _surface(tmp_path)
    tok = _verified_token(tmp_path, surface, "55")
    _verified_token(tmp_path, surface, "77")
    tok.earn("55", 400, "quest", reason="test")
    tok._flag("55", "velocity_transfer", "test tripwire")
    assert tok.is_flagged("55") is True
    assert tok.transfer("55", "77", 10) is False
    assert tok.balance("55") == 400  # nothing moved
    assert tok.clear_flag("55") >= 1
    assert tok.is_flagged("55") is False
    assert tok.transfer("55", "77", 10) is True


def test_d4_token_clear_clears_persisted_flags_too(tmp_path):
    surface = _surface(tmp_path)
    tok = _verified_token(tmp_path, surface, "55")
    surface.economy._flag(KEY, "55", "alt_farming", "shared device")
    assert tok.is_flagged("55") is True
    assert tok.clear_flag("55", by="99") >= 1
    assert tok.is_flagged("55") is False
    # audit history survives the clear, marked cleared
    history = tok.flags("55", include_cleared=True)
    assert history and history[0].get("cleared_at")
    assert tok.flags("55") == []


def test_d4_token_reverse_and_verify_ledger(tmp_path):
    surface = _surface(tmp_path)
    tok = _verified_token(tmp_path, surface, "55")
    entry = tok.earn("55", 100, "quest", reason="test")
    assert entry is not None
    rev = tok.reverse(entry.entry_id)
    assert rev is not None and rev.amount == -100
    assert tok.balance("55") == 0
    assert tok.reverse(entry.entry_id) is None  # already reversed
    report = tok.verify_ledger()
    assert report["sequential_ids"] is True
    assert report["reversals_balanced"] is True


def test_d4_token_to_treasury_refuses_over_balance(tmp_path):
    surface = _surface(tmp_path)
    tok = _verified_token(tmp_path, surface, "55")
    tok.earn("55", 100, "quest", reason="test")
    assert tok.to_treasury("55", 150) is False
    assert tok.balance("55") == 100
    assert tok.to_treasury("55", 40) is True
    assert tok.balance("55") == 60
    assert tok.treasury_balance() == 40


# ── D-4: /tokens command ─────────────────────────────────────────────

def test_d4_tokens_command_transfer_and_refusals(tmp_path):
    rt, surface = _rt(tmp_path)
    before_sender = _seed(surface, 300)
    before_target = _seed(surface, 100, user_id="77", name="Crim",
                          username="crim")
    out = rt._control_tokens("transfer crim 100", _msg())
    assert "sent 100" in out, out
    assert surface.economy.balance(KEY, "55") == before_sender - 100
    assert surface.economy.balance(KEY, "77") == before_target + 100
    out = rt._control_tokens("transfer crim 99999", _msg())
    assert "Nothing moved" in out
    assert surface.economy.balance(KEY, "55") == before_sender - 100
    out = rt._control_tokens("transfer nobody 10", _msg())
    assert "couldn't find nobody" in out, out
    out = rt._control_tokens("", _msg())
    assert "your tokens" in out


def test_d4_tokens_command_admin_surface(tmp_path):
    rt, surface = _rt(tmp_path)
    _seed(surface, 300)
    admin = _msg(sender_id="99", sender="Boss", username="boss")
    out = rt._control_tokens("verify", admin)
    assert "ledger is sound" in out, out
    out = rt._control_tokens("flags", admin)
    assert "no active token flags" in out, out
    surface.economy._flag(KEY, "55", "velocity_transfer", "test")
    out = rt._control_tokens("flags", admin)
    assert "55" in out and "velocity_transfer" in out, out
    out = rt._control_tokens("clear 55", admin)
    assert "cleared 1" in out, out
    out = rt._control_tokens("flags", admin)
    assert "no active token flags" in out, out
    # non-admins cannot touch the admin verbs
    out = rt._control_tokens("clear 55", _msg())
    assert "admin job" in out
    out = rt._control_tokens("verify", _msg())
    assert "admin job" in out


def test_d4_tokens_command_reverse(tmp_path):
    rt, surface = _rt(tmp_path)
    _seed(surface, 300)
    admin = _msg(sender_id="99", sender="Boss", username="boss")
    # earn then reverse entry #1 via the admin verb
    tok = _token(tmp_path, surface)
    tok.verify("55", "id-55")
    entry = tok.earn("55", 100, "quest", reason="test")
    assert entry is not None
    out = rt._control_tokens(f"reverse {entry.entry_id}", admin)
    assert "reversed entry" in out, out
    out = rt._control_tokens(f"reverse {entry.entry_id}", admin)
    assert "already reversed" in out, out


# ── B-3: DM balance listing ──────────────────────────────────────────

def test_b3_dm_balance_lists_per_group_read_only(tmp_path):
    rt, surface = _rt(tmp_path)
    _seed(surface, 300)
    _seed(surface, 120, key=KEY2)
    dm = _msg(kind="dm", key="telegram-bot:55")
    out = rt._control_balance(dm)
    assert "read-only" in out, out
    assert "305" in out and "125" in out, out
    assert "quests" in out, out
    # no spending happened from the DM
    assert surface.economy.balance(KEY, "55") == 305
    assert surface.economy.balance(KEY2, "55") == 125


def test_b3_dm_balance_empty_is_honest(tmp_path):
    rt, surface = _rt(tmp_path)
    dm = _msg(kind="dm", key="telegram-bot:55")
    out = rt._control_balance(dm)
    assert "no balances" in out, out


# ── C-3: quest cycle on the tick ─────────────────────────────────────

def test_c3_quest_notices_pay_quiet_group(tmp_path):
    _rt_obj, surface = _rt(tmp_path)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    econ = surface.economy
    for _i in range(500):
        econ.record_activity(KEY, "55", "message", now=NOW)
    surface._extras(KEY)["quest_check_at"] = 0
    before = econ.treasury_balance(KEY)
    notices = surface.group_quest_notices(KEY, now=NOW + 10)
    assert notices, "quiet group got no quest bonus"
    text, top = notices[0]
    assert "Loud Week" in text, text
    assert top == "55"
    assert econ.treasury_balance(KEY) >= before + 150
    # paid once per period: the next tick pays nothing
    assert surface.group_quest_notices(KEY, now=NOW + 20) == []


# ── C-1 + C-4: the economy tool + Devon's wallet ─────────────────────

def test_c1_economy_tool_balance_buy_and_refusal(tmp_path):
    db = _memdb()
    eng = _engine(db)
    from nomorals.tools import economy as econ_tool
    econ_tool.devon_earn(eng.store, db, 500, "seed")
    fn, _surface, _mod = _economy_tool(tmp_path, db)
    out = fn(action="balance")
    assert out["ok"] and out["coins"] == 500, out
    assert out["player"] == "devon:devon"
    # The charge is the DYNAMIC price, not list: the 500-coin seed
    # creates earn velocity, and dynamic_price bends the 80-coin
    # list price (games-economy). Assert the exact dynamic charge.
    from nomorals.games.economy import dynamic_price
    expected_price = dynamic_price(80, db)
    out = fn(action="buy", item="hint_scroll")
    assert out["ok"] is True, out
    assert out["balance"] == 500 - expected_price, out
    out = fn(action="buy", item="keycard")
    assert out["ok"] is False, out
    assert "Nothing was spent" in out["error"] or "has" in out["error"]
    assert fn(action="balance")["coins"] == 500 - expected_price
    out = fn(action="buy", item="no_such_item")
    assert out["ok"] is False


def test_c4_devon_wallet_earns_spends_and_refuses(tmp_path):
    db = _memdb()
    eng = _engine(db)
    from nomorals.tools import economy as econ_tool
    assert econ_tool.devon_wallet(eng.store, db)["coins"] == 0
    assert econ_tool.devon_earn(eng.store, db, 250, "won a game") == 250
    assert econ_tool.devon_spend(eng.store, 100, "bought a scroll") == 150
    assert econ_tool.devon_spend(eng.store, 999, "too much") is None
    wallet = econ_tool.devon_wallet(eng.store, db)
    assert wallet["coins"] == 150  # refusal moved nothing
    assert wallet["player"] == "devon:devon"


def test_c1_economy_tool_quests_claim_pay(tmp_path):
    db = _memdb()
    fn, surface, _mod = _economy_tool(tmp_path, db)
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    surface.handle_message(KEY, "77", username="crim", name="Crim",
                           text="hi")
    _seed(surface, 300)
    econ = surface.economy
    # activities land "today" (real clock): quest_progress reads
    # the current period, so the seed time has to match it.
    for _i in range(3):
        econ.record_activity(KEY, "55", "helpful_answer",
                             now=time.time())
    out = fn(action="quests", group=KEY, player="telegram:55")
    assert out["ok"] and "ready to claim" in out["note"], out
    out = fn(action="claim", group=KEY, player="telegram:55",
             quest="helpful_3")
    assert out["ok"] and out["amount"] == 30, out
    out = fn(action="claim", group=KEY, player="telegram:55",
             quest="helpful_3")
    assert out["ok"] is False  # already claimed this period
    before = econ.balance(KEY, "55")
    before_target = econ.balance(KEY, "77")
    out = fn(action="pay", group=KEY, player="telegram:55",
             target="77", amount=50)
    assert out["ok"], out
    # the gross leaves the sender; the recipient gets the net
    # after the group's treasury tax (fee leg, stated in out)
    assert econ.balance(KEY, "55") == before - 50
    assert econ.balance(KEY, "77") == before_target + out["net"]
    assert out["fee"] + out["net"] == 50
    out = fn(action="pay", group=KEY, player="telegram:55",
             target="77", amount=99999)
    assert out["ok"] is False and "Nothing moved" in out["error"]
    assert econ.balance(KEY, "55") == before - 50


def test_c1_economy_tool_achievement_progress_without_group(tmp_path):
    db = _memdb()
    fn, _surface, _mod = _economy_tool(tmp_path, db)
    out = fn(action="quests", player="telegram:55")
    assert out["ok"] and "Game Night" in out["note"], out
    assert "0/10" in out["note"]


def test_c1_economy_tool_gems_and_convert(tmp_path):
    db = _memdb()
    fn, surface, _mod = _economy_tool(tmp_path, db)
    from nomorals.tools.economy import DEVON_PLAYER_KEY
    surface.handle_message(KEY, "55", username="bola", name="Bola",
                           text="hi")
    game_econ.grant_gems(db, DEVON_PLAYER_KEY, 10, reason="test")
    surface.estate.credit_gems(KEY, "devon", 50, source="rent",
                               reason="test")
    out = fn(action="gems", group=KEY)
    assert out["ok"], out
    assert "game 💎" in out["note"] and "estate 💎" in out["note"], out
    out = fn(action="convert", group=KEY, direction="game_to_estate",
             amount=2)
    assert out["ok"] and out["estate_credited"] == 20, out
    out = fn(action="convert", group=KEY, direction="estate_to_game",
             amount=999)
    assert out["ok"] is False  # insufficient estate gems: refused whole
    out = fn(action="wallet")
    assert out["ok"] and out["coins"] == 0 and out["gems"] == 8, out


def test_c1_economy_tool_unknown_action(tmp_path):
    db = _memdb()
    fn, _surface, _mod = _economy_tool(tmp_path, db)
    out = fn(action="explode")
    assert out["ok"] is False and "unknown action" in out["error"]
