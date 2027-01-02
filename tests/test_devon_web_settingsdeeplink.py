"""Devon web settings deep-link coherence.

Before: panels, messages, threads, search and views
deep-linked but Settings did not — the modal opened
only by clicking, the hash never reflected it, and
a pasted #/chat/settings/token was dropped as junk
segments. No link could reopen Settings on the
connection, token or mode section.

After: the open section lives in the hash as
#/<view>/settings/<section>, composed after any
panel/message/thread/search segments in chat;
opening, focusing a field and closing mirror it;
the modal carries Copy settings link (origin +
pathname + hash, query string dropped). Only the
three section names ever ride the link — never the
API address or token value — and junk, duplicate
or credential-shaped sections are dropped and
named, never echoed. The console has no Settings
modal, so a settings link there is named and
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
CONSOLE = web_mod._CONSOLE_PAGE


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class SettingsDeepLinkLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "settings-deeplink"),
            _extract(CONSOLE, "settings-deeplink")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: settingsDeepLinkClean," +
    " parse: settingsDeepLinkParse," +
    " segment: settingsDeepLinkSegment," +
    " hash: settingsDeepLinkHash," +
    " url: settingsDeepLinkUrl," +
    " focusId: settingsDeepLinkFocusId," +
    " feedback: settingsDeepLinkFeedback," +
    " invalid: settingsDeepLinkInvalidText," +
    " consoleText: settingsDeepLinkConsoleText};");
  const p = fn();
  return {
    cleanToken: p.clean("token"),
    cleanCase: p.clean(" MODE "),
    cleanJunk: p.clean("bogus"),
    cleanCred: p.clean("token=<redacted>"),
    cleanType: p.clean(null),
    parseChat: p.parse("#/chat/settings/token"),
    parseComposed: p.parse(
      "#/chat/panel/home/msg/m1/thread/t1" +
      "/search/x/settings/mode"),
    parseStatus: p.parse("#/status/settings/mode"),
    parseCase: p.parse("#/chat/settings/Token"),
    parseDup: p.parse(
      "#/chat/settings/token/settings/mode"),
    parseJunk: p.parse("#/chat/settings/bogus"),
    parseCred: p.parse("#/chat/settings/token=abc"),
    parseMissing: p.parse("#/chat/settings"),
    parseNone: p.parse("#/chat/panel/home"),
    parseType: p.parse(null),
    segmentMode: p.segment("mode"),
    segmentJunk: p.segment("bogus"),
    hashChat: p.hash("#/chat", "connection"),
    hashComposed: p.hash(
      "#/chat/panel/home/search/x", "token"),
    hashStatus: p.hash("#/status", "mode"),
    hashReplace: p.hash(
      "#/chat/settings/token", "mode"),
    hashClear: p.hash("#/chat/settings/token", ""),
    hashJunkBase: p.hash("#/bogus", "token"),
    hashCredBase: p.hash(
      "#/chat?token=<redacted>", "token"),
    urlFull: p.url("https://devon.example", "/",
      "#/status", "mode"),
    urlQuery: p.url("https://devon.example",
      "/?token=<redacted>", "#/chat", "token"),
    urlBadOrigin: p.url("null", "/", "#/pair",
      "connection"),
    focusConnection: p.focusId("connection"),
    focusToken: p.focusId("token"),
    focusMode: p.focusId("mode"),
    focusJunk: p.focusId("bogus"),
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
        self.assertEqual(r["cleanToken"], "token")
        self.assertEqual(r["cleanCase"], "mode")
        self.assertEqual(r["cleanJunk"], "")
        self.assertEqual(r["cleanCred"], "")
        self.assertEqual(r["cleanType"], "")
        self.assertEqual(r["parseChat"]["section"],
                         "token")
        self.assertEqual(r["parseChat"]["dropped"], 0)
        self.assertEqual(
            r["parseComposed"]["section"], "mode")
        self.assertEqual(
            r["parseComposed"]["dropped"], 0)
        self.assertEqual(r["parseStatus"]["view"],
                         "status")
        self.assertEqual(r["parseStatus"]["section"],
                         "mode")
        self.assertEqual(r["parseCase"]["section"],
                         "token")
        self.assertEqual(r["parseDup"]["section"],
                         "token")
        self.assertTrue(
            r["parseDup"]["settingsDropped"])
        self.assertEqual(r["parseJunk"]["section"], "")
        self.assertTrue(
            r["parseJunk"]["settingsDropped"])
        self.assertEqual(r["parseCred"]["section"], "")
        self.assertTrue(
            r["parseCred"]["settingsDropped"])
        self.assertTrue(
            r["parseMissing"]["settingsDropped"])
        self.assertEqual(r["parseNone"]["section"], "")
        self.assertFalse(
            r["parseNone"]["settingsDropped"])
        self.assertEqual(r["parseType"]["section"], "")
        self.assertEqual(r["segmentMode"],
                         "/settings/mode")
        self.assertEqual(r["segmentJunk"], "")
        self.assertEqual(r["hashChat"],
                         "#/chat/settings/connection")
        self.assertEqual(
            r["hashComposed"],
            "#/chat/panel/home/search/x/settings/token")
        self.assertEqual(r["hashStatus"],
                         "#/status/settings/mode")
        self.assertEqual(r["hashReplace"],
                         "#/chat/settings/mode")
        self.assertEqual(r["hashClear"], "#/chat")
        self.assertEqual(r["hashJunkBase"],
                         "#/chat/settings/token")
        self.assertEqual(r["hashCredBase"],
                         "#/chat/settings/token")
        self.assertNotIn("abc", r["hashCredBase"])
        self.assertEqual(
            r["urlFull"],
            "https://devon.example/#/status/settings/mode")
        self.assertEqual(
            r["urlQuery"],
            "https://devon.example/#/chat/settings/token")
        self.assertNotIn("abc", r["urlQuery"])
        self.assertEqual(
            r["urlBadOrigin"],
            "/#/pair/settings/connection")
        self.assertEqual(r["focusConnection"],
                         "set-api-base")
        self.assertEqual(r["focusToken"], "set-token")
        self.assertEqual(r["focusMode"], "set-mode")
        self.assertEqual(r["focusJunk"], "")
        self.assertEqual(r["feedbackOk"],
                         "Settings link copied")
        self.assertIn("Copy failed", r["feedbackBad"])
        self.assertIn("dropped", r["invalid"])
        self.assertIn("only has Chat",
                      r["consoleText"])
        self.assertIn("/settings", r["consoleText"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn(
                "settingsDeepLinkParse(location.hash",
                source)
            # audit104: the sole query read is
            # share-in; deep links stay hash-only
            self.assertEqual(
                source.count("location.search"), 1)
            self.assertIn(
                "shareInPlan(location.search)", source)
            # Existing parsers skip the settings pair.
            self.assertIn(
                'parts[i] === "settings"', source)
        # Vercel: route applies the section, modal
        # mirrors open/focus/close, Copy settings link.
        self.assertIn(
            "openSettings(settingsDeepLinkSection)", JS)
        self.assertIn("settingsDeepLinkInvalidText()",
                      JS)
        self.assertIn("settingsDeepLinkSync()", JS)
        self.assertIn(
            "settingsDeepLinkFocus(settingsDeepLinkSection)",
            JS)
        self.assertIn('id="settings-link"', INDEX)
        self.assertIn('"Copy settings link"', JS)
        self.assertIn(
            'data-settings-section="connection"', INDEX)
        self.assertIn(
            'data-settings-section="token"', INDEX)
        self.assertIn(
            'data-settings-section="mode"', INDEX)
        self.assertIn("never your address or token",
                      INDEX)
        # Console: settings link named and dropped.
        self.assertIn("settingsDeepLinkConsoleText()",
                      CONSOLE)
        self.assertIn("settingsParsed.settingsDropped",
                      CONSOLE)


if __name__ == "__main__":
    unittest.main()
