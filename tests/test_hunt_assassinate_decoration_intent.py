"""Hunt/assassinate/decoration defaults (live=False).

Unnamed hunt_go hunted savanna, assassinate hired
shadow, decoration_claim claimed all — silently; and
symbol/query names were ignored, so symbol=deep still
charged savanna. Named slug wins exactly, unnamed
names intent_source=default_<slug>, conflicts refuse.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import septorch


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
        for who in ("ada", "bob"):
            septorch("join", player=who,
                     store_path=self.store)

    def state(self):
        return json.loads(self.real.read_text())

    def save(self, st):
        self.real.write_text(json.dumps(st))

    def wallet(self, who="ada"):
        return self.state()["players"][who]["wallet_kobo"]

    def rich(self, who="ada", ngn=5_000_000):
        st = self.state()
        st["players"][who]["wallet_kobo"] = ngn * 100
        self.save(st)

    def test_hunt_symbol_binds_zone_not_default(self):
        self.rich()
        before = self.wallet()
        r = septorch("hunt_go", player="ada",
                     symbol="deep", amount=50000,
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["zone"], "deep")
        self.assertEqual(r["intent_source"], "symbol")
        self.assertEqual(r["cost_ngn"], 50000)
        self.assertLessEqual(self.wallet(),
                             before - 50000 * 100
                             + r["wallet_loot_ngn"] * 100)

    def test_hunt_unnamed_names_default(self):
        r = septorch("hunt_go", player="ada",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["zone"], "savanna")
        self.assertEqual(r["intent_source"],
                         "default_savanna")

    def test_hunt_conflicts_and_ignored_refuse(self):
        before = self.wallet()
        for kw in ({"item": "forest", "symbol": "deep"},
                   {"item": "moon"},
                   {"query": "deep", "item": "forest"},
                   {"item": "forest", "target": "bob"},
                   {"item": "forest", "country": "ghana"},
                   {"item": "forest", "amount": 2000},
                   {"item": "forest", "qty": 2}):
            r = septorch("hunt_go", player="ada",
                         store_path=self.store, **kw)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (kw, r))
        self.assertEqual(self.wallet(), before)
        self.assertEqual(
            self.state()["players"]["ada"]["hunt_count"], 0)

    def test_hunt_read_filter_and_conflict(self):
        r = septorch("hunt", player="ada", item="forest",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual([x["item"] for x in r["rows"]],
                         ["forest"])
        r = septorch("hunt", player="ada", item="forest",
                     symbol="deep", store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)
        r = septorch("hunt", player="ada",
                     store_path=self.store)
        self.assertEqual(len(r["rows"]), 3)

    def test_hunt_corrupt_state_named(self):
        st = self.state()
        st["players"]["ada"]["hunt_log"] = ["soon"]
        self.save(st)
        before = self.wallet()
        r = septorch("hunt_go", player="ada",
                     item="forest", store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        self.assertEqual(self.wallet(), before)

    def test_assassinate_symbol_binds_tier(self):
        self.rich()
        self.rich("bob", 2_000_000)
        before = self.wallet()
        r = septorch("assassinate", player="ada",
                     target="bob", symbol="phantom",
                     amount=700000, store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["outcome"]["tier"], "phantom")
        self.assertEqual(r["outcome"]["intent_source"],
                         "symbol")
        self.assertLess(self.wallet(), before)

    def test_assassinate_unnamed_names_default(self):
        self.rich()
        self.rich("bob", 2_000_000)
        r = septorch("assassinate", player="ada",
                     target="bob", store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["outcome"]["tier"], "shadow")
        self.assertEqual(r["outcome"]["intent_source"],
                         "default_shadow")

    def test_assassinate_conflicts_refuse_uncharged(self):
        self.rich()
        before = self.wallet()
        for kw in ({"item": "viper", "symbol": "phantom"},
                   {"item": "ghost"},
                   {"symbol": "viper", "amount": 150000},
                   {"item": "viper", "qty": 2},
                   {"item": "viper", "clan": "Alpha"},
                   {"query": "viper", "item": "shadow"}):
            r = septorch("assassinate", player="ada",
                         target="bob",
                         store_path=self.store, **kw)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (kw, r))
        self.assertEqual(self.wallet(), before)
        self.assertFalse(self.state()["players"]["ada"]
                         .get("last_assassin_at"))

    def test_assassins_read_filter(self):
        r = septorch("assassins", item="viper",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(list(r["tiers"]), ["viper"])
        r = septorch("assassins", item="viper",
                     symbol="shadow", store_path=self.store)
        self.assertEqual(r.get("error_kind"), "bad_input", r)

    def test_decoration_symbol_binds_one(self):
        r = septorch("decoration_claim", player="ada",
                     symbol="first-steps",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["claimed"], ["first-steps"])
        self.assertEqual(r["intent_source"], "symbol")

    def test_decoration_unnamed_names_default_all(self):
        r = septorch("decoration_claim", player="ada",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["item"], "all")
        self.assertEqual(r["intent_source"], "default_all")
        self.assertIn("first-steps", r["claimed"])

    def test_decoration_conflicts_and_read_filter(self):
        for kw in ({"item": "all", "symbol": "hunter"},
                   {"item": "crown"},
                   {"item": "all", "amount": 100},
                   {"item": "all", "qty": 2},
                   {"item": "all", "target": "bob"}):
            r = septorch("decoration_claim", player="ada",
                         store_path=self.store, **kw)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (kw, r))
        self.assertEqual(
            self.state()["players"]["ada"]["decorations"],
            {})
        r = septorch("decorations", player="ada",
                     query="hunter", store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual([x["item"] for x in r["rows"]],
                         ["hunter"])
        # space spelling maps to the hyphen slug
        r = septorch("decoration_claim", player="ada",
                     item="first steps",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["claimed"], ["first-steps"])

    def test_breaker_ignored_params_never_default(self):
        self.rich()
        before = self.wallet()
        for action, kw in (
                ("hunt_go", {"symbols": "deep"}),
                ("hunt_go", {"zone": "deep"}),
                ("hunt_go", {"leverage": 5}),
                ("hunt_go", {"item": "forest",
                             "amount": 9999.999}),
                ("assassinate", {"target": "bob",
                                 "symbols": "phantom"}),
                ("assassinate", {"target": "bob",
                                 "tier": "phantom"}),
                ("decoration_claim", {"symbols": "hunter"}),
                ("hunt", {"symbols": "forest"}),
                ("decorations", {"kind": "hunter"}),
                ("assassins", {"symbols": "viper"})):
            r = septorch(action, player="ada",
                         store_path=self.store, **kw)
            self.assertEqual(r.get("error_kind"),
                             "bad_input", (action, kw, r))
        self.assertEqual(self.wallet(), before)
        self.assertEqual(
            self.state()["players"]["ada"]["decorations"],
            {})

    def test_breaker_corrupt_finite_guards(self):
        for field, val in (("hunt_last_at", float("nan")),
                           ("hunt_log", [float("inf")]),
                           ("decorations", [])):
            st = self.state()
            st["players"]["ada"][field] = val
            self.save(st)
            action = ("decoration_claim"
                      if field == "decorations"
                      else "hunt_go")
            r = septorch(action, player="ada",
                         store_path=self.store)
            self.assertEqual(r.get("error_kind"),
                             "store_corrupt", (field, r))
            st = self.state()
            st["players"]["ada"][field] = (
                {} if field == "decorations" else
                [] if field == "hunt_log" else 0.0)
            self.save(st)
        self.rich()
        st = self.state()
        st["players"]["ada"]["last_assassin_at"] = \
            float("nan")
        self.save(st)
        before = self.wallet()
        r = septorch("assassinate", player="ada",
                     target="bob", store_path=self.store)
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        self.assertEqual(self.wallet(), before)


if __name__ == "__main__":
    unittest.main()
