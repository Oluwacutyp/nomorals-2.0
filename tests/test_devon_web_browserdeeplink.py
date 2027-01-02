"""Devon web browser-session deep-link coherence.

Before: views deep-linked (#/browser) but a live
browser session card did not — no Copy browser
link in either UI, and a pasted
#/browser/session/<name> dropped the extra
segments as junk. No link could reopen Browser
on the same session card.

After: the selected session lives in the hash as
#/browser/session/<display-name>, composed before
any settings segment; each live card carries Copy
browser link (origin + pathname + hash, query
string dropped), loading highlights/scrolls to
the card while it is live and names it missing
when it is not. Only the session display name
ever rides the link — never the page URL, title,
tab id or any credential — and junk, duplicate
or credential-shaped names are dropped and
named, never echoed. The console has no Browser
view, so a browser link there is named and
dropped, preserving chat state. Identical pure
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
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class BrowserDeepLinkLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "browser-deeplink"),
            _extract(CONSOLE, "browser-deeplink")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: browserDeepLinkClean," +
    " decode: browserDeepLinkDecode," +
    " key: browserDeepLinkKey," +
    " match: browserDeepLinkMatch," +
    " parse: browserDeepLinkParse," +
    " segment: browserDeepLinkSegment," +
    " hash: browserDeepLinkHash," +
    " url: browserDeepLinkUrl," +
    " feedback: browserDeepLinkFeedback," +
    " invalid: browserDeepLinkInvalidText," +
    " missing: browserDeepLinkMissingText," +
    " consoleText: browserDeepLinkConsoleText};");
  const p = fn();
  const sessions = [
    {display: "main [api]", session: "main",
     tab_id: "t1", url: "https://example.com/",
     title: "Example"},
    {display: "worker", session: "worker",
     tab_id: "t2"},
    {display: "other", session: "main",
     tab_id: "t3"}];
  return {
    cleanPlain: p.clean(" main "),
    cleanDisplay: p.clean("main [api]"),
    cleanCred: p.clean("token=abc"),
    cleanUrl: p.clean("https://example.com"),
    cleanSlash: p.clean("a/b"),
    cleanLong: p.clean("x".repeat(121)),
    cleanType: p.clean(null),
    decodeDisplay: p.decode("main%20%5Bapi%5D"),
    decodeBad: p.decode("%E0%A4%A"),
    decodeCred: p.decode("token%3Dabc"),
    keyDisplay: p.key(sessions[0]),
    keySession: p.key({session: "solo"}),
    keyCred: p.key({display: "secret=abc",
      session: "solo"}),
    keyType: p.key(null),
    matchDisplay: p.match(sessions, "main [api]"),
    matchWorker: p.match(sessions, "worker"),
    matchAmbiguousSession: p.match(
      [{session: "main"}, {session: "main"}],
      "main"),
    matchTab: p.match(sessions, "t2"),
    matchMissing: p.match(sessions, "gone"),
    matchType: p.match(null, "main"),
    parseBrowser: p.parse(
      "#/browser/session/main%20%5Bapi%5D"),
    parseSettings: p.parse(
      "#/browser/session/worker/settings/token"),
    parseChat: p.parse("#/chat/session/worker"),
    parseDup: p.parse(
      "#/browser/session/worker/session/main"),
    parseCred: p.parse(
      "#/browser/session/token%3Dabc"),
    parseMissing: p.parse("#/browser/session"),
    parseNone: p.parse("#/browser"),
    parseType: p.parse(null),
    segmentDisplay: p.segment("main [api]"),
    segmentCred: p.segment("token=abc"),
    hashBrowser: p.hash("#/browser", "worker"),
    hashSettings: p.hash(
      "#/browser/settings/token", "worker"),
    hashReplace: p.hash(
      "#/browser/session/worker", "main [api]"),
    hashClear: p.hash(
      "#/browser/session/worker/settings/mode", ""),
    hashChat: p.hash("#/chat", "worker"),
    hashJunkBase: p.hash("#/bogus", "worker"),
    hashCredBase: p.hash(
      "#/browser?token=abc", "worker"),
    urlFull: p.url("https://devon.example", "/",
      "#/browser", "worker"),
    urlQuery: p.url("https://devon.example",
      "/?token=abc", "#/browser", "worker"),
    urlBadOrigin: p.url("null", "/",
      "#/browser", "worker"),
    feedbackOk: p.feedback(true),
    feedbackBad: p.feedback(false),
    invalid: p.invalid(),
    missing: p.missing(),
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
        self.assertEqual(r["cleanPlain"], "main")
        self.assertEqual(r["cleanDisplay"],
                         "main [api]")
        self.assertEqual(r["cleanCred"], "")
        self.assertEqual(r["cleanUrl"], "")
        self.assertEqual(r["cleanSlash"], "")
        self.assertEqual(r["cleanLong"], "")
        self.assertEqual(r["cleanType"], "")
        self.assertEqual(r["decodeDisplay"],
                         "main [api]")
        self.assertEqual(r["decodeBad"], "")
        self.assertEqual(r["decodeCred"], "")
        self.assertEqual(r["keyDisplay"], "main [api]")
        self.assertEqual(r["keySession"], "solo")
        self.assertEqual(r["keyCred"], "")
        self.assertEqual(r["keyType"], "")
        self.assertEqual(r["matchDisplay"], 0)
        self.assertEqual(r["matchWorker"], 1)
        self.assertEqual(r["matchAmbiguousSession"], -1)
        self.assertEqual(r["matchTab"], 1)
        self.assertEqual(r["matchMissing"], -1)
        self.assertEqual(r["matchType"], -1)
        self.assertEqual(r["parseBrowser"]["session"],
                         "main [api]")
        self.assertEqual(r["parseBrowser"]["dropped"], 0)
        self.assertEqual(r["parseSettings"]["session"],
                         "worker")
        self.assertEqual(r["parseSettings"]["dropped"], 0)
        self.assertEqual(r["parseChat"]["session"], "")
        self.assertTrue(r["parseChat"]["browserDropped"])
        self.assertEqual(r["parseDup"]["session"],
                         "worker")
        self.assertTrue(r["parseDup"]["browserDropped"])
        self.assertEqual(r["parseCred"]["session"], "")
        self.assertTrue(r["parseCred"]["browserDropped"])
        self.assertTrue(
            r["parseMissing"]["browserDropped"])
        self.assertEqual(r["parseNone"]["session"], "")
        self.assertFalse(r["parseNone"]["browserDropped"])
        self.assertEqual(r["parseType"]["session"], "")
        self.assertEqual(
            r["segmentDisplay"],
            "/session/main%20%5Bapi%5D")
        self.assertEqual(r["segmentCred"], "")
        self.assertEqual(r["hashBrowser"],
                         "#/browser/session/worker")
        self.assertEqual(
            r["hashSettings"],
            "#/browser/session/worker/settings/token")
        self.assertEqual(
            r["hashReplace"],
            "#/browser/session/main%20%5Bapi%5D")
        self.assertEqual(r["hashClear"],
                         "#/browser/settings/mode")
        self.assertEqual(r["hashChat"], "#/chat")
        self.assertEqual(r["hashJunkBase"],
                         "#/browser/session/worker")
        self.assertEqual(r["hashCredBase"],
                         "#/browser/session/worker")
        self.assertNotIn("abc", r["hashCredBase"])
        self.assertEqual(
            r["urlFull"],
            "https://devon.example/#/browser/session/worker")
        self.assertEqual(
            r["urlQuery"],
            "https://devon.example/#/browser/session/worker")
        self.assertNotIn("abc", r["urlQuery"])
        self.assertEqual(
            r["urlBadOrigin"],
            "/#/browser/session/worker")
        self.assertEqual(r["feedbackOk"],
                         "Browser link copied")
        self.assertIn("Copy failed", r["feedbackBad"])
        self.assertIn("dropped", r["invalid"])
        self.assertIn("not live", r["missing"])
        self.assertIn("only has Chat",
                      r["consoleText"])
        self.assertIn("/browser watch",
                      r["consoleText"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                "browserDeepLinkParse(location.hash",
                source)
            # audit104: the sole query read is
            # share-in; deep links stay hash-only
            self.assertEqual(
                source.count("location.search"), 1)
            self.assertIn(
                "shareInPlan(location.search)", source)
            # Existing parsers skip the session pair.
            self.assertIn(
                'parts[i] === "session"', source)
        # Vercel: route applies the session, cards
        # highlight/missing/Copy browser link, base
        # hash composes session before settings.
        self.assertIn("browserDeepLinkSession", JS)
        self.assertIn("browserDeepLinkPending", JS)
        self.assertIn("browserDeepLinkMatch(", JS)
        self.assertIn("browserDeepLinkMissingText()",
                      JS)
        self.assertIn("browserDeepLinkInvalidText()",
                      JS)
        self.assertIn('"Copy browser link"', JS)
        self.assertIn("browserDeepLinkUrl(", JS)
        self.assertIn("Copy browser link", INDEX)
        self.assertIn(".status-card.linked", CSS)
        # Console names/drops the link.
        self.assertIn("browserDeepLinkConsoleText()",
                      CONSOLE)


if __name__ == "__main__":
    unittest.main()
