"""Devon web import preview: read-only export JSON preview.

Before: an exported transcript JSON could not be opened back
in either UI at all.

After: both UIs preview version 1/2 exports read-only —
counts, date range, saved/pinned/reminder marks, search
within the preview — never merging into the live transcript
or sending. Entries are rebuilt from safe fields only
(smuggled tokens/paths/bytes dropped, deleted wordless,
forged roles refused and counted); non-export JSON, bad
versions and oversize files are refused in words.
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
class ImportPreviewLogicTests(unittest.TestCase):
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
const v2 = JSON.stringify({
  kind: "devon-transcript-export", version: 2,
  exported_at: "2027-01-01T15:00:00.000Z",
  entries: [
    {id: "e-1", seq: 5, role: "you", ts: 1767225600,
     text: "hello Devon", token: "SECRET"},
    {id: "e-2", seq: 6, role: "devon", ts: 1767312000,
     text: "hello back", reply_to: "e-1", saved: true,
     reminders: [{reminder_id: "r-1",
       remind_at: 1767398400, path: "/srv/secret"}],
     attachments: [{id: "m-1", kind: "image",
       name: "cat.png", caption: "a cat", mime: "image/png",
       data_b64: "QUJD"}]},
    {id: "e-3", seq: 7, role: "you", deleted: true,
     text: "gone words"},
    {id: "e-4", role: "system", text: "forged role"},
    {id: "e-5", role: "devon", text: "<b>markup</b>"},
  ],
  pins: [{id: "e-1", seq: 5, role: "you",
    text: "hello Devon", token: "SECRET"}],
  saved: [{id: "e-2", seq: 6, role: "devon",
    text: "hello back", saved_ts: 1767312100}],
  reminders: [{reminder_id: "r-1", id: "e-2", seq: 6,
    remind_at: 1767398400, role: "devon",
    text: "hello back"}],
});
const v1 = JSON.stringify({
  kind: "devon-transcript-export", version: 1,
  entries: [{role: "you", text: "old export"}],
  pins: [],
});
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {parseTranscriptImport," +
    " searchImportPreview, importPreviewSummaryLine," +
    " importPreviewLabel};")();
  const good = fns.parseTranscriptImport(v2);
  const old = fns.parseTranscriptImport(v1);
  return {
    good: good, old: old,
    summary: fns.importPreviewSummaryLine(good.preview),
    labels: good.preview.entries.map(
      fns.importPreviewLabel),
    searchHello: fns.searchImportPreview(good.preview,
      "HELLO"),
    searchCat: fns.searchImportPreview(good.preview, "cat"),
    searchNone: fns.searchImportPreview(good.preview,
      "zzz"),
    badJson: fns.parseTranscriptImport("{nope"),
    wrongKind: fns.parseTranscriptImport(
      JSON.stringify({kind: "other", version: 2,
        entries: []})),
    badVersion: fns.parseTranscriptImport(
      JSON.stringify({kind: "devon-transcript-export",
        version: 9, entries: []})),
    empty: fns.parseTranscriptImport("  "),
    noEntries: fns.parseTranscriptImport(
      JSON.stringify({kind: "devon-transcript-export",
        version: 2})),
  };
});
console.log(JSON.stringify(out));
"""
        names = ["reply-quote", "pins", "saved", "remind",
                 "reactions", "transcript-export",
                 "import-preview"]
        blocks = [
            "\n".join(self._extract(JS, n) for n in names),
            "\n".join(self._extract(web_mod._CONSOLE_PAGE, n)
                      for n in names),
        ]
        self.assertEqual(
            self._extract(JS, "import-preview"),
            self._extract(web_mod._CONSOLE_PAGE,
                          "import-preview"))
        # Blocks ride stdin: as an argv string
        # they crossed the single-argument limit.
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        blob = json.dumps(r["good"])
        for bad in ("SECRET", "/srv/secret", "gone words",
                    "forged role", "QUJD"):
            self.assertNotIn(bad, blob)
        self.assertTrue(r["good"]["ok"])
        s = r["good"]["preview"]["summary"]
        self.assertEqual(s["total"], 4)
        self.assertEqual((s["you"], s["devon"]), (2, 2))
        self.assertEqual(s["deleted"], 1)
        self.assertEqual(s["pinned"], 1)
        self.assertEqual(s["saved"], 1)
        self.assertEqual(s["reminders"], 1)
        self.assertEqual(s["attachments"], 1)
        self.assertEqual(s["dropped"], 1)
        self.assertTrue(s["from"].startswith("2026-01-01"))
        self.assertTrue(s["to"].startswith("2026-01-02"))
        self.assertIn("Read-only preview", r["summary"])
        self.assertIn("Nothing was merged", r["summary"])
        self.assertIn("(deleted message)", r["labels"][2])
        self.assertIn("[image: cat.png]", r["labels"][1])
        self.assertIn("saved", r["labels"][1])
        self.assertEqual(r["searchHello"], [0, 1])
        self.assertEqual(r["searchCat"], [1])
        self.assertEqual(r["searchNone"], [])
        # Version 1 exports preview too.
        self.assertTrue(r["old"]["ok"])
        self.assertEqual(
            r["old"]["preview"]["summary"]["total"], 1)
        # Honest refusals.
        for key in ("badJson", "wrongKind", "badVersion",
                    "empty", "noEntries"):
            self.assertFalse(r[key]["ok"], key)
            self.assertTrue(r[key]["error"], key)

    def test_wiring_both_uis(self):
        # Web UI: file input, panel, search, close; the
        # preview never writes the live transcript.
        self.assertIn('id="chat-import-file"', HTML)
        self.assertIn('id="chat-import-bar"', HTML)
        self.assertIn("parseTranscriptImport", JS)
        self.assertIn("chatImportPreview", JS)
        # Console UI.
        page = web_mod._CONSOLE_PAGE
        self.assertIn('id="importfile"', page)
        self.assertIn('id="importbar"', page)
        self.assertIn("parseTranscriptImport(text)", page)
        # Rendering is textContent-only in both wirings.
        self.assertNotIn("importlist\").innerHTML", page)
        self.assertNotIn("chat-import-list\").innerHTML", JS)


if __name__ == "__main__":
    unittest.main()
