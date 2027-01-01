"""Devon web pin/saved/reminder row focus across rebuilds.

Before: the pin, saved and reminder panels rebuilt on
every transcript sync (any message arriving, Devon
replying), presence render, search keystroke and
unpin/unsave/snooze/cancel round-trip, with no button
identity, so a keyboard user tabbed to a row's Jump,
Unpin, Unsave, Snooze or Cancel lost focus to the page
body and Tab restarted from the top. After: a pure
identical markfocus plan tags each row button by panel +
row id + action, stashes the focused key before the
rebuild and refocuses the same button after; a row that
was unpinned/unsaved/cancelled elsewhere or filtered out
invents no focus on another message's button.
"""
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()


def _extract(source, marker):
    m = re.search(
        r"/\* " + marker + r":start.*?/\* " + marker +
        r":end \*/", source, re.S)
    assert m is not None, marker
    return m.group(0)


class UiLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis_identical_and_node(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        block_app = _extract(JS, "markfocus")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "markfocus")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Keys name one row button, never the words.
assert.strictEqual(markFocusKey("pin", "e1", "unpin"),
  "pin|e1|unpin");
assert.strictEqual(markFocusKey("saved", "e1", "jump"),
  "saved|e1|jump");
assert.strictEqual(markFocusKey("remind", "r1", "1h"),
  "remind|r1|1h");
assert.strictEqual(
  markFocusKey("remind", "r1", "tomorrow"),
  "remind|r1|tomorrow");
assert.strictEqual(markFocusKey("remind", "r1", "cancel"),
  "remind|r1|cancel");
// Wrong panel/action pairings and junk are refused.
assert.strictEqual(markFocusKey("pin", "e1", "cancel"), "");
assert.strictEqual(markFocusKey("saved", "e1", "unpin"), "");
assert.strictEqual(markFocusKey("remind", "r1", "unsave"),
  "");
assert.strictEqual(markFocusKey("nope", "e1", "jump"), "");
assert.strictEqual(markFocusKey("pin", "a b", "jump"), "");
assert.strictEqual(markFocusKey("pin", null, "jump"), "");
// Row still shown after a rebuild: same button refocuses,
// even when other rows arrived or left around it.
assert.strictEqual(
  markFocusPlan("pin|e1|unpin", "pin", ["e0", "e1"]),
  "pin|e1|unpin");
assert.strictEqual(
  markFocusPlan("remind|r1|cancel", "remind", ["r1"]),
  "remind|r1|cancel");
// Row gone / filtered out: no focus invented on another
// message's button.
assert.strictEqual(
  markFocusPlan("pin|e1|unpin", "pin", ["e2"]), null);
assert.strictEqual(
  markFocusPlan("saved|e1|unsave", "saved", []), null);
// A key from another panel never restores here.
assert.strictEqual(
  markFocusPlan("pin|e1|jump", "saved", ["e1"]), null);
// Nothing focused / junk keys stay unfocused.
assert.strictEqual(markFocusPlan(null, "pin", ["e1"]), null);
assert.strictEqual(markFocusPlan("junk", "pin", ["e1"]),
  null);
assert.strictEqual(
  markFocusPlan("pin|e1|delete", "pin", ["e1"]), null);
assert.strictEqual(
  markFocusPlan("pin|e1|jump", "pin", null), null);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Row buttons carry their focus identity.
            self.assertTrue(
                'setAttribute("data-mark-focus"' in source)
            self.assertTrue(
                'markFocusKey("pin",' in source)
            self.assertTrue(
                'markFocusKey("saved",' in source)
            self.assertTrue(
                'markFocusKey("remind",'
                in source)
            # Rebuild stashes before clearing, restores after.
            self.assertTrue("stashMarkFocus(" in source)
            self.assertTrue("restoreMarkFocus(" in source)
            self.assertTrue("markFocusPlan(" in source)


if __name__ == "__main__":
    unittest.main()
