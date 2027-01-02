"""Devon web transcript export: take the retained window with you.

Before: neither web UI could export the transcript — the synced
conversation (text, quotes, pins, reactions, attachment
descriptors) was trapped in the browser/server window with no
downloadable copy.

After: both UIs export the retained window kept in the browser
(synced entries from other devices included) as dated Markdown
or JSON. Entries are rebuilt from safe fields only: attachment
descriptors, never bytes, server paths or credentials; deleted
entries export wordless; words cleared from this browser (at or
under the local floor) never export; quote/pin/reaction/edit/
undelivered/queued state and timestamps (where the synced
entry carries them) ride along. The header states the bounded
window plainly — never Devon's memory, never the full history.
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
class TranscriptExportLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/",
            source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = """
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const entries = [
  {id: "e-1", seq: 5, ts: 1767225600, role: "user",
   text: "Send the Lagos invoice", token: "SECRET-TOKEN",
   path: "/srv/secret/file"},
  {id: "e-2", seq: 6, ts: 1767225660, role: "devon",
   text: "Here it is", edited: true,
   quote: {id: "e-1", role: "you",
           text: "Send the Lagos invoice"},
   attachments: [{id: "m1", kind: "image",
     name: "receipt.png", caption: "Invoice for March",
     mime: "image/png", data_b64: "QUJD",
     path: "/srv/secret/receipt.png", token: "SECRET"}]},
  {id: "e-3", seq: 7, role: "you", text: "gone words",
   deleted: true,
   attachments: [{id: "m2", kind: "document",
                  name: "gone.pdf"}]},
  {id: "e-4", seq: 4, role: "devon", text: "cleared words"},
  {role: "you", text: "queued note", queued: true,
   client_id: "c-1"},
  {role: "you", text: "undelivered note", undelivered: true},
  {id: "e-5", seq: 8, role: "devon", text: "",
   media: {id: "m3", kind: "audio", name: "note.ogg",
           caption: "", mime: "audio/ogg", voice: true}},
  {role: "mallory", text: "forged role"},
  "garbage",
];
const pins = [
  {id: "e-2", seq: 6, role: "devon", text: "Here it is"},
  {id: "e-3", seq: 7, deleted: true},
  {id: "e-4", seq: 4, role: "devon", text: "cleared words"},
];
const reactions = [
  {id: "e-2", seq: 6, emoji: "🔥"},
  {id: "e-4", seq: 4, emoji: "👍"},
  {id: "e-5", seq: 8, emoji: "not-an-emoji"},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildTranscriptExport," +
    " transcriptExportMarkdown, transcriptExportFilename," +
    " exportTs};")();
  const exp = fns.buildTranscriptExport(
    entries, pins, reactions, 4, "2027-01-01T15:00:00.000Z");
  const empty = fns.buildTranscriptExport(
    [], [], [], 0, "2027-01-01T15:00:00.000Z");
  return {
    exp: exp,
    md: fns.transcriptExportMarkdown(exp),
    emptyMd: fns.transcriptExportMarkdown(empty),
    mdName: fns.transcriptExportFilename(
      "md", "2027-01-01T15:00:00.000Z"),
    jsonName: fns.transcriptExportFilename(
      "json", "2027-01-01T15:00:00.000Z"),
    undated: fns.transcriptExportFilename("md", "junk"),
    tsBad: [fns.exportTs(0), fns.exportTs(-5),
            fns.exportTs("1767225600"), fns.exportTs(1e20)],
  };
});
console.log(JSON.stringify(out));
"""
        names = ["reply-quote", "pins", "saved", "remind",
                 "reactions", "transcript-export"]
        blocks = [
            "\n".join(self._extract(JS, n) for n in names),
            "\n".join(self._extract(web_mod._CONSOLE_PAGE, n)
                      for n in names),
        ]
        # Identical pure export logic in both UIs.
        self.assertEqual(self._extract(JS, "transcript-export"),
                         self._extract(web_mod._CONSOLE_PAGE,
                                       "transcript-export"))
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        exp, md = r["exp"], r["md"]
        blob = json.dumps(exp) + md
        # No credential/path/bytes leakage, no cleared or
        # deleted words, no forged role.
        for bad in ("SECRET", "/srv/secret", "QUJD",
                    "gone words", "gone.pdf", "cleared words",
                    "forged role", "client_id"):
            self.assertNotIn(bad, blob)
        self.assertEqual(exp["kind"], "devon-transcript-export")
        self.assertIn("retained", exp["window"]["note"])
        self.assertIn("not", exp["window"]["note"])
        self.assertIn("descriptors only", exp["window"]["note"])
        by_id = {e.get("id"): e for e in exp["entries"]}
        # Floor: seq 4 cleared here, excluded with its pin and
        # reaction; deleted e-3 wordless, no attachments.
        self.assertNotIn("e-4", by_id)
        self.assertTrue(by_id["e-3"]["deleted"])
        self.assertEqual(by_id["e-3"]["text"], "")
        self.assertNotIn("attachments", by_id["e-3"])
        self.assertEqual([p["id"] for p in exp["pins"]],
                         ["e-2", "e-3"])
        self.assertTrue(exp["pins"][1]["deleted"])
        # Roles, timestamps, quote, pin, reaction, edited.
        self.assertEqual(by_id["e-1"]["role"], "you")
        self.assertEqual(by_id["e-1"]["timestamp"],
                         "2026-01-01T00:00:00.000Z")
        self.assertTrue(by_id["e-2"]["edited"])
        self.assertTrue(by_id["e-2"]["pinned"])
        self.assertEqual(by_id["e-2"]["reaction"], "🔥")
        self.assertEqual(by_id["e-2"]["quote"]["text"],
                         "Send the Lagos invoice")
        att = by_id["e-2"]["attachments"][0]
        self.assertEqual(
            att, {"id": "m1", "kind": "image",
                  "name": "receipt.png",
                  "caption": "Invoice for March",
                  "mime": "image/png"})
        self.assertTrue(by_id["e-5"]["attachments"][0]["voice"])
        self.assertNotIn("reaction", by_id["e-5"])
        states = [e["text"] for e in exp["entries"]
                  if e.get("queued") or e.get("undelivered")]
        self.assertEqual(states,
                         ["queued note", "undelivered note"])
        # Markdown shape + honesty + dated filenames.
        self.assertIn("# Devon transcript export", md)
        self.assertIn("retained", md)
        self.assertIn("## You — 2026-01-01T00:00:00.000Z", md)
        self.assertIn("> Send the Lagos invoice", md)
        self.assertIn("`receipt.png` (image, image/png)", md)
        self.assertIn("Caption: Invoice for March", md)
        self.assertIn("_This message was deleted._", md)
        self.assertIn("## Pinned messages", md)
        self.assertIn("Pinned message was deleted.", md)
        self.assertIn("No messages in the retained window.",
                      r["emptyMd"])
        self.assertEqual(r["mdName"],
                         "devon-transcript-2027-01-01.md")
        self.assertEqual(r["jsonName"],
                         "devon-transcript-2027-01-01.json")
        self.assertEqual(r["undated"],
                         "devon-transcript-undated.md")
        self.assertEqual(r["tsBad"], [0, 0, 0, 0])

    def test_wiring_both_uis(self):
        for needle in ('id="chat-export-md"',
                       'id="chat-export-json"',
                       "Export Markdown", "Export JSON"):
            self.assertIn(needle, HTML)
        for needle in ("downloadTranscriptExport",
                       "buildTranscriptExport(chatTranscript",
                       "chatPins", "chatReactions",
                       "chatSyncFloor",
                       "transcriptExportFilename(ext, at)",
                       "URL.createObjectURL",
                       "exportTs(r.ts)"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="exportmd"', 'id="exportjson"',
                       "Export Markdown", "Export JSON",
                       "downloadTranscriptExport",
                       "buildTranscriptExport(transcript,pins,"
                       "reactions,syncFloor,at,savedList,"
                       "reminderList,presenceSynced)",
                       "transcriptExportFilename(ext,at)",
                       "URL.createObjectURL",
                       "exportTs(r.ts)"):
            self.assertIn(needle, page)
        # Export is a local download: no credential rides it.
        for source in (JS, page):
            start = source.index("function downloadTranscriptExport")
            chunk = source[start:start + 1400]
            self.assertNotIn("tok()", chunk)
            self.assertNotIn("Authorization", chunk)
            self.assertNotIn("fetch(", chunk)

    def test_console_script_parses(self):
        match = re.search(r"<script>(.*)</script>",
                          web_mod._CONSOLE_PAGE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0, 'utf8'))"],
            input=match.group(1), capture_output=True,
            text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
