"""Devon web conversation overview.

Before: reply threads, quoted replies and
edited/deleted messages each lived in their own
panel with their own count; nothing answered
"how is this conversation threaded, what quotes
what, and what was edited or deleted" in one
place.

After: both UIs gain a Conversation (n) overview
over all three kinds — counts per kind, thread
message coverage, partial threads, quoted
in-window versus not, search with kind filter,
and per-row Open thread / Jump to reply / Jump
to message. Rows rebuild only through the
existing builders; forged, queued and
undelivered entries never list; words at/under a
clear floor stay hidden, including a quoted
parent under the floor; deleted rows stay
wordless; edited rows show current words only.
Identical pure logic both UIs; textContent-only;
no server change.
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


class ConversationOverviewLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        def block(source):
            return "\n".join(
                _extract(source, m) for m in (
                    "reply-quote", "timestamps",
                    "thread", "threads-panel",
                    "edited-panel", "quoted-panel",
                    "conversation-overview"))
        blocks = [block(JS), block(web_mod._CONSOLE_PAGE)]
        self.assertEqual(
            _extract(JS, "conversation-overview"),
            _extract(web_mod._CONSOLE_PAGE,
                     "conversation-overview"))
        script = r"""
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const entries = [
  {id: "e-cleared", seq: 2, role: "you",
   text: "cleared root words"},
  {id: "e-cr", seq: 3, role: "devon",
   text: "reply to cleared",
   quote: {id: "e-cleared", role: "you",
     text: "cleared root words",
     token: "SECRETTOKEN"}},
  {id: "e1", seq: 4, role: "you", ts: 1767225600,
   text: "zebra plan"},
  {id: "e2", seq: 5, role: "devon", edited: true,
   text: "zebra plan shipped",
   quote: {id: "e1", role: "you",
     text: "zebra plan"}},
  {id: "e3", seq: 6, role: "you", deleted: true,
   text: "SECRETDELETEDWORDS",
   quote: {id: "e2", role: "devon",
     text: "zebra plan shipped"}},
  {id: "e-r", seq: 7, role: "you",
   text: "after delete",
   quote: {id: "e3", deleted: true,
     text: "SECRETDELETEDWORDS"}},
  {id: "e-solo", seq: 8, role: "devon",
   text: "alone"},
  {id: "e-p", seq: 9, role: "devon",
   text: "partial reply",
   quote: {id: "e-gone", unresolved: true}},
  {id: "e-x", role: "system", text: "forged words"},
  {id: "e-q", seq: 11, role: "you", queued: true,
   text: "queued words",
   quote: {id: "e1", role: "you",
     text: "zebra plan"}},
  {id: "e-u", seq: 12, role: "you",
   undelivered: true, edited: true,
   text: "undelivered edited"}];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildConversationOverview," +
    " conversationOverviewLines," +
    " conversationRowLabel};")();
  const all = fns.buildConversationOverview(
    entries, 2, "", "all", "America/Denver");
  const zebra = fns.buildConversationOverview(
    entries, 2, "zebra", "all", "America/Denver");
  const deletedOnly = fns.buildConversationOverview(
    entries, 2, "", "deleted", "America/Denver");
  const none = fns.buildConversationOverview(
    entries, 2, "nope-nope", "all",
    "America/Denver");
  const junk = fns.buildConversationOverview(
    entries, 2, "", "bogus", "America/Denver");
  const empty = fns.buildConversationOverview(
    [], 0, "", "all", "");
  const forged = fns.buildConversationOverview(
    [{id: "e-x", role: "system", text: "forged"},
     {id: "e-q", role: "you", queued: true,
      edited: true, text: "queued"}],
    0, "", "all", "");
  return {all, zebra, deletedOnly, none, junk,
    empty, forged,
    lines: fns.conversationOverviewLines(all),
    noneLines: fns.conversationOverviewLines(none),
    emptyLines: fns.conversationOverviewLines(empty),
    labels: all.items.map(fns.conversationRowLabel)};
});
console.log(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        a, b = json.loads(result.stdout)
        self.assertEqual(a, b)
        r = a
        all_ = r["all"]
        # threads: cleared-reply partial, e1 chain
        # (e1,e2,e3,e-r), partial reply = 3 threads
        # covering 1+4+1 messages, 2 partial.
        # quoted: e-cr (parent under floor), e2
        # in-window, e-r deleted parent, e-p
        # unresolved = 4, 1 in / 3 out.
        # edited e2, deleted e3.
        self.assertEqual(all_["total"], 9)
        self.assertEqual(all_["counts"],
                         {"thread": 3, "quoted": 4,
                          "edited": 1, "deleted": 1})
        self.assertEqual(all_["threadMessages"], 6)
        self.assertEqual(all_["partialThreads"], 2)
        self.assertEqual(all_["quotedInWindow"], 1)
        self.assertEqual(all_["quotedOutside"], 3)
        self.assertEqual(
            [i["kind"] for i in all_["items"]],
            ["thread", "thread", "thread",
             "quoted", "quoted", "quoted", "quoted",
             "edited", "deleted"])
        blob = json.dumps(r)
        for secret in ("SECRETTOKEN",
                       "SECRETDELETEDWORDS",
                       "cleared root words",
                       "queued words", "forged words",
                       "undelivered edited"):
            self.assertNotIn(secret, blob)
        self.assertEqual(
            [i["kind"] for i in r["zebra"]["items"]],
            ["thread", "quoted", "edited"])
        self.assertEqual(
            [(i["kind"], i["entryId"])
             for i in r["deletedOnly"]["items"]],
            [("deleted", "e3")])
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["junk"]["kind"], "all")
        self.assertEqual(len(r["junk"]["items"]), 9)
        self.assertEqual(r["empty"]["total"], 0)
        self.assertEqual(r["forged"]["total"], 0)
        lines = "\n".join(r["lines"])
        self.assertIn("Conversation — 9 item(s)",
                      lines)
        self.assertIn("3 thread(s) covering 6 "
                      "message(s)", lines)
        self.assertIn("4 quoted replies (1 quoting "
                      "in this window, 3 not)", lines)
        self.assertIn("1 edited, 1 deleted", lines)
        self.assertIn("retained window", lines)
        self.assertIn("2 thread(s) are partial",
                      lines)
        self.assertIn("No conversation item matches",
                      "\n".join(r["noneLines"]))
        self.assertIn("no threads, quoted replies",
                      "\n".join(r["emptyLines"]))
        labels = "\n".join(r["labels"])
        self.assertIn("Thread ·", labels)
        self.assertIn("Quoted reply ·", labels)
        self.assertIn("Edited ·", labels)
        self.assertIn("Deleted ·", labels)
        self.assertIn("a message outside this window",
                      labels)


