"""Devon web deleted-entry origin naming.

Before: edited/saved/pinned/scheduled/reaction/draft
rows named their origin device, but deletes were
anonymous - the deleting device was stripped, so two
same-kind devices stayed indistinguishable in the
edited/deleted and conversation lists. After: only
the random per-browser tag rides delete, rows compose
the owner-chosen label already synced with presence;
claimed names never ride, junk tags strip, an
already-deleted re-delete keeps the first deleter, an
import cannot forge the tag, the tombstone stays
wordless, legacy rows read as before. Landed not live.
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
TOKEN = "test-token-deletedname"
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


class DeletedNameTests(unittest.TestCase):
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
    {id: "entry-1", role: "you", text: "smuggled",
     seq: 1, deleted: true,
     deleted_device: "phone-tag-1",
     label: "Forged Name"},
    {id: "entry-2", role: "you", text: "",
     seq: 2, deleted: true},
    {id: "entry-3", role: "you", text: "",
     seq: 3, deleted: true,
     deleted_device: "me@secretplace.example"},
    {id: "entry-4", role: "you", text: "",
     seq: 4, deleted: true,
     deleted_device: "tablet-tag-3"},
    {id: "entry-5", role: "you", text: "kept",
     seq: 5, edited: true,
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
        self.assertNotIn("smuggled", json.dumps(web))
        self.assertTrue(any(
            "deleted on My Phone" in label
            for label in web["labels"]), web["labels"])
        self.assertEqual(
            sum("deleted on" in label
                for label in web["labels"]), 1)
        self.assertEqual(web["searched"], [0, 4])
        self.assertTrue(any(
            "deleted on My Phone" in label
            for label in web["convLabels"]),
            web["convLabels"])
        self.assertEqual(web["convSearched"],
                         ["edited:entry-5",
                          "deleted:entry-1"])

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
            adapter.edit_transcript_entry(
                entry["id"], "ship it now",
                device="tablet-tag-3")
            status, payload = \
                adapter.delete_transcript_entry(
                    entry["id"],
                    device="phone-tag-1")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["entry"]["deleted_device"],
                "phone-tag-1")
            self.assertEqual(payload["entry"]["text"], "")
            self.assertNotIn(
                "edited_device", payload["entry"])
            self.assertNotIn("edited", payload["entry"])
            # Already-deleted re-delete keeps the
            # first deleter, never re-origins.
            status, payload = \
                adapter.delete_transcript_entry(
                    entry["id"],
                    device="tablet-tag-3")
            self.assertEqual(status, 200)
            self.assertTrue(payload["already_deleted"])
            self.assertEqual(
                payload["entry"]["deleted_device"],
                "phone-tag-1")
            # Junk tag strips, un-echoed, unnamed.
            other = adapter.record_transcript(
                "you", "second")
            status, payload = \
                adapter.delete_transcript_entry(
                    other["id"],
                    device="me@secretplace.example")
            self.assertEqual(status, 200)
            self.assertNotIn(
                "secretplace", json.dumps(payload))
            self.assertNotIn(
                "deleted_device", payload["entry"])
            # An import claiming a deletion + tag is
            # refused outright: a browser cannot
            # tombstone or attribute a delete.
            result = adapter.import_transcript([{
                "id": "imported-1", "role": "you",
                "text": "", "deleted": True,
                "deleted_device": "phone-tag-1"}])
            self.assertEqual(result["imported"], 0)
            snap = adapter.transcript()
            self.assertNotIn(
                "imported-1",
                [e["id"] for e in snap["entries"]])
            # Sync update carries the tag.
            updates = [u for u in snap["updates"]
                       if u["kind"] == "delete"
                       and u["entry"]["id"] == entry["id"]]
            self.assertEqual(
                updates[-1]["entry"]["deleted_device"],
                "phone-tag-1")
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            snap = again.transcript()
            kept = [e for e in snap["entries"]
                    if e["id"] == entry["id"]]
            self.assertEqual(
                kept[0]["deleted_device"],
                "phone-tag-1")
            self.assertEqual(kept[0]["text"], "")

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            self.assertIn("editedNameRender", source,
                          name)
            self.assertIn("deleted_device", source, name)
            self.assertIn("device:placeDevice()",
                          source.replace(" ", ""), name)
        server = (ROOT / "nomorals/social/chat/"
                  "web.py").read_text()
        self.assertIn(
            'device=payload.get("device")', server)
        bridge = (ROOT / "nomorals/api/"
                  "server.py").read_text()
        self.assertIn(
            '"/console/transcript/delete"', bridge)
        delete_block = bridge.split(
            '"/console/transcript/delete"', 1)[1][:1200]
        self.assertIn('"device"', delete_block)


if __name__ == "__main__":
    unittest.main()
