"""Devon web mailto bare-destination subject spaces.

Before: ``[mail](mailto:a@example.com?subject=Hi
there)`` (the mail-client paste form without angle
brackets or percent-encoding) never linked whole;
the destination ended at the space and the form
stood literal, and with a recipient space list
ahead of the subject only the second address
minted as a bare autolink. Audit222's named
residual. The angle form already linked whole.
The same held for body, no-address, title,
empty-label, linked-image, table, bare
reference-definition and quoted HTML forms.

After: bare destinations (and quoted HTML hrefs)
carrying raw spaces/tabs inside a bounded header
value link/list/speak whole in both UIs, spaces
percent-encoded in the href, still capped by the
existing header grammar. Four spaces, an unknown
header, a junk word after the address, a second
address with no separator and bidi forms refuse
whole with no tail mint; code and spoiler forms
stay literal/hidden.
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
class MailBareSubjTests(unittest.TestCase):
    def test_mail_baresubj_both_uis(self):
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
  const cases = {
    subj: "[mail](mailto:a@example.com?subject=Hi there) end",
    tab: "[mail](mailto:a@example.com?subject=Hi\tthere) end",
    twoSpaces: "[mail](mailto:a@example.com?subject=Hi  there) end",
    body: "[mail](mailto:a@example.com?body=Hello world again) end",
    both: "[mail](mailto:a@example.com?subject=Hi there&body=Bye now) end",
    list: "[mail](mailto:a@example.com; b@example.org?subject=Hi there) end",
    apos: "[mail](mailto:a@example.com?subject=it's fine) end",
    title: '[mail](mailto:a@example.com?subject=Hi there "Desk") end',
    noAddr: "[mail](mailto:?subject=Hi there) end",
    empty: "[](mailto:?subject=Hi there) end",
    linkedImg: "[![desk](" + img + ")](mailto:a@example.com?subject=Hi there) end",
    table: "| a |\n|---|\n| [mail](mailto:a@example.com?subject=Hi there) |",
    ref: "[mail][id] end\n\n[id]: mailto:a@example.com?subject=Hi there",
    refTitle: '[mail][id] end\n\n[id]: mailto:a@example.com?subject=Hi there "Desk"',
    html: '<a href="mailto:a@example.com?subject=Hi there">mail</a> end',
    fourSpaces: "[mail](mailto:a@example.com?subject=Hi    there) end",
    unknown: "[mail](mailto:a@example.com?banana=Hi there) end",
    junkWord: "[mail](mailto:a@example.com banana) end",
    twoAddr: "[mail](mailto:a@example.com b@example.org) end",
    bidi: "[mail](mailto:a@example.com?subject=Hi \u202ethere) end",
    spoiler: "||[mail](mailto:a@example.com?subject=Hi there)|| shown",
    code: "`[mail](mailto:a@example.com?subject=Hi there)` code",
  };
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
        subj = ("mailto:a@example.com"
                "?subject=Hi%20there")
        for key in ("subj", "title", "table", "ref",
                    "refTitle", "html"):
            self.assertEqual(o[key]["links"],
                             ["link:" + subj + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [subj + "|mail"], key)
        self.assertEqual(
            o["tab"]["links"],
            ["link:mailto:a@example.com"
             "?subject=Hi%09there|mail"])
        self.assertEqual(
            o["twoSpaces"]["links"],
            ["link:mailto:a@example.com"
             "?subject=Hi%20%20there|mail"])
        self.assertEqual(
            o["body"]["links"],
            ["link:mailto:a@example.com"
             "?body=Hello%20world%20again|mail"])
        self.assertEqual(
            o["body"]["panel"],
            ["mailto:a@example.com"
             "?body=Hello%20world%20again|mail"])
        self.assertEqual(
            o["both"]["links"],
            ["link:" + subj + "&body=Bye%20now|mail"])
        pair = ("mailto:a@example.com,b@example.org"
                "?subject=Hi%20there")
        self.assertEqual(o["list"]["links"],
                         ["link:" + pair + "|mail"])
        self.assertEqual(o["list"]["panel"],
                         [pair + "|mail"])
        self.assertEqual(
            o["apos"]["links"],
            ["link:mailto:a@example.com"
             "?subject=it's%20fine|mail"])
        noaddr = "mailto:?subject=Hi%20there"
        self.assertEqual(o["noAddr"]["links"],
                         ["link:" + noaddr + "|mail"])
        self.assertEqual(o["noAddr"]["panel"],
                         [noaddr + "|mail"])
        self.assertEqual(o["empty"]["links"],
                         ["link:" + noaddr + "|Hi there"])
        self.assertEqual(o["empty"]["panel"],
                         [noaddr + "|Hi there"])
        self.assertIn("Hi there", o["empty"]["speech"])
        self.assertEqual(
            o["linkedImg"]["links"],
            ["linked-image:" + subj + "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [subj + "|desk"])
        for key in ("fourSpaces", "unknown",
                    "junkWord", "twoAddr",
                    "bidi", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
