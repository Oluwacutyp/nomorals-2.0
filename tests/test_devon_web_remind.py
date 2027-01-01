"""Devon web remind-me on synced transcript entries.

Before: keep-for-later meant pins/saved — nothing ever
resurfaced a message at a chosen time. After: any synced
entry (yours or Devon's) carries a Remind button in both
UIs (in 1 hour / tomorrow 9am / custom); the reminder is
held server-side as entry id + due time only (bounded,
honest cap refusal, forged ids refuse, a deleted entry
cannot be newly reminded about, past/too-far times refuse
in words), rides every transcript sync as a snapshot
rebuilt from the current entry soonest-first, and can be
cancelled from the pending list. When due, Devon surfaces
a Devon-side transcript entry quoting the original
honestly (edited marked, deleted/aged-out wordless, late
labelled) exactly once across restart. Clear-everywhere
wipes pending reminders; a this-browser clear hides
reminders under its local floor.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import types
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
SECRET = "remind-test-secret"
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


class RemindHttpTests(unittest.TestCase):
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

    def _get(self, adapter, path, token=SECRET):
        return _http("GET",
                     f"http://127.0.0.1:{adapter.port}{path}",
                     None, {"X-Console-Token": token})

    def _send(self, adapter, text, **extra):
        status, raw = self._post(
            adapter, "/console/message",
            {"text": text, "session_id": "tab-1", **extra})
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def _remind(self, adapter, entry_id, remind_at, **extra):
        return self._post(adapter, "/console/reminders",
                          {"id": entry_id,
                           "remind_at": remind_at, **extra})

    def test_set_both_roles_soonest_first_syncs_cancels(self):
        adapter = self._started()
        self._send(adapter, "dentist tomorrow")
        now = time.time()
        # t-1 is yours, t-2 is Devon's reply — both remindable.
        status, raw = self._remind(adapter, "t-2", now + 2 * HOUR)
        self.assertEqual(status, 200, raw)
        status, raw = self._remind(adapter, "t-1", now + HOUR)
        self.assertEqual(status, 200, raw)
        reminders = adapter.transcript()["reminders"]
        # Soonest first, snapshots rebuilt from the entries.
        self.assertEqual([r["id"] for r in reminders],
                         ["t-1", "t-2"])
        self.assertEqual(reminders[0]["role"], "you")
        self.assertEqual(reminders[0]["text"],
                         "dentist tomorrow")
        self.assertEqual(reminders[1]["role"], "devon")
        self.assertEqual(reminders[1]["text"],
                         "reply to dentist tomorrow")
        self.assertTrue(all(
            r["reminder_id"].startswith("remind-")
            for r in reminders))
        # A device syncing from any cursor still gets them,
        # and the list route agrees.
        self.assertEqual(
            adapter.transcript(after=99)["reminders"],
            reminders)
        status, raw = self._get(adapter, "/console/reminders")
        self.assertEqual(status, 200, raw)
        self.assertEqual(json.loads(raw)["reminders"],
                         reminders)
        # Exact same entry + time answers the existing one.
        status, raw = self._remind(adapter, "t-1", now + HOUR)
        self.assertEqual(status, 200, raw)
        self.assertTrue(json.loads(raw)["already_set"])
        self.assertEqual(
            len(adapter.transcript()["reminders"]), 2)
        # Cancel one; re-cancel refuses honestly.
        rid = reminders[0]["reminder_id"]
        status, raw = self._post(
            adapter, "/console/reminders/cancel", {"id": rid})
        self.assertEqual(status, 200, raw)
        self.assertEqual(
            [r["id"] for r in json.loads(raw)["reminders"]],
            ["t-2"])
        status, raw = self._post(
            adapter, "/console/reminders/cancel", {"id": rid})
        self.assertEqual((status, json.loads(raw)["code"]),
                         (404, "reminder_unknown"))
        # Pins/saved are separate lists.
        self.assertEqual(adapter.transcript()["pins"], [])
        self.assertEqual(adapter.transcript()["saved"], [])

    def test_forged_invalid_deleted_time_and_cap_refusals(self):
        adapter = self._started()
        self._send(adapter, "one")
        self._send(adapter, "two")
        now = time.time()
        # Forged id refuses, nothing set.
        status, raw = self._remind(adapter, "t-999", now + HOUR)
        self.assertEqual((status, json.loads(raw)["code"]),
                         (404, "entry_unknown"))
        # Bad id shape / non-timestamp / bool time refuse.
        status, raw = self._remind(adapter, "bad id!", now + HOUR)
        self.assertEqual((status, json.loads(raw)["code"]),
                         (400, "invalid_entry_id"))
        for bad in ("tomorrow", True, None):
            status, raw = self._post(
                adapter, "/console/reminders",
                {"id": "t-1", "remind_at": bad})
            self.assertEqual((status, json.loads(raw)["code"]),
                             (400, "invalid_remind_at"))
        # Past and more-than-a-year refuse in words.
        status, raw = self._remind(adapter, "t-1", now - 60)
        self.assertEqual((status, json.loads(raw)["code"]),
                         (400, "remind_at_in_past"))
        status, raw = self._remind(
            adapter, "t-1", now + 400 * 24 * HOUR)
        self.assertEqual((status, json.loads(raw)["code"]),
                         (400, "remind_at_too_far"))
        # Bad token; credential in query refused, never echoed.
        status, _raw = self._post(
            adapter, "/console/reminders",
            {"id": "t-1", "remind_at": now + HOUR},
            token="wrong")
        self.assertEqual(status, 403)
        status, raw = _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            f"/console/reminders?token={SECRET}",
            {"id": "t-1", "remind_at": now + HOUR},
            {"X-Console-Token": SECRET})
        self.assertEqual(status, 403)
        self.assertNotIn(SECRET, raw.decode())
        self.assertEqual(adapter.transcript()["reminders"], [])
        # Client-claimed words never ride along.
        status, raw = self._remind(
            adapter, "t-1", now + HOUR,
            text="forged words", role="devon")
        self.assertEqual(status, 200, raw)
        item = json.loads(raw)["reminders"][0]
        self.assertEqual(item["text"], "one")
        self.assertEqual(item["role"], "you")
        # Deleted entry cannot be newly reminded about.
        self._post(adapter, "/console/transcript/delete",
                   {"id": "t-3"})
        status, raw = self._remind(adapter, "t-3", now + HOUR)
        self.assertEqual((status, json.loads(raw)["code"]),
                         (409, "entry_deleted"))
        # Cap refusal names the bound, drops nothing.
        with mock.patch.object(web_mod, "_MAX_REMINDERS", 1):
            status, raw = self._remind(
                adapter, "t-2", now + HOUR)
        self.assertEqual((status, json.loads(raw)["code"]),
                         (409, "reminder_limit_reached"))
        self.assertIn("at most 1", json.loads(raw)["error"])
        self.assertEqual(
            [r["id"] for r in adapter.transcript()["reminders"]],
            ["t-1"])

    def test_due_fires_devon_entry_quoting_original_once(self):
        adapter = self._started()
        self._send(adapter, "call the bank")
        now = time.time()
        status, raw = self._remind(adapter, "t-1", now + HOUR)
        self.assertEqual(status, 200, raw)
        rid = json.loads(raw)["reminder"]["reminder_id"]
        # Not due yet: nothing fires, reminder stays pending.
        self.assertEqual(
            adapter.fire_due_reminders(now=now + 60), 0)
        self.assertEqual(
            len(adapter.transcript()["reminders"]), 1)
        # Due: a Devon-side entry surfaces quoting the
        # original, pending list empties.
        self.assertEqual(
            adapter.fire_due_reminders(now=now + HOUR + 5), 1)
        entries = adapter.transcript()["entries"]
        fired = [e for e in entries if e["id"] == rid]
        self.assertEqual(len(fired), 1)
        self.assertEqual(fired[0]["role"], "devon")
        self.assertIn("⏰ Reminder", fired[0]["text"])
        self.assertIn("call the bank", fired[0]["text"])
        self.assertEqual(fired[0]["quote"]["id"], "t-1")
        self.assertEqual(fired[0]["quote"]["text"],
                         "call the bank")
        self.assertEqual(adapter.transcript()["reminders"], [])
        # Exactly once: firing again surfaces nothing new.
        self.assertEqual(
            adapter.fire_due_reminders(now=now + 2 * HOUR), 0)
        self.assertEqual(
            len([e for e in adapter.transcript()["entries"]
                 if e["id"] == rid]), 1)

    def test_edited_deleted_aged_out_and_late_honesty(self):
        adapter = self._started()
        self._send(adapter, "frist draft")
        now = time.time()
        self._remind(adapter, "t-1", now + HOUR)
        # Edit: pending snapshot shows current words marked
        # edited, and the fired entry quotes current words.
        self._post(adapter, "/console/transcript/edit",
                   {"id": "t-1", "text": "first draft"})
        item = adapter.transcript()["reminders"][0]
        self.assertEqual(item["text"], "first draft")
        self.assertTrue(item["edited"])
        adapter.fire_due_reminders(now=now + HOUR + 5)
        fired = [e for e in adapter.transcript()["entries"]
                 if e["text"].startswith("⏰")][0]
        self.assertIn("first draft", fired["text"])
        self.assertNotIn("frist", fired["text"])
        self.assertIn("edited since", fired["text"])
        # Deleted before due: wordless, no stale text.
        self._send(adapter, "secret plan")
        entries = adapter.transcript()["entries"]
        target = entries[-2]["id"]
        self._remind(adapter, target, now + HOUR)
        self._post(adapter, "/console/transcript/delete",
                   {"id": target})
        item = adapter.transcript()["reminders"][0]
        self.assertTrue(item["deleted"])
        self.assertNotIn("text", item)
        adapter.fire_due_reminders(now=now + HOUR + 5)
        fired = [e for e in adapter.transcript()["entries"]
                 if e["text"].startswith("⏰")][-1]
        self.assertIn("was deleted", fired["text"])
        self.assertNotIn("secret plan", fired["text"])
        self.assertTrue(fired["quote"]["deleted"])
        # Aged out before due + fired late: wordless and
        # labelled late, never silently dropped.
        self._send(adapter, "old note")
        entries = adapter.transcript()["entries"]
        target = entries[-2]["id"]
        self._remind(adapter, target, now + HOUR)
        with mock.patch.object(
                web_mod, "_TRANSCRIPT_MAX_ENTRIES", 4):
            for i in range(4):
                self._send(adapter, f"filler {i}")
        item = adapter.transcript()["reminders"][0]
        self.assertTrue(item["unavailable"])
        self.assertNotIn("text", item)
        adapter.fire_due_reminders(now=now + 3 * HOUR)
        fired = [e for e in adapter.transcript()["entries"]
                 if e["text"].startswith("⏰")][-1]
        self.assertIn("no longer in the synced transcript",
                      fired["text"])
        self.assertIn("fired late", fired["text"])
        self.assertNotIn("old note", fired["text"])
        self.assertTrue(fired["quote"]["unresolved"])

    def test_persistence_restart_ids_only_exactly_once_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            self._send(adapter, "survive restart")
            now = time.time()
            status, raw = self._remind(
                adapter, "t-2", now + HOUR)
            self.assertEqual(status, 200, raw)
            rid = json.loads(raw)["reminder"]["reminder_id"]
            adapter.stop()
            # On disk the reminder store is ids + times only.
            disk = json.loads(
                (pathlib.Path(tmp) / "reminders.json")
                .read_text())
            self.assertEqual(len(disk["reminders"]), 1)
            self.assertEqual(
                set(disk["reminders"][0]),
                {"reminder_id", "id", "seq", "remind_at",
                 "created_ts"})
            self.assertNotIn("survive restart",
                             json.dumps(disk))
            again = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET,
                               transcript_dir=tmp)
            reminders = again.transcript()["reminders"]
            self.assertEqual([r["id"] for r in reminders],
                             ["t-2"])
            self.assertEqual(reminders[0]["text"],
                             "reply to survive restart")
            # Due after restart fires once; a second adapter
            # over the same store does not re-fire it.
            self.assertEqual(
                again.fire_due_reminders(now=now + HOUR + 5), 1)
            third = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET,
                               transcript_dir=tmp)
            self.assertEqual(third.transcript()["reminders"],
                             [])
            self.assertEqual(
                third.fire_due_reminders(now=now + 2 * HOUR), 0)
            self.assertEqual(
                len([e for e in third.transcript()["entries"]
                     if e["id"] == rid]), 1)
            # Clear-everywhere wipes pending reminders.
            third.record_transcript("you", "another")
            entry_id = third.transcript()["entries"][-1]["id"]
            status, _payload = third.add_reminder(
                entry_id, now + HOUR)
            self.assertEqual(status, 200)
            third.clear_transcript()
            self.assertEqual(third.transcript()["reminders"],
                             [])
            fourth = WebAdapter(host="127.0.0.1", port=0,
                                token=SECRET,
                                transcript_dir=tmp)
            self.assertEqual(fourth.transcript()["reminders"],
                             [])


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_known_fields(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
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
            {"id": "t-1", "remind_at": now + HOUR,
             "text": "forged", "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["reminders"][0]["text"],
                         "seed")
        rid = payload["reminder"]["reminder_id"]
        status, payload = api.dispatch(
            "POST", "/console/reminders",
            {"id": "t-1", "remind_at": "tomorrow"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_remind_at"))
        # Non-owner refused pre-upstream on every route.
        for method, path, body in (
                ("GET", "/console/reminders", {}),
                ("POST", "/console/reminders",
                 {"id": "t-1", "remind_at": now + HOUR}),
                ("POST", "/console/reminders/cancel",
                 {"id": rid})):
            status, _payload = api.dispatch(
                method, path, body, {},
                principal=DEFAULT_PRINCIPAL)
            self.assertEqual(status, 403, (method, path))
        self.assertEqual(
            [r["id"] for r in adapter.transcript()["reminders"]],
            ["t-1"])
        # Reminders ride the bridge transcript read too.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {}, {"after": "0"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            [r["id"] for r in payload["reminders"]], ["t-1"])
        # Owner cancel crosses the bridge.
        status, payload = api.dispatch(
            "POST", "/console/reminders/cancel",
            {"id": rid}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["reminders"], [])


class UiLogicTests(unittest.TestCase):
    def _extract(self, source, marker):
        m = re.search(
            r"/\* " + marker + r":start.*?/\* " + marker +
            r":end \*/", source, re.S)
        self.assertIsNotNone(m, marker)
        return m.group(0)

    def test_pure_logic_both_uis_identical_and_node(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        block_app = self._extract(JS, "remind")
        block_con = self._extract(web_mod._CONSOLE_PAGE, "remind")
        self.assertEqual(block_app, block_con)
        script = block_app + """
