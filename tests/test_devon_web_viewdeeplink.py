"""Devon web view deep-link coherence.

Before: panels, messages, threads and search
deep-linked but views only half did — an unknown or
credential-shaped view (#/bogus) silently opened
chat with the junk left in the address, extra
segments on #/status lingered unnamed, case variants
failed, the console ignored a non-chat view hash
entirely, and Status -> Chat (or Ctrl/Cmd+K from
another view) went to plain #/chat, destroying the
composed panel/message/thread/search state.

After: the view lives in the hash as #/chat,
#/status, #/browser or #/pair; case normalises,
unknown views and extra non-chat segments are
dropped and named, never echoed; the nav carries
Copy view link (origin + pathname + hash, query
string dropped; in chat the composed state rides);
the Chat nav link and Ctrl/Cmd+K preserve the
composed chat state; aria-current and the document
title follow the view (unread base title too); the
console names and drops a non-chat view link,
preserving chat state. Identical pure logic both
UIs; no server change. Landed not live.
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
INDEX = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class ViewDeepLinkLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "view-deeplink"),
            _extract(CONSOLE, "view-deeplink")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: viewDeepLinkClean," +
    " parse: viewDeepLinkParse," +
    " hash: viewDeepLinkHash," +
    " title: viewDeepLinkTitle," +
    " url: viewDeepLinkUrl," +
    " feedback: viewDeepLinkFeedback," +
    " invalid: viewDeepLinkInvalidText," +
    " extra: viewDeepLinkExtraText," +
    " consoleText: viewDeepLinkConsoleText};");
  const p = fn();
  return {
    cleanChat: p.clean("chat"),
    cleanCase: p.clean(" STATUS "),
    cleanJunk: p.clean("bogus"),
    cleanCred: p.clean("token=abc"),
    cleanType: p.clean(null),
    parseChat: p.parse("#/chat"),
    parseComposed: p.parse(
      "#/chat/panel/home/msg/m1/thread/t1/search/x"),
    parseStatus: p.parse("#/status"),
    parseCase: p.parse("#/Browser"),
    parseExtra: p.parse("#/pair/panel/home/junk"),
    parseJunk: p.parse("#/bogus/panel/home"),
    parseCred: p.parse("#/token=abc"),
    parseEmpty: p.parse(""),
    parseHashOnly: p.parse("#/"),
    parseJunkType: p.parse(null),
    parseChatJunk: p.parse("#/chat/junk"),
    hashStatus: p.hash("status"),
    hashCase: p.hash("PAIR"),
    hashJunk: p.hash("bogus"),
    titleChat: p.title("chat"),
    titlePair: p.title("pair"),
    titleJunk: p.title("bogus"),
    urlFull: p.url("https://devon.example", "/",
      "browser"),
    urlQuery: p.url("https://devon.example",
      "/?token=abc", "status"),
    urlBadOrigin: p.url("null", "/", "pair"),
    feedbackOk: p.feedback(true),
    feedbackBad: p.feedback(false),
    invalid: p.invalid(),
    extraText: p.extra(),
    consoleText: p.consoleText()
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
        self.assertEqual(r["cleanChat"], "chat")
        self.assertEqual(r["cleanCase"], "status")
        self.assertEqual(r["cleanJunk"], "")
        self.assertEqual(r["cleanCred"], "")
        self.assertEqual(r["cleanType"], "")
        self.assertEqual(r["parseChat"]["view"], "chat")
        self.assertTrue(r["parseChat"]["canonical"])
        self.assertEqual(r["parseChat"]["dropped"], 0)
        self.assertEqual(
            r["parseComposed"]["view"], "chat")
        self.assertTrue(r["parseComposed"]["canonical"])
        self.assertEqual(r["parseComposed"]["extra"], 0)
        self.assertEqual(r["parseStatus"]["view"], "status")
        self.assertTrue(r["parseStatus"]["canonical"])
        self.assertEqual(r["parseCase"]["view"], "browser")
        self.assertFalse(r["parseCase"]["canonical"])
        self.assertEqual(r["parseExtra"]["view"], "pair")
        self.assertEqual(r["parseExtra"]["extra"], 3)
        self.assertEqual(r["parseExtra"]["dropped"], 3)
        self.assertFalse(r["parseExtra"]["canonical"])
        self.assertEqual(r["parseJunk"]["view"], "chat")
        self.assertTrue(r["parseJunk"]["viewDropped"])
        self.assertEqual(r["parseJunk"]["dropped"], 3)
        self.assertTrue(r["parseCred"]["viewDropped"])
        self.assertEqual(r["parseEmpty"]["view"], "chat")
        self.assertFalse(r["parseEmpty"]["viewDropped"])
        self.assertFalse(r["parseEmpty"]["canonical"])
        self.assertFalse(r["parseHashOnly"]["viewDropped"])
        self.assertFalse(r["parseJunkType"]["viewDropped"])
        self.assertEqual(r["parseChatJunk"]["extra"], 1)
        self.assertEqual(r["hashStatus"], "#/status")
        self.assertEqual(r["hashCase"], "#/pair")
        self.assertEqual(r["hashJunk"], "#/chat")
        self.assertEqual(r["titleChat"], "Chat — Devon")
        self.assertEqual(r["titlePair"], "Pairing — Devon")
        self.assertEqual(r["titleJunk"], "Chat — Devon")
        self.assertEqual(
            r["urlFull"],
            "https://devon.example/#/browser")
        self.assertEqual(
            r["urlQuery"],
            "https://devon.example/#/status")
        self.assertNotIn("token", r["urlQuery"])
        self.assertEqual(r["urlBadOrigin"], "/#/pair")
        self.assertEqual(r["feedbackOk"], "View link copied")
        self.assertIn("Copy failed", r["feedbackBad"])
        self.assertIn("dropped", r["invalid"])
        self.assertIn("dropped", r["extraText"])
        self.assertIn("only has Chat", r["consoleText"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                "viewDeepLinkParse(location.hash", source)
            # audit104: the sole query read is
            # share-in; deep links stay hash-only
            self.assertEqual(
                source.count("location.search"), 1)
            self.assertIn(
                "shareInPlan(location.search)", source)
        # Vercel: strict route, normalise + name junk,
        # aria-current, per-view title, Copy view link,
        # Chat nav + Ctrl/Cmd+K preserve composed state.
        self.assertIn("viewDeepLinkInvalidText()", JS)
        self.assertIn("viewDeepLinkExtraText()", JS)
        # Route normalisation composes view +
        # browser session + settings segments.
        self.assertIn(
            "browserDeepLinkHash(", JS)
        self.assertIn(
            "viewDeepLinkHash(hash)", JS)
        self.assertIn('"aria-current", "page"', JS)
        self.assertIn(
            "unreadBaseTitle = viewDeepLinkTitle(hash)",
            JS)
        self.assertIn('id="view-link"', INDEX)
        self.assertIn('"Copy view link"', JS)
        # Copy view composes through the settings
        # deep link so an open section rides too.
        self.assertIn(
            "settingsDeepLinkUrl(location.origin", JS)
        self.assertIn(
            "viewDeepLinkHash(currentView)", JS)
        self.assertIn(
            'chatLink.setAttribute("href", want)', JS)
        self.assertNotIn(
            'location.hash = "#/chat"', JS)
        # Console: non-chat view named and dropped,
        # chat state preserved via the composed sync.
        self.assertIn("viewDeepLinkConsoleText()", CONSOLE)
        self.assertIn("viewParsed.viewDropped", CONSOLE)


if __name__ == "__main__":
    unittest.main()
