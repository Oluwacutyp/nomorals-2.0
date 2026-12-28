"""Redaction residuals (live=False).

Leet/glued/intervening/spaced secret shapes redact,
legit names render; button mint refuses secret-shaped
payload material and the boundary exemption is scoped
to clean payloads/hex activation tokens; redaction
counts are per-context (no concurrent interleave);
war/ranked clan rows carry builder corrupt naming.
Play NGN, real_money=False.
"""
import contextvars
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (  # noqa: E402
    _public_dict, _ranked_clan_public, _redact_secret_text,
    _ux_button, _war_clan_public, septorch, ux_card)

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

    def assertRedacted(self, text):
        out = _redact_secret_text(text)
        self.assertNotIn(CANARY, out, text)
        self.assertIn("[redacted]", out, text)

    def assertRenders(self, text):
        self.assertEqual(_redact_secret_text(text), text)

    # --- leet shapes ---
    def test_leet_token_equals(self):
        self.assertRedacted(f"t0ken={CANARY}")

    def test_leet_password_space_secretish(self):
        self.assertRedacted(f"p4ssw0rd {CANARY}")

    def test_leet_secret_colon(self):
        self.assertRedacted(f"s3cr3t: {CANARY}")

    def test_leet_key_and_api_key(self):
        self.assertRedacted(f"k3y={CANARY}")
        self.assertRedacted(f"ap1 k3y={CANARY}")

    # --- glued shapes ---
    def test_glued_uppercase_suffix(self):
        self.assertRedacted("tokenCanary12345678")

    def test_glued_digit_suffix(self):
        self.assertRedacted("password12345678")

    def test_glued_legit_words_render(self):
        self.assertRenders("tokenize the ledger")
        self.assertRenders("secretary general")
        self.assertRenders("Token2026 clan")
        self.assertRenders("passwords are hashed")

    # --- intervening words ---
    def test_intervening_is_the(self):
        self.assertRedacted(f"token is the {CANARY}")

    def test_intervening_for_my_account_is(self):
        self.assertRedacted(
            f"password for my account is {CANARY}")

    def test_intervening_legit_render(self):
        self.assertRenders("Secret Society")
        self.assertRenders("Token Bello")
        self.assertRenders("key to the city")
        self.assertRenders("token is the mascot")

    # --- spaced letters ---
    def test_spaced_keyword_equals(self):
        self.assertRedacted(f"t o k e n = {CANARY}")
        self.assertRedacted(f"p.a.s.s.w.o.r.d: {CANARY}")

    # --- payload mint refusal ---
    def test_button_mint_refuses_secret_param(self):
        b = _ux_button("Go", "clan_join",
                       {"clan": f"token={CANARY}"},
                       actor="p0", scope="dm", now=1000)
        self.assertIsNone(b)

    def test_button_bound_identity_exempt(self):
        # Actor is bound identity: recipient is that
        # actor, redacting breaks tap binding.
        b = _ux_button("Go", "balance", {},
                       actor="Token abc123456",
                       scope="dm", now=1000)
        self.assertIsNotNone(b)
        self.assertEqual(b["payload"]["actor"],
                         "Token abc123456")
        out = _public_dict({"buttons": [b]})
        self.assertEqual(
            out["buttons"][0]["payload"]["actor"],
            "Token abc123456")

    def test_button_mint_legit_name_ok(self):
        b = _ux_button("Join", "clan_join",
                       {"clan": "Token Bello"},
                       actor="Secret Society", scope="dm",
                       now=1000)
        self.assertIsNotNone(b)
        self.assertEqual(b["payload"]["params"]["clan"],
                         "Token Bello")

    def test_card_names_refused_button_count(self):
        card = ux_card(
            {"ok": True, "action": "clans",
             "rows": [{"clan": f"token={CANARY}"}]},
            actor="p0", scope="dm", now=1000)
        self.assertNotIn(CANARY, json.dumps(card))
        self.assertIn("buttons_refused_count", card)

    # --- scoped boundary exemption ---
    def test_crafted_payload_secret_redacted(self):
        out = _public_dict({"buttons": [{
            "id": "uxb_x",
            "payload": {"action": "balance",
                        "params": {"clan":
                                   f"token={CANARY}"},
                        "actor": "p0"}}]})
        self.assertNotIn(CANARY, json.dumps(out))
        self.assertGreaterEqual(
            out.get("secret_redactions", 0), 1)

    def test_clean_payload_verbatim(self):
        payload = {"action": "clan_join",
                   "params": {"clan": "Token Bello"},
                   "actor": "p0", "id": "uxb_abc123"}
        out = _public_dict({"buttons": [{
            "id": "uxb_abc123", "payload": payload}]})
        self.assertEqual(out["buttons"][0]["payload"],
                         payload)

    def test_crafted_activation_token_redacted(self):
        out = _public_dict({
            "activation_token": f"password={CANARY}"})
        self.assertNotIn(CANARY, json.dumps(out))

    def test_hex_activation_token_verbatim(self):
        tok = "ab" * 24
        out = _public_dict({"activation_token": tok})
        self.assertEqual(out["activation_token"], tok)

    # --- per-context counts ---
    def test_counts_thread_isolated(self):
        barrier = threading.Barrier(2)
        results = {}

        def work(name, n):
            barrier.wait()
            out = _public_dict(
                {f"k{i}": f"token={CANARY}"
                 for i in range(n)})
            results[name] = out["secret_redactions"]

        ts = [threading.Thread(target=work, args=("a", 3)),
              threading.Thread(target=work, args=("b", 5))]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(results, {"a": 3, "b": 5})

    def test_counts_copy_context_isolated(self):
        _public_dict({"x": f"token={CANARY}"})
        ctx = contextvars.copy_context()
        out = ctx.run(_public_dict,
                      {"y": f"token={CANARY}"})
        self.assertEqual(out["secret_redactions"], 1)
        out2 = _public_dict({"z": "clean"})
        self.assertNotIn("secret_redactions", out2)

    # --- builder clan rows ---
    def test_ranked_builder_corrupt_naming(self):
        row = _ranked_clan_public(
            {"clans": {}}, "clan-1",
            {"name": f"token={CANARY}", "rating": "x",
             "tourney_wins": -5})
        self.assertNotIn(CANARY, json.dumps(row))
        self.assertEqual(
            row["corrupt_fields"],
            ["rating", "tourney_wins"])
        self.assertEqual(row["corrupt_naming"],
                         "builder_corrupt_fields")
        self.assertEqual(row["tourney_wins"], 0)

    def test_war_builder_corrupt_naming(self):
        row = _war_clan_public(
            {"clans": {}}, "clan-1",
            {"name": "Clan 1", "war_wins": -3,
             "war_losses": 2, "war_draws": 1,
             "members": ["p0"]})
        self.assertEqual(row["corrupt_fields"],
                         ["war_wins"])
        self.assertEqual(row["wins"], 0)
        self.assertEqual(row["war_points"], 1)

    def test_ranked_and_war_doors_carry_summary(self):
        r = self.do("ranked_board")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["clan_corrupt_rows"], 0)
        self.assertEqual(r["clan_corrupt_policy"],
                         "door_refuses_record_junk")
        self.assertTrue(all(
            "corrupt_fields" not in row
            for row in r["clan_rows"]))
        w = self.do("war_board")
        self.assertTrue(w["ok"], w)
        self.assertEqual(w["corrupt_rows"], 0)
        self.assertEqual(w["corrupt_policy"],
                         "door_refuses_record_junk")

    def test_war_board_negative_wins_named_not_echoed(self):
        def bad(st):
            k = next(iter(st["clans"]))
            st["clans"][k]["war_wins"] = -3
        self.corrupt(bad)
        w = self.do("war_board")
        self.assertTrue(w["ok"], w)
        self.assertEqual(w["corrupt_rows"], 1)
        self.assertEqual(w["corrupt_fields"], ["war_wins"])
        row = [x for x in w["rows"]
               if x.get("corrupt_fields")][0]
        self.assertEqual(row["wins"], 0)

    # --- breaker incorporated ---
    def test_breaker_glued_case_and_lowercase(self):
        self.assertRedacted("Token12345678")
        self.assertRedacted("TOKEN12345678")
        self.assertNotIn(
            CANARY, _redact_secret_text(
                f"token{CANARY}"))
        self.assertNotIn(
            CANARY, _redact_secret_text(
                f"token.{CANARY}"))
        self.assertNotIn(
            CANARY, _redact_secret_text(
                f"mytoken={CANARY}"))

    def test_breaker_leet_twins_accent(self):
        for t in (f"5ecret={CANARY}", f"p@ssword={CANARY}",
                  f"70ken={CANARY}", f"pa55word={CANARY}",
                  f"t\u00f3ken={CANARY}"):
            self.assertRedacted(t)

    def test_breaker_intervening_colon_the(self):
        self.assertRedacted(f"token: the {CANARY}")
        self.assertRedacted(f"token is now {CANARY}")

    def test_breaker_identity_scoped(self):
        out = _public_dict({"buttons": [{
            "id": f"token={CANARY}",
            "payload": {"actor": "p0", "params": {
                "player": f"token={CANARY}",
                f"token={CANARY}": "x"}}}]})
        self.assertNotIn(CANARY, json.dumps(out))

    def test_breaker_redacted_target_mint_refused(self):
        b = _ux_button("Next", "ranked_board",
                       {"clan": "token=[redacted]"},
                       actor="p0", scope="dm", now=1000)
        self.assertIsNone(b)
        card = ux_card(
            {"ok": True, "action": "ranked_board",
             "rows": [], "clan_rows": [],
             "has_more": True, "page": 1, "limit": 20,
             "query": "",
             "resolved_clan": f"token={CANARY}"},
            actor="p0", scope="dm", now=1000)
        self.assertNotIn(CANARY, json.dumps(card))
        self.assertGreaterEqual(
            card["buttons_refused_count"], 1)

    def test_breaker_mint_check_no_count_inflation(self):
        _ux_button("Go", "clan_join",
                   {"clan": f"token={CANARY}"},
                   actor="p0", scope="dm", now=1000)
        out = _public_dict({"ok": True})
        self.assertNotIn("secret_redactions", out)

    def test_breaker_builder_bounds(self):
        row = _ranked_clan_public(
            {"clans": {}}, "c1",
            {"name": "C", "rating": 10 ** 12,
             "tourney_wins": 2.5})
        self.assertEqual(
            row["corrupt_fields"],
            ["rating", "tourney_wins"])
        w = _war_clan_public(
            {"clans": {}}, "c1",
            {"name": "C", "war_wins": 2.5,
             "members": ["a", "a", "b"]})
        self.assertEqual(w["corrupt_fields"],
                         ["members", "war_wins"])
        self.assertEqual(w["members"], 2)


if __name__ == "__main__":
    unittest.main()
