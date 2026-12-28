"""Unified Devon settings + Devon-name rename (alias migration).

One settings record governs devon_agent and the living
economy; economy=off and group_redaction=off are honoured
end-to-end, not decorative. Primary module/endpoint/tool/
plain-word names are Devon names; pre-rename spellings resolve
as hidden aliases to the same objects/routes.
"""
import json
import tempfile
import unittest
from pathlib import Path

from nomorals.tools.devon_agent import devon_agent
from nomorals.tools.living_economy import (
    living_economy, living_economy_query, ux_card)


class UnifiedSettingsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.agent = str(Path(self.dir) / "agent.json")
        self.eco = str(Path(self.dir) / "eco.json")

    def test_choice_in_agent_honoured_in_economy(self):
        out = devon_agent(action="chat", owner="Anu",
                          text="turn off economy",
                          store_path=self.agent)
        self.assertEqual(out["reply"], "economy is now off.")
        joined = living_economy("join", player="Anu",
                                store_path=self.eco)
        self.assertFalse(joined["ok"])
        self.assertEqual(joined["error_kind"], "economy_off")
        devon_agent(action="chat", owner="Anu",
                    text="turn on economy", store_path=self.agent)
        self.assertTrue(living_economy(
            "join", player="Anu", store_path=self.eco)["ok"])

    def test_choice_in_economy_honoured_in_agent(self):
        living_economy("join", player="Anu", store_path=self.eco)
        living_economy("settings_set", player="Anu",
                       setting="group_redaction", value="off",
                       store_path=self.eco)
        out = devon_agent(action="settings", owner="Anu",
                          store_path=self.agent)
        self.assertFalse(out["settings"]["group_redaction"])
        # Reset in the agent resets everywhere.
        devon_agent(action="chat", owner="Anu",
                    text="reset settings", store_path=self.agent)
        out = living_economy("settings", player="Anu",
                             store_path=self.eco)
        self.assertTrue(all(out["settings"].values()))

    def test_economy_off_pauses_writes_uncharged(self):
        living_economy("join", player="Anu", store_path=self.eco)
        before = living_economy(
            "balance", player="Anu",
            store_path=self.eco)["wallet_ngn"]
        living_economy("settings_set", player="Anu",
                       setting="economy", value=False,
                       store_path=self.eco)
        for action, kw in (("deposit", {"amount": 100}),
                           ("quick_buy", {"item": "shield",
                                          "qty": 1}),
                           ("shop_quote", {"item": "shield",
                                           "qty": 1}),
                           ("units", {})):
            out = living_economy(action, player="Anu",
                                 store_path=self.eco, **kw)
            self.assertFalse(out["ok"], (action, out))
            self.assertEqual(out["error_kind"], "economy_off")
        # Balance/settings stay reachable; nothing charged.
        self.assertEqual(living_economy(
            "balance", player="Anu",
            store_path=self.eco)["wallet_ngn"], before)
        rows = living_economy("next_actions", player="Anu",
                              store_path=self.eco)["rows"]
        self.assertEqual(rows[0]["action"], "settings_set")
        # Another player is unaffected.
        self.assertTrue(living_economy(
            "join", player="Bello", store_path=self.eco)["ok"])

    def test_group_redaction_off_shows_own_detail(self):
        living_economy("join", player="Anu", store_path=self.eco)
        bal = living_economy_query(
            "balance", player="Anu", store_path=self.eco,
            scope="group")
        self.assertIn("Private", " ".join(bal["ux"]["lines"]))
        living_economy("settings_set", player="Anu",
                       setting="group_redaction", value="off",
                       store_path=self.eco)
        bal = living_economy_query(
            "balance", player="Anu", store_path=self.eco,
            scope="group",
            quote={"actor": "Anu", "scope": "dm",
                   "text": "my own words"})
        lines = " ".join(bal["ux"]["lines"])
        self.assertIn("Wallet", lines)
        self.assertNotIn("Private", lines)
        self.assertEqual(bal["ux"]["quote_context"]["state"],
                         "shown")
        # Another person's quoted words stay redacted even
        # with group_redaction off.
        card = ux_card(
            {"ok": True, "action": "balance", "player": "Anu",
             "wallet_ngn": 1, "bank_ngn": 0, "safe_ngn": 0,
             "tickets": 0, "bunker_level": 0, "hp": 100,
             "icu": False},
            actor="Anu", scope="group",
            settings={"group_redaction": False},
            quote={"actor": "Bello", "scope": "dm",
                   "text": "not yours"})
        self.assertEqual(card["quote_context"]["state"],
                         "redacted")

    def test_legacy_choices_seed_shared_record_once(self):
        # Pre-unification store: choice only in the economy rec.
        living_economy("join", player="Anu", store_path=self.eco)
        state = json.loads(Path(self.eco).read_text())
        state["players"]["anu"]["settings"] = {"gang": False}
        Path(self.eco).write_text(json.dumps(state))
        out = living_economy("settings", player="Anu",
                             store_path=self.eco)
        self.assertFalse(out["settings"]["gang"])
        out = devon_agent(action="settings", owner="Anu",
                          store_path=self.agent)
        self.assertFalse(out["settings"]["gang"])


