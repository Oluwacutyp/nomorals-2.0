"""Devon web mailto repeated-header destination.

Before: a mailto carrying the same header twice
(mailto:a@example.com?subject=One&subject=Two,
the form a template generator emits when it
merges two prefills) linked, listed and spoke
whole in markdown, HTML, reference, table,
title, linked-image, angle, bare-angle and
empty-label form, href carrying both values,
while the no-address empty label and read-aloud
showed and spoke only the first subject (and
the first to recipient). Which value compose
opens with is mail-client dependent -- first,
last, or a merge -- so the subject, cc, bcc, to
or body a reader is shown is not necessarily
the one the mail carries. Audit237 carried
repeated headers as authored as a named
residual.

After: every header grammar refuses a repeated
header name (subject, cc, bcc, to or body, any
case, empty segments and distinct headers
between the pair included) whole, so the junk
forms stand literal / list nothing / speak no
address or subject. A junk reference
definition still leaves its cc/to addresses
to mint as bare mails, the pre-existing
junk-definition tail class (unknown-header
and bidi definitions mint the same way); the
whole repeated destination never lists.
Distinct headers, an
encoded ampersand inside a subject, a subject
with spaces or a parenthesised word, and a
repeat named only in prose or a link title
after the destination still link whole.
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
class MailRepHeaderTests(unittest.TestCase):
    def test_mail_rep_header_both_uis(self):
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
  const bad = [
    "mailto:a@example.com?subject=One&subject=Two",
    "mailto:a@example.com?cc=b@example.org" +
      "&cc=c@example.net",
    "mailto:a@example.com?bcc=b@example.org" +
      "&bcc=c@example.net",
    "mailto:a@example.com?to=b@example.org" +
      "&to=c@example.net",
    "mailto:a@example.com?body=One&body=Two",
    "mailto:a@example.com?Subject=One&SUBJECT=Two",
    "mailto:a@example.com?subject=One" +
      "&cc=b@example.org&subject=Two",
    "mailto:a@example.com?subject=One" +
      "&cc=b@example.org&cc=c@example.net",
    "mailto:a@example.com?subject=One&&subject=Two",
    "mailto:a@example.com?&subject=One&subject=Two",
    "mailto:?subject=One&subject=Two",
    "mailto:?to=b@example.org&to=c@example.net",
    "mailto:a@example.com?subject=Hi there" +
      "&subject=Two",
    "mailto:a@example.com?subject=Hi(there)" +
      "&subject=Two",
    "mailto:a@example.com?body=One&subject=Hi" +
      "&body=Two"];
  const cases = {};
  bad.forEach(function (dest, i) {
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
  });
  cases.goodDistinct = "[mail](mailto:a@example.com" +
    "?subject=One&cc=b@example.org" +
    "&bcc=c@example.net&to=d@example.org" +
    "&body=Hi) end";
  cases.goodDistinctEmpty =
    "[](mailto:?subject=One&cc=b@example.org" +
    "&body=Hi) end";
  cases.goodEncAmp = "[mail](mailto:a@example.com" +
    "?subject=One%26subject%3DTwo) end";
  cases.goodSpace = "[mail](mailto:a@example.com" +
    "?subject=Hi there) end";
  cases.goodParen = "[mail](mailto:a@example.com" +
    "?subject=Hi(there)) end";
  cases.goodEmptySeg = "[mail](mailto:a@example.com" +
    "?&subject=One&&cc=b@example.org&) end";
  cases.goodCase = "[mail](mailto:a@example.com" +
    "?Subject=One&CC=b@example.org) end";
  cases.goodAfter = "[mail](mailto:a@example.com" +
    "?subject=One) &subject=Two end";
  cases.goodTitle = "[mail](mailto:a@example.com" +
    '?subject=One "Desk &subject=Two") end';
  cases.code = "`[mail](" + bad[0] + ")` code";
  cases.spoiler = "||[mail](" + bad[0] +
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
        for i in range(15):
            for form in ("md", "html", "table",
                         "title", "angle", "bareAngle",
                         "empty"):
                key = form + str(i)
                self.assertNotIn(
                    "mailto:",
                    " ".join(o[key]["links"]), key)
                self.assertNotIn(
                    "mailto:",
                    " ".join(o[key]["panel"]), key)
            # reference form: whole destination
            # never links/lists (bare cc/to tail
            # mint is the named residual above)
            self.assertNotIn(
                "?subject=One&subject=Two",
                " ".join(o["ref" + str(i)]["links"]))
            self.assertNotIn(
                "&cc=c@example.net",
                " ".join(o["ref" + str(i)]["panel"]))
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
        # no-address junk speaks no first subject/to
        self.assertNotIn("One", o["empty10"]["speech"])
        self.assertNotIn(
            "b@example.org", o["empty11"]["speech"])
        self.assertEqual(
            o["goodDistinct"]["links"],
            ["link:mailto:a@example.com?subject=One"
             "&cc=b@example.org&bcc=c@example.net"
             "&to=d@example.org&body=Hi|mail"])
        self.assertEqual(
            o["goodDistinctEmpty"]["links"],
            ["link:mailto:?subject=One"
             "&cc=b@example.org&body=Hi|One"])
        self.assertEqual(
            o["goodEncAmp"]["links"],
            ["link:mailto:a@example.com"
             "?subject=One%26subject%3DTwo|mail"])
        self.assertEqual(
            o["goodSpace"]["links"],
            ["link:mailto:a@example.com"
             "?subject=Hi%20there|mail"])
        self.assertEqual(
            o["goodParen"]["links"],
            ["link:mailto:a@example.com"
             "?subject=Hi(there)|mail"])
        self.assertEqual(
            o["goodEmptySeg"]["links"],
            ["link:mailto:a@example.com?subject=One"
             "&cc=b@example.org|mail"])
        self.assertEqual(
            o["goodCase"]["links"],
            ["link:mailto:a@example.com?Subject=One"
             "&CC=b@example.org|mail"])
        self.assertEqual(
            o["goodAfter"]["links"],
            ["link:mailto:a@example.com"
             "?subject=One|mail"])
        self.assertEqual(
            o["goodTitle"]["links"],
            ["link:mailto:a@example.com"
             "?subject=One|mail"])
        self.assertEqual(o["code"]["links"], [])
        self.assertEqual(o["code"]["panel"], [])
        self.assertEqual(o["spoiler"]["panel"], [])
