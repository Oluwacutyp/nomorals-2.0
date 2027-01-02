"""Devon web mailto raw-unicode header values.

Before: a mailto whose subject/body carried raw
unicode (``mailto:a@example.com?subject=héllo``,
the share-by-email link a reader pastes with an
accented or emoji subject) never linked or listed
in markdown, angle, HTML, reference, table or
linked-image form in either UI; the bare angle
panel listed a truncated ``?subject=h`` mail.
Only the percent-encoded form worked.

After: safe raw unicode (letters, marks, numbers,
symbols, punctuation -- never bidi, invisible or
format characters) links and lists whole in both
UIs, percent-encoded UTF-8 in the href so compose
opens with the author's words; empty-label and
read-aloud words decode back to the unicode.
Junk, unknown-header and %0A-smuggled forms still
refuse whole; code and spoiler forms stay literal
or hidden.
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
class MailUnicodeTests(unittest.TestCase):
    def test_mail_unicode_both_uis(self):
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
    subject:
      "[mail](mailto:a@example.com?subject=héllo) end",
    share: "[share](mailto:?subject=Hi%20🌍" +
      "&body=café) end",
    angle: "<mailto:a@example.com?subject=héllo> end",
    mdAngle:
      "[mail](<mailto:a@example.com?subject=héllo>) end",
    html: '<a href="mailto:a@example.com' +
      '?subject=héllo">mail</a> end',
    ref: "[mail][id] end\n\n" +
      "[id]: mailto:a@example.com?subject=héllo",
    table: "| a |\n|---|\n" +
      "| [mail](mailto:a@example.com?subject=héllo) |",
    empty: "[](mailto:a@example.com?subject=héllo) end",
    emptyShare: "[](mailto:?subject=héllo) end",
    title: '[mail](mailto:a@example.com?subject=héllo' +
      ' "Desk") end',
    linkedImg: "[![desk](" + img +
      ")](mailto:a@example.com?subject=héllo) end",
    body: "[mail](mailto:a@example.com" +
      "?body=café%0Anext) end",
    cc: "[mail](mailto:a@example.com" +
      "?cc=café@example.org) end",
    encoded:
      "[mail](mailto:a@example.com?subject=h%C3%A9llo) end",
    encodedAngle:
      "<mailto:a@example.com?subject=h%C3%A9llo> end",
    bidi: "[mail](mailto:a@example.com" +
      "?subject=Hi\u202ethere) end",
    invis: "[mail](mailto:a@example.com" +
      "?subject=Hi\u200bthere) end",
    badHeader:
      "[mail](mailto:a@example.com?x-custom=héllo) end",
    injSubject: "[mail](mailto:a@example.com" +
      "?subject=héllo%0ABcc:%20evil@example.org) end",
    spoiler:
      "||[mail](mailto:a@example.com?subject=héllo)|| shown",
    code: "`[mail](mailto:a@example.com?subject=héllo)` code",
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
                "?subject=h%C3%A9llo")
        for key in ("subject", "html", "ref",
                    "mdAngle", "title", "table",
                    "encoded"):
            self.assertEqual(o[key]["links"],
                             ["link:" + subj + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [subj + "|mail"], key)
        share = ("mailto:?subject=Hi%20"
                 "%F0%9F%8C%8D&body=caf%C3%A9")
        self.assertEqual(o["share"]["links"],
                         ["link:" + share + "|share"])
        self.assertEqual(o["share"]["panel"],
                         [share + "|share"])
        for key in ("angle", "encodedAngle"):
            self.assertEqual(
                o[key]["links"],
                ["link:" + subj + "|a@example.com"],
                key)
            self.assertEqual(
                o[key]["panel"],
                [subj + "|a@example.com"], key)
            self.assertIn("subject héllo",
                          o[key]["speech"], key)
            self.assertNotIn("%C3", o[key]["speech"],
                             key)
        self.assertEqual(
            o["empty"]["links"],
            ["link:" + subj + "|a@example.com"])
        self.assertEqual(
            o["empty"]["panel"],
            [subj + "|a@example.com"])
        noaddr = "mailto:?subject=h%C3%A9llo"
        self.assertEqual(o["emptyShare"]["links"],
                         ["link:" + noaddr + "|héllo"])
        self.assertEqual(o["emptyShare"]["panel"],
                         [noaddr + "|héllo"])
        self.assertIn("héllo",
                      o["emptyShare"]["speech"])
        self.assertEqual(
            o["linkedImg"]["links"],
            ["linked-image:" + subj + "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [subj + "|desk"])
        body = ("mailto:a@example.com"
                "?body=caf%C3%A9%0Anext")
        self.assertEqual(o["body"]["links"],
                         ["link:" + body + "|mail"])
        self.assertEqual(o["body"]["panel"],
                         [body + "|mail"])
        cc = ("mailto:a@example.com"
              "?cc=caf%C3%A9@example.org")
        self.assertEqual(o["cc"]["links"],
                         ["link:" + cc + "|mail"])
        self.assertEqual(o["cc"]["panel"],
                         [cc + "|mail"])
        for key in ("bidi", "invis", "badHeader",
                    "injSubject", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
