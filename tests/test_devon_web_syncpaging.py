"""Devon web sync paging (audit12).

Before: the retained transcript window holds up to 500
entries, but one sync page returns at most 200 (oldest
first) and both UIs then advanced their cursor to
``latest_seq`` — a fresh device (or one more than a page
behind) permanently skipped every entry past the first
page, showing a stale conversation that never caught up.

After: a cut page carries ``has_more`` + ``next_after``
(the furthest cursor that cannot skip an unreturned entry
or update), and both UIs keep fetching pages until the
sync is whole before noting the cursor.
"""
import pathlib
import unittest

from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
WEB_PY = (ROOT / "nomorals/social/chat/web.py").read_text()


def _page_all(adapter, after=0, limit=200):
    """Client paging contract: follow next_after to whole."""
    entries, updates, pages = [], [], 0
    while True:
        page = adapter.transcript(after=after, limit=limit)
        pages += 1
        entries.extend(page["entries"])
        updates.extend(page["updates"])
        if not page.get("has_more"):
            return entries, updates, pages, page
        nxt = page.get("next_after")
        assert isinstance(nxt, int) and nxt > after, page
        after = nxt
        assert pages < 50, "paging did not converge"


class SyncPagingTests(unittest.TestCase):
    def setUp(self):
        self.adapter = WebAdapter(host="127.0.0.1", port=0)

    def test_fresh_device_gets_whole_retained_window(self):
        a = self.adapter
        for i in range(250):
            a.record_transcript("you", f"msg-{i}")
        entries, _updates, pages, last = _page_all(a)
        ids = {e["id"] for e in entries}
        self.assertEqual(len(ids), 250)
        self.assertIn("msg-249",
                      {e["text"] for e in entries})
        self.assertGreater(pages, 1)
        self.assertFalse(last["has_more"])

    def test_lagging_device_catches_up_past_one_page(self):
        a = self.adapter
        for i in range(10):
            a.record_transcript("you", f"old-{i}")
        cursor = a.transcript()["latest_seq"]
        for i in range(230):
            a.record_transcript("devon", f"new-{i}")
        entries, _u, _p, _last = _page_all(a, after=cursor)
        texts = {e["text"] for e in entries}
        self.assertEqual(len(texts), 230)
        self.assertIn("new-229", texts)

    def test_updates_past_one_page_are_not_skipped(self):
        a = self.adapter
        ids = []
        for i in range(5):
            ids.append(a.record_transcript(
                "you", f"base-{i}")["id"])
        for i in range(230):
            a.edit_transcript_entry(ids[i % 5], f"edit-{i}")
        _e, updates, _p, _last = _page_all(a)
        seqs = {u["seq"] for u in updates}
        # Every retained update seq is delivered at least once.
        retained = {u["seq"] for u in a._transcript_updates}
        self.assertTrue(retained <= seqs)

    def test_single_page_sync_unchanged(self):
        a = self.adapter
        a.record_transcript("you", "hi")
        page = a.transcript(after=0, limit=200)
        self.assertFalse(page["has_more"])
        self.assertEqual(page["next_after"],
                         page["latest_seq"])
        self.assertEqual(len(page["entries"]), 1)

    def test_both_uis_follow_pages(self):
        # Web UI and console UI both loop on has_more /
        # next_after instead of noting latest_seq after
        # one cut page.
        self.assertTrue("has_more" in JS)
        self.assertTrue("next_after" in JS)
        console = WEB_PY.split("function fetchTranscriptPages", 1)[1]
        self.assertTrue("has_more" in console[:6000])
        self.assertTrue("next_after" in console[:6000])


if __name__ == "__main__":
    unittest.main()
