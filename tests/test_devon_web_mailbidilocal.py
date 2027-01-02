"""Devon web mailto bidi/invisible local part.

Before: a recipient whose local part carried a
raw or percent-encoded bidi/invisible format
character between segments --
a<RLO>b@example.com, a<ZWSP>b@example.com,
a%E2%80%AEb@example.com -- linked, listed and
spoke whole in markdown, HTML, reference,
table, title, linked-image, angle, bare-angle,
empty-label, recipient-list and bare-encoded
form, percent-encoded in the href, while the
same address inside a cc header value refused
and audit227 refused the encoded form in a
header value. The recipient a reader sees is
not the recipient compose opens.

After: the local-part join admits only real
spaces (raw or encoded unicode space) and a
ZWJ/ZWNJ join, and every address grammar
refuses a percent-encoded bidi/invisible
format character in the local part, so the
junk forms stand literal / list nothing /
speak no address. A Persian ZWNJ local part,
a unicode-space local part and an
international local part still link whole.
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
class MailBidiLocalTests(unittest.TestCase):
    def test_mail_bidi_local_both_uis(self):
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
  const bad = ["a\u202Eb@example.com",
    "a\u200Bb@example.com",
    "a\u2060b@example.com",
    "a\uFEFFb@example.com",
    "a\u00ADb@example.com",
    "a\u061Cb@example.com",
    "a\u2066b@example.com",
    "a%E2%80%AEb@example.com",
    "a%E2%80%8Bb@example.com",
    "a%E2%81%A6b@example.com",
    "a%EF%BB%BFb@example.com"];
  const cases = {};
  bad.forEach(function (a, i) {
    const dest = "mailto:" + a + "?subject=Hi";
    cases["md" + i] = "[mail](" + dest + ") end";
    cases["html" + i] = '<a href="' + dest +
      '">mail</a> end';
    cases["ref" + i] = "[mail][id] end\n\n[id]: " +
      dest;
    cases["table" + i] = "| a |\n|---|\n| [mail](" +
      dest + ") |";
    cases["title" + i] = "[mail](" + dest +
      ' "Desk") end';
    cases["linkedImg" + i] = "[![desk](" + img +
      ")](" + dest + ") end";
    cases["angle" + i] = "[mail](<" + dest +
      ">) end";
    cases["bareAngle" + i] = "<" + dest + "> end";
    cases["empty" + i] = "[](" + dest + ") end";
    cases["list" + i] = "[mail](mailto:" + a +
      ";d@example.org) end";
    cases["cc" + i] =
      "[mail](mailto:x@example.com?cc=" + a +
      ") end";
    cases["bare" + i] = a + " end";
  });
  const persian =
    "\u0645\u06CC\u200C\u062E\u0648\u0627\u0647\u0645" +
    "@example.com";
  cases.goodPersian = "[mail](mailto:" + persian +
    "?subject=Hi) end";
  cases.goodSpace = "[mail](mailto:a\u00A0b" +
    "@example.com?subject=Hi) end";
  cases.goodIntl = "[mail](mailto:jos\u00E9" +
    "@example.com?subject=Hi) end";
  cases.goodEncSpace =
    "[mail](mailto:a%C2%A0b@example.com) end";
  cases.code = "`[mail](mailto:" + bad[0] +
    ")` code";
  cases.spoiler = "||[mail](mailto:" + bad[0] +
    ")|| shown";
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
        for i in range(11):
            for form in ("md", "html", "ref", "table",
                         "title", "angle", "bareAngle",
                         "empty", "list", "cc", "bare"):
                key = form + str(i)
                self.assertNotIn(
                    "mailto:",
                    " ".join(o[key]["links"]), key)
                self.assertNotIn(
                    "mailto:",
                    " ".join(o[key]["panel"]), key)
            self.assertNotIn(
                "@example.com",
                o["empty" + str(i)]["speech"],
                "empty speech " + str(i))
            self.assertNotIn(
                "@example.com",
                o["bareAngle" + str(i)]["speech"],
                "bareAngle speech " + str(i))
            # junk linked-image degrades to image alone
            self.assertNotIn(
                "mailto:",
                " ".join(
                    o["linkedImg" + str(i)]["links"]))
            self.assertNotIn(
                "mailto:",
                " ".join(
                    o["linkedImg" + str(i)]["panel"]))
        persian = ("می‌خواهم@example.com")
        self.assertEqual(
            o["goodPersian"]["links"],
            ["link:mailto:می%E2%80%8Cخواهم"
             "@example.com?subject=Hi|mail"])
        self.assertEqual(
            o["goodPersian"]["panel"],
            ["mailto:می%E2%80%8Cخواهم"
             "@example.com?subject=Hi|mail"])
        self.assertEqual(
            o["goodSpace"]["links"],
            ["link:mailto:a%C2%A0b@example.com"
             "?subject=Hi|mail"])
        self.assertEqual(
            o["goodIntl"]["links"],
            ["link:mailto:josé@example.com"
             "?subject=Hi|mail"])
        self.assertEqual(
            o["goodEncSpace"]["links"],
            ["link:mailto:a%C2%A0b@example.com|mail"])
        self.assertEqual(o["code"]["links"], [])
        self.assertEqual(o["code"]["panel"], [])
        self.assertEqual(o["spoiler"]["panel"], [])
