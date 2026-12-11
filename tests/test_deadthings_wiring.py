"""Coordinator wiring tests for the dead-things revival round.

These cover the integration points that lived between the four
fix agents' file ownerships: the research dispatch grant, ladder
prestige rendering on the leaderboard, the /tokens + public-menu
registrations, and the dj_request shop contract.
"""
from __future__ import annotations

from types import SimpleNamespace


def test_research_dispatch_carries_net_out_grant():
    """web_search/web_fetch are NET_OUT tools and the registry is
    deny-closed for bare calls — the research dispatch must carry
    the explicit minimal grant or every search/fetch is refused."""
    from nomorals.core.policy import Capability
    from nomorals.research.pipeline import _dispatch_calls

    seen = []

    class _Rec:
        def call(self, name, *, actor="", capabilities=None, **kwargs):
            seen.append((name, capabilities))
            return SimpleNamespace(ok=True, value={})

    _dispatch_calls(_Rec(), [("web_search", {"query": "x"}),
                             ("web_fetch", {"url": "https://e.com"})])
    assert [n for n, _ in seen] == ["web_search", "web_fetch"]
    assert all(c is not None and c.grants(Capability.NET_OUT)
               for _, c in seen)


def test_tokens_command_registered():
    from nomorals.social.chat.control import (
        CONTROL_COMMANDS,
        PUBLIC_GAME_COMMANDS,
    )
    assert "tokens" in CONTROL_COMMANDS
    # B2: every runnable game is on the public menu now.
    for kind in ("blackjack", "roulette", "slots", "gomoku",
                 "reversi", "checkers", "sudoku", "anagram",
                 "cryptogram", "pvp", "raid", "laser"):
        assert kind in PUBLIC_GAME_COMMANDS, kind
    # /arena is the content arena — never a game menu entry.
    assert "arena" not in PUBLIC_GAME_COMMANDS


def test_leaderboard_render_shows_ladder_prestige(tmp_path):
    """D-1: a badge/title earned on the reward ladder renders on
    the leaderboard line (and only for the player who earned it)."""
    from nomorals.games.players import Leaderboard, Player, PlayerStore
    from nomorals.games.reward_ladder import apply_reward, reward_for
    from nomorals.storage.db import Database

    db = Database(str(tmp_path / "games.db"))
    db.migrate()
    store = PlayerStore(db)
    ana = Player.from_sender("telegram", "1", "Ana")
    bo = Player.from_sender("telegram", "2", "Bo")
    store.record_outcome(ana, won=True, game="math", points=10)
    store.record_outcome(bo, won=True, game="math", points=5)

    reward = reward_for("impossible", first_clear=True)
    prestige = apply_reward(db, ana.key, reward, player_name="Ana")
    assert prestige["badges_new"] or prestige["title_new"]

    text = Leaderboard(store).render()
    # names render in a styled font; the prestige line is plain.
    assert "🏅 Impossible Mind" in text
    assert "👑 Grandmaster of the Impossible" in text
    # exactly one board line carries prestige — Ana's, not Bo's
    assert sum("🏅" in l for l in text.splitlines()) == 1


def test_dj_request_shop_contract(tmp_path):
    """The shop refuses before charging when no party is live, and
    the banked token survives the party ending."""
    from nomorals.community.parties import (
        Party,
        PartyStore,
        dj_request_purchase_check,
        grant_dj_request_token,
    )

    store = PartyStore(tmp_path / "parties")
    ok, reason = dj_request_purchase_check("telegram:1", store=store)
    assert ok is False and "no party is live" in reason

    party = Party(id="p1", group_id="telegram:1", title="Friday",
                  state="live")
    store.put(party)
    ok, _ = dj_request_purchase_check("telegram:1", store=store)
    assert ok is True
    assert grant_dj_request_token("telegram:1", "ada",
                                  store=store) == 1

    party.state = "ended"
    store.put(party)
    # token survives the party ending — nothing to refund
    assert store.dj_token_count("telegram:1", "ada") == 1
    assert store.take_dj_token("telegram:1", "ada") is True
    assert store.dj_token_count("telegram:1", "ada") == 0
