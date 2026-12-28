"""Redaction residual residuals (live=False).

Short keyword-space codes redact, keyword+long-digit
public names render in name fields and mint as button
targets, crafted group/unscoped identity redacts while
dm bound identity stays verbatim, ranked/war door
corrupt summaries are exact on refusal too.
Play NGN, real_money=False.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (  # noqa: E402
    _public_dict, _redact_secret_text, _secret_query,
    _ux_button, septorch)

CANARY = "canary123456"


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.store = str(self.dir / "s.json")
        for i in range(3):
            septorch("join", player=f"p{i}",
                     store_path=self.store)
            septorch("clan_create", player=f"p{i}",
                     clan=f"Clan {i}",
                     store_path=self.store)

    def do(self, action, player="p0", **kw):
        return septorch(action, player=player,
                        store_path=self.store, **kw)

    def corrupt(self, fn):
        state = json.loads(Path(self.store).read_text())
        fn(state)
        Path(self.store).write_text(json.dumps(state))

    def assertRedactedVal(self, text, val):
        out = _redact_secret_text(text)
        self.assertNotIn(val, out, text)
        self.assertIn("[redacted]", out, text)

    def assertRenders(self, text):
        self.assertEqual(_redact_secret_text(text), text)

    # --- short keyword-space codes ---
    def test_pin_otp_short_codes_redact(self):
        self.assertRedactedVal("pin 4821", "4821")
        self.assertRedactedVal("otp 731905", "731905")
        self.assertRedactedVal("my pin is 4821", "4821")
        self.assertRedactedVal("pin code 4821", "4821")
        self.assertRedactedVal("passcode a1b2c3", "a1b2c3")
        self.assertRedactedVal("p1n 4821", "4821")
        self.assertRedactedVal("pin-4821", "4821")
        self.assertRedactedVal("p.i.n 4821", "4821")
        self.assertRedactedVal("my otp code is 731905",
                               "731905")
        self.assertRedactedVal("token-abc123", "abc123")
        self.assertRedactedVal("t o k e n abc123", "abc123")
        self.assertRedactedVal("password-hunter2",
                               "hunter2")
        self.assertRenders("pinball-4821")
        self.assertRenders("pin.2026 clan")

    def test_pin_year_name_renders(self):
        self.assertRenders("Pin 2026 clan")
        self.assertRenders("otp society")
        self.assertRenders("pinball wizard")

    def test_password_short_value_redacts(self):
        self.assertRedactedVal("password hunter2", "hunter2")
        self.assertRedactedVal("pwd abc123", "abc123")
        # No-digit short value: named residual tradeoff.
        self.assertRedactedVal("password hunter", "hunter")

    def test_token_short_mix_redacts_name_renders(self):
        self.assertRedactedVal("token abc123", "abc123")
        self.assertRenders("Token Bello1")
        self.assertRenders("Token Bello")
        self.assertRenders("Secret Society")
        self.assertRenders("tokenize the ledger")

    def test_query_gate_pin_otp(self):
        self.assertTrue(_secret_query("pin 4821"))
        self.assertTrue(_secret_query("otp 731905"))
        self.assertFalse(_secret_query("pin"))
        self.assertFalse(_secret_query("pinball xyz"))

    # --- keyword+long-digit public names ---
    def test_name_field_renders_free_text_redacts(self):
        out = _public_dict({
            "clan": "Token 12345678",
            "name": "Secret 87654321",
            "canonical_id": "token-12345678",
            "detail": "Token 12345678"})
        self.assertEqual(out["clan"], "Token 12345678")
        self.assertEqual(out["name"], "Secret 87654321")
        self.assertEqual(out["canonical_id"],
                         "token-12345678")
        self.assertNotIn("12345678", out["detail"])

    def test_name_shaped_clan_end_to_end(self):
        self.do("join", player="p9")
        r = self.do("clan_create", player="p9",
                    clan="Token 12345678")
        self.assertTrue(r["ok"], r)
        rows = self.do("clans", limit=50)["rows"]
        self.assertIn("Token 12345678",
                      [x["clan"] for x in rows])
        board = self.do("ranked_board", limit=50)
        self.assertIn(
            "Token 12345678",
            [x["clan"] for x in board["clan_rows"]])

    def test_button_mints_name_shaped_target(self):
        b = _ux_button("Join", "clan_join",
                       {"clan": "Token 12345678"},
                       actor="p0", scope="group",
                       now=1000)
        self.assertIsNotNone(b)
        self.assertEqual(b["payload"]["params"]["clan"],
                         "Token 12345678")
        out = _public_dict({"buttons": [b]})
        self.assertEqual(
            out["buttons"][0]["payload"]["params"]["clan"],
            "Token 12345678")

    def test_button_name_shape_not_a_bypass(self):
        # Query param and free-text shapes still refuse.
        self.assertIsNone(_ux_button(
            "Go", "clans", {"query": "Token 12345678"},
            actor="p0", scope="dm", now=1000))
        self.assertIsNone(_ux_button(
            "Go", "clan_join",
            {"clan": f"Token 12345678 {CANARY}"},
            actor="p0", scope="dm", now=1000))
        self.assertIsNone(_ux_button(
            "Go", "clan_join",
            {"clan": f"token={CANARY}"},
            actor="p0", scope="dm", now=1000))

    # --- crafted identity scope ---
    def test_group_identity_redacts_dm_verbatim(self):
        out = _public_dict({"buttons": [{
            "payload": {"actor": f"token {CANARY}",
                        "scope": "group",
                        "params": {
                            "player": f"token {CANARY}"}}}]})
        self.assertNotIn(CANARY, json.dumps(out))
        self.assertEqual(out["secret_redactions"], 2)
        dm = _public_dict({"buttons": [{
            "payload": {"actor": "Token abc123456",
                        "scope": "dm", "params": {}}}]})
        self.assertEqual(
            dm["buttons"][0]["payload"]["actor"],
            "Token abc123456")

    def test_unscoped_crafted_identity_redacts(self):
        out = _public_dict({"buttons": [{
            "payload": {"actor": f"token {CANARY}",
                        "params": {}}}]})
        self.assertNotIn(CANARY, json.dumps(out))

    def test_mint_group_secret_actor_refused_dm_ok(self):
        self.assertIsNone(_ux_button(
            "Go", "balance", {},
            actor="Token abc123456", scope="group",
            now=1000))
        self.assertIsNotNone(_ux_button(
            "Go", "balance", {},
            actor="Token abc123456", scope="dm",
            now=1000))
        # Name-shaped actor mints in group too.
        self.assertIsNotNone(_ux_button(
            "Go", "balance", {},
            actor="Token 12345678", scope="group",
            now=1000))

    def test_clean_identity_group_verbatim(self):
        out = _public_dict({"buttons": [{
            "payload": {"actor": "Token Bello",
                        "scope": "group",
                        "params": {"player": "Token Bello"}}}]})
        self.assertEqual(
            out["buttons"][0]["payload"]["actor"],
            "Token Bello")
        self.assertNotIn("secret_redactions", out)

    # --- door corrupt summaries exact on refusal ---
    def test_ranked_refusal_summary_exact(self):
        def bad(state):
            c = next(iter(state["clans"].values()))
            c["rating"] = "junk"
            c["tourney_wins"] = 2.5
        self.corrupt(bad)
        r = self.do("ranked_board")
        self.assertFalse(r["ok"], r)
        self.assertEqual(r["error_kind"], "store_corrupt")
        self.assertTrue(r["clan_corrupt_refused"])
        self.assertGreaterEqual(r["clan_corrupt_rows"], 1)
        self.assertIn("rating", r["clan_corrupt_fields"])
        self.assertIn("tourney_wins",
                      r["clan_corrupt_fields"])
        self.assertEqual(r["clan_corrupt_policy"],
                         "door_refuses_record_junk")

    def test_ranked_clean_summary_zero_no_refused(self):
        r = self.do("ranked_board")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["clan_corrupt_rows"], 0)
        self.assertNotIn("clan_corrupt_refused", r)

    def test_war_refusal_summary_exact(self):
        def bad(state):
            c = next(iter(state["clans"].values()))
            c["war_wins"] = "junk"
            c["members"] = "junk"
        self.corrupt(bad)
        r = self.do("war_board")
        self.assertFalse(r["ok"], r)
        self.assertEqual(r["error_kind"], "store_corrupt")
        self.assertTrue(r["corrupt_refused"])
        self.assertGreaterEqual(r["corrupt_rows"], 1)
        self.assertIn("war_wins", r["corrupt_fields"])
        self.assertIn("members", r["corrupt_fields"])

    def test_war_clean_summary_zero_no_refused(self):
        r = self.do("war_board")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["corrupt_rows"], 0)
        self.assertNotIn("corrupt_refused", r)

    def test_ranked_junk_record_summary(self):
        def bad(state):
            k = next(iter(state["clans"]))
            state["clans"][k] = "junk"
        self.corrupt(bad)
        r = self.do("ranked_board")
        self.assertFalse(r["ok"], r)
        self.assertGreaterEqual(r["clan_corrupt_rows"], 1)
        self.assertIn("record", r["clan_corrupt_fields"])


    def test_breaker_glued_shield_twins(self):
        for text, val in [
                ("pin4821", "4821"), ("otp731905", "731905"),
                ("pwdabc123", "abc123"),
                ("passwordhunter2", "hunter2"),
                ("tokenabc123", "abc123"),
                ("pin token abc123456", "abc123456"),
                ("pin number 4821", "4821"),
                ("pin;4821", "4821"),
                ("token - abc123", "abc123"),
                ("pass word hunter2", "hunter2"),
                ("token 123456", "123456"),
                ("p.i.n-4821", "4821")]:
            self.assertRedactedVal(text, val)
            self.assertTrue(_secret_query(text), text)
        self.assertRenders("pinball4821")
        self.assertRenders("Secret Society")

    def test_breaker_scope_spoof_and_name_boundary(self):
        out = _public_dict({"buttons": [{
            "payload": {"actor": "p0", "scope": "group",
                        "params": {
                            "scope": "dm",
                            "player": f"token {CANARY}"}}}]})
        self.assertNotIn(CANARY, json.dumps(out))
        out = _public_dict({"scope": "group", "x": {
            "scope": "dm", "payload": {
                "actor": f"token {CANARY}",
                "params": {}}}})
        self.assertNotIn(CANARY, json.dumps(out))
        b = _ux_button("Go", "transfer",
                       {"target": "Token 12345678"},
                       actor="p0", scope="group", now=1000)
        self.assertEqual(
            _public_dict({"buttons": [b]})["buttons"][0]
            ["payload"]["params"]["target"],
            "Token 12345678")
        self.assertNotIn(
            "48213", json.dumps(
                _public_dict({"name": "Pin 48213"})))


if __name__ == "__main__":
    unittest.main()
