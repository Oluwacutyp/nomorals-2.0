"""Devon web long media caption collapse (audit90).

Before: audit78 collapsed long message bodies, but a
media caption (kept up to 2000 characters, or many
lines) rendered in full in both UIs -- a long caption
buried the transcript exactly like a long message,
and the Loading/unavailable line was glued onto the
caption text itself.

After: the caption is its own node and collapses
behind the same Show more toggle (keyed per media so
attachments of one entry toggle independently, while
a search/deep-link jump expanding the entry opens
its captions too); Loading/locked/unavailable status
is a separate node that is never clipped. Short
captions and junk never collapse.
"""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class CaptionCollapseTests(unittest.TestCase):
    def test_caption_key_pure(self):
        blocks = [
            _slice(JS, "/* longmsg:start",
                   "/* longmsg:end */"),
            _slice(PY, "/* longmsg:start",
                   "/* longmsg:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  base: longMsgKey({id: "e1"}),
  capA: longMsgKey({id: "e1"}, "m1"),
  capB: longMsgKey({id: "e1"}, "m2"),
  capJunkSuffix: longMsgKey({id: "e1"}, "a b!c"),
  capEmptySuffix: longMsgKey({id: "e1"}, ""),
  capNullSuffix: longMsgKey({id: "e1"}, null),
  capNoEntry: longMsgKey(null, "m1"),
  capSeq: longMsgKey({seq: 7}, "m1"),
  longCaption: longMsgPlan("x".repeat(2000)),
  manyLines: longMsgPlan(
    Array(40).fill("line").join("\\n")),
  shortCaption: longMsgPlan("a photo")
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r["base"], "id:e1")
        # Per-media keys: attachments toggle apart.
        self.assertNotEqual(r["capA"], r["capB"])
        self.assertTrue(
            r["capA"].startswith(r["base"] + ":"),
            r["capA"])
        # Junk suffix is sanitised, never breaks key.
        self.assertNotIn(" ", r["capJunkSuffix"])
        self.assertNotIn("!", r["capJunkSuffix"])
        self.assertEqual(r["capEmptySuffix"], r["base"])
        self.assertEqual(r["capNullSuffix"], r["base"])
        self.assertEqual(r["capNoEntry"], "")
        self.assertTrue(
            r["capSeq"].startswith("seq:7:"), r["capSeq"])
        self.assertTrue(r["longCaption"]["collapsible"])
        self.assertTrue(r["manyLines"]["collapsible"])
        self.assertFalse(r["shortCaption"]["collapsible"])

    def test_wiring_both_uis(self):
        # Vercel: caption label collapses, status split.
        self.assertIn("chat-media-status", JS)
        self.assertIn("chat-media-status", CSS)
        self.assertIn(
            "longMsgToggle(\n      (opts && opts.entry) || "
            "(opts && opts.originEntry) || opts,\n"
            "      label, caption, media.id)", JS)
        # Status text is no longer glued to the caption.
        self.assertNotIn(
            'label.textContent = (caption ? caption + "\\n"',
            JS)
        self.assertIn(
            '        status.textContent =\n'
            '          "Media unavailable: "',
            JS)
        # Console: same split in renderMedia/fetchMedia.
        self.assertIn("mediastatus", PY)
        self.assertIn(
            "longMsgToggle(entry||originEntry,label,"
            "m.caption||\"\",m.id)", PY)
        self.assertNotIn(
            'label.textContent=(m.caption?m.caption+"\\\\n":"")+',
            PY)
        self.assertIn(
            'status.textContent="Media unavailable: "',
            PY)
        # Entry expansion opens captions too: paint
        # honours the base key as well as its own.
        self.assertIn("longMsgExpanded[baseKey]", JS)
        self.assertIn("longMsgExpanded[baseKey]", PY)


if __name__ == "__main__":
    unittest.main()
