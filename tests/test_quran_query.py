"""Wave-93 quran parity: quran_query paging/status/honest errors.
Fixture fetch only — no network."""
import unittest

from nomorals.tools.quran import format_quran_query, quran_query


def _ayah(surah, ayah, name="Al-Baqara"):
    return {"number": ayah, "text": f"text {surah}:{ayah}",
            "numberInSurah": ayah,
            "surah": {"number": surah, "englishName": name}}

def _fetch(url):
    if "/search/" in url:
        matches = [_ayah(2, i) for i in range(1, 13)]
        return {"data": {"count": 12, "matches": matches}}
    if "/surah/112/" in url:
        return {"data": {"number": 112, "englishName": "Al-Ikhlas",
                         "ayahs": [_ayah(112, i, "Al-Ikhlas")
                                   for i in range(1, 5)]}}
    ref = url.split("/ayah/")[1].split("/")[0]
    surah, ayah = (int(p) for p in ref.split(":"))
    return {"data": _ayah(surah, ayah)}

class QuranQueryTests(unittest.TestCase):
    def test_search_paging_never_repeats(self):
        pages = [quran_query("search", query="patience", limit=5,
                             offset=o, fetch_fn=_fetch)
                 for o in (0, 5, 10)]
        refs = [m["reference"] for p in pages for m in p["matches"]]
        self.assertEqual(refs, [f"2:{i}" for i in range(1, 13)])
        self.assertEqual((pages[0]["count"], pages[0]["total"],
                          pages[0]["has_more"]), (5, 12, True))
        self.assertFalse(pages[2]["has_more"])
        self.assertIn("higher offset", format_quran_query(pages[0]))
    def test_surah_paging_past_opening(self):
        out = quran_query("surah", ref="Al-Ikhlas", limit=2, offset=2,
                          fetch_fn=_fetch)
        self.assertTrue(out["ok"])
        self.assertEqual([a["ayah"] for a in out["ayahs"]], [3, 4])
        self.assertEqual((out["total"], out["has_more"]), (4, False))
    def test_ayah_action_and_provenance(self):
        out = quran_query("ayah", ref="2:255", fetch_fn=_fetch)
        self.assertTrue(out["ok"]); self.assertEqual(out["edition"], "en.asad")
        self.assertIn("alquran.cloud", out["source"])
        self.assertIn("2:255", out["text"])
    def test_status_no_fetch(self):
        def boom(url): raise AssertionError("no fetch")
        out = quran_query("status", fetch_fn=boom)
        self.assertTrue(out["ok"])
        self.assertEqual((out["surahs"], out["ayahs"]), (114, 6236))
        self.assertIn("asad", out["editions"])
    def test_empty_search_honest(self):
        out = quran_query("search", query="zzz",
                          fetch_fn=lambda u: {"data": {"count": 0,
                                                       "matches": []}})
        self.assertTrue(out["ok"]); self.assertEqual(out["matches"], [])
        self.assertEqual(out["total"], 0)
    def test_bad_input_before_fetch(self):
        def boom(url): raise AssertionError("no fetch")
        for kwargs in ({"action": "bogus"}, {"action": "ayah", "ref": "115:1"},
                       {"action": "ayah", "ref": "2:1-21"},
                       {"action": "surah", "ref": "Nope"},
                       {"action": "search"},
                       {"action": "search", "query": "x", "limit": True},
                       {"action": "search", "query": "x", "offset": -1},
                       {"action": "ayah", "ref": "2:255",
                        "edition": "nope"}):
            out = quran_query(fetch_fn=boom, **kwargs)
            self.assertEqual(out["error_kind"], "bad_input", kwargs)
    def test_upstream_mismatch_named(self):
        wrong = lambda u: {"data": _ayah(2, 254)}
        out = quran_query("ayah", ref="2:255", fetch_fn=wrong)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "upstream")
        self.assertIn("refusing to misattribute", out["error"])
if __name__ == "__main__": unittest.main()
