"""Redaction residuals 8 (live=False).

List/chain cues inside the Title cap, broad-sequence
bound, hard-stop broad-noun final/pair, widened legit
vocabulary + query alignment. Play NGN,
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

    def test_list_cues_title(self):
        self.red("password Hunter, Fox, Wolf",
                 "Fox", "Wolf")
        self.red("password Hunter; Fox; Wolf",
                 "Fox", "Wolf")
        self.red("password Hunter|Fox|Wolf",
                 "Fox", "Wolf")
        self.red("Secret Society, Hunter", "Hunter")
        self.renders("password Hunter Fox Wolf")
        self.renders("Secret Society Hunter")

    def test_list_cue_legit_verb(self):
        out = _redact_secret_text(
            "Secret Society, Hunter attended")
        self.assertIn("Hunter attended", out)
        out = _redact_secret_text(
            "password Hunter, Fox attended")
        self.assertIn("Fox attended", out)

    def test_chain_cues(self):
        self.red("password Hunter-Fox-Wolf", "Wolf")
        self.renders("password Hunter-Fox")
        self.renders("password Mary-Jane")
        self.red("password Hunter\nFox Wolf",
                 "Fox", "Wolf")
        self.red("password Hunter\tFox\tWolf",
                 "Fox", "Wolf")
        self.red("[password] Hunter Fox Wolf",
                 "Hunter", "Fox", "Wolf")
        self.red("[secret] Society Hunter", "Hunter")
        self.renders("Secret Society Annual Gala")

    def test_broad_sequence_bound(self):
        self.red("secret banana coffee winter market",
                 "market")
        self.red("secret banana bread coffee winter",
                 "winter")
        self.renders("secret banana coffee winter")
        self.renders("secret spring garden party")
        self.renders("secret winter market opening hours")
        self.renders("secret banana bread recipe card")

    def test_broad_sequence_query(self):
        self.assertTrue(_secret_query(
            "secret banana coffee winter market"))
        self.assertTrue(_secret_query(
            "token banana coffee winter pumpkin"))
        for q in ("secret banana coffee winter",
                  "secret spring garden party tonight",
                  "secret winter market opening hours",
                  "secret banana bread recipe card",
                  "key lime pie recipe book"):
            self.assertFalse(_secret_query(q), q)

    def test_broad_list_cues(self):
        self.red("secret banana, coffee, winter",
                 "coffee", "winter")
        self.red("secret banana; coffee", "coffee")
        self.renders("secret banana bread")

    def test_hard_stop_broad_final(self):
        for tail in ("clan banana", "clan waterfall",
                     "clan coffee", "clan pumpkin"):
            out = self.red(
                f"password hunter {tail}", "hunter")
            self.assertNotIn(tail.split()[1], out, tail)
        for tail in ("clan championship",
                     "clan gallery", "clan workshop",
                     "clan won yesterday",
                     "clan practice tonight"):
            out = self.red(
                f"password hunter {tail}", "hunter")
            self.assertIn(tail, out)

    def test_hard_stop_broad_pair(self):
        out = self.red(
            "password hunter clan banana bread",
            "hunter", "banana", "bread")
        out = self.red(
            "password hunter clan waterfall trail",
            "hunter", "waterfall", "trail")
        out = _redact_secret_text(
            "password hunter clan banana bread recipe")
        self.assertIn("banana bread recipe", out)
        out = _redact_secret_text(
            "password hunter clan banana today")
        self.assertIn("banana today", out)

    def test_legit_vocab_widened(self):
        for t in ("secret pottery class",
                  "key origami workshop",
                  "pin calligraphy class",
                  "token violin lesson",
                  "secret lighthouse keeper",
                  "key locksmith shop",
                  "secret quokka",
                  "secret sourdough bakery",
                  "key birdwatching club"):
            self.renders(t)
            self.assertFalse(_secret_query(t), t)

    def test_legit_vocab_not_password(self):
        self.red("password pottery", "pottery")
        self.red("password quokka", "quokka")
        self.assertTrue(_secret_query(
            "password pottery class"))
        self.red("secret hunter", "hunter")
        self.assertTrue(_secret_query("secret hunter"))

    def test_strict_name_alignment(self):
        out = _public_dict(
            {"detail": "secret banana coffee winter "
                       "market"})
        self.assertNotIn("market", str(out))
        out = _public_dict(
            {"name": "Token Bello Adewale Okafor"})
        self.assertEqual(
            out["name"], "Token Bello Adewale Okafor")
        out = _public_dict(
            {"detail": "secret pottery class"})
        self.assertEqual(
            out["detail"], "secret pottery class")

    def test_query_door(self):
        r = self.do("clans", query="secret pottery class")
        self.assertTrue(r.get("ok"), r)
        r = self.do(
            "clans",
            query="secret banana coffee winter market")
        self.assertFalse(r.get("ok"), r)
        self.assertNotIn("market", json.dumps(r))

    def test_idempotent(self):
        for t in ("password Hunter, Fox, Wolf",
                  "secret banana coffee winter market",
                  "password hunter clan banana"):
            once = _redact_secret_text(t)
            self.assertEqual(
                _redact_secret_text(once), once, t)

    def test_breaker_list_twins(self):
        self.red("password Hunter , Fox , Wolf",
                 "Fox", "Wolf")
        self.red("password Hunter,Fox,Wolf",
                 "Fox", "Wolf")
        self.red("secret banana,coffee,winter",
                 "coffee", "winter")
        self.red("password Hunter-Fox-Wolf-Bear",
                 "Wolf", "Bear")

    def test_breaker_broad_twins(self):
        self.red("secret bananas coffees winters markets",
                 "markets")
        self.assertTrue(_secret_query(
            "secret bananas coffees winters markets"))
        self.red("s3cret banana coffee winter market",
                 "market")
        self.assertTrue(_secret_query(
            "s3cret banana coffee winter market"))
        self.renders("secret-waterfall")
        self.assertFalse(_secret_query(
            "secret-waterfall"))

    def test_breaker_incorporated(self):
        # tail-rescue / segment / separator twins
        self.red("secret banana coffee winter garden",
                 "garden")
        self.assertTrue(_secret_query(
            "secret banana coffee winter garden"))
        self.red("secret banana coffee and garden",
                 "garden")
        self.assertTrue(_secret_query(
            "secret banana coffee and garden"))
        self.renders("secret banana bread and coffee")
        self.assertFalse(_secret_query(
            "secret banana bread and coffee"))
        self.red(
            "password hunter clan banana bread coffee",
            "banana", "bread", "coffee")
        self.red("[[password]] Hunter Fox Wolf",
                 "Hunter", "Fox", "Wolf")
        self.red('"password" Hunter Fox Wolf',
                 "Hunter", "Fox", "Wolf")
        self.red("password\nHunter Fox Wolf",
                 "Hunter", "Fox", "Wolf")
        self.red("password Hunter & Fox & Wolf",
                 "Fox", "Wolf")
        self.red("password Hunter,, Fox,, Wolf",
                 "Fox", "Wolf")
        self.red("password Hunter (Fox) (Wolf)",
                 "Fox", "Wolf")
        self.red("password hunter, fox, wolf",
                 "fox", "wolf")
        self.red("secret banana, coffee market",
                 "coffee")
        out = _redact_secret_text(
            "Secret Society, Hunter and Fox attended")
        self.assertIn("Hunter and Fox attended", out)
        self.renders(
            "secret banana, coffee and winter market "
            "opening hours")
        self.renders("secret ballet class")
        self.assertFalse(_secret_query(
            "secret ballet class"))
        out = _redact_secret_text(
            "password hunter clan. Banana")
        self.assertIn("Banana", out)
        out = _public_dict(
            {"name": "password Hunter, Fox, Wolf"})
        self.assertNotIn("Fox", str(out))

    def test_pagination_unchanged(self):
        r = self.do("clans", page=1, page_size=2)
        self.assertTrue(r.get("ok"), r)


if __name__ == "__main__":
    unittest.main()
