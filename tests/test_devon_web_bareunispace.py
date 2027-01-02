"""Devon web Unicode spaces in bare destinations.

Before: a Unicode space (NBSP and friends, the
paste-from-Word/web shape) inside a bare markdown
destination -- [docs](/guide/my<NBSP>page), the
commonest link shape there is -- never linked whole:
a relative destination stood literal, an absolute one
truncated at the space and linked/listed the wrong
head address, one in a host minted two wrong links,
one in credentials leaked the password tail as a
mailto, and mailto/tel/sms/geo forms stood literal or
minted the tail. Delimited forms (angle, quoted HTML)
already linked whole (audit202/203), and non-space
invisibles already rode bare destinations whole
(audit204-206); only the whitespace subset broke the
bare scan, because it stops at JS whitespace.

After: the whitespace subset percent-encodes as its
UTF-8 bytes in the href (NBSP %C2%A0, thin space
%E2%80%89, ideographic space %E3%80%80, line
separator %E2%80%A8, BOM %EF%BB%BF) in both UIs,
linking, listing and speaking whole in bare inline,
image, linked-image, reference-definition, table,
heading, quote, list and footnote forms and in an
unquoted HTML href; tel/sms join the number, geo
drops the coordinate gap, mailto encodes the local
part. A Unicode space in the host or in credentials
refuses whole with no tail link or password leak,
protocol-relative/scheme forms still refuse, a
relative image still degrades to plain words, and
code/spoiler-hidden forms stay literal or hidden.
A trailing Unicode space still separates a title or
ends the destination, an ASCII space still separates
the title, and a bare prose URL still ends at the
Unicode space, as at an ASCII one.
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
LSEP = "\u2028"
BOM = "\ufeff"


def _grab(source, start, end):
    match = re.search(re.escape(start) + r".*?" +
                      re.escape(end), source, re.S)
    assert match, start
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class BareUniSpaceTests(unittest.TestCase):
    def test_bare_unicode_space_both_uis(self):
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
            "bareRel": "[docs](/guide/my" + N + "page) end",
            "thin": "[docs](/guide/my" + THIN + "page) end",
            "ideo": "[docs](/guide/my" + IDEO + "page) end",
            "lsep": "[docs](/guide/my" + LSEP + "page) end",
            "bom": "[docs](/guide/my" + BOM + "page) end",
            "double": "[docs](/guide/my" + N + N +
                      "page) end",
            "bareAbs": "[docs](https://example.com/my" + N +
                       "page) end",
            "bareImg": "![pic](https://example.com/my" + N +
                       "pic.png) end",
            "title": '[docs](/guide/my' + N +
                     'page "Title") end',
            "refDef": "[docs][d]\n\n[d]: /guide/my" + N +
                      "page",
            "refTitle": '[docs][d]\n\n[d]: /guide/my' + N +
                        'page "Title"',
            "linked": "[![pic](https://example.com/my" + N +
                      "pic.png)](/guide/my" + N + "page) end",
            "refLinked": "[![pic](https://example.com/my" +
                         N + "pic.png)][d] end\n\n"
                         "[d]: /guide/page",
            "emptyLab": "[](/guide/my" + N + "page) end",
            "htmlUnq": "<a href=/guide/my" + N +
                       "page>docs</a> end",
            "mailto": "[mail](mailto:user" + N +
                      "name@example.com) end",
            "tel": "[call](tel:+1" + N + "5551234567) end",
            "sms": "[text](sms:+1" + N + "5551234567) end",
            "geo": "[map](geo:37.7," + N + "-122.4) end",
            "table": "| a |\n| --- |\n| [docs](/guide/my" +
                     N + "page) |",
            "head": "# [docs](/guide/my" + N + "page)\n\n"
                    "body",
            "quote": "> [docs](/guide/my" + N + "page)",
            "list": "- [docs](/guide/my" + N + "page)",
            "footnote": "text[^a]\n\n[^a]: [docs]"
                        "(/guide/my" + N + "page)",
            "host": "[docs](https://exam" + N +
                    "ple.com/x) end",
            "cred": "[docs](https://user:pa" + N +
                    "ss@example.com/x) end",
            "protoRel": "[docs](//example.com/a" + N +
                        "b) end",
            "js": "[x](javascript:alert(1)" + N + "x) end",
            "escNB": "[docs](/guide/my\\" + N + "page) end",
            "mailHost": "[mail](mailto:user@exam" + N +
                        "ple.com) end",
            "relImg": "![pic](/img/my" + N + "pic.png) end",
            "spoiler": "||[docs](/guide/my" + N +
                       "page)|| end",
            "code": "`[docs](/guide/my" + N + "page)` end",
            "trail": "[docs](/guide/page" + N + ") end",
            "trailTitle": '[docs](/guide/page' + N +
                          ' "Title") end',
            "ascii": "[docs](/guide/my page) end",
            "prose": "see https://example.com/my" + N +
                     "page end",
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
  function walk(blocks, acc) {
    blocks.forEach(function (b) {
      if (b.text) links(f.parseRichInline(b.text), acc);
      (b.rows || []).forEach(function (row) {
        row.forEach(function (cell) {
          links(f.parseRichInline(cell), acc);
        });
      });
      (b.items || []).forEach(function (it) {
        if (it.text)
          links(f.parseRichInline(it.text), acc);
      });
      if (b.children) walk(b.children, acc);
    });
    return acc;
  }
  const o = {};
  Object.keys(input.cases).forEach(function (k) {
    o[k] = {
      links: walk(f.parseRichBlocks(input.cases[k]), []),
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
                ("bareRel", "/guide/my%C2%A0page"),
                ("thin", "/guide/my%E2%80%89page"),
                ("ideo", "/guide/my%E3%80%80page"),
                ("lsep", "/guide/my%E2%80%A8page"),
                ("bom", "/guide/my%EF%BB%BFpage"),
                ("double", "/guide/my%C2%A0%C2%A0page"),
                ("bareAbs",
                 "https://example.com/my%C2%A0page"),
                ("title", "/guide/my%C2%A0page"),
                ("refDef", "/guide/my%C2%A0page"),
                ("refTitle", "/guide/my%C2%A0page"),
                ("emptyLab", "/guide/my%C2%A0page"),
                ("htmlUnq", "/guide/my%C2%A0page"),
                ("table", "/guide/my%C2%A0page"),
                ("head", "/guide/my%C2%A0page"),
                ("quote", "/guide/my%C2%A0page"),
                ("list", "/guide/my%C2%A0page"),
                ("footnote", "/guide/my%C2%A0page"),
                ("escNB", "/guide/my%C2%A0page")):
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
                    all(c not in (N, THIN, IDEO, LSEP, BOM)
                        for c in link.split("|")[0]),
                    (key, link))
        self.assertTrue(
            any("Title" in link
                for link in o["title"]["links"]),
            o["title"])
        self.assertTrue(
            any("my%C2%A0pic.png" in link
                for link in o["bareImg"]["links"]),
            o["bareImg"])
        self.assertTrue(
            any("my%C2%A0pic.png" in p
                for p in o["bareImg"]["panel"]),
            o["bareImg"])
        self.assertTrue(
            any(link.startswith(
                "linked-image:/guide/my%C2%A0page|")
                or "my%C2%A0page" in link
                for link in o["linked"]["links"]),
            o["linked"])
        self.assertTrue(
            any(p.startswith("/guide/my%C2%A0page|")
                for p in o["linked"]["panel"]),
            o["linked"])
        self.assertTrue(
            any(p.startswith("/guide/page|")
                for p in o["refLinked"]["panel"]),
            o["refLinked"])
        for key in ("bareRel", "bareAbs", "title",
                    "refDef", "htmlUnq", "table"):
            self.assertIn("docs", o[key]["speech"], key)
            self.assertNotIn("[docs]", o[key]["speech"],
                             key)
        self.assertIn("my%C2%A0page",
                      o["emptyLab"]["speech"])
        self.assertTrue(
            any("mailto:user%C2%A0name@example.com" in link
                for link in o["mailto"]["links"]),
            o["mailto"])
        self.assertTrue(
            any("mailto:user%C2%A0name@example.com" in p
                for p in o["mailto"]["panel"]),
            o["mailto"])
        for key, href in (
                ("tel", "tel:+15551234567"),
                ("sms", "sms:+15551234567"),
                ("geo", "geo:37.7,-122.4")):
            self.assertTrue(
                any(href in link
                    for link in o[key]["links"]),
                (key, o[key]))
            self.assertTrue(
                any(p.startswith(href + "|")
                    for p in o[key]["panel"]),
                (key, o[key]))
        for key in ("host", "cred", "protoRel", "js",
                    "mailHost", "relImg", "code",
                    "ascii"):
            self.assertEqual(o[key]["links"], [],
                             (key, o[key]))
            self.assertEqual(o[key]["panel"], [],
                             (key, o[key]))
        self.assertNotIn("ss@example.com",
                         o["cred"]["speech"])
        self.assertNotIn("ple.com", o["host"]["speech"]
                         .replace("exam ple.com", ""))
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertIn("Spoiler hidden",
                      o["spoiler"]["speech"])
        for key in ("trail", "trailTitle"):
            self.assertTrue(
                any(link.startswith("link:/guide/page|")
                    for link in o[key]["links"]),
                (key, o[key]))
        self.assertTrue(
            any("Title" in link
                for link in o["trailTitle"]["links"]),
            o["trailTitle"])
        self.assertEqual(
            o["prose"]["links"],
            ["link:https://example.com/my|https://"
             "example.com/my|"], o["prose"])


if __name__ == "__main__":
    unittest.main()
