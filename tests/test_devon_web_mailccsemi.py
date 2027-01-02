"""Devon web mailto cc/bcc/to semicolon lists.

Before: semicolon lists inside cc/bcc/to header
values rode the href as authored, so compose
could treat the pair as one invalid recipient.
Audit218 residual.

After: to/cc/bcc semicolons normalise to commas
in href, panel, empty label and speech; subject
and body semicolons and percent-encoded %3B
stand as authored. Bidi/code/spoiler refuse.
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
class MailCcSemiTests(unittest.TestCase):
    def test_mail_cc_semi_both_uis(self):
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
    cc: "[mail](mailto:a@example.com?cc=b@example.org;c@example.net) end",
    bcc: "[mail](mailto:a@example.com?bcc=b@example.org;c@example.net&subject=Hi) end",
    toHdr: "[mail](mailto:?to=b@example.org;c@example.net) end",
    mixed: "[mail](mailto:a@example.com?cc=b@example.org,c@example.net;d@example.io) end",
    subjSemi: "[mail](mailto:a@example.com?subject=Hi;there&cc=b@example.org;c@example.net) end",
    bodySemi: "[mail](mailto:a@example.com?body=Hi;there&bcc=b@example.org;c@example.net) end",
    encSemi: "[mail](mailto:a@example.com?cc=b@example.org%3Bc@example.net) end",
    angle: "<mailto:a@example.com?cc=b@example.org;c@example.net> end",
    mdAngle: "[mail](<mailto:a@example.com?cc=b@example.org;c@example.net>) end",
    html: '<a href="mailto:a@example.com?cc=b@example.org;c@example.net">mail</a> end',
    ref: "[mail][id] end\n\n[id]: mailto:a@example.com?cc=b@example.org;c@example.net",
    table: "| a |\n|---|\n| [mail](mailto:a@example.com?cc=b@example.org;c@example.net) |",
    emptyTo: "[](mailto:?to=b@example.org;c@example.net) end",
    title: '[mail](mailto:a@example.com?cc=b@example.org;c@example.net "Desk") end',
    linkedImg: "[![desk](" + img + ")](mailto:a@example.com?cc=b@example.org;c@example.net) end",
    upper: "[mail](mailto:a@example.com?CC=b@example.org;c@example.net) end",
    bidi: "[mail](mailto:a@example.com?cc=b@example.org;c@example.net&subject=Hi\u202ethere) end",
    spoiler: "||[mail](mailto:a@example.com?cc=b@example.org;c@example.net)|| shown",
    code: "`[mail](mailto:a@example.com?cc=b@example.org;c@example.net)` code",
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
        cc = ("mailto:a@example.com?cc=b@example.org"
              ",c@example.net")
        for key in ("cc", "html", "ref", "title",
                    "table", "mdAngle"):
            self.assertEqual(o[key]["links"],
                             ["link:" + cc + "|mail"], key)
            self.assertEqual(o[key]["panel"],
                             [cc + "|mail"], key)
        self.assertEqual(
            o["bcc"]["links"],
            ["link:mailto:a@example.com?bcc="
             "b@example.org,c@example.net"
             "&subject=Hi|mail"])
        self.assertEqual(
            o["toHdr"]["links"],
            ["link:mailto:?to=b@example.org"
             ",c@example.net|mail"])
        self.assertEqual(
            o["toHdr"]["panel"],
            ["mailto:?to=b@example.org"
             ",c@example.net|mail"])
        self.assertEqual(
            o["mixed"]["links"],
            ["link:mailto:a@example.com?cc="
             "b@example.org,c@example.net"
             ",d@example.io|mail"])
        # subject/body semicolons are authored words
        self.assertEqual(
            o["subjSemi"]["links"],
            ["link:mailto:a@example.com"
             "?subject=Hi;there&cc=b@example.org"
             ",c@example.net|mail"])
        self.assertEqual(
            o["bodySemi"]["links"],
            ["link:mailto:a@example.com"
             "?body=Hi;there&bcc=b@example.org"
             ",c@example.net|mail"])
        # percent-encoded semicolon stands
        self.assertEqual(
            o["encSemi"]["links"],
            ["link:mailto:a@example.com?cc="
             "b@example.org%3Bc@example.net|mail"])
        self.assertEqual(
            o["angle"]["links"],
            ["link:" + cc + "|a@example.com"])
        self.assertEqual(
            o["angle"]["panel"],
            [cc + "|a@example.com"])
        self.assertEqual(
            o["emptyTo"]["links"],
            ["link:mailto:?to=b@example.org"
             ",c@example.net|b@example.org"
             ",c@example.net"])
        self.assertEqual(
            o["emptyTo"]["panel"],
            ["mailto:?to=b@example.org"
             ",c@example.net|b@example.org"
             ",c@example.net"])
        self.assertIn("b@example.org,c@example.net",
                      o["emptyTo"]["speech"])
        self.assertNotIn(";", o["emptyTo"]["speech"])
        self.assertEqual(
            o["linkedImg"]["links"],
            ["linked-image:" + cc + "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [cc + "|desk"])
        self.assertEqual(
            o["upper"]["links"],
            ["link:mailto:a@example.com?CC="
             "b@example.org,c@example.net|mail"])
        for key in ("bidi", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
