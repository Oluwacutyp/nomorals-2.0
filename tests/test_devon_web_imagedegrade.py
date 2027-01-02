"""Devon web degraded plain images.

Before: a plain markdown image whose file was not
https-loadable rendered garbled in both UIs. An http image
became a stray "!" plus a link labelled with the alt text;
a relative, data: or javascript: image stayed literal
"![chart](...)" soup, and read-aloud spoke a stray ")"
for a nested-paren destination. A reference-style http
image never resolved, stranding its definition line.

After: the form is consumed whole and degrades, mirroring
linked images. An https image stays tap-to-load; an http
image is one plain link to the file labelled with the alt
text (title honoured); anything else is plain
"Image: alt" words and never links. Reference http
images resolve into the same degrade and their definition
is dropped. The links panel lists exactly what the reader
was offered, speech names the image with no URL or stray
punctuation, code spans stay code, and raw text is
unmutated for search, export and copy.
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
class ImageDegradeTests(unittest.TestCase):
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
  const http = "![chart](http://img.example/c.png" +
    " \"The Chart\")";
  const js = "![chart](javascript:alert(1))";
  return {
    http: f.parseRichInline("See " + http + " now"),
    rel: f.parseRichInline("![chart](/images/c.png)"),
    data: f.parseRichInline(
      "![chart](data:image/png;base64,AAAA)"),
    js: f.parseRichInline("See " + js + " now"),
    emptyAlt: f.parseRichInline(
      "![](http://img.example/c.png)"),
    emptyBad: f.parseRichInline("![](/images/c.png)"),
    https: f.parseRichInline(
      "![chart](https://img.example/c.png)"),
    codeSpan: f.parseRichInline("`" + http + "`"),
    refHttp: f.parseRichInline(f.parseRichBlocks(
      "See ![chart][img] now\n\n" +
      "[img]: http://img.example/c.png")[0].text),
    panelHttp: f.extractEntryLinks("See " + http),
    panelRel: f.extractEntryLinks(
      "![chart](/images/c.png)"),
    panelJs: f.extractEntryLinks("See " + js),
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

    def test_degraded_plain_image_both_uis(self):
        r = self._run()
        self.assertEqual(r["http"], [
            {"type": "text", "text": "See "},
            {"type": "link",
             "href": "http://img.example/c.png",
             "children": [{"type": "text",
                           "text": "chart"}],
             "title": "The Chart"},
            {"type": "text", "text": " now"}])
        for key in ("rel", "data"):
            self.assertEqual(r[key], [
                {"type": "text",
                 "text": "Image: chart"}], key)
        self.assertEqual(r["js"], [
            {"type": "text", "text": "See "},
            {"type": "text", "text": "Image: chart"},
            {"type": "text", "text": " now"}])
        self.assertEqual(
            r["emptyAlt"][0]["children"][0]["text"],
            "Image")
        self.assertEqual(r["emptyBad"], [
            {"type": "text", "text": "Image"}])
        self.assertEqual(r["https"], [
            {"type": "image",
             "href": "https://img.example/c.png",
             "alt": "chart"}])
        self.assertEqual(r["codeSpan"][0]["type"], "code")
        flat = json.dumps(r["refHttp"])
        self.assertIn("http://img.example/c.png", flat)
        self.assertNotIn("![chart][", flat)
        self.assertNotIn("[img]:", flat)
        self.assertEqual(r["panelHttp"], [
            {"href": "http://img.example/c.png",
             "label": "chart"}])
        self.assertEqual(r["panelRel"], [])
        self.assertEqual(r["panelJs"], [])
        for http_speech, js_speech in r["speech"]:
            for speech in (http_speech, js_speech):
                self.assertIn("Image: chart", speech)
                self.assertNotIn("img.example", speech)
                self.assertNotIn("](", speech)
                self.assertNotIn(")", speech)
        self.assertEqual(r["dom"], {
            "tag": "a",
            "href": "http://img.example/c.png",
            "label": "chart"})


if __name__ == "__main__":
    unittest.main()
