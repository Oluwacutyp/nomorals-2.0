"""Implementation slice 41 — election powers, spy multi-spy group
rewrite, scavenger photo-proof.

* ElectionGame gains offices with distinct powers (policies that
  move the group economy), terms (configurable, 0 = unlimited),
  recall/impeachment by strict roster majority, and the engine +
  shop + quest hooks that make the policies pay for real.
* SpyGame gains a ``group`` variant: multiple spies, team
  assignments, describe/vote rounds, guess-the-word missions, and
  win conditions for both sides. The 1v1 game is untouched.
* ScavengerHuntGame gains photo proof: hash/dedup (one photo, one
  find), an admin-confirm path (``confirm`` mode), and scoring by
  speed + verification.
"""
from __future__ import annotations

import tempfile
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents.partner.runtime_games import RuntimeGamesMixin
from nomorals.games import tournaments_seasons as ts
from nomorals.games.deepening import office_holders
from nomorals.games.economy import GameEconomy
from nomorals.games.engine import GameEngine
from nomorals.games.game_quests import quests_for, record_game_finish
from nomorals.games.players import Player
from nomorals.storage.db import Database

ANA = Player.from_sender("telegram", "u1", "Ana")
BO = Player.from_sender("telegram", "u2", "Bo")
CY = Player.from_sender("telegram", "u3", "Cy")
ZED = Player.from_sender("telegram", "u4", "Zed")
G1 = "telegram:-1001"
NOW = 1_700_000_000.0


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


def _ctx(tmp: Path):
    return types.SimpleNamespace(
        db=None,
        settings=types.SimpleNamespace(community_dir=str(tmp)))


def _text(out):
    return getattr(out, "text", out)


def _closed_election(group, office, winner, voters, now=NOW, term_days=None):
    elect = ts.ElectionGame(group, list(voters), office=office,
                            term_days=term_days)
    elect.nominate(voters[0], winner)
    elect.open_voting()
    for v in voters:
        elect.vote(v, winner)
    ok, _ = elect.close(now=now)
    assert ok
    return elect


class _Slice41Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)


# ── election powers ────────────────────────────────────────────────────