const assert = require("assert");
assert.strictEqual(canRemindEntry({id:"t-1",role:"devon"}), true);
assert.strictEqual(canRemindEntry({id:"t-1",deleted:true}), false);
assert.strictEqual(canRemindEntry(
  {id:"t-1",undelivered:true}), false);
assert.strictEqual(canRemindEntry({id:"t-1",queued:true}), false);
assert.strictEqual(canRemindEntry({role:"you"}), false);
const now = 1700000000000;
let reminders = cleanReminders([
  {reminder_id:"remind-b",id:"t-2",role:"devon",
   text:"later",seq:2,remind_at:now/1000 + 7200},
  {reminder_id:"remind-a",id:"t-1",role:"you",
   text:"hello",seq:1,remind_at:now/1000 + 3600},
  {reminder_id:"remind-a",id:"t-1",role:"you",
   text:"dupe",seq:1,remind_at:now/1000 + 3600},
  {reminder_id:"remind-c",id:"t-3",deleted:true,seq:3,
   remind_at:now/1000 + 60},
  {reminder_id:"remind-d",id:"t-4",unavailable:true,seq:4,
   remind_at:now/1000 + 120},
  {reminder_id:"bad id!",id:"t-5",role:"you",text:"x",
   remind_at:now/1000 + 60},
  {reminder_id:"remind-e",id:"t-6",role:"mallory",text:"x",
   remind_at:now/1000 + 60},
  {reminder_id:"remind-f",id:"t-7",role:"user",text:"",
   attachment_name:"a.png",seq:7,remind_at:now/1000 + 180},
  {reminder_id:"remind-g",id:"t-8",role:"you",
   text:"line one\\nline two",seq:8,edited:true,
   remind_at:now/1000 + 240,path:"/secret",token:"nope"},
  {reminder_id:"remind-h",id:"t-9",role:"you",text:"x"},
]);
assert.deepStrictEqual(reminders.map(r => r.reminder_id),
  ["remind-c","remind-d","remind-f","remind-g",
   "remind-a","remind-b"]);
