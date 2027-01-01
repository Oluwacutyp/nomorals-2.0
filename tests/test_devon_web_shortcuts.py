"""Devon web keyboard shortcuts.

Before: no global shortcuts in either UI — search needed a
click, there was no shortcuts list, and Escape did nothing
for the settings modal or an emoji picker whose focus had
left the panel.

After: Ctrl/Cmd+K focuses transcript search (switching to
the chat view first in the web UI), Ctrl/Cmd+/ or plain ?
outside text fields toggles a shortcuts overlay listing the
real bindings, and Escape closes only the topmost open
layer. Local Escape handlers (slash, emoji, lightbox,
search) run first and preventDefault, so nothing
double-closes. Enter sends / Shift+Enter newline in the
composer are preserved. Nothing fires during IME
composition or with Alt held.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
INDEX = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class ShortcutsLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* shortcuts:start.*?/\* shortcuts:end \*/",
            source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(self._extract(JS), self._extract(CONSOLE),
                         "pure shortcuts block must be identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {SHORTCUT_BINDINGS, shortcutAction," +
    " shortcutTypingTarget};")();
  const a = f.shortcutAction;
  return {
    bindings: f.SHORTCUT_BINDINGS.map(function (p) {
      return p[0]; }),
    search: [
      a({key: "k", ctrlKey: true}, {}),
      a({key: "K", metaKey: true}, {typing: true}),
      a({key: "k"}, {}),
      a({key: "k", ctrlKey: true, shiftKey: true}, {}),
      a({key: "k", ctrlKey: true, altKey: true}, {}),
      a({key: "k", ctrlKey: true}, {overlay: true}),
      a({key: "k", ctrlKey: true}, {composing: true}),
      a({key: "k", ctrlKey: true, isComposing: true}, {}),
    ],
    help: [
      a({key: "/", ctrlKey: true}, {}),
      a({key: "/", metaKey: true}, {typing: true}),
      a({key: "?", ctrlKey: true, shiftKey: true}, {}),
      a({key: "?"}, {}),
      a({key: "?"}, {typing: true}),
      a({key: "?"}, {overlay: true}),
      a({key: "/", ctrlKey: true}, {blocked: true}),
      a({key: "/", ctrlKey: true, altKey: true}, {}),
      a({key: "/"}, {}),
    ],
    escape: [
      a({key: "Escape"}, {}),
      a({key: "Escape"}, {typing: true}),
      a({key: "Escape", ctrlKey: true}, {}),
      a({key: "Escape"}, {composing: true}),
    ],
    other: [
      a({key: "Enter"}, {typing: true}),
      a({key: "Enter", shiftKey: true}, {typing: true}),
      a(null, {}), a({}, {}), a({key: 42}, {}),
    ],
    typing: [
      f.shortcutTypingTarget("INPUT", false),
      f.shortcutTypingTarget("textarea", false),
      f.shortcutTypingTarget("SELECT", false),
      f.shortcutTypingTarget("DIV", true),
      f.shortcutTypingTarget("DIV", false),
      f.shortcutTypingTarget("BUTTON", false),
      f.shortcutTypingTarget(null, false),
    ],
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(["node", "-e", script,
                               json.dumps(blocks)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        first, second = json.loads(proc.stdout)
        self.assertEqual(first, second)
        self.assertIn("Ctrl/Cmd + K", first["bindings"])
        self.assertTrue(any("?" in b for b in first["bindings"]))
        self.assertTrue(any(b == "Esc" for b in first["bindings"]))
        self.assertTrue(any(b == "Enter" for b in first["bindings"]))
        self.assertTrue(any(b == "Shift + Enter"
                            for b in first["bindings"]))
        self.assertEqual(first["search"],
                         ["search", "search", None, None, None,
                          None, None, None])
        self.assertEqual(first["help"],
                         ["help", "help", "help", "help", None,
                          None, None, None, None])
        self.assertEqual(first["escape"],
                         ["escape", "escape", None, None])
        self.assertEqual(first["other"], [None] * 5)
        self.assertEqual(first["typing"],
                         [True, True, True, True, False, False,
                          False])

    def test_wiring_both_uis(self):
        # Buttons + overlays in both UIs.
        self.assertIn('id="shortcuts-btn"', INDEX)
        self.assertIn('id="shortcuts-modal"', INDEX)
        self.assertIn('id="shortcuts-list"', INDEX)
        self.assertIn(".shortcuts-list", CSS)
        self.assertIn('id="shortcutsbtn"', CONSOLE)
        self.assertIn('id="shortcutsmodal"', CONSOLE)
        self.assertIn('id="shortcutslist"', CONSOLE)
        for source in (JS, CONSOLE):
            # Global listener respects local handlers first.
            self.assertIn("defaultPrevented", source)
            self.assertIn("shortcutAction(ev", source)
            self.assertIn("SHORTCUT_BINDINGS.forEach", source)
            # Escape layering names every layer it can close.
            self.assertIn("setShortcutsOpen(false)", source)
            self.assertIn("closeLightbox()", source)
            self.assertRegex(source,
                             r"emojiSetOpen\(false,\s*true\)")
            self.assertIn("clearReply()", source)
            self.assertIn("clearTranscriptSearch()", source)
        # Web UI: settings layer + search focus switches view.
        self.assertIn("closeSettings()", JS)
        # Search focus switches view preserving the
        # composed panel/message/thread/search state.
        self.assertIn(
            "location.hash = searchDeepLinkHash(", JS)
        self.assertIn('$("chat-search")', JS)
        self.assertIn("wireShortcuts();", JS)
        # Enter sends / Shift+Enter newline preserved both UIs.
        self.assertIn(
            'if (ev.key === "Enter" && !ev.shiftKey)', JS)
        self.assertIn(
            'if(ev.key==="Enter"&&!ev.shiftKey)', CONSOLE)
        # Search Escape preventDefaults so layers don't double.
        self.assertIn(
            'ev.preventDefault();\n        clearTranscriptSearch();',
            JS)
        self.assertIn(
            "ev.preventDefault();clearTranscriptSearch();",
            CONSOLE)
        # Console script still parses.
        script = CONSOLE.split("<script>", 2)[-1].split(
            "</script>")[0]
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False) as fh:
            fh.write(script)
            path = fh.name
        proc = subprocess.run(["node", "--check", path],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
