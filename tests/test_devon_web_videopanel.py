"""Devon web video panel.

Before: videos lived only as transcript players and
inside the media gallery mixed with every other kind
whose video rows only jump — no video list, no
in-panel play or download.

After: both UIs gain a Video (n) panel over the
retained window listing video attachments with
search, mine/Devon's filter, in-panel Play and
Download (bytes fetched with the owner header, saved
name sanitized, expired answers in words), play and
download state, a signature guard so a playing player
survives sync renders, and Jump to message. Queued/undelivered/deleted/forged and
at/under-floor entries never list; descriptors only,
smuggled bytes never list. Identical pure logic both
UIs; textContent-only; no server change.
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


class VideoPanelLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "transcript-export") + "\n" +
            _extract(JS, "video-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "transcript-export") + "\n" +
            _extract(web_mod._CONSOLE_PAGE,
                     "video-panel")]
        self.assertEqual(
            _extract(JS, "video-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "video-panel"))
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {role: "devon", id: "e1", seq: 5, ts: 1700000000,
   text: "quarterly brief",
   attachments: [{id: "d1", kind: "video",
     name: "report.pdf", caption: "Cat report",
     mime: "application/pdf",
     token: "SECRETTOKEN", data_b64: "SECRETBYTES"}]},
  {role: "user", id: "e2", seq: 6, ts: 1700000060,
   text: "",
   media: {id: "d2", kind: "video",
     name: "notes.txt", mime: "text/plain"}},
  {role: "devon", id: "e3", seq: 7,
   attachments: [{id: "i1", kind: "image",
     name: "dog.pdf"},
    {id: "d1", kind: "video",
     name: "dupe.pdf"}]},
  {role: "user", id: "e4", seq: 8, queued: true,
   attachments: [{id: "d3", kind: "video",
     name: "queued.pdf"}]},
  {role: "user", id: "e5", seq: 9, undelivered: true,
   attachments: [{id: "d4", kind: "video",
     name: "failed.pdf"}]},
  {role: "devon", id: "e6", seq: 10, deleted: true,
   text: "SECRETDELETEDWORDS",
   attachments: [{id: "d5", kind: "video",
     name: "gone.pdf"}]},
  {role: "stranger", id: "e7", seq: 11,
   attachments: [{id: "d6", kind: "video",
     name: "forged.pdf"}]},
  {role: "devon", id: "e8", seq: 3,
   attachments: [{id: "d7", kind: "video",
     name: "cleared.pdf"}]},
  {role: "you", id: "e9", seq: 12,
   attachments: [{id: "bad id!", kind: "video",
     name: "bad.pdf"},
    {id: "d8", kind: "video",
     name: "../evil\\path.pdf",
     caption: "zebra memo"}]}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildVideoPanel," +
    " videoPanelHeader, videoItemLabel," +
    " videoDownloadName," +
    " videoDownloadStateLabel, videoPlayStateLabel};");
  const api = f();
  const all = api.buildVideoPanel(
    entries, 3, "", "all");
  const mine = api.buildVideoPanel(
    entries, 3, "", "you");
  const devon = api.buildVideoPanel(
    entries, 3, "", "devon");
  const cat = api.buildVideoPanel(
    entries, 3, "CAT", "all");
  const zebra = api.buildVideoPanel(
    entries, 3, "zebra", "all");
  const pdf = api.buildVideoPanel(
    entries, 3, "application/pdf", "all");
  const none = api.buildVideoPanel(
    entries, 3, "giraffe", "all");
  const junk = api.buildVideoPanel(
    entries, 3, "", "junk-filter");
  const empty = api.buildVideoPanel([], 0, "", "all");
  return {all, mine, devon, cat, zebra, pdf, none,
    junk, empty,
    header: api.videoPanelHeader(all),
    noneHeader: api.videoPanelHeader(none),
    emptyHeader: api.videoPanelHeader(empty),
    labels: all.items.map(api.videoItemLabel),
    names: all.items.map(api.videoDownloadName),
    dotName: api.videoDownloadName({name: "..."}),
    emptyName: api.videoDownloadName({}),
    states: ["idle", "loading", "ready",
      "unavailable", "junk"]
      .map(api.videoDownloadStateLabel),
    playStates: ["idle", "loading", "playing",
      "paused", "ended", "unavailable", "junk"]
      .map(api.videoPlayStateLabel)};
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
        # Only real retained videos list, once per
        # media id: document, duplicate, queued,
        # undelivered, deleted, forged, at-floor and
        # bad-id never list.
        self.assertEqual(r["all"]["total"], 3)
        self.assertEqual(
            [i["mediaId"] for i in r["all"]["items"]],
            ["d1", "d2", "d8"])
        self.assertEqual(
            [i["mediaId"] for i in r["mine"]["items"]],
            ["d2", "d8"])
        self.assertEqual(
            [i["mediaId"] for i in r["devon"]["items"]],
            ["d1"])
        self.assertEqual(r["junk"]["filter"], "all")
        self.assertEqual(len(r["junk"]["items"]), 3)
        blob = json.dumps(r["all"])
        self.assertNotIn("SECRETTOKEN", blob)
        self.assertNotIn("SECRETBYTES", blob)
        self.assertNotIn("SECRETDELETEDWORDS", blob)
        self.assertNotIn("data_b64", blob)
        # Search covers caption, entry words and mime.
        self.assertEqual(
            [i["mediaId"] for i in r["cat"]["items"]],
            ["d1"])
        self.assertEqual(
            [i["mediaId"] for i in r["zebra"]["items"]],
            ["d8"])
        self.assertEqual(
            [i["mediaId"] for i in r["pdf"]["items"]],
            ["d1"])
        self.assertEqual(r["none"]["items"], [])
        self.assertIn("matches that search or filter",
                      r["noneHeader"])
        self.assertIn("retained window", r["header"])
        self.assertIn("owner header", r["header"])
        self.assertIn("expired", r["header"])
        self.assertIn("none in this window",
                      r["emptyHeader"])
        self.assertIn("video · from Devon",
                      r["labels"][0])
        self.assertIn("Cat report", r["labels"][0])
        self.assertIn("application/pdf", r["labels"][0])
        self.assertIn("video · from you",
                      r["labels"][1])
        self.assertIn("send time not recorded",
                      r["labels"][2])
        # Saved names are sanitized: no path separators
        # survive, dot-only and missing names fall back.
        self.assertEqual(r["names"][0], "report.pdf")
        self.assertEqual(r["names"][2],
                         "..-evil-path.pdf")
        self.assertEqual(r["dotName"], "file")
        self.assertEqual(r["emptyName"], "file")
        self.assertEqual(r["states"], [
            "Not downloaded yet", "Fetching video…",
            "Download started", "Video unavailable",
            "Not downloaded yet"])
        self.assertEqual(r["playStates"], [
            "Not played yet", "Loading video…",
            "Playing", "Paused",
            "Finished — play again",
            "Video unavailable", "Not played yet"])


class VideoPanelWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in ('id="chat-video-toggle"',
                       'id="chat-video-bar"',
                       'id="chat-video-search"',
                       'id="chat-video-filter"',
                       'id="chat-video-list"',
                       'id="chat-video-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderVideoPanel",
                       "buildVideoPanel(chatTranscript,",
                       "videoPanelHeader(panel)",
                       "videoItemLabel(row)",
                       "videoDownloadStateLabel(",
                       "videoDownloadName(r)",
                       "jumpToVideoRow(r)",
                       '"Jump to message"',
                       '"Download"',
                       '"Play"',
                       "videoPlayStateLabel(",
                       "chatVideoSignature",
                       "d.id === row.mediaId",
                       'apiBlob("/console/media?id="'):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="videotoggle"',
                       'id="videobar"',
                       'id="videosearch"',
                       'id="videofilter"',
                       'id="videolist"',
                       'id="videoclose"',
                       "renderVideoPanel",
                       "buildVideoPanel(transcript,",
                       "videoPanelHeader(panel)",
                       "videoItemLabel(row)",
                       "videoDownloadStateLabel(",
                       "videoDownloadName(r)",
                       "jumpToVideoRow(r)",
                       '"Jump to message"',
                       '"Download"',
                       '"Play"',
                       "videoPlayStateLabel(",
                       "videoSignature",
                       "d.id===row.mediaId",
                       '"/console/media?id="'):
            self.assertIn(needle, page)
        self.assertNotIn('videolist").innerHTML', page)
        self.assertNotIn(
            'chat-video-list").innerHTML', JS)
