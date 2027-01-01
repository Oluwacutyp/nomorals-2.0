"""Devon web corrupt-shape coherence (consol23 probe).

Before: preference cleaner crashed TypeError on unhashable
theme/text_size (list/dict from a corrupt register row);
synced outbox/undelivered/media/quote/transcript cleaners
crashed ValueError str()-converting a huge-integer field
(5000-digit JSON number exceeds int->str limit); composer
draft rev was unbounded server-side and 1e21 in both UIs,
unlike read-seq/attempts safe-int law, so json.dumps of a
persisted huge rev crashed and browsers lost precision.
After: shape junk refuses/strips, never crashes; rev is
safe-int bounded everywhere; valid values pass unchanged.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
HUGE = 10 ** 5000


class CorruptShapeServerTests(unittest.TestCase):
    def test_preference_unhashable(self):
        self.assertIsNone(web_mod._clean_preference_partial(
            {"theme": ["dark"]}))
        self.assertIsNone(web_mod._clean_preference_partial(
            {"text_size": {"x": 1}}))
        self.assertEqual(web_mod._clean_preference_partial(
            {"theme": "dark"}), {"theme": "dark"})

    def test_huge_int_fields_no_crash(self):
        item = web_mod._clean_synced_outbox_item({
            "client_id": "c1", "preview": "hi",
            "attachments": [{"name": HUGE, "mime": HUGE}]})
        self.assertEqual(item["attachments"][0]["name"], "file")
        item = web_mod._clean_synced_undelivered_item({
            "client_id": "c1", "text": "hi",
            "attachments": [{"name": HUGE, "mime": HUGE}]})
        self.assertEqual(item["attachments"][0]["name"], "file")
        self.assertIsNone(web_mod._clean_media_descriptor(
            {"id": HUGE}))
        desc = web_mod._clean_media_descriptor({
            "id": "m1", "name": HUGE, "caption": HUGE,
            "mime": HUGE, "kind": HUGE})
        self.assertEqual(desc["name"], "file")
        self.assertEqual(desc["caption"], "")
        self.assertIsNone(web_mod._clean_quote(
            {"id": HUGE, "role": "you", "text": "hi"}))
        self.assertIsNone(web_mod._clean_transcript_entry(
            {"id": "e1", "role": HUGE, "text": "hi"}))
        ok = web_mod._clean_media_descriptor({
            "id": "m1", "name": "a.png", "caption": "cap",
            "mime": "image/png", "kind": "image"})
        self.assertEqual(ok["name"], "a.png")

    def test_composer_rev_bounded(self):
        for rev in (HUGE, 10 ** 400, 9007199254740992, -1):
            out = web_mod._clean_composer_draft(
                {"rev": rev, "draft": None})
            self.assertEqual(out, {"rev": 0, "draft": None}, rev)
            json.dumps(out)
        out = web_mod._clean_composer_draft(
            {"rev": 7, "draft": None})
        self.assertEqual(out["rev"], 7)


@unittest.skipUnless(shutil.which("node"), "node required")
class CorruptShapeUiTests(unittest.TestCase):
    def _block(self, source, name):
        m = re.search(
            r"/\* " + name + r":start.*?/\* " +
            name + r":end \*/", source, re.S)
        self.assertIsNotNone(m, name)
        return m.group(0)

    def test_both_uis_draft_rev(self):
        self.assertEqual(self._block(JS, "draftsync"),
                         self._block(CONSOLE, "draftsync"))
        for source in (JS, CONSOLE):
            script = r"""
const block = JSON.parse(process.argv[1]);
const f = new Function(block +
  ";return {cleanDraftRev, cleanSyncedDraft};")();
console.log(JSON.stringify({
  huge: f.cleanDraftRev(1e21),
  over: f.cleanDraftRev(9007199254740992),
  ok: f.cleanDraftRev(7),
  syncedHuge: f.cleanSyncedDraft({rev: 1e21, draft: null}),
}));
"""
            proc = subprocess.run(
                ["node", "-e", script,
                 json.dumps(self._block(source, "draftsync"))],
                capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            r = json.loads(proc.stdout)
            self.assertIsNone(r["huge"])
            self.assertIsNone(r["over"])
            self.assertEqual(r["ok"], 7)
            self.assertIsNone(r["syncedHuge"])


if __name__ == "__main__":
    unittest.main()
