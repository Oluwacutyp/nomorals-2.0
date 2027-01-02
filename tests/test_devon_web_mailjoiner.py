"""Devon web mailto letter-joiner header values.

Before: a mailto subject carrying a raw zero-width
non-joiner between letters -- the ordinary Persian
spelling (subject=می‌خواهم) -- never linked or
listed in markdown, HTML, reference, table, body
or empty-label form, and the bare angle form
refused whole, while the percent-encoded form and
the angle-bracket destination linked whole and an
emoji ZWJ sequence linked. Audit229's named
residual: ZWJ sequences whose component is a
letter/number base refuse.

After: a bounded letter joiner sequence
(non-ASCII letter base, optional marks, ZWJ/ZWNJ
joins to further non-ASCII letter bases -- the
scripts that spell with a joiner) rides every
header grammar in both UIs, percent-encoded in
the href and decoded back in empty label and
speech. ASCII letters and digits never take a
joiner (Hi<ZWJ>there still refuses, as audit215
pinned), and a stray, leading, trailing or
doubled joiner, a joiner before punctuation or
a space, and bidi still refuse whole; code and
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
class MailJoinerTests(unittest.TestCase):
    def test_mail_joiner_both_uis(self):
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
  const fa = "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645";
  const img = "https://example.com/a.png";
  const cases = {
    md: "[mail](mailto:a@example.com?subject=" + fa + ") end",
    mdAngle: "[mail](<mailto:a@example.com?subject=" + fa + ">) end",
    angle: "<mailto:a@example.com?subject=" + fa + "> end",
    html: '<a href="mailto:a@example.com?subject=' + fa + '">mail</a> end',
    ref: "[mail][id] end\n\n[id]: mailto:a@example.com?subject=" + fa,
    table: "| a |\n|---|\n| [mail](mailto:a@example.com?subject=" + fa + ") |",
    title: '[mail](mailto:a@example.com?subject=' + fa + ' "Desk") end',
    linkedImg: "[![desk](" + img + ")](mailto:a@example.com?subject=" + fa + ") end",
    body: "[mail](mailto:a@example.com?body=" + fa + ") end",
    empty: "[](mailto:?subject=" + fa + ") end",
    zwjLetter: "[mail](mailto:a@example.com?subject=a\u200db) end",
    zwnjLetter: "[mail](mailto:a@example.com?subject=a\u200cb) end",
    zwjDigit: "[mail](mailto:a@example.com?subject=1\u200d2) end",
    indic: "[mail](mailto:a@example.com?subject=\u0915\u094d\u200d\u0937) end",
    enc: "[mail](mailto:a@example.com?subject=%D9%85%DB%8C%E2%80%8C%D8%AE%D9%88%D8%A7%D9%87%D9%85) end",
    emoji: "[mail](mailto:a@example.com?subject=\u{1F468}\u200d\u{1F469}\u200d\u{1F467}) end",
    trailZwj: "[mail](mailto:a@example.com?subject=Hi\u200d) end",
    leadZwj: "[mail](mailto:a@example.com?subject=\u200dHi) end",
    trailZwnj: "[mail](mailto:a@example.com?subject=Hi\u200c) end",
    doubleJoiner: "[mail](mailto:a@example.com?subject=a\u200d\u200db) end",
    joinerPunct: "[mail](mailto:a@example.com?subject=a\u200d!) end",
    joinerSpace: "[mail](mailto:a@example.com?subject=a\u200d b) end",
    bidi: "[mail](mailto:a@example.com?subject=" + fa + "\u202e) end",
    spoiler: "||[mail](mailto:a@example.com?subject=" + fa + ")|| shown",
    code: "`[mail](mailto:a@example.com?subject=" + fa + ")` code",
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
        fa = "می‌خواهم"
        href = ("mailto:a@example.com?subject="
                "%D9%85%DB%8C%E2%80%8C%D8%AE"
                "%D9%88%D8%A7%D9%87%D9%85")
        for key in ("md", "mdAngle", "html", "ref",
                    "table", "title", "enc"):
            self.assertEqual(o[key]["links"],
                             ["link:" + href + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [href + "|mail"], key)
        self.assertEqual(o["angle"]["links"],
                         ["link:" + href +
                          "|a@example.com"])
        self.assertEqual(o["angle"]["panel"],
                         [href + "|a@example.com"])
        self.assertEqual(o["linkedImg"]["links"],
                         ["linked-image:" + href +
                          "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [href + "|desk"])
        self.assertEqual(
            o["body"]["links"],
            ["link:mailto:a@example.com?body="
             "%D9%85%DB%8C%E2%80%8C%D8%AE"
             "%D9%88%D8%A7%D9%87%D9%85|mail"])
        self.assertEqual(
            o["empty"]["links"],
            ["link:mailto:?subject="
             "%D9%85%DB%8C%E2%80%8C%D8%AE"
             "%D9%88%D8%A7%D9%87%D9%85|" + fa])
        self.assertIn(fa, o["empty"]["speech"])
        self.assertEqual(len(o["indic"]["links"]), 1)
        self.assertIn("%E2%80%8D",
                      o["indic"]["links"][0])
        self.assertEqual(len(o["emoji"]["links"]), 1)
        for key in ("zwjLetter", "zwnjLetter",
                    "zwjDigit", "trailZwj", "leadZwj",
                    "trailZwnj", "doubleJoiner",
                    "joinerPunct", "joinerSpace",
                    "bidi", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn(fa, o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
