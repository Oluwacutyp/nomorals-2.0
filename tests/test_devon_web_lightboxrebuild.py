"""Devon web lightbox vs transcript rebuild (audit66).

Before: audit18 built lightboxRefreshPlan and a refresh that
moves/closes the open viewer and revokes cached blob URLs when
the viewed image leaves the transcript, but the only caller was
sentNameRender -- which runs on presence sync only when the
sent-device name signature changes. Every transcript rebuild
(renderChatAll / renderAll: own delete, clear this browser,
clear everywhere settle, sync delete/clear/trim, import) left
the open lightbox on its stale list: a deleted or cleared image
stayed on screen with caption, cached bytes and a working
Download, and prev/next stepped through other gone images.
The move status also claimed "(deleted or cleared on another
device)" even for an own delete/clear, and closing after a
rebuild restored focus to the detached opener, losing it.

After: both rebuilds refresh the open lightbox (keep/move/
close with cache prune, exactly the audit18 plan), the move
status names deleted/cleared/trimmed without inventing another
device, and a close whose opener is gone lands focus in the
composer instead of nowhere.
"""
import pathlib
import re
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class LightboxRebuildTests(unittest.TestCase):
    def test_rebuild_refreshes_lightbox_both_uis(self):
        app = _slice(JS, "function renderChatAll()",
                     "function chatAdd(")
        con = _slice(CONSOLE, "function renderAll(){",
                     "/* Offline outbox DOM")
        for body, name in ((app, "web"), (con, "console")):
            self.assertIn("refreshLightboxCaption", body, name)
            # Thread/reply/remind refreshes stay wired too.
            self.assertIn("refreshOpenThread", body, name)
            self.assertIn("refreshRemindChooser", body, name)

    def test_move_wording_and_focus_fallback_both_uis(self):
        for source, name, composer in (
                (JS, "web", "chat-input"),
                (CONSOLE, "console", '"text"')):
            self.assertIn("no longer in the transcript",
                          source, name)
            self.assertNotIn(
                "deleted or cleared on another device",
                source, name)
            self.assertIn("deleted, cleared, or trimmed",
                          source, name)
            close = _slice(source, "function closeLightbox()",
                           "function stopInlinePlayer"
                           if name == "console"
                           else "function chatAddMedia")
            self.assertIn("isConnected", close, name)
            self.assertIn(composer, close, name)


if __name__ == "__main__":
    unittest.main()
