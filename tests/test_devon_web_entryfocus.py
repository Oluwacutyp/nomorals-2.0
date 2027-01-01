"""Devon web entry-action focus identity in both UIs.

Before: entry action buttons (Reply/Copy/Edit/Delete/Pin/
Save/Remind/Thread/react/...) were plain DOM nodes with no
identity. Every transcript rebuild -- any message, edit or
delete syncing in, Devon replying part by part -- cleared
the log and destroyed the focused button, so keyboard
focus fell to the page body and the next Tab restarted
from the top of the page. The edit textarea, inline
players, lightbox, thread and reply bars already survive
rebuilds; the focused action button did not. After: each
action button carries an entry-id + action key, the
focused key is stashed before the clear and refocused
after the rebuild; if that exact action is gone (entry
deleted, action no longer offered) focus lands on the
same entry's first remaining action, never on another
entry's button.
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
        block_app = _extract(JS, "entryfocus")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "entryfocus")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Action identity from either UI's button classes; the
// Pin/Unpin and Save/Unsave label flips keep one action.
assert.strictEqual(entryFocusAction(
  "btn btn-ghost chat-reply-btn", "Reply"), "reply");
assert.strictEqual(entryFocusAction("reply", "Reply"),
  "reply");
assert.strictEqual(entryFocusAction(
  "btn btn-ghost chat-pin-btn", "Pin"), "pin");
assert.strictEqual(entryFocusAction(
  "btn btn-ghost chat-pin-btn", "Unpin"), "pin");
assert.strictEqual(entryFocusAction("pinbtn", "Unpin"),
  "pin");
assert.strictEqual(entryFocusAction(
  "btn btn-ghost chat-save-btn", "Unsave"), "save");
assert.strictEqual(entryFocusAction(
  "copybtn copylinkbtn", "Copy link"), "copy-link");
assert.strictEqual(entryFocusAction(
  "btn btn-ghost chat-copy-link-btn", "Copy link"),
  "copy-link");
assert.strictEqual(entryFocusAction(
  "btn btn-ghost chat-copy-btn", "Copy"), "copy");
// Edit / Save edit / Cancel share a class: text decides.
assert.strictEqual(entryFocusAction(
  "btn btn-ghost chat-edit-btn", "Edit"), "edit");
assert.strictEqual(entryFocusAction(
  "editbtn", "Save edit"), "edit-save");
assert.strictEqual(entryFocusAction(
  "editbtn", "Cancel"), "edit-cancel");
assert.strictEqual(entryFocusAction(
  "chat-cancel-queued", "Cancel queued"), "cancel-queued");
assert.strictEqual(entryFocusAction(
  "cancelqueued", "Cancel queued"), "cancel-queued");
assert.strictEqual(entryFocusAction(
  "chat-media-open", ""), "media-open");
assert.strictEqual(entryFocusAction(
  "mediaopen", ""), "media-open");
assert.strictEqual(entryFocusAction(
  "audiospeedbtn", "1x"), "audio-speed");
// Reactions keep their emoji; junk has no action.
assert.strictEqual(entryFocusAction(
  "btn btn-ghost chat-react-btn", "x", "🔥"),
  "react:🔥");
assert.strictEqual(entryFocusAction(
  "reactbtn", "x", "👍"), "react:👍");
assert.strictEqual(entryFocusAction(
  "btn btn-ghost chat-react-btn", "x", ""), null);
assert.strictEqual(entryFocusAction("btn", "Whatever"),
  null);
assert.strictEqual(entryFocusAction(null, null), null);
// Keys only for real entry ids and known actions.
assert.strictEqual(entryFocusKey("e1", "pin"), "e1|pin");
assert.strictEqual(entryFocusKey("e 1", "pin"), null);
assert.strictEqual(entryFocusKey("", "pin"), null);
assert.strictEqual(entryFocusKey("e1", "bogus"), null);
assert.strictEqual(entryFocusKey("e1", "react:🔥"),
  "e1|react:🔥");
// Plan: exact action survives the rebuild.
const E = ids => ids.map(id => ({id: id}));
assert.strictEqual(entryFocusPlan("b|pin", E(["a", "b"]),
  ["a|reply", "b|reply", "b|pin"]), "b|pin");
// Exact action gone but entry remains: same entry's first
// remaining action, never another entry's button.
assert.strictEqual(entryFocusPlan("b|edit", E(["a", "b"]),
  ["a|reply", "b|reply", "b|copy"]), "b|reply");
// Entry deleted/cleared/trimmed: no focus invented.
assert.strictEqual(entryFocusPlan("b|delete",
  [{id: "a"}, {id: "b", deleted: true}],
  ["a|reply", "b|reply"]), null);
assert.strictEqual(entryFocusPlan("b|pin", E(["a"]),
  ["a|reply"]), null);
// Junk saved keys / lists stay honest.
assert.strictEqual(entryFocusPlan(null, E(["a"]),
  ["a|reply"]), null);
assert.strictEqual(entryFocusPlan("junk", E(["a"]),
  ["a|reply"]), null);
assert.strictEqual(entryFocusPlan("a|pin", "junk",
  ["a|pin"]), null);
assert.strictEqual(entryFocusPlan("a|pin", E(["a"]),
  "junk"), null);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Buttons are tagged, focus stashed before the
            # rebuild clear and restored after it.
            self.assertIn("tagEntryFocus(", source)
            self.assertIn("stashEntryFocus()", source)
            self.assertIn("restoreEntryFocus()", source)
            self.assertIn("data-entry-focus", source)
            self.assertRegex(
                source,
                r"entryFocusPlan\(entryFocusStash,")


if __name__ == "__main__":
    unittest.main()
