"""Redaction residuals 7 (live=False).

Title-run cap after bare name/combo, single unknown
word after hard stop, broad legit vocabulary for
secret/token/key/pin (never password). Play NGN,
real_money=False.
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

    def test_title_cap_name(self):
        self.renders("password Hunter Fox Wolf")
        self.red("password Hunter Fox Wolf Bear",
                 "Bear")
        self.red("password Hunter Fox Wolf Bear Lion",
                 "Bear", "Lion")
        self.red("token Bello Hunter Fox", "Fox")

    def test_title_cap_combo(self):
        self.renders("Secret Society Hunter")
        self.red("Secret Society Hunter Fox", "Fox")
        self.red("secret menu Hunter Fox", "Fox")
        self.renders("Secret Society Annual Gala")
        self.renders("Token Bello Fan Club")

    def test_hard_stop_single(self):
        self.red("password hunter clan fox",
                 "hunter", "fox")
        self.red("password hunter clan Fox", "Fox")
        self.red("password hunter clan fox today",
                 "fox")
        self.red("password hunter and fox", "fox")

    def test_hard_stop_legit(self):
        for tail in ("clan won yesterday",
                     "clan meeting today",
                     "clan practice tonight",
                     "is wrong",
                     "clan championship"):
            out = self.red(
                f"password hunter {tail}", "hunter")
            self.assertIn(tail, out)

    def test_broad_legit_render(self):
        for t in ("secret waterfall",
                  "secret banana bread",
                  "key coffee shop",
                  "secret winter market",
                  "secret spring garden party",
                  "token coffee", "pin dog park",
                  "secret waterfall trail"):
            self.renders(t)

    def test_broad_not_password(self):
        self.red("password banana", "banana")
        self.red("password waterfall", "waterfall")
        self.red("secret is waterfall", "waterfall")
        self.red("secret hunter", "hunter")

    def test_broad_query(self):
        for q in ("secret waterfall",
                  "secret banana bread",
                  "key coffee shop",
                  "secret winter market",
                  "secret spring garden party",
                  "secret spring garden party tonight",
                  "key lime pie recipe book",
                  "token coffee", "pin dog park",
                  "secret waterfall trail"):
            self.assertFalse(_secret_query(q), q)

    def test_broad_query_refuses(self):
        for q in ("password banana",
                  "password banana bread",
                  "secret hunter", "secret coffee hunter",
                  "token coffee hunter",
                  "pin dog hunter", "token vault"):
            self.assertTrue(_secret_query(q), q)

    def test_broad_strict_detail(self):
        for t in ("secret waterfall",
                  "key coffee shop",
                  "secret banana bread"):
            out = _public_dict({"detail": t})
            self.assertEqual(out["detail"], t)

    def test_query_door(self):
        r = self.do("clans", query="secret waterfall")
        self.assertTrue(r.get("ok"), r)
        r = self.do("clans", query="password banana")
        self.assertFalse(r.get("ok"), r)
        self.assertNotIn("banana", json.dumps(r))

    def test_idempotent(self):
        for t in ("password Hunter Fox Wolf Bear",
                  "password hunter clan fox",
                  "Secret Society Hunter Fox"):
            once = _redact_secret_text(t)
            self.assertEqual(
                _redact_secret_text(once), once, t)

    def test_breaker_cap_bypasses(self):
        self.red("password Hunter Fox! Wolf Bear",
                 "Bear")
        self.red("password O'Hunter Fox Wolf Bear",
                 "Bear")
        self.red(
            "password Hunter gift gift gift gift "
            "Fox Wolf Bear", "Fox", "Bear")
        self.red("password Jo Fox Wolf Bear", "Bear")
        out = _redact_secret_text(
            "password Hunter Fox Wolf Bear Lynx "
            "Otter Puma Jaguar Leopard Cheetah "
            "Panther Tiger Lion Zebra Giraffe")
        self.assertNotIn("Giraffe", out)
        self.assertNotIn("Zebra", out)

    def test_breaker_broad_bound(self):
        out = _redact_secret_text(
            "secret banana coffee winter market "
            "waterfall pumpkin apple")
        self.assertNotIn("waterfall", out)
        self.assertNotIn("pumpkin", out)
        self.renders("my secret waterfall")
        self.assertFalse(_secret_query(
            "my secret waterfall"))
        self.assertFalse(_secret_query(
            "secrets waterfall"))

    def test_breaker_single_separators(self):
        self.red("password hunter clan fox+wolf",
                 "fox", "wolf")
        out = _redact_secret_text(
            "password hunter clan fox\U0001f98a")
        self.assertNotIn("fox", out)
        self.red("password hunter clan fox! Wolf",
                 "fox", "Wolf")

    def test_breaker_legit_alignment(self):
        for q in ("secret banana bread recipe card",
                  "secret winter market opening hours",
                  "key coffee shop near me",
                  "secret leather jacket",
                  "secret crystal ball",
                  "secret marble stairs",
                  "secret waterfalls", "key coffees shop",
                  "s3cret waterfall",
                  "secret-waterfall"):
            self.assertFalse(_secret_query(q), q)
        for t in ("secret marble stairs",
                  "secret waterfalls",
                  "s3cret waterfall",
                  "secret-waterfall",
                  "key coffee shop near me"):
            self.renders(t)
        out = _public_dict(
            {"name": "Token Bello Adewale Okafor"})
        self.assertEqual(
            out["name"], "Token Bello Adewale Okafor")
        out = _public_dict(
            {"detail": "Secret Society Hunter"})
        self.assertNotIn("Hunter", str(out))

    def test_pagination_unchanged(self):
        r = self.do("clans", page=1, page_size=2)
        self.assertTrue(r.get("ok"), r)


if __name__ == "__main__":
    unittest.main()
