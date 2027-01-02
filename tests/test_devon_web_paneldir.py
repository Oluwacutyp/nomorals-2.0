"""Devon web panel-preview direction (audit93).

Before: audit79/88 gave message bodies, composer,
edit boxes, quote/reply-bar, media caption and
lightbox caption a direction from the user's words,
but every panel and list row stayed LTR. Saved,
pinned, reminder, scheduled and thread rows, plus
gallery, links, reactions, threads, outbox,
undelivered, edited, quoted, voice, document,
image, video, activity, pending, marks,
conversation and content panel labels, all frame
the user's preview/caption/text in English
("Saved · ...", "voice · from You · ..."), so an
Arabic/Hebrew preview sat on the wrong side with
end punctuation and numbers at the wrong end, and
reading the composed label's first strong
character would only find the English frame.

After: every such label in both UIs paints through
applyFramedDir with the user's own words (preview,
caption, root preview, link label or text) first,
falling back to the frame only when the words
carry no strong character. Deleted/unavailable/
missing rows show no user words, so they take the
frame direction and never flip on hidden text.
Voice/video in-place label refreshes repaint the
direction too, so an edit sync cannot leave a
stale direction behind.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()


class PanelDirTests(unittest.TestCase):
    def test_vercel_panel_labels(self):
        # gallery caption/name, link label, reaction
        # preview, thread root preview
        self.assertIn(
            "applyFramedDir(label, item.caption || "
            "item.name, label.textContent);", JS)
        self.assertIn(
            "applyFramedDir(a, item.label, "
            "a.textContent);", JS)
        self.assertIn(
            "applyFramedDir(label, item.preview, "
            "label.textContent);", JS)
        self.assertIn(
            "applyFramedDir(label, item.rootPreview, "
            "label.textContent);", JS)
        # outbox, undelivered, edited, quoted,
        # activity, pending, marks, conversation,
        # content: preview-framed rows
        self.assertEqual(JS.count(
            "applyFramedDir(label, row.preview, "
            "label.textContent);"), 9)
        # voice, document, image, video
        self.assertEqual(JS.count(
            "applyFramedDir(label, row.caption || "
            "row.preview, label.textContent);"), 4)
        # voice/video in-place refresh repaints dir
        self.assertEqual(JS.count(
            "applyFramedDir(labels[u.at], "
            "row.caption || row.preview, "
            "labels[u.at].textContent);"), 2)

    def test_vercel_list_rows(self):
        # pinned row: hidden text never flips it
        self.assertIn(
            "applyFramedDir(jump, (pin.deleted || "
            "pin.unavailable) ? \"\" : (pin.text || "
            "pin.attachment_name), jump.textContent);",
            JS)
        # saved + reminder rows, same guard
        self.assertEqual(JS.count(
            "applyFramedDir(jump, (item.deleted || "
            "item.unavailable) ? \"\" : (item.text || "
            "item.attachment_name), "
            "jump.textContent);"), 2)
        # scheduled row words
        self.assertIn(
            "applyFramedDir(label, item.text, "
            "label.textContent);", JS)
        # thread view rows; missing shows no words
        self.assertIn(
            "applyFramedDir(jump, (item.deleted || "
            "item.relation === \"missing\") ? \"\" : "
            "(item.text || item.attachment_name), "
            "jump.textContent);", JS)
        self.assertIn(
            "applyFramedDir(miss, \"\", "
            "miss.textContent);", JS)

    def test_console_panel_labels(self):
        self.assertIn(
            "applyFramedDir(label,item.caption||"
            "item.name,label.textContent);", PY)
        self.assertIn(
            "applyFramedDir(a,item.label,"
            "a.textContent);", PY)
        self.assertIn(
            "applyFramedDir(label,item.preview,"
            "label.textContent);", PY)
        self.assertIn(
            "applyFramedDir(label,item.rootPreview,"
            "label.textContent);", PY)
        self.assertEqual(PY.count(
            "applyFramedDir(label,row.preview,"
            "label.textContent);"), 9)
        self.assertEqual(PY.count(
            "applyFramedDir(label,row.caption||"
            "row.preview,label.textContent);"), 4)
        self.assertEqual(PY.count(
            "applyFramedDir(labels[u.at],"
            "row.caption||row.preview,"
            "labels[u.at].textContent);"), 2)

    def test_console_list_rows(self):
        self.assertIn(
            "applyFramedDir(jump,(pin.deleted||"
            "pin.unavailable)?\"\":(pin.text||"
            "pin.attachment_name),jump.textContent);",
            PY)
        self.assertEqual(PY.count(
            "applyFramedDir(jump,(item.deleted||"
            "item.unavailable)?\"\":(item.text||"
            "item.attachment_name),"
            "jump.textContent);"), 2)
        self.assertIn(
            "applyFramedDir(label,item.text,"
            "label.textContent);", PY)
        self.assertIn(
            "applyFramedDir(jump,(item.deleted||"
            "item.relation===\"missing\")?\"\":"
            "(item.text||item.attachment_name),"
            "jump.textContent);", PY)
        self.assertIn(
            "applyFramedDir(miss,\"\","
            "miss.textContent);", PY)


if __name__ == "__main__":
    unittest.main()
