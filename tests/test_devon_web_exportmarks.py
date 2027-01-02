"""Devon web export completeness: saved/reminder/thread marks.

Before: transcript export marked pinned/reaction/edited state
but not saved or reminder entries, and thread parentage was
only implicit inside the quote snapshot.

After: both UIs mark saved entries, attach reminder times to
their entries, export the visible saved/reminder lists
(cleaner-rebuilt, floor-respecting, deleted/aged-out wordless),
and carry reply_to thread parent ids (deleted entries keep
the parent id only, never words). Header honesty unchanged.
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


@unittest.skipUnless(shutil.which("node"), "node required")
class ExportMarksLogicTests(unittest.TestCase):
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
  {id: "e-1", seq: 5, role: "you", text: "parent words"},
  {id: "e-2", seq: 6, role: "devon", text: "child words",
   quote: {id: "e-1", role: "you", text: "parent words",
           token: "SECRET"}},
  {id: "e-3", seq: 7, role: "you", text: "gone words",
   deleted: true,
   quote: {id: "e-2", role: "devon", text: "child words"}},
  {id: "e-4", seq: 4, role: "devon", text: "cleared words"},
  {id: "e-5", seq: 8, role: "devon", text: "self quote",
   quote: {id: "e-5", role: "devon", text: "self quote"}},
];
const saved = [
  {id: "e-2", seq: 6, role: "devon", text: "child words",
   saved_ts: 1767225700, path: "/srv/secret"},
  {id: "e-3", seq: 7, deleted: true, text: "gone words"},
  {id: "e-4", seq: 4, role: "devon", text: "cleared words"},
  {id: "e-9", unavailable: true, text: "aged words"},
  {id: "bad id!", role: "devon", text: "forged"},
];
const reminders = [
  {reminder_id: "r-1", id: "e-2", seq: 6,
   remind_at: 1767312000, role: "devon",
   text: "child words", token: "SECRET"},
  {reminder_id: "r-2", id: "e-4", seq: 4,
   remind_at: 1767312000, role: "devon",
   text: "cleared words"},
  {reminder_id: "r-3", id: "e-3", seq: 7,
   remind_at: 1767398400, deleted: true,
   text: "gone words"},
  {reminder_id: "r-4", id: "e-8",
   remind_at: 1767484800, unavailable: true,
   text: "aged words"},
  {reminder_id: "bad!", id: "e-1", remind_at: 1767312000,
   role: "you", text: "forged"},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildTranscriptExport," +
    " transcriptExportMarkdown};")();
  const exp = fns.buildTranscriptExport(
    entries, [], [], 4, "2027-01-01T15:00:00.000Z",
    saved, reminders);
  return {exp: exp, md: fns.transcriptExportMarkdown(exp)};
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
        self.assertEqual(
            self._extract(JS, "transcript-export"),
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
        for bad in ("SECRET", "/srv/secret", "gone words",
                    "cleared words", "aged words", "forged"):
            self.assertNotIn(bad, blob)
        self.assertEqual(exp["version"], 2)
        self.assertIn("retained", exp["window"]["note"])
        self.assertIn("not", exp["window"]["note"])
        by_id = {e.get("id"): e for e in exp["entries"]}
        self.assertNotIn("e-4", by_id)
        # Thread parent ids, incl. deleted (id only) and
        # self-quote refused.
        self.assertEqual(by_id["e-2"]["reply_to"], "e-1")
        self.assertEqual(by_id["e-3"]["reply_to"], "e-2")
        self.assertTrue(by_id["e-3"]["deleted"])
        self.assertNotIn("quote", by_id["e-3"])
        self.assertNotIn("reply_to", by_id["e-5"])
        # Saved + reminder marks on entries.
        self.assertTrue(by_id["e-2"]["saved"])
        self.assertTrue(by_id["e-3"]["saved"])
        self.assertNotIn("saved", by_id["e-1"])
        self.assertEqual(
            by_id["e-2"]["reminders"],
            [{"reminder_id": "r-1",
              "remind_at": 1767312000,
              "remind_at_iso": "2026-01-02T00:00:00.000Z"}])
        # Visible lists: floor respected, wordless gone/aged.
        self.assertEqual([s["id"] for s in exp["saved"]],
                         ["e-2", "e-3", "e-9"])
        self.assertTrue(exp["saved"][1]["deleted"])
        self.assertNotIn("text", exp["saved"][1])
        self.assertTrue(exp["saved"][2]["unavailable"])
        self.assertEqual(
            [x["reminder_id"] for x in exp["reminders"]],
            ["r-1", "r-3", "r-4"])
        self.assertNotIn("text", exp["reminders"][1])
        # Markdown marks + sections.
        self.assertIn("saved", md)
        self.assertIn("reminder 2026-01-02T00:00:00.000Z", md)
        self.assertIn("Reply to: `e-1`", md)
        self.assertIn("## Saved messages", md)
        self.assertIn("Saved message was deleted.", md)
        self.assertIn("## Reminders", md)
        self.assertIn("message was deleted", md)
        self.assertIn("no longer in the synced transcript", md)

    def test_wiring_both_uis(self):
        self.assertIn("chatSaved", JS)
        self.assertIn("chatReminders, presenceSynced)", JS)
        page = web_mod._CONSOLE_PAGE
        self.assertIn(
            "buildTranscriptExport(transcript,pins,"
            "reactions,syncFloor,at,savedList,"
            "reminderList,presenceSynced)",
            page)


if __name__ == "__main__":
    unittest.main()
