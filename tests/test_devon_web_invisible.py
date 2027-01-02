"""Devon web invisible format chars in destinations.

Before: an invisible Unicode format character
(zero-width non-joiner/joiner U+200C/U+200D, word
joiner U+2060, soft hyphen U+00AD, bidi marks and
controls, combining grapheme joiner, Arabic letter
mark -- the paste-from-web/Word shape) inside a
destination rode raw and invisible in the href,
including in the host, where exam<ZWNJ>ple.com
linked as a look-alike of example.com; mailto and
tel forms carrying one refused outright. Line
separators and zero-width space already encoded
whole (audit203); this was its named residual.

After: invisible format characters percent-encode
as their UTF-8 bytes in the href in both UIs
(ZWNJ %E2%80%8C, ZWJ %E2%80%8D, word joiner
%E2%81%A0, soft hyphen %C2%AD); tel joins the
number, geo drops the coordinate gap, mailto
encodes the local part. One in the host or in
credentials refuses whole with no tail link or
password leak, protocol-relative/scheme forms
still refuse, a relative image still degrades to
plain words, and code/spoiler-hidden forms stay
literal or hidden. Bare prose URLs encode the
invisible character whole, as zero-width space
already did.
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
ZWNJ = "\u200c"
ZWJ = "\u200d"
WJ = "\u2060"
SHY = "\u00ad"
LRM = "\u200e"
RLO = "\u202e"
CGJ = "\u034f"
ALM = "\u061c"


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class InvisibleTests(unittest.TestCase):
    def test_invisible_both_uis(self):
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
            "htmlRel": '<a href="/guide/my' + ZWNJ +
                       'page">docs</a> end',
            "htmlAbs": '<a href="https://example.com/my' +
                       ZWJ + 'page">docs</a> end',
            "wj": '<a href="/guide/my' + WJ +
                  'page">docs</a> end',
            "shy": '<a href="/guide/my' + SHY +
                   'page">docs</a> end',
            "lrm": '<a href="/guide/my' + LRM +
                   'page">docs</a> end',
            "rlo": '<a href="/guide/my' + RLO +
                   'page">docs</a> end',
            "cgj": '<a href="/guide/my' + CGJ +
                   'page">docs</a> end',
            "alm": '<a href="/guide/my' + ALM +
                   'page">docs</a> end',
            "entity": '<a href="/guide/my&#8204;page">'
                      'docs</a> end',
            "encoded": '<a href="/guide/my%E2%80%8Cpage">'
                       'docs</a> end',
            "mdAngle": '[docs](</guide/my' + ZWNJ +
                       'page>) end',
            "angleAbs": '<https://example.com/my' + ZWNJ +
                        'page> end',
            "angleRel": '</guide/my' + ZWJ + 'page> end',
            "refDef": '[docs][d]\n\n[d]: </guide/my' + WJ +
                      'page>',
            "img": '![pic](<https://example.com/my' + ZWNJ +
                   'pic.png>) end',
            "mailto": '[mail](<mailto:user' + ZWNJ +
                      'name@example.com>) end',
            "mailtoAngle": '<mailto:user' + ZWJ +
                           'name@example.com> end',
            "tel": '[call](<tel:+1' + ZWNJ + '555' + WJ +
                   '1234567>) end',
            "geo": '[map](<geo:37.7,' + ZWNJ +
                   '-122.4>) end',
            "empty": '<a href="/guide/my' + ZWNJ +
                     'page"></a> end',
            "table": "| a |\n| --- |\n"
                     '| <a href="/guide/my' + ZWNJ +
                     'page">docs</a> |',
            "host": '<a href="https://exam' + ZWNJ +
                    'ple.com/x">docs</a> end',
            "hostAngle": '<https://exam' + ZWJ +
                         'ple.com/x> end',
            "hostRlo": '<a href="https://exam' + RLO +
                       'ple.com/x">docs</a> end',
            "cred": '<a href="https://user:pa' + ZWNJ +
                    'ss@example.com/x">docs</a> end',
            "protoRel": '<a href="//example.com/a' + ZWNJ +
                        'b">docs</a> end',
            "js": '<a href="javascript:alert(1)' + ZWNJ +
                  'x">docs</a> end',
            "relImg": '<img src="/img/my' + ZWNJ +
                      'pic.png" alt="pic"> end',
            "spoiler": '||<a href="/guide/my' + ZWNJ +
                       'page">secret</a>|| end',
            "code": '`<a href="/guide/my' + ZWNJ +
                    'page">docs</a>` end',
            "bare": 'see https://example.com/my' + ZWNJ +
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
                ("htmlRel", "/guide/my%E2%80%8Cpage"),
                ("htmlAbs",
                 "https://example.com/my%E2%80%8Dpage"),
                ("wj", "/guide/my%E2%81%A0page"),
                ("shy", "/guide/my%C2%ADpage"),
                ("lrm", "/guide/my%E2%80%8Epage"),
                ("rlo", "/guide/my%E2%80%AEpage"),
                ("cgj", "/guide/my%CD%8Fpage"),
                ("alm", "/guide/my%D8%9Cpage"),
                ("entity", "/guide/my%E2%80%8Cpage"),
                ("encoded", "/guide/my%E2%80%8Cpage"),
                ("mdAngle", "/guide/my%E2%80%8Cpage"),
                ("angleAbs",
                 "https://example.com/my%E2%80%8Cpage"),
                ("angleRel", "/guide/my%E2%80%8Dpage"),
                ("refDef", "/guide/my%E2%81%A0page"),
                ("table", "/guide/my%E2%80%8Cpage")):
            self.assertTrue(
                any(link.startswith("link:" + href + "|")
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any(p.startswith(href + "|")
                    for p in o[key]["panel"]),
                (key, o[key]))
            # No raw invisible rides the href.
            for link in o[key]["links"]:
                self.assertTrue(
                    all(ord(c) > 0x20 and
                        c not in (ZWNJ, ZWJ, WJ, SHY, LRM,
                                  RLO, CGJ, ALM)
                        for c in link.split("|")[0]),
                    (key, link))
        for key in ("htmlRel", "mdAngle", "refDef",
                    "table"):
            self.assertIn("docs", o[key]["speech"], key)
        self.assertIn("example.com/my",
                      o["angleAbs"]["speech"])
        self.assertIn("page", o["angleAbs"]["speech"])
        self.assertTrue(
            any("my%E2%80%8Cpic.png" in link
                for link in o["img"]["links"]), o["img"])
        self.assertTrue(
            any("my%E2%80%8Cpic.png" in p
                for p in o["img"]["panel"]), o["img"])
        for key, enc in (
                ("mailto",
                 "mailto:user%E2%80%8Cname@example.com"),
                ("mailtoAngle",
                 "mailto:user%E2%80%8Dname@example.com")):
            self.assertTrue(
                any(enc in link
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any(enc in p for p in o[key]["panel"]),
                (key, o[key]))
        self.assertTrue(
            any("tel:+15551234567" in link
                for link in o["tel"]["links"]), o["tel"])
        self.assertTrue(
            any(p.startswith("tel:+15551234567|")
                for p in o["tel"]["panel"]), o["tel"])
        self.assertTrue(
            any("geo:37.7,-122.4" in link
                for link in o["geo"]["links"]), o["geo"])
        self.assertTrue(
            any(p.startswith("geo:37.7,-122.4|")
                for p in o["geo"]["panel"]), o["geo"])
        self.assertTrue(
            any(p.startswith("/guide/my%E2%80%8Cpage|")
                for p in o["empty"]["panel"]), o["empty"])
        for key in ("host", "hostAngle", "hostRlo",
                    "cred", "protoRel", "js",
                    "relImg", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertNotIn("pa", o["cred"]["speech"]
                         .replace("example", ""))
        self.assertIn("Image: pic",
                      o["relImg"]["speech"])
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("secret",
                         o["spoiler"]["speech"])
        self.assertTrue(
            any(p.startswith(
                "https://example.com/my%E2%80%8Cpage|")
                for p in o["bare"]["panel"]),
            o["bare"])


if __name__ == "__main__":
    unittest.main()
