"""Devon web lightbox origin-device naming.

Audit: every panel/overview row named its origin
device, and the gallery/images rows read "from You
(sent on My Phone)", but tapping an image opened
the full-screen lightbox with a bare caption/name
— the viewer lost who sent it and from which of
your devices, exactly where the image is largest.

After: lightbox items carry role + deviceName
composed only from the random sent_device tag via
the presence-synced label (delivered owner entries
only), and the caption/alt reads "caption · from
You (sent on My Phone)" / "· from Devon". Claimed
names never ride, junk tags/labels name none,
queued/undelivered/deleted name none, legacy
captions read as before. An open lightbox caption
refreshes when the label arrives/renames/clears.
Landed not live.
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


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class LightboxNameTests(unittest.TestCase):
    def test_pure_both_uis(self):
        for marker in ("placevisibility", "lightbox"):
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        blocks = [
            "\n".join(_extract(JS, m) for m in
                      ("placevisibility", "lightbox")),
            "\n".join(_extract(CONSOLE, m) for m in
                      ("placevisibility", "lightbox"))]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {images: lightboxImages," +
    " caption: lightboxCaption};")();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "junk-tag-99", ui: "web",
     last_seen: now - 30,
     label: "me@secretplace.example"}];
  const entries = [
    {role: "you", sent_device: "phone-tag-1",
     deviceName: "Claimed Name",
     attachments: [{id: "a", kind: "image",
       name: "cat.png", caption: "a cat"}]},
    {role: "user", sent_device: "phone-tag-1",
     media: {id: "b", kind: "image",
       name: "dog.jpg", caption: ""}},
    {role: "devon", sent_device: "phone-tag-1",
     media: {id: "c", kind: "image",
       name: "bird.png", caption: "bird"}},
    {role: "you", queued: true,
     sent_device: "phone-tag-1",
     media: {id: "d", kind: "image",
       name: "q.png", caption: "queued pic"}},
    {role: "you", undelivered: true,
     sent_device: "phone-tag-1",
     media: {id: "e", kind: "image",
       name: "u.png", caption: "failed pic"}},
    {role: "you", sent_device: "junk-tag-99",
     media: {id: "f", kind: "image",
       name: "j.png", caption: "junk pic"}},
    {role: "you",
     media: {id: "g", kind: "image",
       name: "old.png", caption: "legacy pic"}},
    {role: "you", deleted: true,
     sent_device: "phone-tag-1",
     media: {id: "gone", kind: "image",
       name: "gone.png", caption: "gone"}}];
  const images = p.images(entries, presence);
  return {images: images,
    captions: images.map(p.caption),
    junkCaption: p.caption({caption: "x",
      role: "you",
      deviceName: "<b>Desk</b>"}),
    legacyCaption: p.caption({caption: "words",
      name: "n.png"})};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        blob = json.dumps(r)
        self.assertNotIn("secretplace", blob)
        self.assertNotIn("Claimed Name", blob)
        self.assertNotIn("phone-tag-1", blob)
        self.assertNotIn("gone", blob)
        caps = r["captions"]
        self.assertEqual(
            caps[0],
            "a cat · from You (sent on My Phone)")
        self.assertEqual(
            caps[1],
            "dog.jpg · from You (sent on My Phone)")
        self.assertEqual(caps[2], "bird · from Devon")
        # Queued/undelivered never claim a sent origin.
        self.assertEqual(caps[3], "queued pic · from You")
        self.assertEqual(caps[4], "failed pic · from You")
        # Junk label / legacy name none.
        self.assertEqual(caps[5], "junk pic · from You")
        self.assertEqual(caps[6], "legacy pic · from You")
        self.assertEqual(r["junkCaption"], "x · from You")
        self.assertEqual(r["legacyCaption"], "words")

    def test_wiring_both_uis(self):
        for needle in (
                "lightboxImages(chatTranscript, "
                "presenceSynced)",
                "refreshLightboxCaption"):
            self.assertIn(needle, JS)
        for needle in (
                "lightboxImages(transcript,presenceSynced)",
                "refreshLightboxCaption"):
            self.assertIn(needle, CONSOLE)


if __name__ == "__main__":
    unittest.main()