class ElectionPowersTests(_Slice41Case):
    def test_offices_catalogue(self):
        self.assertEqual(set(ts.OFFICES),
                         {"mayor", "treasurer", "quizmaster", "sheriff"})
        self.assertIn("double_xp", ts.OFFICES["mayor"]["policies"])
        self.assertIn("coin_rush", ts.OFFICES["treasurer"]["policies"])
        self.assertIn("shop_sale", ts.OFFICES["treasurer"]["policies"])
        self.assertIn("bounty", ts.OFFICES["sheriff"]["policies"])
        self.assertIn("mayor", ts.offices_text())
        self.assertIn("double_xp", ts.offices_text())

    def test_close_seats_holder_and_term(self):
        elect = _closed_election(G1, "mayor", "Ana", ["Ana", "Bo", "Cy"])
        st = elect.state.state
        self.assertEqual(st["holder"], "Ana")
        self.assertEqual(st["term_days"], 7)
        self.assertEqual(st["term_ends_ts"], NOW + 7 * 86400)
        self.assertFalse(elect.term_expired(now=NOW))
        self.assertTrue(elect.term_expired(now=NOW + 8 * 86400))
        self.assertIn("Ana holds mayor", elect.term_status(now=NOW))
        self.assertIn("expired", elect.term_status(now=NOW + 8 * 86400))

    def test_unlimited_term_knob(self):
        elect = _closed_election(G1, "treasurer", "Ana", ["Ana", "Bo"],
                                 term_days=0)
        self.assertEqual(elect.state.state["term_days"], 0)
        self.assertIsNone(elect.state.state["term_ends_ts"])
        self.assertFalse(elect.term_expired(now=NOW + 365 * 86400))
        self.assertIn("unlimited term", elect.term_status(now=NOW))

    def test_custom_office_has_no_powers(self):
        elect = _closed_election(G1, "janitor", "Ana", ["Ana", "Bo"])
        self.assertEqual(elect.office_policies(), ())
        ok, msg = elect.enact_policy("Ana", "double_xp", now=NOW)
        self.assertFalse(ok)
        self.assertIn("cannot enact", msg)

    def test_enact_policy_gates(self):
        elect = _closed_election(G1, "mayor", "Ana", ["Ana", "Bo", "Cy"])
        ok, msg = elect.enact_policy("Bo", "double_xp", now=NOW)
        self.assertFalse(ok)
        self.assertIn("only the sitting mayor", msg)
        ok, msg = elect.enact_policy("Ana", "coin_rush", now=NOW)
        self.assertFalse(ok)
        self.assertIn("cannot enact coin_rush", msg)
        ok, msg = elect.enact_policy("Ana", "nope", now=NOW)
        self.assertFalse(ok)
        self.assertIn("no such policy", msg)
        ok, _ = elect.enact_policy("Ana", "double_xp", duration_days=3,
                                   now=NOW)
        self.assertTrue(ok)
        ok, msg = elect.enact_policy("Ana", "double_xp", now=NOW)
        self.assertFalse(ok)
        self.assertIn("already active", msg)
        ok, msg = elect.enact_policy("Ana", "quest_boost", duration_days=0,
                                     now=NOW)
        self.assertTrue(ok)
        self.assertIn("until revoked", msg)
        # revoke frees the slot again
        ok, _ = elect.revoke_policy("Ana", "double_xp", now=NOW)
        self.assertTrue(ok)
        ok, _ = elect.enact_policy("Ana", "double_xp", now=NOW)
        self.assertTrue(ok)
        ok, msg = elect.revoke_policy("Bo", "double_xp", now=NOW)
        self.assertFalse(ok)

    def test_policy_readers_and_expiry(self):
        store = ts.AsyncGameStore(self.tmp / "async")
        elect = _closed_election(G1, "mayor", "Ana", ["Ana", "Bo", "Cy"])
        elect.enact_policy("Ana", "double_xp", duration_days=3, now=NOW)
        ts.save_async_game(store, elect)
        self.assertEqual(ts.policy_multiplier(store, G1, "xp", now=NOW), 2.0)
        self.assertEqual(ts.policy_multiplier(store, G1, "coins", now=NOW), 1.0)
        self.assertEqual(len(ts.policies_for_group(store, G1, now=NOW)), 1)
        # expired after the 3-day duration
        self.assertEqual(
            ts.policy_multiplier(store, G1, "xp", now=NOW + 4 * 86400), 1.0)
        self.assertEqual(ts.policies_for_group(store, G1,
                                               now=NOW + 4 * 86400), [])

    def test_two_offices_stack_across_kinds_not_within(self):
        store = ts.AsyncGameStore(self.tmp / "async")
        mayor = _closed_election(G1, "mayor", "Ana", ["Ana", "Bo", "Cy"])
        mayor.enact_policy("Ana", "double_xp", duration_days=3, now=NOW)
        ts.save_async_game(store, mayor)
        treas = _closed_election(G1, "treasurer", "Bo", ["Ana", "Bo", "Cy"])
        treas.enact_policy("Bo", "coin_rush", duration_days=3, now=NOW)
        treas.enact_policy("Bo", "shop_sale", duration_days=3, now=NOW)
        ts.save_async_game(store, treas)
        self.assertEqual(ts.policy_multiplier(store, G1, "xp", now=NOW), 2.0)
        self.assertEqual(ts.policy_multiplier(store, G1, "coins", now=NOW), 1.5)
        self.assertEqual(ts.policy_shop_discount_pct(store, G1, now=NOW), 10.0)
        # a second mayor cannot quadruple XP — best live one wins
        mayor2 = _closed_election(G1, "quizmaster", "Cy",
                                  ["Ana", "Bo", "Cy"])
        mayor2.enact_policy("Cy", "double_xp", duration_days=3, now=NOW)
        ts.save_async_game(store, mayor2)
        self.assertEqual(ts.policy_multiplier(store, G1, "xp", now=NOW), 2.0)

    def test_bounty_reader(self):
        store = ts.AsyncGameStore(self.tmp / "async")
        sheriff = _closed_election(G1, "sheriff", "Ana", ["Ana", "Bo"])
        sheriff.enact_policy("Ana", "bounty", duration_days=3, now=NOW)
        ts.save_async_game(store, sheriff)
        self.assertTrue(ts.bounty_active(store, G1, now=NOW))
        self.assertFalse(ts.bounty_active(store, G1, now=NOW + 4 * 86400))

    def test_recall_passes_on_strict_majority_and_revokes(self):
        store = ts.AsyncGameStore(self.tmp / "async")
        elect = _closed_election(G1, "mayor", "Ana", ["Ana", "Bo", "Cy"])
        elect.enact_policy("Ana", "double_xp", duration_days=3, now=NOW)
        ts.save_async_game(store, elect)
        ok, msg = elect.recall_vote("Bo", True, now=NOW)
        self.assertFalse(ok)
        self.assertIn("no recall is running", msg)
        ok, _ = elect.start_recall("Bo", now=NOW)
        self.assertTrue(ok)
        ok, _ = elect.start_recall("Cy", now=NOW)
        self.assertFalse(ok)  # one recall at a time
        ok, msg = elect.recall_vote("Bo", True, now=NOW)
        self.assertTrue(ok)
        self.assertIn("1–0", msg)  # no decision yet: majority of 3 is 2
        ok, msg = elect.recall_vote("Bo", True, now=NOW)
        self.assertFalse(ok)  # one vote per player
        ok, msg = elect.recall_vote("Cy", True, now=NOW)
        self.assertTrue(ok)
        self.assertIn("recall passes 2–0", msg)
        self.assertIsNone(elect.state.state["holder"])
        self.assertTrue(elect.state.state["recalled"])
        self.assertEqual(elect.active_policies(now=NOW), [])
        ts.save_async_game(store, elect)  # the recall lands in the store too
        self.assertEqual(ts.policy_multiplier(store, G1, "xp", now=NOW), 1.0)
        ok, msg = elect.start_recall("Bo", now=NOW)
        self.assertFalse(ok)  # nobody left to recall

    def test_recall_fails_when_majority_keeps_holder(self):
        elect = _closed_election(G1, "mayor", "Ana", ["Ana", "Bo", "Cy"])
        elect.enact_policy("Ana", "double_xp", duration_days=3, now=NOW)
        ok, _ = elect.start_recall("Bo", now=NOW)
        self.assertTrue(ok)
        ok, msg = elect.recall_vote("Bo", True, now=NOW)
        self.assertTrue(ok)
        ok, msg = elect.recall_vote("Cy", False, now=NOW)
        self.assertTrue(ok)
        self.assertIn("1–1", msg)
        ok, msg = elect.recall_vote("Ana", False, now=NOW)
        self.assertTrue(ok)
        self.assertIn("recall fails 1–2", msg)
        self.assertEqual(elect.state.state["holder"], "Ana")
        self.assertEqual(len(elect.active_policies(now=NOW)), 1)
        self.assertIn("no recall is running", elect.recall_status())

    def test_legacy_election_rehydrates(self):
        store = ts.AsyncGameStore(self.tmp / "async")
        elect = ts.ElectionGame(G1, ["Ana", "Bo"], office="mayor")
        elect.nominate("Ana", "Ana")
        elect.open_voting()
        elect.vote("Ana", "Ana")
        elect.close(now=NOW)
        # strip the slice-41 keys the way a pre-slice file looks
        for key in ("holder", "term_days", "term_started_ts",
                    "term_ends_ts", "policies", "recall", "recalled"):
            elect.state.state.pop(key, None)
        ts.save_async_game(store, elect)
        # a closed election is terminal history, not "active" — load
        # it by id, the way the store keeps history.
        again = ts.rehydrate_async_game(
            store.load(G1, elect.state.id))
        self.assertEqual(again.state.state["holder"], "Ana")
        self.assertEqual(again.active_policies(now=NOW), [])
        self.assertIn("Ana holds mayor", again.term_status(now=NOW))

    def test_policy_dials_fail_soft_without_community_dir(self):
        engine, _db, _sent = _make_engine()
        dials = ts.policy_multipliers_for_chat(engine.context, "telegram:g1")
        # slice 47: the dials carry the live bounty bonus too
        # (0 with no bounty live), not just the on/off flag.
        self.assertEqual(dials, {"xp": 1.0, "coins": 1.0, "quest": 1.0,
                                 "shop_sale": 0.0, "bounty": False,
                                 "bounty_bonus": 0})


