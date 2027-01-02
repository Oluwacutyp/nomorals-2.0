"""Devon web saved search/filter.

Before: the Saved panel listed every saved message with no
way to search it or filter by sender/media.

After: both UIs search saved text/attachment name/kind and
filter by sender (everyone/mine/Devon's) and media
(all/with/without), composing together. Scope is honest:
saved messages are synced from Devon, some may sit outside
this browser's retained window (counted, labelled, still
saved), and deleted/aged-out items have no sender/media
details so those filters hide them. Identical pure logic
both UIs; textContent-only status/labels.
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
HTML = (ROOT / "web/vercel/index.html").read_text()


@unittest.skipUnless(shutil.which("node"), "node required")
class SavedSearchLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/",
            source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const saved = [
  {id: "s-clear", seq: 2, role: "you",
   text: "cleared saved words"},
  {id: "s-1", seq: 4, role: "you",
   text: "ship the Cat plan"},
  {id: "s-2", seq: 5, role: "devon", text: "cat photo",
   attachment_name: "cat.png", attachment_kind: "image",
   attachment_count: 1},
  {id: "s-3", seq: 6, role: "devon", text: "",
   attachment_kind: "voice", attachment_count: 1},
  {id: "s-4", seq: 7, role: "you", text: "plain note",
   edited: true},
  {id: "s-gone", seq: 8, deleted: true,
   text: "gone saved words"},
  {id: "s-aged", seq: 9, unavailable: true},
  {id: "s-x", seq: 10, role: "system",
   text: "forged saved words"},
  {id: "s-smuggle", seq: 11, role: "devon",
   text: "safe words", attachment_kind: "evil",
   attachment_count: 99, token: "secret-value"},
];
const retained = ["s-1", "s-2", "s-gone"];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {filterSaved, savedSearchHeader," +
    " savedLabel, cleanSaved};")();
  const all = fns.filterSaved(saved, 3, "", "all", "all",
    retained);
  const cat = fns.filterSaved(saved, 3, "CAT", "all",
    "all", retained);
  const mine = fns.filterSaved(saved, 3, "", "you",
    "all", retained);
  const devonMedia = fns.filterSaved(saved, 3, "",
    "devon", "with", retained);
  const noMedia = fns.filterSaved(saved, 3, "", "all",
    "without", retained);
  const outside = fns.filterSaved(saved, 3, "outside",
    "all", "all", retained);
  const none = fns.filterSaved(saved, 3, "zzz", "all",
    "all", retained);
  const empty = fns.filterSaved([], 0, "", "all", "all",
    []);
  return {all: all, cat: cat, mine: mine,
    devonMedia: devonMedia, noMedia: noMedia,
    outside: outside, none: none, empty: empty,
    header: fns.savedSearchHeader(all),
    catHeader: fns.savedSearchHeader(cat),
    devonMediaHeader: fns.savedSearchHeader(devonMedia),
    noneHeader: fns.savedSearchHeader(none),
    emptyHeader: fns.savedSearchHeader(empty),
    labels: all.items.map(fns.savedLabel),
    cleaned: fns.cleanSaved(saved)};
});
console.log(JSON.stringify(out));
"""
        blocks = [self._extract(JS, "saved"),
                  self._extract(web_mod._CONSOLE_PAGE,
                                "saved")]
        self.assertEqual(blocks[0], blocks[1])
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        # Floor/forged excluded; deleted/aged-out wordless.
        self.assertEqual(r["all"]["total"], 7)
        self.assertEqual(r["all"]["retained"], 3)
        self.assertEqual(r["all"]["outside"], 4)
        self.assertEqual(r["all"]["unknown"], 2)
        blob = json.dumps({k: v for k, v in r.items()
                           if k != "cleaned"})
        for bad in ("cleared saved words",
                    "gone saved words",
                    "forged saved words", "secret-value",
                    "evil"):
            self.assertNotIn(bad, blob)
        # Search composes over text/name/kind/sender.
        self.assertEqual(
            [i["id"] for i in r["cat"]["items"]],
            ["s-2", "s-1"])  # newest first, consol66
        self.assertEqual(
            [i["id"] for i in r["mine"]["items"]],
            ["s-4", "s-1"])
        self.assertEqual(
            [i["id"] for i in r["devonMedia"]["items"]],
            ["s-3", "s-2"])
        self.assertEqual(
            [i["id"] for i in r["noMedia"]["items"]],
            ["s-smuggle", "s-4", "s-1"])
        self.assertTrue(all(
            not i["retained"]
            for i in r["outside"]["items"]))
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["none"]["total"], 7)
        # Media label + smuggled kind/count cleaned.
        self.assertTrue(any("[image: cat.png]" in label
                            for label in r["labels"]))
        self.assertTrue(any("[voice]" in label
                            for label in r["labels"]))
        smuggle = [i for i in r["cleaned"]
                   if i["id"] == "s-smuggle"][0]
        self.assertNotIn("attachment_kind", smuggle)
        self.assertNotIn("attachment_count", smuggle)
        # Honest scope words.
        self.assertIn("synced from Devon", r["header"])
        self.assertIn("3 in this browser's retained window",
                      r["header"])
        self.assertIn("4 outside it", r["header"])
        self.assertIn('Showing 2 matching "cat"',
                      r["catHeader"])
        self.assertIn("from Devon, with media",
                      r["devonMediaHeader"])
        self.assertIn("no sender or media details",
                      r["devonMediaHeader"])
        self.assertIn("No saved message matches",
                      r["noneHeader"])
        self.assertIn("Nothing saved yet",
                      r["emptyHeader"])

    def test_snapshot_media_descriptor_only(self):
        entry = {"id": "s-9", "role": "devon", "text": "hi",
                 "seq": 9,
                 "attachments": [
                     {"id": "m-1", "kind": "audio",
                      "voice": True, "name": "note.ogg",
                      "data_b64": "secret-bytes"},
                     {"id": "m-2", "kind": "image",
                      "name": "cat.png"}]}
        snap = web_mod._saved_snapshot(
            entry, {"id": "s-9", "seq": 9,
                    "saved_ts": 123.0})
        self.assertEqual(snap["attachment_kind"], "voice")
        self.assertEqual(snap["attachment_count"], 2)
        self.assertEqual(snap["attachment_name"], "note.ogg")
        self.assertNotIn("secret-bytes", json.dumps(snap))
        gone = web_mod._saved_snapshot(
            {"id": "s-9", "deleted": True,
             "attachments": entry["attachments"]},
            {"id": "s-9", "seq": 9})
        self.assertTrue(gone["deleted"])
        self.assertNotIn("attachment_kind", gone)
        self.assertNotIn("text", gone)

    def test_wiring_both_uis(self):
        for needle in ('id="chat-saved-filters"',
                       'id="chat-saved-search"',
                       'id="chat-saved-role"',
                       'id="chat-saved-media"',
                       'id="chat-saved-status"'):
            self.assertIn(needle, HTML)
        self.assertIn("filterSaved(chatSaved, chatSyncFloor",
                      JS)
        self.assertIn("savedSearchHeader(panel)", JS)
        self.assertIn("outside this browser's retained "
                      "window", JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="savedfilters"',
                       'id="savedsearch"',
                       'id="savedrole"',
                       'id="savedmedia"',
                       'id="savedstatus"'):
            self.assertIn(needle, page)
        self.assertIn("filterSaved(savedList,syncFloor",
                      page)
        self.assertIn("savedSearchHeader(panel)", page)
        self.assertIn("outside this browser's retained "
                      "window", page)
        self.assertNotIn(
            'chat-saved-status").innerHTML', JS)
        self.assertNotIn('savedstatus").innerHTML', page)


if __name__ == "__main__":
    unittest.main()
