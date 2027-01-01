"""Devon web scheduled-row focus across list rebuilds.

Before: the scheduled list rebuilt every 30 seconds (and
on every presence-name render, search keystroke and
reschedule/cancel round-trip) with no button identity, so
a keyboard user tabbed to Reschedule/Cancel lost focus to
the page body on the next rebuild and Tab restarted from
the top. After: a pure identical schedfocus plan tags
each row button by scheduled id + action, stashes the
focused key before the rebuild and refocuses the same
button after; a row that fired or was cancelled elsewhere
invents no focus on another message's Cancel.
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
        block_app = _extract(JS, "schedfocus")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "schedfocus")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
const I = (id) => ({id: id, text: "hi " + id,
  send_at: 4102444700});
// Keys name one row button, never the words.
assert.strictEqual(scheduledFocusKey("s1", "cancel"),
  "s1|cancel");
assert.strictEqual(scheduledFocusKey("s1", "1h"), "s1|1h");
assert.strictEqual(scheduledFocusKey("s1", "tomorrow"),
  "s1|tomorrow");
assert.strictEqual(scheduledFocusKey("a b", "cancel"), "");
assert.strictEqual(scheduledFocusKey("s1", "delete"), "");
assert.strictEqual(scheduledFocusKey(null, "cancel"), "");
// Row still shown after a rebuild: same button refocuses,
// even when other rows arrived or left around it.
assert.strictEqual(
  scheduledFocusPlan("s1|cancel", [I("s0"), I("s1")]),
  "s1|cancel");
assert.strictEqual(
  scheduledFocusPlan("s1|1h", [I("s1")]), "s1|1h");
// Row fired / cancelled elsewhere / filtered out: no
// focus invented on another message's Cancel.
assert.strictEqual(
  scheduledFocusPlan("s1|cancel", [I("s2")]), null);
assert.strictEqual(scheduledFocusPlan("s1|cancel", []),
  null);
// Nothing focused / junk keys stay unfocused.
assert.strictEqual(scheduledFocusPlan(null, [I("s1")]),
  null);
assert.strictEqual(scheduledFocusPlan("junk", [I("s1")]),
  null);
assert.strictEqual(
  scheduledFocusPlan("s1|delete", [I("s1")]), null);
assert.strictEqual(scheduledFocusPlan("s1|cancel", null),
  null);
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
                'setAttribute("data-sched-focus"' in source)
            self.assertTrue(
                "scheduledFocusKey(item.id" in source)
            # Rebuild stashes before clearing, restores after.
            self.assertTrue("stashSchedFocus(" in source)
            self.assertTrue("restoreSchedFocus(" in source)
            self.assertTrue(
                "scheduledFocusPlan(" in source)


if __name__ == "__main__":
    unittest.main()
