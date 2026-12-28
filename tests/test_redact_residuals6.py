"""Redaction residuals 6 (live=False).

Trailing credential shapes after an exempt bare
name/combo word and after a hard stop redact; legit
name/common-noun continuations render; query legit
phrases widened. Play NGN, real_money=False.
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

    def test_trailing_after_bare_name(self):
        self.red("password Hunter fox", "fox")
        self.red("password Hunter fox2",
                 "Hunter", "fox2")
        self.red("password Hunter ABC123",
                 "Hunter", "ABC123")
        self.red("password Hunter Fox wolf", "wolf")
        self.red("token Bello fox", "fox")

    def test_trailing_after_combo(self):
        out = self.red("secret society hunter",
                       "hunter")
        self.assertIn("secret society", out)
        self.red("secret menu hunter", "hunter")
        self.red("key chain abc123", "abc123")
        self.red("secret society meeting hunter",
                 "hunter")

    def test_legit_continuations_render(self):
        for t in ("password Hunter Fox",
                  "password Hunter Fox Wolf",
                  "Secret Society", "Token Bello",
                  "secret menu", "token burning",
                  "key lime pie", "secret santa gift",
                  "secret society meeting",
                  "Secret Society meeting notes",
                  "token launch party",
                  "password reset email",
                  "secret menu items",
                  "pin board game"):
            self.renders(t)

    def test_hard_stop_trailing_strong(self):
        self.red("password hunter clan abc123",
                 "hunter", "abc123")
        self.red("password hunter and abc123",
                 "abc123")
        self.red("password hunter today fox2",
                 "fox2")
        self.red("token abc123 clan fox2", "fox2")

    def test_hard_stop_trailing_pairs(self):
        self.red("password hunter clan fox wolf",
                 "fox", "wolf")
        self.red("password hunter clan Fox Wolf",
                 "Fox", "Wolf")
        self.red("password hunter entered fox wolf",
                 "fox", "wolf")

    def test_hard_stop_legit_renders(self):
        out = self.red(
            "password hunter clan won yesterday",
            "hunter")
        self.assertIn("clan won yesterday", out)
        out = self.red("password hunter is wrong",
                       "hunter")
        self.assertIn("is wrong", out)
        out = self.red(
            "password hunter clan meeting today",
            "hunter")
        self.assertIn("clan meeting today", out)
        out = self.red("password is Hunter Clan",
                       "Hunter")
        self.assertIn("Clan", out)

    def test_query_legit_widened(self):
        for q in ("secret recipe book",
                  "secret santa gift",
                  "key lime pie",
                  "pin stripe suit",
                  "password reset email",
                  "secret agent mission",
                  "token holder rewards",
                  "secret gift", "token gift",
                  "key gift", "secret treasure hunt",
                  "secret garden party",
                  "secret clan meeting",
                  "secret menu items"):
            self.assertFalse(_secret_query(q), q)

    def test_query_still_refuses(self):
        for q in ("secret menu hunter", "token vault",
                  "secret hunter", "password fox",
                  "secret fox den", "token fox",
                  "secret gift hunter",
                  "key lime hunter"):
            self.assertTrue(_secret_query(q), q)

    def test_query_legit_door(self):
        r = self.do("clans", query="key lime pie")
        self.assertTrue(r.get("ok"), r)
        r = self.do("clans", query="secret hunter")
        self.assertFalse(r.get("ok"), r)
        self.assertNotIn("hunter", json.dumps(r))

    def test_public_surfaces(self):
        out = _public_dict(
            {"name": "password Hunter Fox"})
        self.assertEqual(out["name"],
                         "password Hunter Fox")
        out = _public_dict(
            {"detail": "password Hunter fox"})
        self.assertNotIn("fox", str(out).lower()
                         .replace("[redacted]", ""))
        out = _public_dict(
            {"detail": "Secret Society hunter"})
        self.assertNotIn("hunter", str(out))
        self.assertIn("Secret Society", str(out))

    def test_idempotent(self):
        for t in ("password Hunter fox2",
                  "secret society hunter",
                  "password hunter clan fox wolf"):
            once = _redact_secret_text(t)
            self.assertEqual(
                _redact_secret_text(once), once, t)

    def test_pagination_unchanged(self):
        r = self.do("clans", page=1, page_size=2)
        self.assertTrue(r.get("ok"), r)

    def test_breaker_separators(self):
        for t in ("password Hunter, fox",
                  "password Hunter; fox",
                  "password Hunter|fox",
                  "password Hunter_fox",
                  "password Hunter-fox",
                  "password Hunter/fox",
                  "password Hunter - fox",
                  "secret menu/hunter",
                  "password Hunter fox, wolf"):
            out = _redact_secret_text(t)
            self.assertNotIn("fox", out, t)
            self.assertNotIn("hunter", out.lower()
                             .replace("hunter", "", 1)
                             if "Hunter" in t else out,
                             t)
        self.renders("password Hunter-Fox")
        self.renders("password Mary-Jane")

    def test_breaker_distance_and_cap(self):
        self.red("password Hunter clan today fox",
                 "fox")
        self.red("key lime pie recipe hunter",
                 "hunter")
        out = _redact_secret_text(
            "password Hunter fox wolf bear lion "
            "tiger zebra elephant")
        self.assertNotIn("elephant", out)
        out = _redact_secret_text(
            "password Hunter " + "a" * 41)
        self.assertNotIn("aaa", out)

    def test_breaker_hard_stop_variants(self):
        self.red("password hunter clan Fox wolf",
                 "Fox", "wolf")
        self.red("password hunter clan fox and wolf",
                 "fox", "wolf")
        self.red("password hunter shop fox wolf",
                 "fox", "wolf")
        self.red("password hunter clan won fox wolf",
                 "fox", "wolf")
        out = self.red(
            "password hunter clan practice tonight",
            "hunter")
        self.assertIn("practice tonight", out)

    def test_breaker_legit_and_query(self):
        for t in ("secret dinner party",
                  "secret menus", "key lime tart",
                  "Secret Society gala",
                  "secret gift wrapping",
                  "password Hunter attended"):
            self.renders(t)
        out = _public_dict({"detail": "key lime pie"})
        self.assertEqual(out["detail"], "key lime pie")
        for q in ("secret recipe book club",
                  "key lime pie recipe",
                  "secret santa gift exchange",
                  "secret recipes"):
            self.assertFalse(_secret_query(q), q)
        for q in ("p@ssword hunter", "t0ken vault",
                  "s3cret gift hunter"):
            self.assertTrue(_secret_query(q), q)


if __name__ == "__main__":
    unittest.main()