class ConversationOverviewWiringTests(
        unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in (
                'id="chat-conversation-toggle"',
                'id="chat-conversation-bar"',
                'id="chat-conversation-head"',
                'id="chat-conversation-search"',
                'id="chat-conversation-kind"',
                'id="chat-conversation-list"',
                'id="chat-conversation-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderConversationOverview",
                       "buildConversationOverview("
                       "chatTranscript,",
                       "conversationOverviewLines(ov)",
                       "conversationRowLabel(row)",
                       "conversationRowAction(r)",
                       '"Open thread"',
                       '"Jump to reply"',
                       '"Jump to message"',
                       "e.id === row.entryId",
                       "jumpToQuotedReply(row)",
                       "jumpToEditedItem(row)"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="conversationtoggle"',
                       'id="conversationbar"',
                       'id="conversationhead"',
                       'id="conversationsearch"',
                       'id="conversationkind"',
                       'id="conversationlist"',
                       'id="conversationclose"',
                       "renderConversationOverview",
                       "buildConversationOverview("
                       "transcript,",
                       "conversationOverviewLines(ov)",
                       "conversationRowLabel(row)",
                       "conversationRowAction(r)",
                       '"Open thread"',
                       '"Jump to reply"',
                       '"Jump to message"',
                       "e.id===row.entryId",
                       "jumpToQuotedReply(row)",
                       "jumpToEditedItem(row)"):
            self.assertIn(needle, page)
        self.assertNotIn(
            'conversationlist").innerHTML', page)
        self.assertNotIn(
            'chat-conversation-list").innerHTML', JS)


if __name__ == "__main__":
    unittest.main()
