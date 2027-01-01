"""Devon web timestamps + date dividers.

Before: transcript entries carried a server ``ts`` (export even
used it) but neither web UI showed any time or date — a synced
conversation from yesterday read exactly like one from a minute
ago, and legacy entries were indistinguishable from fresh ones.

After: every entry shows its recorded time and date dividers
group the transcript by day (Today / Yesterday / date) in both
UIs. Times render in the chat timezone the server reports on
transcript sync (``NM_OWNER_TZ`` / ``NM_PULSE_TIMEZONE``,
validated) when configured, else this browser's timezone — the
stamp title says which. Queued stamps name the queue time,
undelivered the attempt time, edited entries keep the original
time and say the edit time is not recorded, and entries with no
recorded time are labelled "Time not recorded" — never given an
invented time. Live parts and send replies carry the server
entry ``ts`` so a fresh message stamps immediately.
"""
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from nomorals.social.chat.base import ChatKind, ChatRef
from nomorals.social.chat.web import WebAdapter, _console_timezone_name
from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
CHAT = ChatRef(platform="web", chat_id="console", kind=ChatKind.DM)
# 2027-01-01T15:51:12Z == 08:51 in America/Denver (MST, UTC-7).
TS = datetime.datetime(
    2027, 1, 1, 15, 51, 12,
    tzinfo=datetime.timezone.utc).timestamp()


@unittest.skipUnless(shutil.which("node"), "node required")
class TimestampLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(
            self._extract(JS, "timestamps"),
            self._extract(CONSOLE, "timestamps"),
            "pure timestamps block must be identical")
        blocks = [self._extract(JS, "timestamps"),
                  self._extract(CONSOLE, "timestamps")]
        script = """
const blocks = JSON.parse(process.argv[1]);
const ts = Number(process.argv[2]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {cleanTimezone, stampTs, stampParts," +
    " stampDayLabel, stampDivider, entryStamp," +
    " timezoneNote};")();
  const denver = "America/Denver";
  const day = 86400;
  return {
    zoneOk: f.cleanTimezone(denver),
    zoneUtc: f.cleanTimezone("UTC"),
    zoneBad: f.cleanTimezone("Not/AZone"),
    zoneSmuggled: f.cleanTimezone("America/Denver;evil()"),
    zoneBlank: f.cleanTimezone(""),
    zoneNum: f.cleanTimezone(42),
    tsOk: f.stampTs(ts),
    tsBad: [f.stampTs(0), f.stampTs(-5), f.stampTs("x"),
      f.stampTs(99999999999)],
    denverParts: f.stampParts(ts, denver),
    utcParts: f.stampParts(ts, "UTC"),
    badZoneParts: f.stampParts(ts, "Not/AZone"),
    noTsParts: f.stampParts(0, denver),
    labels: [f.stampDayLabel("2027-01-01", "2027-01-01"),
      f.stampDayLabel("2026-12-31", "2027-01-01"),
      f.stampDayLabel("2026-12-25", "2027-01-01")],
    dividers: [
      f.stampDivider("", {ts: ts}, denver, ts),
      f.stampDivider("2027-01-01", {ts: ts + 3600}, denver, ts),
      f.stampDivider("2027-01-01", {ts: ts + day}, denver,
        ts + day),
      f.stampDivider("", {}, denver, ts),
      f.stampDivider("unknown", {}, denver, ts),
      f.stampDivider("2027-01-01", {}, denver, ts),
      f.stampDivider("unknown", {ts: ts}, denver, ts)],
    stamps: [
      f.entryStamp({ts: ts}, denver),
      f.entryStamp({ts: ts, queued: true}, denver),
      f.entryStamp({ts: ts, undelivered: true}, denver),
      f.entryStamp({ts: ts, edited: true}, denver),
      f.entryStamp({ts: ts, deleted: true}, denver),
      f.entryStamp({}, denver),
      f.entryStamp({queued: true}, denver),
      f.entryStamp({ts: ts}, "")],
    notes: [f.timezoneNote(denver),
      f.timezoneNote("").slice(0, 34),
      f.timezoneNote("Not/AZone").slice(0, 34)],
  };
});
console.log(JSON.stringify(out));
"""
        raw = subprocess.run(
            ["node", "-e", script, json.dumps(blocks), str(TS)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)
        first, second = json.loads(raw.stdout)
        self.assertEqual(first, second)
        self.assertEqual(first["zoneOk"], "America/Denver")
        self.assertEqual(first["zoneUtc"], "UTC")
        self.assertEqual(first["zoneBad"], "")
        self.assertEqual(first["zoneSmuggled"], "")
        self.assertEqual(first["zoneBlank"], "")
        self.assertEqual(first["zoneNum"], "")
        self.assertEqual(first["tsOk"], TS)
        self.assertEqual(first["tsBad"], [0, 0, 0, 0])
        self.assertEqual(first["denverParts"], {
            "day": "2027-01-01", "time": "08:51",
            "zone": "America/Denver", "serverZone": True})
        self.assertEqual(first["utcParts"]["time"], "15:51")
        # Invalid zone falls back to browser-local, never UTC
        # by stealth: serverZone says so.
        self.assertFalse(first["badZoneParts"]["serverZone"])
        self.assertIsNone(first["noTsParts"])
        self.assertEqual(first["labels"],
                         ["Today", "Yesterday", "Fri, 25 Dec 2026"])
        self.assertEqual(
            [(d["day"], d["label"]) for d in first["dividers"]],
            [("2027-01-01", "Today"),
             ("2027-01-01", ""),
             ("2027-01-02", "Today"),
             ("unknown", "Earlier — time not recorded"),
             ("unknown", ""),
             ("unknown", "Time not recorded"),
             ("2027-01-01", "Today")])
        stamps = first["stamps"]
        self.assertEqual(stamps[0]["text"], "08:51")
        self.assertIn("Sent 2027-01-01 08:51 (America/Denver)",
                      stamps[0]["title"])
        self.assertEqual(stamps[1]["text"], "Queued · 08:51")
        self.assertIn("Queued at", stamps[1]["title"])
        self.assertEqual(stamps[2]["text"], "Undelivered · 08:51")
        self.assertIn("Last tried at", stamps[2]["title"])
        self.assertEqual(stamps[3]["text"], "08:51")
        self.assertIn("edit time is not recorded",
                      stamps[3]["title"])
        self.assertIn("deletion time is not recorded",
                      stamps[4]["title"])
        self.assertEqual(stamps[5]["text"], "Time not recorded")
        self.assertEqual(stamps[6]["text"],
                         "Queued · Time not recorded")
        self.assertIn("this browser's timezone",
                      stamps[7]["title"])
        self.assertEqual(first["notes"][0],
                         "Times in America/Denver")
        self.assertEqual(
            first["notes"][1],
            "Times in this browser's timezone (")
        self.assertEqual(first["notes"][2], first["notes"][1])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            for needle in ("entryStamp(", "stampDivider(",
                           "timezoneNote(", "noteChatTimezone"
                           if source is JS else "noteTimezone",
                           "entry_ts", "queued_ts / 1000"
                           if source is JS else "queued_ts/1000"):
                self.assertIn(needle, source)
        # Divider state resets on full re-render in both UIs.
        self.assertIn('lastStampDay = "";', JS)
        self.assertIn('lastStampDay="";', CONSOLE)
        # Stamp/divider styles exist in both UIs.
        self.assertIn(".chat-date-divider", CSS)
        self.assertIn(".chat-stamp", CSS)
        self.assertIn(".datedivider", CONSOLE)
        self.assertIn(".stamp{", CONSOLE)
        # Console script still parses whole.
        script = re.search(r"<script>(.*)</script>", CONSOLE, re.S)
        self.assertIsNotNone(script)
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False) as fh:
            fh.write(script.group(1))
            tmp = fh.name
        raw = subprocess.run(
            ["node", "--check", tmp],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)


