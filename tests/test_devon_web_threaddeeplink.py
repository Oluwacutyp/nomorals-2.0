"""Devon web thread deep-link coherence.

Before: panels and messages deep-linked but an open
reply thread did not — there was no Copy thread link
and a pasted #/chat/thread/<id> opened plain chat.

After: the thread head carries Copy thread link
(origin + pathname + hash, query dropped so no
credential can ride it); opening/closing a thread
mirrors it in the hash, composed with panels and
message (#/chat/panel/home/msg/<id>/thread/<id>);
loading/pasting opens the thread in the retained
window, pending until its focus syncs in;
junk/duplicate/credential-shaped ids are dropped and
named, a missing focus is named honestly. Identical
pure logic both UIs; no server change. Landed not
live.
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


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class ThreadDeepLinkLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "panel-nav") + "\n" +
            _extract(JS, "panel-deeplink") + "\n" +
            _extract(JS, "msg-deeplink") + "\n" +
            _extract(JS, "thread-deeplink"),
            _extract(CONSOLE, "panel-nav") + "\n" +
            _extract(CONSOLE, "panel-deeplink") + "\n" +
            _extract(CONSOLE, "msg-deeplink") + "\n" +
            _extract(CONSOLE, "thread-deeplink")]
        self.assertEqual(
            _extract(JS, "thread-deeplink"),
            _extract(CONSOLE, "thread-deeplink"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {hash: threadDeepLinkHash," +
    " parse: threadDeepLinkParse," +
    " panelParse: panelDeepLinkParse," +
    " msgParse: msgDeepLinkParse," +
    " entryId: threadDeepLinkEntryId," +
    " url: threadDeepLinkUrl," +
    " feedback: threadDeepLinkFeedback," +
    " missing: threadDeepLinkMissingText," +
    " invalid: threadDeepLinkInvalidText};");
  const p = fn();
  return {
    hashThread: p.hash([], "", "t-1_X"),
    hashAll: p.hash(["home"], "m1", "t1"),
    hashJunk: p.hash(["home"], "m1", "token=abc"),
    hashNoId: p.hash([], "m1", ""),
    hashLong: p.hash([], "", "x".repeat(129)),
    parseThread: p.parse("#/chat/thread/t-1_X"),
    parseAll:
      p.parse("#/chat/panel/home/msg/m1/thread/t1"),
    parseAnyOrder:
      p.parse("#/chat/thread/t1/msg/m1/panel/home"),
    panelAnyOrder:
      p.panelParse("#/chat/thread/t1/msg/m1/panel/home"),
    msgAnyOrder:
      p.msgParse("#/chat/thread/t1/msg/m1/panel/home"),
    parsePlain: p.parse("#/chat"),
    parseJunk: p.parse("#/chat/thread/token=abc"),
    parseDup: p.parse("#/chat/thread/t1/thread/t2"),
    parseOther: p.parse("#/status/thread/t1"),
    parseExtra: p.parse("#/chat/thread/t1/extra"),
    parseNoId: p.parse("#/chat/thread/"),
    parseJunkType: p.parse(null),
    entryOk: p.entryId({id: "t1"}),
    entryDeleted: p.entryId({id: "t1", deleted: true}),
    entryQueued: p.entryId({id: "t1", queued: true}),
    entryUndelivered:
      p.entryId({id: "t1", undelivered: true}),
    entryNoId: p.entryId({text: "hi"}),
    entryJunk: p.entryId({id: "a/b"}),
    urlFull: p.url("https://devon.example",
      "/chat", ["home"], "m1", "t1"),
    urlQuery: p.url("https://devon.example",
      "/chat?token=abc", [], "", "t1"),
    urlBadOrigin: p.url("null", "/chat", [], "", "t1"),
    urlJunkOrigin: p.url("javascript:alert(1)",
      "/chat", [], "", "t1"),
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
        self.assertEqual(r["hashThread"],
                         "#/chat/thread/t-1_X")
        self.assertEqual(
            r["hashAll"],
            "#/chat/panel/home/msg/m1/thread/t1")
        self.assertEqual(r["hashJunk"],
                         "#/chat/panel/home/msg/m1")
        self.assertEqual(r["hashNoId"], "#/chat/msg/m1")
        self.assertEqual(r["hashLong"], "#/chat")
        self.assertEqual(r["parseThread"]["thread"],
                         "t-1_X")
        self.assertEqual(r["parseThread"]["dropped"], 0)
        self.assertEqual(r["parseAll"]["thread"], "t1")
        self.assertEqual(r["parseAll"]["dropped"], 0)
        self.assertEqual(r["parseAnyOrder"]["thread"],
                         "t1")
        self.assertEqual(
            r["panelAnyOrder"]["panels"], ["home"])
        self.assertEqual(r["msgAnyOrder"]["msg"], "m1")
        self.assertEqual(r["parsePlain"]["thread"], "")
        self.assertEqual(r["parseJunk"]["thread"], "")
        self.assertTrue(r["parseJunk"]["threadDropped"])
        self.assertEqual(r["parseDup"]["thread"], "t1")
        self.assertTrue(r["parseDup"]["threadDropped"])
        self.assertEqual(r["parseOther"]["thread"], "")
        self.assertTrue(r["parseOther"]["threadDropped"])
        self.assertEqual(r["parseExtra"]["thread"], "t1")
        self.assertEqual(r["parseExtra"]["dropped"], 1)
        self.assertEqual(r["parseNoId"]["thread"], "")
        self.assertTrue(r["parseNoId"]["threadDropped"])
        self.assertEqual(r["parseJunkType"]["thread"], "")
        self.assertEqual(r["entryOk"], "t1")
        # a deleted focus still has an honest thread
        self.assertEqual(r["entryDeleted"], "t1")
        self.assertEqual(r["entryQueued"], "")
        self.assertEqual(r["entryUndelivered"], "")
        self.assertEqual(r["entryNoId"], "")
        self.assertEqual(r["entryJunk"], "")
        self.assertEqual(
            r["urlFull"],
            "https://devon.example/chat"
            "#/chat/panel/home/msg/m1/thread/t1")
        self.assertNotIn("token", r["urlQuery"])
        self.assertEqual(r["urlBadOrigin"],
                         "/chat#/chat/thread/t1")
        self.assertNotIn("javascript", r["urlJunkOrigin"])
        self.assertEqual(r["feedbackOk"],
                         "Thread link copied")
        self.assertIn("Copy failed", r["feedbackBad"])
        self.assertIn("retained transcript window",
                      r["missing"])
        self.assertIn("not valid", r["invalid"])


class ThreadDeepLinkWiringTests(unittest.TestCase):
    def test_wiring_both_uis(self):
        for source in (CONSOLE, JS):
            self.assertIn('"Copy thread link"', source)
            self.assertIn("threadDeepLinkEntryId(", source)
            self.assertIn(
                "threadDeepLinkUrl(location.origin", source)
            self.assertIn("location.pathname", source)
            self.assertIn("function threadDeepLinkPaint()",
                          source)
            self.assertIn(
                "threadDeepLinkParse(location.hash)", source)
            self.assertIn("threadDeepLinkMissingText()",
                          source)
            self.assertIn("threadDeepLinkInvalidText()",
                          source)
            # sync composes panels + message + thread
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
            # open/close mirror the thread in the hash
            self.assertIn("threadDeepLinkId =", source)
            self.assertIn("panelDeepLinkSync();", source)
        # pending thread opens after transcript render
        self.assertIn(
            "msgDeepLinkPaint();\n"
            "    threadDeepLinkPaint();\n  }", JS)
        self.assertIn(
            "msgDeepLinkPaint();threadDeepLinkPaint();}",
            CONSOLE)


if __name__ == "__main__":
    unittest.main()
