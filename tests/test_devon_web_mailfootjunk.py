"""Devon web junk mailto in footnote definition.

Before: a footnote definition carrying a junk
mailto destination (repeated/unknown header,
bidi, no-address repeated to) rendered the note
text literal, but its cc/to addresses minted as
bare mails in render and the links panel, as if
those recipients alone had been offered. Audit239
named this residual (reference definitions were
masked whole; footnote definitions were not).

After: the junk mailto token inside a footnote
definition (used, unused, continuation, quoted)
is masked at its @ signs only: no bare cc/to
mint in render or panel, speech reads the note
literal, while prose mail in the same note and
a good mailto keep their existing behaviour and
code stays exact.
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
class MailFootJunkTests(unittest.TestCase):
    def test_mail_foot_junk_both_uis(self):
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
          (t.href || ("#" + t.target)));
      if (t.children) links(t.children, acc);
    });
    return acc;
  }
  const junk = [
    "mailto:a@example.com?cc=b@example.org" +
      "&cc=c@example.net",
    "mailto:a@example.com?x-foo=b@example.org" +
      "&cc=c@example.net",
    "mailto:a@example.com" +
      "?subject=%E2%80%AEevil&cc=c@example.net",
    "mailto:?to=b@example.org&to=c@example.net",
    "mailto:a@example.com?subject=One&subject=Two" +
      "&cc=b@example.org",
    "mailto:a@example.com?subject=Hi there" +
      "&subject=Two&cc=b@example.org"];
  const cases = {};
  junk.forEach(function (dest, i) {
    cases["used" + i] = "hello[^1] end\n\n" +
      "[^1]: see " + dest + " done";
    cases["bare" + i] = "hello[^1] end\n\n" +
      "[^1]: " + dest;
    cases["unused" + i] = "hello end\n\n" +
      "[^1]: see " + dest + " done";
    cases["cont" + i] = "hello[^1] end\n\n" +
      "[^1]: first line\n    see " + dest + " done";
    cases["quote" + i] = "> hello[^1] end\n>\n" +
      "> [^1]: see " + dest + " done";
  });
  cases.proseSame = "hello[^1] end\n\n[^1]: see " +
    junk[0] + " or write d@example.io done";
  cases.good = "hello[^1] end\n\n[^1]: see " +
    "mailto:a@example.com?subject=Hi" +
    "&cc=b@example.org done";
  cases.prose = "hello[^1] end\n\n" +
    "[^1]: write b@example.org done";
  cases.code = "hello[^1] end\n\n[^1]: `" +
    junk[0] + "` done";
  cases.multi = "hello[^1] and[^2] end\n\n" +
    "[^1]: see " + junk[0] +
    "\n[^2]: write d@example.io";
  cases.dup = "hello[^1] end\n\n[^1]: first " +
    junk[0] + "\n[^1]: second b@example.org";
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      links: f.parseRichBlocks(cases[k])
        .reduce(function (acc, b) {
          if (b.text)
            links(f.parseRichInline(b.text), acc);
          (b.items || []).forEach(function (it) {
            if (it.text)
              links(f.parseRichInline(it.text), acc);
          });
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
        for i in range(6):
            for form in ("used", "bare", "unused",
                         "cont", "quote"):
                key = form + str(i)
                self.assertEqual(o[key]["links"], [], key)
                self.assertEqual(o[key]["panel"], [], key)
            self.assertIn("mailto", o["used" + str(i)]["speech"])
            self.assertIn("@example", o["used" + str(i)]["speech"])
            self.assertNotIn("\\@", o["used" + str(i)]["speech"])
            self.assertNotIn("", o["used" + str(i)]["speech"])
        self.assertEqual(
            o["proseSame"]["links"],
            ["link:mailto:d@example.io"])
        self.assertEqual(
            o["proseSame"]["panel"],
            ["mailto:d@example.io|d@example.io"])
        self.assertEqual(
            o["good"]["links"],
            ["link:mailto:b@example.org"])
        self.assertEqual(
            o["prose"]["links"],
            ["link:mailto:b@example.org"])
        self.assertEqual(o["code"]["links"], [])
        self.assertEqual(o["code"]["panel"], [])
        self.assertEqual(
            o["multi"]["links"],
            ["link:mailto:d@example.io"])
        self.assertEqual(o["dup"]["links"], [])
        self.assertEqual(o["dup"]["panel"], [])
