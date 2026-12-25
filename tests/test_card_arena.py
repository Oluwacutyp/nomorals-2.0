"""Card arena organ tests — fixture catalog, temp store, no network."""

from __future__ import annotations

import inspect
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from nomorals.tools import card_arena as arena


def _character(cid, name, favourites, series="One Piece"):
    return {
        "id": cid,
        "name": {"full": name, "native": None},
        "image": {"large": f"https://s4.anilist.co/file/{cid}.png"},
        "favourites": favourites,
        "description": f"{name} of {series}.",
        "media": {"nodes": [{"title": {"romaji": series,
                                       "english": series},
                             "siteUrl": "https://anilist.co/anime/21"}]},
    }


POOL = [_character(40, "Monkey D. Luffy", 45000),
        _character(62, "Roronoa Zoro", 30000),
        _character(100, "Nami", 9000),
        _character(200, "Usopp", 3000),
        _character(300, "Tony Tony Chopper", 800),
        _character(400, "Brook", 100)]


def _fetcher(query, variables):
    if "Character(id" in query:
        match = [c for c in POOL if c["id"] == variables["id"]]
        return {"data": {"Character": match[0] if match else None}}
    if variables.get("search"):
        text = variables["search"].lower()
        rows = [c for c in POOL if text in c["name"]["full"].lower()]
        return {"data": {"Page": {"characters": rows}}}
    return {"data": {"Page": {"characters": POOL}}}


class CardArenaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = str(Path(self.tmp.name) / "arena.json")

    def tearDown(self):
        self.tmp.cleanup()

    def pack(self, player="Anu", seed=7):
        return arena.open_pack(player=player, _seed_for_tests=seed,
                               fetcher=_fetcher, store_path=self.store)

    def test_search_rows_carry_provenance_and_tier(self):
        out = arena.search_cards(query="Luffy", fetcher=_fetcher)
        self.assertTrue(out["ok"])
        card = out["cards"][0]
        self.assertEqual(card["card_id"], "anilist:40")
        self.assertEqual((card["tier"], card["rarity"]), (4, "legendary"))
        self.assertEqual(card["source"], "AniList")
        self.assertEqual(card["source_url"],
                         "https://anilist.co/character/40")
        self.assertTrue(card["retrieved_at"])

    def test_search_bad_input_and_not_found_named(self):
        self.assertEqual(arena.search_cards(query="")["error_kind"],
                         "bad_input")
        out = arena.search_cards(query="Nobody", fetcher=_fetcher)
        self.assertEqual(out["error_kind"], "not_found")
        out = arena.search_cards(query="Luffy", limit="many",
                                 fetcher=_fetcher)
        self.assertEqual(out["error_kind"], "bad_input")

    def test_card_detail_and_id_mismatch_refused(self):
        out = arena.card_detail(ref="anilist:62", fetcher=_fetcher)
        self.assertTrue(out["ok"])
        self.assertEqual(out["card"]["name"], "Roronoa Zoro")
        self.assertEqual(
            arena.card_detail(ref="../62", fetcher=_fetcher)["error_kind"],
            "bad_input")

        def wrong(query, variables):
            return {"data": {"Character": POOL[0]}}

        out = arena.card_detail(ref="anilist:62", fetcher=wrong)
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("mismatch", out["error"])

    def test_pack_costs_coins_and_persists_collection(self):
        out = self.pack()
        self.assertTrue(out["ok"], out)
        self.assertEqual(len(out["cards"]), arena.PACK_SIZE)
        self.assertEqual(out["coins_left"],
                         arena.STARTING_COINS - arena.PACK_COST)
        ids = [c["instance_id"] for c in out["cards"]]
        self.assertEqual(len(set(ids)), arena.PACK_SIZE)
        coll = arena.collection(player="Anu", store_path=self.store)
        self.assertEqual(coll["total"], arena.PACK_SIZE)
        prof = arena.profile(player="Anu", store_path=self.store)
        self.assertEqual(prof["packs_opened"], 1)
        self.assertEqual(prof["coins"], out["coins_left"])

    def test_pack_seed_is_deterministic(self):
        first = self.pack(seed=42)
        other_store = str(Path(self.tmp.name) / "other.json")
        second = arena.open_pack(player="Anu", _seed_for_tests=42,
                                 fetcher=_fetcher,
                                 store_path=other_store)
        self.assertEqual([c["card_id"] for c in first["cards"]],
                         [c["card_id"] for c in second["cards"]])

    def test_pack_rung_down_takes_no_coins(self):
        def down(query, variables):
            raise OSError("catalog unreachable")

        out = arena.open_pack(player="Anu", fetcher=down,
                              store_path=self.store)
        self.assertEqual(out["error_kind"], "rung_failed")
        prof = arena.profile(player="Anu", store_path=self.store)
        self.assertFalse(prof["joined"])

    def test_pack_refused_when_broke(self):
        for seed in range(1, 7):
            out = self.pack(seed=seed)
        self.assertEqual(out["error_kind"], "refused")
        self.assertIn("coins", out["error"])

    def test_trade_offer_accept_moves_both_cards(self):
        mine = self.pack(player="Anu", seed=1)["cards"][0]
        theirs = self.pack(player="Stephanie", seed=2)["cards"][0]
        offer = arena.trade(player="Anu", sub="offer",
                            partner="Stephanie",
                            give=mine["instance_id"],
                            want=theirs["instance_id"],
                            store_path=self.store)
        self.assertTrue(offer["ok"], offer)
        tid = offer["trade"]["trade_id"]
        listed = arena.trade(player="Stephanie", sub="list",
                             store_path=self.store)
        self.assertEqual(len(listed["trades"]), 1)
        # The offerer cannot accept their own offer.
        refused = arena.trade(player="Anu", sub="accept", trade_id=tid,
                              store_path=self.store)
        self.assertEqual(refused["error_kind"], "refused")
        done = arena.trade(player="Stephanie", sub="accept",
                           trade_id=tid, store_path=self.store)
        self.assertTrue(done["ok"], done)
        anu_ids = {c["instance_id"] for c in arena.collection(
            player="Anu", store_path=self.store)["cards"]}
        steph_ids = {c["instance_id"] for c in arena.collection(
            player="Stephanie", store_path=self.store)["cards"]}
        self.assertIn(theirs["instance_id"], anu_ids)
        self.assertIn(mine["instance_id"], steph_ids)
        # A completed trade cannot move cards twice.
        again = arena.trade(player="Stephanie", sub="accept",
                            trade_id=tid, store_path=self.store)
        self.assertEqual(again["error_kind"], "refused")

    def test_trade_ownership_and_self_trade_refused(self):
        mine = self.pack(player="Anu", seed=1)["cards"][0]
        self.pack(player="Stephanie", seed=2)
        out = arena.trade(player="Anu", sub="offer", partner="Anu",
                          give=mine["instance_id"],
                          want=mine["instance_id"],
                          store_path=self.store)
        self.assertEqual(out["error_kind"], "bad_input")
        out = arena.trade(player="Anu", sub="offer",
                          partner="Stephanie", give="deadbeef",
                          want="deadbeef", store_path=self.store)
        self.assertEqual(out["error_kind"], "refused")
        out = arena.trade(player="Anu", sub="offer", partner="Ghost",
                          give=mine["instance_id"], want="x",
                          store_path=self.store)
        self.assertEqual(out["error_kind"], "not_found")

    def test_trade_void_when_card_moved_already(self):
        mine = self.pack(player="Anu", seed=1)["cards"][0]
        theirs = self.pack(player="Stephanie", seed=2)["cards"][0]
        third = self.pack(player="Merlin", seed=3)["cards"][0]
        first = arena.trade(player="Anu", sub="offer",
                            partner="Stephanie",
                            give=mine["instance_id"],
                            want=theirs["instance_id"],
                            store_path=self.store)["trade"]["trade_id"]
        second = arena.trade(player="Anu", sub="offer", partner="Merlin",
                             give=mine["instance_id"],
                             want=third["instance_id"],
                             store_path=self.store)["trade"]["trade_id"]
        arena.trade(player="Merlin", sub="accept", trade_id=second,
                    store_path=self.store)
        out = arena.trade(player="Stephanie", sub="accept",
                          trade_id=first, store_path=self.store)
        self.assertEqual(out["error_kind"], "refused")
        self.assertIn("voided", out["error"])

    def test_profile_and_collection_before_joining(self):
        prof = arena.profile(player="New", store_path=self.store)
        self.assertFalse(prof["joined"])
        coll = arena.collection(player="New", store_path=self.store)
        self.assertEqual(coll["total"], 0)
        self.assertEqual(arena.profile(player="")["error_kind"],
                         "bad_input")

    def test_credential_image_url_dropped(self):
        bad = _character(1, "Bad", 10)
        # Built by concatenation so the secret scanner does not
        # read this fake credential fixture as a real secret.
        bad["image"] = {"large": "https://user:" + "pass@evil.example/x.png"}

        def fetcher(query, variables):
            return {"data": {"Page": {"characters": [bad]}}}

        out = arena.search_cards(query="Bad", fetcher=fetcher)
        self.assertIsNone(out["cards"][0]["image_url"])

    def test_unknown_action_named(self):
        out = arena.card_arena(action="dance")
        self.assertEqual(out["error_kind"], "bad_input")

    def test_register_declares_graph_and_schema_truth(self):
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    captured["fn"] = fn
                    return fn

                return deco

        arena.register(FakeRegistry())
        self.assertEqual(captured["name"], "card_arena")
        self.assertIs(captured["needs_brain"], False)
        graph = captured["metadata"]["graph"]
        self.assertEqual(set(graph),
                         {"inputs", "outputs", "cost", "latency",
                          "idempotency", "surfaces"})
        declared = set(captured["parameters"])
        handler = set(inspect.signature(captured["fn"]).parameters)
        self.assertEqual(declared, handler)


class BreakerRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = str(Path(self.tmp.name) / "arena.json")

    def tearDown(self):
        self.tmp.cleanup()

    def pack(self, player="Anu", seed=7):
        return arena.open_pack(player=player, _seed_for_tests=seed,
                               fetcher=_fetcher, store_path=self.store)

    def test_seed_not_caller_reachable(self):
        # No seed in the dispatcher or the registered schema: the
        # draw is server-seeded, farming by seed choice is closed.
        self.assertNotIn("seed", inspect.signature(
            arena.card_arena).parameters)
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured.update(kwargs)
                return lambda fn: fn

        arena.register(FakeRegistry())
        self.assertNotIn("seed", captured["parameters"])

    def test_malformed_inner_store_named_not_keyerror(self):
        Path(self.store).write_text(json.dumps(
            {"players": {"Anu": {"coins": 500}}, "trades": {}}))
        for out in (arena.collection(player="Anu", store_path=self.store),
                    arena.profile(player="Anu", store_path=self.store),
                    arena.trade(player="Anu", sub="list",
                                store_path=self.store)):
            self.assertEqual(out["error_kind"], "rung_failed")
            self.assertIn("malformed", out["error"])

    def test_duplicate_open_offer_refused(self):
        mine = self.pack(player="Anu", seed=1)["cards"][0]
        theirs = self.pack(player="Stephanie", seed=2)["cards"][0]
        kw = dict(player="Anu", sub="offer", partner="Stephanie",
                  give=mine["instance_id"], want=theirs["instance_id"],
                  store_path=self.store)
        self.assertTrue(arena.trade(**kw)["ok"])
        again = arena.trade(**kw)
        self.assertEqual(again["error_kind"], "refused")
        self.assertIn("duplicate", again["error"])

    def test_player_identity_case_insensitive_display_kept(self):
        self.pack(player="Anu", seed=1)
        prof = arena.profile(player="  ANU ", store_path=self.store)
        self.assertTrue(prof["joined"])
        self.assertEqual(prof["player"], "Anu")
        self.assertEqual(prof["packs_opened"], 1)
        coll = arena.collection(player="anu", store_path=self.store)
        self.assertEqual(coll["total"], arena.PACK_SIZE)
        self.assertEqual(arena.trade(
            player="anu", sub="offer", partner="ANU", give="x",
            want="y", store_path=self.store)["error_kind"], "bad_input")

    def test_negative_id_dropped_html_stripped_truncation_labelled(self):
        bad = _character(-5, "Neg", 10)
        html_row = _character(9, "Html", 10)
        html_row["description"] = "<b>hi</b> &amp; bye " + "x" * 700

        def fetcher(query, variables):
            return {"data": {"Page": {"characters": [bad, html_row]}}}

        out = arena.search_cards(query="x", fetcher=fetcher)
        self.assertEqual([c["character_id"] for c in out["cards"]], [9])
        card = out["cards"][0]
        self.assertNotIn("<b>", card["description"])
        self.assertIn("hi & bye", card["description"])
        self.assertTrue(card["description_truncated"])
        self.assertIn("[truncated]", card["description"])

    def test_malformed_media_node_drops_series_not_search(self):
        row = _character(11, "Odd", 10)
        row["media"] = {"nodes": ["oops", 42, None]}

        def fetcher(query, variables):
            return {"data": {"Page": {"characters": [row]}}}

        out = arena.search_cards(query="Odd", fetcher=fetcher)
        self.assertTrue(out["ok"], out)
        self.assertIsNone(out["cards"][0]["series"])

    def test_store_file_lock_blocks_other_holder(self):
        try:
            import fcntl
        except ImportError:
            self.skipTest("fcntl unavailable")
        self.pack(player="Anu", seed=1)
        lock_path = Path(self.store).with_suffix(".json.lock")
        handle = lock_path.open("a+")
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        done = []
        worker = threading.Thread(target=lambda: done.append(
            arena.collection(player="Anu", store_path=self.store)))
        worker.start()
        time.sleep(0.3)
        self.assertEqual(done, [])  # blocked on the file lock
        handle.close()
        worker.join(timeout=5)
        self.assertTrue(done and done[0]["ok"])

    def test_save_uses_unique_tmp_and_leaves_none(self):
        self.pack(player="Anu", seed=1)
        leftovers = list(Path(self.tmp.name).glob("*.tmp"))
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
