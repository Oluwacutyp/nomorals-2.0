"""Devon web forced-colors (audit83).

Before: neither UI had any forced-colors handling.
In Windows High Contrast / forced-colors mode the
browser strips author backgrounds, so every state
shown by background alone vanished: search-match
marks, the active slash item, the active nav link,
reaction-on, and emoji focus (background tint with
outline:none -- keyboard focus invisible).

After: each UI stylesheet carries a
@media (forced-colors: active) block that restates
those states in system colors (Highlight /
HighlightText for marks and active items, a real
Highlight outline for emoji focus, CanvasText /
ButtonText borders where a surface needs an edge).
Normal rendering is untouched.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CSS = (ROOT / "web/vercel/styles.css").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()


def _block(source):
    i = source.index("@media (forced-colors: active)")
    # Block runs to the end of its balanced braces.
    j = source.index("{", i)
    depth = 0
    for k in range(j, len(source)):
        if source[k] == "{":
            depth += 1
        elif source[k] == "}":
            depth -= 1
            if depth == 0:
                return source[i:k + 1]
    raise AssertionError("unbalanced forced-colors block")


class ForcedColorsTests(unittest.TestCase):
    def test_vercel_block(self):
        block = _block(CSS)
        # Search marks and active items stay visible.
        self.assertIn(".chat-search-mark", block)
        self.assertIn(".chat-slash-item.active", block)
        self.assertIn(".nav-link.active", block)
        self.assertIn("Highlight", block)
        self.assertIn("HighlightText", block)
        # Emoji focus gets a real outline, not tint-only.
        m = re.search(r"\.chat-emoji-item[^{]*\{([^}]*)\}",
                      block)
        self.assertIsNotNone(m)
        self.assertIn("outline", m.group(1))
        self.assertIn("Highlight", m.group(1))
        # Reaction-on and current-row outlines survive.
        self.assertIn(".chat-react-btn.chat-react-on",
                      block)

    def test_console_block(self):
        block = _block(PY)
        self.assertIn("mark.searchmark", block)
        self.assertIn(".slashitem.active", block)
        self.assertIn("Highlight", block)
        self.assertIn("HighlightText", block)
        m = re.search(r"button\.emojiitem[^{]*\{([^}]*)\}",
                      block)
        self.assertIsNotNone(m)
        self.assertIn("outline", m.group(1))
        self.assertIn("Highlight", m.group(1))
        self.assertIn("button.reactbtn.on", block)


if __name__ == "__main__":
    unittest.main()
