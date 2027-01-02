"""Devon web degraded linked images.

Before: a linked image whose image half was not an
https-loadable file -- http, relative or data: -- rendered
garbled in both UIs: a link labelled "![chart" pointing at
the image file, literal "](" words, the real destination
as a bare link and a trailing ")". The mirror form, an
https image wrapped in an unsafe destination such as
javascript:, garbled the same way and read-aloud spoke a
stray ")". The links panel listed the broken label.

After: the form degrades whole. A safe destination with an
unloadable image is one plain destination link labelled
with the alt text; an https image with an unsafe
destination is the usual tap-to-load image alone; neither
safe is plain "Image: alt" words. Reference halves with
an http image resolve into the same degrade, the panel
lists exactly what the reader was offered, and speech
names the image with no URL or punctuation noise. Raw
text is unmutated for search, export and copy.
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


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class LinkedDegradeTests(unittest.TestCase):
    def _run(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function appendRichInline",
                      "function copyCodeBlockText")
                .replace("function copyCodeBlockText", ""),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("rich-render", "links-panel"):
            self.assertEqual(
                _grab(JS, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                _grab(CONSOLE, "/* " + name + ":start",
                      "/* " + name + ":end */"),
                name + " block must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText," +
    " appendRichInline};")();
  const http = "[![chart](http://img.example/c.png)]" +
    "(https://example.com/report \"Report\")";
  const js = "[![chart](https://img.example/c.png)]" +
    "(javascript:alert(1))";
  return {
    http: f.parseRichInline("See " + http + " now"),
    rel: f.parseRichInline(
      "[![chart](/images/c.png)]" +
      "(https://example.com/report)"),
    data: f.parseRichInline(
      "[![chart](data:image/png;base64,AAAA)]" +
      "(https://example.com/report)"),
    emptyAlt: f.parseRichInline(
      "[![](http://img.example/c.png)]" +
      "(https://example.com/report)"),
    jsOuter: f.parseRichInline("See " + js + " now"),
    bothBad: f.parseRichInline(
      "[![chart](data:image/png;base64,AAAA)]" +
      "(javascript:alert(1))"),
    https: f.parseRichInline(
      "[![chart](https://img.example/c.png)]" +
      "(https://example.com/report)"),
    codeSpan: f.parseRichInline("`" + http + "`"),
    refHttp: f.parseRichInline(f.parseRichBlocks(
      "[![chart][img]][rep]\n\n" +
      "[img]: http://img.example/c.png\n" +
      "[rep]: https://example.com/report")[0].text),
    panelHttp: f.extractEntryLinks("See " + http),
    panelJs: f.extractEntryLinks("See " + js),
    panelBad: f.extractEntryLinks(
      "[![chart](http://img.example/c.png)]" +
      "(javascript:alert(1))"),
    speechHttp: f.readAloudSpeechText(
      "See " + http + " now"),
    speechJs: f.readAloudSpeechText("See " + js + " now"),
    dom: (function () {
      global.document = {
        createElement: function (tag) {
          return { tag: tag, children: [], attrs: {},
            setAttribute: function (k, v) {
              this.attrs[k] = v; },
            addEventListener: function () {},
            appendChild: function (c) {
              this.children.push(c); } };
        },
        createTextNode: function (t) {
          return { text: t }; }
      };
      const parent = { children: [],
        appendChild: function (c) {
          this.children.push(c); } };
      f.appendRichInline(parent,
        f.parseRichInline(http), "rich-", "code", null);
      const a = parent.children[0];
      return { tag: a.tag, href: a.href,
        label: a.children[0].text };
    })()
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        speech = [(r.pop("speechHttp"),
                   r.pop("speechJs")) for r in results]
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        results[0]["speech"] = speech
        return results[0]

    def test_degraded_linked_image_both_uis(self):
        r = self._run()
        dest = {"type": "link",
                "href": "https://example.com/report",
                "children": [{"type": "text",
                              "text": "chart"}],
                "title": "Report"}
        self.assertEqual(r["http"], [
            {"type": "text", "text": "See "}, dest,
            {"type": "text", "text": " now"}])
        for key in ("rel", "data"):
            self.assertEqual(r[key][0]["type"], "link", key)
            self.assertEqual(
                r[key][0]["href"],
                "https://example.com/report", key)
            self.assertEqual(
                r[key][0]["children"][0]["text"],
                "chart", key)
        self.assertEqual(
            r["emptyAlt"][0]["children"][0]["text"],
            "Image")
        self.assertEqual(r["jsOuter"], [
            {"type": "text", "text": "See "},
            {"type": "image",
             "href": "https://img.example/c.png",
             "alt": "chart"},
            {"type": "text", "text": " now"}])
        self.assertEqual(r["bothBad"], [
            {"type": "text", "text": "Image: chart"}])
        self.assertEqual(r["https"][0]["type"],
                         "linked-image")
        self.assertEqual(r["codeSpan"][0]["type"], "code")
        flat = json.dumps(r["refHttp"])
        self.assertIn("https://example.com/report", flat)
        self.assertNotIn("![chart", flat)
        self.assertNotIn("img.example", flat)
        self.assertEqual(r["panelHttp"], [
            {"href": "https://example.com/report",
             "label": "chart"}])
        self.assertEqual(r["panelJs"], [
            {"href": "https://img.example/c.png",
             "label": "chart"}])
        self.assertEqual(r["panelBad"], [])
        for http_speech, js_speech in r["speech"]:
            for speech in (http_speech, js_speech):
                self.assertIn("Image: chart", speech)
                self.assertNotIn("img.example", speech)
                self.assertNotIn("](", speech)
                self.assertNotIn(")", speech)
        self.assertEqual(r["dom"], {
            "tag": "a",
            "href": "https://example.com/report",
            "label": "chart"})


if __name__ == "__main__":
    unittest.main()
