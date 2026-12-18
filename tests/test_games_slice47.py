"""Implementation slice 47 — slices 39/40/41 leftovers.

* UNO: race-to-500 points target across hands (0 = no target) and
  playing the just-drawn card at once.
* Clicker: mid-game wallet spending (buy upgrades with wallet
  coins while the table runs), engine-drained, rollback on a
  moved balance.
* Guess-the-song: queue-vote battle mode and standalone audio-clip
  mode (no live party needed).
* Bounty: the live bonus (not a hardcoded 25) pays on real
  arena/duel settles, and only there.
* Scavenger: live photo attachment plumbing — an attached photo's
  file id / bytes hash flows into the hunt's photo proof and the
  admin-confirm path.
"""
from __future__ import annotations

import os
import random
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.games import tournaments_seasons as ts
from nomorals.games.deepening import clicker_load
from nomorals.games.engine import GameEngine, game_modes
from nomorals.games.games.arcade import (
    CLICKER_UPGRADES, ClickerGame, clicker_upgrade_cost,
)
from nomorals.games.games.cards import UnoGame, uno_points_target
from nomorals.games.games.easy import (
    GUESS_SONG_BATTLE_POOL, GUESS_SONG_BATTLE_VOTE_POINTS,
    GuessSongGame, install_guesssong_party_bridge,
)
from nomorals.games import ghosts as ghosts_mod
from nomorals.games import invent as invent_mod
from nomorals.games import tournaments as tourn_mod
from nomorals.games import tournaments_seasons as seasons_mod
from nomorals.games.players import Player
from nomorals.storage.db import Database

ANA = Player.from_sender("telegram", "u1", "Ana")
BO = Player.from_sender("telegram", "u2", "Bo")
G1 = "telegram:g-bounty"


class Ctx:
    def __init__(self, db: Database, community_dir=None):
        self.db = db
        self.settings = SimpleNamespace(community_dir=community_dir)


def _make_engine(tmp=None):
    db = Database(":memory:")
    db.migrate()
    sent: list[tuple[str, str]] = []
    ctx = Ctx(db, str(tmp / "community") if tmp else None)
    engine = GameEngine(ctx, send=lambda c, t: sent.append((c, t)))
    return engine, db, sent


class _EngineCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        for sub in ("ghosts", "seasons", "tournaments", "invent", "async"):
            (self.tmp / sub).mkdir(parents=True, exist_ok=True)
        self._patches = [
            mock.patch.object(ghosts_mod, "ghost_dir",
                              return_value=self.tmp / "ghosts"),
            mock.patch.object(seasons_mod, "seasons_root",
                              return_value=self.tmp / "seasons"),
            mock.patch.object(tourn_mod, "tournament_dir",
                              return_value=self.tmp / "tournaments"),
            mock.patch.object(invent_mod, "invention_dir",
                              return_value=self.tmp / "invent"),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)
        self.engine, self.db, self.sent = _make_engine(self.tmp)

    def tearDown(self):
        try:
            self.engine.shutdown()
        except Exception:  # noqa: BLE001
            pass
        self.db.close()

    def _room(self, game, chat="local:s47", host=ANA, kind="dm", **kw):
        room, _msgs = self.engine.start(chat, game, host, kind=kind, **kw)
        return room


# ── UNO: race-to-500 ─────────────────────────────────────────────────────

