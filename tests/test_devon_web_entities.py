"""Devon web HTML entities: &amp; &#8377; &mdash; and friends.

Before: a reply carrying HTML entities -- the form a model
emits when it copies from a web page, a feed or an email --
rendered them as literal soup in both UIs: "Tom &amp; Jerry
paid &#8377;500 &mdash; 5 &lt; 6". Worse, a markdown link
whose query carried &amp; pointed at ?a=1&amp;b=2, so the
second parameter arrived under the wrong name.

After: named, decimal and hex entities decode in text,
link labels/titles, image alt text and destinations (the
links panel agrees), while code spans keep them literal,
unknown or malformed entities stay exactly as sent, and
decoded words are still plain text nodes -- &lt;script&gt;
reads as words, never as markup. Raw text is unmutated, so
search, export and copy see exactly what Devon sent.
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
class EntitiesTests(unittest.TestCase):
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
        self.assertEqual(
            _grab(JS, "function appendRichInline",
                  "function copyCodeBlockText"),
            _grab(CONSOLE, "function appendRichInline",
                  "function copyCodeBlockText"),
            "appendRichInline must be identical")
        script = r"""
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, extractEntryLinks," +
    " readAloudSpeechText, appendRichInline};")();
  const T = f.parseRichInline;
  return {
    basic: T("Tom &amp; Jerry paid &#8377;500 " +
      "&mdash; 5 &lt; 6 &copy; 2027 &hellip;"),
    named: T("&quot;caf&eacute;&quot; &ntilde; " +
      "&alpha; &le; &beta; &rarr; &check; it&#39;s"),
    hex: T("&#x20B9;500 and &#X41;"),
    unknown: T("&banana; &amp no semi &#0; " +
      "&#xD800; &#99999999; AT&T"),
    star: T("&#42;not bold&#42;"),
    bold: T("**Tom &amp; Jerry**"),
    codeSpan: T("`&amp; &#8377;`"),
    link: T("[Tom &amp; Jerry]" +
      "(https://example.com/?a=1&amp;b=2 " +
      "\"The &quot;docs&quot;\")"),
    bare: T("see https://example.com/?a=1&amp;b=2 end"),
    image: T("![Tom &amp; Jerry]" +
      "(https://i.example/x.png)"),
    panel: f.extractEntryLinks(
      "[Tom &amp; Jerry]" +
      "(https://example.com/?a=1&amp;b=2) and " +
      "https://example.com/?a=1&amp;b=2"),
    speech: f.readAloudSpeechText(
      "Tom &amp; Jerry &#8377;500 &mdash; done"),
    dom: (function () {
      const made = [];
      global.document = {
        createElement: function (tag) {
          const el = { tag: tag, children: [],
            attrs: {}, listeners: {},
            setAttribute: function (k, v) {
              this.attrs[k] = v; },
            addEventListener: function (k, fn) {
              this.listeners[k] = fn; },
            appendChild: function (c) {
              this.children.push(c); c.parentNode = this; },
            replaceChild: function (n, o) {
              const i = this.children.indexOf(o);
              this.children[i] = n; n.parentNode = this; } };
          made.push(el);
          return el;
        },
        createTextNode: function (t) {
          return { text: t }; }
      };
      const parent = { children: [],
        appendChild: function (c) {
          this.children.push(c); c.parentNode = this; },
        replaceChild: function (n, o) {
          const i = this.children.indexOf(o);
          this.children[i] = n; n.parentNode = this; } };
      f.appendRichInline(parent,
        T("a &lt;script&gt;alert(1)&lt;/script&gt; b"),
        "rich-", "code", null);
      return {
        texts: parent.children.map(function (c) {
          return c.text || ""; }),
        tags: made.map(function (e) { return e.tag; })
      };
    })()
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        speech = [r.pop("speech") for r in results]
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        results[0]["speech"] = speech
        return results[0]

    def test_entities_both_uis(self):
        r = self._run()
        self.assertEqual(r["basic"], [
            {"type": "text",
             "text": "Tom & Jerry paid \u20b9500 "
                     "\u2014 5 < 6 \u00a9 2027 \u2026"}])
        self.assertEqual(r["named"], [
            {"type": "text",
             "text": "\"caf\u00e9\" \u00f1 \u03b1 "
                     "\u2264 \u03b2 \u2192 \u2713 it's"}])
        self.assertEqual(r["hex"], [
            {"type": "text", "text": "\u20b9500 and A"}])
        self.assertEqual(r["unknown"], [
            {"type": "text",
             "text": "&banana; &amp no semi &#0; "
                     "&#xD800; &#99999999; AT&T"}])
        self.assertEqual(r["star"], [
            {"type": "text", "text": "*not bold*"}])
        self.assertEqual(r["bold"], [
            {"type": "strong", "children": [
                {"type": "text",
                 "text": "Tom & Jerry"}]}])
        self.assertEqual(r["codeSpan"], [
            {"type": "code", "text": "&amp; &#8377;"}])
        self.assertEqual(r["link"], [
            {"type": "link",
             "href": "https://example.com/?a=1&b=2",
             "title": "The \"docs\"",
             "children": [
                 {"type": "text",
                  "text": "Tom & Jerry"}]}])
        self.assertEqual(r["bare"][1], {
            "type": "link",
            "href": "https://example.com/?a=1&b=2",
            "children": [{
                "type": "text",
                "text": "https://example.com/?a=1&b=2"}]})
        self.assertEqual(r["image"], [
            {"type": "image",
             "href": "https://i.example/x.png",
             "alt": "Tom & Jerry"}])
        self.assertEqual(r["panel"], [
            {"href": "https://example.com/?a=1&b=2",
             "label": "Tom & Jerry"}])
        for speech in r["speech"]:
            self.assertIn("\u20b9500", speech)
            self.assertIn("\u2014", speech)
            self.assertNotIn("&amp;", speech)
            self.assertNotIn("&#", speech)
        self.assertEqual(
            r["dom"]["texts"],
            ["a <script>alert(1)</script> b"])
        self.assertNotIn("script", r["dom"]["tags"])


if __name__ == "__main__":
    unittest.main()
