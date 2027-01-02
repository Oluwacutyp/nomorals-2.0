"""Devon web transcript stats: retained-window counts.

Before: neither UI could answer "how much is in this chat"
at all — no stats panel in console or web UI.

After: a Stats panel in both UIs counts the retained window
only — roles, characters, media kinds (voice named), saved /
pinned / pending reminders / reactions (marks outside the
window named separately), replies, edited/deleted/queued/
undelivered, days active and busiest day in the chat timezone
(server-reported, else this browser's, and the panel says
which). Cleared words never count from a stale copy, forged
roles are dropped, deleted entries count as deleted only,
and entries with no recorded time count toward totals but
no day. Identical pure logic both UIs; textContent-only.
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
class TranscriptStatsLogicTests(unittest.TestCase):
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
const entries = [
  {id: "e-c", seq: 2, role: "you", ts: 1767225600,
   text: "cleared words"},
  {id: "e-1", seq: 3, role: "you", ts: 1767225600,
   text: "hello", attachments: [
     {id: "m-1", kind: "image", name: "cat.png"},
     {id: "m-1", kind: "image", name: "cat.png"},
     {id: "m-2", kind: "audio", name: "v.ogg",
      voice: true}]},
  {id: "e-2", seq: 4, role: "devon", ts: 1767312000,
   text: "hi there", edited: true,
   quote: {id: "e-1", role: "you", text: "hello"},
   media: {id: "m-3", kind: "document", name: "a.pdf"}},
  {id: "e-3", seq: 5, role: "devon", ts: 1767315600,
   deleted: true, text: "gone words",
   attachments: [{id: "m-4", kind: "image",
     name: "gone.png"}]},
  {id: "e-4", seq: 6, role: "user", queued: true,
   text: "later"},
  {id: "e-x", role: "system", text: "forged role"},
  {id: "e-5", seq: 7, role: "you", ts: 1767319200,
   undelivered: true, text: "oops"},
];
const pins = [
  {id: "e-2", seq: 4, role: "devon", text: "hi there"},
  {id: "e-8", seq: 99, unavailable: true},
  {id: "e-c", seq: 2, role: "you", text: "cleared words"},
];
const saved = [
  {id: "e-1", seq: 3, role: "you", text: "hello"},
  {id: "e-9", seq: 98, unavailable: true},
];
const reminders = [
  {reminder_id: "r-1", id: "e-1", seq: 3,
   remind_at: 1767398400, role: "you", text: "hello"},
  {reminder_id: "r-2", id: "e-1", seq: 3,
   remind_at: 1767484800, role: "you", text: "hello"},
  {reminder_id: "r-3", id: "e-7", seq: 97,
   remind_at: 1767398400, unavailable: true},
];
const reactions = [
  {id: "e-2", seq: 4, emoji: "👍"},
  {id: "e-1", seq: 3, emoji: "👍"},
  {id: "e-6", seq: 96, emoji: "🔥"},
  {id: "e-5", seq: 7, emoji: "<b>"},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildTranscriptStats," +
    " transcriptStatsLines};")();
  const stats = fns.buildTranscriptStats(entries, pins,
    reactions, 2, "America/Denver", saved, reminders);
  const empty = fns.buildTranscriptStats([], [], [], 0,
    "Not/AZone", [], []);
  return {stats: stats, lines: fns.transcriptStatsLines(stats),
    empty: empty,
    emptyLines: fns.transcriptStatsLines(empty)};
});
console.log(JSON.stringify(out));
"""
        names = ["timestamps", "reply-quote", "pins", "saved",
                 "remind", "reactions", "transcript-export",
                 "transcript-stats"]
        blocks = [
            "\n".join(self._extract(JS, n) for n in names),
            "\n".join(self._extract(web_mod._CONSOLE_PAGE, n)
                      for n in names),
        ]
        self.assertEqual(
            self._extract(JS, "transcript-stats"),
            self._extract(web_mod._CONSOLE_PAGE,
                          "transcript-stats"))
        # Blocks ride stdin: argv hit the
        # per-argument size limit (consol66).
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        s = r["stats"]
        # Cleared (seq<=floor) and forged entries never count.
        self.assertEqual(s["total"], 5)
        self.assertEqual((s["you"], s["devon"]), (3, 2))
        self.assertEqual(s["deleted"], 1)
        self.assertEqual(s["edited"], 1)
        self.assertEqual(s["queued"], 1)
        self.assertEqual(s["undelivered"], 1)
        self.assertEqual(s["replies"], 1)
        # Deleted words never count toward characters.
        self.assertEqual(s["characters"], 22)
        # Duplicate attachment ids count once; deleted media
        # never counts; voice is a named subset of audio.
        self.assertEqual(s["attachments"], 3)
        self.assertEqual(s["media"], {"image": 1, "audio": 1,
                                      "video": 0,
                                      "document": 1})
        self.assertEqual(s["voice"], 1)
        # Marks count in-window; outside named; cleared pin
        # hidden by the floor, not counted as outside.
        self.assertEqual((s["saved"], s["savedOutside"]),
                         (1, 1))
        self.assertEqual((s["pinned"], s["pinnedOutside"]),
                         (1, 1))
        self.assertEqual((s["reminders"],
                          s["remindersOutside"]), (2, 1))
        self.assertEqual((s["reactions"],
                          s["reactionsOutside"]), (2, 1))
        self.assertEqual(s["reactionKinds"], {"👍": 2})
        # Denver days: 2026-01-01T00:00Z is still Dec 31
        # there; the no-time queued entry joins no day.
        self.assertEqual(s["daysActive"], 2)
        self.assertEqual(s["firstDay"], "2025-12-31")
        self.assertEqual(s["lastDay"], "2026-01-01")
        self.assertEqual(s["busiestDay"], "2026-01-01")
        self.assertEqual(s["busiestCount"], 3)
        self.assertEqual(s["noTime"], 1)
        self.assertEqual(s["zone"], "America/Denver")
        self.assertTrue(s["serverZone"])
        blob = "\n".join(r["lines"])
        self.assertIn("Retained window only", blob)
        self.assertIn("not Devon's memory", blob)
        self.assertIn("outside the retained window", blob)
        self.assertIn("chat timezone (America/Denver)", blob)
        self.assertIn("no recorded time", blob)
        self.assertNotIn("gone words", blob)
        self.assertNotIn("cleared words", blob)
        # Empty window + junk zone stay honest.
        self.assertEqual(r["empty"]["total"], 0)
        self.assertFalse(r["empty"]["serverZone"])
        self.assertIn("Nothing to count yet",
                      "\n".join(r["emptyLines"]))

    def test_wiring_both_uis(self):
        self.assertIn('id="chat-stats-toggle"', HTML)
        self.assertIn('id="chat-stats-bar"', HTML)
        self.assertIn("buildTranscriptStats(chatTranscript", JS)
        self.assertIn("renderStats();", JS)
        page = web_mod._CONSOLE_PAGE
        self.assertIn('id="statstoggle"', page)
        self.assertIn('id="statsbar"', page)
        self.assertIn("buildTranscriptStats(transcript", page)
        self.assertIn("renderStats();", page)
        # Rendering is textContent-only in both wirings.
        self.assertNotIn('statslist").innerHTML', page)
        self.assertNotIn('chat-stats-list").innerHTML', JS)


if __name__ == "__main__":
    unittest.main()
