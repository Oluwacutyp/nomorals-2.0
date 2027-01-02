"""Devon web hash-history coherence.

Before: every deep-link mirror used replaceState,
so opening a panel, thread or Settings, jumping
to a message, or selecting a browser session,
pairing account or Status section left no history
entry — Back skipped straight past it (often out
of Devon) and Forward could not return.

After: discrete navigation pushes a history entry
so Back/Forward step through views, panels,
threads, Settings and selections. Transient
mirroring (search typing/filters, tabbing between
Settings fields), junk normalisation, and
applying a Back/Forward/pasted hash only replace
the current entry — applying never pushes, so the
Forward stack is never truncated. An unchanged,
malformed or credential-shaped hash is never
written and the query string is always dropped,
so no credential rides a history entry. Identical
pure logic both UIs; no server change. Landed
not live.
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
class HashHistoryLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "hash-history"),
            _extract(CONSOLE, "hash-history")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: hashHistoryCleanHash," +
    " mode: hashHistoryMode," +
    " action: hashHistoryAction," +
    " url: hashHistoryUrl," +
    " note: hashHistoryNoteText};");
  const p = fn();
  return {
    cleanChat: p.clean("#/chat"),
    cleanPanel: p.clean("#/chat/panel/home,pending"),
    cleanComposed: p.clean(
      "#/chat/panel/home/msg/abc/thread/def" +
      "/search/hello%20world~role-you" +
      "/settings/token"),
    cleanStatus: p.clean(
      "#/status/part/tools/settings/mode"),
    cleanBrowser: p.clean(
      "#/browser/session/My%20Session"),
    cleanPair: p.clean(
      "#/pair/account/whatsapp~personal"),
    cleanQuery: p.clean("#/chat?token=abc"),
    cleanCred: p.clean("#/chat/search/token%3Dabc"),
    cleanJunk: p.clean("#/bogus"),
    cleanDoubleSlash: p.clean("#/chat//panel/home"),
    cleanTrailing: p.clean("#/chat/panel/"),
    cleanType: p.clean(null),
    cleanLong: p.clean("#/chat/" + "a".repeat(4000)),
    modeNavigate: p.mode("navigate"),
    modeReplace: p.mode("replace"),
    modeJunk: p.mode("push"),
    modeType: p.mode(null),
    pushPanel: p.action("#/chat",
      "#/chat/panel/home", "navigate", false),
    pushClose: p.action("#/chat/panel/home",
      "#/chat", "navigate", false),
    pushSettings: p.action("#/status",
      "#/status/settings/token", "navigate", false),
    replaceSearch: p.action("#/chat",
      "#/chat/search/hello", "replace", false),
    replaceApplying: p.action("#/chat/panel/home",
      "#/chat", "navigate", true),
    replaceJunkCurrent: p.action("#/bogus",
      "#/chat", "navigate", false),
    replaceModeJunk: p.action("#/chat",
      "#/chat/panel/home", "push", false),
    noneSame: p.action("#/chat/panel/home",
      "#/chat/panel/home", "navigate", false),
    noneCredWant: p.action("#/chat",
      "#/chat/search/token%3Dabc",
      "navigate", false),
    noneQueryWant: p.action("#/chat",
      "#/status?token=abc", "navigate", false),
    noneType: p.action("#/chat", null,
      "navigate", false),
    urlFull: p.url("/", "#/chat/panel/home"),
    urlQuery: p.url("/?token=abc",
      "#/chat/panel/home"),
    urlBadPath: p.url("https://evil.example",
      "#/chat"),
    urlCredWant: p.url("/",
      "#/chat/search/token%3Dabc"),
    note: p.note()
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
        self.assertEqual(r["cleanChat"], "#/chat")
        self.assertEqual(r["cleanPanel"],
                         "#/chat/panel/home,pending")
        self.assertIn("/settings/token",
                      r["cleanComposed"])
        self.assertEqual(
            r["cleanStatus"],
            "#/status/part/tools/settings/mode")
        self.assertEqual(
            r["cleanBrowser"],
            "#/browser/session/My%20Session")
        self.assertEqual(
            r["cleanPair"],
            "#/pair/account/whatsapp~personal")
        self.assertEqual(r["cleanQuery"], "")
        self.assertEqual(r["cleanCred"], "")
        self.assertEqual(r["cleanJunk"], "")
        self.assertEqual(r["cleanDoubleSlash"], "")
        self.assertEqual(r["cleanTrailing"], "")
        self.assertEqual(r["cleanType"], "")
        self.assertEqual(r["cleanLong"], "")
        self.assertEqual(r["modeNavigate"], "navigate")
        self.assertEqual(r["modeReplace"], "replace")
        self.assertEqual(r["modeJunk"], "replace")
        self.assertEqual(r["modeType"], "replace")
        self.assertEqual(r["pushPanel"], "push")
        self.assertEqual(r["pushClose"], "push")
        self.assertEqual(r["pushSettings"], "push")
        self.assertEqual(r["replaceSearch"], "replace")
        self.assertEqual(r["replaceApplying"],
                         "replace")
        self.assertEqual(r["replaceJunkCurrent"],
                         "replace")
        self.assertEqual(r["replaceModeJunk"],
                         "replace")
        self.assertEqual(r["noneSame"], "none")
        self.assertEqual(r["noneCredWant"], "none")
        self.assertEqual(r["noneQueryWant"], "none")
        self.assertEqual(r["noneType"], "none")
        self.assertEqual(r["urlFull"],
                         "/#/chat/panel/home")
        self.assertEqual(r["urlQuery"],
                         "/#/chat/panel/home")
        self.assertNotIn("abc", r["urlQuery"])
        self.assertEqual(r["urlBadPath"], "/#/chat")
        self.assertEqual(r["urlCredWant"], "")
        self.assertIn("Back and Forward", r["note"])
        self.assertIn("per keystroke", r["note"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("function hashHistoryWrite(",
                          source)
            self.assertIn("hashHistoryApplying = true",
                          source)
            self.assertIn(
                "function panelDeepLinkSync(mode)",
                source)
            self.assertIn(
                'panelDeepLinkSync("replace")', source)
            self.assertIn(
                'hashHistoryWrite(want, mode || '
                '"navigate")', source)
            # audit104: the sole query read is
            # share-in; deep links stay hash-only
            self.assertEqual(
                source.count("location.search"), 1)
            self.assertIn(
                "shareInPlan(location.search)", source)
            # no direct replaceState outside the shared
            # writer, except audit104 stripping share
            # params off the URL after applying them
            self.assertEqual(
                source.count("history.replaceState"), 1)
            self.assertNotIn("history.pushState",
                             source)
        # vercel: route + panel apply are guarded,
        # settings sync takes a mode, focus replaces
        self.assertIn("function routeApply()", JS)
        self.assertIn(
            "function panelDeepLinkApplyHash()", JS)
        self.assertIn(
            "function settingsDeepLinkSync(mode)", JS)
        self.assertIn(
            'settingsDeepLinkSync("replace")', JS)
        self.assertIn(
            'hashHistoryWrite("#/chat", "replace")',
            JS)
        self.assertIn("Back and Forward step", INDEX)
        # console: apply is guarded, hashchange kept
        self.assertIn(
            "function panelDeepLinkApplyHash()",
            CONSOLE)
        self.assertIn(
            'window.addEventListener("hashchange", '
            "panelDeepLinkApply)", CONSOLE)


if __name__ == "__main__":
    unittest.main()
