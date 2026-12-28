"""Redaction residuals 4 (live=False).

Title-case no-digit values redact on explicit credential
syntax and in free-text fields while bare chosen names
render; query gate allows legit whole-query phrases;
ranked/war corrupt summaries name exact scope with a
denominator. Play NGN, real_money=False.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (  # noqa: E402
    _public_dict, _redact_secret_text, _secret_query,
    septorch)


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

    def red(self, text, val):
        out = _redact_secret_text(text)
        self.assertNotIn(val, out, text)
        self.assertIn("[redacted]", out, text)

    def renders(self, text):
        self.assertEqual(_redact_secret_text(text), text)

    def test_title_explicit_is(self):
        self.red("password is Hunter", "Hunter")
        self.red("token was Hunter", "Hunter")
        self.red("password equals Hunter", "Hunter")

    def test_title_explicit_possessive(self):
        self.red("my password Hunter", "Hunter")
        self.red("your token Hunter", "Hunter")
        self.red("new password Hunter", "Hunter")

    def test_title_explicit_separator(self):
        self.red("token-Hunter", "Hunter")
        self.red("password/Hunter", "Hunter")
        self.red("token code Hunter", "Hunter")

    def test_title_glued_spaced(self):
        self.red("passwordHunter", "Hunter")
        self.red("t o k e n Hunter", "Hunter")

    def test_title_api_key(self):
        self.red("api key Hunter", "Hunter")
        self.red("secret key Hunter", "Hunter")

    def test_title_bare_names_render(self):
        for t in ("password Hunter", "Token Bello",
                  "Secret Society", "Password Bello",
                  "password for Hunter",
                  "secret key Bello"):
            self.renders(t)

    def test_title_free_text_redacts(self):
        out = _public_dict(
            {"detail": {"x": "password Hunter"}})
        self.assertNotIn("Hunter", str(out))
        self.assertEqual(out["secret_redactions"], 1)

    def test_title_free_name_renders(self):
        out = _public_dict(
            {"detail": {"name": "Token Bello"}})
        self.assertEqual(out["detail"]["name"],
                         "Token Bello")
        out = _public_dict({"name": "password Hunter"})
        self.assertEqual(out["name"], "password Hunter")

    def test_title_note_body_redact(self):
        for k in ("note", "body", "message", "memo"):
            out = _public_dict({k: "token Hunter"})
            self.assertNotIn("Hunter", str(out), k)

    def test_query_legit_phrases(self):
        for q in ("secret society", "Token Bello",
                  "token launch", "pin board",
                  "password reset", "secret santa",
                  "key lime", "secret-society",
                  "s3cret society"):
            self.assertFalse(_secret_query(q), q)

    def test_query_legit_tail(self):
        self.assertFalse(
            _secret_query("secret society clan"))
        self.assertFalse(
            _secret_query("token launch market"))

    def test_query_secret_still_refuses(self):
        for q in ("secret abcdef", "password hunter",
                  "token 12345678",
                  "secret society hunter",
                  "password secret society",
                  "token launch abcdef",
                  "secret society: hunter"):
            self.assertTrue(_secret_query(q), q)

    def test_browse_legit_query(self):
        r = self.do("browse", query="secret society")
        self.assertTrue(r.get("ok"), r)
        r = self.do("browse", query="password hunter")
        self.assertFalse(r.get("ok"), r)
        self.assertNotIn("hunter", str(r).lower())

    def test_clan_legit_name_query(self):
        r = self.do("clans", query="Token Bello")
        self.assertNotIn("secret-shaped", str(r))

    def test_summary_global_scope(self):
        self.corrupt(lambda st: st["clans"][
            list(st["clans"])[0]].update(
                {"rating": "junk"}))
        r = self.do("ranked_board", clan="Nope Clan")
        self.assertEqual(r["clan_corrupt_scope"],
                         "global_all_clans_pre_query_pre_page", r)
        self.assertEqual(r["clan_corrupt_rows_total"], 3)
        self.assertGreaterEqual(r["clan_corrupt_rows"], 1)

    def test_summary_filtered_scope(self):
        r = self.do("ranked_board", clan="Clan 0")
        self.assertEqual(r["clan_corrupt_scope"],
                         "filtered_clan_pre_query_pre_page", r)
        self.assertEqual(r["clan_corrupt_rows_total"], 1)

    def test_summary_war_global_scope(self):
        r = self.do("war_board", clan="Nope Clan")
        self.assertEqual(r["corrupt_scope"],
                         "global_all_clans_pre_query_pre_page", r)
        self.assertEqual(r["corrupt_rows_total"], 3)

    def test_breaker_title_bypasses(self):
        for t in ("password is the Hunter",
                  "password \u2014 Hunter",
                  "password 'Hunter'",
                  "password for my account Hunter",
                  "the password Hunter",
                  "auth token Hunter",
                  "mnemonic is Hunter",
                  "seed phrase Hunter",
                  "k e y Hunter",
                  "password is Vault",
                  "password now Hunter"):
            self.red(t, "Hunter" if "Vault" not in t
                     else "Vault")

    def test_breaker_query_leaks(self):
        for q in ("secret society \u730e\u4eba",
                  "token vault", "secret/society",
                  "pin society"):
            self.assertTrue(_secret_query(q), q)
        self.assertFalse(_secret_query("secret clan"))
        self.assertFalse(
            _secret_query("api key manager"))

    def test_breaker_free_container(self):
        out = _public_dict(
            {"detail": {"name": {"x":
                                 "password Hunter"}}})
        self.assertNotIn("Hunter", str(out))
        out = _public_dict({"label": "password Hunter"})
        self.assertNotIn("Hunter", str(out))

    def test_breaker_summary_global_main(self):
        r = self.do("ranked_board")
        self.assertEqual(r["clan_corrupt_scope"],
                         "global_all_clans_pre_query_"
                         "pre_page", r)
        self.assertEqual(r["clan_corrupt_rows_total"], 3)
        r = self.do("war_board")
        self.assertEqual(r["corrupt_scope"],
                         "global_all_clans_pre_query_"
                         "pre_page", r)

    def test_breaker_war_mismatch_summary(self):
        r = self.do("war_board", clan="Clan 0",
                    item="Clan 1")
        self.assertIn("corrupt_scope", r)

    def test_summary_clean_denominator(self):
        r = self.do("war_board", clan="Clan 1")
        self.assertEqual(r["corrupt_scope"],
                         "filtered_clan_pre_query_pre_page", r)
        self.assertEqual(r["corrupt_rows"], 0)
        self.assertEqual(r["corrupt_rows_total"], 1)


if __name__ == "__main__":
    unittest.main()