class UnoRaceTests(_EngineCase):
    def _uno_room(self, chat="local:uno47", **kw):
        return self._room("uno", chat, **kw)

    def _set_table(self, room, hands, top, color=None, pending=0,
                   stack_kind=None):
        s = room.state
        s["hands"] = dict(hands)
        s["discard"] = [top]
        s["color"] = color or top.split(None, 1)[0]
        s["pending"] = pending
        s["stack_kind"] = stack_kind
        room.turn = 0

    def _win_hand(self, room, chat, hand, others, top="red 9"):
        """Ana holds one playable card and goes out with it; the
        other hands are worth ``others`` points in total."""
        ai1 = room.players[1]
        self._set_table(room, {ANA.key: hand,
                               ai1.key: others},
                        top)
        return self.engine.move(chat, f"{hand[0]} uno", ANA)

    def test_points_target_knob_defaults_500_and_reads_env(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_GAMES_UNO_POINTS_TARGET", None)
            self.assertEqual(uno_points_target(), 500)
        with mock.patch.dict(os.environ,
                             {"NM_GAMES_UNO_POINTS_TARGET": "250"}):
            self.assertEqual(uno_points_target(), 250)
        with mock.patch.dict(os.environ,
                             {"NM_GAMES_UNO_POINTS_TARGET": "0"}):
            self.assertEqual(uno_points_target(), 0)

    def test_hand_out_below_target_redeals_not_ends(self):
        room = self._uno_room()
        self.assertEqual(room.state["points_target"], 500)
        # Bo's hand is worth 10 points: far below the race target.
        out = self._win_hand(room, "local:uno47", ["red 5"],
                             ["blue 7", "green 3"])
        self.assertTrue(any("match 10/500" in o for o in out), out)
        self.assertFalse(room.state["done"])
        self.assertIsNone(room.state.get("winner_key"))
        self.assertEqual(room.state["match_scores"][ANA.key], 10)
        self.assertEqual(room.state["round_no"], 2)
        # a fresh hand was dealt: seven cards each again.
        self.assertEqual(len(room.state["hands"][ANA.key]), 7)
        self.assertTrue(any("New hand" in o for o in out), out)

    def test_target_reached_mid_match_ends_the_match(self):
        room = self._uno_room()
        room.state["match_scores"][ANA.key] = 480
        room.state["scores"][ANA.key] = 480
        out = self._win_hand(room, "local:uno47", ["red 5"],
                             ["blue 7", "green 3"])
        self.assertTrue(any("match 490/500" in o for o in out), out)
        # 490 is still short — the race goes on.
        self.assertFalse(room.state["done"])
        room.state["match_scores"][ANA.key] = 495
        room.state["scores"][ANA.key] = 495
        self._set_table(room, {ANA.key: ["red 5"],
                               room.players[1].key: ["blue 7", "green 3"]},
                        "red 9")
        out = self.engine.move("local:uno47", "red 5 uno", ANA)
        self.assertTrue(any("match 505/500" in o for o in out), out)
        self.assertTrue(room.state["done"])
        self.assertEqual(room.state["winner_key"], ANA.key)
        self.assertEqual(room.state["scores"][ANA.key], 505)

    def test_target_zero_first_hand_out_wins_the_match(self):
        room = self._uno_room()
        room.state["points_target"] = 0
        out = self._win_hand(room, "local:uno47", ["red 5"],
                             ["blue 7", "green 3"])
        self.assertTrue(room.state["done"])
        self.assertEqual(room.state["winner_key"], ANA.key)
        self.assertTrue(any("wins UNO" in o for o in out), out)

    def test_match_scores_accumulate_across_hands(self):
        room = self._uno_room()
        room.state["points_target"] = 100
        self._win_hand(room, "local:uno47", ["red 5"],
                       ["blue 7", "green 3"])
        self.assertEqual(room.state["match_scores"][ANA.key], 10)
        # hand two: Ana goes out again for 10 more.
        self._set_table(room, {ANA.key: ["red 5"],
                               room.players[1].key: ["blue 7", "green 3"]},
                        "red 9")
        room.turn = 0
        self.engine.move("local:uno47", "red 5 uno", ANA)
        self.assertEqual(room.state["match_scores"][ANA.key], 20)
        self.assertFalse(room.state["done"])


# ── UNO: just-drawn card ───────────────────────────────────────────────

class UnoJustDrawnTests(_EngineCase):
    def _uno_room(self, chat="local:uno47j", **kw):
        return self._room("uno", chat, **kw)

    def _rig_draw(self, room, held, top, drawn):
        """Ana holds ``held`` (nothing playable on ``top``); the
        next card off the draw pile is ``drawn`` (playable)."""
        s = room.state
        s["hands"][ANA.key] = list(held)
        s["discard"] = [top]
        s["color"] = top.split(None, 1)[0]
        s["pending"] = 0
        s["stack_kind"] = None
        # the two cards under the drawn one are rigged too: playing
        # the drawn card with one card left and no "uno" draws the
        # forgotten-UNO +2 off the same pile, and a second copy of
        # the drawn card there would put it straight back in Ana's
        # hand (probe: 8/300). "blue 3"/"green 4" are neither the
        # drawn card nor playable on the rigged top ("red 9"), so
        # the penalty — and a house draw after an unplayable one —
        # stays deterministic.
        s["draw"].extend(["blue 3", "green 4"])
        s["draw"].append(drawn)
        room.turn = 0

    def test_drawn_playable_card_plays_at_once(self):
        room = self._uno_room()
        self._rig_draw(room, ["green 1"], "red 9", "red 7")
        out = self.engine.move("local:uno47j", "draw", ANA)
        self.assertTrue(any("the drawn **red 7** plays" in o
                            for o in out), out)
        # the turn stayed with Ana: she is still the current seat.
        self.assertEqual(room.current.key, ANA.key)
        self.assertEqual(room.state["just_drawn"]["card"], "red 7")
        out = self.engine.move("local:uno47j", "red 7", ANA)
        self.assertTrue(any("Ana plays **red 7**" in o for o in out),
                        out)
        self.assertNotIn("red 7", room.state["hands"][ANA.key])
        self.assertIsNone(room.state.get("just_drawn"))

    def test_drawn_unplayable_card_ends_turn_as_before(self):
        room = self._uno_room()
        self._rig_draw(room, ["green 1"], "red 9", "blue 7")
        out = self.engine.move("local:uno47j", "draw", ANA)
        self.assertFalse(any("plays — play it now" in o for o in out),
                         out)
        self.assertIsNone(room.state.get("just_drawn"))
        self.assertIn("blue 7", room.state["hands"][ANA.key])

    def test_pass_keeps_the_drawn_card(self):
        room = self._uno_room()
        self._rig_draw(room, ["green 1"], "red 9", "red 7")
        self.engine.move("local:uno47j", "draw", ANA)
        out = self.engine.move("local:uno47j", "pass", ANA)
        self.assertTrue(any("keeps the drawn **red 7**" in o
                            for o in out), out)
        self.assertIn("red 7", room.state["hands"][ANA.key])
        self.assertIsNone(room.state.get("just_drawn"))

    def test_other_card_refused_while_just_drawn_pending(self):
        room = self._uno_room()
        self._rig_draw(room, ["red 3", "green 1"], "red 9", "red 7")
        self.engine.move("local:uno47j", "draw", ANA)
        out = self.engine.move("local:uno47j", "red 3", ANA)
        self.assertTrue(any("you drew **red 7**" in o for o in out),
                        out)
        self.assertIn("red 3", room.state["hands"][ANA.key])

    def test_ai_plays_its_just_drawn_card(self):
        room = self._uno_room()
        h1 = room.players[1]
        s = room.state
        # House 1 holds one unplayable card; its draw is playable.
        s["hands"][ANA.key] = ["red 5", "blue 3"]
        s["hands"][h1.key] = ["green 1"]
        s["discard"] = ["red 9"]
        s["color"] = "red"
        s["pending"] = 0
        s["stack_kind"] = None
        s["draw"].append("red 7")
        room.turn = 0
        out = self.engine.move("local:uno47j", "red 5 uno", ANA)
        self.assertTrue(any("the drawn **red 7** plays" in o
                            for o in out), out)
        self.assertTrue(any("House 1 plays **red 7**" in o
                            for o in out), out)

    def test_describe_options_offer_just_drawn_or_pass(self):
        room = self._uno_room()
        game = self.engine.games["uno"]
        self._rig_draw(room, ["green 1"], "red 9", "red 7")
        self.engine.move("local:uno47j", "draw", ANA)
        self.assertEqual(game.describe_options(room),
                         ["red 7", "pass"])


# ── clicker: wallet spending ───────────────────────────────────────────

class ClickerWalletTests(_EngineCase):
    def _clicker_room(self, chat="local:click47"):
        return self._room("clicker", chat)

    def test_wallet_buy_deducts_wallet_and_applies_in_game(self):
        self.engine.store.add_coins(ANA, 5000)
        room = self._clicker_room()
        self.assertEqual(room.state["wallet"][ANA.key], 5000)
        out = self.engine.move("local:click47",
                               "buy autoclicker wallet", ANA)
        self.assertTrue(any("bought autoclicker" in o for o in out),
                        out)
        self.assertEqual(
            room.state["upgrades"][ANA.key]["autoclicker"], 1)
        # the wallet moved mid-game: 5000 - 100, mirror agrees.
        self.assertEqual(self.engine.store.get_for(ANA).coins, 4900)
        self.assertEqual(room.state["wallet"][ANA.key], 4900)
        self.assertIsNone(room.state.get("wallet_spent"))
        # and the upgrade earns: the rate is live in-game.
        self.assertEqual(room.state["upgrades"][ANA.key]
                         ["autoclicker"], 1)

    def test_wallet_buy_count_and_max(self):
        self.engine.store.add_coins(ANA, 1000)
        room = self._clicker_room()
        out = self.engine.move("local:click47", "buy finger 3 wallet",
                               ANA)
        # finger: 50 + 80 + 128 = 258.
        self.assertEqual(self.engine.store.get_for(ANA).coins, 742)
        self.assertEqual(room.state["upgrades"][ANA.key]["finger"], 3)
        out = self.engine.move("local:click47",
                               "buy max finger wallet", ANA)
        # 742 buys L3 (204) + L4 (327) = 531, leaving 211.
        self.assertEqual(room.state["upgrades"][ANA.key]["finger"], 5)
        self.assertEqual(self.engine.store.get_for(ANA).coins, 211)

    def test_wallet_buy_insufficient_is_refused(self):
        self.engine.store.add_coins(ANA, 50)
        room = self._clicker_room()
        out = self.engine.move("local:click47", "buy mine wallet", ANA)
        self.assertTrue(any("not enough wallet" in o for o in out),
                        out)
        self.assertEqual(self.engine.store.get_for(ANA).coins, 50)
        self.assertEqual(room.state["upgrades"][ANA.key], {})

    def test_wallet_buy_without_engine_mirror_is_refused(self):
        # a bare rig (no engine mirror): the game never spends a
        # wallet it cannot see.
        game = ClickerGame()
        room = self._clicker_room()
        room.state.pop("wallet", None)
        out = game.on_move(room, ANA, "buy autoclicker wallet",
                           self.engine._mind)
        self.assertTrue(any("no wallet on this table" in o
                            for o in out), out)
        self.assertEqual(room.state["upgrades"][ANA.key], {})

    def test_wallet_spend_rolls_back_when_the_wallet_moved(self):
        # the mirror says 5000 but the real wallet is empty: the
        # purchase applies, the drain fails, the upgrade is taken
        # back and the mirror restored.
        room = self._clicker_room()
        room.state["wallet"][ANA.key] = 5000
        self.assertEqual(self.engine.store.get_for(ANA).coins, 0)
        out = self.engine.move("local:click47",
                               "buy autoclicker wallet", ANA)
        self.assertTrue(any("refunded" in o for o in out), out)
        self.assertEqual(room.state["upgrades"][ANA.key], {})
        self.assertEqual(room.state["wallet"][ANA.key], 5000)
        self.assertEqual(self.engine.store.get_for(ANA).coins, 0)

    def test_bank_buy_still_spends_the_bank(self):
        room = self._clicker_room()
        room.state["bank"][ANA.key] = 500
        out = self.engine.move("local:click47", "buy autoclicker", ANA)
        self.assertTrue(any("bought autoclicker" in o for o in out),
                        out)
        self.assertEqual(room.state["bank"][ANA.key], 400)
        self.assertEqual(self.engine.store.get_for(ANA).coins, 0)


# ── guess-the-song: battle mode ────────────────────────────────────────

class _PartyBridge:
    """A live party queue + a resolving clip-audio fake."""

    def __init__(self, tracks=None, audio=None):
        self.tracks = list(tracks) if tracks is not None else None
        self.audio = audio
        self.recorded: dict[str, int] | None = None

    def live_tracks(self, chat_key):
        return list(self.tracks) if self.tracks is not None else None

    def record_scores(self, chat_key, scores):
        self.recorded = dict(scores)

    def resolve_clip_audio(self, chat_key, clip):
        return dict(self.audio) if self.audio else None


class GuessSongBattleTests(_EngineCase):
    def setUp(self):
        super().setUp()
        install_guesssong_party_bridge(_PartyBridge(tracks=None))
        self.addCleanup(lambda: install_guesssong_party_bridge(None))

    def _battle_room(self, chat="local:gsb1", **kw):
        return self._room("guesssong", chat, variant="battle", **kw)

    def test_battle_variant_starts_an_eight_song_bracket(self):
        room = self._battle_room()
        s = room.state
        self.assertEqual(s["mode"], "battle")
        self.assertEqual(len(s["bracket"]), 6)  # 8 - the live pair
        self.assertEqual(s["battles_total"], 7)
        self.assertEqual(s["battle_no"], 1)
        self.assertIn("title", s["battle"]["a"])
        self.assertIn("title", s["battle"]["b"])
        self.assertNotEqual(s["battle"]["a"]["title"],
                            s["battle"]["b"]["title"])
        modes = game_modes(self.engine.games["guesssong"])
        self.assertIn("battle", modes["variants"])
        self.assertIn("clip", modes["variants"])

    def test_battle_vote_resolves_a_winner_and_scores(self):
        room = self._battle_room()
        s = room.state
        out = self.engine.move("local:gsb1", "vote A", ANA)
        # the AI seat votes in the same pump, so the battle
        # resolves in this one move: Ana voted A, the tie-break
        # also favours A, so A wins either way.
        self.assertTrue(any("beats" in o for o in out), out)
        self.assertEqual(s["scores"][ANA.key],
                         GUESS_SONG_BATTLE_VOTE_POINTS)
        self.assertEqual(s["battle_no"], 2)
        self.assertIsNone(s["champion"])

    def test_battle_revote_moves_the_vote(self):
        room = self._battle_room()
        game = self.engine.games["guesssong"]
        game.on_move(room, ANA, "vote A", self.engine._mind)
        self.assertEqual(room.state["battle"]["votes"][ANA.key], "a")
        game.on_move(room, ANA, "vote B", self.engine._mind)
        self.assertEqual(room.state["battle"]["votes"][ANA.key], "b")

    def test_battle_full_bracket_crowns_a_champion(self):
        room = self._battle_room()
        game = self.engine.games["guesssong"]
        guard = 0
        while room.status == "active" and guard < 40:
            guard += 1
            cur = room.current
            if cur is None or cur.is_ai:
                break
            self.engine.move("local:gsb1", "vote A", cur)
        self.assertEqual(room.status, "finished")
        self.assertTrue(room.state["done"])
        champ = room.state["champion"]
        self.assertIsNotNone(champ)
        self.assertIn(champ["title"], game.final_message(room, None))
        self.assertGreater(room.state["scores"][ANA.key], 0)

    def test_battle_uses_the_party_queue_when_live(self):
        tracks = [{"title": "Queue One", "artist": "DJ A"},
                  {"title": "Queue Two", "artist": "DJ B"},
                  {"title": "Queue Three", "artist": "DJ C"},
                  {"title": "Queue Four", "artist": "DJ D"}]
        install_guesssong_party_bridge(_PartyBridge(tracks=tracks))
        room = self._battle_room("local:gsb2")
        titles = [song["title"] for song in room.state["songs"]]
        self.assertIn("Queue One", titles)
        bracket_titles = [song["title"]
                          for song in room.state["bracket"]]
        battle_titles = [room.state["battle"]["a"]["title"],
                         room.state["battle"]["b"]["title"]]
        self.assertTrue(set(bracket_titles) | set(battle_titles)
                        <= set(titles))


# ── guess-the-song: clip mode ──────────────────────────────────────────

class GuessSongClipTests(_EngineCase):
    def setUp(self):
        super().setUp()
        self._bridge = _PartyBridge(
            tracks=None,
            audio={"path": "/tmp/fake-clip.mp3", "title": "x",
                   "artist": "y", "duration": 200.0, "source": "fake"})
        install_guesssong_party_bridge(self._bridge)
        self.addCleanup(lambda: install_guesssong_party_bridge(None))

    def _clip_room(self, chat="local:gsc1", **kw):
        return self._room("guesssong", chat, variant="clip", **kw)

    def test_clip_round_plays_standalone_outside_a_party(self):
        room, msgs = self.engine.start("local:gsc1", "guesssong", ANA,
                                       kind="dm", variant="clip")
        s = room.state
        self.assertEqual(s["mode"], "clip")
        self.assertFalse(s["party_live"])
        song = s["songs"][0]
        self.assertIn("clip", song)
        clip = song["clip"]
        self.assertEqual(clip["duration_s"], 15)
        self.assertEqual(clip["end_s"] - clip["start_s"], 15)
        self.assertIn(clip["section"],
                      ("intro", "verse", "chorus", "bridge", "outro"))
        # the bridge resolved the clip's audio: the round names it.
        self.assertEqual(song["clip_audio"]["path"],
                         "/tmp/fake-clip.mp3")
        self.assertTrue(any("/tmp/fake-clip.mp3" in m for m in msgs),
                        msgs)
        self.assertTrue(any("clip playing" in m for m in msgs), msgs)
        # and the clip identifies: the title scores, outside any party.
        for p in room.players:
            if p.is_ai:
                room.state.setdefault("out", []).append(p.key)
        out = self.engine.move("local:gsc1", song["title"], ANA)
        self.assertGreaterEqual(room.state["scores"][ANA.key], 100)
        self.assertTrue(any("got the title" in o for o in out), out)

    def test_clip_without_audio_still_identifies(self):
        install_guesssong_party_bridge(_PartyBridge(tracks=None,
                                                    audio=None))
        room, msgs = self.engine.start("local:gsc2", "guesssong", ANA,
                                       kind="dm", variant="clip")
        song = room.state["songs"][0]
        self.assertIsNone(song.get("clip_audio"))
        self.assertTrue(any("audio not fetched" in m for m in msgs),
                        msgs)
        for p in room.players:
            if p.is_ai:
                room.state.setdefault("out", []).append(p.key)
        out = self.engine.move("local:gsc2", song["title"], ANA)
        self.assertGreaterEqual(room.state["scores"][ANA.key], 100)

    def test_clip_rounds_come_from_the_bank(self):
        room = self._clip_room()
        self.assertEqual(len(room.state["songs"]), 5)
        self.assertTrue(all(song["source"] == "bank"
                            for song in room.state["songs"]))
        self.assertTrue(all("clip" in song
                            for song in room.state["songs"]))


# ── bounty: live bonus on real arena/duel settles ──────────────────────

class BountySettleTests(_EngineCase):
    def _seat_bounty(self, chat, days=3, now=None):
        now = time.time() if now is None else float(now)
        store = ts.async_store(self.engine.context)
        elect = ts.ElectionGame(chat, ["Ana", "Bo"], office="sheriff")
        elect.nominate("Ana", "Ana")
        elect.open_voting()
        for v in ("Ana", "Bo"):
            elect.vote(v, "Ana")
        ok, _ = elect.close(now=now)
        assert ok, "election close failed"
        elect.enact_policy("Ana", "bounty", duration_days=days, now=now)
        ts.save_async_game(store, elect)
        assert ts.bounty_active(store, chat, now=now)
        return now

    def _play_duel_to_end(self, engine, chat):
        room, _ = engine.start(chat, "duel", ANA, kind="dm",
                               difficulty="easy")
        room.seed = 7
        room._rng_instance = None
        lines: list[str] = []
        guard = 0
        while room.status == "active" and guard < 60:
            guard += 1
            cur = room.current
            if cur is None or cur.is_ai:
                break
            q, a = room.state["questions"][room.state["idx"]]
            lines.extend(engine.move(chat, a, cur))
        return room, lines

    def _play_duel(self, chat, with_bounty):
        before = int(self.engine.store.get_for(ANA).coins)
        room, lines = self._play_duel_to_end(self.engine, chat)
        after = int(self.engine.store.get_for(ANA).coins)
        return room, lines, after - before

    def test_bounty_bonus_knob_defaults_25(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_GAMES_BOUNTY_BONUS", None)
            self.assertEqual(ts.bounty_bonus_amount(), 25)
        with mock.patch.dict(os.environ,
                             {"NM_GAMES_BOUNTY_BONUS": "40"}):
            self.assertEqual(ts.bounty_bonus_amount(), 40)

    def test_bounty_paid_on_real_duel_settle(self):
        _room0, _lines0, base = self._play_duel(G1, False)
        # fresh engine for the bounty run: same seed, same throws.
        engine2, db2, _s2 = _make_engine(self.tmp / "bounty")
        try:
            self.engine.shutdown()
            self.engine, self.db = engine2, db2
            self._seat_bounty(G1)
            _room, lines, paid = self._play_duel(G1, True)
            self.assertEqual(paid, base + 25)
            self.assertTrue(any("bounty" in m for m in lines), lines)
        finally:
            self.engine = engine2
            self.db = db2

    def test_bounty_paid_on_real_arena_settle(self):
        def _arena_once(engine, chat):
            before = int(engine.store.get_for(ANA).coins)
            room, _ = engine.start(chat, "arena", ANA, kind="dm")
            room.state["house"]["hp"] = 1
            lines = engine.move(chat, "attack", ANA)
            after = int(engine.store.get_for(ANA).coins)
            return room, lines, after - before

        _r0, _l0, base = _arena_once(self.engine, G1)
        engine2, db2, _s2 = _make_engine(self.tmp / "bounty-a")
        try:
            self.engine.shutdown()
            self.engine, self.db = engine2, db2
            self._seat_bounty(G1)
            room, lines, paid = _arena_once(engine2, G1)
            self.assertEqual(room.status, "finished")
            self.assertEqual(paid, base + 25)
            self.assertTrue(any("bounty" in m for m in lines), lines)
        finally:
            self.engine = engine2
            self.db = db2

    def test_bounty_not_paid_when_expired(self):
        # enacted 4 days ago for 3 days: dead before today's settle.
        self._seat_bounty(G1, days=3, now=time.time() - 4 * 86400)
        store = ts.async_store(self.engine.context)
        self.assertFalse(ts.bounty_active(store, G1, now=time.time()))
        _room, lines, paid = self._play_duel(G1, True)
        self.assertFalse(any("bounty" in m for m in lines), lines)

    def test_bounty_bonus_reads_the_live_amount(self):
        with mock.patch.dict(os.environ,
                             {"NM_GAMES_BOUNTY_BONUS": "40"}):
            self._seat_bounty(G1)
            store = ts.async_store(self.engine.context)
            self.assertEqual(ts.bounty_bonus(store, G1,
                                             now=time.time()), 40)
            dials = ts.policy_multipliers_for_chat(
                self.engine.context, G1)
            self.assertTrue(dials["bounty"])
            self.assertEqual(dials["bounty_bonus"], 40)


# ── scavenger: photo attachment plumbing (item 5) ────────────────────

# a real 1×1 PNG, written to disk by the tests and hashed by the
# real code path — the "real local file round-trip" leg.
_PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000a49444154789c6360000000020001e221bc330000"
    "000049454e44ae426082")


class ScavengerPhotoBytesTests(_EngineCase):
    def _hunt(self, mode="auto"):
        return ts.ScavengerHuntGame(
            "telegram:-1001", ["Ana", "Bo"],
            items=["cat", "proverb"], verify_mode=mode)

    def test_bytes_hash_is_sha256_of_the_bytes(self):
        self.assertEqual(
            ts.ScavengerHuntGame.photo_hash_for_bytes(b"hello"),
            "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73"
            "043362938b9824")
        # same input bytes, same hash — the two helpers agree by
        # design; the bytes hash only differs from the file-id hash
        # when the id is not the content (the normal case).
        self.assertEqual(
            ts.ScavengerHuntGame.photo_hash_for_bytes(b"hello"),
            ts.ScavengerHuntGame.photo_hash_for("hello"))
        self.assertNotEqual(
            ts.ScavengerHuntGame.photo_hash_for_bytes(b"hello"),
            ts.ScavengerHuntGame.photo_hash_for("tg-file-9"))

    def test_submit_with_bytes_hash_and_file_id_stores_both(self):
        hunt = self._hunt()
        bhash = ts.ScavengerHuntGame.photo_hash_for_bytes(_PNG_1X1)
        ok, msg = hunt.submit("Ana", "cat", proof="tg-file-1",
                              proof_kind="photo", photo_hash=bhash,
                              photo_file_id="tg-file-1")
        self.assertTrue(ok, msg)
        rec = hunt.state.state["proofs"]["Ana"]["cat"]
        self.assertEqual(rec["photo_hash"], bhash)
        self.assertEqual(rec["photo_file_id"], "tg-file-1")
        self.assertTrue(rec["verified"])
        # 10/find + 5 first + 5 photo-verified.
        self.assertEqual(hunt.score("Ana"), 20)

    def test_same_bytes_different_file_id_rejected_by_dedup(self):
        hunt = self._hunt()
        bhash = ts.ScavengerHuntGame.photo_hash_for_bytes(_PNG_1X1)
        ok, _ = hunt.submit("Ana", "cat", proof="tg-file-1",
                            proof_kind="photo", photo_hash=bhash,
                            photo_file_id="tg-file-1")
        self.assertTrue(ok)
        ok, msg = hunt.submit("Bo", "proverb", proof="tg-file-2",
                              proof_kind="photo", photo_hash=bhash,
                              photo_file_id="tg-file-2")
        self.assertFalse(ok)
        self.assertIn("already used", msg)

    def test_confirm_mode_carries_file_id_to_the_find(self):
        hunt = self._hunt(mode="confirm")
        bhash = ts.ScavengerHuntGame.photo_hash_for_bytes(_PNG_1X1)
        ok, msg = hunt.submit("Bo", "cat", proof="tg-file-9",
                              proof_kind="photo", photo_hash=bhash,
                              photo_file_id="tg-file-9")
        self.assertTrue(ok, msg)
        self.assertIn("waiting for a hunt admin", msg)
        pend = hunt.pending_list()
        self.assertEqual(len(pend), 1)
        self.assertEqual(pend[0]["photo_file_id"], "tg-file-9")
        self.assertEqual(pend[0]["photo_hash"], bhash)
        self.assertEqual(hunt.score("Bo"), 0)  # pending scores nothing
        ok, msg = hunt.confirm("Ana", "Bo", "cat", approve=True)
        self.assertTrue(ok, msg)
        self.assertIn("confirmed", msg)
        rec = hunt.state.state["proofs"]["Bo"]["cat"]
        self.assertEqual(rec["photo_file_id"], "tg-file-9")
        self.assertEqual(hunt.score("Bo"), 20)


class _FakeEngine47:
    def live(self, chat_key):
        return None


def _text47(out):
    return getattr(out, "text", out)


class ScavengerAttachmentTests(_EngineCase):
    def _harness(self):
        from nomorals.agents.partner.runtime_games import (
            RuntimeGamesMixin)

        class H(RuntimeGamesMixin):
            def __init__(self, tmp):
                self.context = SimpleNamespace(
                    db=None,
                    settings=SimpleNamespace(community_dir=str(tmp)))
                self._engine = _FakeEngine47()
                self._surface = None

            def _game_engine(self):
                return self._engine

            def _group_surface(self):
                return self._surface

        return H(self.tmp)

    def _photo_message(self, text, png_path, file_id):
        from nomorals.social.chat.base import (
            ChatMessage, ChatRef, MediaRef)
        return ChatMessage(
            chat=ChatRef(platform="telegram", chat_id="-1001",
                         kind="group"),
            incoming=True, text=text, sender="Ana", sender_id="111",
            media=[MediaRef(path=str(png_path), kind="image",
                            name="cat.png", mime="image/png",
                            file_id=file_id)])

    def _write_png(self, name="cat.png"):
        path = self.tmp / name
        path.write_bytes(_PNG_1X1)
        return path

    def _start_hunt(self, h, chat="telegram:-1001", mode=None):
        ada = Player.from_sender("telegram", "111", "Ada")
        bob = Player.from_sender("telegram", "222", "Bo")
        out = _text47(h._control_game("hunt start cat, proverb", chat,
                                      player=ada, kind="group"))
        self.assertIn("scavenger hunt is on", out)
        out = _text47(h._control_game("hunt join", chat, player=bob,
                                      kind="group"))
        self.assertIn("joined the hunt", out)
        if mode:
            out = _text47(h._control_game(f"hunt verify {mode}", chat,
                                          player=ada, kind="group"))
            self.assertIn(f"verify mode is now '{mode}'", out)
        return ada, bob

    def _load_hunt(self, chat="telegram:-1001"):
        from nomorals.games.tournaments_seasons import (
            active_async_game, async_store, rehydrate_async_game)
        store = async_store(SimpleNamespace(
            settings=SimpleNamespace(community_dir=str(self.tmp))))
        state = active_async_game(store, chat, "scavenger_hunt")
        assert state is not None, "no hunt stored"
        return rehydrate_async_game(state)

    def test_attached_photo_counts_as_proof(self):
        h = self._harness()
        ada, bob = self._start_hunt(h)
        png = self._write_png()
        msg = self._photo_message("/game hunt found cat", png,
                                  "tg-file-1")
        out = _text47(h._control_game("hunt found cat",
                                      "telegram:-1001", player=ada,
                                      kind="group", message=msg))
        self.assertIn("found 'cat'", out)
        hunt = self._load_hunt()
        rec = hunt.state.state["proofs"]["Ada"]["cat"]
        self.assertEqual(
            rec["photo_hash"],
            ts.ScavengerHuntGame.photo_hash_for_bytes(_PNG_1X1))
        self.assertEqual(rec["photo_file_id"], "tg-file-1")
        self.assertTrue(rec["verified"])
        out = _text47(h._control_game("hunt scores", "telegram:-1001",
                                      player=ada, kind="group"))
        self.assertIn("Ada — 20 pts", out)

    def test_attached_photo_dedup_by_bytes_across_file_ids(self):
        h = self._harness()
        ada, bob = self._start_hunt(h)
        png = self._write_png()
        msg_a = self._photo_message("/game hunt found cat", png,
                                    "tg-file-1")
        out = _text47(h._control_game("hunt found cat",
                                      "telegram:-1001", player=ada,
                                      kind="group", message=msg_a))
        self.assertIn("found 'cat'", out)
        # same bytes, a different file id, a different item: still
        # the same photo — one photo, one find.
        msg_b = self._photo_message("/game hunt found proverb", png,
                                    "tg-file-2")
        out = _text47(h._control_game("hunt found proverb",
                                      "telegram:-1001", player=bob,
                                      kind="group", message=msg_b))
        self.assertIn("already used", out)

    def test_attached_photo_pends_and_confirms_with_file_id(self):
        h = self._harness()
        ada, bob = self._start_hunt(h, mode="confirm")
        png = self._write_png()
        msg = self._photo_message("/game hunt found cat", png,
                                  "tg-file-9")
        out = _text47(h._control_game("hunt found cat",
                                      "telegram:-1001", player=bob,
                                      kind="group", message=msg))
        self.assertIn("waiting for a hunt admin", out)
        out = _text47(h._control_game("hunt pending", "telegram:-1001",
                                      player=ada, kind="group"))
        self.assertIn("Bo", out)
        self.assertIn("photo", out)
        self.assertIn("tg-file-9", out)
        out = _text47(h._control_game("hunt confirm Bo cat",
                                      "telegram:-1001", player=ada,
                                      kind="group"))
        self.assertIn("confirmed", out)
        hunt = self._load_hunt()
        rec = hunt.state.state["proofs"]["Bo"]["cat"]
        self.assertEqual(rec["photo_file_id"], "tg-file-9")

    def test_attached_photo_beats_a_typed_token(self):
        h = self._harness()
        ada, bob = self._start_hunt(h)
        png = self._write_png()
        msg = self._photo_message("/game hunt found cat photo:typed-id",
                                  png, "tg-file-1")
        out = _text47(h._control_game("hunt found cat photo:typed-id",
                                      "telegram:-1001", player=ada,
                                      kind="group", message=msg))
        self.assertIn("found 'cat'", out)
        hunt = self._load_hunt()
        rec = hunt.state.state["proofs"]["Ada"]["cat"]
        # the bytes hash won, not the typed token's hash.
        self.assertEqual(
            rec["photo_hash"],
            ts.ScavengerHuntGame.photo_hash_for_bytes(_PNG_1X1))
        self.assertNotEqual(
            rec["photo_hash"],
            ts.ScavengerHuntGame.photo_hash_for("typed-id"))

    def test_file_id_only_attachment_still_proves(self):
        # no local file (the download failed / was skipped): the
        # file-id hash still carries the proof — the message DID
        # carry media, and the dedup still holds.
        h = self._harness()
        ada, bob = self._start_hunt(h)
        from nomorals.social.chat.base import (
            ChatMessage, ChatRef, MediaRef)
        msg = ChatMessage(
            chat=ChatRef(platform="telegram", chat_id="-1001",
                         kind="group"),
            incoming=True, text="/game hunt found cat",
            sender="Ada", sender_id="111",
            media=[MediaRef(path="", kind="image", name="cat.png",
                            mime="image/png", file_id="tg-file-7")])
        out = _text47(h._control_game("hunt found cat",
                                      "telegram:-1001", player=ada,
                                      kind="group", message=msg))
        self.assertIn("found 'cat'", out)
        hunt = self._load_hunt()
        rec = hunt.state.state["proofs"]["Ada"]["cat"]
        self.assertEqual(rec["photo_hash"],
                         ts.ScavengerHuntGame.photo_hash_for("tg-file-7"))
        self.assertEqual(rec["photo_file_id"], "tg-file-7")


class TelegramPhotoLegTests(_EngineCase):
    def test_envelope_carries_the_photo_file_id(self):
        from nomorals.social.chat.telegram import _bot_message_envelope
        msg = {"message_id": 5,
               "photo": [{"file_id": "small-id", "file_size": 100,
                          "width": 90, "height": 90},
                         {"file_id": "big-id", "file_size": 9000,
                          "width": 800, "height": 600}],
               "caption": "/game hunt found cat"}
        env = _bot_message_envelope(msg, "/game hunt found cat")
        self.assertEqual(env["media"]["kind"], "photo")
        self.assertEqual(env["media"]["file_id"], "big-id")
        self.assertEqual(env["media"]["bytes"], 9000)

    def test_envelope_carries_other_kinds_file_id(self):
        from nomorals.social.chat.telegram import _bot_message_envelope
        env = _bot_message_envelope(
            {"video": {"file_id": "vid-id", "file_size": 1234,
                       "width": 320, "height": 240, "duration": 5,
                       "mime_type": "video/mp4"}}, "")
        self.assertEqual(env["media"]["file_id"], "vid-id")

    def test_inbound_media_downloads_to_a_real_local_file(self):
        # Fake transport only: _api returns a file path, the session
        # returns the PNG bytes. Everything downstream — the
        # download, the local file, the MediaRef — is the real leg.
        from nomorals.social.chat.telegram import TelegramBotAdapter

        class _Resp:
            body = _PNG_1X1

            def raise_for_status(self):
                return None

        class _Sess:
            def get(self, url, timeout=60):
                return _Resp()

        bot = TelegramBotAdapter.__new__(TelegramBotAdapter)
        bot.token = "fake-token"
        bot._api = lambda method, **kw: {
            "file_size": len(_PNG_1X1),
            "file_path": "photos/file_1.jpg"}
        bot._sess = lambda: _Sess()
        bot.media_dir = str(self.tmp / "media")
        bot.media_in_groups = True
        bot.media_max_mb = 20.0
        msg = {"photo": [{"file_id": "tg-file-1", "file_size": 10,
                          "width": 90, "height": 90},
                         {"file_id": "tg-file-1-big",
                          "file_size": len(_PNG_1X1),
                          "width": 800, "height": 600}]}
        refs = bot._inbound_media(msg, "dm")
        self.assertEqual(len(refs), 1)
        ref = refs[0]
        self.assertEqual(ref.file_id, "tg-file-1-big")
        self.assertEqual(ref.kind, "image")
        # a real file on disk, with the real bytes, hashed by the
        # real game-layer hash — the round-trip leg, end to end.
        self.assertTrue(Path(ref.path).is_file())
        self.assertEqual(Path(ref.path).read_bytes(), _PNG_1X1)
        self.assertEqual(
            ts.ScavengerHuntGame.photo_hash_for_bytes(
                Path(ref.path).read_bytes()),
            ts.ScavengerHuntGame.photo_hash_for_bytes(_PNG_1X1))


if __name__ == "__main__":
    unittest.main()

