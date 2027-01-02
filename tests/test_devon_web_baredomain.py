"""Devon web bare-domain autolinks.

Before: ``example.com/docs`` and ``sub.example.co.uk``
rendered as plain text in both UIs and never listed in
the links panel; only ``www.`` forms linked, though
chat senders routinely drop the prefix.

After: a bare domain with a known TLD (or a
second-level country form, or any real TLD when a
path follows) links to https in both UIs and lists
in the panel. Filenames, versions, abbreviations,
emails, code spans and spoilers (hidden) never link
or leak. Raw text is unmutated.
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
class BareDomainTests(unittest.TestCase):
    def test_bare_domains_both_uis(self):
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
    ";return {parseRichInline, extractEntryLinks," +
    " readAloudSpeechText};")();
  function links(toks, acc) {
    acc = acc || [];
    toks.forEach(function (t) {
      if (t.type === "link")
        acc.push(t.href + "|" +
          t.children.map(function (c) {
            return c.text || ""; }).join(""));
      if (t.children) links(t.children, acc);
    });
    return acc;
  }
  const cases = {
    basic: "visit example.com/docs and openai.com" +
      " or sub.example.co.uk/path.",
    forms: "a example.com:8080/x?y=1#z b" +
      " site.museum/tour c example.ng d" +
      " shop.com.ng/deals e",
    punct: "(see example.com/a(b)) then" +
      " example.org, next example.net!",
    plain: "file.txt notes.md app.py version 1.2.3" +
      " e.g. this a.b done. Next sentence here",
    email: "mail anu@example.com or" +
      " first.last@example.org ok",
    code: "`example.com/x` and example.com/y",
    spoiler: "||example.com/secret|| example.com/open",
    inLabel: "[example.com](https://example.org/x)",
    www: "www.example.com/a example.com/a",
    table: "| Site |\n|---|\n| example.com/x |",
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      links: links(f.parseRichInline(cases[k])),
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
        self.assertEqual(o["basic"]["links"], [
            "https://example.com/docs|example.com/docs",
            "https://openai.com|openai.com",
            "https://sub.example.co.uk/path|"
            "sub.example.co.uk/path"])
        self.assertEqual(o["basic"]["panel"], [
            "https://example.com/docs|example.com/docs",
            "https://openai.com|openai.com",
            "https://sub.example.co.uk/path|"
            "sub.example.co.uk/path"])
        self.assertEqual(o["forms"]["links"], [
            "https://example.com:8080/x?y=1#z|"
            "example.com:8080/x?y=1#z",
            "https://site.museum/tour|site.museum/tour",
            "https://example.ng|example.ng",
            "https://shop.com.ng/deals|"
            "shop.com.ng/deals"])
        self.assertEqual(o["punct"]["links"], [
            "https://example.com/a(b)|example.com/a(b)",
            "https://example.org|example.org",
            "https://example.net|example.net"])
        self.assertEqual(o["plain"]["links"], [])
        self.assertEqual(o["plain"]["panel"], [])
        self.assertEqual(o["email"]["links"], [
            "mailto:anu@example.com|anu@example.com",
            "mailto:first.last@example.org|"
            "first.last@example.org"])
        self.assertEqual(o["email"]["panel"], [
            "mailto:anu@example.com|anu@example.com",
            "mailto:first.last@example.org|"
            "first.last@example.org"])
        self.assertEqual(o["code"]["links"], [
            "https://example.com/y|example.com/y"])
        self.assertEqual(o["code"]["panel"], [
            "https://example.com/y|example.com/y"])
        # Inside the spoiler the link token exists for
        # reveal; panel and speech must not leak it.
        self.assertEqual(o["spoiler"]["links"], [
            "https://example.com/secret|"
            "example.com/secret",
            "https://example.com/open|example.com/open"])
        self.assertEqual(o["spoiler"]["panel"], [
            "https://example.com/open|example.com/open"])
        self.assertNotIn("secret", o["spoiler"]["speech"])
        self.assertEqual(o["inLabel"]["links"], [
            "https://example.org/x|example.com"])
        self.assertEqual(o["www"]["links"], [
            "https://www.example.com/a|www.example.com/a",
            "https://example.com/a|example.com/a"])
        self.assertEqual(o["www"]["panel"], [
            "https://www.example.com/a|www.example.com/a",
            "https://example.com/a|example.com/a"])
        self.assertIn("example.com/docs",
                      o["basic"]["speech"])


if __name__ == "__main__":
    unittest.main()
