"""Devon web safe inline HTML.

Before: inline HTML a model copies from a web page
rendered garbled in both UIs. An <a href="..."> link
became attribute soup with the bare URL autolinked
inside the attribute; an <img> the same; <mark>, <u>,
<s>, <sub>, <sup>, <kbd> and <br> stayed literal tag
words; read-aloud spoke '<a href="link'.

After: a safe inline subset renders through the same
tokens as markdown — <a> links only to safe http/https
(or mailto) destinations with every other attribute
dropped, <img> degrades exactly like a markdown image
(https tap-to-load, http plain alt link, anything else
"Image: alt" words), an <a> wrapping an <img> is the
linked-image token, and strong/b/em/i/s/del/mark/u/
sub/sup/kbd/code/br render as themselves. Unsafe
destinations keep only their label words; unknown tags
and code spans stay literal; the links panel lists
exactly what was offered and speech speaks the label.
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
class HtmlInlineTests(unittest.TestCase):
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
    ";return {parseRichInline, extractEntryLinks," +
    " readAloudSpeechText, appendRichInline};")();
  const link = 'Go <a href="https://example.com/x" ' +
    'title="Docs" onclick="evil()">there</a> now';
  const img = 'Pic <img src="https://img.example/c.png"' +
    ' alt="chart" onerror="evil()"> end';
  const httpImg = '<img src="http://img.example/c.png"' +
    ' alt="chart">';
  const badImg = '<img src="javascript:alert(1)"' +
    ' alt="chart">';
  const wrapped = '<a href="https://example.com">' +
    '<img src="https://img.example/c.png" alt="chart">' +
    '</a>';
  return {
    link: f.parseRichInline(link),
    jsLink: f.parseRichInline(
      '<a href="javascript:alert(1)">click</a>'),
    mail: f.parseRichInline(
      "<a href='mailto:anu@example.com'>mail me</a>"),
    img: f.parseRichInline(img),
    httpImg: f.parseRichInline(httpImg),
    badImg: f.parseRichInline(badImg),
    wrapped: f.parseRichInline(wrapped),
    fmt: f.parseRichInline(
      'A <mark>hot</mark> <u>under</u> <s>gone</s> ' +
      'H<sub>2</sub>O x<sup>2</sup> ' +
      '<kbd>Ctrl</kbd> <strong>bold <em>both</em>' +
      '</strong> <code>a&lt;b</code><br>next'),
    unknown: f.parseRichInline(
      '<script>alert(1)</script> plain'),
    codeSpan: f.parseRichInline('`' + link + '`'),
    panelLink: f.extractEntryLinks(link),
    panelImg: f.extractEntryLinks(img),
    panelHttpImg: f.extractEntryLinks(httpImg),
    panelBad: f.extractEntryLinks(
      '<a href="javascript:alert(1)">click</a> ' +
      badImg),
    panelWrapped: f.extractEntryLinks(wrapped),
    speechLink: f.readAloudSpeechText(link),
    speechImg: f.readAloudSpeechText(img),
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
      f.appendRichInline(parent, f.parseRichInline(
        '<mark>hot</mark><br><kbd>K</kbd>'),
        "rich-", "code", null);
      return parent.children.map(function (c) {
        return { tag: c.tag,
          text: c.children && c.children[0] &&
            c.children[0].text }; });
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
        speech = [(r.pop("speechLink"),
                   r.pop("speechImg")) for r in results]
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        results[0]["speech"] = speech
        return results[0]

    def test_safe_inline_html_both_uis(self):
        r = self._run()
        self.assertEqual(r["link"], [
            {"type": "text", "text": "Go "},
            {"type": "link",
             "href": "https://example.com/x",
             "children": [{"type": "text",
                           "text": "there"}],
             "title": "Docs"},
            {"type": "text", "text": " now"}])
        self.assertNotIn("onclick", json.dumps(r["link"]))
        self.assertEqual(r["jsLink"], [
            {"type": "text", "text": "click"}])
        self.assertEqual(r["mail"][0]["href"],
                         "mailto:anu@example.com")
        self.assertEqual(r["img"], [
            {"type": "text", "text": "Pic "},
            {"type": "image",
             "href": "https://img.example/c.png",
             "alt": "chart"},
            {"type": "text", "text": " end"}])
        self.assertNotIn("onerror", json.dumps(r["img"]))
        self.assertEqual(r["httpImg"], [
            {"type": "link",
             "href": "http://img.example/c.png",
             "children": [{"type": "text",
                           "text": "chart"}]}])
        self.assertEqual(r["badImg"], [
            {"type": "text", "text": "Image: chart"}])
        self.assertEqual(r["wrapped"], [
            {"type": "linked-image",
             "href": "https://example.com",
             "src": "https://img.example/c.png",
             "alt": "chart"}])
        flat = json.dumps(r["fmt"])
        for token in ('"mark"', '"u"', '"del"', '"sub"',
                      '"sup"', '"kbd"', '"strong"',
                      '"em"', '"code"', '"break"'):
            self.assertIn(token, flat)
        self.assertIn("a<b", flat)
        self.assertNotIn("<mark>", flat)
        self.assertNotIn("<br>", flat)
        self.assertEqual(r["unknown"], [
            {"type": "text",
             "text": "<script>alert(1)</script> plain"}])
        self.assertEqual(r["codeSpan"][0]["type"], "code")
        self.assertEqual(r["panelLink"], [
            {"href": "https://example.com/x",
             "label": "there"}])
        self.assertEqual(r["panelImg"], [
            {"href": "https://img.example/c.png",
             "label": "chart"}])
        self.assertEqual(r["panelHttpImg"], [
            {"href": "http://img.example/c.png",
             "label": "chart"}])
        self.assertEqual(r["panelBad"], [])
        self.assertEqual(r["panelWrapped"], [
            {"href": "https://example.com",
             "label": "chart"}])
        for link_speech, img_speech in r["speech"]:
            self.assertEqual(link_speech,
                             "Go there now")
            self.assertIn("Image: chart", img_speech)
            self.assertNotIn("img.example", img_speech)
            self.assertNotIn("href", img_speech)
        self.assertEqual(r["dom"], [
            {"tag": "mark", "text": "hot"},
            {"tag": "br"},
            {"tag": "kbd", "text": "K"}])


if __name__ == "__main__":
    unittest.main()
