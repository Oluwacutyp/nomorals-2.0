"""Devon web panel navigation coherence.

Before: 23 panels per UI stacked with no shared
navigation — Escape closed shortcuts/settings/
lightbox/emoji/reply/search but never a panel,
opening a panel left focus on the toggle, closing
via its Close button dropped focus to the page
body, and there was no close-all or open count.

After: one open stack reconciled from the bars'
real hidden state after every click. Opening a
panel moves focus into it (search, filter or
close), closing the panel that held focus returns
focus to its toggle, Escape closes the focused
else topmost panel without yanking focus from the
composer while typing outside a panel, and a
Close panels (n) button empties the stack.
Identical pure logic both UIs; textContent-only;
no server change.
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
HTML = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class PanelNavLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [_extract(JS, "panel-nav"),
                  _extract(CONSOLE, "panel-nav")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {keys: PANEL_NAV_KEYS," +
    " clean: panelNavClean, sync: panelNavSync," +
    " rec: panelNavReconcile," +
    " esc: panelNavEscapeTarget," +
    " label: panelNavLabel};");
  const p = fn();
  return {
    keyCount: p.keys.length,
    clean: p.clean(["home", "home", "bogus", 7, null,
      "stats"]),
    cleanJunk: p.clean("home"),
    syncKeepsOrder: p.sync(["pending", "home"],
      ["home", "pending", "marks"]),
    syncDropsClosed: p.sync(["home", "pending"],
      ["pending"]),
    openFocus: p.rec(["home"], ["home", "pending"],
      "home"),
    closeFocusReturn: p.rec(["home", "pending"],
      ["home"], "pending"),
    closeNoFocusSteal: p.rec(["home", "pending"],
      ["home"], null),
    noChange: p.rec(["home"], ["home"], "home"),
    escTop: p.esc(["home", "pending"], {}),
    escFocused: p.esc(["home", "pending"],
      {typing: true, focusKey: "home"}),
    escTypingOutside: p.esc(["home"],
      {typing: true, focusKey: null}),
    escJunkFocus: p.esc(["home"],
      {typing: false, focusKey: "bogus"}),
    escEmpty: p.esc([], {}),
    label0: p.label([]),
    label1: p.label(["home"]),
    label3: p.label(["home", "pending", "content"]),
    labelJunk: p.label(["bogus", "home", "home"])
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
        self.assertEqual(r["keyCount"], 23)
        self.assertEqual(r["clean"], ["home", "stats"])
        self.assertEqual(r["cleanJunk"], [])
        self.assertEqual(r["syncKeepsOrder"],
                         ["pending", "home", "marks"])
        self.assertEqual(r["syncDropsClosed"], ["pending"])
        self.assertEqual(r["openFocus"]["opened"],
                         ["pending"])
        self.assertEqual(r["openFocus"]["focus"],
                         "panel:pending")
        self.assertEqual(r["closeFocusReturn"]["focus"],
                         "toggle:pending")
        self.assertIsNone(r["closeNoFocusSteal"]["focus"])
        self.assertIsNone(r["noChange"]["focus"])
        self.assertEqual(r["escTop"]["key"], "pending")
        self.assertEqual(r["escTop"]["stack"], ["home"])
        self.assertEqual(r["escTop"]["focus"],
                         "toggle:pending")
        self.assertEqual(r["escFocused"]["key"], "home")
        self.assertIsNone(r["escTypingOutside"])
        self.assertEqual(r["escJunkFocus"]["key"], "home")
        self.assertIsNone(r["escEmpty"])
        self.assertEqual(r["label0"], "No panels open")
        self.assertEqual(
            r["label1"],
            "1 panel open — Esc closes Home")
        self.assertEqual(
            r["label3"],
            "3 panels open — Esc closes Content (topmost)")
        self.assertEqual(r["labelJunk"], r["label1"])


class PanelNavWiringTests(unittest.TestCase):
    def test_wiring_both_uis(self):
        for source, close_all in (
                (CONSOLE, "panelcloseall"),
                (JS, "chat-panel-close-all")):
            self.assertIn("var PANEL_NAV = [", source)
            self.assertIn("panelNavReconcile(panelNavStack",
                          source)
            self.assertIn("panelNavEscape(typing)", source)
            self.assertIn("panelNavCloseAll", source)
            self.assertIn(close_all, source)
            self.assertIn('"Close panels ("', source)
            self.assertIn('setAttribute("role", "region")',
                          source)
            # every registry key appears as a panel entry
            for key in ("saved", "remind", "gallery",
                        "home", "pending", "marks",
                        "conversation", "content",
                        "stats"):
                self.assertIn(f'"{key}"', source)
            # Escape layering: emoji before panels before
            # pending reply, in both UIs.
            panel = source.index("panelNavEscape(typing)")
            emoji = source.rindex("emojiSetOpen(false", 0,
                                  panel)
            reply = source.index("clearReply()", panel)
            self.assertLess(emoji, panel)
            self.assertLess(panel, reply)
        self.assertIn('id="panelcloseall"', CONSOLE)
        self.assertIn('id="chat-panel-close-all"', HTML)
        self.assertIn("open ", CONSOLE)
        # shortcuts overlay names the panel layer
        self.assertIn("panel), cancel", CONSOLE)
        self.assertIn("panel), cancel", JS)


if __name__ == "__main__":
    unittest.main()
