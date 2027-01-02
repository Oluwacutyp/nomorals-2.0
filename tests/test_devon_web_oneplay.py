"""Devon web one player at a time (audit81).

Before: neither UI paused other media when a player
started. Inline voice notes, inline video, the voice
and video panels and the recorded-note preview were
all independent, so tapping Play on a second voice
note left the first one talking over it -- two or
more recordings at once, unintelligible, until the
user hunted down and paused each one by hand.

After: pure identical oneplay block in both UIs. The
plan names exactly the other players that are really
playing (paused, junk and the target itself never
count); one capture-phase "play" listener per UI
pauses them, which covers every current and future
audio/video element without wiring each site.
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


class OnePlayTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* oneplay:start",
                   "/* oneplay:end */"),
            _slice(PY, "/* oneplay:start",
                   "/* oneplay:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
function fake(id, paused) {
  return { id: id, paused: paused,
    pause: function () { this.paused = true; } };
}
var target = fake("target", false);
var playing = fake("playing", false);
var paused = fake("paused", true);
var junkPaused = { id: "junk", paused: "no",
  pause: function () {} };
var noPause = { id: "nopause", paused: false };
var plan = onePlayPlan(target,
  [target, playing, paused, junkPaused, noPause,
   null, "x", 7]);
console.log(JSON.stringify({
  plan: plan.map(function (p) { return p.id; }),
  junkTarget: onePlayPlan(null, [playing]).length,
  junkList: onePlayPlan(target, null).length,
  junkList2: onePlayPlan(target, "nope").length,
  noDocument: pauseOtherPlayers(target),
  noDocumentWire: wireOnePlay()
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r["plan"], ["playing"])
        self.assertEqual(r["junkTarget"], 0)
        self.assertEqual(r["junkList"], 0)
        self.assertEqual(r["junkList2"], 0)
        self.assertEqual(r["noDocument"], 0)
        self.assertEqual(r["noDocumentWire"], False)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            # One capture-phase play listener; the play
            # event does not bubble, so capture is what
            # lets one listener cover every player.
            self.assertIn(
                'document.addEventListener("play"',
                source, name)
            self.assertIn('"audio, video"', source, name)
            # Wired exactly once at boot per UI (the
            # definition plus the call).
            self.assertEqual(
                source.count("wireOnePlay()"), 2, name)


if __name__ == "__main__":
    unittest.main()
