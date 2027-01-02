"""Devon web nav-bar focus vs sync rebuilds (audit70).

Before: favourites, recents, elsewhere and presence bars
rebuild wholesale on every transcript sync (~15s) and on
their own flush/beat settles. Only the device-name input
kept focus -- and even it lost its selection, collapsing
to the end. A keyboard user tabbed onto a favourite link
or its unpin button, the recents Clear button, the
Elsewhere link, or Save/Clear name lost focus to the page
body within seconds, every sync, and had to tab back from
the top.

After: every focusable in the four bars carries a stable
nav-focus key; each render stashes the focused key before
wiping and restores it after rebuilding when the same
control still exists. The device-name input also keeps
its selection. Junk keys never restore; a control that
is gone (unpinned, cleared, renamed away) restores
nothing rather than guessing.
"""
import json
import pathlib
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


def _block(source):
    return _slice(source, "/* navfocus:start",
                  "/* navfocus:end */")


class NavFocusTests(unittest.TestCase):
    def test_pure_plans_identical_and_true(self):
        block = _block(JS)
        self.assertEqual(block, _block(CONSOLE))
        script = block + """
var keys = [navFocusKey("favourites", "link", "#/chat"),
  navFocusKey("favourites", "drop", "#/chat"),
  navFocusKey("favourites", "toggle", ""),
  navFocusKey("recents", "clear", ""),
  navFocusKey("presence", "save", "")];
console.log(JSON.stringify({
  keys: keys,
  keepLink: navFocusPlan(keys[0], "favourites", keys),
  keepDrop: navFocusPlan(keys[1], "favourites", keys),
  wrongBar: navFocusPlan(keys[0], "recents", keys),
  gone: navFocusPlan(
    navFocusKey("favourites", "link", "#/gone"),
    "favourites", keys),
  junkBar: navFocusKey("nope", "link", "#/chat"),
  junkAction: navFocusKey("recents", "explode", ""),
  junkId: navFocusKey("recents", "link", "a|b"),
  junkSaved: navFocusPlan("favourites|link", 
    "favourites", keys),
  junkKeys: navFocusPlan(keys[0], "favourites", null),
  sel: navSelectionPlan(2, 5, 10),
  selClamp: navSelectionPlan(8, 99, 10),
  selSwap: navSelectionPlan(5, 2, 10),
  selJunk: navSelectionPlan("x", 2, 10)
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, check=True)
        got = json.loads(out.stdout)
        self.assertEqual(got["keepLink"], got["keys"][0])
        self.assertEqual(got["keepDrop"], got["keys"][1])
        self.assertIsNone(got["wrongBar"])
        self.assertIsNone(got["gone"])
        self.assertEqual(got["junkBar"], "")
        self.assertEqual(got["junkAction"], "")
        self.assertEqual(got["junkId"], "")
        self.assertIsNone(got["junkSaved"])
        self.assertIsNone(got["junkKeys"])
        self.assertEqual(got["sel"], {"start": 2, "end": 5})
        self.assertEqual(got["selClamp"],
                         {"start": 8, "end": 10})
        self.assertEqual(got["selSwap"],
                         {"start": 2, "end": 5})
        self.assertIsNone(got["selJunk"])

    def test_all_four_bars_wired_in_both_uis(self):
        for source in (JS, CONSOLE):
            for bar, render in (
                    ("favourites", "function favouritesRender"),
                    ("recents", "function recentsRender"),
                    ("elsewhere", "function placeRender"),
                    ("presence", "function presenceRender"),
                    ("breadcrumbs",
                     "function breadcrumbRender")):
                seg = _slice(source, render,
                             "\nfunction ", )
                # _slice stops at next function; render
                # bodies contain no nested top-level fn
                self.assertIn(
                    'navFocusStashBar("%s", nav)' % bar, seg)
                self.assertIn(
                    'navFocusRestoreBar("%s", nav)' % bar, seg)
            # every focusable tagged
            for tag in (
                    'navFocusTag(a, "favourites", "link"',
                    'navFocusTag(drop, "favourites", "drop"',
                    'navFocusTag(toggle, "favourites", '
                    '"toggle"',
                    'navFocusTag(a, "recents", "link"',
                    'navFocusTag(clear, "recents", "clear"',
                    'navFocusTag(a, "elsewhere", "link"',
                    'navFocusTag(input, "presence", "input"',
                    'navFocusTag(save, "presence", "save"',
                    'navFocusTag(clear, "presence", '
                    '"clear-name"',
                    'navFocusTag(a, "breadcrumbs", "link"'):
                self.assertIn(tag, source)
            # device-name selection preserved, not
            # collapsed to the end
            self.assertIn("navSelectionPlan(", source)
            self.assertNotIn(
                "input.setSelectionRange(input.value.length,",
                source)


if __name__ == "__main__":
    unittest.main()
