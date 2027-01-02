"""Devon web slash suggestions vs programmatic composer
writes (audit69).

Before: slashUpdate ran only on the composer's ``input``
event, and slashHide never invalidated the debounced
fetch. Dictation, emoji insert, a synced draft, restored
pending words, a stopped send, scheduling and sending
all write the composer without an ``input`` event, so
live suggestions kept the old query and stale indices:
dictating "llo world" after "/he" left "/he" suggestions
open and Enter completed them into "/help llo world",
mangling the dictated words. Deleting the slash or
pressing Esc inside the debounce window likewise let
the pending fetch reopen suggestions over text that no
longer asked for them.

After: slashHide invalidates the pending fetch, every
programmatic composer write refreshes live (open or
pending) suggestions from the current text/caret while
closed suggestions stay closed, and a pick refuses --
and refreshes -- when the current text/caret no longer
matches the info the suggestions were fetched for.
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
    return _slice(source, "/* slash:start",
                  "/* slash:end */")


class SlashWriteTests(unittest.TestCase):
    def test_pure_plans_identical_and_true(self):
        block = _block(JS)
        self.assertEqual(block, _block(CONSOLE))
        script = block + """
var info = slashQuery("/he", 3);
console.log(JSON.stringify({
  same: slashInfoSame(info, slashQuery("/he", 3)),
  diffQuery: slashInfoSame(info, slashQuery("/hel", 4)),
  diffCaret: slashInfoSame(info, slashQuery(" /he", 4)),
  junk: slashInfoSame(info, null),
  writeOpen: slashWritePlan(true, false),
  writePending: slashWritePlan(false, true),
  writeClosed: slashWritePlan(false, false),
  writeJunk: slashWritePlan("yes", 1),
  pickOk: slashPickPlan("/he", 3, info, "help"),
  pickDictated: slashPickPlan("/hello world", 12,
    info, "help"),
  pickEmoji: slashPickPlan("/he\\u{1f600}", 5,
    info, "help"),
  pickRestored: slashPickPlan("/he\\n\\nwords", 9,
    info, "help"),
  pickJunk: slashPickPlan(null, 0, info, "help")
}));"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        self.assertTrue(got["same"])
        self.assertFalse(got["diffQuery"])
        self.assertFalse(got["diffCaret"])
        self.assertFalse(got["junk"])
        self.assertTrue(got["writeOpen"]["update"])
        self.assertTrue(got["writePending"]["update"])
        self.assertFalse(got["writeClosed"]["update"])
        self.assertFalse(got["writeJunk"]["update"])
        self.assertTrue(got["pickOk"]["complete"])
        self.assertFalse(got["pickDictated"]["complete"])
        self.assertFalse(got["pickEmoji"]["complete"])
        self.assertFalse(got["pickRestored"]["complete"])
        self.assertFalse(got["pickJunk"]["complete"])

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            # Hiding invalidates the debounced fetch, so
            # Esc / deleting the slash / a write that
            # closes suggestions cannot be undone by a
            # stale render.
            hide = _slice(source, "function slashHide",
                          "function slashRender")
            self.assertIn("slashState.seq", hide, name)
            self.assertIn("clearTimeout", hide, name)
            self.assertIn("pending", hide, name)
            # Live suggestions refresh after programmatic
            # writes; closed ones stay closed.
            self.assertIn("function slashComposerWritten",
                          source, name)
            written = _slice(
                source, "function slashComposerWritten",
                "function slashUpdate")
            self.assertIn("slashWritePlan", written, name)
            self.assertIn("slashUpdate()", written, name)
            # Every programmatic composer writer calls it:
            # dictation, emoji, synced draft, restored
            # pending words, stopped send, schedule
            # clear, send clear, draft restore.
            self.assertGreaterEqual(
                source.count("slashComposerWritten()"), 8,
                name)
            # A pick re-checks the current text/caret
            # before completing with fetched indices.
            pick = _slice(source, "function slashPick",
                          "function slashComposerWritten")
            self.assertIn("slashPickPlan", pick, name)
            self.assertIn("slashUpdate()", pick, name)


if __name__ == "__main__":
    unittest.main()
