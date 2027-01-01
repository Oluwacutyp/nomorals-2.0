"""Devon web scheduled/reminder origin naming.

Before: outbox/undelivered rows named their
origin device, but scheduled messages and
reminders held by Devon were anonymous - the
creating device was stripped on create, so two
same-kind devices stayed indistinguishable in
the scheduled/reminder/pending lists. After:
only the random per-browser tag rides create,
rows compose the owner-chosen label already
synced with presence; claimed names never
ride, junk tags strip, legacy rows read as
before. Landed not live.
"""
import json
import pathlib
import re
import subprocess
import tempfile
import time
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
TOKEN = "test-token-123"
DEPS = ["placevisibility", "scheduled", "remind",
        "reply-quote", "outbox", "outbox-panel",
        "outboxsync", "undelivered-panel",
        "pending-overview"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class ScheduledNameTests(unittest.TestCase):
    def test_pure_composition_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        for marker in ("scheduled", "remind",
                       "pending-overview"):
            self.assertEqual(
                _extract(JS, marker),
                _extract(CONSOLE, marker), marker)
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {slabel: scheduledLabel," +
    " sfilter: filterScheduled," +
    " sclean: scheduledCleanList," +
    " rlabel: reminderLabel," +
    " rfilter: filterReminders," +
    " rclean: cleanReminders," +
    " pending: buildPendingOverview," +
    " prow: pendingRowLabel};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const sched = [
    {id: "sched-phone", text: "ship it",
     send_at: now + 3600, device: "phone-tag-1",
     label: "Forged Name"},
    {id: "sched-tablet", text: "later",
     send_at: now + 7200, device: "tablet-tag-3"},
    {id: "sched-legacy", text: "old one",
     send_at: now + 10800},
    {id: "sched-junk", text: "junk tag",
     send_at: now + 14400,
     device: "me@secretplace.example"}];
  const reminders = [
    {reminder_id: "remind-phone", id: "entry-1",
     remind_at: now + 3600, role: "you",
     text: "call mum", device: "phone-tag-1",
     label: "Forged Name"},
    {reminder_id: "remind-legacy", id: "entry-2",
     remind_at: now + 7200, role: "devon",
     text: "old reminder"},
    {reminder_id: "remind-gone", id: "entry-3",
     remind_at: now + 10800, deleted: true,
     device: "phone-tag-1"}];
  const pend = p.pending(sched, reminders, 0, [],
    [], now * 1000, "", "all", false, [], [],
    presence);
  const pendSearch = p.pending(sched, reminders, 0,
    [], [], now * 1000, "phone", "all", false, [],
    [], presence);
  return {
    slabels: p.sclean(sched).map(function (i) {
      return p.slabel(i, now * 1000, presence); }),
    sclean: p.sclean(sched),
    ssearched: p.sfilter(sched, "phone", "all",
      now * 1000, presence).items.map(
        function (i) { return i.id; }),
    rlabels: p.rclean(reminders).map(function (i) {
      return p.rlabel(i, now * 1000, presence); }),
    rclean: p.rclean(reminders),
    rsearched: p.rfilter(reminders, 0, "phone",
      "all", "all", [], presence).items.map(
        function (i) { return i.reminder_id; }),
    pendingLabels: pend.items.map(p.prow),
    pendingSearched: pendSearch.items.map(
      function (r) { return r.kind + ":" + r.id; })
  };
});
process.stdout.write(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        web, console = json.loads(result.stdout)
        self.assertEqual(web, console)
        self.assertNotIn("secretplace",
                         json.dumps(web))
        self.assertNotIn("Forged", json.dumps(web))
        self.assertIn("set on My Phone",
                      web["slabels"][0])
        for label in web["slabels"][1:]:
            self.assertNotIn("set on", label)
        self.assertEqual(web["ssearched"],
                         ["sched-phone"])
        self.assertEqual(
            web["sclean"][0]["device"], "phone-tag-1")
        self.assertNotIn("label", web["sclean"][0])
        self.assertNotIn("device", web["sclean"][3])
        self.assertIn("set on My Phone",
                      web["rlabels"][0])
        self.assertNotIn("set on", web["rlabels"][1])
        self.assertIn("message was deleted",
                      web["rlabels"][2])
        self.assertIn("set on My Phone",
                      web["rlabels"][2])
        self.assertEqual(
            sorted(web["rsearched"]),
            ["remind-gone", "remind-phone"])
        self.assertEqual(
            web["rclean"][0]["device"], "phone-tag-1")
        self.assertNotIn("label", web["rclean"][0])
        self.assertTrue(any(
            "set on My Phone" in label
            for label in web["pendingLabels"]),
            web["pendingLabels"])
        self.assertEqual(
            sorted(web["pendingSearched"]),
            ["reminder:remind-gone",
             "reminder:remind-phone",
             "scheduled:sched-phone"])

    def _started(self, **kw):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=TOKEN, **kw)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def test_server_tag_kept_junk_stripped(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(
                transcript_dir=tmp)
            now = time.time()
            status, payload = adapter.schedule_message(
                "ship it", now + 3600,
                device="phone-tag-1")
            self.assertEqual(status, 200)
            item = payload["scheduled_item"]
            self.assertEqual(item["device"],
                             "phone-tag-1")
            status, payload = adapter.schedule_message(
                "junk tag", now + 7200,
                device="me@secretplace.example")
            self.assertEqual(status, 200)
            self.assertNotIn(
                "secretplace", json.dumps(payload))
            self.assertNotIn(
                "device", payload["scheduled_item"])
            entry = adapter.record_transcript(
                "you", "call mum")
            status, payload = adapter.add_reminder(
                entry["id"], now + 3600,
                device="phone-tag-1")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["reminder"]["device"],
                "phone-tag-1")
            entry2 = adapter.record_transcript(
                "devon", "old reminder")
            status, payload = adapter.add_reminder(
                entry2["id"], now + 7200,
                device="me@secretplace.example")
            self.assertEqual(status, 200)
            self.assertNotIn(
                "secretplace", json.dumps(payload))
            self.assertNotIn(
                "device", payload["reminder"])
            # Reschedule/snooze keep the origin.
            sched_id = adapter.list_scheduled()[0]["id"]
            status, payload = \
                adapter.reschedule_scheduled(
                    sched_id, now + 9000)
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["scheduled_item"]["device"],
                "phone-tag-1")
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            kept = [i for i in again.list_scheduled()
                    if i["text"] == "ship it"][0]
            self.assertEqual(kept["device"],
                             "phone-tag-1")
            self.assertEqual(
                again.list_reminders()[0]["device"],
                "phone-tag-1")

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            for needle in (
                    "device:placeDevice()",
                    "device: placeDevice()",
                    "scheduledNameRender",
                    "reminderNameRender",
                    "presenceSynced"):
                if needle in source:
                    break
            else:
                self.fail(name + " wiring missing")
            self.assertIn("scheduledNameRender", source)
            self.assertIn("reminderNameRender", source)
        server = (ROOT / "nomorals/social/chat/"
                  "web.py").read_text()
        self.assertIn(
            'device=payload.get("device")', server)


if __name__ == "__main__":
    unittest.main()
