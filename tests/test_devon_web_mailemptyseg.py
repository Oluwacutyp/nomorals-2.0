"""Devon web mailto empty header segments.

Before: a mailto whose header query carried an
empty segment -- the trailing ``&`` every template
generator leaves (``?subject=Hi&``), a doubled
``&&`` between headers, or a leading ``?&`` -- never
linked or listed in markdown, angle, HTML,
reference, table or linked-image form in either UI;
the bare-angle panel listed a truncated mail without
the trailing segment. Audit216's named residual.

After: up to three empty segments ride each
separator (leading, between, trailing) in both UIs
and are normalised out of the href, so compose
opens with exactly the authored headers; empty-label
and read-aloud words name the recipient/subject as
before. A query of only empty segments (``?&``),
an unknown header after an empty segment, a plain
``#`` fragment, bidi forms and more than three
empty segments at one separator still refuse whole;
code and spoiler forms stay literal or hidden.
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
class MailEmptySegTests(unittest.TestCase):
    def test_mail_empty_segment_both_uis(self):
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
    trail:
      "[mail](mailto:a@example.com?subject=Hi&) end",
    trailBody: "[mail](mailto:a@example.com" +
      "?subject=Hi&body=Yo&) end",
    trail3:
      "[mail](mailto:a@example.com?subject=Hi&&&) end",
    double: "[mail](mailto:a@example.com" +
      "?subject=Hi&&body=Yo) end",
    lead:
      "[mail](mailto:a@example.com?&subject=Hi) end",
    leadTrail: "[mail](mailto:a@example.com" +
      "?&subject=Hi&&body=Yo&) end",
    share: "[share](mailto:?subject=Hi&) end",
    multi: "[mail](mailto:a@example.com," +
      "b@example.org?subject=Hi&) end",
    angle: "<mailto:a@example.com?subject=Hi&> end",
    angleLead: "<mailto:a@example.com?&subject=Hi> end",
    angleShare: "<mailto:?subject=Hi&> end",
    mdAngle:
      "[mail](<mailto:a@example.com?subject=Hi&>) end",
    html: '<a href="mailto:a@example.com' +
      '?subject=Hi&">mail</a> end',
    ref: "[mail][id] end\n\n" +
      "[id]: mailto:a@example.com?subject=Hi&",
    table: "| a |\n|---|\n" +
      "| [mail](mailto:a@example.com?subject=Hi&) |",
    empty: "[](mailto:a@example.com?subject=Hi&) end",
    emptyShare: "[](mailto:?subject=Hi&) end",
    emptyLead: "[](mailto:?&subject=Hi) end",
    title: '[mail](mailto:a@example.com?subject=Hi&' +
      ' "Desk") end',
    linkedImg: "[![desk](" + img +
      ")](mailto:a@example.com?subject=Hi&) end",
    onlyAmp: "[mail](mailto:a@example.com?&) end",
    onlyAmpShare: "[share](mailto:?&) end",
    unknownAfter: "[mail](mailto:a@example.com" +
      "?subject=Hi&&x=1) end",
    unknownLead: "[mail](mailto:a@example.com" +
      "?&x=1) end",
    frag: "[mail](mailto:a@example.com" +
      "?subject=Hi&#x) end",
    trail4:
      "[mail](mailto:a@example.com?subject=Hi&&&&) end",
    lead4:
      "[mail](mailto:a@example.com?&&&&subject=Hi) end",
    bidi: "[mail](mailto:a@example.com" +
      "?subject=Hi\u202ethere&) end",
    spoiler:
      "||[mail](mailto:a@example.com?subject=Hi&)|| shown",
    code: "`[mail](mailto:a@example.com?subject=Hi&)` code",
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
        hi = "mailto:a@example.com?subject=Hi"
        both_hdr = hi + "&body=Yo"
        for key in ("trail", "trail3", "lead",
                    "html", "ref", "title", "table",
                    "mdAngle"):
            self.assertEqual(o[key]["links"],
                             ["link:" + hi + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [hi + "|mail"], key)
        for key in ("trailBody", "double", "leadTrail"):
            self.assertEqual(o[key]["links"],
                             ["link:" + both_hdr + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [both_hdr + "|mail"], key)
        share = "mailto:?subject=Hi"
        self.assertEqual(o["share"]["links"],
                         ["link:" + share + "|share"])
        self.assertEqual(o["share"]["panel"],
                         [share + "|share"])
        multi = ("mailto:a@example.com,b@example.org"
                 "?subject=Hi")
        self.assertEqual(o["multi"]["links"],
                         ["link:" + multi + "|mail"])
        self.assertEqual(o["multi"]["panel"],
                         [multi + "|mail"])
        for key in ("angle", "angleLead"):
            self.assertEqual(
                o[key]["links"],
                ["link:" + hi + "|a@example.com"], key)
            self.assertEqual(
                o[key]["panel"],
                [hi + "|a@example.com"], key)
            self.assertIn("subject Hi",
                          o[key]["speech"], key)
        self.assertEqual(o["angleShare"]["links"],
                         ["link:" + share + "|Hi"])
        self.assertEqual(o["angleShare"]["panel"],
                         [share + "|Hi"])
        self.assertEqual(
            o["empty"]["links"],
            ["link:" + hi + "|a@example.com"])
        self.assertEqual(
            o["empty"]["panel"],
            [hi + "|a@example.com"])
        for key in ("emptyShare", "emptyLead"):
            self.assertEqual(o[key]["links"],
                             ["link:" + share + "|Hi"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [share + "|Hi"], key)
            self.assertIn("Hi", o[key]["speech"], key)
        self.assertEqual(
            o["linkedImg"]["links"],
            ["linked-image:" + hi + "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [hi + "|desk"])
        for key in ("onlyAmp", "onlyAmpShare",
                    "unknownAfter", "unknownLead",
                    "frag", "trail4", "lead4",
                    "bidi", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
