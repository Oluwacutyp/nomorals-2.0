"""Devon web mailto space-only cc pair, dotless first.

Before: a space-only pair inside a cc/bcc/to
header value whose first address had no dot in
its domain (``?cc=b@localhost c@example.net``,
the intranet/localhost form) linked whole but
rode the href with the space percent-encoded,
so compose could treat the pair as one invalid
recipient, and an empty label spoke the space
form -- while the same pair comma- or
semicolon-separated, a single dotless cc, and a
space pair whose second address was dotless all
normalised or stood correctly. Audit228's named
residual.

After: a bounded space/tab run (raw or
percent-encoded) between two addresses inside
to/cc/bcc normalises to a comma in href, panel,
empty label and speech whether or not the first
domain carries a dot, in both UIs. Subject and
body spaces, a percent-encoded %3B, and cc words
that are not an address pair stand as authored;
four spaces and bidi refuse whole; code and
spoiler forms stay literal/hidden.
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
class MailCcDotlessTests(unittest.TestCase):
    def test_mail_cc_dotless_both_uis(self):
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
    cc: "[mail](mailto:a@example.com?cc=b@localhost c@example.net) end",
    mdAngle: "[mail](<mailto:a@example.com?cc=b@localhost c@example.net>) end",
    angle: "<mailto:a@example.com?cc=b@localhost c@example.net> end",
    html: '<a href="mailto:a@example.com?cc=b@localhost c@example.net">mail</a> end',
    ref: "[mail][id] end\n\n[id]: mailto:a@example.com?cc=b@localhost c@example.net",
    table: "| a |\n|---|\n| [mail](mailto:a@example.com?cc=b@localhost c@example.net) |",
    title: '[mail](mailto:a@example.com?cc=b@localhost c@example.net "Desk") end',
    linkedImg: "[![desk](" + img + ")](mailto:a@example.com?cc=b@localhost c@example.net) end",
    bcc: "[mail](mailto:a@example.com?bcc=b@localhost c@example.net&subject=Hi there) end",
    toHdr: "[mail](mailto:?to=b@localhost c@example.net) end",
    emptyTo: "[](mailto:?to=b@localhost c@example.net) end",
    bothDotless: "[mail](mailto:a@example.com?cc=b@localhost c@intranet) end",
    triple: "[mail](mailto:a@example.com?cc=b@localhost c@example.net d@intranet) end",
    mixed: "[mail](mailto:a@example.com?cc=b@localhost c@example.net;d@example.io, e@intranet f@example.dev) end",
    tab: "[mail](<mailto:a@example.com?cc=b@localhost\tc@example.net>) end",
    twoSpaces: "[mail](<mailto:a@example.com?cc=b@localhost  c@example.net>) end",
    encSpace: "[mail](mailto:a@example.com?cc=b@localhost%20c@example.net) end",
    encTab: "[mail](mailto:a@example.com?cc=b@localhost%09c@example.net) end",
    secondDotless: "[mail](mailto:a@example.com?cc=b@example.org c@localhost) end",
    singleDotless: "[mail](mailto:a@example.com?cc=b@localhost) end",
    commaDotless: "[mail](mailto:a@example.com?cc=b@localhost,c@example.net) end",
    subjPair: "[mail](mailto:a@example.com?subject=b@localhost c@example.net) end",
    bodyPair: "[mail](mailto:a@example.com?body=b@localhost c@example.net) end",
    ccWords: "[mail](mailto:a@example.com?cc=John Smith) end",
    ccAddrWord: "[mail](mailto:a@example.com?cc=b@localhost Carol) end",
    encSemi: "[mail](mailto:a@example.com?cc=b@localhost%3Bc@example.net) end",
    fourSpaces: "[mail](mailto:a@example.com?cc=b@localhost    c@example.net) end",
    bidi: "[mail](mailto:a@example.com?cc=b@localhost c@example.net&subject=Hi\u202ethere) end",
    spoiler: "||[mail](mailto:a@example.com?cc=b@localhost c@example.net)|| shown",
    code: "`[mail](mailto:a@example.com?cc=b@localhost c@example.net)` code",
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
        cc = ("mailto:a@example.com"
              "?cc=b@localhost,c@example.net")
        for key in ("cc", "mdAngle", "html", "ref",
                    "table", "title", "tab",
                    "twoSpaces", "encSpace",
                    "encTab"):
            self.assertEqual(o[key]["links"],
                             ["link:" + cc + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [cc + "|mail"], key)
        self.assertEqual(o["angle"]["links"],
                         ["link:" + cc +
                          "|a@example.com"])
        self.assertEqual(o["angle"]["panel"],
                         [cc + "|a@example.com"])
        self.assertEqual(o["linkedImg"]["links"],
                         ["linked-image:" + cc +
                          "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [cc + "|desk"])
        self.assertEqual(
            o["bcc"]["links"],
            ["link:mailto:a@example.com"
             "?bcc=b@localhost,c@example.net"
             "&subject=Hi%20there|mail"])
        to = "mailto:?to=b@localhost,c@example.net"
        self.assertEqual(o["toHdr"]["links"],
                         ["link:" + to + "|mail"])
        self.assertEqual(o["toHdr"]["panel"],
                         [to + "|mail"])
        self.assertEqual(
            o["emptyTo"]["links"],
            ["link:" + to +
             "|b@localhost,c@example.net"])
        self.assertEqual(
            o["emptyTo"]["panel"],
            [to + "|b@localhost,c@example.net"])
        self.assertIn("b@localhost,c@example.net",
                      o["emptyTo"]["speech"])
        self.assertEqual(
            o["bothDotless"]["links"],
            ["link:mailto:a@example.com?cc="
             "b@localhost,c@intranet|mail"])
        self.assertEqual(
            o["triple"]["links"],
            ["link:mailto:a@example.com?cc="
             "b@localhost,c@example.net,"
             "d@intranet|mail"])
        self.assertEqual(
            o["mixed"]["links"],
            ["link:mailto:a@example.com?cc="
             "b@localhost,c@example.net,"
             "d@example.io,e@intranet,"
             "f@example.dev|mail"])
        self.assertEqual(
            o["secondDotless"]["links"],
            ["link:mailto:a@example.com?cc="
             "b@example.org,c@localhost|mail"])
        self.assertEqual(
            o["singleDotless"]["links"],
            ["link:mailto:a@example.com"
             "?cc=b@localhost|mail"])
        self.assertEqual(
            o["commaDotless"]["links"],
            ["link:" + cc + "|mail"])
        self.assertEqual(
            o["subjPair"]["links"],
            ["link:mailto:a@example.com?subject="
             "b@localhost%20c@example.net|mail"])
        self.assertEqual(
            o["bodyPair"]["links"],
            ["link:mailto:a@example.com?body="
             "b@localhost%20c@example.net|mail"])
        self.assertEqual(
            o["ccWords"]["links"],
            ["link:mailto:a@example.com"
             "?cc=John%20Smith|mail"])
        self.assertEqual(
            o["ccAddrWord"]["links"],
            ["link:mailto:a@example.com"
             "?cc=b@localhost%20Carol|mail"])
        self.assertEqual(
            o["encSemi"]["links"],
            ["link:mailto:a@example.com?cc="
             "b@localhost%3Bc@example.net|mail"])
        for key in ("fourSpaces", "bidi", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("b@localhost",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
