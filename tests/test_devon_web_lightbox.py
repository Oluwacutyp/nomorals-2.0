"""Devon web image lightbox: full-screen transcript image viewer.

Before: images rendered inline in both web UIs with no way to
view them full screen, step through the transcript's images, or
download from a viewer.

After: tapping an image opens a full-screen viewer (caption,
counter, prev/next across every image in the retained
transcript, download, close/Esc/backdrop, arrow keys, focus
restore + Tab trap). Bytes are re-fetched with the owner header
into a blob object URL — no credential in any URL — so an
expired image says so honestly in the viewer. Deleted entries'
images never appear.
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
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class LightboxLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* lightbox:start.*?"
            r"/\* lightbox:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure lightbox block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {lightboxImages, lightboxStep," +
    " lightboxCaption, lightboxDownloadName};")();
  const entries = [
    {role: "devon", text: "hi", media:
      {id: "a", kind: "image", name: "cat.png",
       caption: "a cat", mime: "image/png"}},
    {role: "user", text: "two", attachments: [
      {id: "b", kind: "image", name: "dog.jpg", caption: ""},
      {id: "c", kind: "audio", name: "v.ogg", caption: ""},
      {id: "d", kind: "image", name: "bird.png",
       caption: "bird"}],
     media: {id: "b", kind: "image", name: "dog.jpg"}},
    {role: "devon", deleted: true, media:
      {id: "gone", kind: "image", name: "gone.png"}},
    {role: "devon", text: "dup", media:
      {id: "a", kind: "image", name: "cat2.png"}},
    {role: "devon", text: "noid", media:
      {kind: "image", name: "x.png"}},
    null, {role: "devon", text: "plain"},
  ];
  return {
    images: f.lightboxImages(entries),
    empty: f.lightboxImages(null),
    stepFwd: f.lightboxStep(2, 1, 3),
    stepBack: f.lightboxStep(0, -1, 3),
    stepMid: f.lightboxStep(0, 1, 3),
    stepNone: f.lightboxStep(0, 1, 0),
    captionCap: f.lightboxCaption(
      {caption: "words", name: "n.png"}),
    captionName: f.lightboxCaption({caption: "", name: "n.png"}),
    captionBare: f.lightboxCaption({}),
    dlPath: f.lightboxDownloadName({name: "../../etc/passwd"}),
    dlSlash: f.lightboxDownloadName({name: "a/b\\\\c.png"}),
    dlDots: f.lightboxDownloadName({name: "..."}),
    dlBare: f.lightboxDownloadName({}),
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
        # Transcript order, attachments expanded, audio/deleted/
        # duplicate/id-less excluded, descriptor fields only.
        self.assertEqual([m["id"] for m in r["images"]],
                         ["a", "b", "d"])
        self.assertEqual(r["images"][0]["caption"], "a cat")
        self.assertEqual(r["empty"], [])
        self.assertEqual(r["stepFwd"], 0)    # wraps forward
        self.assertEqual(r["stepBack"], 2)   # wraps backward
        self.assertEqual(r["stepMid"], 1)
        self.assertEqual(r["stepNone"], -1)
        self.assertEqual(r["captionCap"], "words")
        self.assertEqual(r["captionName"], "n.png")
        self.assertEqual(r["captionBare"], "Image")
        # Download names can never carry a path.
        self.assertNotIn("/", r["dlPath"])
        self.assertNotIn("/", r["dlSlash"])
        self.assertNotIn("\\", r["dlSlash"])
        self.assertEqual(r["dlDots"], "image")
        self.assertEqual(r["dlBare"], "image")

    def test_wiring_both_uis(self):
        # Vercel UI: button-wrapped thumb, dialog overlay,
        # header-auth blob fetch, honest expired, keyboard.
        for needle in (
                'el("button", "chat-media-open")',
                '"View image full screen: "',
                "openLightbox(mid, btn)",
                'box.setAttribute("role", "dialog")',
                'box.setAttribute("aria-modal", "true")',
                'apiBlob("/console/media?id="',
                '"Image unavailable: " + err.message',
                'ev.key === "Escape"',
                'ev.key === "ArrowLeft"',
                'ev.key === "ArrowRight"',
                'ev.key === "Tab"',
                "if (ev.target === box) closeLightbox()",
                "lightboxImages(chatTranscript, presenceSynced)",
                "dl.download = lightboxDownloadName(m)"):
            self.assertIn(needle, JS)
        for needle in (".chat-lightbox", ".chat-media-open",
                       ".chat-lightbox[hidden]"):
            self.assertIn(needle, CSS)
        # Console UI: same contract, console token header.
        for needle in (
                'node.className="mediaopen"',
                '"View image full screen: "',
                "openLightbox(mid,btn)",
                'box.setAttribute("role","dialog")',
                'box.setAttribute("aria-modal","true")',
                'headers["X-Console-Token"]=tok()',
                'fetch("/console/media?id="',
                '"Image unavailable: "+e.message',
                "this media expired or is no longer available",
                'ev.key==="Escape"',
                'ev.key==="ArrowLeft"',
                'ev.key==="ArrowRight"',
                'ev.key==="Tab"',
                "if(ev.target===box)closeLightbox()",
                "lightboxImages(transcript,presenceSynced)",
                "dl.download=lightboxDownloadName(m)"):
            self.assertIn(needle, CONSOLE)
        for needle in ("#lightbox{", "button.mediaopen",
                       "#lightbox[hidden]"):
            self.assertIn(needle, CONSOLE)
        # No credential ever rides in a media URL either UI.
        self.assertNotIn("media?id=\" + encodeURIComponent(media.id) + \"&",
                         JS)
        self.assertNotIn("token=", CONSOLE.split(
            "lightbox:start")[1].split("function mediaNode")[0])

    def test_console_script_parses(self):
        match = re.search(r"<script>(.*)</script>", CONSOLE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0,'utf8'))"],
            input=match.group(1), capture_output=True, text=True,
            timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
