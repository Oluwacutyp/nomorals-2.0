"""Devon web persisted-bounds coherence (consol24).

Before: a corrupt transcript.json with seq/epoch
Infinity crashed WebAdapter boot (int(inf)
OverflowError uncaught); 4000-digit seqs in
pins/saved/reactions/delivered/reminders and the
top seq/epoch were kept and re-emitted to every
browser; Infinity/NaN pinned/saved/visited/
picked/reacted/delivered timestamps were kept
and re-persisted as invalid JSON literals.
After: persisted seq is safe-int only (junk
records drop, junk top seq/epoch quarantines),
persisted ts is finite bounded or 0.0, valid
records pass unchanged. Landed != live.
"""
import json
import pathlib
import tempfile
import time
import unittest

from nomorals.social.chat.web import WebAdapter

BIG = "9" * 4000


def _load(raw, name="transcript.json"):
    tmp = tempfile.mkdtemp()
    pathlib.Path(tmp, name).write_text(raw)
    return WebAdapter(host="127.0.0.1", port=0,
                      token="t", transcript_dir=tmp)


class PersistedBoundsTests(unittest.TestCase):
    def test_top_seq_epoch_infinity_no_boot_crash(self):
        for raw in (
                '{"version":1,"seq":Infinity,'
                '"epoch":1,"entries":[]}',
                '{"version":1,"seq":5,'
                '"epoch":Infinity,"entries":[]}',
                '{"version":1,"seq":NaN,'
                '"epoch":1,"entries":[]}'):
            adapter = _load(raw)
            self.assertEqual(adapter._transcript_seq, 0)
            self.assertEqual(
                adapter._transcript_error,
                "corrupt_transcript")

    def test_top_seq_epoch_huge_quarantines(self):
        adapter = _load(
            '{"version":1,"seq":%s,"epoch":1,'
            '"entries":[]}' % BIG)
        self.assertEqual(adapter._transcript_seq, 0)
        ok = _load('{"version":1,"seq":5,"epoch":2,'
                   '"entries":[]}')
        self.assertEqual(ok._transcript_seq, 5)
        self.assertEqual(ok._transcript_epoch, 2)

    def test_record_seq_and_ts_bounds(self):
        adapter = _load(
            '{"version":1,"seq":5,"epoch":1,'
            '"entries":[],'
            '"pins":[{"id":"e1","seq":%s,'
            '"pinned_ts":Infinity},'
            '{"id":"e2","seq":3,"pinned_ts":Infinity}],'
            '"saved":[{"id":"e1","seq":1,'
            '"saved_ts":NaN}],'
            '"favourites":[{"hash":"#/chat/panel/home",'
            '"pinned_ts":Infinity}],'
            '"recents":[{"hash":"#/chat/panel/home",'
            '"visited_ts":1e21}],'
            '"emoji_recents":[{"emoji":"\U0001f600",'
            '"picked_ts":Infinity}],'
            '"reactions":[{"id":"e1","seq":%s,'
            '"emoji":"\U0001f44d","reacted_ts":Infinity},'
            '{"id":"e2","seq":2,'
            '"emoji":"\U0001f44d","reacted_ts":NaN}],'
            '"delivered":[{"client_id":"c1",'
            '"entry_id":"e1","seq":%s,"ts":Infinity},'
            '{"client_id":"c2","entry_id":"e1",'
            '"seq":4,"ts":Infinity}]}'
            % (BIG, BIG, BIG))
        self.assertEqual(
            [(p["id"], p["seq"], p["pinned_ts"])
             for p in adapter._pins],
            [("e2", 3, 0.0)])
        self.assertEqual(adapter._saved[0]["saved_ts"], 0.0)
        self.assertEqual(
            adapter._favourites[0]["pinned_ts"], 0.0)
        self.assertEqual(
            adapter._recents[0]["visited_ts"], 0.0)
        self.assertEqual(
            adapter._emoji_recents[0]["picked_ts"], 0.0)
        self.assertEqual(
            [(r["id"], r["seq"], r["reacted_ts"])
             for r in adapter._reactions],
            [("e2", 2, 0.0)])
        self.assertEqual(
            [(d["client_id"], d["seq"], d["ts"])
             for d in adapter._delivered],
            [("c2", 4, 0.0)])
        dumped = json.dumps(adapter.transcript())
        self.assertNotIn("Infinity", dumped)
        self.assertNotIn("NaN", dumped)

    def test_reminder_seq_bound_and_valid_kept(self):
        # remind_at inside the max-ahead window
        # (consol44 pending-tail law drops beyond it).
        adapter = _load(
            '{"version":1,"reminders":['
            '{"reminder_id":"r1","id":"e1",'
            '"remind_at":%d,"seq":%s},'
            '{"reminder_id":"r2","id":"e1",'
            '"remind_at":%d,"seq":7,'
            '"created_ts":Infinity}]}'
            % (int(time.time()) + 3600, BIG,
               int(time.time()) + 3600),
            "reminders.json")
        self.assertEqual(
            [(r["reminder_id"], r["seq"],
              r["created_ts"]) for r in adapter._reminders],
            [("r2", 7, 0.0)])


if __name__ == "__main__":
    unittest.main()
