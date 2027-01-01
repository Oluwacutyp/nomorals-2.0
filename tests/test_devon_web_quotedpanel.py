"""Devon web quoted panel.

Before: entries quoting another message lived only as
transcript bubbles (and inside whole-thread views) — no
panel listing quoted replies, no jump to reply + quoted
parent pair, nothing naming a quoted parent outside the
retained window.

After: both UIs gain a Quoted (n) panel over the
retained window with search, in-window/outside filter,
Jump to reply and (only when present) Jump to quoted.
Quote words are the server-resolved snapshot already on
the entry; deleted/unresolved quotes are wordless;
queued/undelivered/deleted/forged replies never list.
Identical pure logic both UIs; textContent-only; no
server change.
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


class QuotedPanelLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "reply-quote") + "\n" +
            _extract(JS, "quoted-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "reply-quote") + "\n" +
            _extract(web_mod._CONSOLE_PAGE,
                     "quoted-panel")]
        self.assertEqual(
            _extract(JS, "quoted-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "quoted-panel"))
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {role: "devon", id: "p1", text: "the Cat plan",
   ts: 1700000000},
  {role: "user", id: "r1", text: "ship it",
   ts: 1700000060,
   quote: {id: "p1", role: "devon",
     text: "the Cat plan", token: "SECRETTOKEN"}},
  {role: "devon", id: "r2", text: "about that",
   quote: {id: "gone", role: "you",
     text: "older words"}},
  {role: "user", id: "r3", text: "sad",
   quote: {id: "p9", deleted: true,
     text: "SECRETDELETEDWORDS"}},
  {role: "devon", id: "r4", text: "hmm",
   quote: {id: "p8", unresolved: true}},
  {role: "user", id: "r5", text: "self",
   quote: {id: "r5", role: "you", text: "self"}},
  {role: "user", id: "r6", text: "queued reply",
   queued: true,
   quote: {id: "p1", role: "devon", text: "x"}},
  {role: "user", id: "r7", text: "failed reply",
   undelivered: true,
   quote: {id: "p1", role: "devon", text: "x"}},
  {role: "user", id: "r8", text: "",
   deleted: true,
   quote: {id: "p1", role: "devon", text: "x"}},
  {role: "stranger", id: "r9", text: "forged",
   quote: {id: "p1", role: "devon", text: "x"}},
  {role: "you", id: "r10", text: "caption words",
   quote: {id: "p1", role: "devon",
     text: "the Cat plan", edited: true},
   attachments: [{id: "m1", kind: "image",
     name: "dog.png", data_b64: "SECRETBYTES"}]},
  {role: "user", id: "r11", text: "bad quote",
   quote: {id: "bad id!", role: "devon",
     text: "x"}}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildQuotedPanel, quotedPanelHeader," +
    " quotedItemLabel};");
  const api = f();
  const all = api.buildQuotedPanel(entries, "", "all");
  const inw = api.buildQuotedPanel(
    entries, "", "in-window");
  const outw = api.buildQuotedPanel(
    entries, "", "outside");
  const cat = api.buildQuotedPanel(entries, "CAT", "all");
  const ship = api.buildQuotedPanel(
    entries, "ship", "all");
  const none = api.buildQuotedPanel(
    entries, "zebra", "all");
  const junk = api.buildQuotedPanel(
    entries, "", "junk-filter");
  const empty = api.buildQuotedPanel([], "", "all");
  return {all, inw, outw, cat, ship, none, junk, empty,
    header: api.quotedPanelHeader(all),
    noneHeader: api.quotedPanelHeader(none),
    emptyHeader: api.quotedPanelHeader(empty),
    labels: all.items.map(api.quotedItemLabel)};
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
        # Only real quoted replies list: self-quote,
        # queued, undelivered, deleted, forged-role and
        # bad-quote entries never list.
        self.assertEqual(r["all"]["total"], 5)
        self.assertEqual(r["all"]["inWindow"], 2)
        self.assertEqual(r["all"]["outside"], 3)
        self.assertEqual(
            [i["index"] for i in r["all"]["items"]],
            [1, 2, 3, 4, 10])
        self.assertEqual(
            [i["parentState"] for i in r["all"]["items"]],
            ["in-window", "outside", "deleted",
             "unresolved", "in-window"])
        self.assertEqual(
            [i["parentIndex"] for i in r["all"]["items"]],
            [0, -1, -1, -1, 0])
        self.assertEqual(
            [i["index"] for i in r["inw"]["items"]],
            [1, 10])
        self.assertEqual(
            [i["index"] for i in r["outw"]["items"]],
            [2, 3, 4])
        self.assertEqual(r["junk"]["filter"], "all")
        self.assertEqual(len(r["junk"]["items"]), 5)
        # Smuggled token/bytes and deleted quote words
        # never enter a row.
        blob = json.dumps(r["all"])
        self.assertNotIn("SECRETTOKEN", blob)
        self.assertNotIn("SECRETBYTES", blob)
        self.assertNotIn("SECRETDELETEDWORDS", blob)
        self.assertNotIn("data_b64", blob)
        # Search covers reply words and quoted words.
        self.assertEqual(
            [i["index"] for i in r["cat"]["items"]],
            [1, 10])
        self.assertEqual(
            [i["index"] for i in r["ship"]["items"]], [1])
        self.assertEqual(r["none"]["items"], [])
        self.assertIn("matches that search or filter",
                      r["noneHeader"])
        self.assertIn("retained window", r["header"])
        self.assertIn("server-resolved snapshot",
                      r["header"])
        self.assertIn("cannot be jumped to",
                      r["header"])
        self.assertIn("none in this window",
                      r["emptyHeader"])
        self.assertIn("you: ship it", r["labels"][0])
        self.assertIn("quoting Devon: the Cat plan",
                      r["labels"][0])
        self.assertIn("quoted message in this window",
                      r["labels"][0])
        self.assertIn("quoted message deleted",
                      r["labels"][2])
        self.assertIn("(edited)", r["labels"][4])
        self.assertIn("send time not recorded",
                      r["labels"][1])


class QuotedPanelWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in ('id="chat-quoted-toggle"',
                       'id="chat-quoted-bar"',
                       'id="chat-quoted-search"',
                       'id="chat-quoted-filter"',
                       'id="chat-quoted-list"',
                       'id="chat-quoted-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderQuotedPanel",
                       "buildQuotedPanel(chatTranscript,",
                       "quotedPanelHeader(panel)",
                       "quotedItemLabel(row)",
                       "jumpToQuotedReply(r)",
                       "jumpToQuotedParent(r)",
                       '"Jump to reply"',
                       '"Jump to quoted"',
                       "q.id === row.quoteId",
                       "entry.id === row.quoteId"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="quotedtoggle"',
                       'id="quotedbar"',
                       'id="quotedsearch"',
                       'id="quotedfilter"',
                       'id="quotedlist"',
                       'id="quotedclose"',
                       "renderQuotedPanel",
                       "buildQuotedPanel(transcript,",
                       "quotedPanelHeader(panel)",
                       "quotedItemLabel(row)",
                       "jumpToQuotedReply(r)",
                       "jumpToQuotedParent(r)",
                       '"Jump to reply"',
                       '"Jump to quoted"',
                       "q.id===row.quoteId",
                       "entry.id===row.quoteId"):
            self.assertIn(needle, page)
        self.assertNotIn('quotedlist").innerHTML', page)
        self.assertNotIn(
            '$("chat-quoted-list").innerHTML', JS)


if __name__ == "__main__":
    unittest.main()
