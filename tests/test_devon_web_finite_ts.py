"""Devon web finite-ts coherence (consol22 probe).

Before: synced outbox/undelivered/draft/presence cleaners kept
Infinity timestamps (invalid JSON ``Infinity`` emitted to every
browser, breaking sync parse) and crashed OverflowError on a
huge-integer timestamp (400-digit JSON number) — a hostile or
corrupt register/persisted row took the handler/load down.
Local outbox kept queued_ts Infinity/NaN and attempts
Infinity, unlike the synced cleaner and exportTs's bounded
finite law (0 < ts < 4102444800, queued ms likewise).
After: every ts/attempts cleaner is finite and bounded in
both UIs and server-side; huge ints refuse as junk, never
crash, and valid values pass unchanged.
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
CONSOLE = web_mod._CONSOLE_PAGE
HUGE = 10 ** 400
INF = float("inf")


class FiniteTsServerTests(unittest.TestCase):
    def test_synced_outbox(self):
        item = web_mod._clean_synced_outbox_item({
            "client_id": "c1", "preview": "hi",
            "attempts": HUGE, "queued_ts": INF})
        self.assertEqual(item["queued_ts"], 0)
        self.assertLessEqual(item["attempts"], 9007199254740991)
        json.dumps(item, allow_nan=False)
        item = web_mod._clean_synced_outbox_item({
            "client_id": "c1", "preview": "hi",
            "attempts": 3, "queued_ts": HUGE})
        self.assertEqual(item["queued_ts"], 0)
        self.assertEqual(item["attempts"], 3)
        item = web_mod._clean_synced_outbox_item({
            "client_id": "c1", "preview": "hi",
            "attempts": 2, "queued_ts": 1700000000000})
        self.assertEqual(item["queued_ts"], 1700000000000.0)

    def test_synced_undelivered_and_draft(self):
        for ts in (INF, HUGE, 1e21, -5):
            item = web_mod._clean_synced_undelivered_item(
                {"client_id": "c1", "text": "hi", "ts": ts})
            self.assertEqual(item["ts"], 0, ts)
            draft = web_mod._clean_synced_draft(
                {"text": "hi", "ts": ts})
            self.assertNotIn("ts", draft, ts)
        item = web_mod._clean_synced_undelivered_item(
            {"client_id": "c1", "text": "hi", "ts": 1700000000})
        self.assertEqual(item["ts"], 1700000000.0)
        draft = web_mod._clean_synced_draft(
            {"text": "hi", "ts": 1700000000})
        self.assertEqual(draft["ts"], 1700000000)

    def test_presence_family_huge_int_no_crash(self):
        self.assertEqual(web_mod._clean_presence(
            [{"device": "device-1", "ui": "web",
              "last_seen": HUGE}]), [])
        self.assertEqual(web_mod._clean_owner_typing(
            [{"device": "device-1", "ui": "web",
              "until": HUGE}]), [])
        self.assertEqual(web_mod._clean_owner_recording(
            [{"device": "device-1", "ui": "web",
              "until": HUGE}]), [])
        self.assertEqual(web_mod._clean_owner_dictating(
            [{"device": "device-1", "ui": "web",
              "until": HUGE}]), [])


@unittest.skipUnless(shutil.which("node"), "node required")
class FiniteTsUiTests(unittest.TestCase):
    def _block(self, source, name):
        m = re.search(
            r"/\* " + name + r":start.*?/\* " +
            name + r":end \*/", source, re.S)
        self.assertIsNotNone(m, name)
        return m.group(0)

    def test_both_uis(self):
        names = ("draft", "placevisibility", "saved",
                 "remind", "outbox", "outboxsync",
                 "undelivered-panel", "scheduled")
        for name in names:
            self.assertEqual(
                self._block(JS, name),
                self._block(CONSOLE, name), name)
        for source in (JS, CONSOLE):
            self._run_ui(
                [self._block(source, "reply-quote")] +
                [self._block(source, n) for n in names])

    def _run_ui(self, blocks):
        script = r"""
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const f = new Function(blocks.join("\n") +
  ";return {cleanDraft, cleanCurrentPlace, cleanSavedItem," +
  " cleanReminderItem, cleanOutboxItem," +
  " cleanSyncedOutboxItem, cleanSyncedUndeliveredItem," +
  " scheduledCleanList};")();
const local = f.cleanOutboxItem({client_id: "c1",
  attempts: Infinity, queued_ts: Infinity,
  payload: {text: "hi"}});
const localNan = f.cleanOutboxItem({client_id: "c2",
  attempts: 2, queued_ts: NaN, payload: {text: "hi"}});
const synced = f.cleanSyncedOutboxItem({client_id: "c1",
  preview: "hi", attempts: Infinity, queued_ts: 1e21});
const undel = f.cleanSyncedUndeliveredItem({client_id: "c1",
  text: "hi", ts: 1e21});
const draft = f.cleanDraft({text: "hi", ts: 1e21});
const saved = f.cleanSavedItem({id: "t-1", role: "you",
  text: "hi", saved_ts: 1e21});
const rem = f.cleanReminderItem({reminder_id: "r-1",
  id: "t-1", role: "you", text: "hi", remind_at: 1e21});
const sched = f.scheduledCleanList([{id: "s-1",
  text: "hi", send_at: 1e21}]);
const okLocal = f.cleanOutboxItem({client_id: "c3",
  attempts: 2, queued_ts: 1700000000000,
  payload: {text: "hi"}});
console.log(JSON.stringify({
  localAttempts: local.attempts, localQueued: local.queued_ts,
  nanQueued: localNan.queued_ts,
  syncedAttempts: synced.attempts,
  syncedQueued: synced.queued_ts,
  undelTs: undel.ts,
  draftTs: draft.ts === undefined ? null : draft.ts,
  savedTs: saved.saved_ts === undefined ? null : saved.saved_ts,
  remAt: rem === null ? null : rem.remind_at,
  schedLen: sched.length,
  okAttempts: okLocal.attempts, okQueued: okLocal.queued_ts,
}));
"""
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertLessEqual(r["localAttempts"], 9007199254740991)
        self.assertEqual(r["localQueued"], 0)
        self.assertEqual(r["nanQueued"], 0)
        self.assertLessEqual(r["syncedAttempts"], 9007199254740991)
        self.assertEqual(r["syncedQueued"], 0)
        self.assertEqual(r["undelTs"], 0)
        self.assertIsNone(r["draftTs"])
        self.assertIsNone(r["savedTs"])
        self.assertIsNone(r["remAt"])
        self.assertEqual(r["schedLen"], 0)
        self.assertEqual(r["okAttempts"], 2)
        self.assertEqual(r["okQueued"], 1700000000000)


if __name__ == "__main__":
    unittest.main()
