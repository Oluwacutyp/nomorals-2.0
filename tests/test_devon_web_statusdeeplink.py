"""Devon web status-section deep-link coherence.

Before: views deep-linked (#/status) and browser/
pairing cards did, but a Status section did not —
no Copy status link in either UI, and a pasted
#/status/part/health dropped the extra segments
as junk. No link could reopen Status on the same
section.

After: the selected section lives in the hash as
#/status/part/<health|database|activity|tools|
pages>, composed before any settings segment;
each section carries Copy status link (origin +
pathname + hash, query string dropped), loading
highlights/scrolls to the section. Only the fixed
section name ever rides the link — never a
version, process id, provider, event, tool name,
page address or any credential. Junk/duplicate
segments are dropped and named, never echoed.
The console has no Status view, so a status link
there is named and dropped, preserving chat
state. Identical pure logic both UIs; no server
change. Landed not live.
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
class StatusDeepLinkLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "status-deeplink"),
            _extract(CONSOLE, "status-deeplink")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: statusDeepLinkClean," +
    " decode: statusDeepLinkDecode," +
    " parse: statusDeepLinkParse," +
    " segment: statusDeepLinkSegment," +
    " hash: statusDeepLinkHash," +
    " url: statusDeepLinkUrl," +
    " feedback: statusDeepLinkFeedback," +
    " invalid: statusDeepLinkInvalidText," +
    " consoleText: statusDeepLinkConsoleText};");
  const p = fn();
  return {
    cleanHealth: p.clean(" Health "),
    cleanPages: p.clean("pages"),
    cleanBad: p.clean("secrets"),
    cleanCred: p.clean("token=abc"),
    cleanType: p.clean(null),
    decodeOk: p.decode("database"),
    decodeBad: p.decode("%E0%A4%A"),
    decodeCred: p.decode("token%3Dabc"),
    parseStatus: p.parse("#/status/part/health"),
    parseSettings: p.parse(
      "#/status/part/tools/settings/token"),
    parseChat: p.parse("#/chat/part/health"),
    parseDup: p.parse(
      "#/status/part/health/part/tools"),
    parseCred: p.parse(
      "#/status/part/token%3Dabc"),
    parseBogus: p.parse("#/status/part/bogus"),
    parseMissing: p.parse("#/status/part"),
    parseNone: p.parse("#/status"),
    parseType: p.parse(null),
    segmentOk: p.segment("activity"),
    segmentBad: p.segment("bogus"),
    segmentCred: p.segment("token=abc"),
    hashStatus: p.hash("#/status", "health"),
    hashSettings: p.hash(
      "#/status/settings/token", "database"),
    hashReplace: p.hash(
      "#/status/part/health", "pages"),
    hashClear: p.hash(
      "#/status/part/health/settings/mode", ""),
    hashChat: p.hash("#/chat", "health"),
    hashJunkBase: p.hash("#/bogus", "health"),
    hashCredBase: p.hash(
      "#/status?token=abc", "health"),
    urlFull: p.url("https://devon.example", "/",
      "#/status", "tools"),
    urlQuery: p.url("https://devon.example",
      "/?token=abc", "#/status", "tools"),
    urlBadOrigin: p.url("null", "/",
      "#/status", "tools"),
    feedbackOk: p.feedback(true),
    feedbackBad: p.feedback(false),
    invalid: p.invalid(),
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
        self.assertEqual(r["cleanHealth"], "health")
        self.assertEqual(r["cleanPages"], "pages")
        self.assertEqual(r["cleanBad"], "")
        self.assertEqual(r["cleanCred"], "")
        self.assertEqual(r["cleanType"], "")
        self.assertEqual(r["decodeOk"], "database")
        self.assertEqual(r["decodeBad"], "")
        self.assertEqual(r["decodeCred"], "")
        self.assertEqual(r["parseStatus"]["part"],
                         "health")
        self.assertEqual(r["parseStatus"]["dropped"], 0)
        self.assertEqual(r["parseSettings"]["part"],
                         "tools")
        self.assertEqual(
            r["parseSettings"]["dropped"], 0)
        self.assertEqual(r["parseChat"]["part"], "")
        self.assertTrue(r["parseChat"]["statusDropped"])
        self.assertEqual(r["parseDup"]["part"], "health")
        self.assertTrue(r["parseDup"]["statusDropped"])
        self.assertEqual(r["parseCred"]["part"], "")
        self.assertTrue(r["parseCred"]["statusDropped"])
        self.assertTrue(r["parseBogus"]["statusDropped"])
        self.assertTrue(
            r["parseMissing"]["statusDropped"])
        self.assertEqual(r["parseNone"]["part"], "")
        self.assertFalse(r["parseNone"]["statusDropped"])
        self.assertEqual(r["parseType"]["part"], "")
        self.assertEqual(r["segmentOk"],
                         "/part/activity")
        self.assertEqual(r["segmentBad"], "")
        self.assertEqual(r["segmentCred"], "")
        self.assertEqual(r["hashStatus"],
                         "#/status/part/health")
        self.assertEqual(
            r["hashSettings"],
            "#/status/part/database/settings/token")
        self.assertEqual(r["hashReplace"],
                         "#/status/part/pages")
        self.assertEqual(r["hashClear"],
                         "#/status/settings/mode")
        self.assertEqual(r["hashChat"], "#/chat")
        self.assertEqual(r["hashJunkBase"],
                         "#/status/part/health")
        self.assertEqual(r["hashCredBase"],
                         "#/status/part/health")
        self.assertNotIn("abc", r["hashCredBase"])
        self.assertEqual(
            r["urlFull"],
            "https://devon.example"
            "/#/status/part/tools")
        self.assertEqual(
            r["urlQuery"],
            "https://devon.example"
            "/#/status/part/tools")
        self.assertNotIn("abc", r["urlQuery"])
        self.assertEqual(
            r["urlBadOrigin"], "/#/status/part/tools")
        self.assertEqual(r["feedbackOk"],
                         "Status link copied")
        self.assertIn("Copy failed", r["feedbackBad"])
        self.assertIn("dropped", r["invalid"])
        self.assertIn("only has Chat",
                      r["consoleText"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                "statusDeepLinkParse(location.hash",
                source)
            # audit104: the sole query read is
            # share-in; deep links stay hash-only
            self.assertEqual(
                source.count("location.search"), 1)
            self.assertIn(
                "shareInPlan(location.search)", source)
            # Existing parsers skip the part pair.
            self.assertIn('parts[i] === "part"', source)
        self.assertIn("statusDeepLinkPart", JS)
        self.assertIn("statusDeepLinkPending", JS)
        self.assertIn("applyStatusDeepLink()", JS)
        self.assertIn("statusDeepLinkInvalidText()",
                      JS)
        self.assertIn('"Copy status link"', JS)
        self.assertIn("statusDeepLinkUrl(", JS)
        self.assertIn('data-status-part="activity"',
                      INDEX)
        self.assertIn('data-status-copy="tools"',
                      INDEX)
        self.assertIn("Copy status link", INDEX)
        self.assertIn(".status-part.linked", CSS)
        self.assertIn(".status-card.linked", CSS)
        self.assertIn("statusDeepLinkConsoleText()",
                      CONSOLE)


if __name__ == "__main__":
    unittest.main()
