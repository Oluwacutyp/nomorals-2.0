"""Devon web activity overview.

Before: stats named only days active and the busiest
day; nothing split today from yesterday by sender or
attachment kind, queued/undelivered stamps could be
mistaken for send times, and nothing jumped to the
latest message of a day or sender.

After: both UIs gain an Activity (n today) overview
over the retained window bucketed by calendar day
in the chat timezone (today/yesterday/earlier/
future-dated/no recorded time), each with you/Devon
counts and attachment kinds (voice named), queued/
undelivered counted separately and never merged
into a day total, latest today/yesterday/yours/
Devon's/overall jump, and search with day/sender
filters and Jump to message. Deleted counts as
deleted only; forged/at-under-floor count nowhere;
descriptors only. Identical pure logic both UIs;
textContent-only; no server change.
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


class ActivityOverviewLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        def block(source):
            return "\n".join(
                _extract(source, m) for m in (
                    "timestamps", "transcript-export",
                    "activity-overview"))
        blocks = [block(JS), block(web_mod._CONSOLE_PAGE)]
        self.assertEqual(
            _extract(JS, "activity-overview"),
            _extract(web_mod._CONSOLE_PAGE,
                     "activity-overview"))
        script = r"""
const blocks = JSON.parse(process.argv[1]);
// America/Denver: now = 2027-01-01 12:00 local.
const NOW = 1798830000;
const entries = [
  {role: "devon", id: "e10", seq: 4, ts: 1797786000,
   text: "old note"},
  // 2027-01-01 05:00 UTC = 2026-12-31 22:00 Denver:
  // yesterday in the chat timezone, not today.
  {role: "devon", id: "e12", seq: 5, ts: 1798779600,
   text: "denver yesterday"},
  {role: "devon", id: "e1", seq: 6, ts: 1798785000,
   text: "zebra brief", quote: {id: "e0"},
   attachments: [
     {id: "i1", kind: "image", name: "cat.png",
      caption: "Cat", mime: "image/png",
      token: "SECRETTOKEN", data_b64: "SECRETBYTES"}]},
  {role: "user", id: "e2", seq: 7, ts: 1798788600,
   edited: true,
   media: {id: "a1", kind: "audio", voice: true,
     name: "note.ogg", mime: "audio/ogg"}},
  {role: "devon", id: "e3", seq: 8, ts: 1798819200,
   text: "today reply", quote: {id: "e2"},
   attachments: [
     {id: "v1", kind: "video", name: "clip.mp4"},
     {id: "i1", kind: "image", name: "dupe.png"},
     {id: "a2", kind: "audio", name: "song.mp3"}]},
  {role: "user", id: "e4", seq: 9, ts: 1798820000,
   queued: true, text: "queued words"},
  {role: "user", id: "e5", seq: 10, ts: 1798821000,
   undelivered: true, text: "failed words"},
  {role: "devon", id: "e6", seq: 11, ts: 1798822000,
   deleted: true, text: "SECRETDELETEDWORDS",
   attachments: [{id: "x1", kind: "image",
     name: "gone.png"}]},
  {role: "stranger", id: "e7", seq: 12,
   ts: 1798823000, text: "forged words"},
  {role: "devon", id: "e8", seq: 3, ts: 1798824000,
   text: "cleared words"},
  {role: "you", id: "e9", seq: 13,
   text: "legacy note",
   attachments: [{id: "d1", kind: "document",
     name: "report.pdf", mime: "application/pdf"}]},
  {role: "user", id: "e11", seq: 14, ts: 1798909200,
   text: "future words"}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildActivityOverview," +
    " activityOverviewLines, activityRowLabel};");
  const api = f();
  const build = (q, d, s) => api.buildActivityOverview(
    entries, 3, "America/Denver", NOW, q, d, s);
  const all = build("", "all", "all");
  const today = build("", "today", "all");
  const devon = build("", "all", "devon");
  const zebra = build("ZEBRA", "all", "all");
  const none = build("giraffe", "all", "all");
  const junk = build("", "junk-day", "junk-sender");
  const empty = api.buildActivityOverview(
    [], 0, "America/Denver", NOW, "", "all", "all");
  return {all, today, devon, zebra, none, junk, empty,
    lines: api.activityOverviewLines(all),
    noneLines: api.activityOverviewLines(none),
    emptyLines: api.activityOverviewLines(empty),
    labels: all.items.map(api.activityRowLabel)};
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
        # Delivered incl. deleted; queued/undelivered,
        # forged and at-floor never merge in.
        self.assertEqual(a["total"], 8)
        self.assertEqual(a["queued"], 1)
        self.assertEqual(a["undelivered"], 1)
        self.assertEqual(a["todayDay"], "2027-01-01")
        self.assertEqual(a["yesterdayDay"], "2026-12-31")
        b = a["buckets"]
        self.assertEqual(
            (b["today"]["total"], b["today"]["you"],
             b["today"]["devon"], b["today"]["deleted"],
             b["today"]["edited"], b["today"]["replies"]),
            (3, 1, 2, 1, 1, 1))
        # Duplicate media id counts once (yesterday);
        # deleted media never counts.
        self.assertEqual(b["today"]["attachments"], 3)
        self.assertEqual(b["today"]["voice"], 1)
        self.assertEqual(b["today"]["media"], {
            "image": 0, "audio": 2, "video": 1,
            "document": 0})
        self.assertEqual(
            (b["yesterday"]["total"],
             b["yesterday"]["devon"],
             b["yesterday"]["replies"],
             b["yesterday"]["attachments"]),
            (2, 2, 1, 1))
        self.assertEqual(b["earlier"]["total"], 1)
        self.assertEqual(b["future"]["total"], 1)
        self.assertEqual(
            (b["notime"]["total"], b["notime"]["you"],
             b["notime"]["attachments"]),
            (1, 1, 1))
        self.assertEqual(a["latest"]["today"]["id"], "e3")
        self.assertEqual(
            a["latest"]["yesterday"]["id"], "e1")
        self.assertEqual(a["latest"]["devon"]["id"], "e3")
        self.assertEqual(a["latest"]["you"]["id"], "e11")
        self.assertEqual(a["latest"]["overall"]["id"], "e11")
        blob = json.dumps(a)
        for secret in ("SECRETTOKEN", "SECRETBYTES",
                       "SECRETDELETEDWORDS", "data_b64",
                       "queued words", "failed words",
                       "forged words", "cleared words"):
            self.assertNotIn(secret, blob)
        self.assertEqual(
            [i["id"] for i in r["today"]["items"]],
            ["e2", "e3"])
        self.assertEqual(
            [i["id"] for i in r["devon"]["items"]],
            ["e10", "e12", "e1", "e3"])
        self.assertEqual(
            [i["id"] for i in r["zebra"]["items"]], ["e1"])
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["junk"]["day"], "all")
        self.assertEqual(r["junk"]["sender"], "all")
        self.assertEqual(len(r["junk"]["items"]), 7)
        lines = "\n".join(r["lines"])
        self.assertIn("8 delivered", lines)
        self.assertIn("Today (2027-01-01): 3", lines)
        self.assertIn("Yesterday (2026-12-31): 2", lines)
        self.assertIn("Earlier: 1", lines)
        self.assertIn("Future-dated", lines)
        self.assertIn("No recorded time", lines)
        self.assertIn("Not delivered yet", lines)
        self.assertIn("1 queued, 1 undelivered", lines)
        self.assertIn("America/Denver", lines)
        self.assertIn("retained window", lines)
        self.assertIn(
            "No message matches",
            "\n".join(r["noneLines"]))
        self.assertIn("nothing in this window",
                      "\n".join(r["emptyLines"]))
        self.assertIn("today · from Devon",
                      r["labels"][4])
        self.assertIn("time not recorded",
                      r["labels"][5])


class ActivityOverviewWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in (
                'id="chat-activity-toggle"',
                'id="chat-activity-bar"',
                'id="chat-activity-search"',
                'id="chat-activity-day"',
                'id="chat-activity-sender"',
                'id="chat-activity-latest"',
                'id="chat-activity-list"',
                'id="chat-activity-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderActivityOverview",
                       "buildActivityOverview(chatTranscript,",
                       "activityOverviewLines(ov)",
                       "activityRowLabel(row)",
                       "jumpToActivityRow(r)",
                       '"Jump to latest today"',
                       '"Jump to message"',
                       "role === row.role",
                       "entry.id === row.id"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="activitytoggle"',
                       'id="activitybar"',
                       'id="activitysearch"',
                       'id="activityday"',
                       'id="activitysender"',
                       'id="activitylatest"',
                       'id="activitylist"',
                       'id="activityclose"',
                       "renderActivityOverview",
                       "buildActivityOverview(transcript,",
                       "activityOverviewLines(ov)",
                       "activityRowLabel(row)",
                       "jumpToActivityRow(r)",
                       '"Jump to latest today"',
                       '"Jump to message"',
                       "role===row.role",
                       "entry.id===row.id"):
            self.assertIn(needle, page)
        self.assertNotIn(
            'activitylist").innerHTML', page)
        self.assertNotIn(
            'chat-activity-list").innerHTML', JS)
