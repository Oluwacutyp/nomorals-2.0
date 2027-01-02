"""Devon web framed-surface direction (audit88).

Before: audit79 gave message bodies, the composer and
edit boxes a direction from their first strong
character, but the framed surfaces stayed LTR: the
quote block and reply bar ("Replying to you: ..."),
the media caption label and the lightbox caption
("... from You"). An Arabic/Hebrew quote or caption
sat on the wrong side with end punctuation and
numbers at the wrong end, and reading the composed
label's first strong character would only find the
English frame, never the user's words.

After: framedDirPlan in the pure identical textdir
block names the direction from the user's words
first, falling back to the frame only when the
words carry no strong character; junk names
nothing. Quote block, reply bar, media caption and
lightbox caption in both UIs paint through it, and
the quote bar uses border-inline-start so it flips
to the reading side in RTL.
"""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()

AR = "\u0645\u0631\u062d\u0628\u0627"
HE = "\u05e9\u05dc\u05d5\u05dd"


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class FramedDirTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* textdir:start",
                   "/* textdir:end */"),
            _slice(PY, "/* textdir:start",
                   "/* textdir:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  arWords: framedDirPlan(%s, "Replying to you:"),
  heWords: framedDirPlan(%s, "from You"),
  enWords: framedDirPlan("hello", %s),
  digitWords: framedDirPlan("123 !", "Loading"),
  emptyWords: framedDirPlan("", %s),
  junkWords: framedDirPlan(null, "Replying"),
  junkBoth: framedDirPlan(null, 42),
  junkFrame: framedDirPlan(%s, null)
}));
""" % (json.dumps(AR), json.dumps(HE), json.dumps(AR),
       json.dumps(AR), json.dumps(AR))
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        # the user's words win over the English frame
        self.assertEqual(r["arWords"], "rtl")
        self.assertEqual(r["heWords"], "rtl")
        self.assertEqual(r["enWords"], "ltr")
        # directionless words fall back to the frame
        self.assertEqual(r["digitWords"], "ltr")
        self.assertEqual(r["emptyWords"], "rtl")
        self.assertEqual(r["junkWords"], "ltr")
        # junk never flips a surface
        self.assertEqual(r["junkBoth"], "")
        self.assertEqual(r["junkFrame"], "rtl")

    def test_wiring_both_uis(self):
        for src, name in ((JS, "vercel"), (PY, "console")):
            self.assertTrue("function applyFramedDir" in src, name)
            self.assertTrue("function paintQuoteLabel" in src, name)
            self.assertTrue("function paintLightboxCaption" in src,
                            name)
            # every reply-bar paint goes through the helper:
            # setReply, refresh, draft sync, draft restore
            self.assertEqual(
                src.count("paintQuoteLabel(label, pendingReply)"),
                4, name)
            # only the helper itself paints the raw label
            self.assertEqual(
                src.count("label.textContent = quoteLabel") +
                src.count("label.textContent=quoteLabel"),
                1, name)
            # lightbox show + refresh + clear
            self.assertGreaterEqual(
                src.count("paintLightboxCaption("), 4, name)
        # quote blocks paint through the helper
        self.assertTrue("paintQuoteLabel(node, q)" in JS)
        self.assertTrue("paintQuoteLabel(d,q)" in PY)
        # media caption labels take direction from caption
        self.assertTrue("applyFramedDir(label, caption," in JS)
        self.assertTrue("applyFramedDir(label,m&&m.caption," in PY)
        # quote bar flips to the reading side in RTL
        self.assertTrue(
            ".chat-quote { border-inline-start:" in CSS)
        self.assertTrue(".quote{border-inline-start:" in PY)


if __name__ == "__main__":
    unittest.main()
