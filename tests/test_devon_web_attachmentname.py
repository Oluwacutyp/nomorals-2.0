"""Devon web attachment origin-device naming.

Before: sent/edited/deleted/saved/pinned/scheduled/
reaction/draft/quoted/thread rows named their origin
device, but attachment rows were anonymous - the
Voice, Documents, Images and Video panels, the
Attachments overview, the media gallery and Content
media rows never composed the entry's sending tag,
and their searches could not find an attachment by
device name. After: both UIs compose the
owner-chosen label already synced with presence for
owner entries only; claimed names never ride (only
the random tag already on the entry is read), junk
tags/labels name none, Devon/deleted/queued/
undelivered rows name none, legacy rows read as
before. Landed not live.
"""
import json
import pathlib
import re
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


class AttachmentNameTests(unittest.TestCase):
    def test_pure_panels_both_uis(self):
        markers = ("voice-panel", "documents-panel",
                   "images-panel", "video-panel",
                   "attachments-overview",
                   "media-gallery", "content-overview")
        for marker in markers:
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        names = ("timestamps", "reply-quote", "pins",
                 "saved", "remind", "reactions",
                 "placevisibility",
                 "transcript-export") + markers[:5] + (
                 "media-gallery", "rich-render",
                 "links-panel", "code-render",
                 "code-panel", "content-overview")
        blocks = [
            "\n".join(_extract(JS, m) for m in names),
            "\n".join(_extract(CONSOLE, m)
                      for m in names)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {v: buildVoicePanel," +
    " vl: voiceItemLabel, d: buildDocumentsPanel," +
    " dl: documentItemLabel, i: buildImagesPanel," +
    " il: imageItemLabel, vid: buildVideoPanel," +
    " vidl: videoItemLabel," +
    " a: buildAttachmentsOverview," +
    " al: attachmentOverviewLabel," +
    " g: buildMediaGallery, gl: galleryItemLabel," +
    " c: buildContentOverview};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const att = function (id, kind, name) {
    return {id: id, kind: kind, name: name,
      caption: "cap", mime: "audio/ogg",
      voice: kind === "audio"};
  };
  const all4 = function (p) {
    return [att(p + "1", "audio", "v.ogg"),
      att(p + "2", "document", "f.pdf"),
      att(p + "3", "image", "p.png"),
      att(p + "4", "video", "v.mp4")];
  };
  const entries = [
    {id: "e1", role: "you", text: "hi", ts: now,
     seq: 1, sent_device: "phone-tag-1",
     name: "Claimed Name", attachments: all4("m")},
    {id: "e2", role: "devon", text: "yo", ts: now,
     seq: 2, sent_device: "phone-tag-1",
     attachments: all4("n")},
    {id: "e3", role: "you", text: "legacy",
     ts: now, seq: 3, attachments: all4("o")},
    {id: "e4", role: "you", text: "junk", ts: now,
     seq: 4,
     sent_device: "me@secretplace.example",
     attachments: all4("q")},
    {id: "e5", role: "you", text: "junklabel",
     ts: now, seq: 5,
     sent_device: "tablet-tag-3",
     attachments: all4("r")},
    {id: "e6", role: "you", text: "gone", ts: now,
     seq: 6, deleted: true,
     sent_device: "phone-tag-1",
     attachments: all4("s")},
    {id: "e7", role: "you", text: "queued",
     ts: now, seq: 7, queued: true,
     sent_device: "phone-tag-1",
     attachments: all4("t")}];
  const first = function (panel) {
    return panel.items[0];
  };
  return {
    voice: p.vl(first(p.v(entries, 0, "", "all",
      presence))),
    voiceSearch: p.v(entries, 0, "my phone",
      "all", presence).items.length,
    doc: p.dl(first(p.d(entries, 0, "", "all",
      presence))),
    docSearch: p.d(entries, 0, "my phone",
      "all", presence).items.length,
    img: p.il(first(p.i(entries, 0, "", "all",
      presence))),
    imgSearch: p.i(entries, 0, "my phone",
      "all", presence).items.length,
    vid: p.vidl(first(p.vid(entries, 0, "", "all",
      presence))),
    vidSearch: p.vid(entries, 0, "my phone",
      "all", presence).items.length,
    att: p.al(first(p.a(entries, 0, "", "all",
      "all", presence))),
    attSearch: p.a(entries, 0, "my phone",
      "all", "all", presence).items.length,
    attLatest: p.a(entries, 0, "", "all", "all",
      presence).latest.image.deviceName,
    gallery: p.gl(first(p.g(entries, 0, "all",
      presence))),
    galleryDevon: p.gl(p.g(entries, 0, "all",
      presence).items.filter(function (i) {
        return i.role === "devon";
      })[0]),
    contentSearch: p.c(entries, 0, "my phone",
      "media", "UTC", presence).items.length,
    content: p.c(entries, 0, "", "media", "UTC",
      presence).items.map(function (r) {
        return r.preview;
      }),
    legacy: p.vl(p.v(entries, 0, "legacy", "all",
      presence).items[0]),
    junk: p.vl(p.v(entries, 0, "junk", "all",
      presence).items.filter(function (r) {
        return r.preview === "junk";
      })[0]),
    junkLabel: p.vl(p.v(entries, 0, "junklabel",
      "all", presence).items[0]),
    totals: [
      p.v(entries, 0, "", "all", presence).total,
      p.a(entries, 0, "", "all", "all",
        presence).total,
      p.g(entries, 0, "all", presence).total]
  };
});
process.stdout.write(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        web, console = json.loads(result.stdout)
        self.assertEqual(web, console)
        self.assertNotIn("secretplace", json.dumps(web))
        self.assertNotIn("Claimed", json.dumps(web))
        for key in ("voice", "doc", "img", "vid",
                    "att"):
            self.assertIn("from you (sent on My Phone)",
                          web[key], key)
        self.assertIn("from You (sent on My Phone)",
                      web["gallery"])
        self.assertNotIn("sent on", web["galleryDevon"])
        for key in ("voiceSearch", "docSearch",
                    "imgSearch", "vidSearch"):
            self.assertEqual(web[key], 1, key)
        for key in ("attSearch", "contentSearch"):
            self.assertEqual(web[key], 4, key)
        # latest image is the junk-labelled row: unnamed
        self.assertEqual(web["attLatest"], "")
        self.assertTrue(all(
            "sent on My Phone" in preview
            for preview in web["content"][:4]))
        self.assertNotIn("sent on", web["legacy"])
        self.assertNotIn("sent on", web["junk"])
        self.assertNotIn("sent on", web["junkLabel"])
        # deleted + queued never list in panels/gallery;
        # attachments overview counts queued separately
        self.assertEqual(web["totals"], [5, 20, 24])

    def test_wiring_both_uis(self):
        self.assertIn(
            "buildMediaGallery(transcript,syncFloor,"
            "galleryKind,presenceSynced)", CONSOLE)
        self.assertIn(
            'sender?sender.value:"all",presenceSynced)',
            CONSOLE)
        self.assertIn(
            'kind?kind.value:"all",tzName,'
            "presenceSynced)", CONSOLE)
        self.assertIn(
            'r.mediaId+":"+(r.deviceName||"")',
            CONSOLE)
        self.assertIn(
            "chatGalleryFilter,\n      presenceSynced)",
            JS)
        self.assertIn(
            'filter ? filter.value : "all", '
            "presenceSynced)", JS)
        self.assertIn(
            'sender ? sender.value : "all",\n'
            "      presenceSynced)", JS)
        self.assertIn(
            'kind ? kind.value : "all", chatTimezone,\n'
            "      presenceSynced)", JS)
        self.assertIn("(r.deviceName || \"\")", JS)


if __name__ == "__main__":
    unittest.main()