# ── scavenger photo-proof ─────────────────────────────────────────────

class ScavengerPhotoProofTests(_Slice41Case):
    def _hunt(self, mode="auto"):
        return ts.ScavengerHuntGame(
            G1, ["Ada", "Bob"], items=["cat", "proverb"],
            members={"Ada": "telegram:111", "Bob": "telegram:222"},
            verify_mode=mode)

    def test_photo_hash_is_deterministic(self):
        self.assertEqual(ts.ScavengerHuntGame.photo_hash_for("file-1"),
                         ts.ScavengerHuntGame.photo_hash_for("file-1"))
        self.assertNotEqual(ts.ScavengerHuntGame.photo_hash_for("file-1"),
                            ts.ScavengerHuntGame.photo_hash_for("file-2"))

    def test_photo_find_accepted_and_verified(self):
        hunt = self._hunt()
        ok, msg = hunt.submit("Ada", "cat", proof="file-aaa",
                              proof_kind="photo", photo_hash="hash-aaa",
                              now=NOW)
        self.assertTrue(ok, msg)
        rec = hunt.state.state["proofs"]["Ada"]["cat"]
        self.assertTrue(rec["verified"])
        self.assertEqual(rec["photo_hash"], "hash-aaa")
        self.assertEqual(hunt.score("Ada"), 20)  # 10 + 5 first + 5 verified

    def test_same_photo_cannot_prove_twice(self):
        hunt = self._hunt()
        self.assertTrue(hunt.submit("Ada", "cat", proof="file-aaa",
                                    proof_kind="photo",
                                    photo_hash="hash-aaa", now=NOW)[0])
        ok, msg = hunt.submit("Bob", "proverb", proof="file-aaa",
                              proof_kind="photo", photo_hash="hash-aaa",
                              now=NOW)
        self.assertFalse(ok)
        self.assertIn("already used", msg)
        self.assertIn("Ada", msg)
        # same player, different item, same photo: also rejected
        ok, msg = hunt.submit("Ada", "proverb", proof="file-aaa",
                              proof_kind="photo", photo_hash="hash-aaa",
                              now=NOW)
        self.assertFalse(ok)

    def test_photo_without_attachment_is_refused(self):
        hunt = self._hunt()
        ok, msg = hunt.submit("Ada", "cat", proof="", proof_kind="photo",
                              now=NOW)
        self.assertFalse(ok)
        self.assertIn("needs the photo itself", msg)

    def test_confirm_mode_pends_then_confirms(self):
        hunt = self._hunt(mode="confirm")
        ok, msg = hunt.submit("Ada", "cat", proof="file-ccc",
                              proof_kind="photo", photo_hash="hash-ccc",
                              now=NOW)
        self.assertTrue(ok)
        self.assertIn("waiting", msg)
        self.assertEqual(hunt.score("Ada"), 0)  # pending scores nothing
        self.assertEqual(len(hunt.pending_list()), 1)
        self.assertEqual(hunt.pending_list()[0]["player"], "Ada")
        ok, msg = hunt.confirm("Bob", "Ada", "cat", approve=True, now=NOW)
        self.assertFalse(ok)  # Bob is not a hunt admin
        self.assertIn("only a hunt admin", msg)
        ok, msg = hunt.confirm("Ada", "Ada", "cat", approve=True, now=NOW)
        self.assertTrue(ok, msg)
        self.assertEqual(hunt.score("Ada"), 20)
        self.assertEqual(hunt.pending_list(), [])
        self.assertEqual(hunt.state.state["found"]["Ada"], ["cat"])

    def test_confirm_reject_frees_the_hash(self):
        hunt = self._hunt(mode="confirm")
        hunt.submit("Bob", "proverb", proof="file-ddd", proof_kind="photo",
                    photo_hash="hash-ddd", now=NOW)
        ok, msg = hunt.confirm("Ada", "Bob", "proverb", approve=False,
                               now=NOW)
        self.assertTrue(ok, msg)
        self.assertEqual(hunt.score("Bob"), 0)
        # the rejected photo can be submitted again (for real this time)
        ok, msg = hunt.submit("Bob", "proverb", proof="file-ddd",
                              proof_kind="photo", photo_hash="hash-ddd",
                              now=NOW)
        self.assertTrue(ok, msg)

    def test_scoring_speed_and_verification(self):
        hunt = self._hunt()
        # Ada: photo-verified first find of cat = 10 + 5 + 5
        hunt.submit("Ada", "cat", proof="file-1", proof_kind="photo",
                    photo_hash="h1", now=NOW)
        # Bob: text proof of cat (not first, not verified) = 10
        hunt.submit("Bob", "cat", proof="a photo of my cat tabby",
                    now=NOW)
        # Bob: text proof of proverb, first to it = 10 + 5
        hunt.submit("Bob", "proverb",
                    proof="a local proverb my grandmother told me",
                    now=NOW)
        self.assertEqual(hunt.score("Ada"), 20)
        self.assertEqual(hunt.score("Bob"), 25)
        self.assertEqual(hunt.scores()[0][0], "Bob")
        self.assertEqual(hunt.standings(), [("Bob", 2), ("Ada", 1)])

    def test_text_proof_path_unchanged(self):
        hunt = self._hunt()
        ok, msg = hunt.submit("Ada", "cat", proof="found it", now=NOW)
        self.assertFalse(ok)  # bare claim still refused
        ok, msg = hunt.submit("Ada", "cat", proof="a photo of my cat",
                              now=NOW)
        self.assertTrue(ok, msg)
        self.assertFalse(
            hunt.state.state["proofs"]["Ada"]["cat"]["verified"])

    def test_verify_mode_locks_after_finds_and_admins(self):
        hunt = self._hunt(mode="auto")
        hunt.submit("Ada", "cat", proof="a photo of my cat", now=NOW)
        ok, msg = hunt.set_verify_mode("Ada", "confirm")
        self.assertFalse(ok)
        self.assertIn("locked in", msg)
        fresh = self._hunt(mode="auto")
        ok, msg = fresh.set_verify_mode("Bob", "confirm")
        self.assertFalse(ok)  # Bob is not an admin
        ok, msg = fresh.add_admin("Ada", "Bob")
        self.assertTrue(ok, msg)
        ok, msg = fresh.set_verify_mode("Bob", "confirm")
        self.assertTrue(ok, msg)
        self.assertEqual(fresh.verify_mode(), "confirm")

    def test_status_shows_pending_and_scores(self):
        hunt = self._hunt(mode="confirm")
        hunt.submit("Ada", "cat", proof="file-1", proof_kind="photo",
                    photo_hash="h1", now=NOW)
        status = hunt.status()
        self.assertIn("1 photo(s) awaiting confirm", status)
        self.assertIn("verify: confirm", status)