assert.strictEqual(reminderLabel(reminders[4], now),
  "⏰ in 1 hour · you: hello");
assert.strictEqual(reminderLabel(reminders[0], now),
  "⏰ in 1 minute · message was deleted");
assert.strictEqual(reminderLabel(reminders[1], now),
  "⏰ in 2 minutes · message is no longer in the " +
  "synced transcript");
assert.strictEqual(reminderLabel(reminders[2], now),
  "⏰ in 3 minutes · you: [a.png]");
assert.strictEqual(reminderLabel(reminders[3], now),
  "⏰ in 4 minutes · you: line one line two (edited)");
assert.strictEqual("path" in reminders[3], false);
assert.strictEqual("token" in reminders[3], false);
assert.deepStrictEqual(
  visibleReminders(reminders, 2).map(r => r.reminder_id),
  ["remind-c","remind-d","remind-f","remind-g"]);
assert.strictEqual(reminderToggleLabel(3, false),
  "Reminders (3) — show");
assert.strictEqual(reminderToggleLabel(0, true),
  "Reminders (0) — hide");
assert.strictEqual(remindValidate(now + 3600000, now).ok, true);
assert.strictEqual(remindValidate(now - 1, now).ok, false);
assert.strictEqual(remindValidate(NaN, now).ok, false);
assert.strictEqual(
  remindValidate(now + 400*24*3600000, now).ok, false);
