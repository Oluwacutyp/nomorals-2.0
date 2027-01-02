"""Devon web quoted-entry origin naming.

Before: sent/edited/deleted/saved/pinned/scheduled/
reaction/draft rows named their origin device, but a
quoted parent was anonymous - the server quote snapshot
dropped the parent entry's sending tag, so quote blocks,
the reply bar and Quoted/Conversation rows never said
which device the quoted words were sent from. After:
only the random per-browser tag rides the server-built
snapshot (owner quotes only), both UIs compose the
owner-chosen label already synced with presence;
claimed names never ride, junk strips, Devon/deleted/
unresolved quotes name none, export strips the tag,
legacy rows read as before. Landed not live.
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
TOKEN = "quotedname-test-token"


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class QuotedNameTests(unittest.TestCase):
    def test_pure_quote_both_uis(self):
        self.assertEqual(_extract(JS, "quoted-panel"),
                         _extract(CONSOLE, "quoted-panel"))
        blocks = [
            "\n".join(_extract(JS, m) for m in
                      ("reply-quote", "placevisibility",
                       "quoted-panel")),
            "\n".join(_extract(CONSOLE, m) for m in
                      ("reply-quote", "placevisibility",
                       "quoted-panel"))]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanQuote, label: quoteLabel," +
    " panel: buildQuotedPanel, item: quotedItemLabel};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const quote = {id: "t-1", role: "you", text: "ship it",
    device: "phone-tag-1", name: "Claimed Name"};
  const entries = [
    {id: "t-1", role: "you", text: "ship it", ts: now,
     sent_device: "phone-tag-1"},
    {id: "t-2", role: "you", text: "on it", ts: now,
     quote: quote}];
  const panel = p.panel(entries, "my phone", "all",
    presence);
  return {
    cleaned: p.clean(quote),
    named: p.label(quote, presence),
    legacy: p.label({id: "t-1", role: "you",
      text: "ship it"}, presence),
    junkTag: p.clean({id: "t-1", role: "you",
      text: "x", device: "me@secretplace.example"}),
    junkLabel: p.label({id: "t-1", role: "you",
      text: "x", device: "tablet-tag-3"}, presence),
    devon: p.clean({id: "t-9", role: "devon",
      text: "ok", device: "phone-tag-1"}),
    deleted: p.label({id: "t-1", deleted: true,
      device: "phone-tag-1"}, presence),
    panelTotal: panel.total,
    panelLabel: panel.items.length
      ? p.item(panel.items[0]) : ""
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
        self.assertNotIn("Claimed", json.dumps(web))
        self.assertEqual(web["cleaned"]["device"],
                         "phone-tag-1")
        self.assertIn("Replying to you (sent on My Phone):",
                      web["named"])
        self.assertNotIn("sent on", web["legacy"])
        self.assertNotIn("device", web["junkTag"])
        self.assertNotIn("sent on", web["junkLabel"])
        self.assertNotIn("device", web["devon"])
        self.assertNotIn("sent on", web["deleted"])
        self.assertEqual(web["panelTotal"], 1)
        self.assertIn("quoting you (sent on My Phone):",
                      web["panelLabel"])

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

    def test_server_snapshot_tag_and_forgery(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            parent = adapter.record_transcript(
                "you", "ship it", device="phone-tag-1")
            snap = adapter.resolve_quote(parent["id"])
            self.assertEqual(snap["device"], "phone-tag-1")
            reply = adapter.record_transcript(
                "you", "on it", quote=snap,
                device="tablet-tag-3")
            self.assertEqual(reply["quote"]["device"],
                             "phone-tag-1")
            # Devon parent never names a device.
            devon = adapter.record_transcript(
                "devon", "ok", device="phone-tag-1")
            self.assertNotIn(
                "device",
                adapter.resolve_quote(devon["id"]))
            # Junk/claimed names strip in the cleaner.
            cleaned = web_mod._clean_quote({
                "id": parent["id"], "role": "you",
                "text": "ship it",
                "device": "me@secretplace.example",
                "name": "Claimed Name"})
            self.assertNotIn("device", cleaned)
            self.assertNotIn("name", cleaned)
            # Edit of parent rewrites snapshot, keeps origin;
            # delete makes it wordless, naming no device.
            adapter.edit_transcript_entry(
                parent["id"], "ship it now",
                device="tablet-tag-3")
            entries = adapter.transcript()["entries"]
            shown = [e for e in entries
                     if e["id"] == reply["id"]][0]
            self.assertEqual(shown["quote"]["device"],
                             "phone-tag-1")
            self.assertTrue(shown["quote"]["edited"])
            adapter.delete_transcript_entry(
                parent["id"], device="tablet-tag-3")
            entries = adapter.transcript()["entries"]
            shown = [e for e in entries
                     if e["id"] == reply["id"]][0]
            self.assertEqual(
                shown["quote"],
                {"id": parent["id"], "deleted": True})
            # Import claiming a quote device: target
            # unresolved here, so no device can be forged.
            result = adapter.import_transcript([{
                "id": "imported-1", "role": "you",
                "text": "hi",
                "quote": {"id": "ghost-1", "role": "you",
                          "text": "boo",
                          "device": "phone-tag-1"}}])
            self.assertEqual(result["imported"], 1)
            entries = adapter.transcript()["entries"]
            imported = [e for e in entries
                        if e["id"] == "imported-1"][0]
            self.assertEqual(
                imported["quote"],
                {"id": "ghost-1", "unresolved": True})

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("quoteDeviceName", source)
            self.assertIn("exportedQuote", source)
            self.assertIn("pendingReply.device", source)
            # reply bar paints through paintQuoteLabel
            # (audit88), which composes quoteLabel with
            # the presence-synced device name
            self.assertIn(
                "paintQuoteLabel(label, pendingReply)",
                source)
            self.assertIn(
                "quoteLabel(quote,",
                source)
        web_py = (ROOT / "nomorals/social/chat/web.py"
                  ).read_text()
        self.assertIn('entry.get("sent_device")', web_py)


if __name__ == "__main__":
    unittest.main()
