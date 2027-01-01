"""Devon web attachments overview.

Before: attachment counts lived split across the
gallery header, stats, and four kind panels; queued
and undelivered attachments were counted in by the
gallery/stats and left out by the kind panels with
nowhere naming the split; no cross-kind search, no
per-sender or per-message counts, no latest-per-kind
jump.

After: both UIs gain an Attachments (n) overview over
the retained window counting delivered attachments
by kind (voice named), sender, and carrying messages
(multi-attachment named), queued/undelivered counted
separately in words and never merged into the total,
latest-of-each-kind jump, and cross-kind search with
kind/sender filters and Jump to message. Playback
and download stay in the kind panels. Deleted/
forged/at-under-floor count nowhere; descriptors
only, smuggled bytes never list. Identical pure
logic both UIs; textContent-only; no server change.
"""
import json
import pathlib
import re
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class AttachmentsOverviewLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "transcript-export") + "\n" +
            _extract(JS, "attachments-overview"),
            _extract(web_mod._CONSOLE_PAGE,
                     "transcript-export") + "\n" +
            _extract(web_mod._CONSOLE_PAGE,
                     "attachments-overview")]
        self.assertEqual(
            _extract(JS, "attachments-overview"),
            _extract(web_mod._CONSOLE_PAGE,
                     "attachments-overview"))
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {role: "devon", id: "e1", seq: 5, ts: 1700000000,
   text: "quarterly brief",
   attachments: [
     {id: "i1", kind: "image", name: "cat.png",
      caption: "Cat", mime: "image/png",
      token: "SECRETTOKEN", data_b64: "SECRETBYTES"},
     {id: "d1", kind: "document",
      name: "report.pdf", mime: "application/pdf"}]},
  {role: "user", id: "e2", seq: 6, ts: 1700000060,
   media: {id: "a1", kind: "audio", voice: true,
     name: "note.ogg", mime: "audio/ogg"}},
  {role: "devon", id: "e3", seq: 7,
   attachments: [
     {id: "v1", kind: "video", name: "clip.mp4",
      caption: "zebra clip"},
     {id: "i1", kind: "image", name: "dupe.png"},
     {id: "a2", kind: "audio", name: "song.mp3"}]},
  {role: "user", id: "e4", seq: 8, queued: true,
   attachments: [{id: "q1", kind: "image",
     name: "queued.png"}]},
  {role: "user", id: "e5", seq: 9,
   undelivered: true,
   attachments: [{id: "u1", kind: "document",
     name: "failed.pdf"},
    {id: "q1", kind: "image",
     name: "queued-again.png"}]},
  {role: "devon", id: "e6", seq: 10, deleted: true,
   text: "SECRETDELETEDWORDS",
   attachments: [{id: "x1", kind: "image",
     name: "gone.png"}]},
  {role: "stranger", id: "e7", seq: 11,
   attachments: [{id: "x2", kind: "video",
     name: "forged.mp4"}]},
  {role: "devon", id: "e8", seq: 3,
   attachments: [{id: "x3", kind: "image",
     name: "cleared.png"}]},
  {role: "you", id: "e9", seq: 12,
   attachments: [{id: "bad id!", kind: "image",
     name: "bad.png"},
    {id: "i2", kind: "image", name: "dog.png",
     caption: "zebra dog"}]}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildAttachmentsOverview," +
    " attachmentsOverviewLines," +
    " attachmentOverviewLabel};");
  const api = f();
  const all = api.buildAttachmentsOverview(
    entries, 3, "", "all", "all");
  const voice = api.buildAttachmentsOverview(
    entries, 3, "", "voice", "all");
  const images = api.buildAttachmentsOverview(
    entries, 3, "", "image", "all");
  const mine = api.buildAttachmentsOverview(
    entries, 3, "", "all", "you");
  const zebra = api.buildAttachmentsOverview(
    entries, 3, "ZEBRA", "all", "all");
  const none = api.buildAttachmentsOverview(
    entries, 3, "giraffe", "all", "all");
  const junk = api.buildAttachmentsOverview(
    entries, 3, "", "junk-kind", "junk-sender");
  const empty = api.buildAttachmentsOverview(
    [], 0, "", "all", "all");
  return {all, voice, images, mine, zebra, none,
    junk, empty,
    lines: api.attachmentsOverviewLines(all),
    noneLines: api.attachmentsOverviewLines(none),
    emptyLines: api.attachmentsOverviewLines(empty),
    labels: all.items.map(
      api.attachmentOverviewLabel)};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        a = r["all"]
        # Delivered only in total: i1,d1,a1,v1,a2,i2.
        # Duplicate, queued, undelivered, deleted,
        # forged, at-floor and bad-id never merge in.
        self.assertEqual(a["total"], 6)
        self.assertEqual(a["counts"], {
            "image": 2, "audio": 2, "video": 1,
            "document": 1})
        self.assertEqual(a["voice"], 1)
        self.assertEqual(a["mine"], 2)
        self.assertEqual(a["devon"], 4)
        self.assertEqual(a["messages"], 4)
        self.assertEqual(a["multiMessages"], 2)
        # Pending named separately, deduped by id:
        # q1 queued once, u1 undelivered once.
        self.assertEqual(a["queued"], 1)
        self.assertEqual(a["undelivered"], 1)
        self.assertEqual(
            [i["mediaId"] for i in a["items"]],
            ["i1", "d1", "a1", "v1", "a2", "i2"])
        self.assertEqual(
            a["latest"]["image"]["mediaId"], "i2")
        self.assertEqual(
            a["latest"]["audio"]["mediaId"], "a2")
        self.assertEqual(
            a["latest"]["video"]["mediaId"], "v1")
        self.assertEqual(
            a["latest"]["document"]["mediaId"], "d1")
        blob = json.dumps(a)
        self.assertNotIn("SECRETTOKEN", blob)
        self.assertNotIn("SECRETBYTES", blob)
        self.assertNotIn("SECRETDELETEDWORDS", blob)
        self.assertNotIn("data_b64", blob)
        self.assertEqual(
            [i["mediaId"] for i in r["voice"]["items"]],
            ["a1"])
        self.assertEqual(
            [i["mediaId"] for i in r["images"]["items"]],
            ["i1", "i2"])
        self.assertEqual(
            [i["mediaId"] for i in r["mine"]["items"]],
            ["a1", "i2"])
        # Cross-kind search: video caption + image
        # caption both match.
        self.assertEqual(
            [i["mediaId"] for i in r["zebra"]["items"]],
            ["v1", "i2"])
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["junk"]["kind"], "all")
        self.assertEqual(r["junk"]["sender"], "all")
        self.assertEqual(len(r["junk"]["items"]), 6)
        lines = "\n".join(r["lines"])
        self.assertIn("6 delivered", lines)
        self.assertIn("incl. 1 voice", lines)
        self.assertIn("From you: 2", lines)
        self.assertIn("From Devon: 4", lines)
        self.assertIn("more than one", lines)
        self.assertIn("Not delivered yet", lines)
        self.assertIn("1 queued, 1 undelivered", lines)
        self.assertIn("retained window", lines)
        self.assertIn("Video panels", lines)
        self.assertIn("expired", lines)
        self.assertIn(
            "No attachment matches",
            "\n".join(r["noneLines"]))
        self.assertIn("none in this window",
                      "\n".join(r["emptyLines"]))
        self.assertIn("image · from Devon",
                      r["labels"][0])
        self.assertIn("voice · from you",
                      r["labels"][2])
        self.assertIn("send time not recorded",
                      r["labels"][3])


