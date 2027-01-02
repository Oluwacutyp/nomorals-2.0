"""Devon web astral invisible format chars.

Before: astral invisible characters -- tag
characters (U+E0001, U+E0020-U+E007F), variation
selectors supplement (U+E0100-U+E01EF), shorthand
format controls (U+1BCA0-U+1BCA3), musical format
controls (U+1D173-U+1D182) and Egyptian format
controls (U+13430-U+13438) -- rode raw and
invisible in the href in every form, a bare
exam<tag>ple.com tail-minted a ple.com link, and
mailto/tel/geo forms carrying one refused
outright. BMP invisibles already encoded whole
(audit204/205); this was the named residual, the
class mechanism being BMP-only.

After: these characters percent-encode as their
UTF-8 bytes in the href in both UIs (tag-a
%F3%A0%81%A1, VS supplement %F3%A0%84%80); tel
joins the number, geo drops the coordinate gap,
mailto encodes the local part. One in any host
label or in credentials refuses whole with no
tail link or password leak, protocol-relative/
scheme forms still refuse, a relative image still
degrades to plain words, and code/spoiler-hidden
forms stay literal or hidden. Bare prose URLs
encode the character whole in the path.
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
TAG = "\U000e0061"
TAGLANG = "\U000e0001"
VSS = "\U000e0100"
SH = "\U0001bca0"
MU = "\U0001d173"
EG = "\U00013430"


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class Format3Tests(unittest.TestCase):
    def test_format3_both_uis(self):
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
            "htmlRel": '<a href="/guide/my' + TAG +
                       'page">docs</a> end',
            "htmlAbs": '<a href="https://example.com/my' +
                       VSS + 'page">docs</a> end',
            "tagLang": '<a href="/guide/my' + TAGLANG +
                       'page">docs</a> end',
            "sh": '<a href="/guide/my' + SH +
                  'page">docs</a> end',
            "mu": '<a href="/guide/my' + MU +
                  'page">docs</a> end',
            "eg": '<a href="/guide/my' + EG +
                  'page">docs</a> end',
            "entity": '<a href="/guide/my&#917601;page">'
                      'docs</a> end',
            "encoded": '<a href="/guide/my%F3%A0%81%A1page">'
                       'docs</a> end',
            "mdAngle": '[docs](</guide/my' + TAG +
                       'page>) end',
            "angleAbs": '<https://example.com/my' + TAG +
                        'page> end',
            "angleRel": '</guide/my' + VSS + 'page> end',
            "refDef": '[docs][d]\n\n[d]: </guide/my' + TAG +
                      'page>',
            "img": '![pic](<https://example.com/my' + TAG +
                   'pic.png>) end',
            "mailto": '[mail](<mailto:user' + TAG +
                      'name@example.com>) end',
            "mailtoAngle": '<mailto:user' + VSS +
                           'name@example.com> end',
            "tel": '[call](<tel:+1' + TAG + '555' + VSS +
                   '1234567>) end',
            "geo": '[map](<geo:37.7,' + TAG +
                   '-122.4>) end',
            "empty": '<a href="/guide/my' + TAG +
                     'page"></a> end',
            "table": "| a |\n| --- |\n"
                     '| <a href="/guide/my' + TAG +
                     'page">docs</a> |',
            "host": '<a href="https://exam' + TAG +
                    'ple.com/x">docs</a> end',
            "hostAngle": '<https://exam' + VSS +
                         'ple.com/x> end',
            "hostBare": 'exam' + TAG + 'ple.com end',
            "hostBareVss": 'exam' + VSS + 'ple.com end',
            "hostWww": 'www.exam' + TAG + 'ple.com end',
            "hostMail": 'user@exam' + TAG + 'ple.com end',
            "hostMailAngle": '<mailto:user@exam' + TAG +
                             'ple.com> end',
            "hostMailHtml": '<a href="mailto:user@exam' +
                            TAG + 'ple.com">mail</a> end',
            "cred": '<a href="https://user:pa' + TAG +
                    'ss@example.com/x">docs</a> end',
            "protoRel": '<a href="//example.com/a' + TAG +
                        'b">docs</a> end',
            "js": '<a href="javascript:alert(1)' + TAG +
                  'x">docs</a> end',
            "relImg": '<img src="/img/my' + TAG +
                      'pic.png" alt="pic"> end',
            "spoiler": '||<a href="/guide/my' + TAG +
                       'page">secret</a>|| end',
            "code": '`<a href="/guide/my' + TAG +
                    'page">docs</a>` end',
            "bare": 'see https://example.com/my' + TAG +
                    'page end',
            "barePath": 'example.com/my' + TAG +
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
                ("htmlRel", "/guide/my%F3%A0%81%A1page"),
                ("htmlAbs",
                 "https://example.com/my%F3%A0%84%80page"),
                ("tagLang", "/guide/my%F3%A0%80%81page"),
                ("sh", "/guide/my%F0%9B%B2%A0page"),
                ("mu", "/guide/my%F0%9D%85%B3page"),
                ("eg", "/guide/my%F0%93%90%B0page"),
                ("entity", "/guide/my%F3%A0%81%A1page"),
                ("encoded", "/guide/my%F3%A0%81%A1page"),
                ("mdAngle", "/guide/my%F3%A0%81%A1page"),
                ("angleAbs",
                 "https://example.com/my%F3%A0%81%A1page"),
                ("angleRel", "/guide/my%F3%A0%84%80page"),
                ("refDef", "/guide/my%F3%A0%81%A1page"),
                ("table", "/guide/my%F3%A0%81%A1page")):
            self.assertTrue(
                any(link.startswith("link:" + href + "|")
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any(p.startswith(href + "|")
                    for p in o[key]["panel"]),
                (key, o[key]))
            for link in o[key]["links"]:
                self.assertTrue(
                    all(c not in (TAG, TAGLANG, VSS, SH, MU, EG)
                        for c in link.split("|")[0]),
                    (key, link))
        for key in ("htmlRel", "mdAngle", "refDef",
                    "table"):
            self.assertIn("docs", o[key]["speech"], key)
        self.assertIn("example.com/my",
                      o["angleAbs"]["speech"])
        self.assertIn("page", o["angleAbs"]["speech"])
        self.assertTrue(
            any("my%F3%A0%81%A1pic.png" in link
                for link in o["img"]["links"]), o["img"])
        self.assertTrue(
            any("my%F3%A0%81%A1pic.png" in p
                for p in o["img"]["panel"]), o["img"])
        for key, enc in (
                ("mailto",
                 "mailto:user%F3%A0%81%A1name@example.com"),
                ("mailtoAngle",
                 "mailto:user%F3%A0%84%80name@example.com")):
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
            any(p.startswith("/guide/my%F3%A0%81%A1page|")
                for p in o["empty"]["panel"]), o["empty"])
        for key in ("host", "hostAngle", "hostBare",
                    "hostBareVss", "hostWww", "hostMail",
                    "hostMailAngle", "hostMailHtml", "cred", "protoRel",
                    "js", "relImg", "code"):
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
                "https://example.com/my%F3%A0%81%A1page|")
                for p in o["bare"]["panel"]),
            o["bare"])
        self.assertTrue(
            any(p.startswith(
                "https://example.com/my%F3%A0%81%A1page|")
                for p in o["barePath"]["panel"]),
            o["barePath"])


if __name__ == "__main__":
    unittest.main()
