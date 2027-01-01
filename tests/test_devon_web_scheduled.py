"""Devon web scheduled send.

Before: neither UI could hold a message for later - Send
now or keep a draft and remember. After: composer text can
be scheduled for a chosen future time in both UIs, held in
a server-side persisted store, listed and cancellable, and
fired through the same runtime intake exactly once (the
scheduled id doubles as the delivered dedupe client_id, so
a restart neither loses nor duplicates it). Overdue items
(bot down at their time) fire late, labelled with lateness.
Text-only honestly: attachment bytes live under a 1h media
TTL and would expire first, so attachments refuse in words.
Bad times (past, >1 year, non-timestamp) refuse in words.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
SERVER = (ROOT / "nomorals/api/server.py").read_text()
SECRET = "sched-test-secret"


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


@unittest.skipUnless(shutil.which("node"), "node required")
class ScheduledLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* scheduled:start.*?/\* scheduled:end \*/",
            source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(self._extract(JS),
                         self._extract(CONSOLE),
                         "pure scheduled block must be identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {scheduledValidate, scheduledWhenText," +
    " scheduledCleanList, scheduledLabel};")();
  const now = 1700000000000;
  return {
    ok: f.scheduledValidate("hi", now + 3600000, now, 0),
    empty: f.scheduledValidate("  ", now + 3600000, now, 0),
    past: f.scheduledValidate("hi", now - 1000, now, 0),
    soon: f.scheduledValidate("hi", now + 2000, now, 0),
    far: f.scheduledValidate(
      "hi", now + 400 * 86400000, now, 0),
    nan: f.scheduledValidate("hi", NaN, now, 0),
    attach: f.scheduledValidate(
      "hi", now + 3600000, now, 2),
    when: [
      f.scheduledWhenText(now - 5000, now),
      f.scheduledWhenText(now + 30000, now),
      f.scheduledWhenText(now + 5 * 60000, now),
      f.scheduledWhenText(now + 2 * 3600000, now),
      f.scheduledWhenText(now + 3 * 86400000, now)],
    cleaned: f.scheduledCleanList([
      {id: "sched-b", text: "later", send_at: 200},
      {id: "sched-a", text: "sooner", send_at: 100},
      {id: "sched-a", text: "dupe", send_at: 50},
      {id: "bad id!", text: "x", send_at: 10},
      {id: "sched-c", text: "", send_at: 10},
      {id: "sched-d", text: "x", send_at: "soon"},
      null, "junk",
      {id: "sched-e", text: "x".repeat(30000),
       send_at: 300, token: "smuggled"}]),
    label: f.scheduledLabel(
      {text: "hello   there\\nworld", send_at: now / 1000 + 300},
      now),
  };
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
        self.assertTrue(r["ok"]["ok"])
        for key in ("empty", "past", "soon", "far", "nan",
                    "attach"):
            self.assertFalse(r[key]["ok"], key)
            self.assertIn("Nothing was scheduled",
                          r[key]["error"], key)
        self.assertIn("text-only", r["attach"]["error"])
        self.assertIn("past", r["past"]["error"])
        self.assertIn("year", r["far"]["error"])
        self.assertEqual(r["when"], [
            "overdue - sends as soon as Devon is running",
            "in under a minute", "in 5 minutes",
            "in 2 hours", "in 3 days"])
        self.assertEqual(
            [i["id"] for i in r["cleaned"]],
            ["sched-a", "sched-b", "sched-e"])
        self.assertEqual(len(r["cleaned"][2]["text"]), 20000)
        self.assertNotIn("token", r["cleaned"][2])
        self.assertEqual(r["label"],
                         "in 5 minutes - hello there world")


class ScheduledStoreTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(host="127.0.0.1", port=0,
                          token=SECRET, transcript_dir=tmp,
                          media_dir=tmp)

    def test_fire_exactly_once_late_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            adapter = self._adapter(tmp)
            seen = []
            adapter._handler = seen.append
            status, result = adapter.schedule_message(
                "hello later", now + 60, now=now)
            self.assertEqual(status, 200, result)
            sched_id = result["scheduled_item"]["id"]
            # Not due yet; nothing fires early.
            self.assertEqual(
                adapter.fire_due_scheduled(now + 10), 0)
            self.assertEqual(seen, [])
            # Restart: pending survives in the persisted store.
            adapter2 = self._adapter(tmp)
            self.assertEqual(
                [i["id"] for i in adapter2.list_scheduled()],
                [sched_id])
            seen2 = []
            adapter2._handler = seen2.append
            # Overdue by a minute: fires late, labelled once.
            self.assertEqual(
                adapter2.fire_due_scheduled(now + 120), 1)
            self.assertEqual(len(seen2), 1)
            self.assertEqual(seen2[0].text, "hello later")
            self.assertEqual(
                seen2[0].meta["web_client_id"], sched_id)
            self.assertAlmostEqual(
                seen2[0].meta["scheduled_late_seconds"], 60,
                delta=1)
            self.assertEqual(adapter2.list_scheduled(), [])
            self.assertEqual(
                adapter2.fire_due_scheduled(now + 180), 0)
            self.assertEqual(len(seen2), 1)
            # Owner entry recorded for sync.
            entries = adapter2.transcript()["entries"]
            self.assertEqual(entries[-1]["text"], "hello later")
            self.assertEqual(entries[-1]["role"], "you")

    def test_crash_after_delivery_never_redelivers(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            adapter = self._adapter(tmp)
            seen = []
            adapter._handler = seen.append
            status, result = adapter.schedule_message(
                "once only", now + 60, now=now)
            self.assertEqual(status, 200)
            sched_id = result["scheduled_item"]["id"]
            # Simulate crash after record+deliver but before
            # the scheduled removal persisted.
            entry = adapter.record_transcript("you", "once only")
            adapter.remember_delivered(sched_id, entry, [], None)
            self.assertEqual(
                adapter.fire_due_scheduled(now + 120), 0)
            self.assertEqual(seen, [])
            self.assertEqual(adapter.list_scheduled(), [])

    def test_bad_times_cap_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            adapter = self._adapter(tmp)
            for text, when, code in (
                    ("", now + 60, "text_required"),
                    ("x", now - 5, "send_at_in_past"),
                    ("x", now + 400 * 86400, "send_at_too_far"),
                    ("x", float("nan"), "invalid_send_at"),
                    ("x", float("inf"), "invalid_send_at")):
                status, result = adapter.schedule_message(
                    text, when, now=now)
                self.assertEqual(status, 400, result)
                self.assertEqual(result["code"], code)
                self.assertIn("nothing was scheduled",
                              result["error"])
            self.assertEqual(adapter.list_scheduled(), [])
            status, result = adapter.schedule_message(
                "cancel me", now + 3600, now=now)
            sched_id = result["scheduled_item"]["id"]
            status, _ = adapter.cancel_scheduled(sched_id)
            self.assertEqual(status, 200)
            status, result = adapter.cancel_scheduled(sched_id)
            self.assertEqual(status, 404)
            self.assertIn("already", result["error"])
            # No handler yet: due items stay pending, not lost.
            adapter.schedule_message("waiting", now + 60,
                                     now=now)
            self.assertEqual(
                adapter.fire_due_scheduled(now + 120), 0)
            self.assertEqual(len(adapter.list_scheduled()), 1)


class ScheduledHttpTests(unittest.TestCase):
    def _started(self, tmp):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, transcript_dir=tmp,
                             media_dir=tmp)
        self.seen = []
        self.assertTrue(adapter.start(self.seen.append))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def test_routes_owner_only_and_honest_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(tmp)
            base = f"http://127.0.0.1:{adapter.port}"
            auth = {"X-Console-Token": SECRET}
            now = time.time()
            # No token / query token refused.
            status, _ = _http("GET", base + "/console/scheduled")
            self.assertEqual(status, 403)
            status, _ = _http(
                "GET",
                base + f"/console/scheduled?token={SECRET}")
            self.assertEqual(status, 403)
            # Schedule, list, cancel.
            status, raw = _http(
                "POST", base + "/console/scheduled",
                {"text": "later words", "send_at": now + 3600,
                 "person_id": "smuggled"}, auth)
            self.assertEqual(status, 200, raw)
            item = json.loads(raw)["scheduled_item"]
            self.assertNotIn("person_id", item)
            status, raw = _http(
                "GET", base + "/console/scheduled", None, auth)
            self.assertEqual(status, 200, raw)
            self.assertEqual(
                [i["text"] for i in
                 json.loads(raw)["scheduled"]],
                ["later words"])
            # Honest refusals schedule nothing.
            for body, code in (
                    ({"text": "x", "send_at": now - 5},
                     "send_at_in_past"),
                    ({"text": "x", "send_at": "tomorrow"},
                     "invalid_send_at"),
                    ({"text": "x", "send_at": now + 3600,
                      "attachments": [{"name": "a.png"}]},
                     "scheduled_text_only"),
                    ({"text": " ", "send_at": now + 3600},
                     "text_required"),
                    ({"text": "x", "send_at": now + 3600,
                      "reply_to": "t-9999"},
                     "reply_target_unknown")):
                status, raw = _http(
                    "POST", base + "/console/scheduled",
                    body, auth)
                self.assertEqual(status, 400, raw)
                self.assertEqual(json.loads(raw)["code"], code)
            self.assertEqual(len(adapter.list_scheduled()), 1)
            status, raw = _http(
                "POST", base + "/console/scheduled/cancel",
                {"id": item["id"]}, auth)
            self.assertEqual(status, 200, raw)
            self.assertEqual(adapter.list_scheduled(), [])
            self.assertEqual(self.seen, [])


class ScheduledWiringTests(unittest.TestCase):
    def test_both_uis_and_bridge(self):
        for needle in ('id="schedwhen"', 'id="schedbtn"',
                       'id="schedlist"', "/console/scheduled",
                       "/console/scheduled/cancel",
                       "scheduledValidate", "renderScheduled",
                       "refreshScheduled"):
            self.assertIn(needle, CONSOLE, needle)
        for needle in ('id="chat-sched-when"',
                       'id="chat-sched-btn"',
                       'id="chat-sched-list"'):
            self.assertIn(needle, HTML, needle)
        for needle in ("/console/scheduled",
                       "/console/scheduled/cancel",
                       "scheduledValidate", "renderScheduled",
                       "refreshScheduled", "textContent"):
            self.assertIn(needle, JS, needle)
        # Bridge: owner-only, known fields only.
        for needle in ('"/console/scheduled"',
                       '"/console/scheduled/cancel"',
                       "scheduled_text_only",
                       "console_scheduled_create",
                       "console_scheduled_cancel",
                       "console_scheduled_list"):
            self.assertIn(needle, SERVER, needle)
        # Server store + firing thread + dedupe claim.
        src = pathlib.Path(web_mod.__file__).read_text()
        for needle in ("NM_SOCIAL_CHAT_WEB_MAX_SCHEDULED",
                       "scheduled.json", "_scheduled_loop",
                       "fire_due_scheduled",
                       "scheduled_late_seconds"):
            self.assertIn(needle, src, needle)


if __name__ == "__main__":
    unittest.main()
