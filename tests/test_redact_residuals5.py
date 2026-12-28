"""Redaction residuals 5 (live=False).

Two/three-word credentials redact every word, name
shapes (McDonald/Mary-Jane/O'Brien/VanDerBerg/Abcd)
render bare and redact explicit/strict, query gate
legit phrases widened. Play NGN, real_money=False.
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

    def red(self, text, *vals):
        out = _redact_secret_text(text)
        for v in vals:
            self.assertNotIn(v, out, text)
        self.assertIn("[redacted]", out, text)
        return out

    def renders(self, text):
        self.assertEqual(_redact_secret_text(text), text)

    def test_two_word_explicit(self):
        self.red("password is Hunter Fox",
                 "Hunter", "Fox")
        self.red("token was Hunter Fox",
                 "Hunter", "Fox")
        self.red("password: Hunter Fox",
                 "Hunter", "Fox")
        self.red("my password is Hunter Fox today",
                 "Hunter", "Fox")

    def test_two_word_lowercase(self):
        self.red("password hunter fox",
                 "hunter", "fox")
        self.red("password is hunter fox wolf",
                 "hunter", "fox", "wolf")
        self.red("password hunter2 fox",
                 "hunter2", "fox")

    def test_two_word_strict_detail(self):
        out = _public_dict(
            {"detail": "password Hunter Fox"})
        self.assertNotIn("Hunter", str(out))
        self.assertNotIn("Fox", str(out))
        self.assertEqual(out["secret_redactions"], 2)

    def test_second_word_stoplist_renders(self):
        out = self.red("password is Hunter Clan",
                       "Hunter")
        self.assertIn("Clan", out)
        out = self.red("password hunter2 today",
                       "hunter2")
        self.assertIn("today", out)
        out = self.red("password hunter is wrong",
                       "hunter")
        self.assertIn("is wrong", out)
        out = self.red("token abcdef clan", "abcdef")
        self.assertIn("clan", out)

    def test_bare_two_word_name_renders(self):
        self.renders("password Hunter Fox")
        self.renders("Token Bello clan")
        self.renders("Secret Society")
        self.renders("password Hunter")

    def test_name_shapes_bare_render(self):
        for t in ("password McDonald",
                  "password MacArthur",
                  "password Mary-Jane",
                  "password Abcd",
                  "password O'Brien",
                  "password VanDerBerg",
                  "password HunterFox"):
            self.renders(t)

    def test_name_shapes_explicit_redact(self):
        for t, v in (("password is McDonald",
                      "McDonald"),
                     ("password is Mary-Jane",
                      "Mary-Jane"),
                     ("password is Abcd", "Abcd"),
                     ("token was VanDerBerg",
                      "VanDerBerg")):
            self.red(t, v)

    def test_name_shapes_strict_redact(self):
        out = _public_dict(
            {"detail": "password McDonald"})
        self.assertNotIn("McDonald", str(out))
        out = _public_dict(
            {"name": "password McDonald"})
        self.assertEqual(out["name"],
                         "password McDonald")

    def test_query_legit_widened(self):
        for q in ("secret menu", "token burning",
                  "token supply", "token governance",
                  "pin lock", "password hint",
                  "key chain", "secret menu clan",
                  "api key manager clan",
                  "seed phrase recovery clan",
                  "token burn", "secret door",
                  "password generator"):
            self.assertFalse(_secret_query(q), q)

    def test_query_still_refuses(self):
        for q in ("token vault", "secret vault",
                  "secret code", "token hunter",
                  "password hunter",
                  "secret menu hunter",
                  "token burning hunter",
                  "api key manager hunter"):
            self.assertTrue(_secret_query(q), q)

    def test_query_legit_door(self):
        r = self.do("clans", query="secret menu")
        self.assertTrue(r.get("ok"), r)
        r = self.do("clans", query="token hunter")
        self.assertFalse(r.get("ok"), r)
        self.assertNotIn("hunter", json.dumps(r))

    def test_breaker_four_word_and_stoplist(self):
        self.red("password is hunter fox wolf bear",
                 "hunter", "fox", "wolf", "bear")
        self.red("password is hunter garden fox",
                 "hunter", "garden", "fox")
        self.red("password: abc12345 fox",
                 "abc12345", "fox")

    def test_breaker_separator_shapes(self):
        for t in ("password is hunter / fox",
                  "password is hunter (fox)",
                  "password is hunter\nfox",
                  "password is hunter fox_wolf",
                  "password is hunter ox",
                  "password is hunter 4821"):
            self.red(t, "hunter")
            self.assertNotIn("fox", _redact_secret_text(t)
                             .lower().replace(
                                 "[redacted]", ""), t)

    def test_breaker_legit_surfaces(self):
        self.renders("secret menu")
        self.renders("token burning")
        out = _public_dict({"detail": "Secret Menu"})
        self.assertEqual(out["detail"], "Secret Menu")
        out = self.red("password hunter2 entered",
                       "hunter2")
        self.assertIn("entered", out)
        self.renders("password DeLaCruz")
        self.renders("password McDo")

    def test_breaker_query(self):
        for q in ("secret stairs", "secret notes",
                  "token genesis", "password rules",
                  "password requirements",
                  "secret menu today",
                  "pin lock screen",
                  "key chain holder",
                  "secret menu!"):
            self.assertFalse(_secret_query(q), q)
        for q in ("password arena clan",
                  "pin castle menu"):
            self.assertTrue(_secret_query(q), q)

    def test_idempotent_two_word(self):
        once = _redact_secret_text(
            "password is Hunter Fox")
        self.assertEqual(
            _redact_secret_text(once), once)


if __name__ == "__main__":
    unittest.main()