# ── spy multi-spy group ───────────────────────────────────────────────

class SpyGroupTests(_Slice41Case):
    def _start_group(self, engine, chat, players=(ANA, BO, CY, ZED)):
        room, msgs = engine.start(chat, "spy", players[0], kind="group",
                                  variant="group", players=list(players[1:]))
        return room, msgs

    def _drive_describe(self, engine, chat, room, word="clueword"):
        """Play the describe phase to completion (humans + AI)."""
        guard = 0
        while room.state.get("phase") == "describe" and guard < 40:
            guard += 1
            cur = room.current
            if cur is None or cur.is_ai:
                break
            engine.move(chat, word, cur)
        return room.state.get("phase")

    def _drive_vote(self, engine, chat, room, target_name):
        guard = 0
        while room.state.get("phase") == "vote" and guard < 40:
            guard += 1
            cur = room.current
            if cur is None or cur.is_ai:
                break
            engine.move(chat, target_name, cur)
        return room.state.get("phase")

    def test_group_setup_deals_spies_and_words(self):
        engine, _db, _sent = _make_engine()
        room, msgs = self._start_group(engine, "telegram:g-spy")
        s = room.state
        self.assertEqual(s.get("variant"), "group")
        self.assertEqual(s.get("phase"), "describe")
        self.assertEqual(len(room.players), 5)  # 4 humans + 1 house seat
        self.assertEqual(len(s["spies"]), 1)
        spy = s["spies"][0]
        self.assertNotEqual(s["words"][spy], s["secret_word"])
        self.assertEqual(s["words"][spy], s["decoy_word"])
        innocents = [k for k in s["alive"] if k != spy]
        self.assertTrue(all(s["words"][k] == s["secret_word"]
                            for k in innocents))
        self.assertTrue(any(not room.player(k).is_ai
                            for k in s["spies"]))  # a human spy exists
        self.assertIn("group spy", " ".join(msgs))

    def test_group_view_hides_secrets(self):
        engine, _db, _sent = _make_engine()
        room, _ = self._start_group(engine, "telegram:g-spy")
        view = engine.table_view(room, ANA.key)
        self.assertNotIn("spies", view["state"])
        self.assertNotIn("secret_word", view["state"])
        self.assertNotIn("decoy_word", view["state"])
        self.assertEqual(view["state"]["words"],
                         {ANA.key: room.state["words"][ANA.key]})
        self.assertEqual(view["state"]["roles"],
                         {ANA.key: room.state["roles"][ANA.key]})

    def test_group_small_table_tops_up_to_four(self):
        engine, _db, _sent = _make_engine()
        room, _ = engine.start("telegram:g-spy", "spy", ANA, kind="group",
                               variant="group", players=[BO])
        self.assertEqual(len(room.players), 4)
        self.assertEqual(len(room.state["spies"]), 1)

    def test_group_big_table_has_two_spies(self):
        engine, _db, _sent = _make_engine()
        players = [ANA, BO, CY, ZED,
                   Player.from_sender("telegram", "u5", "Eli"),
                   Player.from_sender("telegram", "u6", "Fay")]
        room, _ = engine.start("telegram:g-spy", "spy", players[0],
                               kind="group", variant="group",
                               players=players[1:])
        self.assertEqual(len(room.players), 7)  # 6 humans + 1 house seat
        self.assertEqual(len(room.state["spies"]), 2)

    def test_group_innocents_win_by_voting_the_spy(self):
        engine, _db, _sent = _make_engine()
        room, _ = self._start_group(engine, "telegram:g-spy")
        game = engine.games["spy"]
        self.assertEqual(self._drive_describe(engine, "telegram:g-spy", room),
                         "vote")
        spy_name = room.player(room.state["spies"][0]).name
        self._drive_vote(engine, "telegram:g-spy", room, spy_name)
        self.assertEqual(room.state.get("done"), "innocents")
        winner = game.winner(room)
        self.assertIsNotNone(winner)
        self.assertNotEqual(winner, "draw")
        self.assertFalse(winner.is_ai)
        # every innocent human who voted the spy scored 50 + 100 win
        for p in (ANA, BO, ZED):
            if p.key in room.state["spies"]:
                continue
            self.assertGreaterEqual(game.score(room, p), 150, p.name)
        self.assertEqual(game.score(room, room.player(
            room.state["spies"][0])), 0)

    def test_group_spy_wins_by_guessing_the_word(self):
        engine, _db, _sent = _make_engine()
        room, _ = self._start_group(engine, "telegram:g-spy")
        game = engine.games["spy"]
        s = room.state
        spy_key = next(k for k in s["spies"]
                       if not room.player(k).is_ai)
        spy = room.player(spy_key)
        secret = s["secret_word"]
        guard = 0
        while not room.state.get("done") and guard < 40:
            guard += 1
            cur = room.current
            if cur is None or cur.is_ai:
                break
            if cur.key == spy_key:
                out = engine.move("telegram:g-spy", f"guess {secret}", cur)
                self.assertTrue(any("spies win" in m for m in out), out)
                break
            engine.move("telegram:g-spy", "clueword", cur)
        self.assertEqual(room.state.get("done"), "spies")
        self.assertEqual(game.winner(room).key, spy_key)
        # the guessing spy scored 100 (side win) + 100 (the guess)
        self.assertGreaterEqual(game.score(room, spy), 200)

    def test_group_wrong_guess_costs_a_mission(self):
        engine, _db, _sent = _make_engine()
        room, _ = self._start_group(engine, "telegram:g-spy")
        s = room.state
        spy_key = next(k for k in s["spies"]
                       if not room.player(k).is_ai)
        spy = room.player(spy_key)
        guard = 0
        while not room.state.get("done") and guard < 40:
            guard += 1
            cur = room.current
            if cur is None or cur.is_ai:
                break
            if cur.key == spy_key:
                out = engine.move("telegram:g-spy", "guess zzznope", cur)
                self.assertTrue(any("wrong" in m for m in out), out)
                break
            engine.move("telegram:g-spy", "clueword", cur)
        self.assertEqual(room.state.get("missions_left"), 1)
        self.assertIsNone(room.state.get("done"))

    def test_group_spies_win_by_parity(self):
        engine, _db, _sent = _make_engine()
        room, _ = self._start_group(engine, "telegram:g-spy")
        # vote out innocents round after round — the human bloc
        # (3 votes + the spy's) always beats the house's 1 vote.
        for _round in range(3):
            if room.state.get("done"):
                break
            self.assertEqual(
                self._drive_describe(engine, "telegram:g-spy", room),
                "vote")
            s = room.state
            victim = next(k for k in s["alive"]
                          if k not in s["spies"]
                          and not room.player(k).is_ai)
            self._drive_vote(engine, "telegram:g-spy", room,
                             room.player(victim).name)
        self.assertEqual(room.state.get("done"), "spies")

    def test_group_tie_vote_eliminates_nobody(self):
        engine, _db, _sent = _make_engine()
        room, _ = self._start_group(engine, "telegram:g-spy")
        game = engine.games["spy"]
        s = room.state
        s["phase"] = "vote"
        alive = list(s["alive"])
        # a true tie: two votes each way, one abstention
        for k in alive[:2]:
            s["votes"][k] = alive[0]
        for k in alive[2:4]:
            s["votes"][k] = alive[1]
        s["votes"][alive[4]] = None
        out = game._group_tally(room, engine._mind)
        self.assertTrue(any("split vote" in m for m in out), out)
        self.assertEqual(len(s["alive"]), len(alive))
        self.assertIsNone(s.get("done"))

    def test_group_joiner_becomes_innocent(self):
        engine, _db, _sent = _make_engine()
        room, _ = self._start_group(engine, "telegram:g-spy")
        eli = Player.from_sender("telegram", "u5", "Eli")
        msgs = engine.join("telegram:g-spy", eli)
        self.assertTrue(any("joins the table as an innocent" in m
                            for m in msgs), msgs)
        self.assertEqual(room.state["roles"][eli.key], "innocent")
        self.assertEqual(room.state["words"][eli.key],
                         room.state["secret_word"])
        self.assertIn(eli.key, room.state["alive"])

    def test_group_spy_leaving_ends_the_game(self):
        engine, _db, _sent = _make_engine()
        room, _ = self._start_group(engine, "telegram:g-spy")
        spy_key = room.state["spies"][0]
        spy = room.player(spy_key)
        msgs = engine.leave("telegram:g-spy", spy)
        self.assertTrue(any("innocents win" in m for m in msgs), msgs)
        self.assertEqual(room.status, "finished")

    def test_group_describe_options(self):
        engine, _db, _sent = _make_engine()
        room, _ = self._start_group(engine, "telegram:g-spy")
        game = engine.games["spy"]
        self.assertEqual(game.describe_options(room), [])  # free word
        self._drive_describe(engine, "telegram:g-spy", room)
        opts = game.describe_options(room)
        self.assertEqual(sorted(opts),
                         sorted(p.name for p in room.players
                                if p.key in room.state["alive"]))

    def test_1v1_spy_unchanged(self):
        engine, _db, _sent = _make_engine()
        room, msgs = engine.start("telegram:g-spy1", "spy", ANA, kind="dm")
        self.assertNotIn("group", room.state.get("variant") or "")
        self.assertIn("rounds", room.state)
        self.assertEqual(len(room.players), 2)  # human + house
        out = engine.move("telegram:g-spy1", "notaword", ANA)
        self.assertTrue(out)


