"""Wave-84 radio parity: query composition over the station index.

Fixture stations only — no disk, no network. Pins the honesty
contract: health is labelled (only probed-up reads live), empty
places say so instead of inventing a station, paging reports
total/has_more, ranking is name > place > genre > language with
down streams deprioritised, and any query words pass through
unscreened.
"""

from __future__ import annotations

import unittest

from nomorals.music_sources.radio import Station
from nomorals.tools.radio import format_radio_query, radio_query


def _s(name, city, country, lat, lon, genres, votes, health="unchecked",
       language="", code=""):
    return Station(name=name, city=city, country=country, lat=lat,
                   lon=lon, stream_url=f"https://{name.split()[0].lower()}"
                   ".example/stream", genres=genres, votes=votes,
                   health=health, language=language, country_code=code)


FIXTURE = [
    _s("Lagos Beats FM", "Lagos", "Nigeria", 6.52, 3.37,
       ["afrobeats", "pop"], 900, health="up", language="english",
       code="NG"),
    _s("Lagos Talk Radio", "Lagos", "Nigeria", 6.52, 3.37,
       ["talk", "news"], 500, health="down", language="english",
       code="NG"),
    _s("Abuja Wave", "Abuja", "Nigeria", 9.06, 7.49,
       ["afrobeats"], 700, language="hausa", code="NG"),
    _s("Accra Gold FM", "Accra", "Ghana", 5.60, -0.19,
       ["highlife", "afrobeats"], 800, health="up",
       language="english", code="GH"),
    _s("Null Island Radio", "Nowhere", "Ocean", 0.0, 0.0,
       ["ambient"], 9999),
]


def q(action="stations", **kw):
    return radio_query(action, stations=list(FIXTURE), **kw)


class TestRadioQuery(unittest.TestCase):
    def test_place_exact_city_health_order(self):
        out = q("place", place="Lagos")
        self.assertTrue(out["ok"])
        self.assertEqual([s["name"] for s in out["stations"]],
                         ["Lagos Beats FM", "Lagos Talk Radio"])
        self.assertEqual(out["stations"][0]["health_label"], "live")
        self.assertEqual(out["stations"][1]["health_label"], "down")

    def test_place_country_and_code(self):
        self.assertEqual(q("place", place="Nigeria")["total"], 3)
        self.assertEqual(q("place", place="NG")["total"], 3)
        self.assertEqual(q("stations", place="ghana")["total"], 1)

    def test_empty_place_is_honest_ok(self):
        out = q("place", place="Atlantis")
        self.assertTrue(out["ok"])
        self.assertEqual(out["total"], 0)
        self.assertIn("don't have", out["text"])

    def test_genre_and_place_intersect(self):
        out = q("stations", place="Nigeria", genre="afrobeats")
        self.assertEqual(out["total"], 2)
        self.assertEqual(q("genre", genre="highlife")["total"], 1)

    def test_search_ranking_name_place_genre_language(self):
        out = q("search", query="lagos")
        self.assertEqual(out["stations"][0]["name"], "Lagos Beats FM")
        self.assertEqual(q("search", query="hausa")["stations"][0]
                         ["name"], "Abuja Wave")
        self.assertEqual(q("search", query="afrobeats")["total"], 3)

    def test_search_any_words_unscreened(self):
        out = q("search", query="whatever the owner asks for!!")
        self.assertTrue(out["ok"])
        self.assertEqual(out["total"], 0)

    def test_top_is_votes_first(self):
        out = q("top", limit=2)
        self.assertEqual(out["stations"][0]["name"],
                         "Null Island Radio")
        self.assertTrue(out["has_more"])
        self.assertEqual(out["total"], 5)

    def test_paging_reports_total(self):
        out = q("stations", limit=2, offset=4)
        self.assertEqual(out["count"], 1)
        self.assertFalse(out["has_more"])
        self.assertEqual(q("stations", limit=500)["limit"], 100)

    def test_near_distance_and_null_island_excluded(self):
        out = q("near", lat=6.5, lon=3.4, radius_km=50)
        self.assertEqual(out["total"], 2)
        self.assertIn("distance_km", out["stations"][0])
        wide = q("near", lat=0.0, lon=0.0, radius_km=10)
        self.assertEqual(wide["total"], 0)

    def test_genres_catalog_counts_and_live(self):
        out = q("genres")
        afro = [g for g in out["genres"]
                if g["genre"] == "afrobeats"][0]
        self.assertEqual(afro["count"], 3)
        self.assertEqual(afro["live"], 2)
        self.assertEqual(afro["top_station"], "Lagos Beats FM")

    def test_places_catalog(self):
        out = q("places")
        nigeria = out["places"][0]
        self.assertEqual(nigeria["country"], "Nigeria")
        self.assertEqual(nigeria["count"], 3)
        self.assertEqual(nigeria["cities"][0],
                         {"city": "Lagos", "count": 2, "live": 1})

    def test_station_detail_and_similar(self):
        out = q("station", query="lagos beats")
        self.assertTrue(out["ok"])
        self.assertEqual(out["station"]["name"], "Lagos Beats FM")
        names = [s["name"] for s in out["similar"]]
        self.assertIn("Lagos Talk Radio", names)
        self.assertNotIn("Lagos Beats FM", names)

    def test_station_missing_is_not_found(self):
        out = q("station", query="no such station")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_found")

    def test_status_counts(self):
        out = q("status")
        self.assertEqual(out["count"], 5)
        self.assertEqual(out["health"]["up"], 2)
        self.assertEqual(out["countries"], 3)

    def test_bad_input_shapes(self):
        for out in (q("bogus"), q("search"), q("place"),
                    q("genre"), q("near"), q("station"),
                    q("near", lat=91, lon=0), q("stations", limit=0),
                    q("stations", offset=-1),
                    q("near", lat=6.5)):
            self.assertFalse(out["ok"], out)
            self.assertEqual(out["error_kind"], "bad_input")

    def test_format_renders_stream_and_health(self):
        text = format_radio_query(q("place", place="Lagos"))
        self.assertIn("Lagos Beats FM", text)
        self.assertIn("[live]", text)
        self.assertIn("https://lagos.example/stream", text)
        self.assertIn("radio:", format_radio_query(q("bogus")))


if __name__ == "__main__":
    unittest.main()
