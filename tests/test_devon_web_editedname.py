"""Devon web edited-entry origin naming.

Before: saved/pinned/scheduled/reaction rows named
their origin device, but edits were anonymous - the
editing device was stripped on edit, so two
same-kind devices stayed indistinguishable in the
edited and conversation lists. After: only the
random per-browser tag rides edit, rows compose
the owner-chosen label already synced with
presence; claimed names never ride, junk tags
strip, a re-edit re-origins to the editing device,
an import cannot forge the tag, deleted rows
never name a device, legacy rows read as before.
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
DEPS = ["placevisibility", "reply-quote",
        "timestamps", "thread", "threads-panel",
        "edited-panel", "quoted-panel",
        "conversation-overview"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class EditedNameTests(unittest.TestCase):
    def test_pure_composition_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "edited-panel"),
            _extract(CONSOLE, "edited-panel"))
        self.assertEqual(
            _extract(JS, "conversation-overview"),
            _extract(CONSOLE, "conversation-overview"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {panel: buildEditedPanel," +
    " label: editedItemLabel," +
    " conv: buildConversationOverview," +
    " crow: conversationRowLabel};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const entries = [
    {id: "entry-1", role: "you", text: "ship it",
     seq: 1, edited: true,
     edited_device: "phone-tag-1",
     label: "Forged Name"},
    {id: "entry-2", role: "you", text: "old one",
     seq: 2, edited: true},
    {id: "entry-3", role: "you", text: "junk tag",
     seq: 3, edited: true,
     edited_device: "me@secretplace.example"},
    {id: "entry-4", role: "you", text: "bad label",
     seq: 4, edited: true,
     edited_device: "tablet-tag-3"},
    {id: "entry-5", role: "you", text: "",
     seq: 5, deleted: true,
     edited_device: "phone-tag-1"}];
  const panel = p.panel(entries, "", "all", presence);
  const searched = p.panel(entries, "phone", "all",
    presence);
  const conv = p.conv(entries, 0, "", "all", "",
    presence);
  const convSearch = p.conv(entries, 0, "phone",
    "all", "", presence);
  return {
    labels: panel.items.map(p.label),
    searched: searched.items.map(
      function (r) { return r.index; }),
    convLabels: conv.items.map(p.crow),
    convSearched: convSearch.items.map(
      function (r) { return r.kind + ":" + r.entryId; })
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
        self.assertTrue(any(
            "edited on My Phone" in label
            for label in web["labels"]), web["labels"])
        self.assertEqual(
            sum("edited on" in label
                for label in web["labels"]), 1)
        self.assertEqual(web["searched"], [0])
        self.assertTrue(any(
            "edited on My Phone" in label
            for label in web["convLabels"]),
            web["convLabels"])
        self.assertEqual(web["convSearched"],
                         ["edited:entry-1"])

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
            entry = adapter.record_transcript(
                "you", "ship it")
            status, payload = \
                adapter.edit_transcript_entry(
                    entry["id"], "ship it now",
                    device="phone-tag-1")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["entry"]["edited_device"],
                "phone-tag-1")
            # Re-edit re-origins to the editing
            # device; junk leaves it unnamed, never
            # claiming the previous device.
            status, payload = \
                adapter.edit_transcript_entry(
                    entry["id"], "ship it today",
                    device="tablet-tag-3")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["entry"]["edited_device"],
                "tablet-tag-3")
            status, payload = \
                adapter.edit_transcript_entry(
                    entry["id"], "ship it please",
                    device="me@secretplace.example")
            self.assertEqual(status, 200)
            self.assertNotIn(
                "secretplace", json.dumps(payload))
            self.assertNotIn(
                "edited_device", payload["entry"])
            status, payload = \
                adapter.edit_transcript_entry(
                    entry["id"], "shipped",
                    device="phone-tag-1")
            self.assertEqual(status, 200)
            # An import claiming the tag is stripped:
            # a browser cannot attribute an edit to
            # another device.
            adapter.import_transcript([{
                "id": "imported-1", "role": "you",
                "text": "imported words",
                "edited": True,
                "edited_device": "phone-tag-1"}])
            snap = adapter.transcript()
            imported = [e for e in snap["entries"]
                        if e["id"] == "imported-1"]
            self.assertEqual(len(imported), 1)
            self.assertNotIn(
                "edited_device", imported[0])
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            snap = again.transcript()
            kept = [e for e in snap["entries"]
                    if e["id"] == entry["id"]]
            self.assertEqual(
                kept[0]["edited_device"],
                "phone-tag-1")
            # Delete leaves a wordless tombstone with
            # no device named.
            status, payload = \
                again.delete_transcript_entry(
                    entry["id"])
            self.assertEqual(status, 200)
            self.assertNotIn(
                "edited_device", payload["entry"])
            self.assertNotIn("edited", payload["entry"])

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            self.assertIn("editedNameRender", source,
                          name)
            self.assertIn("device:placeDevice()",
                          source.replace(" ", ""), name)
            self.assertIn("edited_device", source, name)
        server = (ROOT / "nomorals/social/chat/"
                  "web.py").read_text()
        self.assertIn(
            'device=payload.get("device")', server)


if __name__ == "__main__":
    unittest.main()
