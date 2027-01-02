"""Devon web HTML relative destinations with spaces.

Before: a quoted HTML relative href carrying a space
(``<a href="/guide/my page">docs</a>``) never linked
or listed in any form -- double/single quotes, tab,
soft break, entity space, title, empty label, nested
label, wrapped image and table forms rendered literal
or dropped the link, though the markdown angle form
and HTML absolute/tel/mailto/geo forms with spaces
all linked whole.

After: the whitespace percent-encodes in the href
exactly as in the markdown angle form, in both UIs;
protocol-relative, scheme, drive, data and backslash
forms still refuse, a relative image still degrades
to plain words, and code/spoiler-hidden forms stay
literal or hidden with no leak.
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
class HtmlRelSpaceTests(unittest.TestCase):
    def test_html_relative_space_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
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
        cases = {
            "space": '<a href="/guide/my page">docs</a> end',
            "single": "<a href='/guide/my page'>docs</a> end",
            "tab": '<a href="/guide/my\tpage">docs</a> end',
            "softBreak":
                '<a href="/guide/my\npage">docs</a> end',
            "entity":
                '<a href="/guide/my&#32;page">docs</a> end',
            "title": '<a href="/guide/my page" '
                     'title="Guide">docs</a> end',
            "empty": '<a href="/guide/my page"></a> end',
            "nested":
                '<a href="/guide/my page"><b>docs</b></a> end',
            "wrapImg": '<a href="/guide/my page">'
                       '<img src="https://example.com/x.png" '
                       'alt="pic"></a> end',
            "query": '<a href="/guide?x=a b">docs</a> end',
            "frag":
                '<a href="guide.html#my section">docs</a> end',
            "dot": '<a href="./my page">docs</a> end',
            "file": '<a href="my page.html">docs</a> end',
            "table": "| a |\n| --- |\n"
                     '| <a href="/guide/my page">docs</a> |',
            "protoRel":
                '<a href="//example.com/a b">docs</a> end',
            "js": '<a href="javascript:alert(1) x">docs</a> end',
            "drive": '<a href="C:/my page">docs</a> end',
            "data":
                '<a href="data:text/html,hi there">docs</a> end',
            "backslash":
                '<a href="\\\\example.com/a b">docs</a> end',
            "relImg": '<img src="/img/my pic.png" '
                      'alt="pic"> end',
            "spoiler": '||<a href="/guide/my page">'
                       'secret</a>|| end',
            "code": '`<a href="/guide/my page">docs</a>` end',
        }
        script = r"""
const input = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = input.blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  function links(toks, acc) {
    acc = acc || [];
    toks.forEach(function (t) {
      if (t.type === "link" || t.type === "image" ||
          t.type === "linked-image" ||
          t.type === "anchor")
        acc.push(t.type + ":" +
          (t.href || ("#" + t.target)) + "|" +
          (t.alt !== undefined ? t.alt
            : (function txt(toks) {
                return (toks || []).map(function (c) {
                  return (c.text || "") +
                    txt(c.children); }).join("");
              })(t.children)) +
          "|" + (t.title || ""));
      if (t.children) links(t.children, acc);
    });
    return acc;
  }
  const o = {};
  Object.keys(input.cases).forEach(function (k) {
    o[k] = {
      links: f.parseRichBlocks(input.cases[k])
        .reduce(function (acc, b) {
          if (b.text)
            return links(f.parseRichInline(b.text), acc);
          (b.rows || []).forEach(function (row) {
            row.forEach(function (cell) {
              links(f.parseRichInline(cell), acc);
            });
          });
          return acc;
        }, []),
      panel: f.extractEntryLinks(input.cases[k])
        .map(function (l) {
          return l.href + "|" + l.label; }),
      speech: f.readAloudSpeechText(input.cases[k]),
    };
  });
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(
                {"blocks": blocks, "cases": cases}),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        both = json.loads(proc.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        o = both[0]
        for key, href in (
                ("space", "/guide/my%20page"),
                ("single", "/guide/my%20page"),
                ("tab", "/guide/my%09page"),
                ("softBreak", "/guide/my%0Apage"),
                ("entity", "/guide/my%20page"),
                ("nested", "/guide/my%20page"),
                ("query", "/guide?x=a%20b"),
                ("frag", "guide.html#my%20section"),
                ("dot", "./my%20page"),
                ("file", "my%20page.html"),
                ("table", "/guide/my%20page")):
            self.assertEqual(o[key]["links"], [
                "link:" + href + "|docs|"], key)
            self.assertEqual(o[key]["panel"], [
                href + "|docs"], key)
            self.assertIn("docs", o[key]["speech"], key)
        self.assertEqual(o["title"]["links"], [
            "link:/guide/my%20page|docs|Guide"])
        self.assertEqual(o["title"]["panel"], [
            "/guide/my%20page|docs"])
        self.assertEqual(o["empty"]["links"], [
            "link:/guide/my%20page|/guide/my%20page|"])
        self.assertEqual(o["empty"]["panel"], [
            "/guide/my%20page|/guide/my%20page"])
        self.assertIn("/guide/my page",
                      o["empty"]["speech"])
        self.assertTrue(any(
            link.startswith("link:/guide/my%20page|")
            or link.startswith(
                "linked-image:/guide/my%20page|")
            for link in o["wrapImg"]["links"]),
            o["wrapImg"])
        self.assertIn("/guide/my%20page|pic",
                      o["wrapImg"]["panel"])
        # An escaped backslash rides percent-encoded,
        # never raw where a browser reads it as a
        # slash into a protocol-relative host.
        self.assertEqual(o["backslash"]["links"], [
            "link:%5Cexample.com/a%20b|docs|"])
        self.assertEqual(o["backslash"]["panel"], [
            "%5Cexample.com/a%20b|docs"])
        for key in ("protoRel", "js", "drive", "data",
                    "relImg", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertIn("Image: pic", o["relImg"]["speech"])
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("secret", o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
