"""Devon web undelivered panel.

Before: finally-failed sends lived only as transcript
bubbles labelled undelivered — no panel listing them, no
resend (words had to be retyped; attachment labels could
be mistaken for words), no dismiss short of clearing the
browser transcript.

After: both UIs gain an Undelivered (n) panel listing
this browser's own failed sends with search, Resend for
plain text (queued behind earlier queued messages, never
leapfrogging; retryable failure re-queues, final refusal
stays undelivered in words) and Dismiss (entry plus its
paired Devon error note). Attachment sends say their
bytes were not kept and must be attached again; the
label is never resent. Identical pure logic both UIs;
textContent-only; no server change.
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


class UndeliveredPanelLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "undelivered-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "undelivered-panel")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {role: "user", text: "ship the Cat plan",
   undelivered: true, ts: 1700000000,
   quote: {id: "e-1", role: "devon", text: "hi"},
   token: "smuggled"},
  {role: "devon", undelivered: true,
   text: "That did not reach Devon: nope"},
  {role: "you", text: "[image: cat.png]",
   undelivered: true, ts: 1700000060},
  {role: "you", text: "caption words",
   undelivered: true,
   attachments: [{id: "m1", kind: "image",
     name: "dog.png", data_b64: "SECRETBYTES"}]},
  {role: "user", text: "still queued",
   undelivered: true, queued: true, client_id: "c-1"},
  {role: "devon", text: "a reply"},
  {role: "user", text: "gone", undelivered: true,
   deleted: true},
  {role: "user", text: "hand typed [image: cat.png] ok",
   undelivered: true}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildUndeliveredPanel," +
    " undeliveredPanelHeader, undeliveredItemLabel," +
    " undeliveredDismissIndexes," +
    " undeliveredAttachmentOnly};");
  const api = f();
  const all = api.buildUndeliveredPanel(entries, "");
  const cat = api.buildUndeliveredPanel(entries, "CAT");
  const none = api.buildUndeliveredPanel(entries, "zebra");
  const empty = api.buildUndeliveredPanel([], "");
  return {all, cat, none, empty,
    header: api.undeliveredPanelHeader(all),
    noneHeader: api.undeliveredPanelHeader(none),
    emptyHeader: api.undeliveredPanelHeader(empty),
    labels: all.items.map(api.undeliveredItemLabel),
    dismissFirst: api.undeliveredDismissIndexes(entries, 0),
    dismissAttach: api.undeliveredDismissIndexes(entries, 2),
    dismissNote: api.undeliveredDismissIndexes(entries, 1),
    dismissQueued: api.undeliveredDismissIndexes(entries, 4),
    attachOnly: [
      api.undeliveredAttachmentOnly("[voice: note.ogg]"),
      api.undeliveredAttachmentOnly(
        "[image: a.png] [document: b.pdf]"),
      api.undeliveredAttachmentOnly("words [image: a.png]"),
      api.undeliveredAttachmentOnly("plain words")]};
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
        # Own failed only: Devon note, queued, deleted and
        # normal entries never list.
        self.assertEqual(r["all"]["total"], 4)
        self.assertEqual(
            [i["index"] for i in r["all"]["items"]],
            [0, 2, 3, 7])
        # Plain text resends (quote rides); attachment-only
        # and descriptor-carrying sends do not.
        self.assertEqual(
            [i["resendable"] for i in r["all"]["items"]],
            [True, False, False, True])
        self.assertTrue(r["all"]["items"][0]["reply"])
        self.assertIn("attach the file again",
                      r["all"]["items"][1]["reason"])
        self.assertEqual(r["attachOnly"],
                         [True, True, False, False])
        # Bytes / smuggled fields never in rows.
        blob = json.dumps(r["all"])
        self.assertNotIn("SECRETBYTES", blob)
        self.assertNotIn("smuggled", blob)
        self.assertNotIn("data_b64", blob)
        # Search covers words and attachment names.
        self.assertEqual(
            [i["index"] for i in r["cat"]["items"]], [0, 2, 7])
        self.assertEqual(r["none"]["items"], [])
        self.assertIn("No undelivered message matches",
                      r["noneHeader"])
        # Honest scope words.
        self.assertIn("did not reach Devon", r["header"])
        self.assertIn("this browser only", r["header"])
        self.assertIn("never leapfrogging", r["header"])
        self.assertIn("nothing failed", r["emptyHeader"])
        self.assertIn("ship the Cat plan", r["labels"][0])
        self.assertIn("attempted", r["labels"][0])
        self.assertIn("reply", r["labels"][0])
        self.assertIn("attempt time not recorded",
                      r["labels"][3])
        # Dismiss takes the paired error note only.
        self.assertEqual(r["dismissFirst"], [0, 1])
        self.assertEqual(r["dismissAttach"], [2])
        self.assertEqual(r["dismissNote"], [])
        self.assertEqual(r["dismissQueued"], [])


class UndeliveredPanelWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in ('id="chat-undelivered-toggle"',
                       'id="chat-undelivered-bar"',
                       'id="chat-undelivered-search"',
                       'id="chat-undelivered-list"',
                       'id="chat-undelivered-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderUndeliveredPanel",
                       "buildUndeliveredPanel(chatTranscript,",
                       "undeliveredPanelHeader(panel)",
                       "undeliveredItemLabel(row)",
                       "resendUndelivered(idx)",
                       "dismissUndelivered(idx)",
                       '"Resend"', '"Dismiss"',
                       "rb.disabled = !row.resendable",
                       "queueSend(item, entry)",
                       "applySendSuccess(entry, resp,",
                       "isRetryableSendError(err)"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="undeliveredtoggle"',
                       'id="undeliveredbar"',
                       'id="undeliveredsearch"',
                       'id="undeliveredlist"',
                       'id="undeliveredclose"',
                       "renderUndeliveredPanel",
                       "buildUndeliveredPanel(transcript,",
                       "undeliveredPanelHeader(panel)",
                       "undeliveredItemLabel(row)",
                       "resendUndelivered(idx)",
                       "dismissUndelivered(idx)",
                       '"Resend"', '"Dismiss"',
                       "rb.disabled=!row.resendable",
                       "queueSend(item,entry)",
                       "applySendSuccess(entry,d,",
                       "isRetryableSendError(e)"):
            self.assertIn(needle, page)
        # Panel rows are textContent-only.
        self.assertNotIn("undeliveredlist\").innerHTML", page)
        self.assertNotIn(
            '$("chat-undelivered-list").innerHTML', JS)


if __name__ == "__main__":
    unittest.main()
