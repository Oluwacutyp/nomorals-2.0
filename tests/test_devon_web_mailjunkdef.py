"""Devon web junk mailto reference definition.

Before: a reference definition whose mailto
destination is junk as a whole (repeated header,
unknown header, bidi subject/local part) never
registered, so the definition line stood literal
-- and its cc/to addresses minted as bare mails
in render and the links panel, as if the reader
had been offered those recipients alone. An
unused good mailto definition minted its cc the
same way, and a junk definition beside a good
one for the same id also shortcut-linked its
own label. Audit238 named this tail class.

After: a mailto definition line that stays
literal (junk destination, duplicate id, or
unused) is masked whole: no bare cc/to mint in
render or panel, no label shortcut, speech
reads the literal line. A used good definition
still resolves whole and drops; prose bare
mail still links; code/fence definitions stay
exact.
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
class MailJunkDefTests(unittest.TestCase):
    def test_mail_junk_def_both_uis(self):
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
  const junk = [
    "mailto:a@example.com?cc=b@example.org" +
      "&cc=c@example.net",
    "mailto:a@example.com?to=b@example.org" +
      "&to=c@example.net",
    "mailto:a@example.com?subject=One&subject=Two" +
      "&cc=b@example.org",
    "mailto:a@example.com?x-foo=b@example.org" +
      "&cc=c@example.net",
    "mailto:a@example.com?priority=high" +
      "&cc=c@example.net",
    "mailto:a@example.com" +
      "?subject=%E2%80%AEevil&cc=c@example.net",
    "mailto:\u202Eevil@example.com" +
      "?cc=c@example.net",
    "mailto:?to=b@example.org&to=c@example.net",
    "mailto:a@example.com?subject=Hi there" +
      "&subject=Two&cc=b@example.org"];
  const cases = {};
  junk.forEach(function (dest, i) {
    cases["ref" + i] = "[mail][id] end\n\n[id]: " +
      dest;
    cases["collapsed" + i] = "[mail][] end\n\n" +
      "[mail]: " + dest;
    cases["shortcut" + i] = "[mail] end\n\n" +
      "[mail]: " + dest;
    cases["img" + i] = "![desk][id] end\n\n[id]: " +
      dest;
    cases["unused" + i] = "hello end\n\n[id]: " +
      dest;
    cases["title" + i] = "[mail][id] end\n\n[id]: " +
      dest + ' "Desk d@example.io"';
    cases["angle" + i] = "[mail][id] end\n\n[id]: <" +
      dest + ">";
  });
  cases.wrapDest = "[mail][id] end\n\n[id]:\n  " +
    junk[0];
  cases.wrapTitle = "[mail][id] end\n\n[id]: " +
    junk[0] + '\n  "Desk d@example.io"';
  cases.quote = "> [mail][id] end\n>\n> [id]: " +
    junk[0];
  cases.dupJunkFirst = "[mail][id] end\n\n[id]: " +
    junk[0] +
    "\n[id]: mailto:d@example.org?subject=Hi";
  cases.dupJunkSecond = "[mail][id] end\n\n" +
    "[id]: mailto:d@example.org?subject=Hi" +
    "\n[id]: " + junk[0];
  cases.unusedGood = "hello end\n\n[id]: " +
    "mailto:a@example.com?subject=Hi" +
    "&cc=b@example.org";
  cases.good = "[mail][id] end\n\n[id]: " +
    "mailto:a@example.com?subject=Hi" +
    "&cc=b@example.org";
  cases.goodTitle = "[mail][id] end\n\n[id]: " +
    'mailto:a@example.com?subject=Hi "Desk"';
  cases.prose = "write b@example.org end";
  cases.code = "`[id]: " + junk[0] + "` end";
  cases.fence = "```\n[id]: " + junk[0] + "\n```";
  cases.multi = "[mail][id] and [ok][ok] end\n\n" +
    "[id]: " + junk[0] +
    "\n[ok]: mailto:d@example.org?subject=Hi";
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
        for i in range(9):
            for form in ("ref", "collapsed",
                         "shortcut", "img", "unused",
                         "title", "angle"):
                key = form + str(i)
                self.assertEqual(o[key]["links"], [], key)
                self.assertEqual(o[key]["panel"], [], key)
            self.assertIn(
                "[id]: mailto", o["ref" + str(i)]["speech"])
            self.assertNotIn(
                "\\@", o["ref" + str(i)]["speech"])
        for key in ("wrapDest", "wrapTitle", "quote",
                    "unusedGood", "code", "fence"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertIn("b@example.org",
                      o["ref0"]["speech"])
        self.assertEqual(
            o["dupJunkFirst"]["links"],
            ["link:mailto:d@example.org?subject=Hi|mail"])
        self.assertEqual(
            o["dupJunkSecond"]["links"],
            ["link:mailto:d@example.org?subject=Hi|mail"])
        self.assertEqual(
            o["multi"]["links"],
            ["link:mailto:d@example.org?subject=Hi|ok"])
        self.assertEqual(
            o["good"]["links"],
            ["link:mailto:a@example.com?subject=Hi"
             "&cc=b@example.org|mail"])
        self.assertEqual(
            o["good"]["panel"],
            ["mailto:a@example.com?subject=Hi"
             "&cc=b@example.org|mail"])
        self.assertEqual(o["good"]["speech"], "mail end.")
        self.assertEqual(
            o["prose"]["links"],
            ["link:mailto:b@example.org|b@example.org"])