class TimestampServerTests(unittest.TestCase):
    def test_timezone_resolution_and_transcript_payload(self):
        with mock.patch.dict(os.environ,
                             {"NM_OWNER_TZ": "America/Denver"},
                             clear=False):
            self.assertEqual(_console_timezone_name(),
                             "America/Denver")
            adapter = WebAdapter(host="127.0.0.1", port=0)
            self.assertEqual(adapter.transcript()["timezone"],
                             "America/Denver")
        with mock.patch.dict(
                os.environ,
                {"NM_OWNER_TZ": "Not/AZone",
                 "NM_PULSE_TIMEZONE": "Europe/London"},
                clear=False):
            self.assertEqual(_console_timezone_name(),
                             "Europe/London")
        env = {k: v for k, v in os.environ.items()
               if k not in ("NM_OWNER_TZ", "NM_PULSE_TIMEZONE")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(_console_timezone_name(), "")
            adapter = WebAdapter(host="127.0.0.1", port=0)
            self.assertEqual(adapter.transcript()["timezone"], "")

    def test_parts_and_dedupe_carry_server_ts(self):
        adapter = WebAdapter(host="127.0.0.1", port=0)
        adapter.note_session("web:console", "tab-a")
        before = time.time()
        adapter.send(CHAT, "timed reply")
        parts, dropped, ids, seqs, tss = adapter.drain_parts_tagged(
            "web:console", "tab-a")
        self.assertEqual(parts, ["timed reply"])
        self.assertEqual(ids, ["t-1"])
        self.assertGreaterEqual(tss[0], before)
        entry = adapter.transcript()["entries"][0]
        self.assertEqual(tss[0], entry["ts"])
        # Dedupe reply answers the original entry ts exactly.
        adapter.remember_delivered("c-1", entry, [], None)
        reply = adapter.delivered_reply("c-1")
        self.assertTrue(reply["duplicate"])
        self.assertEqual(reply["ts"], entry["ts"])


if __name__ == "__main__":
    unittest.main()
