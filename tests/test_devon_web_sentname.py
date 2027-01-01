"""Devon web sent-entry origin naming.

Before: edited/deleted/saved/pinned/scheduled/reaction/
draft rows named their origin device, but a sent owner
entry was anonymous - the sending device was stripped,
so two same-kind devices stayed indistinguishable in
the transcript. After: only the random per-browser tag
rides send (direct, outbox, resend, scheduled fire),
the stamp composes the owner-chosen label already
synced with presence; claimed names never ride, junk
tags strip, an import cannot forge the tag, delete
drops it, legacy rows read as before. Landed not live.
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
SERVER = (ROOT / "nomorals/api/server.py").read_text()
TOKEN = "sentname-token-123"


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class SentNameTests(unittest.TestCase):
    def test_pure_stamp_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in
                      ("placevisibility", "timestamps")),
            "\n".join(_extract(CONSOLE, m) for m in
                      ("placevisibility", "timestamps"))]
        self.assertEqual(_extract(JS, "timestamps"),
                         _extract(CONSOLE, "timestamps"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {stamp: entryStamp," +
    " label: deviceLabelFor};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const name = p.label("phone-tag-1", presence);
  const junk = p.label("tablet-tag-3", presence);
  return {
    named: p.stamp({ts: now}, "UTC", name),
    legacy: p.stamp({ts: now}, "UTC", ""),
    junkLabel: p.stamp({ts: now}, "UTC", junk),
    forged: p.stamp({ts: now}, "UTC",
      "me@secretplace.example"),
    queued: p.stamp({ts: now, queued: true},
      "UTC", name),
    deleted: p.stamp({ts: now, deleted: true},
      "UTC", name)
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
        self.assertNotIn("secretplace", json.dumps(web))
        self.assertIn("sent on My Phone",
                      web["named"]["text"])
        self.assertIn("Sent on My Phone.",
                      web["named"]["title"])
        self.assertNotIn("sent on", web["legacy"]["text"])
        self.assertNotIn("sent on",
                         web["junkLabel"]["text"])
        self.assertNotIn("sent on", web["forged"]["text"])
        self.assertNotIn("sent on", web["queued"]["text"])
        self.assertNotIn("sent on", web["deleted"]["text"])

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
            adapter = self._started(transcript_dir=tmp)
            entry = adapter.record_transcript(
                "you", "ship it", device="phone-tag-1")
            self.assertEqual(entry["sent_device"],
                             "phone-tag-1")
            # Devon entries never carry a sending device.
            reply = adapter.record_transcript(
                "devon", "ok", device="phone-tag-1")
            self.assertNotIn("sent_device", reply)
            # Junk tag strips, un-echoed, unnamed.
            other = adapter.record_transcript(
                "you", "second",
                device="me@secretplace.example")
            self.assertNotIn("sent_device", other)
            self.assertNotIn(
                "secretplace",
                json.dumps(adapter.transcript()))
            # Edit keeps the sending origin.
            status, payload = \
                adapter.edit_transcript_entry(
                    entry["id"], "ship it now",
                    device="tablet-tag-3")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["entry"]["sent_device"],
                "phone-tag-1")
            self.assertEqual(
                payload["entry"]["edited_device"],
                "tablet-tag-3")
            # Delete drops it; tombstone names deleter only.
            status, payload = \
                adapter.delete_transcript_entry(
                    entry["id"], device="tablet-tag-3")
            self.assertEqual(status, 200)
            self.assertNotIn("sent_device",
                             payload["entry"])
            self.assertEqual(
                payload["entry"]["deleted_device"],
                "tablet-tag-3")
            # An import claiming a sending tag is stripped:
            # a browser cannot attribute a send.
            result = adapter.import_transcript([{
                "id": "imported-1", "role": "you",
                "text": "hi",
                "sent_device": "phone-tag-1"}])
            self.assertEqual(result["imported"], 1)
            snap = adapter.transcript()
            imported = [e for e in snap["entries"]
                        if e["id"] == "imported-1"]
            self.assertNotIn("sent_device", imported[0])
            kept = [e for e in snap["entries"]
                    if e["id"] == other["id"]]
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            snap = again.transcript()
            tomb = [e for e in snap["entries"]
                    if e["id"] == entry["id"]]
            self.assertNotIn("sent_device", tomb[0])
            self.assertEqual(kept[0]["text"], "second")

    def test_wiring_both_uis_and_bridge(self):
        for source in (JS, CONSOLE):
            self.assertIn("sent_device", source)
            self.assertIn("sentNameRender", source)
            self.assertIn("device:placeDevice()", source.replace(
                "device: placeDevice()", "device:placeDevice()"))
        self.assertIn('forwarded["device"] = device',
                      SERVER)
        web_py = (ROOT / "nomorals/social/chat/web.py"
                  ).read_text()
        self.assertIn('device=payload.get("device")',
                      web_py)
        self.assertIn('device=item.get("device")', web_py)


if __name__ == "__main__":
    unittest.main()