# ── political offices (engine game) ───────────────────────────────────

class PoliticalOfficesTests(_Slice41Case):
    def _play_political(self, engine, chat):
        room, _ = engine.start(chat, "political", ANA, kind="group",
                               players=[BO, CY])
        guard = 0
        while not room.state.get("done") and guard < 200:
            guard += 1
            cur = room.current
            if cur is None or cur.is_ai:
                break
            s = room.state
            if s["phase"] == "campaign":
                engine.move(chat, "pledge 1", cur)
            else:
                engine.move(chat, room.players[0].name, cur)
        return room

    def test_office_rotation_and_powers(self):
        engine, db, _sent = _make_engine()
        game = engine.games["political"]
        room, _ = engine.start("telegram:g-pol", "political", ANA,
                               kind="group", players=[BO])
        self.assertEqual(game._office(room), "sheriff")
        room = self._play_political(engine, "telegram:g-pol2")
        offices = room.state.get("offices") or []
        self.assertEqual([o["office"] for o in offices],
                         ["sheriff", "treasurer", "mayor"])
        # the treasurer banks +15 score on top of 10 per election win
        treasurer = next(o["holder_key"] for o in offices
                         if o["office"] == "treasurer")
        wins = int(room.state["wins"].get(treasurer, 0))
        self.assertEqual(game.score(room, room.player(treasurer)),
                         wins * 10 + 15)
        held = office_holders(db, "telegram:g-pol2")
        self.assertEqual(len(held), 3)
        self.assertEqual({h["office"] for h in held},
                         {"sheriff", "treasurer", "mayor"})

    def test_mayor_tiebreak_goes_to_first_pledgor(self):
        engine, _db, _sent = _make_engine()
        room, _ = engine.start("telegram:g-pol", "political", ANA,
                               kind="group", players=[BO])
        game = engine.games["political"]
        s = room.state
        # jump to the mayoral election with a 1–1 tie; Ana pledged first
        s["election"] = 3
        s["phase"] = "vote"
        s["pledged"] = {ANA.key: "pledge one", BO.key: "pledge two"}
        s["votes"] = {ANA.key: ANA.key, BO.key: BO.key}
        s["wins"] = {ANA.key: 0, BO.key: 0}
        out = game._tally(room)
        self.assertTrue(any("mayoral power breaks it" in m for m in out), out)
        self.assertEqual(s["office_wins"]["mayor"], ANA.key)
        # the same tie in the sheriff election stays void
        s["election"] = 1
        s["office_wins"] = {}
        s["pledged"] = {ANA.key: "pledge one", BO.key: "pledge two"}
        s["votes"] = {ANA.key: ANA.key, BO.key: BO.key}
        out = game._tally(room)
        self.assertTrue(any("void" in m for m in out), out)
        self.assertNotIn("sheriff", s.get("office_wins", {}))

    def test_sheriff_second_free_veto(self):
        engine, _db, _sent = _make_engine()
        room, _ = engine.start("telegram:g-pol", "political", ANA,
                               kind="group", players=[BO])
        game = engine.games["political"]
        s = room.state
        # election 2, vote phase; Ana holds the sheriff's office and
        # has already spent her first free veto.
        s["election"] = 2
        s["phase"] = "vote"
        s["office_wins"] = {"sheriff": ANA.key}
        s["veto_used"] = {ANA.key: 1}
        s["votes"] = {BO.key: BO.key}
        target = room.player(s["votes"][BO.key]).name
        # on_move directly: the veto is the move under test, and the
        # engine's turn order would otherwise eat the second call.
        out = game.on_move(room, ANA, f"veto {target}", engine._mind)
        self.assertTrue(any("vetoes" in m for m in out), out)
        self.assertEqual(s["veto_used"][ANA.key], 2)
        # a third veto needs a token — Ana has none, so it is refused
        s["votes"] = {BO.key: ANA.key}
        out = game.on_move(room, ANA, f"veto {ANA.name}", engine._mind)
        self.assertTrue(any("Veto Token" in m for m in out), out)

    def test_treasurer_score_bonus_unit(self):
        engine, _db, _sent = _make_engine()
        room, _ = engine.start("telegram:g-pol", "political", ANA,
                               kind="group", players=[BO])
        game = engine.games["political"]
        s = room.state
        s["wins"] = {ANA.key: 1, BO.key: 0}
        s["office_wins"] = {"treasurer": ANA.key}
        self.assertEqual(game.score(room, ANA), 25)  # 10 + 15 purse
        self.assertEqual(game.score(room, BO), 0)


