"""Devon web anchor focus identity in both UIs.

Before: audit24 tagged entry action *buttons* only. Rich-text
links and the media download anchor inside a bubble were plain
DOM nodes, so every transcript rebuild (any sync change, Devon
replying part by part) destroyed the focused link/download and
dropped keyboard focus to the page body; search repaint also
recreated links untagged. After: anchors carry an entry-id +
hashed-identity key (href for links, file name for downloads --
never the words themselves, and a blob URL that changes per
fetch is never the identity), duplicates keep occurrence, and
the existing stash/restore refocuses the same anchor, falling
back to the same entry's first remaining action.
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
// Anchor identity from either UI's classes; the identity
// string is hashed, never carried in the key.
const a = entryFocusAnchorAction(
  "chat-rich-link", "https://example.com/a", 0);
const b = entryFocusAnchorAction(
  "richlink", "https://example.com/a", 0);
assert.strictEqual(a, b);
assert.ok(/^link:[0-9a-f]{8}:0$/.test(a), a);
assert.ok(a.indexOf("example") < 0);
// A different href is a different anchor, even at the
// same position; a duplicate href keeps its occurrence.
assert.notStrictEqual(entryFocusAnchorAction(
  "chat-rich-link", "https://example.com/b", 0), a);
assert.ok(/:1$/.test(entryFocusAnchorAction(
  "chat-rich-link", "https://example.com/a", 1)));
// Download anchors: file name is the identity (the blob
// href changes per fetch and must not be).
const d = entryFocusAnchorAction(
  "chat-media-download", "Download report.pdf", 0);
assert.strictEqual(d, entryFocusAnchorAction(
  "mediadownload", "Download report.pdf", 0));
assert.ok(/^download:[0-9a-f]{8}:0$/.test(d), d);
assert.ok(d.indexOf("report") < 0);
// Junk classes / identities / occurrences have no action.
assert.strictEqual(entryFocusAnchorAction(
  "btn", "https://example.com/a", 0), null);
assert.strictEqual(entryFocusAnchorAction(
  "chat-rich-link", "", 0), null);
assert.strictEqual(entryFocusAnchorAction(
  "chat-rich-link", null, 0), null);
assert.strictEqual(entryFocusAnchorAction(
  "chat-rich-link", "https://example.com/a", -1), null);
assert.strictEqual(entryFocusAnchorAction(
  "chat-rich-link", "https://example.com/a", 1.5), null);
assert.strictEqual(entryFocusAnchorAction(
  "chat-rich-link", "https://example.com/a", 1000), null);
// Keys validate anchor actions and reject forgeries.
assert.strictEqual(entryFocusKey("e1", a), "e1|" + a);
assert.strictEqual(entryFocusKey("e1", d), "e1|" + d);
assert.strictEqual(entryFocusKey("e1", "link:xyz:0"),
  null);
assert.strictEqual(entryFocusKey("e1", "link:0123abcd"),
  null);
assert.strictEqual(entryFocusKey("e1",
  "download:0123abcd:1000"), null);
// Plan: exact anchor survives; anchor gone (edited out /
// search-painted) falls back to the same entry's first
// remaining action, never another entry's.
const E = ids => ids.map(id => ({id: id}));
const key = "b|" + a;
assert.strictEqual(entryFocusPlan(key, E(["a", "b"]),
  ["a|reply", "b|reply", key]), key);
assert.strictEqual(entryFocusPlan(key, E(["a", "b"]),
  ["a|reply", "b|reply", "b|copy"]), "b|reply");
assert.strictEqual(entryFocusPlan(key,
  [{id: "a"}, {id: "b", deleted: true}],
  ["a|reply", "b|reply"]), null);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Tagging covers anchors, not buttons only.
            self.assertRegex(
                source,
                r'querySelectorAll\("button, ?a"\)')
            self.assertIn("entryFocusAnchorAction(", source)
            # Search repaint recreates links: retag, and
            # stash/restore around search apply so a
            # focused anchor is not dropped by repaint.
            self.assertRegex(
                source,
                r"stashEntryFocus\(\);[^}]{0,80}"
                r"clearSearchPaint\(\)")
            self.assertIn("tagEntryFocus(", source)


if __name__ == "__main__":
    unittest.main()
