"""Devon web search deep-link coherence.

Before: panels, messages and threads deep-linked but
the transcript search did not — there was no Copy
search link and a pasted #/chat/search/<query>
opened plain chat with an empty search box.

After: typing/filtering mirrors the search in the
hash, composed with panels, message and thread
(#/chat/panel/home/msg/<id>/thread/<id>/search/
<encoded>~role-you,media,date-week); the search bar
carries Copy search link (origin + pathname + hash,
query string dropped); loading/pasting restores the
query and filters and runs the search in the
retained window; plain #/chat clears it. A
credential-shaped query never rides the link — it
is dropped and named, never echoed; unknown filter
tokens are dropped and counted. Identical pure
logic both UIs; no server change. Landed not live.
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
class SearchDeepLinkLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "panel-nav") + "\n" +
            _extract(JS, "panel-deeplink") + "\n" +
            _extract(JS, "msg-deeplink") + "\n" +
            _extract(JS, "thread-deeplink") + "\n" +
            _extract(JS, "search-deeplink"),
            _extract(CONSOLE, "panel-nav") + "\n" +
            _extract(CONSOLE, "panel-deeplink") + "\n" +
            _extract(CONSOLE, "msg-deeplink") + "\n" +
            _extract(CONSOLE, "thread-deeplink") + "\n" +
            _extract(CONSOLE, "search-deeplink")]
        self.assertEqual(
            _extract(JS, "search-deeplink"),
            _extract(CONSOLE, "search-deeplink"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {hash: searchDeepLinkHash," +
    " parse: searchDeepLinkParse," +
    " panelParse: panelDeepLinkParse," +
    " msgParse: msgDeepLinkParse," +
    " threadParse: threadDeepLinkParse," +
    " same: searchDeepLinkSame," +
    " clean: searchDeepLinkCleanQuery," +
    " url: searchDeepLinkUrl," +
    " feedback: searchDeepLinkFeedback," +
    " invalid: searchDeepLinkInvalidText};");
  const p = fn();
  return {
    hashQuery: p.hash([], "", "", "hello world", null),
    hashAll: p.hash(["home"], "m1", "t1", "a/b~c",
      {role: "you", media: true, date: "custom",
       from: "2027-01-02", to: "2027-01-01"}),
    hashCred: p.hash([], "", "", "token=abc",
      {saved: true}),
    hashFiltersOnly: p.hash([], "", "", "",
      {pinned: true, date: "week"}),
    hashEmpty: p.hash(["home"], "", "", "  ", null),
    hashCustomNoDays: p.hash([], "", "", "x",
      {date: "custom"}),
    parseQuery:
      p.parse("#/chat/search/hello%20world" +
        "~role-devon,media,date-week"),
    parseFiltersOnly: p.parse("#/chat/search/~saved"),
    parseCredJunk: p.parse(
      "#/chat/search/token%3Dabc~bogus,from-2027-02-30"),
    parseAnyOrder: p.parse(
      "#/chat/search/x/thread/t1/msg/m1/panel/home"),
    panelAnyOrder: p.panelParse(
      "#/chat/search/x/thread/t1/msg/m1/panel/home"),
    msgAnyOrder: p.msgParse(
      "#/chat/search/x/thread/t1/msg/m1/panel/home"),
    threadAnyOrder: p.threadParse(
      "#/chat/search/x/thread/t1/msg/m1/panel/home"),
    parsePlain: p.parse("#/chat"),
    parseDup: p.parse("#/chat/search/a/search/b"),
    parseOther: p.parse("#/status/search/x"),
    parseBadEnc: p.parse("#/chat/search/%E0%A4%A"),
    parseJunkType: p.parse(null),
    parseFromImpliesCustom:
      p.parse("#/chat/search/x~from-2027-01-03"),
    sameYes: p.same("x", {media: true},
      "x", {media: true}),
    sameNo: p.same("x", {media: true}, "y", null),
    cleanPassword: p.clean("password: hunter2"),
    cleanBearer: p.clean("bearer=abc"),
    cleanPlain: p.clean("  weekly report  "),
    cleanLong: p.clean("x".repeat(250)).length,
    urlFull: p.url("https://devon.example", "/chat",
      ["home"], "", "", "hi", null),
    urlQuery: p.url("https://devon.example",
      "/chat?token=zzz", [], "", "", "hi", null),
    urlBadOrigin: p.url("null", "/chat",
      [], "", "", "hi", null),
    feedbackOk: p.feedback(true, false),
    feedbackExcluded: p.feedback(true, true),
    feedbackBad: p.feedback(false, false),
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
        self.assertEqual(
            r["hashQuery"], "#/chat/search/hello%20world")
        self.assertEqual(
            r["hashAll"],
            "#/chat/panel/home/msg/m1/thread/t1/search/"
            "a%2Fb%7Ec~role-you,media,date-custom,"
            "from-2027-01-01,to-2027-01-02")
        # credential-shaped query excluded, filter rides
        self.assertEqual(r["hashCred"], "#/chat/search/~saved")
        self.assertEqual(
            r["hashFiltersOnly"],
            "#/chat/search/~pinned,date-week")
        self.assertEqual(r["hashEmpty"], "#/chat/panel/home")
        self.assertEqual(
            r["hashCustomNoDays"], "#/chat/search/x")
        self.assertEqual(
            r["parseQuery"]["query"], "hello world")
        self.assertEqual(
            r["parseQuery"]["filters"]["role"], "devon")
        self.assertTrue(r["parseQuery"]["filters"]["media"])
        self.assertEqual(
            r["parseQuery"]["filters"]["date"], "week")
        self.assertEqual(r["parseQuery"]["dropped"], 0)
        self.assertTrue(r["parseFiltersOnly"]["active"])
        self.assertTrue(
            r["parseFiltersOnly"]["filters"]["saved"])
        self.assertEqual(r["parseCredJunk"]["query"], "")
        self.assertFalse(r["parseCredJunk"]["active"])
        self.assertEqual(r["parseCredJunk"]["dropped"], 3)
        self.assertTrue(r["parseCredJunk"]["searchDropped"])
        self.assertEqual(r["parseAnyOrder"]["query"], "x")
        self.assertEqual(r["parseAnyOrder"]["dropped"], 0)
        self.assertEqual(
            r["panelAnyOrder"]["panels"], ["home"])
        self.assertEqual(r["msgAnyOrder"]["msg"], "m1")
        self.assertEqual(
            r["threadAnyOrder"]["thread"], "t1")
        self.assertFalse(r["parsePlain"]["active"])
        self.assertEqual(r["parseDup"]["query"], "a")
        self.assertTrue(r["parseDup"]["searchDropped"])
        self.assertEqual(r["parseOther"]["query"], "")
        self.assertTrue(r["parseOther"]["searchDropped"])
        self.assertTrue(r["parseBadEnc"]["searchDropped"])
        self.assertFalse(r["parseJunkType"]["active"])
        self.assertEqual(
            r["parseFromImpliesCustom"]["filters"]["date"],
            "custom")
        self.assertEqual(
            r["parseFromImpliesCustom"]["filters"]["from"],
            "2027-01-03")
        self.assertTrue(r["sameYes"])
        self.assertFalse(r["sameNo"])
        self.assertEqual(r["cleanPassword"], "")
        self.assertEqual(r["cleanBearer"], "")
        self.assertEqual(r["cleanPlain"], "weekly report")
        self.assertEqual(r["cleanLong"], 200)
        self.assertEqual(
            r["urlFull"],
            "https://devon.example/chat"
            "#/chat/panel/home/search/hi")
        self.assertNotIn("token=zzz", r["urlQuery"])
        self.assertEqual(
            r["urlBadOrigin"], "/chat#/chat/search/hi")
        self.assertEqual(
            r["feedbackOk"], "Search link copied")
        self.assertIn("without the query",
                      r["feedbackExcluded"])
        self.assertIn("Copy failed", r["feedbackBad"])
        self.assertIn("dropped", r["invalid"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn('"Copy search link"', source)
            self.assertIn(
                "searchDeepLinkParse(location.hash)", source)
            self.assertIn("searchDeepLinkMirror", source)
            self.assertIn(
                "searchDeepLinkApplyControls", source)
            self.assertIn(
                "searchDeepLinkHash(panelNavStack,", source)
            self.assertIn(
                "searchDeepLinkUrl(location.origin", source)
            self.assertIn("searchDeepLinkInvalidText()",
                          source)
            self.assertIn("hashHistoryWrite(want,", source)
            # audit104: the sole query read is
            # share-in; deep links stay hash-only
            self.assertEqual(
                source.count("location.search"), 1)
            self.assertIn(
                "shareInPlan(location.search)", source)
        self.assertIn('id="chat-search-link"', INDEX)
        self.assertIn('id="searchlink"', CONSOLE)
        # typing/filtering mirrors via applyTranscriptSearch
        self.assertIn(
            'if (typeof searchDeepLinkMirror === "function")',
            JS)
        self.assertIn(
            'if(typeof searchDeepLinkMirror==="function")',
            CONSOLE)


if __name__ == "__main__":
    unittest.main()
