"""Devon web markdown images: tap to load, never auto-load.

Before: a reply carrying ![alt](https://...) rendered as a
literal "!" plus a link in both UIs -- the picture Devon
meant to show was never shown.

After: an https markdown image becomes an image token and
renders as a "Load image" button naming the alt text and
host. Nothing is fetched until the user taps (no tracking
pixel / IP leak / data spend from a reply), the loaded
image sends no referrer, and tapping it opens the
original. data:/javascript:/http:/credential forms and
code-span copies stay literal.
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
class MdImageTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_image_token_both_uis(self):
        rich = [self._extract(JS, "rich-render"),
                self._extract(CONSOLE, "rich-render")]
        self.assertEqual(rich[0], rich[1],
                         "rich-render block must be identical")
        script = """
const rich = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = rich.map(function (block) {
  const f = new Function(block +
    ";return {parseRichInline};")();
  const T = function (s) { return f.parseRichInline(s); };
  const kinds = function (ts) {
    return ts.map(function (t) {
      return {type: t.type, href: t.href || "",
        alt: t.alt || "", text: t.text || ""};
    });
  };
  return {
    img: kinds(T("look ![a red kite](https://cdn.example.com/k.png) nice")),
    emptyAlt: kinds(T("![](https://cdn.example.com/k.png)")),
    title: kinds(T('![kite](https://cdn.example.com/k.png "Kite")')),
    http: kinds(T("![kite](http://cdn.example.com/k.png)")),
    data: kinds(T("![kite](data:image/png;base64,AAAA)")),
    js: kinds(T("![kite](javascript:alert(1))")),
    cred: kinds(T("![kite](https://user:pass@cdn.example.com/k.png)")),
    code: kinds(T("`![kite](https://cdn.example.com/k.png)`")),
    escaped: kinds(T("\\\\![kite](https://cdn.example.com/k.png)")),
    link: kinds(T("[kite](https://example.com/k)"))
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(rich),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for got in json.loads(proc.stdout):
            imgs = [t for t in got["img"] if t["type"] == "image"]
            self.assertEqual(imgs, [{
                "type": "image",
                "href": "https://cdn.example.com/k.png",
                "alt": "a red kite", "text": ""}])
            self.assertEqual(
                [t for t in got["emptyAlt"]
                 if t["type"] == "image"][0]["alt"], "")
            self.assertEqual(
                [t for t in got["title"]
                 if t["type"] == "image"][0]["href"],
                "https://cdn.example.com/k.png")
            for key in ("http", "data", "js", "cred", "code",
                        "escaped"):
                self.assertEqual(
                    [t for t in got[key]
                     if t["type"] == "image"], [], key)
            self.assertEqual(
                [t["type"] for t in got["link"]], ["link"])

    def test_tap_to_load_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            # Button first; the img src is only set in the
            # click handler, with no referrer sent.
            for needle in ('t.type === "image"', "image-load",
                           "Load image", "no-referrer",
                           "referrerPolicy"):
                self.assertTrue(needle in source, needle)
        for needle in (".chat-rich-image-load",
                       ".chat-rich-image"):
            self.assertTrue(needle in CSS, needle)
        for needle in (".richimage-load", ".richimage"):
            self.assertTrue(needle in CONSOLE, needle)


if __name__ == "__main__":
    unittest.main()
