"""Devon web draft origin-device naming.

Before: saved/pinned/scheduled/reaction/edited
rows named their origin device, but a synced
draft was anonymous - restored/cleared/conflict
notices only said "your other device", so two
same-kind devices stayed indistinguishable.
After: only the random per-browser tag rides
the draft, notices compose the owner-chosen
label already synced with presence; claimed
names never ride, junk tags strip, a re-edit
re-origins, legacy drafts read as before.
Landed not live.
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
TOKEN = "test-token"


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class DraftNameTests(unittest.TestCase):
    def test_pure_composition_both_uis(self):
        blocks = [
            _extract(JS, "reply-quote") + "\n" +
            _extract(JS, "draft") + "\n" +
            _extract(JS, "draftsync"),
            _extract(CONSOLE, "reply-quote") +
            "\n" + _extract(CONSOLE, "draft") +
            "\n" + _extract(CONSOLE, "draftsync")]
        self.assertEqual(
            _extract(JS, "draftsync"),
            _extract(CONSOLE, "draftsync"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanSyncedDraft," +
    " ops: cleanDraftOps," +
    " seed: draftSeedPlan," +
    " notice: draftSyncNotice," +
    " conflict: draftConflictNote};");
  const p = fn();
  const draft = {text: "half written",
    attach: 0, ts: 1700000000};
  return {
    synced: p.clean({rev: 3, draft: draft,
      device: "phone-tag-1",
      label: "Forged Name"}),
    junk: p.clean({rev: 4, draft: draft,
      device: "me@secretplace.example"}),
    cleared: p.clean({rev: 5, draft: null,
      device: "phone-tag-1"}),
    legacy: p.clean({rev: 1, draft: draft}),
    ops: p.ops([{draft: draft, base_rev: 3,
      device: "phone-tag-1",
      label: "Forged Name"}]),
    junkOps: p.ops([{draft: draft, base_rev: 3,
      device: "me@secretplace.example"}]),
    seed: p.seed({rev: 0, draft: null}, draft,
      "phone-tag-1"),
    notice: p.notice(draft, "My Phone"),
    clearedNotice: p.notice(null, "My Phone"),
    conflict: p.conflict("My Phone"),
    junkName: p.notice(draft,
      "me@secretplace.example"),
    legacyNotice: p.notice(draft, ""),
    legacyConflict: p.conflict("")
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
        self.assertEqual(
            web["synced"]["device"], "phone-tag-1")
        self.assertNotIn("device", web["junk"])
        self.assertEqual(
            web["cleared"]["device"], "phone-tag-1")
        self.assertNotIn("device", web["legacy"])
        self.assertEqual(
            web["ops"][0]["device"], "phone-tag-1")
        self.assertNotIn("device", web["junkOps"][0])
        self.assertEqual(
            web["seed"][0]["device"], "phone-tag-1")
        self.assertIn("restored from My Phone",
                      web["notice"])
        self.assertIn("cleared on My Phone",
                      web["clearedNotice"])
        self.assertIn("saved on My Phone",
                      web["conflict"])
        self.assertIn("other device",
                      web["junkName"])
        self.assertIn("other device",
                      web["legacyNotice"])
        self.assertIn("other device",
                      web["legacyConflict"])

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
            draft = {"text": "half written",
                     "attach": 0}
            status, payload = adapter.set_draft(
                draft, 0, "phone-tag-1")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["composer_draft"]["device"],
                "phone-tag-1")
            self.assertEqual(
                adapter.transcript()
                ["composer_draft"]["device"],
                "phone-tag-1")
            # Same words from another device
            # re-origin without revision churn; a
            # junk tag never erases a known origin.
            status, payload = adapter.set_draft(
                draft, 1, "tablet-tag-3")
            self.assertEqual(status, 200)
            self.assertTrue(payload["already_set"])
            self.assertEqual(
                payload["composer_draft"]["rev"], 1)
            self.assertEqual(
                payload["composer_draft"]["device"],
                "tablet-tag-3")
            status, payload = adapter.set_draft(
                draft, 1,
                "me@secretplace.example")
            self.assertEqual(status, 200)
            self.assertNotIn(
                "secretplace", json.dumps(payload))
            self.assertEqual(
                payload["composer_draft"]["device"],
                "tablet-tag-3")
            # A stale device gets the current
            # origin in its 409, so the conflict
            # can name it.
            status, payload = adapter.set_draft(
                {"text": "stale words",
                 "attach": 0},
                0, "phone-tag-1")
            self.assertEqual(status, 409)
            self.assertEqual(
                payload["composer_draft"]["device"],
                "tablet-tag-3")
            # New words with a junk tag land
            # honestly unnamed.
            status, payload = adapter.set_draft(
                {"text": "newer words",
                 "attach": 0},
                1, "me@secretplace.example")
            self.assertEqual(status, 200)
            self.assertNotIn(
                "device", payload["composer_draft"])
            # Clearing names the clearing device.
            status, payload = adapter.set_draft(
                None, 2, "phone-tag-1")
            self.assertEqual(status, 200)
            self.assertIsNone(
                payload["composer_draft"]["draft"])
            self.assertEqual(
                payload["composer_draft"]["device"],
                "phone-tag-1")
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            snap = again.transcript()
            self.assertEqual(
                snap["composer_draft"]["device"],
                "phone-tag-1")
            self.assertEqual(
                snap["composer_draft"]["rev"], 3)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            self.assertIn("draftNameRender", source,
                          name)
            self.assertIn("draftDeviceName", source,
                          name)
            self.assertIn(
                "device:op.device",
                source.replace(" ", ""), name)
        server = (ROOT / "nomorals/social/chat/"
                  "web.py").read_text()
        self.assertIn(
            'payload.get("device"))', server)
        bridge = (ROOT / "nomorals/api/"
                  "server.py").read_text()
        self.assertIn(
            'device = body.get("device")', bridge)


if __name__ == "__main__":
    unittest.main()
