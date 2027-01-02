"""Devon web media gallery: retained-window media panel.

Before: media lived only inside its message bubble; neither UI
could browse photos/voice/video/files in one place.

After: a Gallery panel in both UIs over the retained window —
image grid (tap opens the existing lightbox), audio/video/
document lists with jump-to-message, kind filter, honest
retained-window/expiry scope. Descriptors only; thumbnail bytes
fetch with the owner header, never a credential in a URL;
expired media answers in words. Cleared/forged/deleted entries
list nothing; duplicate ids list once; smuggled fields drop.
Identical pure logic both UIs; textContent-only.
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
class MediaGalleryLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/",
            source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const entries = [
  {id: "e-c", seq: 2, role: "you",
   attachments: [{id: "m-c", kind: "image",
     name: "cleared.png"}]},
  {id: "e-1", seq: 3, role: "you", attachments: [
     {id: "m-1", kind: "image", name: "cat.png",
      caption: "Cat", token: "smuggled", path: "/etc/x"},
     {id: "m-1", kind: "image", name: "cat.png"},
     {id: "m-2", kind: "audio", name: "v.ogg",
      voice: true}]},
  {id: "e-2", seq: 4, role: "devon",
   media: {id: "m-3", kind: "document", name: "a.pdf"}},
  {id: "e-3", seq: 5, role: "devon", deleted: true,
   attachments: [{id: "m-4", kind: "image",
     name: "gone.png"}]},
  {id: "e-x", role: "system",
   attachments: [{id: "m-x", kind: "video",
     name: "forged.mp4"}]},
  {id: "e-4", seq: 6, role: "user",
   attachments: [{id: "m-5", kind: "video",
     name: "clip.mp4", caption: "Clip"}]},
  {id: "bad id!", seq: 7, role: "devon",
   attachments: [{id: "m-6", kind: "image",
     name: "noid.png"}]},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildMediaGallery, galleryHeader," +
    " galleryItemLabel, galleryFilter};")();
  const all = fns.buildMediaGallery(entries, 2, "all");
  const images = fns.buildMediaGallery(entries, 2, "image");
  const junk = fns.buildMediaGallery(entries, 2, "bogus");
  const empty = fns.buildMediaGallery([], 0, "audio");
  return {all: all, images: images, junk: junk,
    empty: empty,
    header: fns.galleryHeader(all),
    imageHeader: fns.galleryHeader(images),
    emptyHeader: fns.galleryHeader(empty),
    labels: all.items.map(fns.galleryItemLabel)};
});
console.log(JSON.stringify(out));
"""
        names = ["timestamps", "reply-quote", "pins", "saved",
                 "remind", "reactions", "transcript-export",
                 "media-gallery"]
        blocks = [
            "\n".join(self._extract(JS, n) for n in names),
            "\n".join(self._extract(web_mod._CONSOLE_PAGE, n)
                      for n in names),
        ]
        self.assertEqual(
            self._extract(JS, "media-gallery"),
            self._extract(web_mod._CONSOLE_PAGE,
                          "media-gallery"))
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        # Cleared/forged/deleted list nothing; dup id once.
        self.assertEqual(r["all"]["total"], 5)
        self.assertEqual(r["all"]["counts"],
                         {"image": 2, "audio": 1, "video": 1,
                          "document": 1})
        ids = [i["id"] for i in r["all"]["items"]]
        self.assertEqual(ids,
                         ["m-1", "m-2", "m-3", "m-5", "m-6"])
        # Smuggled fields dropped by descriptor cleaner.
        blob = json.dumps(r)
        self.assertNotIn("smuggled", blob)
        self.assertNotIn("/etc/x", blob)
        self.assertNotIn("gone.png", blob)
        self.assertNotIn("cleared.png", blob)
        self.assertNotIn("forged.mp4", blob)
        # Voice named; entry ids carried for jump; bad entry
        # id lists media with no jump target.
        by_id = {i["id"]: i for i in r["all"]["items"]}
        self.assertTrue(by_id["m-2"]["voice"])
        self.assertEqual(by_id["m-1"]["entryId"], "e-1")
        self.assertEqual(by_id["m-6"]["entryId"], "")
        self.assertEqual(by_id["m-5"]["role"], "you")
        # Filter composes; junk filter reads as all.
        self.assertEqual(
            [i["id"] for i in r["images"]["items"]],
            ["m-1", "m-6"])
        self.assertEqual(r["images"]["total"], 5)
        self.assertEqual(r["junk"]["filter"], "all")
        self.assertEqual(len(r["junk"]["items"]), 5)
        # Honest scope words.
        self.assertIn("retained window only", r["header"])
        self.assertIn("expired in words", r["header"])
        self.assertIn("Showing 2 image", r["imageHeader"])
        self.assertIn("Nothing here yet", r["emptyHeader"])
        self.assertIn("voice · v.ogg · from You", r["labels"])
        self.assertIn("document · a.pdf · from Devon",
                      r["labels"])

    def test_wiring_both_uis(self):
        self.assertIn('id="chat-gallery-toggle"', HTML)
        self.assertIn('id="chat-gallery-bar"', HTML)
        self.assertIn('id="chat-gallery-filter"', HTML)
        self.assertIn("buildMediaGallery(chatTranscript", JS)
        self.assertIn("renderGallery();", JS)
        self.assertIn("openLightbox(it.id, b)", JS)
        self.assertIn('apiBlob("/console/media?id="', JS)
        page = web_mod._CONSOLE_PAGE
        self.assertIn('id="gallerytoggle"', page)
        self.assertIn('id="gallerybar"', page)
        self.assertIn('id="galleryfilter"', page)
        self.assertIn("buildMediaGallery(transcript", page)
        self.assertIn("renderGallery();", page)
        self.assertIn("openLightbox(it.id,b)", page)
        self.assertIn('headers["X-Console-Token"]', page)
        # No credential ever rides a media URL.
        self.assertNotIn("/console/media?id=\" + encodeURIComponent(it.id) + \"&token", JS)
        self.assertNotIn("gallerylist\").innerHTML", page)
        self.assertNotIn('chat-gallery-list").innerHTML', JS)


if __name__ == "__main__":
    unittest.main()