# ── policy settle hooks ───────────────────────────────────────────────

class PolicySettleTests(_Slice41Case):
    def _play_rps(self, engine, chat, seed=7):
        """Play one rps game with a fixed room seed so both runs
        take the same throws; return (xp gained, coins gained, lines)."""
        before_xp = int(engine.store.get_for(ANA).xp)
        before_coins = int(engine.store.get_for(ANA).coins)
        room, _ = engine.start(chat, "rps", ANA, kind="dm")
        # rps draws the house throw from the room stream, which is
        # created lazily on the first move — pin the seed first so
        # two runs take identical throws.
        room.seed = seed
        room._rng_instance = None
        lines: list[str] = []
        guard = 0
        while room.status == "active" and guard < 30:
            guard += 1
            cur = room.current
            if cur is None or cur.is_ai:
                break
            lines.extend(engine.move(chat, "rock", cur))
        after = engine.store.get_for(ANA)
        return (int(after.xp) - before_xp,
                int(after.coins) - before_coins, lines)

    def _seat_policy(self, engine, chat, office, slug):
        # real time: the settle reads policies at real now, so a
        # fake-time policy would already be expired.
        now = time.time()
        store = ts.async_store(engine.context)
        elect = _closed_election(chat, office, "Ana", ["Ana", "Bo", "Cy"],
                                 now=now)
        elect.enact_policy("Ana", slug, duration_days=3, now=now)
        ts.save_async_game(store, elect)

    def test_double_xp_doubles_the_settle(self):
        engine0, _db0, _s0 = _make_engine(self.tmp / "base")
        xp0, _c0, lines0 = self._play_rps(engine0, "telegram:g1")
        engine1, _db1, _s1 = _make_engine(self.tmp / "pol")
        self._seat_policy(engine1, "telegram:g1", "mayor", "double_xp")
        xp1, _c1, lines1 = self._play_rps(engine1, "telegram:g1")
        self.assertGreater(xp0, 0)
        self.assertEqual(xp1, 2 * xp0)
        self.assertTrue(any("election policy: double XP" in m
                            for m in lines1), lines1)
        self.assertFalse(any("election policy" in m for m in lines0))

    def test_coin_rush_multiplies_the_settle(self):
        engine0, _db0, _s0 = _make_engine(self.tmp / "base")
        _xp0, coins0, _l0 = self._play_rps(engine0, "telegram:g1")
        engine1, _db1, _s1 = _make_engine(self.tmp / "pol")
        self._seat_policy(engine1, "telegram:g1", "treasurer", "coin_rush")
        _xp1, coins1, lines1 = self._play_rps(engine1, "telegram:g1")
        self.assertGreater(coins0, 0)
        self.assertEqual(coins1, int(round(coins0 * 1.5)))
        self.assertTrue(any("coin rush" in m for m in lines1), lines1)

    def test_bounty_is_not_paid_outside_arena_duel(self):
        engine, _db, _sent = _make_engine(self.tmp)
        store = ts.async_store(engine.context)
        now = time.time()
        elect = _closed_election("telegram:g1", "sheriff", "Ana",
                                 ["Ana", "Bo"], now=now)
        elect.enact_policy("Ana", "bounty", duration_days=3, now=now)
        ts.save_async_game(store, elect)
        self.assertTrue(ts.bounty_active(store, "telegram:g1", now=now))
        _xp, coins, lines = self._play_rps(engine, "telegram:g1")
        self.assertFalse(any("bounty" in m for m in lines), lines)
        # ...while the same game without any policy pays the same coins
        engine0, _db0, _s0 = _make_engine(self.tmp / "base")
        _xp0, coins0, _l0 = self._play_rps(engine0, "telegram:g1")
        self.assertEqual(coins, coins0)

    def test_quest_boost_pays_more(self):
        engine, db, _sent = _make_engine(self.tmp)
        # spy wins-2 quest pays 120 coins; with quest_boost it pays 150
        record_game_finish(db, engine.store, G1, "spy", ANA, True, 100)
        lines = record_game_finish(db, engine.store, G1, "spy", ANA, True,
                                   100)
        self.assertTrue(any("Master of Disguise" in m for m in lines), lines)
        base_coins = int(engine.store.get_for(ANA).coins)
        engine2, db2, _s2 = _make_engine(self.tmp / "b2")
        record_game_finish(db2, engine2.store, G1, "spy", ANA, True, 100)
        lines2 = record_game_finish(db2, engine2.store, G1, "spy", ANA,
                                    True, 100, quest_coin_mult=1.25)
        self.assertTrue(any("Master of Disguise" in m for m in lines2),
                        lines2)
        self.assertTrue(any("quest boost" in m for m in lines2), lines2)
        boosted = int(engine2.store.get_for(ANA).coins)
        self.assertEqual(boosted, int(round(base_coins * 1.25)))

    def test_shop_sale_discount(self):
        engine, _db, _sent = _make_engine()
        store = engine.store
        store.add_coins(ANA, 1000)
        ok, msg = engine.economy.purchase(ANA, "hint_scroll")
        self.assertTrue(ok, msg)
        self.assertIn("🪙 80", msg)
        store.add_coins(ANA, 1000)
        ok, msg = engine.economy.purchase(ANA, "hint_scroll", sale_pct=10.0)
        self.assertTrue(ok, msg)
        self.assertIn("🪙 72", msg)  # 80 at 10% off
        self.assertIn("shop sale −10%", msg)

    def test_spy_and_political_quests_exist(self):
        spy_ids = [q["id"] for q in quests_for("spy")]
        self.assertIn("spy-wins-2", spy_ids)
        self.assertIn("spy-score-150", spy_ids)
        pol_ids = [q["id"] for q in quests_for("political")]
        self.assertIn("political-wins-2", pol_ids)
        self.assertIn("political-score-30", pol_ids)


