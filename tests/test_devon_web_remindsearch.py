"""Devon web reminders search/filter + snooze.

Before: the Reminders panel listed every pending reminder
with no search/sender/media filter, no retained/outside
scope words, and no way to move a due time — cancel and
re-set was the only route, losing the reminder identity.

After: both UIs search pending reminder text/attachment
name/kind and filter by sender and media, composing
together, with jump/cancel unchanged and honest
retained-vs-outside scope. Each row also carries Snooze
+1h (due time pushed an hour later) and Snooze tomorrow
9am, moving the same reminder server-side (ids+times
only, owner-only on both routes, past/too-far/forged/
duplicate/firing refusals change nothing). Identical
pure logic both UIs; textContent-only status/labels.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
SECRET = "remindsearch-test-secret"
HOUR = 3600.0


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class SnoozeHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, **kw)

        def handler(message):
            adapter.send(message.chat, "reply to " + message.text)

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _post(self, adapter, path, body, token=SECRET):
        return _http("POST",
                     f"http://127.0.0.1:{adapter.port}{path}",
                     body, {"X-Console-Token": token})

    def test_snooze_moves_same_reminder_and_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            status, raw = self._post(
                adapter, "/console/message",
                {"text": "dentist", "session_id": "tab-1"})
            self.assertEqual(status, 200, raw)
            now = time.time()
            for entry, at in (("t-1", now + HOUR),
                              ("t-1", now + 3 * HOUR),
                              ("t-2", now + 2 * HOUR)):
                status, raw = self._post(
                    adapter, "/console/reminders",
                    {"id": entry, "remind_at": at})
                self.assertEqual(status, 200, raw)
            reminders = adapter.transcript()["reminders"]
            rid = reminders[0]["reminder_id"]
            # Snooze +1h from due: same id, re-sorted, and
            # the on-disk store stays ids + times only.
            status, raw = self._post(
                adapter, "/console/reminders/snooze",
                {"id": rid, "remind_at": now + 4 * HOUR,
                 "text": "forged words", "role": "devon"})
            self.assertEqual(status, 200, raw)
            moved = json.loads(raw)["reminders"]
            self.assertEqual(
                [r["reminder_id"] for r in moved],
                [reminders[1]["reminder_id"],
                 reminders[2]["reminder_id"], rid])
            self.assertEqual(moved[-1]["remind_at"],
                             now + 4 * HOUR)
            self.assertEqual(moved[-1]["text"], "dentist")
            disk = json.loads(
                (pathlib.Path(tmp) / "reminders.json")
                .read_text())
            self.assertNotIn("dentist", json.dumps(disk))
            self.assertNotIn("forged", json.dumps(disk))
            # Same time again answers already_set, no dup.
            status, raw = self._post(
                adapter, "/console/reminders/snooze",
                {"id": rid, "remind_at": now + 4 * HOUR})
            self.assertEqual(status, 200, raw)
            self.assertTrue(json.loads(raw)["already_set"])
            # Refusals change nothing.
            cases = (
                ({"id": rid, "remind_at": now - HOUR},
                 400, "remind_at_in_past"),
                ({"id": rid,
                  "remind_at": now + 400 * 24 * HOUR},
                 400, "remind_at_too_far"),
                ({"id": rid, "remind_at": "tomorrow"},
                 400, "invalid_remind_at"),
                ({"id": "bad id!", "remind_at": now + HOUR},
                 400, "invalid_reminder_id"),
                ({"id": "remind-forged",
                  "remind_at": now + 5 * HOUR},
                 404, "reminder_unknown"),
                # t-1 already has one at now+3h.
                ({"id": rid, "remind_at": now + 3 * HOUR},
                 409, "reminder_already_set"),
            )
            for body, want_status, want_code in cases:
                status, raw = self._post(
                    adapter, "/console/reminders/snooze", body)
                self.assertEqual(
                    (status, json.loads(raw)["code"]),
                    (want_status, want_code), body)
            self.assertEqual(
                adapter.transcript()["reminders"], moved)
            # Bad token and query token refuse, value hidden.
            status, _raw = self._post(
                adapter, "/console/reminders/snooze",
                {"id": rid, "remind_at": now + 5 * HOUR},
                token="wrong")
            self.assertEqual(status, 403)
            status, raw = _http(
                "POST",
                f"http://127.0.0.1:{adapter.port}"
                f"/console/reminders/snooze?token={SECRET}",
                {"id": rid, "remind_at": now + 5 * HOUR},
                {"X-Console-Token": SECRET})
            self.assertEqual(status, 403)
            self.assertNotIn(SECRET.encode(), raw)
            # It does not fire at the old time; it fires
            # once at the snoozed time after a restart.
            self.assertEqual(
                adapter.fire_due_reminders(
                    now=now + HOUR + 5), 0)
            adapter.stop()
            again = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET,
                               transcript_dir=tmp)
            self.assertEqual(
                [r["reminder_id"] for r in
                 again.transcript()["reminders"]],
                [r["reminder_id"] for r in moved])
            self.assertEqual(
                again.fire_due_reminders(
                    now=now + 4 * HOUR + 5), 3)
            self.assertEqual(
                again.fire_due_reminders(
                    now=now + 5 * HOUR), 0)
            self.assertEqual(
                len([e for e in again.transcript()["entries"]
                     if e["id"] == rid]), 1)

    def test_bridge_owner_only_and_known_fields(self):
        adapter = self._started()
        api = APIServer(
            types.SimpleNamespace(), token="api-secret",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=SECRET)
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "seed", "session_id": "tab-1"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        now = time.time()
        status, payload = api.dispatch(
            "POST", "/console/reminders",
            {"id": "t-1", "remind_at": now + HOUR}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        rid = payload["reminder"]["reminder_id"]
        # Non-owner refused pre-upstream.
        status, _payload = api.dispatch(
            "POST", "/console/reminders/snooze",
            {"id": rid, "remind_at": now + 2 * HOUR}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(
            adapter.transcript()["reminders"][0]["remind_at"],
            now + HOUR)
        # Owner snooze crosses; smuggled fields dropped.
        status, payload = api.dispatch(
            "POST", "/console/reminders/snooze",
            {"id": rid, "remind_at": now + 2 * HOUR,
             "text": "forged", "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["reminders"][0]["remind_at"],
                         now + 2 * HOUR)
        self.assertEqual(payload["reminders"][0]["text"],
                         "seed")
        status, payload = api.dispatch(
            "POST", "/console/reminders/snooze",
            {"id": rid, "remind_at": "tomorrow"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_remind_at"))


@unittest.skipUnless(shutil.which("node"), "node required")
class RemindSearchLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/",
            source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const now = 1700000000000;
const items = [
  {reminder_id: "remind-clear", id: "r-clear", seq: 2,
   role: "you", text: "cleared reminder words",
   remind_at: now / 1000 + 60},
  {reminder_id: "remind-1", id: "r-1", seq: 4,
   role: "you", text: "ship the Cat plan",
   remind_at: now / 1000 + 3600},
  {reminder_id: "remind-2", id: "r-2", seq: 5,
   role: "devon", text: "cat photo",
   attachment_name: "cat.png", attachment_kind: "image",
   attachment_count: 1, remind_at: now / 1000 + 7200},
  {reminder_id: "remind-3", id: "r-3", seq: 6,
   role: "devon", text: "", attachment_kind: "voice",
   attachment_count: 1, remind_at: now / 1000 + 10800},
  {reminder_id: "remind-4", id: "r-4", seq: 7,
   role: "you", text: "plain note", edited: true,
   remind_at: now / 1000 + 14400},
  {reminder_id: "remind-gone", id: "r-gone", seq: 8,
   deleted: true, text: "gone reminder words",
   remind_at: now / 1000 + 18000},
  {reminder_id: "remind-aged", id: "r-aged", seq: 9,
   unavailable: true, remind_at: now / 1000 + 21600},
  {reminder_id: "remind-x", id: "r-x", seq: 10,
   role: "system", text: "forged reminder words",
   remind_at: now / 1000 + 25200},
  {reminder_id: "remind-smuggle", id: "r-smuggle",
   seq: 11, role: "devon", text: "safe words",
   attachment_kind: "evil", attachment_count: 99,
   token: "secret-value", remind_at: now / 1000 + 28800},
];
const retained = ["r-1", "r-2", "r-gone"];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {filterReminders, reminderSearchHeader," +
    " reminderLabel, cleanReminders, snoozeReminderAt};")();
  const all = fns.filterReminders(items, 3, "", "all",
    "all", retained);
  const cat = fns.filterReminders(items, 3, "CAT", "all",
    "all", retained);
  const mine = fns.filterReminders(items, 3, "", "you",
    "all", retained);
  const devonMedia = fns.filterReminders(items, 3, "",
    "devon", "with", retained);
  const noMedia = fns.filterReminders(items, 3, "", "all",
    "without", retained);
  const outside = fns.filterReminders(items, 3, "outside",
    "all", "all", retained);
  const none = fns.filterReminders(items, 3, "zzz", "all",
    "all", retained);
  const empty = fns.filterReminders([], 0, "", "all",
    "all", []);
  const due = items[1];
  const overdue = {reminder_id: "remind-old", id: "r-old",
    role: "you", text: "old", remind_at: now / 1000 - 7200};
  const tomorrow = fns.snoozeReminderAt("tomorrow", due, now);
  const tomDate = new Date(tomorrow);
  return {all: all, cat: cat, mine: mine,
    devonMedia: devonMedia, noMedia: noMedia,
    outside: outside, none: none, empty: empty,
    header: fns.reminderSearchHeader(all),
    catHeader: fns.reminderSearchHeader(cat),
    devonMediaHeader: fns.reminderSearchHeader(devonMedia),
    noneHeader: fns.reminderSearchHeader(none),
    emptyHeader: fns.reminderSearchHeader(empty),
    labels: all.items.map((i) => fns.reminderLabel(i, now)),
    cleaned: fns.cleanReminders(items),
    snooze1h: fns.snoozeReminderAt("1h", due, now),
    snoozeOverdue: fns.snoozeReminderAt("1h", overdue, now),
    snoozeBad: String(fns.snoozeReminderAt("whenever",
      due, now)),
    snoozeForged: String(fns.snoozeReminderAt("1h",
      {reminder_id: "bad id!"}, now)),
    tomorrowHours: tomDate.getHours(),
    tomorrowMinutes: tomDate.getMinutes(),
    tomorrowAfterNow: tomorrow > now};
});
console.log(JSON.stringify(out));
"""
        blocks = [self._extract(JS, "remind"),
                  self._extract(web_mod._CONSOLE_PAGE,
                                "remind")]
        self.assertEqual(blocks[0], blocks[1])
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["all"]["total"], 7)
        self.assertEqual(r["all"]["retained"], 3)
        self.assertEqual(r["all"]["outside"], 4)
        self.assertEqual(r["all"]["unknown"], 2)
        blob = json.dumps({k: v for k, v in r.items()
                           if k != "cleaned"})
        for bad in ("cleared reminder words",
                    "gone reminder words",
                    "forged reminder words", "secret-value",
                    "evil"):
            self.assertNotIn(bad, blob)
        self.assertEqual(
            [i["id"] for i in r["cat"]["items"]],
            ["r-1", "r-2"])
        self.assertEqual(
            [i["id"] for i in r["mine"]["items"]],
            ["r-1", "r-4"])
        self.assertEqual(
            [i["id"] for i in r["devonMedia"]["items"]],
            ["r-2", "r-3"])
        self.assertEqual(
            [i["id"] for i in r["noMedia"]["items"]],
            ["r-1", "r-4", "r-smuggle"])
        self.assertTrue(all(
            not i["retained"]
            for i in r["outside"]["items"]))
        self.assertEqual(r["none"]["items"], [])
        self.assertTrue(any("[image: cat.png]" in label
                            for label in r["labels"]))
        self.assertTrue(any("[voice]" in label
                            for label in r["labels"]))
        smuggle = [i for i in r["cleaned"]
                   if i["id"] == "r-smuggle"][0]
        self.assertNotIn("attachment_kind", smuggle)
        self.assertNotIn("attachment_count", smuggle)
        self.assertIn("synced from Devon", r["header"])
        self.assertIn("3 in this browser's retained window",
                      r["header"])
        self.assertIn("4 outside it", r["header"])
        self.assertIn("still set", r["header"])
        self.assertIn("Snooze +1h", r["header"])
        self.assertIn('Showing 2 matching "cat"',
                      r["catHeader"])
        self.assertIn("from Devon, with media",
                      r["devonMediaHeader"])
        self.assertIn("no sender or media details",
                      r["devonMediaHeader"])
        self.assertIn("No pending reminder matches",
                      r["noneHeader"])
        self.assertIn("No reminders pending yet",
                      r["emptyHeader"])
        # Snooze +1h pushes the due time; overdue pushes
        # from now; tomorrow is 9am; junk is NaN.
        self.assertEqual(r["snooze1h"],
                         1700000000000 + 7200000)
        self.assertEqual(r["snoozeOverdue"],
                         1700000000000 + 3600000)
        self.assertEqual(r["snoozeBad"], "NaN")
        self.assertEqual(r["snoozeForged"], "NaN")
        self.assertEqual(r["tomorrowHours"], 9)
        self.assertEqual(r["tomorrowMinutes"], 0)
        self.assertTrue(r["tomorrowAfterNow"])

    def test_wiring_both_uis(self):
        for needle in ('id="chat-remind-filters"',
                       'id="chat-remind-search"',
                       'id="chat-remind-role"',
                       'id="chat-remind-media"',
                       'id="chat-remind-status"'):
            self.assertIn(needle, HTML)
        self.assertIn("filterReminders(chatReminders,",
                      JS)
        self.assertIn("reminderSearchHeader(panel)", JS)
        self.assertIn("/console/reminders/snooze", JS)
        self.assertIn("Snooze +1h", JS)
        self.assertIn("Snooze tomorrow 9am", JS)
        self.assertIn("outside this browser's retained "
                      "window", JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="remindfilters"',
                       'id="remindsearch"',
                       'id="remindrole"',
                       'id="remindmedia"',
                       'id="remindstatus"'):
            self.assertIn(needle, page)
        self.assertIn("filterReminders(reminderList,syncFloor",
                      page)
        self.assertIn("reminderSearchHeader(panel)", page)
        self.assertIn("/console/reminders/snooze", page)
        self.assertIn("Snooze +1h", page)
        self.assertNotIn(
            'chat-remind-status").innerHTML', JS)
        self.assertNotIn('remindstatus").innerHTML', page)


if __name__ == "__main__":
    unittest.main()
