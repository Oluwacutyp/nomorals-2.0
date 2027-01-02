"""Devon web mailto international local part.

Before: a recipient whose local part carried
non-ASCII letters -- josé@example.com,
müller@example.de, 用户@example.com, the ordinary
SMTPUTF8 forms -- never linked, listed or spoke
in markdown, HTML, reference, table, title,
linked-image, angle, bare-angle, empty-label or
bare form, while the same address inside a cc
header value linked whole (percent-encoded).

After: every address grammar's local-part
segment admits Unicode letters/numbers/marks
(a mark only after a letter/number/segment
character), so the whole address links, lists
and speaks in every form, bare and list forms
included. Emoji and leading-combining-mark
local parts still refuse whole in a
destination, and code/spoiler forms stay
literal/hidden. Residual: an invisible/bidi/
ZWJ character between local segments rides
the pre-existing space-join mechanism encoded,
as it did between ASCII segments; a ZWJ/ZWNJ
joining non-ASCII letters likewise; percent-
encoded local parts ride as authored.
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
class MailIntlTests(unittest.TestCase):
    def test_mail_intl_both_uis(self):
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
  const addr = "josé+tag@example.co.uk";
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
    spoiler: "||[mail](" + dest + ")|| shown",
    code: "`[mail](" + dest + ")` code",
    junkLinkedImg: "[![desk](" + img + ")]" +
      "(mailto:\u{1F600}@example.com) end",
  };
  ["müller@example.de", "用户@example.com",
   "שלום@example.com", "jose\u0301@example.com",
   "o'brien.josé@example.com"].forEach(
    function (a, i) {
      cases["md" + i] = "[mail](mailto:" + a +
        "?subject=Hi) end";
      cases["bare" + i] = a + " end";
      cases["bareList" + i] = a +
        ";d@example.org end";
    });
  ["\u{1F600}@example.com",
   "\u0301a@example.com"].forEach(
    function (a, i) {
      cases["junk" + i] = "[mail](mailto:" + a +
        ") end";
    });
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
        addr = "josé+tag@example.co.uk"
        href = "mailto:" + addr + "?subject=Hi%20there"
        for key in ("md", "html", "ref", "table",
                    "title", "angle"):
            self.assertEqual(o[key]["links"],
                             ["link:" + href + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [href + "|mail"], key)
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
            ["link:mailto:x@example.com?cc=" +
             "jos%C3%A9+tag@example.co.uk|mail"])
        self.assertEqual(
            o["to"]["links"],
            ["link:mailto:?to=" +
             "jos%C3%A9+tag@example.co.uk" +
             "&subject=Hi|mail"])
        variants = ["müller@example.de",
                    "用户@example.com",
                    "שלום@example.com",
                    "josé@example.com",
                    "o'brien.josé@example.com"]
        for i, a in enumerate(variants):
            self.assertEqual(
                o["md" + str(i)]["links"],
                ["link:mailto:" + a +
                 "?subject=Hi|mail"], a)
            self.assertEqual(
                o["md" + str(i)]["panel"],
                ["mailto:" + a + "?subject=Hi|mail"], a)
            self.assertEqual(
                o["bare" + str(i)]["links"],
                ["link:mailto:" + a + "|" + a], a)
            self.assertEqual(
                o["bare" + str(i)]["panel"],
                ["mailto:" + a + "|" + a], a)
            self.assertEqual(
                o["bareList" + str(i)]["links"],
                ["link:mailto:" + a +
                 ",d@example.org|" + a +
                 ";d@example.org"], a)
        for i in range(2):
            self.assertEqual(
                o["junk" + str(i)]["links"], [],
                "junk" + str(i))
            self.assertEqual(
                o["junk" + str(i)]["panel"], [],
                "junk" + str(i))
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