# ── command layer ─────────────────────────────────────────────────────

class _FakeEngine:
    def live(self, chat_key):
        return None


class _Harness(RuntimeGamesMixin):
    def __init__(self, tmp: Path):
        self.context = _ctx(tmp)
        self._engine = _FakeEngine()
        self._surface = None

    def _game_engine(self):
        return self._engine

    def _group_surface(self):
        return self._surface


def _player(name, key):
    return Player.from_sender("telegram", key, name)


class AsyncCommandTests(_Slice41Case):
    def _harness(self):
        return _Harness(self.tmp)

    def test_hunt_photo_commands_end_to_end(self):
        h = self._harness()
        ada = _player("Ada", "111")
        bob = _player("Bob", "222")
        out = _text(h._control_game("hunt start cat, proverb", G1,
                                    player=ada, kind="group"))
        self.assertIn("scavenger hunt is on", out)
        self.assertIn("photo proof", out)
        out = _text(h._control_game("hunt join", G1, player=bob,
                                    kind="group"))
        self.assertIn("joined the hunt", out)
        out = _text(h._control_game("hunt found cat photo:file-1", G1,
                                    player=ada, kind="group"))
        self.assertIn("found 'cat'", out)
        out = _text(h._control_game("hunt found proverb photo:file-1", G1,
                                    player=bob, kind="group"))
        self.assertIn("already used", out)
        out = _text(h._control_game("hunt scores", G1, player=ada,
                                    kind="group"))
        self.assertIn("Ada — 20 pts", out)
        out = _text(h._control_game("hunt verify confirm", G1, player=ada,
                                    kind="group"))
        self.assertIn("locked in", out)  # finds already exist
        # confirm mode on a fresh hunt
        out = _text(h._control_game("hunt start cat, proverb", "telegram:-1002",
                                    player=ada, kind="group"))
        out = _text(h._control_game("hunt join", "telegram:-1002",
                                    player=bob, kind="group"))
        self.assertIn("joined the hunt", out)
        out = _text(h._control_game("hunt verify confirm", "telegram:-1002",
                                    player=ada, kind="group"))
        self.assertIn("verify mode is now 'confirm'", out)
        out = _text(h._control_game("hunt found cat photo:file-9",
                                    "telegram:-1002", player=bob,
                                    kind="group"))
        self.assertIn("waiting for a hunt admin", out)
        out = _text(h._control_game("hunt pending", "telegram:-1002",
                                    player=ada, kind="group"))
        self.assertIn("Bob", out)
        out = _text(h._control_game("hunt confirm Bob cat", "telegram:-1002",
                                    player=ada, kind="group"))
        self.assertIn("confirmed", out)

    def test_election_power_commands_end_to_end(self):
        h = self._harness()
        ada = _player("Ada", "111")
        bob = _player("Bob", "222")
        cy = _player("Cy", "333")
        out = _text(h._control_game("election offices", G1, player=ada,
                                    kind="group"))
        self.assertIn("mayor", out)
        self.assertIn("double_xp", out)
        out = _text(h._control_game("election start mayor", G1, player=ada,
                                    kind="group"))
        self.assertIn("election for mayor is open", out)
        self.assertIn("real powers", out)
        out = _text(h._control_game("election nominate Ada", G1, player=ada,
                                    kind="group"))
        self.assertIn("nominated Ada", out)
        for p in (bob, cy):
            out = _text(h._control_game("election join", G1, player=p,
                                        kind="group"))
            self.assertIn("joined the election", out, p.name)
        out = _text(h._control_game("election open", G1, player=ada,
                                    kind="group"))
        self.assertIn("voting open", out)
        for p in (ada, bob, cy):
            out = _text(h._control_game("election vote Ada", G1, player=p,
                                        kind="group"))
            self.assertIn("voted for Ada", out, p.name)
        out = _text(h._control_game("election close", G1, player=ada,
                                    kind="group"))
        self.assertIn("wins mayor", out)
        out = _text(h._control_game("election policy double_xp", G1,
                                    player=ada, kind="group"))
        self.assertIn("enacts double_xp", out)
        out = _text(h._control_game("election policies", G1, player=ada,
                                    kind="group"))
        self.assertIn("double_xp", out)
        self.assertIn("Ada holds mayor", out)
        out = _text(h._control_game("election policy coin_rush", G1,
                                    player=ada, kind="group"))
        self.assertIn("cannot enact coin_rush", out)
        out = _text(h._control_game("election term", G1, player=ada,
                                    kind="group"))
        self.assertIn("Ada holds mayor", out)
        # recall: Bob opens, Bob + Cy vote to remove (majority of 3)
        out = _text(h._control_game("election recall", G1, player=bob,
                                    kind="group"))
        self.assertIn("opened a recall", out)
        out = _text(h._control_game("election recall yes", G1, player=bob,
                                    kind="group"))
        self.assertIn("1–0", out)
        out = _text(h._control_game("election recall yes", G1, player=cy,
                                    kind="group"))
        self.assertIn("recall passes 2–0", out)
        out = _text(h._control_game("election policies", G1, player=ada,
                                    kind="group"))
        self.assertIn("no policies are live", out)

    def test_spy_group_variant_is_listed(self):
        engine, _db, _sent = _make_engine()
        game = engine.games["spy"]
        self.assertIn("group", game.variants)
        self.assertIn("group", engine.list_games())


if __name__ == "__main__":
    unittest.main()
