"""Devon web pinned search/filter.

Before: the pinned bar listed every pinned message with no
way to search it or filter by sender/media, and no word on
which pins sit outside this browser's retained window.

After: both UIs search pinned text/attachment name/kind and
filter by sender (everyone/mine/Devon's) and media
(all/with/without), composing together, with jump/unpin
unchanged. Scope is honest: pinned messages are synced
from Devon, some may sit outside this browser's retained
window (counted, labelled, still pinned), and
deleted/aged-out pins have no sender/media details so
those filters hide them. Identical pure logic both UIs;
textContent-only status/labels.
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
class PinnedSearchLogicTests(unittest.TestCase):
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
const pins = [
  {id: "p-clear", seq: 2, role: "you",
   text: "cleared pinned words"},
  {id: "p-1", seq: 4, role: "you",
   text: "ship the Cat plan"},
  {id: "p-2", seq: 5, role: "devon", text: "cat photo",
   attachment_name: "cat.png", attachment_kind: "image",
   attachment_count: 1},
  {id: "p-3", seq: 6, role: "devon", text: "",
   attachment_kind: "voice", attachment_count: 1},
  {id: "p-4", seq: 7, role: "you", text: "plain note",
   edited: true},
  {id: "p-gone", seq: 8, deleted: true,
   text: "gone pinned words"},
  {id: "p-aged", seq: 9, unavailable: true},
  {id: "p-x", seq: 10, role: "system",
   text: "forged pinned words"},
  {id: "p-smuggle", seq: 11, role: "devon",
   text: "safe words", attachment_kind: "evil",
   attachment_count: 99, token: "secret-value"},
];
const retained = ["p-1", "p-2", "p-gone"];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {filterPins, pinnedSearchHeader," +
    " pinLabel, cleanPins};")();
  const all = fns.filterPins(pins, 3, "", "all", "all",
    retained);
  const cat = fns.filterPins(pins, 3, "CAT", "all",
    "all", retained);
  const mine = fns.filterPins(pins, 3, "", "you",
    "all", retained);
  const devonMedia = fns.filterPins(pins, 3, "",
    "devon", "with", retained);
  const noMedia = fns.filterPins(pins, 3, "", "all",
    "without", retained);
  const outside = fns.filterPins(pins, 3, "outside",
    "all", "all", retained);
  const none = fns.filterPins(pins, 3, "zzz", "all",
    "all", retained);
  const empty = fns.filterPins([], 0, "", "all", "all",
    []);
  return {all: all, cat: cat, mine: mine,
    devonMedia: devonMedia, noMedia: noMedia,
    outside: outside, none: none, empty: empty,
    header: fns.pinnedSearchHeader(all),
    catHeader: fns.pinnedSearchHeader(cat),
    devonMediaHeader: fns.pinnedSearchHeader(devonMedia),
    noneHeader: fns.pinnedSearchHeader(none),
    emptyHeader: fns.pinnedSearchHeader(empty),
    labels: all.items.map(fns.pinLabel),
    cleaned: fns.cleanPins(pins)};
});
console.log(JSON.stringify(out));
"""
        blocks = [self._extract(JS, "pins"),
                  self._extract(web_mod._CONSOLE_PAGE,
                                "pins")]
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
        for bad in ("cleared pinned words",
                    "gone pinned words",
                    "forged pinned words", "secret-value",
                    "evil"):
            self.assertNotIn(bad, blob)
        # Search composes over text/name/kind/sender.
        self.assertEqual(
            [i["id"] for i in r["cat"]["items"]],
            ["p-1", "p-2"])
        self.assertEqual(
            [i["id"] for i in r["mine"]["items"]],
            ["p-1", "p-4"])
        self.assertEqual(
            [i["id"] for i in r["devonMedia"]["items"]],
            ["p-2", "p-3"])
        self.assertEqual(
            [i["id"] for i in r["noMedia"]["items"]],
            ["p-1", "p-4", "p-smuggle"])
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
                   if i["id"] == "p-smuggle"][0]
        self.assertNotIn("attachment_kind", smuggle)
        self.assertNotIn("attachment_count", smuggle)
        # Honest scope words.
        self.assertIn("synced from Devon", r["header"])
        self.assertIn("3 in this browser's retained window",
                      r["header"])
        self.assertIn("4 outside it", r["header"])
        self.assertIn("still pinned", r["header"])
        self.assertIn('Showing 2 matching "cat"',
                      r["catHeader"])
        self.assertIn("from Devon, with media",
                      r["devonMediaHeader"])
        self.assertIn("no sender or media details",
                      r["devonMediaHeader"])
        self.assertIn("No pinned message matches",
                      r["noneHeader"])
        self.assertIn("Nothing pinned yet",
                      r["emptyHeader"])

    def test_snapshot_media_descriptor_only(self):
        entry = {"id": "p-9", "role": "devon", "text": "hi",
                 "seq": 9,
                 "attachments": [
                     {"id": "m-1", "kind": "audio",
                      "voice": True, "name": "note.ogg",
                      "data_b64": "secret-bytes"},
                     {"id": "m-2", "kind": "image",
                      "name": "cat.png"}]}
        snap = web_mod._pin_snapshot(
            entry, {"id": "p-9", "seq": 9})
        self.assertEqual(snap["attachment_kind"], "voice")
        self.assertEqual(snap["attachment_count"], 2)
        self.assertEqual(snap["attachment_name"], "note.ogg")
        self.assertNotIn("secret-bytes", json.dumps(snap))
        # Saved inherits the same descriptors.
        saved = web_mod._saved_snapshot(
            entry, {"id": "p-9", "seq": 9,
                    "saved_ts": 123.0})
        self.assertEqual(saved["attachment_kind"], "voice")
        self.assertEqual(saved["attachment_count"], 2)
        gone = web_mod._pin_snapshot(
            {"id": "p-9", "deleted": True,
             "attachments": entry["attachments"]},
            {"id": "p-9", "seq": 9})
        self.assertTrue(gone["deleted"])
        self.assertNotIn("attachment_kind", gone)
        self.assertNotIn("text", gone)
        aged = web_mod._pin_snapshot(
            None, {"id": "p-9", "seq": 9})
        self.assertTrue(aged["unavailable"])
        self.assertNotIn("attachment_kind", aged)

    def test_wiring_both_uis(self):
        for needle in ('id="chat-pin-filters"',
                       'id="chat-pin-search"',
                       'id="chat-pin-role"',
                       'id="chat-pin-media"',
                       'id="chat-pin-status"'):
            self.assertIn(needle, HTML)
        self.assertIn("filterPins(chatPins, chatSyncFloor",
                      JS)
        self.assertIn("pinnedSearchHeader(panel)", JS)
        self.assertIn("outside this browser's retained "
                      "window", JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="pinfilters"',
                       'id="pinsearch"',
                       'id="pinrole"',
                       'id="pinmedia"',
                       'id="pinstatus"'):
            self.assertIn(needle, page)
        self.assertIn("filterPins(pins,syncFloor", page)
        self.assertIn("pinnedSearchHeader(panel)", page)
        self.assertIn("outside this browser's retained "
                      "window", page)
        self.assertNotIn(
            'chat-pin-status").innerHTML', JS)
        self.assertNotIn('pinstatus").innerHTML', page)


if __name__ == "__main__":
    unittest.main()
