"""Devon web coarse-pointer touch targets (audit98).

Before: neither UI had a ``(pointer: coarse)`` rule.
Message actions (Reply/Copy/Edit/Delete/Pin/Save/
React), panel jump/close rows, code-copy, favourite
pin/drop, breadcrumb/recent links and emoji cells
were roughly 24-36px tall -- mouse-sized targets on
the phones Devon is actually tapped on, where a
near-miss hits the neighbouring action instead.

After: under ``@media (pointer: coarse)`` only, both
UIs floor every button, select, text-entry control,
control link, checkbox/radio label and audio player
at 44px, and the emoji grid reflows to 44px cells
instead of squeezing eight columns. Fine-pointer
(mouse) rendering is untouched; inline links inside
message text stay inline.
"""
import pathlib
import re
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _coarse_block(source):
    match = re.search(
        r"@media \(pointer: coarse\) \{(.*?)\n\}",
        source, re.S)
    assert match, "coarse-pointer block missing"
    return match.group(1)


class TouchTargetTests(unittest.TestCase):
    def test_vercel_coarse_targets(self):
        # The gap: small mouse-sized action rows exist
        # outside the coarse block.
        self.assertIn(
            ".chat-reply-btn, .chat-copy-btn, "
            ".chat-listen-btn { margin-top: 6px;",
            CSS)
        self.assertIn("padding: 2px 10px;", CSS)
        block = _coarse_block(CSS)
        for needle in (
                "button { min-height: 44px; "
                "min-width: 44px; }",
                "select, textarea,",
                'input:not([type="checkbox"])'
                ':not([type="radio"])'
                ':not([type="file"])',
                ".nav-link, .breadcrumb-link, "
                ".recent-link,",
                ".favourite-link, .chat-media-download, "
                ".chat-lightbox-btn",
                "display: inline-flex;",
                "align-items: center;",
                "justify-content: center;",
                'label:has(> input[type="checkbox"]),',
                'label:has(> input[type="radio"])',
                'input[type="checkbox"], '
                'input[type="radio"]',
                "width: 24px; height: 24px;",
                "audio { min-height: 44px; }",
                ".chat-emoji-grid {",
                "grid-template-columns:\n"
                "      repeat(auto-fill, "
                "minmax(44px, 1fr));",
        ):
            self.assertIn(needle, block)
        # Coarse rules come before forced-colors/print
        # so those surfaces still win.
        self.assertLess(
            CSS.index("@media (pointer: coarse)"),
            CSS.index("@media (forced-colors: active)"))
        self.assertLess(
            CSS.index("@media (pointer: coarse)"),
            CSS.index("@media print"))

    def test_console_coarse_targets(self):
        self.assertIn(
            "button.reply,button.copybtn,"
            "button.listenbtn,button.editbtn,"
            "button.deletebtn,button.pinbtn,"
            "button.savebtn,button.reactbtn{",
            CONSOLE)
        self.assertIn("padding:2px 10px", CONSOLE)
        block = _coarse_block(CONSOLE)
        for needle in (
                "button{min-height:44px;min-width:44px}",
                "select,textarea,",
                "input:not([type=checkbox])"
                ":not([type=radio])"
                ":not([type=file])",
                ".breadcrumb-link,.recent-link,"
                ".favourite-link,",
                ".lightboxbtn",
                "display:inline-flex",
                "align-items:center",
                "justify-content:center",
                "label:has(>input[type=checkbox]),",
                "label:has(>input[type=radio])",
                "input[type=checkbox],"
                "input[type=radio]",
                "width:24px;height:24px",
                "audio{min-height:44px}",
                "#emojigrid{",
                "grid-template-columns:"
                "repeat(auto-fill,minmax(44px,1fr))",
        ):
            self.assertIn(needle, block)
        self.assertLess(
            CONSOLE.index("@media (pointer: coarse)"),
            CONSOLE.index(
                "@media (forced-colors: active)"))
        self.assertLess(
            CONSOLE.index("@media (pointer: coarse)"),
            CONSOLE.index("@media print"))


if __name__ == "__main__":
    unittest.main()
