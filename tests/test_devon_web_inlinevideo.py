"""Devon web inline video stays inline (audit82).

Before: no video player in either UI carried
playsinline. On iPhone Safari a video without it is
hijacked into the fullscreen native player the moment
Play is tapped -- inline chat video and the video
panel both lose the conversation around them, and
closing fullscreen drops the user back wherever the
page happened to be.

After: pure identical inlinevideo block in both UIs.
markInlineVideo sets the playsInline property and the
playsinline attribute (older iOS reads the attribute,
newer reads the property) on a real video element;
junk, audio and missing setters never throw and
never mark. Every video creation site in both UIs
(inline + panel) marks its player.
"""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class InlineVideoTests(unittest.TestCase):
    def test_mark_pure(self):
        blocks = [
            _slice(JS, "/* inlinevideo:start",
                   "/* inlinevideo:end */"),
            _slice(PY, "/* inlinevideo:start",
                   "/* inlinevideo:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
function fakeVideo() {
  return { tagName: "VIDEO", attrs: {},
    setAttribute: function (k, v) {
      this.attrs[k] = v; } };
}
var v = fakeVideo();
var audio = { tagName: "AUDIO", attrs: {},
  setAttribute: function (k, val) {
    this.attrs[k] = val; } };
var bare = { tagName: "VIDEO" };
console.log(JSON.stringify({
  marked: markInlineVideo(v),
  prop: v.playsInline === true,
  attr: v.attrs.playsinline,
  audio: markInlineVideo(audio),
  audioProp: audio.playsInline === true,
  bare: markInlineVideo(bare),
  bareProp: bare.playsInline === true,
  junkNull: markInlineVideo(null),
  junkStr: markInlineVideo("video"),
  junkObj: markInlineVideo({})
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r["marked"], True)
        self.assertEqual(r["prop"], True)
        self.assertEqual(r["attr"], "")
        self.assertEqual(r["audio"], False)
        self.assertEqual(r["audioProp"], False)
        self.assertEqual(r["bare"], True)
        self.assertEqual(r["bareProp"], True)
        self.assertEqual(r["junkNull"], False)
        self.assertEqual(r["junkStr"], False)
        self.assertEqual(r["junkObj"], False)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            # Inline player and panel player: two marked
            # creation sites per UI, plus the definition.
            self.assertEqual(
                source.count("markInlineVideo("), 3, name)
            # No video element is created unmarked: the
            # creation count matches the marked sites.
            created = (
                source.count('createElement("video")')
                + source.count('el("video"'))
            self.assertEqual(created, 2, name)


if __name__ == "__main__":
    unittest.main()
