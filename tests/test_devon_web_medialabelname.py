"""Devon web inline-media origin-device naming.

Audit: panels, overviews, home, stats, search,
export/import, draft, presence, activity and the
lightbox all name a message's origin, but the
inline media itself did not: the console image
button/alt fell back to "image from Devon" even
for your own image, and inline audio, video and
document nodes carried no origin label at all
for assistive tech. Attachments after the first
also lost the entry, so their origin was gone.

After: one pure medialabel block, identical in
both UIs, composes the label from caption/name/
kind plus "from You (sent on My Phone)" /
"from You" / "from Devon", the device name
coming only from the random sent_device tag via
the presence-synced label (delivered owner
entries only). Claimed names never ride, junk
tags/labels name none, queued/undelivered claim
no sent origin, deleted/role-less read as
before. Label arrival re-renders via the
existing sentNameRender. Landed not live.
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
class MediaLabelNameTests(unittest.TestCase):
    def test_pure_both_uis(self):
        for marker in ("placevisibility", "medialabel"):
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        blocks = [
            "\n".join(_extract(JS, m) for m in
                      ("placevisibility", "medialabel")),
            "\n".join(_extract(CONSOLE, m) for m in
                      ("placevisibility", "medialabel"))]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {label: mediaNodeLabel," +
    " origin: mediaOriginLabel};")();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "junk-tag-99", ui: "web",
     last_seen: now - 30,
     label: "me@secretplace.example"}];
  const mine = {role: "you",
    sent_device: "phone-tag-1",
    deviceName: "Claimed Name"};
  return {
    image: p.label({kind: "image", name: "cat.png",
      caption: "a cat"}, mine, presence),
    bareImage: p.label({kind: "image"},
      {role: "user", sent_device: "phone-tag-1"},
      presence),
    voice: p.label({kind: "audio", voice: true,
      name: "note.ogg"}, mine, presence),
    video: p.label({kind: "video",
      name: "clip.mp4"},
      {role: "devon", sent_device: "phone-tag-1"},
      presence),
    doc: p.label({kind: "document",
      name: "plan.pdf"}, mine, presence),
    queued: p.label({kind: "image", name: "q.png"},
      {role: "you", queued: true,
       sent_device: "phone-tag-1"}, presence),
    undelivered: p.label({kind: "audio",
      name: "u.ogg"},
      {role: "you", undelivered: true,
       sent_device: "phone-tag-1"}, presence),
    junk: p.label({kind: "image", name: "j.png"},
      {role: "you", sent_device: "junk-tag-99"},
      presence),
    legacy: p.label({kind: "image", name: "old.png"},
      {role: "you"}, presence),
    deleted: p.label({kind: "image", name: "gone.png"},
      {role: "you", deleted: true,
       sent_device: "phone-tag-1"}, presence),
    roleless: p.label({kind: "image",
      name: "words.png"}, null, presence),
    origin: p.origin(mine, presence)};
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
        self.assertEqual(
            r["image"],
            "a cat · from You (sent on My Phone)")
        # Your own bare image never reads "from Devon".
        self.assertEqual(
            r["bareImage"],
            "Image · from You (sent on My Phone)")
        self.assertEqual(
            r["voice"],
            "note.ogg · from You (sent on My Phone)")
        self.assertEqual(
            r["video"], "clip.mp4 · from Devon")
        self.assertEqual(
            r["doc"],
            "plan.pdf · from You (sent on My Phone)")
        # Queued/undelivered never claim a sent origin.
        self.assertEqual(r["queued"], "q.png · from You")
        self.assertEqual(
            r["undelivered"], "u.ogg · from You")
        # Junk label / legacy name none.
        self.assertEqual(r["junk"], "j.png · from You")
        self.assertEqual(
            r["legacy"], "old.png · from You")
        self.assertEqual(r["deleted"], "gone.png")
        self.assertEqual(r["roleless"], "words.png")
        self.assertEqual(
            r["origin"], "from You (sent on My Phone)")

    def test_wiring_both_uis(self):
        # Web: every attachment keeps its origin entry,
        # and the label reaches image/audio/video/doc.
        for needle in (
                "originEntry: e",
                "mediaNodeLabel(",
                '"View image full screen: " + mediaLabel',
                'thumb.alt = mediaLabel',
                '"aria-label", mediaLabel',
                '"Download " + mediaLabel'):
            self.assertIn(needle, JS)
        # Console: same, through mediaNode/fetchMedia.
        for needle in (
                "renderMedia(m,e.role,e.undelivered,"
                "i===0?e:null,e.ts,e)",
                "mediaNodeLabel(m,entry,presenceSynced)",
                '"View image full screen: "+mediaLabel',
                "thumb.alt=mediaLabel",
                'setAttribute("aria-label",mediaLabel)',
                '"Download "+mediaLabel'):
            self.assertIn(needle, CONSOLE)
        self.assertNotIn("image from Devon", CONSOLE)


if __name__ == "__main__":
    unittest.main()
