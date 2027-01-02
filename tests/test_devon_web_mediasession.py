"""Devon web media-session lock-screen controls (audit101).

Before: voice notes, audio and video played in both UIs
(audit81 even pauses the others), but nothing set
navigator.mediaSession -- so locking the phone or
switching apps left no title, no play/pause and no seek
on the lock screen / headset controls, and the OS could
not tell Devon was the thing playing.

After: one identical mediasession block in both UIs.
Play/pause/ended/seek/rate events paint a generic
"Audio"/"Video" title with artist Devon (never a
caption, file name or message text -- nothing private
reaches the lock screen), playbackState, and clamped
position state; lock-screen play/pause/stop/seek act
on the player that last played. Fully guarded where
the API or an action is unsupported.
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
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class MediaSessionTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* mediasession:start.*?"
            r"/\* mediasession:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure mediasession block identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {mediaSessionPlan, mediaSeekPlan};")();
  return {
    audio: f.mediaSessionPlan({tagName: "AUDIO",
      paused: false, duration: 90, currentTime: 12.5,
      playbackRate: 1.5}),
    videoPaused: f.mediaSessionPlan({tagName: "VIDEO",
      paused: true, duration: 30, currentTime: 30,
      playbackRate: 1}),
    live: f.mediaSessionPlan({tagName: "AUDIO",
      paused: false, duration: Infinity,
      currentTime: 5, playbackRate: 1}),
    junkTag: f.mediaSessionPlan({tagName: "DIV",
      paused: false, duration: 9, currentTime: 1}),
    junk: f.mediaSessionPlan(null),
    over: f.mediaSessionPlan({tagName: "AUDIO",
      paused: false, duration: 10, currentTime: 99,
      playbackRate: 0}),
    seekFwd: f.mediaSeekPlan(12, 90, 10),
    seekBackPast: f.mediaSeekPlan(5, 90, -10),
    seekPastEnd: f.mediaSeekPlan(85, 90, 10),
    seekJunk: f.mediaSeekPlan("x", 90, 10),
    seekNoDur: f.mediaSeekPlan(5, Infinity, 10),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["audio"], {
            "title": "Audio", "artist": "Devon",
            "playbackState": "playing",
            "position": {"duration": 90, "position": 12.5,
                         "playbackRate": 1.5}})
        self.assertEqual(r["videoPaused"]["title"], "Video")
        self.assertEqual(
            r["videoPaused"]["playbackState"], "paused")
        self.assertEqual(
            r["videoPaused"]["position"]["position"], 30)
        # Unknown/live duration: title/state still paint,
        # position state omitted rather than invented.
        self.assertEqual(r["live"]["title"], "Audio")
        self.assertIsNone(r["live"]["position"])
        self.assertIsNone(r["junkTag"])
        self.assertIsNone(r["junk"])
        # Position clamped, junk rate falls back to 1.
        self.assertEqual(r["over"]["position"],
                         {"duration": 10, "position": 10,
                          "playbackRate": 1})
        self.assertEqual(r["seekFwd"], 22)
        self.assertEqual(r["seekBackPast"], 0)
        self.assertEqual(r["seekPastEnd"], 90)
        self.assertIsNone(r["seekJunk"])
        self.assertIsNone(r["seekNoDur"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("navigator.mediaSession", source)
            self.assertIn("MediaMetadata", source)
            self.assertIn("setActionHandler", source)
            self.assertIn("wireMediaSession()", source)
            block = self._extract(source)
            # No private text on the lock screen: the
            # metadata is built only from the generic plan.
            self.assertNotIn("caption", block)
            self.assertNotIn("textContent", block)
            for action in ('"play"', '"pause"', '"stop"',
                           '"seekbackward"', '"seekforward"',
                           '"seekto"'):
                self.assertIn(action, block)
            # Guarded: unsupported API/action never breaks
            # playback.
            self.assertIn("catch", block)


if __name__ == "__main__":
    unittest.main()
