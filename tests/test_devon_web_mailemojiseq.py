"""Devon web mailto emoji-sequence header values.

Before: a mailto whose subject carried an emoji
sequence needing a joiner or variation selector
(``mailto:a@example.com?subject=👨‍👩‍👧``, a ❤️
share subject, a 1️⃣ keycap) never linked or
listed in markdown, angle, HTML, reference, table
or linked-image form in either UI, because the
ZWJ/VS characters ride the invisible class; the
bare angle panel listed a truncated
``?subject=👨`` mail. Single emoji, skin tones
and flags already worked (audit214).

After: a bounded emoji sequence -- symbol base,
optional variation selector or skin tone, ZWJ
joins to further symbol bases, digit keycap --
links and lists whole in both UIs, percent-encoded
UTF-8 in the href so compose opens with the
author's emoji; empty-label and read-aloud words
decode back. A ZWJ/VS outside an emoji sequence
(between letters, leading, after a letter) still
refuses whole; code and spoiler forms stay
literal or hidden.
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
class MailEmojiSeqTests(unittest.TestCase):
    def test_mail_emoji_seq_both_uis(self):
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
  const fam = "👨‍👩‍👧";
  const cases = {
    subject:
      "[mail](mailto:a@example.com?subject=" + fam + ") end",
    heart:
      "[mail](mailto:a@example.com?subject=❤️) end",
    keycap:
      "[mail](mailto:a@example.com?subject=1️⃣) end",
    rainbow: "[mail](mailto:a@example.com" +
      "?subject=🏳️‍🌈) end",
    coder: "[mail](mailto:a@example.com" +
      "?subject=👩🏽‍💻) end",
    share: "[share](mailto:?subject=Hi%20❤️" +
      "&body=" + fam + ") end",
    angle: "<mailto:a@example.com?subject=" + fam + "> end",
    mdAngle:
      "[mail](<mailto:a@example.com?subject=❤️>) end",
    html: '<a href="mailto:a@example.com' +
      '?subject=❤️">mail</a> end',
    ref: "[mail][id] end\n\n" +
      "[id]: mailto:a@example.com?subject=❤️",
    table: "| a |\n|---|\n" +
      "| [mail](mailto:a@example.com?subject=❤️) |",
    empty: "[](mailto:a@example.com?subject=❤️) end",
    emptyShare: "[](mailto:?subject=❤️) end",
    title: '[mail](mailto:a@example.com?subject=❤️' +
      ' "Desk") end',
    linkedImg: "[![desk](" + img +
      ")](mailto:a@example.com?subject=" + fam + ") end",
    zwjWord: "[mail](mailto:a@example.com" +
      "?subject=Hi‍there) end",
    zwjLead: "[mail](mailto:a@example.com" +
      "?subject=‍🌍) end",
    zwjTrail: "[mail](mailto:a@example.com" +
      "?subject=🌍‍) end",
    vsWord: "[mail](mailto:a@example.com" +
      "?subject=a️) end",
    vsLead: "[mail](mailto:a@example.com" +
      "?subject=️🌍) end",
    bidi: "[mail](mailto:a@example.com" +
      "?subject=❤️\u202ethere) end",
    spoiler:
      "||[mail](mailto:a@example.com?subject=❤️)|| shown",
    code: "`[mail](mailto:a@example.com?subject=❤️)` code",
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
        fam = ("mailto:a@example.com?subject="
               "%F0%9F%91%A8%E2%80%8D"
               "%F0%9F%91%A9%E2%80%8D"
               "%F0%9F%91%A7")
        heart = ("mailto:a@example.com"
                 "?subject=%E2%9D%A4%EF%B8%8F")
        self.assertEqual(o["subject"]["links"],
                         ["link:" + fam + "|mail"])
        self.assertEqual(o["subject"]["panel"],
                         [fam + "|mail"])
        for key in ("heart", "html", "ref",
                    "mdAngle", "title", "table"):
            self.assertEqual(o[key]["links"],
                             ["link:" + heart + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [heart + "|mail"], key)
        keycap = ("mailto:a@example.com"
                  "?subject=1%EF%B8%8F%E2%83%A3")
        self.assertEqual(o["keycap"]["links"],
                         ["link:" + keycap + "|mail"])
        self.assertEqual(o["keycap"]["panel"],
                         [keycap + "|mail"])
        rainbow = ("mailto:a@example.com?subject="
                   "%F0%9F%8F%B3%EF%B8%8F%E2%80%8D"
                   "%F0%9F%8C%88")
        self.assertEqual(o["rainbow"]["links"],
                         ["link:" + rainbow + "|mail"])
        self.assertEqual(o["rainbow"]["panel"],
                         [rainbow + "|mail"])
        coder = ("mailto:a@example.com?subject="
                 "%F0%9F%91%A9%F0%9F%8F%BD%E2%80%8D"
                 "%F0%9F%92%BB")
        self.assertEqual(o["coder"]["links"],
                         ["link:" + coder + "|mail"])
        self.assertEqual(o["coder"]["panel"],
                         [coder + "|mail"])
        share = ("mailto:?subject=Hi%20"
                 "%E2%9D%A4%EF%B8%8F&body="
                 "%F0%9F%91%A8%E2%80%8D"
                 "%F0%9F%91%A9%E2%80%8D"
                 "%F0%9F%91%A7")
        self.assertEqual(o["share"]["links"],
                         ["link:" + share + "|share"])
        self.assertEqual(o["share"]["panel"],
                         [share + "|share"])
        self.assertEqual(
            o["angle"]["links"],
            ["link:" + fam + "|a@example.com"])
        self.assertEqual(
            o["angle"]["panel"],
            [fam + "|a@example.com"])
        self.assertIn("subject 👨‍👩‍👧",
                      o["angle"]["speech"])
        self.assertNotIn("%F0", o["angle"]["speech"])
        self.assertEqual(
            o["empty"]["links"],
            ["link:" + heart + "|a@example.com"])
        self.assertEqual(
            o["empty"]["panel"],
            [heart + "|a@example.com"])
        noaddr = "mailto:?subject=%E2%9D%A4%EF%B8%8F"
        self.assertEqual(o["emptyShare"]["links"],
                         ["link:" + noaddr + "|❤️"])
        self.assertEqual(o["emptyShare"]["panel"],
                         [noaddr + "|❤️"])
        self.assertIn("❤️", o["emptyShare"]["speech"])
        self.assertEqual(
            o["linkedImg"]["links"],
            ["linked-image:" + fam + "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [fam + "|desk"])
        for key in ("zwjWord", "zwjLead", "zwjTrail",
                    "vsWord", "vsLead", "bidi", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
