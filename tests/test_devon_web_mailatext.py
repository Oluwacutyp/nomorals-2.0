"""Devon web mailto atext local-part specials.

Before: a recipient whose local part carried a
valid atext special between word characters --
o'brien@example.com, the ordinary surname form,
likewise a!b, a$b, a*b and a~b -- never linked,
listed or spoke in markdown, HTML, reference,
table, title, linked-image, angle, bare-angle or
empty-label form, and the bare pasted address
autolinked only the tail after the special
(brien@example.com), a different recipient than
the one written, while the same address inside a
cc header value linked whole.

After: a bounded special (! $ ' * ~) between
local-part segments rides every address grammar,
so the whole address links, lists and speaks in
every form and the bare form autolinks whole,
list forms included. A leading, trailing or
doubled special in a destination still refuses
whole, a quoted or emphasised bare address still
mints only the inner address, and code/spoiler
forms stay literal/hidden. Residual: the other
atext specials (# & / = ? ^ ` { | }) still
refuse in a destination -- they collide with
fragment, header, path, query and markdown
syntax -- and a doubled-special bare form may
still mint its tail as other junk bare forms do.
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
class MailAtextTests(unittest.TestCase):
    def test_mail_atext_both_uis(self):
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
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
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
            : (t.children || []).map(function (c) {
                return c.text || ""; }).join("")));
      if (t.children) links(t.children, acc);
    });
    return acc;
  }
  const img = "https://example.com/a.png";
  const addr = "o'brien+tag@example.co.uk";
  const dest = "mailto:" + addr +
    "?subject=Hi%20there";
  const cases = {
    md: "[mail](" + dest + ") end",
    html: '<a href="' + dest + '">mail</a> end',
    ref: "[mail][id] end\n\n[id]: " + dest,
    table: "| a |\n|---|\n| [mail](" + dest +
      ") |",
    title: "[mail](" + dest + ' "Desk") end',
    linkedImg: "[![desk](" + img + ")](" + dest +
      ") end",
    angle: "[mail](<" + dest + ">) end",
    bareAngle: "<" + dest + "> end",
    empty: "[](" + dest + ") end",
    bare: addr + " end",
    bareList: addr + ";d@example.org end",
    list: "[mail](mailto:" + addr +
      ";d@example.org) end",
    cc: "[mail](mailto:x@example.com?cc=" + addr +
      ") end",
    to: "[mail](mailto:?to=" + addr +
      "&subject=Hi) end",
    multi: "[mail](mailto:a'b'c@example.com" +
      "?subject=Hi) end",
    spoiler: "||[mail](" + dest + ")|| shown",
    code: "`[mail](" + dest + ")` code",
    junkLinkedImg: "[![desk](" + img + ")]" +
      "(mailto:a''b@example.com) end",
  };
  "!$'*~".split("").forEach(function (c) {
    const a = "a" + c + "b@example.com";
    cases["md" + c] = "[mail](mailto:" + a +
      "?subject=Hi) end";
    cases["bare" + c] = a + " end";
    cases["bareList" + c] = a +
      ";d@example.org end";
    cases["lead" + c] = "[mail](mailto:" + c +
      "a@example.com) end";
    cases["trail" + c] = "[mail](mailto:a" + c +
      "@example.com) end";
    cases["double" + c] = "[mail](mailto:a" + c +
      c + "b@example.com) end";
  });
  cases.quotedBare = "'b@example.com' end";
  cases.emphBare = "*b@example.com* end";
  cases.tildeBare = "~b@example.com~ end";
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      links: f.parseRichBlocks(cases[k])
        .reduce(function (acc, b) {
          if (b.text)
            links(f.parseRichInline(b.text), acc);
          (b.rows || []).forEach(function (r) {
            r.forEach(function (c) {
              links(f.parseRichInline(c), acc); });
          });
          return acc;
        }, []),
      panel: f.extractEntryLinks(cases[k])
        .map(function (l) {
          return l.href + "|" + l.label; }),
      speech: f.readAloudSpeechText(cases[k]),
    };
  });
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        both = json.loads(proc.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        o = both[0]
        addr = "o'brien+tag@example.co.uk"
        href = "mailto:" + addr + "?subject=Hi%20there"
        for key in ("md", "html", "ref", "table",
                    "title"):
            self.assertEqual(o[key]["links"],
                             ["link:" + href + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [href + "|mail"], key)
        angle_href = href.replace("'", "%27")
        self.assertEqual(o["angle"]["links"],
                         ["link:" + angle_href +
                          "|mail"])
        self.assertEqual(o["angle"]["panel"],
                         [angle_href + "|mail"])
        self.assertEqual(o["linkedImg"]["links"],
                         ["linked-image:" + href +
                          "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [href + "|desk"])
        self.assertEqual(o["bareAngle"]["links"],
                         ["link:" + href + "|" + addr])
        self.assertEqual(o["bareAngle"]["panel"],
                         [href + "|" + addr])
        self.assertIn(addr, o["bareAngle"]["speech"])
        self.assertIn("Hi there",
                      o["bareAngle"]["speech"])
        self.assertEqual(o["empty"]["links"],
                         ["link:" + href + "|" + addr])
        self.assertEqual(o["empty"]["panel"],
                         [href + "|" + addr])
        self.assertIn(addr, o["empty"]["speech"])
        self.assertEqual(
            o["bare"]["links"],
            ["link:mailto:" + addr + "|" + addr])
        self.assertEqual(
            o["bare"]["panel"],
            ["mailto:" + addr + "|" + addr])
        self.assertEqual(
            o["bareList"]["links"],
            ["link:mailto:" + addr +
             ",d@example.org|" + addr +
             ";d@example.org"])
        self.assertEqual(
            o["bareList"]["panel"],
            ["mailto:" + addr + ",d@example.org|" +
             addr + ";d@example.org"])
        self.assertEqual(
            o["list"]["links"],
            ["link:mailto:" + addr +
             ",d@example.org|mail"])
        self.assertEqual(
            o["cc"]["links"],
            ["link:mailto:x@example.com?cc=" + addr +
             "|mail"])
        self.assertEqual(
            o["to"]["links"],
            ["link:mailto:?to=" + addr +
             "&subject=Hi|mail"])
        self.assertEqual(
            o["multi"]["links"],
            ["link:mailto:a'b'c@example.com" +
             "?subject=Hi|mail"])
        for c in "!$'*~":
            a = "a" + c + "b@example.com"
            self.assertEqual(
                o["md" + c]["links"],
                ["link:mailto:" + a +
                 "?subject=Hi|mail"], c)
            self.assertEqual(
                o["md" + c]["panel"],
                ["mailto:" + a + "?subject=Hi|mail"],
                c)
            self.assertEqual(
                o["bare" + c]["links"],
                ["link:mailto:" + a + "|" + a], c)
            self.assertEqual(
                o["bare" + c]["panel"],
                ["mailto:" + a + "|" + a], c)
            self.assertEqual(
                o["bareList" + c]["links"],
                ["link:mailto:" + a +
                 ",d@example.org|" + a +
                 ";d@example.org"], c)
            for key in ("lead", "trail", "double"):
                self.assertEqual(
                    o[key + c]["links"], [], key + c)
                self.assertEqual(
                    o[key + c]["panel"], [], key + c)
        for key in ("quotedBare", "emphBare",
                    "tildeBare"):
            self.assertEqual(
                o[key]["links"],
                ["link:mailto:b@example.com" +
                 "|b@example.com"], key)
            self.assertEqual(
                o[key]["panel"],
                ["mailto:b@example.com" +
                 "|b@example.com"], key)
        self.assertEqual(o["code"]["links"], [])
        self.assertEqual(o["code"]["panel"], [])
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn(
            "mailto:",
            " ".join(o["junkLinkedImg"]["links"]))
        self.assertNotIn(
            "mailto:",
            " ".join(o["junkLinkedImg"]["panel"]))


if __name__ == "__main__":
    unittest.main()
