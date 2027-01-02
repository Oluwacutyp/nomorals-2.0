"""Devon web pending overview.

Before: scheduled messages, reminders, queued sends
and undelivered sends each lived in their own panel
with their own count; nothing answered "what is
still pending, what is due next, and what never
left this browser" in one place, and the synced
versus this-browser-only scope split was nowhere
stated together.

After: both UIs gain a Pending (n) overview over
all four kinds — counts per kind, held-by-Devon
(synced) versus this-browser-only totals, overdue
count, next-due line, timed rows sorted by due
time then queued in send order then undelivered,
search with kind filter, and per-row Jump to
message (retained reminder / undelivered) or Open
the kind panel. Rows rebuild only through the
existing cleaners; forged items, payload bytes and
smuggled fields never list; deleted/aged-out
reminders stay wordless; clear-floor reminders
stay hidden. Identical pure logic both UIs;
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


class PendingOverviewLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        def block(source):
            return "\n".join(
                _extract(source, m) for m in (
                    "scheduled", "remind", "reply-quote",
                    "outbox", "outbox-panel", "outboxsync",
                    "undelivered-panel",
                    "pending-overview"))
        blocks = [block(JS), block(web_mod._CONSOLE_PAGE)]
        self.assertEqual(
            _extract(JS, "pending-overview"),
            _extract(web_mod._CONSOLE_PAGE,
                     "pending-overview"))
        script = r"""
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const NOW = 1798830000000; // ms
const scheduled = [
  {id: "s2", text: "later zebra send",
   send_at: 1798837200, token: "SECRETTOKEN"},
  {id: "s1", text: "overdue send",
   send_at: 1798826400,
   quote: {text: "quoted words"}},
  {id: "bad id!", text: "forged scheduled",
   send_at: 1798833600},
  {id: "s1", text: "duplicate scheduled",
   send_at: 1798833600},
  {id: "s3", text: "   ", send_at: 1798833600}];
const reminders = [
  {reminder_id: "r2", id: "e-out", seq: 20,
   remind_at: 1798840800, role: "devon",
   text: "outside reminder"},
  {reminder_id: "r1", id: "e1", seq: 10,
   remind_at: 1798833600, role: "user",
   text: "kept reminder", edited: true,
   attachment_kind: "voice",
   attachment_name: "note.ogg",
   attachment_count: 1},
  {reminder_id: "r3", id: "e-gone", seq: 21,
   remind_at: 1798831800, deleted: true,
   text: "SECRETDELETEDWORDS"},
  {reminder_id: "r4", id: "e-floor", seq: 3,
   remind_at: 1798833600, role: "user",
   text: "cleared reminder"},
  {reminder_id: "bad!", id: "e1",
   remind_at: 1798833600, role: "user",
   text: "forged reminder"}];
const outbox = [
  {client_id: "c1", label: "queued zebra",
   attempts: 2, queued_ts: 1798829000000,
   payload: {text: "queued zebra",
     attachments: [{name: "cat.png",
       mime: "image/png", data_b64: "SECRETBYTES",
       voice: false}]}},
  {client_id: "c2", label: "second queued",
   attempts: 0, queued_ts: 1798829500000,
   payload: {text: "second queued",
     reply_to: "e1"}},
  {client_id: "bad id", label: "forged queued",
   payload: {text: "forged queued"}}];
