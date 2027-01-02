"""Devon web message deep-link coherence.

Before: panels deep-linked (#/chat/panel/<keys>) but
no message did — there was no Copy link on an entry
and a pasted #/chat/msg/<id> opened plain chat.

After: synced entries carry Copy link (origin +
pathname + hash, query dropped so no credential can
ride it); the hash composes panels and message
(#/chat/panel/home/msg/<id>); loading/pasting jumps
to and outlines the entry in the retained window,
pending until it syncs in; junk/duplicate/
credential-shaped ids are dropped and named, a
missing message is named honestly, deleted is named
deleted. Queued/undelivered/deleted/id-less entries
get no button. Identical pure logic both UIs; no
server change. Landed not live.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
CSS = (ROOT / "web/vercel/styles.css").read_text()


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class MsgDeepLinkLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "panel-nav") + "\n" +
            _extract(JS, "panel-deeplink") + "\n" +
            _extract(JS, "msg-deeplink"),
            _extract(CONSOLE, "panel-nav") + "\n" +
            _extract(CONSOLE, "panel-deeplink") + "\n" +
            _extract(CONSOLE, "msg-deeplink")]
        self.assertEqual(
            _extract(JS, "msg-deeplink"),
            _extract(CONSOLE, "msg-deeplink"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {hash: msgDeepLinkHash," +
    " parse: msgDeepLinkParse," +
    " panelParse: panelDeepLinkParse," +
    " entryId: msgDeepLinkEntryId," +
    " url: msgDeepLinkUrl," +
    " feedback: msgDeepLinkFeedback," +
    " missing: msgDeepLinkMissingText," +
    " invalid: msgDeepLinkInvalidText};");
  const p = fn();
  return {
    hashMsg: p.hash([], "abc-123_X"),
    hashPanelMsg: p.hash(["home", "pending"], "m1"),
    hashJunkId: p.hash(["home"], "token=abc"),
    hashNoId: p.hash([], ""),
    hashLongId: p.hash([], "x".repeat(129)),
    parseMsg: p.parse("#/chat/msg/abc-123_X"),
    parsePanelMsg:
      p.parse("#/chat/panel/home,pending/msg/m1"),
    parseMsgPanel: p.parse("#/chat/msg/m1/panel/home"),
    panelParseMsgPanel:
      p.panelParse("#/chat/msg/m1/panel/home"),
    panelParsePanelMsg:
      p.panelParse("#/chat/panel/home/msg/m1"),
    parsePlain: p.parse("#/chat"),
    parseJunk: p.parse("#/chat/msg/token=abc"),
    parseDup: p.parse("#/chat/msg/m1/msg/m2"),
    parseOtherView: p.parse("#/status/msg/m1"),
    parseExtra: p.parse("#/chat/msg/m1/extra"),
    parseNoId: p.parse("#/chat/msg/"),
    parseJunkType: p.parse(null),
    entryOk: p.entryId({id: "m1"}),
    entryDeleted: p.entryId({id: "m1", deleted: true}),
    entryQueued: p.entryId({id: "m1", queued: true}),
    entryUndelivered:
      p.entryId({id: "m1", undelivered: true}),
    entryNoId: p.entryId({text: "hi"}),
    entryJunk: p.entryId({id: "a/b"}),
    urlFull: p.url("https://devon.example",
      "/chat", ["home"], "m1"),
    urlQueryDropped: p.url("https://devon.example",
      "/chat?token=abc", [], "m1"),
    urlBadOrigin: p.url("null", "/chat", [], "m1"),
    urlJunkOrigin: p.url("javascript:alert(1)",
      "/chat", [], "m1"),
    feedbackOk: p.feedback(true),
    feedbackBad: p.feedback(false),
    missing: p.missing(),
    invalid: p.invalid()
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["hashMsg"], "#/chat/msg/abc-123_X")
        self.assertEqual(
            r["hashPanelMsg"],
            "#/chat/panel/home,pending/msg/m1")
        # credential-shaped id never enters the hash
        self.assertEqual(r["hashJunkId"],
                         "#/chat/panel/home")
        self.assertEqual(r["hashNoId"], "#/chat")
        self.assertEqual(r["hashLongId"], "#/chat")
        self.assertEqual(r["parseMsg"]["msg"], "abc-123_X")
        self.assertEqual(r["parseMsg"]["dropped"], 0)
        self.assertEqual(r["parsePanelMsg"]["msg"], "m1")
        self.assertEqual(r["parseMsgPanel"]["msg"], "m1")
        self.assertEqual(
            r["panelParseMsgPanel"]["panels"], ["home"])
        self.assertEqual(
            r["panelParsePanelMsg"]["panels"], ["home"])
        self.assertEqual(r["parsePlain"]["msg"], "")
        self.assertEqual(r["parseJunk"]["msg"], "")
        self.assertTrue(r["parseJunk"]["msgDropped"])
        self.assertEqual(r["parseDup"]["msg"], "m1")
        self.assertTrue(r["parseDup"]["msgDropped"])
        self.assertEqual(r["parseOtherView"]["msg"], "")
        self.assertTrue(r["parseOtherView"]["msgDropped"])
        self.assertEqual(r["parseExtra"]["msg"], "m1")
        self.assertEqual(r["parseExtra"]["dropped"], 1)
        self.assertEqual(r["parseNoId"]["msg"], "")
        self.assertTrue(r["parseNoId"]["msgDropped"])
        self.assertEqual(r["parseJunkType"]["msg"], "")
        self.assertEqual(r["entryOk"], "m1")
        self.assertEqual(r["entryDeleted"], "")
        self.assertEqual(r["entryQueued"], "")
        self.assertEqual(r["entryUndelivered"], "")
        self.assertEqual(r["entryNoId"], "")
        self.assertEqual(r["entryJunk"], "")
        self.assertEqual(
            r["urlFull"],
            "https://devon.example/chat"
            "#/chat/panel/home/msg/m1")
        self.assertNotIn("token", r["urlQueryDropped"])
        self.assertEqual(r["urlBadOrigin"],
                         "/chat#/chat/msg/m1")
        self.assertNotIn("javascript", r["urlJunkOrigin"])
        self.assertEqual(r["feedbackOk"], "Link copied")
        self.assertIn("Copy failed", r["feedbackBad"])
        self.assertIn("retained transcript window",
                      r["missing"])
        self.assertIn("not valid", r["invalid"])


class MsgDeepLinkWiringTests(unittest.TestCase):
    def test_wiring_both_uis(self):
        for source in (CONSOLE, JS):
            self.assertIn("function copyLinkButton(", source)
            self.assertIn('"Copy link"', source)
            self.assertIn("msgDeepLinkEntryId(", source)
            self.assertIn("msgDeepLinkUrl(location.origin",
                          source)
            self.assertIn("location.pathname", source)
            self.assertIn("function msgDeepLinkPaint()",
                          source)
            self.assertIn("function msgDeepLinkSet(id)",
                          source)
            self.assertIn("msgDeepLinkParse(location.hash)",
                          source)
            self.assertIn("msgDeepLinkMissingText()",
                          source)
            self.assertIn("msgDeepLinkInvalidText()",
                          source)
            self.assertIn("That message was deleted.",
                          source)
            self.assertIn("scrollIntoView", source)
            # sync composes panels + message + thread,
            # query dropped
            self.assertIn(
                "searchDeepLinkHash(panelNavStack,", source)
            # query dropped via shared history writer
            self.assertIn("hashHistoryWrite(want,",
                          source)
            # audit104: the sole query read is
            # share-in; deep links stay hash-only
            self.assertEqual(
                source.count("location.search"), 1)
            self.assertIn(
                "shareInPlan(location.search)", source)
        # highlight classes styled in both UIs
        self.assertIn("chat-msg-current", JS)
        self.assertIn(".chat-row.chat-msg-current", CSS)
        self.assertIn("msgcurrent", CONSOLE)
        self.assertIn(".row.msgcurrent", CONSOLE)
        # pending jump repaints after transcript render
        self.assertIn(
            "msgDeepLinkPaint();\n"
            "    threadDeepLinkPaint();\n  }", JS)
        self.assertIn(
            "msgDeepLinkPaint();threadDeepLinkPaint();}",
            CONSOLE)


if __name__ == "__main__":
    unittest.main()
