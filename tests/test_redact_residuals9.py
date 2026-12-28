"""Redaction residuals 9 (live=False).

Name particles/suffixes/initials inside the Title cap,
ies-plural singularizer, coherent-category rescue for
4-word broad sequences, widened legit vocabulary.
Pagination/query/format unchanged. Play NGN,
real_money=False.
"""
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

    def test_particles_suffix_initials(self):
        self.renders("password Hunter van Fox Wolf")
        self.renders("password Hunter de Fox Wolf")
        self.renders("Secret Society van Hunter")
        self.renders("password Hunter Fox Wolf Jr")
        self.renders("password Hunter Fox Wolf II")
        self.renders("Secret Society Hunter Jr")
        self.renders("password Hunter F Wolf")
        self.renders("password Hunter F. Wolf")
        self.renders("password Hunter Fox Wolf")
        self.renders("Secret Society Hunter")

    def test_particle_suffix_initial_bounds(self):
        self.red("password Hunter van Fox Wolf Bear",
                 "Bear")
        self.red("password Hunter Fox Jr Wolf", "Wolf")
        self.red("password Hunter F Fox Wolf", "Wolf")
        self.red("password Hunter F. Fox Wolf", "Wolf")
        self.red("Secret Society F Hunter", "Hunter")
        self.red("password Hunter, van, Fox",
                 "van", "Fox")
        self.red("password hunter van fox",
                 "hunter", "van", "fox")

    def test_coherent_category_rescue(self):
        for t in (
                "secret pottery origami calligraphy "
                "gallery",
                "secret pottery origami calligraphy "
                "class",
                "secret knitting crochet quilting "
                "workshop",
                "secret ballet opera jazz festival",
                "secret violin cello flute lesson",
                "secret sourdough baguette brioche "
                "bakery",
                "secret banana bread coffee cake",
                "secret football basketball tennis "
                "tournament"):
            self.renders(t)
            self.assertFalse(_secret_query(t), t)

    def test_coherent_bounds_still_redact(self):
        self.red("secret banana coffee winter garden",
                 "garden")
        self.red("secret banana coffee winter market",
                 "market")
        self.red("secret football basketball tennis "
                 "golf", "golf")
        self.assertTrue(_secret_query(
            "secret banana coffee winter garden"))
        self.assertTrue(_secret_query(
            "secret football basketball tennis golf"))
        self.renders("secret banana coffee winter")
        self.assertFalse(_secret_query(
            "secret banana coffee winter"))

    def test_ies_plural_event_broad(self):
        for tail in ("clan championships",
                     "clan galleries", "clan bakeries",
                     "clan championship", "clan gallery",
                     "clan bakery", "clan pottery "
                     "galleries"):
            out = _redact_secret_text(
                "password hunter123 " + tail)
            self.assertIn(tail, out, tail)
            self.assertNotIn("hunter123", out)
        self.renders(
            "secret strawberries blueberries "
            "raspberries")
        self.assertFalse(_secret_query(
            "secret strawberries blueberries "
            "raspberries"))

    def test_vocab_sports_food_places(self):
        for q in ("key football stadium",
                  "secret tennis tournament",
                  "key golf course",
                  "key strawberry jam",
                  "secret raspberry jam recipe",
                  "secret origami workshop schedule",
                  "key coffee shop near me"):
            self.renders(q)
            self.assertFalse(_secret_query(q), q)
        self.red("password pottery", "pottery")
        self.assertTrue(_secret_query(
            "password pottery"))
        self.red("password football", "football")

    def test_hard_stop_event_fragment(self):
        out = _redact_secret_text(
            "password hunter123 clan gallery banana")
        self.assertNotIn("banana", out)
        self.assertIn("gallery", out)
        out = _redact_secret_text(
            "password hunter123 clan banana "
            "championship")
        self.assertNotIn("banana", out)
        self.assertNotIn("championship", out)

    def test_breaker_padding_and_names(self):
        self.red("password F Hunter Wolf",
                 "Hunter", "Wolf")
        self.red("password van Hunter Wolf",
                 "Hunter", "Wolf")
        self.red("password Hunter f Wolf", "Wolf")
        self.red("password Hunter F van Wolf", "Wolf")
        self.red("password Hunter van Fox van Wolf",
                 "Wolf")
        self.red("secret banana van Wolf", "Wolf")
        self.red("password Hunter Fox Jr Sr", "Sr")
        self.red("secret banana Jr coffee winter",
                 "Jr", "coffee", "winter")
        self.red("secret pottery F origami "
                 "calligraphy gallery", "gallery")
        self.red("secret art art art gallery",
                 "gallery")
        self.assertTrue(_secret_query(
            "secret cake cake cake bakery"))
        for t in ("password Hunter van der Wolf",
                  "password Jean de La Fontaine",
                  "password Hunter Van Der Wolf",
                  "password Hunter van F Wolf",
                  "password Hunter FG Wolf",
                  "password Hunter Fox, Jr",
                  "secret cafes near me",
                  "secret parties near me",
                  "secret classes near me",
                  "secret cookies near me",
                  "secret society pottery origami "
                  "gallery",
                  "secret football stadium near me",
                  "secret bus stop", "secret ice cream",
                  "secret hot chocolate",
                  "secret new york"):
            self.renders(t)
        for q in ("secret cafes near me",
                  "secret parties near me",
                  "secret society pottery origami "
                  "gallery",
                  "secret football stadium near me",
                  "secret bus stop", "secret ice cream",
                  "secret new york",
                  "secret pottery origami and "
                  "calligraphy gallery"):
            self.assertFalse(_secret_query(q), q)
        out = _redact_secret_text(
            "password hunter2 clan stadium")
        self.assertIn("stadium", out)

    def test_public_dict_and_query_door(self):
        out = _public_dict(
            {"detail": "secret pottery origami "
                       "calligraphy gallery",
             "name": "Token Bello Adewale Okafor"})
        self.assertEqual(
            out["name"], "Token Bello Adewale Okafor")
        self.assertIn("gallery", out["detail"])
        r = self.do(
            "browse", query="secret pottery origami "
                            "calligraphy gallery")
        self.assertNotIn("error", str(r).lower()
                         .replace("no error", ""))
        r = self.do(
            "browse", query="secret banana coffee "
                            "winter garden")
        self.assertNotIn("banana", str(r))


if __name__ == "__main__":
    unittest.main()
