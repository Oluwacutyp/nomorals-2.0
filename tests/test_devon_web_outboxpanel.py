"""Devon web outbox panel.

Before: queued offline sends lived only as transcript
bubbles with a per-bubble Cancel — no panel listing the
queue in order, no retry-now, no position/attempts view,
and flush removed the head by position, so cancelling
mid-flight could drop the next queued send unsent.

After: both UIs gain an Outbox (n) panel listing this
browser's queued sends in send order (position, preview,
attempts, queued time, attachment descriptors only)
with search, head-only Retry now (order never
leapfrogged), per-row Cancel queued (disabled for the
sending head), and honest this-browser-only scope.
Flush removes by client_id. Identical pure logic both
UIs; textContent-only; no server change.
"""
import json
import pathlib
import re
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class OutboxPanelLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = []
        for source in (JS, web_mod._CONSOLE_PAGE):
            blocks.append(
                _extract(source, "reply-quote") + "\n" +
                _extract(source, "outbox") + "\n" +
                _extract(source, "outbox-panel") + "\n" +
                _extract(source, "outboxsync"))
        # Pure panel block byte-identical in both UIs.
        self.assertEqual(
            _extract(JS, "outbox-panel"),
            _extract(web_mod._CONSOLE_PAGE, "outbox-panel"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const items = [
  {client_id: "c-head", label: "ship the Cat plan",
   attempts: 2, queued_ts: 1700000000000,
   payload: {text: "ship the Cat plan",
     reply_to: "e-1", token: "smuggled"}},
  {client_id: "c-voice", label: "[voice: note.ogg]",
   attempts: 0, queued_ts: 1700000060000,
   payload: {text: "", attachments: [
     {name: "note.ogg", mime: "audio/ogg",
      data_b64: "SECRETBYTES", voice: true},
     {name: "cat.png", mime: "image/png",
      data_b64: "MORESECRET", voice: false}]}},
  {client_id: "bad id!", label: "forged", attempts: 0,
   payload: {text: "forged"}},
  {client_id: "c-head", label: "dupe", attempts: 0,
   payload: {text: "dupe"}}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildOutboxPanel, outboxPanelHeader," +
    " outboxItemLabel, removeOutboxItem};");
  const api = f();
  const all = api.buildOutboxPanel(items, "", false);
  const busy = api.buildOutboxPanel(items, "", true);
  const cat = api.buildOutboxPanel(items, "CAT", false);
  const voice = api.buildOutboxPanel(items, "voice", false);
  const none = api.buildOutboxPanel(items, "zebra", false);
  const empty = api.buildOutboxPanel([], "", false);
  return {all, busy, cat, voice, none, empty,
    header: api.outboxPanelHeader(all),
    noneHeader: api.outboxPanelHeader(none),
    emptyHeader: api.outboxPanelHeader(empty),
    labels: all.items.map(api.outboxItemLabel),
    busyLabel: api.outboxItemLabel(busy.items[0]),
    afterCancelHead: api.removeOutboxItem(
      items, "c-head").map((i) => i.client_id),
    afterCancelNext: api.removeOutboxItem(
      items, "c-voice").map((i) => i.client_id)};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["all"]["total"], 2)
        self.assertEqual(
            [i["client_id"] for i in r["all"]["items"]],
            ["c-head", "c-voice"])
        self.assertEqual(
            [i["position"] for i in r["all"]["items"]],
            [1, 2])
        self.assertTrue(r["all"]["items"][0]["head"])
        self.assertFalse(r["all"]["items"][1]["head"])
        self.assertTrue(r["all"]["items"][0]["reply"])
        self.assertEqual(
            r["all"]["items"][1]["attachments"],
            [{"name": "note.ogg", "voice": True,
              "kind": "voice"},
             {"name": "cat.png", "voice": False,
              "kind": "image"}])
        # Payload bytes / smuggled fields never in rows.
        blob = json.dumps(r["all"])
        self.assertNotIn("SECRETBYTES", blob)
        self.assertNotIn("MORESECRET", blob)
        self.assertNotIn("smuggled", blob)
        self.assertNotIn("data_b64", blob)
        # Search covers words and attachment kind/name.
        self.assertEqual(
            [i["client_id"] for i in r["cat"]["items"]],
            ["c-head", "c-voice"])
        self.assertEqual(
            [i["client_id"] for i in r["voice"]["items"]],
            ["c-voice"])
        self.assertEqual(r["none"]["items"], [])
        self.assertIn("No queued message matches",
                      r["noneHeader"])
        # Busy marks only the head sending.
        self.assertTrue(r["busy"]["items"][0]["sending"])
        self.assertFalse(r["busy"]["items"][1]["sending"])
        self.assertIn("sending now", r["busyLabel"])
        # Honest scope words.
        self.assertIn("this browser only", r["header"])
        self.assertIn("have not reached Devon yet",
                      r["header"])
        self.assertIn("never leapfrogs", r["header"])
        self.assertIn("nothing queued", r["emptyHeader"])
        self.assertIn("#1 ship the Cat plan", r["labels"][0])
        self.assertIn("2 attempts", r["labels"][0])
        self.assertIn("waiting behind earlier",
                      r["labels"][1])
        # Remove-by-id: cancelling the head keeps the next
        # queued send; cancelling the next keeps the head.
        self.assertEqual(r["afterCancelHead"], ["c-voice"])
        self.assertEqual(r["afterCancelNext"], ["c-head"])


class OutboxPanelWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in ('id="chat-outbox-toggle"',
                       'id="chat-outbox-bar"',
                       'id="chat-outbox-search"',
                       'id="chat-outbox-retry"',
                       'id="chat-outbox-list"',
                       'id="chat-outbox-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderOutboxPanel",
                       "buildOutboxPanel(outbox,",
                       "outboxPanelHeader(panel)",
                       "outboxItemLabel(row)",
                       '"Retry now"', '"Cancel queued"',
                       "cb.disabled = row.sending",
                       "scheduleOutbox(0)",
                       "cancelQueued(cid)",
                       "removeOutboxItem(outbox, "
                       "item.client_id)"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="outboxtoggle"',
                       'id="outboxbar"',
                       'id="outboxsearch"',
                       'id="outboxretry"',
                       'id="outboxlist"',
                       'id="outboxclose"',
                       "renderOutboxPanel",
                       "buildOutboxPanel(outbox,",
                       "outboxPanelHeader(panel)",
                       "outboxItemLabel(row)",
                       '"Retry now"', '"Cancel queued"',
                       "cb.disabled=row.sending",
                       "scheduleOutbox(0)",
                       "cancelQueued(cid)",
                       "removeOutboxItem(outbox,"
                       "item.client_id)"):
            self.assertIn(needle, page)
        # Position-based head removal is gone from flush.
        self.assertNotIn("outbox = outbox.slice(1)", JS)
        self.assertNotIn("outbox=outbox.slice(1)", page)
        # Panel rows are textContent-only.
        self.assertNotIn("outboxlist\").innerHTML", page)
        self.assertNotIn('$("chat-outbox-list").innerHTML',
                         JS)


if __name__ == "__main__":
    unittest.main()
