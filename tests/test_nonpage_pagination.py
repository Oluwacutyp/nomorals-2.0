"""Non-page doors pagination (live=False).

units/vehicles/rewards/next_actions ignored page/limit and
next_actions truncated rows[:8] unnamed; writes executed
with junk pagination; bool page=True passed _ignored_params
as the default.  Now those doors (plus armoury/movement)
page via _page with named meta, a global gate refuses
non-default page/limit on every other door, and ignored-
param defaults are exact-type.
"""
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (
    format_septorch_query, septorch)


class EvilInt(int):
    def __eq__(self, other):
        return True
    __hash__ = int.__hash__


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.store = str(self.dir / "s.json")
        septorch("join", player="ada",
                 store_path=self.store)

    def do(self, action, player="ada", **kw):
        return septorch(action, player=player,
                        store_path=self.store, **kw)

    def test_units_paginated_meta(self):
        r = self.do("units", limit=3)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(len(r["rows"]), 3)
        self.assertGreater(r["total"], 3)
        self.assertEqual(r["shown"], 3)
        self.assertEqual(r["not_shown"], r["total"] - 3)
        self.assertTrue(r["has_more"])
        self.assertEqual(r["silent_drops"], 0)
        r2 = self.do("units", limit=3, page=2)
        self.assertTrue(r2.get("ok"), r2)
        self.assertNotEqual(
            [x["unit"] for x in r["rows"]],
            [x["unit"] for x in r2["rows"]])

    def test_units_kind_filter_and_bad_kind(self):
        r = self.do("units", kind="train", limit=50)
        self.assertTrue(r.get("ok"), r)
        self.assertTrue(all(x["kind"] == "train"
                            for x in r["rows"]))
        self.assertEqual(r["kind"], "train")
        bad = self.do("units", kind="phantom")
        self.assertFalse(bad.get("ok"), bad)

    def test_units_junk_and_beyond_refused(self):
        for kw in ({"limit": 51}, {"page": 0},
                   {"page": "2"}, {"limit": True}):
            r = self.do("units", **kw)
            self.assertFalse(r.get("ok"), (kw, r))
        r = self.do("units", page=999)
        self.assertFalse(r.get("ok"), r)
        self.assertTrue(r["page_beyond_end"])

    def test_vehicles_paginated(self):
        r = self.do("vehicles", limit=4)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(len(r["rows"]), 4)
        self.assertEqual(r["total"], 10)
        self.assertEqual(r["vehicle_count"], 10)
        self.assertEqual(r["not_shown"], 6)
        r3 = self.do("vehicles", limit=4, page=3)
        self.assertEqual(len(r3["rows"]), 2)
        self.assertFalse(r3["has_more"])

    def test_rewards_paginated_totals_full_board(self):
        full = self.do("rewards", limit=50)
        self.assertTrue(full.get("ok"), full)
        r = self.do("rewards", limit=2)
        self.assertEqual(len(r["rows"]), 2)
        self.assertEqual(r["total"], full["total"])
        self.assertEqual(r["claimable_total_ngn"],
                         full["claimable_total_ngn"])

    def test_next_actions_no_unnamed_truncation(self):
        r = self.do("next_actions", limit=2)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(len(r["rows"]), 2)
        self.assertGreaterEqual(r["total"], 2)
        self.assertEqual(r["shown"] + r["not_shown"],
                         r["total"])
        full = self.do("next_actions", limit=50)
        self.assertEqual(len(full["rows"]), full["total"])
        self.assertEqual(full["next"],
                         full["rows"][0]["action"])

    def test_movement_paginated(self):
        r = self.do("movement", limit=3)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(len(r["destinations"]), 3)
        self.assertGreater(r["total"], 3)
        self.assertTrue(r["has_more"])
        text = format_septorch_query(r)
        self.assertIn("movement page=2", text)

    def test_armoury_composite_meta(self):
        r = self.do("armoury", limit=2)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["meta_scope"],
                         "mech_rows+vehicle_rows")
        self.assertEqual(
            r["total"],
            r["mech_meta"]["total"]
            + r["vehicle_meta"]["total"])
        self.assertEqual(
            r["shown"],
            len(r["mech_rows"]) + len(r["vehicle_rows"]))
        self.assertTrue(r["has_more"])

    def test_armoury_page_beyond_one_list_named(self):
        # Vehicles (10) outlast mech rows at limit=5 page=2
        # or vice versa: composite must not die on the
        # shorter list's beyond-end.
        r = self.do("armoury", limit=5, page=2)
        self.assertTrue(r.get("ok"), r)
        self.assertGreater(r["shown"], 0)

    def test_armoury_beyond_both_refused(self):
        r = self.do("armoury", page=999)
        self.assertFalse(r.get("ok"), r)
        self.assertTrue(r["page_beyond_end"])
        self.assertIn("mech_meta", r)

    def test_write_junk_pagination_refused_uncharged(self):
        before = self.do("balance")
        for kw in ({"page": "junk"}, {"limit": 999},
                   {"page": 2}, {"limit": 5},
                   {"page": True}, {"limit": False},
                   {"page": EvilInt(999)}):
            r = self.do("daily_claim", **kw)
            self.assertFalse(r.get("ok"), (kw, r))
            self.assertIn("does not take", r["error"])
        after = self.do("balance")
        self.assertEqual(before["wallet_ngn"],
                         after["wallet_ngn"])

    def test_write_named_defaults_still_execute(self):
        r = self.do("daily_claim", page="", limit=None)
        self.assertTrue(r.get("ok"), r)
        r2 = self.do("balance", page=1.0, limit=20.0)
        self.assertTrue(r2.get("ok"), r2)

    def test_read_nonpaginated_nondefault_refused(self):
        for act in ("balance", "help", "status",
                    "assassins", "daily"):
            r = self.do(act, page=2)
            self.assertFalse(r.get("ok"), (act, r))

    def test_ignored_params_bool_not_default(self):
        # hunt_go is a write whose ignored-param check used
        # `raw not in ok_vals`: True == 1 passed as page
        # default.  Global gate + exact-type both refuse.
        r = self.do("hunt_go", item="savanna", page=True)
        self.assertFalse(r.get("ok"), r)
        r = self.do("hunt", leverage=True)
        self.assertFalse(r.get("ok"), r)

    def test_query_filters_new_doors(self):
        r = self.do("vehicles", query="scout", limit=50)
        self.assertTrue(r.get("ok"), r)
        self.assertTrue(all("scout" in x["unit"]
                            for x in r["rows"]))
        self.assertLess(r["total"], 10)

    def test_format_hints_name_next_page(self):
        for act in ("units", "vehicles", "rewards"):
            r = self.do(act, limit=1)
            self.assertTrue(r.get("ok"), (act, r))
            if r.get("has_more"):
                self.assertIn(f"{act} page=2",
                              format_septorch_query(r))

    def test_paginated_defaults_normalized(self):
        r = self.do("units", page="", limit=None)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual((r["page"], r["limit"]), (1, 20))

    def test_replay_differing_page_conflicts_not_gate(self):
        septorch("join", player="bob",
                 store_path=self.store)
        r = self.do("transfer", target="bob", amount=100,
                    op_id="op-pg")
        self.assertTrue(r.get("ok"), r)
        before = self.do("balance")["wallet_ngn"]
        r = self.do("transfer", target="bob", amount=100,
                    op_id="op-pg", page=2)
        self.assertEqual(r.get("error_kind"), "conflict", r)
        self.assertEqual(self.do("balance")["wallet_ngn"],
                         before)
        # First execution with junk page + fresh op_id
        # refuses at the gate and records nothing: the
        # same op_id then executes cleanly at defaults.
        r = self.do("transfer", target="bob", amount=100,
                    op_id="op-pg2", page="junk")
        self.assertFalse(r.get("ok"), r)
        r = self.do("transfer", target="bob", amount=100,
                    op_id="op-pg2")
        self.assertTrue(r.get("ok"), r)
        self.assertFalse(r.get("deduped"), r)

    def test_clan_board_still_paginated(self):
        self.do("clan_create", clan="Red Lions")
        r = self.do("clan_board", limit=1)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["total"], 1)

    def test_evilstr_eq_hijack_refused(self):
        class EvilStr(str):
            def __eq__(self, o):
                return True
            __hash__ = str.__hash__
        septorch("join", player="bob",
                 store_path=self.store)
        before = self.do("balance")["wallet_ngn"]
        r = self.do("transfer", target="bob", amount=100,
                    page=EvilStr("junk"))
        self.assertFalse(r.get("ok"), r)
        self.assertEqual(self.do("balance")["wallet_ngn"],
                         before)
        r = self.do("units", page=EvilStr("junk"))
        self.assertFalse(r.get("ok"), r)

    def test_alliance_board_paginated(self):
        r = self.do("alliance_board", limit=1)
        self.assertTrue(r.get("ok"), r)
        self.assertIn("total", r)

    def test_gate_junk_store_path_named_not_crash(self):
        r = septorch("transfer", player="ada",
                     target="bob", amount=1, op_id="x1",
                     page=2, store_path=123)
        self.assertFalse(r.get("ok"), r)

    def test_next_actions_format(self):
        r = self.do("next_actions", limit=1)
        text = format_septorch_query(r)
        self.assertIn("Next moves", text)
        self.assertIn("next_actions page=2", text)

    def test_units_hint_preserves_kind(self):
        r = self.do("units", kind="train", limit=1)
        self.assertIn("kind=train",
                      format_septorch_query(r))

    def test_armoury_format_renders_vehicles(self):
        r = self.do("armoury", query="scout", limit=5)
        self.assertTrue(r.get("ok"), r)
        self.assertIn("scout-bike",
                      format_septorch_query(r))
        self.assertEqual(r["limit_scope"], "per_list")

    def test_singular_ranked_refuses_pagination(self):
        r = self.do("ranked", page=999, limit=50)
        self.assertFalse(r.get("ok"), r)

    def test_board_ignored_exact_type(self):
        r = self.do("season_board", leverage=True)
        self.assertFalse(r.get("ok"), r)
        r = self.do("vehicles", kind="phantom")
        self.assertFalse(r.get("ok"), r)
        r = self.do("movement", sort="zzz")
        self.assertFalse(r.get("ok"), r)


if __name__ == "__main__":
    unittest.main()
