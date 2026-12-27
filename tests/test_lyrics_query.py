"""Wave-91 lyrics parity: lyrics_query paging/status/synced/chunks.
Fixture fetch only — no network."""
import unittest

from nomorals.media.lyrics import LyricsResult, format_lyrics_query, lyrics_query


def _fetch(title, artist):
    return LyricsResult(ok=True, title=title, artist=artist,
        plain_lines=[f"line {i}" for i in range(5)],
        synced_lines=[(float(i), f"line {i}") for i in range(5)],
        source="lrclib", attempted=["lrclib"], skipped=["genius"])

class LyricsQueryTests(unittest.TestCase):
    def test_paging_never_repeats(self):
        pages=[lyrics_query("get",title="T",artist="A",limit=2,offset=o,fetch_fn=_fetch) for o in (0,2,4)]
        lines=[l for p in pages for l in p["lines"]]
        self.assertEqual(lines,[f"line {i}" for i in range(5)])
        self.assertEqual((pages[0]["count"],pages[0]["total"],pages[0]["has_more"]),(2,5,True))
        self.assertEqual(pages[0]["source"],"lrclib")
        self.assertEqual(pages[0]["skipped"],["genius"])
    def test_status_no_fetch(self):
        def boom(t,a): raise AssertionError("no fetch")
        out=lyrics_query("status",fetch_fn=boom)
        self.assertTrue(out["ok"]); self.assertIn("lrclib",out["rungs"])
    def test_synced_and_format(self):
        out=lyrics_query("synced",title="T",limit=2,fetch_fn=_fetch)
        self.assertEqual(out["lines"][1],{"start":1.0,"text":"line 1"})
        self.assertIn("[0.0s] line 0",format_lyrics_query(out))
    def test_chunks(self):
        out=lyrics_query("chunks",title="T",fetch_fn=_fetch)
        self.assertTrue(out["ok"]); self.assertIn("line 0",out["chunks"][0])
    def test_not_found_honest(self):
        out=lyrics_query("get",title="X",fetch_fn=lambda t,a: LyricsResult(ok=False,title=t,reason="no lyrics found on lrclib",attempted=["lrclib"]))
        self.assertFalse(out["ok"]); self.assertEqual(out["error_kind"],"not_found")
    def test_instrumental(self):
        out=lyrics_query("get",title="X",fetch_fn=lambda t,a: LyricsResult(ok=True,title=t,instrumental=True,source="lrclib"))
        self.assertTrue(out["ok"]); self.assertIn("instrumental",out["text"])
    def test_bad_input(self):
        self.assertEqual(lyrics_query("bogus")["error_kind"],"bad_input")
        self.assertEqual(lyrics_query("get",title="T",limit=True,fetch_fn=_fetch)["error_kind"],"bad_input")
        self.assertEqual(lyrics_query("get",fetch_fn=_fetch)["error_kind"],"bad_input")
        self.assertEqual(lyrics_query("get",title="T",offset=-1,fetch_fn=_fetch)["error_kind"],"bad_input")
if __name__=="__main__": unittest.main()
