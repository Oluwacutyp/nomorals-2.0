"""Devon web outbox/undelivered row focus across rebuilds.

Before: the outbox and undelivered panels rebuilt on every
transcript sync (any message arriving, Devon replying),
presence render, search keystroke and retry/resend/dismiss
round-trip, with no button identity, so a keyboard user
tabbed to a row's Retry, Cancel queued, Resend or Dismiss
lost focus to the page body and Tab restarted from the
top -- on the two panels whose buttons cancel or resend a
message that has not reached Devon. After: the pure
identical markfocus plan also tags those row buttons by
panel + client id + action, stashes the focused key
before the rebuild and refocuses the same button after;
a row that sent, was cancelled/dismissed elsewhere or was
filtered out invents no focus on another message's
Cancel or Dismiss.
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
// Keys name one pending row button, never the words.
assert.strictEqual(
  markFocusKey("outbox", "c1", "retry"),
  "outbox|c1|retry");
assert.strictEqual(
  markFocusKey("outbox", "c1", "cancel"),
  "outbox|c1|cancel");
assert.strictEqual(
  markFocusKey("undelivered", "c1", "resend"),
  "undelivered|c1|resend");
assert.strictEqual(
  markFocusKey("undelivered", "c1", "dismiss"),
  "undelivered|c1|dismiss");
// Wrong panel/action pairings and junk are refused.
assert.strictEqual(
  markFocusKey("outbox", "c1", "dismiss"), "");
assert.strictEqual(
  markFocusKey("undelivered", "c1", "cancel"), "");
assert.strictEqual(
  markFocusKey("outbox", "c1", "jump"), "");
assert.strictEqual(
  markFocusKey("outbox", "a b", "cancel"), "");
assert.strictEqual(
  markFocusKey("undelivered", "", "resend"), "");
assert.strictEqual(
  markFocusKey("undelivered", null, "resend"), "");
// Row still shown after a rebuild: same button refocuses,
// even when other rows arrived or left around it.
assert.strictEqual(
  markFocusPlan("outbox|c1|cancel", "outbox",
    ["c0", "c1"]),
  "outbox|c1|cancel");
assert.strictEqual(
  markFocusPlan("undelivered|c1|dismiss",
    "undelivered", ["c1"]),
  "undelivered|c1|dismiss");
// Row sent / cancelled / dismissed / filtered out: no
// focus invented on another message's button.
assert.strictEqual(
  markFocusPlan("outbox|c1|cancel", "outbox", ["c2"]),
  null);
assert.strictEqual(
  markFocusPlan("undelivered|c1|resend",
    "undelivered", []),
  null);
// A key from another panel never restores here, even
// with the same client id.
assert.strictEqual(
  markFocusPlan("outbox|c1|cancel", "undelivered",
    ["c1"]),
  null);
// Nothing focused / junk keys stay unfocused.
assert.strictEqual(
  markFocusPlan(null, "outbox", ["c1"]), null);
assert.strictEqual(
  markFocusPlan("outbox|c1|delete", "outbox", ["c1"]),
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
            # Pending row buttons carry their identity.
            self.assertTrue(
                'markFocusKey("outbox",' in source)
            self.assertTrue(
                'markFocusKey("undelivered",' in source)
            # Rebuild stashes before clearing, restores
            # after, for both pending panels.
            self.assertTrue(
                'stashMarkFocus("outbox",' in source)
            self.assertTrue(
                'restoreMarkFocus("outbox",' in source)
            self.assertTrue(
                'stashMarkFocus("undelivered",' in source)
            self.assertTrue(
                'restoreMarkFocus("undelivered",'
                in source)


if __name__ == "__main__":
    unittest.main()