class AttachmentsOverviewWiringTests(
        unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in (
                'id="chat-attachments-toggle"',
                'id="chat-attachments-bar"',
                'id="chat-attachments-search"',
                'id="chat-attachments-kind"',
                'id="chat-attachments-sender"',
                'id="chat-attachments-latest"',
                'id="chat-attachments-list"',
                'id="chat-attachments-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderAttachmentsOverview",
                       "buildAttachmentsOverview("
                       "chatTranscript,",
                       "attachmentsOverviewLines(ov)",
                       "attachmentOverviewLabel(row)",
                       "jumpToAttachmentRow(r)",
                       '"Jump to latest "',
                       '"Jump to message"',
                       "d.id === row.mediaId",
                       "d.kind === row.kind"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="attachmentstoggle"',
                       'id="attachmentsbar"',
                       'id="attachmentssearch"',
                       'id="attachmentskind"',
                       'id="attachmentssender"',
                       'id="attachmentslatest"',
                       'id="attachmentslist"',
                       'id="attachmentsclose"',
                       "renderAttachmentsOverview",
                       "buildAttachmentsOverview("
                       "transcript,",
                       "attachmentsOverviewLines(ov)",
                       "attachmentOverviewLabel(row)",
                       "jumpToAttachmentRow(r)",
                       '"Jump to latest "',
                       '"Jump to message"',
                       "d.id===row.mediaId",
                       "d.kind===row.kind"):
            self.assertIn(needle, page)
        self.assertNotIn(
            'attachmentslist").innerHTML', page)
        self.assertNotIn(
            'chat-attachments-list").innerHTML', JS)
