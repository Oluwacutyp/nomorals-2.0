"""Devon web Unicode spaces inside destinations.

Before: a Unicode space (NBSP and friends, the paste-
from-Word/web shape) inside a delimited destination
never linked or listed whole in any form -- quoted
HTML href, markdown angle, angle autolink, relative
angle, reference definition, image, mailto, tel and
geo forms rendered literal, truncated to the head
address, or vanished from read-aloud, though the
ASCII space in the same delimited forms linked whole
(audit198/201) and other Unicode letters ride IDN
hosts and paths.

After: Unicode space separators percent-encode as
their UTF-8 bytes in the href (NBSP %C2%A0, thin
space %E2%80%89, ideographic space %E3%80%80) in
both UIs; tel joins the number, geo drops the
coordinate gap, mailto encodes the local part.
A Unicode space in the host or in credentials still
refuses whole, protocol-relative/scheme/drive/data
forms still refuse, a relative image still degrades
to plain words, and code/spoiler-hidden forms stay
literal or hidden with no leak. Bare prose URLs
still end at the Unicode space, as at an ASCII one.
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
N = "\u00a0"
THIN = "\u2009"
IDEO = "\u3000"


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class UniSpaceTests(unittest.TestCase):
    def test_unicode_space_both_uis(self):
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
            "htmlRel": '<a href="/guide/my' + N +
                       'page">docs</a> end',
            "htmlAbs": '<a href="https://example.com/my' +
                       N + 'page">docs</a> end',
            "thin": '<a href="/guide/my' + THIN +
                    'page">docs</a> end',
            "ideo": '<a href="/guide/my' + IDEO +
                    'page">docs</a> end',
            "entity": '<a href="/guide/my&#160;page">'
                      'docs</a> end',
            "mdAngle": '[docs](</guide/my' + N +
                       'page>) end',
            "mdAngleAbs": '[docs](<https://example.com/my' +
                          N + 'page>) end',
            "angleAbs": '<https://example.com/my' + N +
                        'page> end',
            "angleRel": '</guide/my' + N + 'page> end',
            "refDef": '[docs][d]\n\n[d]: </guide/my' + N +
                      'page>',
            "img": '![pic](<https://example.com/my' + N +
                   'pic.png>) end',
            "htmlImg": '<img src="https://example.com/my' +
                       N + 'pic.png" alt="pic"> end',
            "mailto": '[mail](<mailto:user' + N +
                      'name@example.com>) end',
            "mailtoAngle": '<mailto:user' + N +
                           'name@example.com> end',
            "mailtoHtml": '<a href="mailto:user' + N +
                          'name@example.com">mail</a> end',
            "tel": '[call](<tel:+1' + N + '555' + N +
                   '123' + N + '4567>) end',
            "telAngle": '<tel:+1' + N + '5551234567> end',
            "geo": '[map](<geo:37.7,' + N +
                   '-122.4>) end',
            "geoAngle": '<geo:37.7,' + N + '-122.4> end',
            "empty": '<a href="/guide/my' + N +
                     'page"></a> end',
            "table": "| a |\n| --- |\n"
                     '| <a href="/guide/my' + N +
                     'page">docs</a> |',
            "host": '<a href="https://exa' + N +
                    'mple.com/x">docs</a> end',
            "cred": '<a href="https://user:pass' + N +
                    'word@example.com/x">docs</a> end',
            "protoRel": '<a href="//example.com/a' + N +
                        'b">docs</a> end',
            "js": '<a href="javascript:alert(1)' + N +
                  'x">docs</a> end',
            "relImg": '<img src="/img/my' + N +
                      'pic.png" alt="pic"> end',
            "spoiler": '||<a href="/guide/my' + N +
                       'page">secret</a>|| end',
            "code": '`<a href="/guide/my' + N +
                    'page">docs</a>` end',
            "bare": 'see https://example.com/my' + N +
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
                ("htmlRel", "/guide/my%C2%A0page"),
                ("htmlAbs",
                 "https://example.com/my%C2%A0page"),
                ("thin", "/guide/my%E2%80%89page"),
                ("ideo", "/guide/my%E3%80%80page"),
                ("entity", "/guide/my%C2%A0page"),
                ("mdAngle", "/guide/my%C2%A0page"),
                ("mdAngleAbs",
                 "https://example.com/my%C2%A0page"),
                ("angleAbs",
                 "https://example.com/my%C2%A0page"),
                ("angleRel", "/guide/my%C2%A0page"),
                ("refDef", "/guide/my%C2%A0page"),
                ("table", "/guide/my%C2%A0page")):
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
        for key in ("img", "htmlImg"):
            self.assertTrue(
                any("my%C2%A0pic.png" in link
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any("my%C2%A0pic.png" in p
                    for p in o[key]["panel"]),
                (key, o[key]))
        for key in ("mailto", "mailtoAngle",
                    "mailtoHtml"):
            self.assertTrue(
                any("mailto:user%C2%A0name@example.com"
                    in link for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any("mailto:user%C2%A0name@example.com"
                    in p for p in o[key]["panel"]),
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
            any(p.startswith("/guide/my%C2%A0page|")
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
        # Bare prose still ends at the Unicode space.
        self.assertEqual(o["bare"]["panel"], [
            "https://example.com/my|"
            "https://example.com/my"])


if __name__ == "__main__":
    unittest.main()
