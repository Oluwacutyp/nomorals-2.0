"""Devon web line separators in destinations.

Before: a line/paragraph separator (U+2028/U+2029,
the paste-from-Word/web shape) or a byte-order mark
(U+FEFF) inside a delimited destination never linked
or listed whole in any form -- quoted HTML href,
markdown angle, angle autolink, relative angle,
reference definition, image, mailto, tel and geo
forms rendered literal, truncated to the head
address, or vanished from read-aloud, though the
Unicode space separators in the same delimited forms
linked whole (audit202). A zero-width space
(U+200B) rode raw and invisible in the href.

After: line/paragraph separators, BOM and zero-width
space percent-encode as their UTF-8 bytes in the
href (U+2028 %E2%80%A8, U+2029 %E2%80%A9, U+FEFF
%EF%BB%BF, U+200B %E2%80%8B) in both UIs; tel joins
the number, geo drops the coordinate gap, mailto
encodes the local part. A separator in the host or
in credentials still refuses whole, protocol-
relative/scheme forms still refuse, a relative image
still degrades to plain words, and code/spoiler-
hidden forms stay literal or hidden with no leak.
Bare prose URLs still end at a line/paragraph
separator, as at a Unicode space.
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
LS = "\u2028"
PS = "\u2029"
BOM = "\ufeff"
ZW = "\u200b"


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class LineSepTests(unittest.TestCase):
    def test_line_separator_both_uis(self):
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
            "htmlRel": '<a href="/guide/my' + LS +
                       'page">docs</a> end',
            "htmlAbs": '<a href="https://example.com/my' +
                       PS + 'page">docs</a> end',
            "bom": '<a href="/guide/my' + BOM +
                   'page">docs</a> end',
            "zwsp": '<a href="/guide/my' + ZW +
                    'page">docs</a> end',
            "zwspAbs": '<a href="https://example.com/my' +
                       ZW + 'page">docs</a> end',
            "entity": '<a href="/guide/my&#8232;page">'
                      'docs</a> end',
            "mdAngle": '[docs](</guide/my' + LS +
                       'page>) end',
            "mdAngleAbs": '[docs](<https://example.com/my' +
                          PS + 'page>) end',
            "angleAbs": '<https://example.com/my' + LS +
                        'page> end',
            "angleRel": '</guide/my' + PS + 'page> end',
            "angleZw": '<https://example.com/my' + ZW +
                       'page> end',
            "refDef": '[docs][d]\n\n[d]: </guide/my' + BOM +
                      'page>',
            "img": '![pic](<https://example.com/my' + LS +
                   'pic.png>) end',
            "htmlImg": '<img src="https://example.com/my' +
                       PS + 'pic.png" alt="pic"> end',
            "mailto": '[mail](<mailto:user' + LS +
                      'name@example.com>) end',
            "mailtoAngle": '<mailto:user' + PS +
                           'name@example.com> end',
            "mailtoHtml": '<a href="mailto:user' + ZW +
                          'name@example.com">mail</a> end',
            "tel": '[call](<tel:+1' + LS + '555' + PS +
                   '123' + ZW + '4567>) end',
            "telAngle": '<tel:+1' + LS + '5551234567> end',
            "geo": '[map](<geo:37.7,' + PS +
                   '-122.4>) end',
            "geoAngle": '<geo:37.7,' + LS + '-122.4> end',
            "empty": '<a href="/guide/my' + ZW +
                     'page"></a> end',
            "table": "| a |\n| --- |\n"
                     '| <a href="/guide/my' + LS +
                     'page">docs</a> |',
            "host": '<a href="https://exa' + LS +
                    'mple.com/x">docs</a> end',
            "cred": '<a href="https://user:pass' + PS +
                    'word@example.com/x">docs</a> end',
            "protoRel": '<a href="//example.com/a' + ZW +
                        'b">docs</a> end',
            "js": '<a href="javascript:alert(1)' + LS +
                  'x">docs</a> end',
            "relImg": '<img src="/img/my' + LS +
                      'pic.png" alt="pic"> end',
            "spoiler": '||<a href="/guide/my' + LS +
                       'page">secret</a>|| end',
            "code": '`<a href="/guide/my' + LS +
                    'page">docs</a>` end',
            "bare": 'see https://example.com/my' + LS +
                    'page end',
            "bareZw": 'see https://example.com/my' + ZW +
                      'page end',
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
                ("htmlRel", "/guide/my%E2%80%A8page"),
                ("htmlAbs",
                 "https://example.com/my%E2%80%A9page"),
                ("bom", "/guide/my%EF%BB%BFpage"),
                ("zwsp", "/guide/my%E2%80%8Bpage"),
                ("zwspAbs",
                 "https://example.com/my%E2%80%8Bpage"),
                ("entity", "/guide/my%E2%80%A8page"),
                ("mdAngle", "/guide/my%E2%80%A8page"),
                ("mdAngleAbs",
                 "https://example.com/my%E2%80%A9page"),
                ("angleAbs",
                 "https://example.com/my%E2%80%A8page"),
                ("angleRel", "/guide/my%E2%80%A9page"),
                ("angleZw",
                 "https://example.com/my%E2%80%8Bpage"),
                ("refDef", "/guide/my%EF%BB%BFpage"),
                ("table", "/guide/my%E2%80%A8page")):
            self.assertTrue(
                any(link.startswith("link:" + href + "|")
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any(p.startswith(href + "|")
                    for p in o[key]["panel"]),
                (key, o[key]))
        for key in ("htmlRel", "mdAngle", "refDef",
                    "table"):
            self.assertIn("docs", o[key]["speech"], key)
        self.assertIn("example.com/my",
                      o["angleAbs"]["speech"])
        self.assertIn("page", o["angleAbs"]["speech"])
        self.assertIn("/guide/my", o["angleRel"]["speech"])
        self.assertIn("page", o["angleRel"]["speech"])
        for key, enc in (("img", "my%E2%80%A8pic.png"),
                         ("htmlImg",
                          "my%E2%80%A9pic.png")):
            self.assertTrue(
                any(enc in link
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any(enc in p for p in o[key]["panel"]),
                (key, o[key]))
        for key, enc in (
                ("mailto",
                 "mailto:user%E2%80%A8name@example.com"),
                ("mailtoAngle",
                 "mailto:user%E2%80%A9name@example.com"),
                ("mailtoHtml",
                 "mailto:user%E2%80%8Bname@example.com")):
            self.assertTrue(
                any(enc in link
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any(enc in p for p in o[key]["panel"]),
                (key, o[key]))
        for key in ("tel", "telAngle"):
            self.assertTrue(
                any("tel:+15551234567" in link
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any(p.startswith("tel:+15551234567|")
                    for p in o[key]["panel"]),
                (key, o[key]))
        for key in ("geo", "geoAngle"):
            self.assertTrue(
                any("geo:37.7,-122.4" in link
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any(p.startswith("geo:37.7,-122.4|")
                    for p in o[key]["panel"]),
                (key, o[key]))
        self.assertTrue(
            any(p.startswith("/guide/my%E2%80%8Bpage|")
                for p in o["empty"]["panel"]), o["empty"])
        self.assertIn("/guide/my", o["empty"]["speech"])
        for key in ("host", "cred", "protoRel", "js",
                    "relImg", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertNotIn("pass", o["cred"]["speech"])
        self.assertIn("Image: pic",
                      o["relImg"]["speech"])
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("secret",
                         o["spoiler"]["speech"])
        # Bare prose still ends at the line separator,
        # and a bare zero-width space encodes whole.
        self.assertEqual(o["bare"]["panel"], [
            "https://example.com/my|"
            "https://example.com/my"])
        self.assertTrue(
            any(p.startswith(
                "https://example.com/my%E2%80%8Bpage|")
                for p in o["bareZw"]["panel"]),
            o["bareZw"])


if __name__ == "__main__":
    unittest.main()
