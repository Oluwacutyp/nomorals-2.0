"""Devon web transcript search: find it in the retained window.

Before: neither web UI could search the transcript — finding an
earlier message, caption or file name meant scrolling, even
though the synced transcript already carries every entry (text,
attachment captions and names, from other devices too).

After: both UIs search the retained transcript window kept in
the browser over message text, attachment captions and
attachment names (plain case-insensitive substring, query always
literal). Highlights are <mark> elements built from text nodes
only — message text and query are never parsed as HTML.
Prev/Next/Enter jump scrolls the matching entry into view in
its transcript context and outlines it. The status line says
plainly that search covers only the retained window, so a
no-match result never claims older or cleared messages do not
exist.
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
CSS = (ROOT / "web/vercel/styles.css").read_text()


@unittest.skipUnless(shutil.which("node"), "node required")
class TranscriptSearchLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* transcript-search:start.*?"
            r"/\* transcript-search:end \*/",
            source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = """
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {id: "t-1", role: "you", text: "Send me the Lagos invoice"},
  {id: "t-2", role: "devon", text: "[image: receipt.png]",
   attachments: [{id: "m1", kind: "image", name: "receipt.png",
                  caption: "Invoice for March"}]},
  {id: "t-3", role: "devon", text: "done",
   media: {id: "m2", kind: "document", name: "Q1-Report.PDF",
           caption: ""}},
  {id: "t-4", role: "you", text: "<b>invoice</b> <script>x</script>"},
  {role: "you", text: "undelivered invoice note", undelivered: true},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {searchQuery, entrySearchFields," +
    " findTranscriptMatches, highlightParts, searchStatusText};")();
  return {
    byText: fns.findTranscriptMatches(entries, "INVOICE"),
    byCaptionField: fns.findTranscriptMatches(entries, "march"),
    byName: fns.findTranscriptMatches(entries, "q1-report.pdf"),
    byNameOnly: fns.findTranscriptMatches(entries, "receipt.png"),
    none: fns.findTranscriptMatches(entries, "zanzibar"),
    empty: fns.findTranscriptMatches(entries, "   "),
    literal: fns.findTranscriptMatches(entries, "<b>invoice</b>"),
    regexChars: fns.findTranscriptMatches(entries, ".*"),
    capped: fns.searchQuery("x".repeat(500)).length,
    parts: fns.highlightParts("Invoice INV invoice", "inv"),
    htmlParts: fns.highlightParts("<b>hi</b> hi", "hi"),
    noParts: fns.highlightParts("plain", "zzz"),
    manyParts: fns.highlightParts("a".repeat(200), "a").length,
    statusNone: fns.searchStatusText("zanzibar", 0, 5),
    statusSome: fns.searchStatusText("invoice", 3, 5),
    statusEmpty: fns.searchStatusText("", 0, 5),
  };
});
console.log(JSON.stringify(out));
"""
        blocks = [self._extract(JS),
                  self._extract(web_mod._CONSOLE_PAGE)]
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        # Both UIs run identical logic.
        self.assertEqual(results[0], results[1])
        for result in results:
            # Text, caption and undelivered-local entries all hit;
            # synced ids ride along for jump targeting.
            self.assertEqual(
                [m["index"] for m in result["byText"]], [0, 1, 3, 4])
            self.assertEqual(result["byText"][0],
                             {"index": 0, "id": "t-1",
                              "field": "text"})
            self.assertEqual(result["byText"][1]["field"], "caption")
            self.assertEqual(result["byCaptionField"],
                             [{"index": 1, "id": "t-2",
                               "field": "caption"}])
            # Attachment name, case-insensitive, legacy media too.
            self.assertEqual(result["byName"],
                             [{"index": 2, "id": "t-3",
                               "field": "attachment"}])
            self.assertTrue(result["byNameOnly"])
            self.assertEqual(result["none"], [])
            self.assertEqual(result["empty"], [])
            # Query is literal: HTML and regex chars match as text.
            self.assertEqual(
                [m["index"] for m in result["literal"]], [3])
            self.assertEqual(result["regexChars"], [])
            self.assertEqual(result["capped"], 200)
            self.assertEqual(result["parts"], [
                {"text": "Inv", "match": True},
                {"text": "oice ", "match": False},
                {"text": "INV", "match": True},
                {"text": " ", "match": False},
                {"text": "inv", "match": True},
                {"text": "oice", "match": False},
            ])
            # HTML-looking text splits as plain parts, never markup.
            self.assertEqual(
                "".join(p["text"] for p in result["htmlParts"]),
                "<b>hi</b> hi")
            self.assertEqual(result["noParts"],
                             [{"text": "plain", "match": False}])
            # Highlighting is bounded: 50 marks + remainder.
            self.assertEqual(result["manyParts"], 51)
            # Bounded-window honesty in every status.
            for key in ("statusNone", "statusSome", "statusEmpty"):
                self.assertIn("retained transcript",
                              result[key])
                self.assertIn("not searched", result[key])
            self.assertIn('No matches for "zanzibar"',
                          result["statusNone"])
            self.assertIn("3 matching message(s)",
                          result["statusSome"])

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("findTranscriptMatches", source)
            self.assertIn("applyTranscriptSearch", source)
            self.assertIn("jumpTranscriptSearch", source)
            self.assertIn("scrollIntoView", source)
            # Highlights built from text nodes / mark elements,
            # never innerHTML with message text or query.
            self.assertIn("createTextNode", source)
            self.assertNotIn("innerHTML = q", source)
            self.assertNotIn("innerHTML=q", source)
        for element_id in ("chat-search", "chat-search-prev",
                           "chat-search-next", "chat-search-clear",
                           "chat-search-status"):
            self.assertIn(element_id, HTML)
            self.assertIn(element_id, JS)
        for element_id in ("searchprev", "searchnext",
                           "searchclear", "searchstatus"):
            self.assertIn(element_id, web_mod._CONSOLE_PAGE)
        self.assertIn("chat-search-mark", CSS)
        self.assertIn("chat-search-current", CSS)
        self.assertIn("searchmark", web_mod._CONSOLE_PAGE)
        self.assertIn("searchcurrent", web_mod._CONSOLE_PAGE)

    def test_console_page_script_parses(self):
        match = re.search(r"<script>(.*)</script>",
                          web_mod._CONSOLE_PAGE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0, 'utf8'))"],
            input=match.group(1), capture_output=True, text=True,
            timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