assert.strictEqual(remindPresetAt("1h", now), now + 3600000);
const tom = new Date(remindPresetAt("tomorrow", now));
assert.strictEqual(tom.getHours(), 9);
assert.strictEqual(tom.getMinutes(), 0);
assert.ok(tom.getTime() > now);
assert.ok(isNaN(remindPresetAt("whenever", now)));
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("/console/reminders", source)
            self.assertIn("/console/reminders/cancel", source)
            self.assertIn("reminderLabel(item,", source)
            self.assertIn("visibleReminders(", source)
            self.assertIn("canRemindEntry", source)
            self.assertIn("renderReminders()", source)
            self.assertIn("reminderToggleLabel(", source)
            self.assertIn("remindPresetAt(", source)
            self.assertIn("openRemindChooser", source)
        self.assertIn("chat-remind-bar", JS)
        self.assertIn("chat-remind-toggle", JS)
        self.assertIn("chat-remind-chooser", JS)
        index = (ROOT / "web/vercel/index.html").read_text()
        self.assertIn("chat-remind-bar", index)
        self.assertIn("chat-remind-toggle", index)
        self.assertIn("chat-remind-chooser", index)
        self.assertIn('id="remindbar"', web_mod._CONSOLE_PAGE)
        self.assertIn('id="remindtoggle"',
                      web_mod._CONSOLE_PAGE)
        self.assertIn('id="remindchooser"',
                      web_mod._CONSOLE_PAGE)

    def test_console_page_script_parses(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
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
