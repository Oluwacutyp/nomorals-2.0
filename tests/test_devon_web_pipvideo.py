"""Devon web picture-in-picture mini player (audit102).

Before: videos played inline and in the video panel in
both UIs (audit82 keeps them inline on iPhone, audit101
paints lock-screen controls), but nothing offered
picture-in-picture -- scrolling away, switching panels
or reading the reply a video prompted meant losing the
picture, and the only way to keep watching while doing
anything else was fullscreen, which hides the chat.

After: one identical pipvideo block in both UIs. Every
inline and panel video that the browser can float gets
a "Mini player" button; tapping it floats the video,
tapping again (or the floating window's own close)
returns it, and the label always names the next move.
Browsers with no PiP (or PiP disabled) get no dead
button at all. Safari's presentation-mode road is used
where the standard API is absent. Fully guarded: a
refused request never breaks playback.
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
class PipVideoTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* pipvideo:start.*?"
            r"/\* pipvideo:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure pipvideo block identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {pipPlan, togglePictureInPicture};")();
  const calls = [];
  const video = {tagName: "VIDEO",
    requestPictureInPicture: function () {
      calls.push("enter"); return Promise.resolve(); }};
  const doc = {pictureInPictureEnabled: true,
    pictureInPictureElement: null,
    exitPictureInPicture: function () {
      calls.push("exit"); return Promise.resolve(); }};
  const enter = f.pipPlan(video, doc);
  const toggledEnter = f.togglePictureInPicture(video, doc);
  doc.pictureInPictureElement = video;
  const exit = f.pipPlan(video, doc);
  const toggledExit = f.togglePictureInPicture(video, doc);
  const disabled = f.pipPlan(video,
    {pictureInPictureEnabled: false});
  const optedOut = f.pipPlan(
    {tagName: "VIDEO", disablePictureInPicture: true,
     requestPictureInPicture: function () {}}, doc);
  const safariVideo = {tagName: "VIDEO",
    webkitPresentationMode: "inline",
    webkitSupportsPresentationMode: function (m) {
      return m === "picture-in-picture"; },
    webkitSetPresentationMode: function (m) {
      calls.push("webkit:" + m); }};
  const safari = f.pipPlan(safariVideo, {});
  const toggledSafari =
    f.togglePictureInPicture(safariVideo, {});
  safariVideo.webkitPresentationMode =
    "picture-in-picture";
  const safariExit = f.pipPlan(safariVideo, {});
  const refused = f.togglePictureInPicture(
    {tagName: "VIDEO",
     requestPictureInPicture: function () {
       throw new Error("no"); }}, doc);
  return {enter, exit, disabled, optedOut, safari,
    safariExit, toggledEnter, toggledExit,
    toggledSafari, refused, calls,
    audio: f.pipPlan({tagName: "AUDIO",
      requestPictureInPicture: function () {}}, doc),
    junk: f.pipPlan(null, doc),
    junkToggle: f.togglePictureInPicture(null, doc)};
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
        self.assertEqual(r["enter"], {
            "action": "enter", "via": "standard",
            "label": "Mini player"})
        self.assertEqual(r["exit"], {
            "action": "exit", "via": "standard",
            "label": "Exit mini player"})
        self.assertEqual(r["toggledEnter"], "enter")
        self.assertEqual(r["toggledExit"], "exit")
        # No PiP here means no button, never a dead one.
        self.assertIsNone(r["disabled"])
        self.assertIsNone(r["optedOut"])
        self.assertIsNone(r["audio"])
        self.assertIsNone(r["junk"])
        self.assertIsNone(r["junkToggle"])
        # Safari road where the standard API is absent.
        self.assertEqual(r["safari"], {
            "action": "enter", "via": "webkit",
            "label": "Mini player"})
        self.assertEqual(r["safariExit"]["action"], "exit")
        self.assertEqual(r["toggledSafari"], "enter")
        # A refused request is named, never thrown.
        self.assertIsNone(r["refused"])
        self.assertEqual(r["calls"], [
            "enter", "exit", "webkit:picture-in-picture"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            block = self._extract(source)
            self.assertIn("requestPictureInPicture", block)
            self.assertIn("exitPictureInPicture", block)
            self.assertIn("webkitSetPresentationMode", block)
            self.assertIn("enterpictureinpicture", block)
            self.assertIn("leavepictureinpicture", block)
            self.assertIn("catch", block)
            # Inline transcript video and panel video
            # both carry the button.
            self.assertGreaterEqual(
                source.count("makePipButton("), 3,
                "definition + inline + panel wiring")
        # The button survives a transcript rebuild that
        # adopts the playing inline video.
        self.assertIn("data-inline-pip", JS)
        self.assertIn("videowrap", CONSOLE)


if __name__ == "__main__":
    unittest.main()
