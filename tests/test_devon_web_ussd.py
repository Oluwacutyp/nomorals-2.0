"""Devon web USSD tel destinations.

Before: a USSD/MMI code never linked or listed in
any form -- ``[dial](tel:*#06#)``, ``<tel:*123#>``,
the HTML and reference forms rendered as literal
words, the reference definition itself showed raw,
and an angle code vanished from read-aloud
entirely, though ordinary tel numbers did all of
it. A raw ``#`` in an href is a fragment, so the
dialer would only ever see the head of the code.

After: USSD codes link, list and speak in both
UIs like tel numbers, the href percent-encodes
every ``#`` (``tel:*%2306%23``) while the words
the reader sees and hears keep the code whole
(``*#06#``), and an already-encoded form
normalises to the same href. sms codes, codes
with letters, a missing closing ``#`` and a bare
``*#`` still refuse; code, spoiler-hidden and
escaped forms stay literal or hidden.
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
class UssdDestTests(unittest.TestCase):
    def test_ussd_both_uis(self):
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
  const cases = {
    md: "[dial](tel:*#06#) end",
    mdMid: "[balance](tel:*123*1#) end",
    angle: "<tel:*123#> end",
    angleEnc: "<tel:*%2306%23> end",
    html: '<a href="tel:*#06#">dial</a> end',
    htmlEnc: '<a href="tel:*%2306%23">dial</a> end',
    ref: "[dial][id]\n\n[id]: tel:*123#",
    empty: "[](tel:*123#) end",
    emptyEnc: "[](tel:*%23123%23) end",
    htmlEmpty: '<a href="tel:*123#"></a> end',
    upper: "[dial](TEL:*123#) end",
    hashStart: "[off](tel:##002#) end",
    table: "| a |\n|---|\n| [dial](tel:*123#) |",
    linked: "[![alt](https://example.com/i.png)]" +
      "(tel:*123#) end",
    sms: "[text](sms:*123#) end",
    bareHash: "[x](tel:*#) end",
    letters: "[x](tel:*abc#) end",
    noClose: "[x](tel:*123) end",
    spoiler: "||[dial](tel:*123#)|| shown",
    code: "`[dial](tel:*123#)` code",
    escaped: "\\<tel:*123#> end",
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      links: f.parseRichBlocks(cases[k])
        .reduce(function (acc, b) {
          const texts = [];
          if (b.text) texts.push(b.text);
          (b.header || []).forEach(function (c) {
            texts.push(c); });
          (b.rows || []).forEach(function (row) {
            row.forEach(function (c) {
              texts.push(c); }); });
          texts.forEach(function (cell) {
            links(f.parseRichInline(cell), acc); });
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
        for key in ("md", "html", "htmlEnc"):
            self.assertEqual(o[key]["links"], [
                "link:tel:*%2306%23|dial"], key)
            self.assertEqual(o[key]["panel"], [
                "tel:*%2306%23|dial"], key)
            self.assertIn("dial", o[key]["speech"], key)
        self.assertEqual(o["mdMid"]["links"], [
            "link:tel:*123*1%23|balance"])
        self.assertEqual(o["mdMid"]["panel"], [
            "tel:*123*1%23|balance"])
        self.assertEqual(o["angle"]["links"], [
            "link:tel:*123%23|*123#"])
        self.assertEqual(o["angle"]["panel"], [
            "tel:*123%23|*123#"])
        self.assertIn("*123#", o["angle"]["speech"])
        self.assertEqual(o["angleEnc"]["links"], [
            "link:tel:*%2306%23|*#06#"])
        self.assertEqual(o["angleEnc"]["panel"], [
            "tel:*%2306%23|*#06#"])
        self.assertIn("*#06#", o["angleEnc"]["speech"])
        self.assertEqual(o["ref"]["links"], [
            "link:tel:*123%23|dial"])
        self.assertEqual(o["ref"]["panel"], [
            "tel:*123%23|dial"])
        self.assertNotIn("[id]:", o["ref"]["speech"])
        for key in ("empty", "htmlEmpty"):
            self.assertEqual(o[key]["links"], [
                "link:tel:*123%23|*123#"], key)
            self.assertEqual(o[key]["panel"], [
                "tel:*123%23|*123#"], key)
            self.assertIn("*123#", o[key]["speech"], key)
        self.assertEqual(o["emptyEnc"]["links"], [
            "link:tel:*%23123%23|*#123#"])
        self.assertIn("*#123#", o["emptyEnc"]["speech"])
        self.assertEqual(o["upper"]["links"], [
            "link:tel:*123%23|dial"])
        self.assertEqual(o["hashStart"]["links"], [
            "link:tel:%23%23002%23|off"])
        self.assertEqual(o["hashStart"]["panel"], [
            "tel:%23%23002%23|off"])
        self.assertEqual(o["table"]["links"], [
            "link:tel:*123%23|dial"])
        self.assertEqual(o["table"]["panel"], [
            "tel:*123%23|dial"])
        self.assertEqual(o["linked"]["links"], [
            "linked-image:tel:*123%23|alt"])
        self.assertEqual(o["linked"]["panel"], [
            "tel:*123%23|alt"])
        for key in ("sms", "bareHash", "letters",
                    "noClose", "code", "escaped"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("*123#", o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