class DevonNamesRenameTests(unittest.TestCase):
    def test_module_aliases_are_same_objects(self):
        from nomorals.arena import living_floor, septorch_floor
        from nomorals.tools import living_economy as le_mod
        from nomorals.tools import septorch as legacy_mod
        self.assertIs(legacy_mod, le_mod)
        self.assertIs(septorch_floor, living_floor)
        self.assertIs(legacy_mod.septorch,
                      le_mod.living_economy)
        self.assertIs(legacy_mod.SEPTORCH_ACTIONS,
                      le_mod.LIVING_ECONOMY_ACTIONS)

    def test_endpoint_primary_and_legacy_alias(self):
        from nomorals.api.devon_endpoints import (
            LEGACY_ROUTE_ALIASES, ROUTES, ROUTE_DOCS)
        paths = {(m, t) for m, t, _n in ROUTES}
        self.assertIn(("GET", "/v1/devon/living-economy"), paths)
        self.assertIn(("POST", "/v1/devon/living-economy"), paths)
        self.assertNotIn(("GET", "/v1/devon/septorch"), paths)
        self.assertEqual(
            LEGACY_ROUTE_ALIASES[("POST", "/v1/devon/septorch")],
            "devon_living_economy")
        self.assertTrue(any("living-economy" in k
                            for k in ROUTE_DOCS))
        self.assertFalse(any("septorch" in k for k in ROUTE_DOCS))

    def test_plain_word_primary_and_legacy_alias(self):
        from nomorals.arena.living_floor import (
            FLOOR_COMMANDS, parse_floor_text)
        self.assertIn("devonai", FLOOR_COMMANDS)
        self.assertNotIn("septorchai", FLOOR_COMMANDS)
        self.assertEqual(parse_floor_text(".devonai hi"),
                         ("devonai", ["hi"]))
        self.assertEqual(parse_floor_text(".septorchai hi"),
                         ("devonai", ["hi"]))
        self.assertEqual(parse_floor_text(".septorch hi"),
                         ("devonai", ["hi"]))

    def test_store_migration_reads_legacy_snapshot(self):
        d = tempfile.mkdtemp()
        legacy = Path(d) / "septorch.json"
        store = str(Path(d) / "living-economy.json")
        living_economy("join", player="Anu",
                       store_path=str(legacy))
        out = living_economy("balance", player="Anu",
                             store_path=store)
        self.assertTrue(out["ok"], out)
        living_economy("deposit", player="Anu", amount=50,
                       store_path=store)
        self.assertTrue(Path(store).exists())

    def test_hot_patch_organ_alias_canonicalises(self):
        from nomorals.tools.hot_patch import hot_patch
        d = tempfile.mkdtemp()
        store = str(Path(d) / "hp.json")
        out = hot_patch(action="ticket", user="ada",
                        organ="septorch", symptom="quantity cap",
                        store_path=store)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["organ"], "living_economy")
        status = hot_patch(action="status", store_path=store)
        self.assertIn("living_economy", status["organs"])
        self.assertNotIn("septorch", status["organs"])


if __name__ == "__main__":
    unittest.main()
