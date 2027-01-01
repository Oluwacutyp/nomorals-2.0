"""Devon web audio playback speed.

Before: audio and voice entries in both UIs played at 1x
only — no way to slow a fast voice note down or speed a
long one up, and nothing persisted.

After: one shared speed (0.75/1/1.25/1.5/2x) cycled from a
header button or the button beside each audio/voice player
in both UIs, persisted per browser under one shared key,
syncing across tabs. Changing it re-rates players already
on screen; players created later (and the recording
preview) pick it up, including after metadata loads. The
label always names the current speed, pitch is preserved
where the browser supports it, and a stored value that is
not a known speed reads as 1x, never a guessed rate.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
INDEX = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class AudioSpeedLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* audiospeed:start.*?/\* audiospeed:end \*/",
            source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(self._extract(JS), self._extract(CONSOLE),
                         "pure audiospeed block must be identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {AUDIO_SPEEDS, audioSpeedChoice, audioSpeedNext," +
    " audioSpeedLabel, applyAudioSpeed};")();
  const node = {preservesPitch: false,
    webkitPreservesPitch: false};
  const applied = f.applyAudioSpeed(node, "1.5");
  const bare = {};
  f.applyAudioSpeed(bare, 2);
  return {
    speeds: f.AUDIO_SPEEDS,
    choices: [0.75, 1, 1.25, 1.5, 2, "0.75", "1.25", "2",
      3, 0, -1, "fast", "", null, undefined, NaN]
      .map((c) => f.audioSpeedChoice(c)),
    next: [0.75, 1, 1.25, 1.5, 2, "junk"]
      .map((c) => f.audioSpeedNext(c)),
    labels: [0.75, 1, 1.25, 1.5, 2, "junk"]
      .map((c) => f.audioSpeedLabel(c)),
    applied: applied,
    node: node,
    bare: bare,
    nullNode: f.applyAudioSpeed(null, 1.5),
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
        self.assertEqual(first["speeds"], [0.75, 1, 1.25, 1.5, 2])
        self.assertEqual(
            first["choices"],
            [0.75, 1, 1.25, 1.5, 2, 0.75, 1.25, 2,
             1, 1, 1, 1, 1, 1, 1, 1])
        self.assertEqual(first["next"],
                         [1, 1.25, 1.5, 2, 0.75, 1.25])
        self.assertEqual(
            first["labels"],
            ["Speed: 0.75×", "Speed: 1× (normal)",
             "Speed: 1.25×", "Speed: 1.5×", "Speed: 2×",
             "Speed: 1× (normal)"])
        self.assertTrue(first["applied"])
        self.assertEqual(first["node"], {
            "preservesPitch": True,
            "webkitPreservesPitch": True,
            "playbackRate": 1.5,
            "defaultPlaybackRate": 1.5,
        })
        # No pitch flags invented on a node that lacks them.
        self.assertEqual(first["bare"], {
            "playbackRate": 2, "defaultPlaybackRate": 2})
        self.assertFalse(first["nullNode"])

    def test_wiring_both_uis(self):
        # Header control with honest initial label, both UIs.
        self.assertIn('id="audiospeed-btn"', INDEX)
        self.assertIn('id="audiospeedbtn"', CONSOLE)
        for source in (INDEX, CONSOLE):
            self.assertIn('data-audio-speed="1"', source)
            self.assertIn("Speed: 1× (normal)", source)
        # One shared persisted key, tab sync, re-rate current
        # players, future players wired at creation.
        for source in (JS, CONSOLE):
            self.assertIn('"devon.audiospeed.v1"', source)
            self.assertIn("function refreshAudioSpeed()", source)
            self.assertIn('querySelectorAll("audio")', source)
            self.assertIn('querySelectorAll("[data-audio-speed]")',
                          source)
            self.assertIn("function wireAudioPlayer(node)", source)
            self.assertIn('"loadedmetadata"', source)
            self.assertIn('"play"', source)
            self.assertIn("cycleAudioSpeed", source)
            self.assertIn("ev.key ===", source)
        self.assertIn("wireAudioSpeed();", JS)
        self.assertIn("speedBtn = wireAudioPlayer(node);", JS)
        self.assertIn("if (speedBtn) bubble.appendChild(speedBtn);",
                      JS)
        self.assertIn('wireAudioPlayer(rec)', JS)
        self.assertIn("var speedBtn=wireAudioPlayer(player);",
                      CONSOLE)
        self.assertIn("node._player.src=url;", CONSOLE)
        self.assertIn("wireAudioPlayer(rec)", CONSOLE)

    def test_button_styling_both_uis(self):
        self.assertIn(".audiospeedbtn", CSS)
        self.assertIn("button.audiospeedbtn", CONSOLE)
        self.assertIn("#audiospeedbtn", CONSOLE)
        self.assertIn(".audiowrap{display:block}", CONSOLE)


if __name__ == "__main__":
    unittest.main()