const entries = [
  {role: "devon", id: "e1", seq: 10,
   text: "kept reminder"},
  {role: "user", id: "u1", undelivered: true,
   ts: 1798828000, text: "failed zebra",
   quote: {id: "e1"}},
  {role: "user", id: "u2", undelivered: true,
   ts: 1798827000, text: "[image: dog.png]",
   attachments: [{name: "dog.png"}]},
  {role: "devon", id: "u3", undelivered: true,
   text: "devon error note"},
  {role: "user", id: "u4", undelivered: true,
   queued: true, text: "queued not failed"}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildPendingOverview," +
    " pendingOverviewLines, pendingRowLabel};");
  const api = f();
  const build = (q, k) => api.buildPendingOverview(
    scheduled, reminders, 3, outbox, entries, NOW,
    q, k, false);
  const all = build("", "all");
  const queued = build("", "queued");
  const zebra = build("ZEBRA", "all");
  const none = build("giraffe", "all");
  const junk = build("", "junk-kind");
  const empty = api.buildPendingOverview(
    [], [], 0, [], [], NOW, "", "all", false);
  const forged = api.buildPendingOverview(
    "junk", null, 0, {}, "junk", NOW, "", "all",
    false);
  return {all, queued, zebra, none, junk, empty,
    forged,
    lines: api.pendingOverviewLines(all),
    noneLines: api.pendingOverviewLines(none),
    emptyLines: api.pendingOverviewLines(empty),
    labels: all.items.map(api.pendingRowLabel)};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        a = r["all"]
        self.assertEqual(a["total"], 9)
        self.assertEqual(a["counts"], {
            "scheduled": 2, "reminder": 3,
            "queued": 2, "undelivered": 2})
        self.assertEqual(a["synced"], 5)
        self.assertEqual(a["browser"], 4)
        self.assertEqual(a["overdue"], 1)
        self.assertEqual(a["next"]["kind"], "scheduled")
        self.assertEqual(a["next"]["id"], "s1")
        # Timed by due, then queued order, then
        # undelivered by attempt time.
        self.assertEqual(
            [(i["kind"], i["id"]) for i in a["items"]],
            [("scheduled", "s1"), ("reminder", "r3"),
             ("reminder", "r1"), ("scheduled", "s2"),
             ("reminder", "r2"), ("queued", "c1"),
             ("queued", "c2"), ("undelivered", ""),
             ("undelivered", "")])
        by_id = {i["id"]: i for i in a["items"] if i["id"]}
        self.assertTrue(by_id["r1"]["retained"])
        self.assertFalse(by_id["r2"]["retained"])
        self.assertTrue(by_id["r3"]["gone"])
        self.assertEqual(
            by_id["r3"]["preview"],
            "message was deleted")
        self.assertIn("voice: note.ogg",
                      by_id["r1"]["preview"])
        blob = json.dumps(a)
        for secret in ("SECRETTOKEN", "SECRETBYTES",
                       "SECRETDELETEDWORDS", "data_b64",
                       "forged scheduled",
                       "duplicate scheduled",
                       "cleared reminder",
                       "forged reminder",
                       "forged queued",
                       "devon error note",
                       "queued not failed"):
            self.assertNotIn(secret, blob)
        self.assertEqual(
            [i["id"] for i in r["queued"]["items"]],
            ["c1", "c2"])
        self.assertEqual(
            [(i["kind"], i["id"])
             for i in r["zebra"]["items"]],
            [("scheduled", "s2"), ("queued", "c1"),
             ("undelivered", "")])
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["junk"]["kind"], "all")
        self.assertEqual(len(r["junk"]["items"]), 9)
        self.assertEqual(r["empty"]["total"], 0)
        self.assertEqual(r["forged"]["total"], 0)
        lines = "\n".join(r["lines"])
        self.assertIn("Pending — 9 item(s)", lines)
        self.assertIn("2 scheduled, 3 reminder(s), "
                      "2 queued, 2 undelivered", lines)
        self.assertIn("5 held by Devon (synced), "
                      "4 in this browser only", lines)
        self.assertIn("has not reached Devon", lines)
        self.assertIn("1 timed item(s) are due", lines)
        self.assertIn("Next due: scheduled message",
                      lines)
        self.assertIn("overdue send", lines)
        self.assertIn(
            "No pending item matches",
            "\n".join(r["noneLines"]))
        self.assertIn("nothing pending",
                      "\n".join(r["emptyLines"]))
        labels = "\n".join(r["labels"])
        self.assertIn("Scheduled · overdue", labels)
        self.assertIn("(replying to a message)",
                      labels)
        self.assertIn("outside this browser's "
                      "retained window", labels)
        self.assertIn("Queued · next to send", labels)
        self.assertIn("[image: cat.png]", labels)
        self.assertIn("attachment bytes were not kept",
                      labels)
        self.assertIn("this browser only", labels)
        self.assertIn("held by Devon (synced)", labels)


class PendingOverviewWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in (
                'id="chat-pending-toggle"',
                'id="chat-pending-bar"',
                'id="chat-pending-head"',
                'id="chat-pending-search"',
                'id="chat-pending-kind"',
                'id="chat-pending-list"',
                'id="chat-pending-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderPendingOverview",
                       "buildPendingOverview(schedItems,",
                       "pendingOverviewLines(ov)",
                       "pendingRowLabel(row)",
                       "pendingRowAction(r)",
                       '"Jump to message"',
                       '"Open reminders"',
                       '"Open outbox"',
                       '"Open scheduled list"',
                       "isUndeliveredOwn(entry)",
                       "e.id === row.entryId"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="pendingtoggle"',
                       'id="pendingbar"',
                       'id="pendinghead"',
                       'id="pendingsearch"',
                       'id="pendingkind"',
                       'id="pendinglist"',
                       'id="pendingclose"',
                       "renderPendingOverview",
                       "buildPendingOverview(schedItems,",
                       "pendingOverviewLines(ov)",
                       "pendingRowLabel(row)",
                       "pendingRowAction(r)",
                       '"Jump to message"',
                       '"Open reminders"',
                       '"Open outbox"',
                       '"Open scheduled list"',
                       "isUndeliveredOwn(entry)",
                       "e.id===row.entryId"):
            self.assertIn(needle, page)
        self.assertNotIn(
            'pendinglist").innerHTML', page)
        self.assertNotIn(
            'chat-pending-list").innerHTML', JS)
