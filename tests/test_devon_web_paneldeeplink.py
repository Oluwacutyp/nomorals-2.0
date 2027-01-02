"""Devon web panel deep-link coherence.

Before: panels opened only by clicking; the URL
never reflected them, so a copied/bookmarked link
could not reopen Home/Pending/etc., and a pasted
#/chat/panel/... hash did nothing (routing read
the whole hash as a view name and fell back).

After: the hash mirrors the open stack as
#/chat/panel/<key>,<key> in open order (plain
#/chat when none) — a discrete toggle pushes a
history entry so Back/Forward step through
panels (hash-history lane), no hashchange loop,
query string
dropped so a credential can never ride in a copied
link. Loading/pasting a link opens exactly those
panels (focus into the topmost); unknown,
duplicate or junk keys are dropped and the hash
normalised; panels belong to chat only. Identical
pure logic both UIs; no server change.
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
class PanelDeepLinkLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "panel-nav") + "\n" +
            _extract(JS, "panel-deeplink"),
            _extract(CONSOLE, "panel-nav") + "\n" +
            _extract(CONSOLE, "panel-deeplink")]
        self.assertEqual(
            _extract(JS, "panel-deeplink"),
            _extract(CONSOLE, "panel-deeplink"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {hash: panelDeepLinkHash," +
    " parse: panelDeepLinkParse," +
    " same: panelDeepLinkSame};");
  const p = fn();
  return {
    hashNone: p.hash([]),
    hashTwo: p.hash(["home", "pending"]),
    hashJunk: p.hash(["bogus", "home", "home", 7]),
    hashJunkType: p.hash("home"),
    parsePlain: p.parse("#/chat"),
    parseEmpty: p.parse(""),
    parseJunkType: p.parse(null),
    parseTwo: p.parse("#/chat/panel/home,pending"),
    parseUnknown: p.parse("#/chat/panel/home,bogus,home"),
    parseOtherView: p.parse("#/status/panel/home"),
    parseNoKeys: p.parse("#/chat/panel/"),
    parseExtra: p.parse("#/chat/panel/home/extra"),
    parseCredentialish:
      p.parse("#/chat/panel/token=abc,home"),
    roundTrip: p.parse(p.hash(["marks", "stats"])),
    sameYes: p.same(["home", "pending"],
      ["home", "pending"]),
    sameOrder: p.same(["home", "pending"],
      ["pending", "home"]),
    sameJunk: p.same(["home", "bogus"], ["home"])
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
        self.assertEqual(r["hashNone"], "#/chat")
        self.assertEqual(r["hashTwo"],
                         "#/chat/panel/home,pending")
        self.assertEqual(r["hashJunk"],
                         "#/chat/panel/home")
        self.assertEqual(r["hashJunkType"], "#/chat")
        self.assertEqual(r["parsePlain"],
                         {"view": "chat", "panels": [],
                          "dropped": 0})
        self.assertEqual(r["parseEmpty"]["view"], "chat")
        self.assertEqual(r["parseJunkType"]["panels"], [])
        self.assertEqual(r["parseTwo"]["panels"],
                         ["home", "pending"])
        self.assertEqual(r["parseTwo"]["dropped"], 0)
        self.assertEqual(r["parseUnknown"]["panels"],
                         ["home"])
        self.assertEqual(r["parseUnknown"]["dropped"], 2)
        self.assertEqual(r["parseOtherView"]["view"],
                         "status")
        self.assertEqual(r["parseOtherView"]["panels"], [])
        self.assertEqual(r["parseOtherView"]["dropped"], 1)
        self.assertEqual(r["parseNoKeys"]["panels"], [])
        self.assertEqual(r["parseExtra"]["panels"],
                         ["home"])
        # a credential-shaped segment is just an unknown
        # key: dropped, never echoed into a rebuilt hash
        self.assertEqual(r["parseCredentialish"]["panels"],
                         ["home"])
        self.assertEqual(r["roundTrip"]["panels"],
                         ["marks", "stats"])
        self.assertTrue(r["sameYes"])
        self.assertFalse(r["sameOrder"])
        self.assertTrue(r["sameJunk"])


class PanelDeepLinkWiringTests(unittest.TestCase):
    def test_wiring_both_uis(self):
        for source in (CONSOLE, JS):
            self.assertIn(
                "function panelDeepLinkSync(mode)",
                source)
            self.assertIn("function panelDeepLinkApply()",
                          source)
            self.assertIn("hashHistoryWrite(want,",
                          source)
            # sync drops the query string via the
            # shared history writer (pathname + hash)
            self.assertIn("hashHistoryUrl(",
                          source)
            # applying guard stops click-reconcile loops
            self.assertIn("panelDeepLinkApplying = true",
                          source)
            self.assertIn("panelDeepLinkSync();", source)
            # no credential/search text is read into hash
            # audit104: the sole query read is
            # share-in; deep links stay hash-only
            self.assertEqual(
                source.count("location.search"), 1)
            self.assertIn(
                "shareInPlan(location.search)", source)
        # console: apply on load + hashchange
        self.assertIn(
            'window.addEventListener("hashchange", '
            "panelDeepLinkApply)", CONSOLE)
        # vercel: routing parses view, applies on chat
        self.assertIn("panelDeepLinkParse(location.hash",
                      JS)
        self.assertIn("panelDeepLinkApply();", JS)
        # vercel sync only while in chat view
        self.assertIn('currentView !== "chat"', JS)


if __name__ == "__main__":
    unittest.main()
