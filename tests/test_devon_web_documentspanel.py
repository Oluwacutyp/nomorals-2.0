"""Devon web documents panel.

Before: documents lived only as transcript download
links (raw file name) and inside the media gallery
mixed with every other kind whose document rows only
jump — no documents list, no in-panel download.

After: both UIs gain a Documents (n) panel over the
retained window listing document attachments with
search, mine/Devon's filter, in-panel Download (bytes
fetched with the owner header, saved name sanitized,
expired answers in words), download state, and Jump
to message. Queued/undelivered/deleted/forged and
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


class DocumentsPanelLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "transcript-export") + "\n" +
            _extract(JS, "documents-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "transcript-export") + "\n" +
            _extract(web_mod._CONSOLE_PAGE,
                     "documents-panel")]
        self.assertEqual(
            _extract(JS, "documents-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "documents-panel"))
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {role: "devon", id: "e1", seq: 5, ts: 1700000000,
   text: "quarterly brief",
   attachments: [{id: "d1", kind: "document",
     name: "report.pdf", caption: "Cat report",
     mime: "application/pdf",
     token: "SECRETTOKEN", data_b64: "SECRETBYTES"}]},
  {role: "user", id: "e2", seq: 6, ts: 1700000060,
   text: "",
   media: {id: "d2", kind: "document",
     name: "notes.txt", mime: "text/plain"}},
  {role: "devon", id: "e3", seq: 7,
   attachments: [{id: "i1", kind: "image",
     name: "dog.png"},
    {id: "d1", kind: "document",
     name: "dupe.pdf"}]},
  {role: "user", id: "e4", seq: 8, queued: true,
   attachments: [{id: "d3", kind: "document",
     name: "queued.pdf"}]},
  {role: "user", id: "e5", seq: 9, undelivered: true,
   attachments: [{id: "d4", kind: "document",
     name: "failed.pdf"}]},
  {role: "devon", id: "e6", seq: 10, deleted: true,
   text: "SECRETDELETEDWORDS",
   attachments: [{id: "d5", kind: "document",
     name: "gone.pdf"}]},
  {role: "stranger", id: "e7", seq: 11,
   attachments: [{id: "d6", kind: "document",
     name: "forged.pdf"}]},
  {role: "devon", id: "e8", seq: 3,
   attachments: [{id: "d7", kind: "document",
     name: "cleared.pdf"}]},
  {role: "you", id: "e9", seq: 12,
   attachments: [{id: "bad id!", kind: "document",
     name: "bad.pdf"},
    {id: "d8", kind: "document",
     name: "../evil\\path.pdf",
     caption: "zebra memo"}]}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildDocumentsPanel," +
    " documentsPanelHeader, documentItemLabel," +
    " documentDownloadName," +
    " documentDownloadStateLabel};");
  const api = f();
  const all = api.buildDocumentsPanel(
    entries, 3, "", "all");
  const mine = api.buildDocumentsPanel(
    entries, 3, "", "you");
  const devon = api.buildDocumentsPanel(
    entries, 3, "", "devon");
  const cat = api.buildDocumentsPanel(
    entries, 3, "CAT", "all");
  const zebra = api.buildDocumentsPanel(
    entries, 3, "zebra", "all");
  const pdf = api.buildDocumentsPanel(
    entries, 3, "application/pdf", "all");
  const none = api.buildDocumentsPanel(
    entries, 3, "giraffe", "all");
  const junk = api.buildDocumentsPanel(
    entries, 3, "", "junk-filter");
  const empty = api.buildDocumentsPanel([], 0, "", "all");
  return {all, mine, devon, cat, zebra, pdf, none,
    junk, empty,
    header: api.documentsPanelHeader(all),
    noneHeader: api.documentsPanelHeader(none),
    emptyHeader: api.documentsPanelHeader(empty),
    labels: all.items.map(api.documentItemLabel),
    names: all.items.map(api.documentDownloadName),
    dotName: api.documentDownloadName({name: "..."}),
    emptyName: api.documentDownloadName({}),
    states: ["idle", "loading", "ready",
      "unavailable", "junk"]
      .map(api.documentDownloadStateLabel)};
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
        # Only real retained documents list, once per
        # media id: image, duplicate, queued,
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
        self.assertIn("document · from Devon",
                      r["labels"][0])
        self.assertIn("Cat report", r["labels"][0])
        self.assertIn("application/pdf", r["labels"][0])
        self.assertIn("document · from you",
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
            "Not downloaded yet", "Fetching document…",
            "Download started", "Document unavailable",
            "Not downloaded yet"])


class DocumentsPanelWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in ('id="chat-documents-toggle"',
                       'id="chat-documents-bar"',
                       'id="chat-documents-search"',
                       'id="chat-documents-filter"',
                       'id="chat-documents-list"',
                       'id="chat-documents-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderDocumentsPanel",
                       "buildDocumentsPanel(chatTranscript,",
                       "documentsPanelHeader(panel)",
                       "documentItemLabel(row)",
                       "documentDownloadStateLabel(",
                       "documentDownloadName(r)",
                       "jumpToDocumentRow(r)",
                       '"Jump to message"',
                       '"Download"',
                       "d.id === row.mediaId",
                       'apiBlob("/console/media?id="'):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="documentstoggle"',
                       'id="documentsbar"',
                       'id="documentssearch"',
                       'id="documentsfilter"',
                       'id="documentslist"',
                       'id="documentsclose"',
                       "renderDocumentsPanel",
                       "buildDocumentsPanel(transcript,",
                       "documentsPanelHeader(panel)",
                       "documentItemLabel(row)",
                       "documentDownloadStateLabel(",
                       "documentDownloadName(r)",
                       "jumpToDocumentRow(r)",
                       '"Jump to message"',
                       '"Download"',
                       "d.id===row.mediaId",
                       '"/console/media?id="'):
            self.assertIn(needle, page)
        self.assertNotIn('documentslist").innerHTML', page)
        self.assertNotIn(
            'chat-documents-list").innerHTML', JS)
