"""Devon web remaining invisible format chars.

Before: the BMP invisible characters audit204 did
not claim -- variation selectors (U+FE00-U+FE0F),
Mongolian vowel separator/free variation selectors
(U+180B-U+180F), deprecated format controls
(U+206A-U+206F), interlinear annotation anchors
(U+FFF9-U+FFFB), Arabic/Syriac format marks
(U+0600-U+0605, U+070F, U+0890-U+0891, U+08E2),
Khmer inherent marks and Hangul fillers -- rode raw
and invisible in the href in every form, including
in the host, where exam<VS16>ple.com linked as a
look-alike of example.com in delimited, bare, www
and mail forms, and a bare exam<MVS>ple.com
tail-minted a ple.com link; mailto/tel/geo forms
carrying one refused outright. ZWNJ/ZWJ and friends
already encoded whole (audit204); this was its
named residual.

After: these characters percent-encode as their
UTF-8 bytes in the href in both UIs (VS16
%EF%B8%8F, MVS %E1%A0%8E); tel joins the number,
geo drops the coordinate gap, mailto encodes the
local part. One in any host label (delimited, bare,
www or mail domain) or in credentials refuses
whole with no tail link or password leak,
protocol-relative/scheme forms still refuse, a
relative image still degrades to plain words, and
code/spoiler-hidden forms stay literal or hidden.
Bare prose URLs encode the character whole in the
path. Astral tag/variation characters still ride
raw (named residual).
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
VS = "\ufe0f"
VS1 = "\ufe00"
MVS = "\u180e"
FVS = "\u180b"
DEP = "\u206a"
IAA = "\ufff9"
ANS = "\u0600"
SYR = "\u070f"
FILL = "\u3164"
KHM = "\u17b4"
CGJ = "\u034f"


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class Format2Tests(unittest.TestCase):
    def test_format2_both_uis(self):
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
            "htmlRel": '<a href="/guide/my' + VS +
                       'page">docs</a> end',
            "htmlAbs": '<a href="https://example.com/my' +
                       MVS + 'page">docs</a> end',
            "vs1": '<a href="/guide/my' + VS1 +
                   'page">docs</a> end',
            "fvs": '<a href="/guide/my' + FVS +
                   'page">docs</a> end',
            "dep": '<a href="/guide/my' + DEP +
                   'page">docs</a> end',
            "iaa": '<a href="/guide/my' + IAA +
                   'page">docs</a> end',
            "ans": '<a href="/guide/my' + ANS +
                   'page">docs</a> end',
            "syr": '<a href="/guide/my' + SYR +
                   'page">docs</a> end',
            "fill": '<a href="/guide/my' + FILL +
                    'page">docs</a> end',
            "khm": '<a href="/guide/my' + KHM +
                   'page">docs</a> end',
            "entity": '<a href="/guide/my&#65039;page">'
                      'docs</a> end',
            "encoded": '<a href="/guide/my%EF%B8%8Fpage">'
                       'docs</a> end',
            "mdAngle": '[docs](</guide/my' + VS +
                       'page>) end',
            "angleAbs": '<https://example.com/my' + VS +
                        'page> end',
            "angleRel": '</guide/my' + MVS + 'page> end',
            "refDef": '[docs][d]\n\n[d]: </guide/my' + VS +
                      'page>',
            "img": '![pic](<https://example.com/my' + VS +
                   'pic.png>) end',
            "mailto": '[mail](<mailto:user' + VS +
                      'name@example.com>) end',
            "mailtoAngle": '<mailto:user' + MVS +
                           'name@example.com> end',
            "tel": '[call](<tel:+1' + VS + '555' + MVS +
                   '1234567>) end',
            "geo": '[map](<geo:37.7,' + VS +
                   '-122.4>) end',
            "empty": '<a href="/guide/my' + VS +
                     'page"></a> end',
            "table": "| a |\n| --- |\n"
                     '| <a href="/guide/my' + VS +
                     'page">docs</a> |',
            "host": '<a href="https://exam' + VS +
                    'ple.com/x">docs</a> end',
            "hostAngle": '<https://exam' + MVS +
                         'ple.com/x> end',
            "hostBare": 'exam' + VS + 'ple.com end',
            "hostBareMvs": 'exam' + MVS + 'ple.com end',
            "hostWww": 'www.exam' + VS + 'ple.com end',
            "hostMail": 'user@exam' + VS + 'ple.com end',
            "hostMailAngle": '<mailto:user@exam' + VS +
                             'ple.com> end',
            "hostMailHtml": '<a href="mailto:user@exam' +
                            VS + 'ple.com">mail</a> end',
            "hostMailCgj": 'user@exam' + CGJ +
                           'ple.com end',
            "cred": '<a href="https://user:pa' + VS +
                    'ss@example.com/x">docs</a> end',
            "protoRel": '<a href="//example.com/a' + VS +
                        'b">docs</a> end',
            "js": '<a href="javascript:alert(1)' + VS +
                  'x">docs</a> end',
            "relImg": '<img src="/img/my' + VS +
                      'pic.png" alt="pic"> end',
            "spoiler": '||<a href="/guide/my' + VS +
                       'page">secret</a>|| end',
            "code": '`<a href="/guide/my' + VS +
                    'page">docs</a>` end',
            "bare": 'see https://example.com/my' + VS +
                    'page end',
            "barePath": 'example.com/my' + VS +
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
                ("htmlRel", "/guide/my%EF%B8%8Fpage"),
                ("htmlAbs",
                 "https://example.com/my%E1%A0%8Epage"),
                ("vs1", "/guide/my%EF%B8%80page"),
                ("fvs", "/guide/my%E1%A0%8Bpage"),
                ("dep", "/guide/my%E2%81%AApage"),
                ("iaa", "/guide/my%EF%BF%B9page"),
                ("ans", "/guide/my%D8%80page"),
                ("syr", "/guide/my%DC%8Fpage"),
                ("fill", "/guide/my%E3%85%A4page"),
                ("khm", "/guide/my%E1%9E%B4page"),
                ("entity", "/guide/my%EF%B8%8Fpage"),
                ("encoded", "/guide/my%EF%B8%8Fpage"),
                ("mdAngle", "/guide/my%EF%B8%8Fpage"),
                ("angleAbs",
                 "https://example.com/my%EF%B8%8Fpage"),
                ("angleRel", "/guide/my%E1%A0%8Epage"),
                ("refDef", "/guide/my%EF%B8%8Fpage"),
                ("table", "/guide/my%EF%B8%8Fpage")):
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
                    all(c not in (VS, VS1, MVS, FVS, DEP,
                                  IAA, ANS, SYR, FILL, KHM)
                        for c in link.split("|")[0]),
                    (key, link))
        for key in ("htmlRel", "mdAngle", "refDef",
                    "table"):
            self.assertIn("docs", o[key]["speech"], key)
        self.assertIn("example.com/my",
                      o["angleAbs"]["speech"])
        self.assertIn("page", o["angleAbs"]["speech"])
        self.assertTrue(
            any("my%EF%B8%8Fpic.png" in link
                for link in o["img"]["links"]), o["img"])
        self.assertTrue(
            any("my%EF%B8%8Fpic.png" in p
                for p in o["img"]["panel"]), o["img"])
        for key, enc in (
                ("mailto",
                 "mailto:user%EF%B8%8Fname@example.com"),
                ("mailtoAngle",
                 "mailto:user%E1%A0%8Ename@example.com")):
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
            any(p.startswith("/guide/my%EF%B8%8Fpage|")
                for p in o["empty"]["panel"]), o["empty"])
        for key in ("host", "hostAngle", "hostBare",
                    "hostBareMvs", "hostWww", "hostMail",
                    "hostMailAngle", "hostMailHtml",
                    "hostMailCgj", "cred", "protoRel",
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
                "https://example.com/my%EF%B8%8Fpage|")
                for p in o["bare"]["panel"]),
            o["bare"])
        self.assertTrue(
            any(p.startswith(
                "https://example.com/my%EF%B8%8Fpage|")
                for p in o["barePath"]["panel"]),
            o["barePath"])


if __name__ == "__main__":
    unittest.main()
