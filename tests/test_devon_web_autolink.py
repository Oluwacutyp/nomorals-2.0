"""Devon web autolink: bare www domains and emails tap.

Before: only scheme URLs (https://...) and markdown links
became anchors. A reply saying "see www.example.com/docs"
or "mail help@example.com" rendered as dead words in both
UIs -- on a phone the only way onward was long-press copy
and retype -- and the links panel never listed them either.

After: bare www. domains link to https:// with the words
as written, bare emails link mailto: (no _blank tab for
mail), sentence punctuation stays outside the link, code
spans stay literal, mid-word and credential-shaped forms
never link, and the links panel lists both kinds.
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


@unittest.skipUnless(shutil.which("node"), "node required")
class AutolinkTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_bare_www_and_email_both_uis(self):
        rich = [self._extract(JS, "rich-render"),
                self._extract(CONSOLE, "rich-render")]
        self.assertEqual(rich[0], rich[1],
                         "rich-render block must be identical")
        links = [self._extract(JS, "links-panel"),
                 self._extract(CONSOLE, "links-panel")]
        self.assertEqual(links[0], links[1],
                         "links-panel block must be identical")
        script = """
const payload = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const rich = payload[0];
const links = payload[1];
function linksOf(tokens) {
  const out = [];
  (function walk(ts) {
    ts.forEach(function (t) {
      if (t.type === "link")
        out.push({href: t.href,
          text: (t.children || []).map(
            function (c) { return c.text || ""; })
            .join("")});
      if (t.children) walk(t.children);
    });
  })(tokens);
  return out;
}
const out = rich.map(function (block, i) {
  const f = new Function(block + links[i] +
    ";return {parseRichInline, extractEntryLinks};")();
  const L = function (s) {
    return linksOf(f.parseRichInline(s)); };
  return {
    www: L("see www.example.com/docs now"),
    wwwPunct: L("(www.example.com/a)."),
    wwwQuery: L("go www.example.com/s?q=devon&x=1 end"),
    email: L("mail help@example.com please"),
    emailPunct: L("write to help@example.com."),
    scheme: L("see https://example.com/x now"),
    code: L("run `www.example.com` or `a@example.com`"),
    midWord: L("xwww.example.com and ahelp@example.comx"),
    noTld: L("www.example and help@localhost here"),
    cred: L("www.example.com@evil.example/x"),
    credScheme: L("https://user:pass@cred.example/x"),
    panel: f.extractEntryLinks(
      "see www.example.com/docs, mail help@example.com, " +
      "or https://example.org/y and `www.hidden.example` " +
      "never https://user:pass@cred.example/x")
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps([rich, links]),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for got in json.loads(proc.stdout):
            self.assertEqual(got["www"], [{
                "href": "https://www.example.com/docs",
                "text": "www.example.com/docs"}])
            self.assertEqual(got["wwwPunct"], [{
                "href": "https://www.example.com/a",
                "text": "www.example.com/a"}])
            self.assertEqual(got["wwwQuery"], [{
                "href": "https://www.example.com/s?q=devon&x=1",
                "text": "www.example.com/s?q=devon&x=1"}])
            self.assertEqual(got["email"], [{
                "href": "mailto:help@example.com",
                "text": "help@example.com"}])
            self.assertEqual(got["emailPunct"], [{
                "href": "mailto:help@example.com",
                "text": "help@example.com"}])
            self.assertEqual(got["scheme"], [{
                "href": "https://example.com/x",
                "text": "https://example.com/x"}])
            self.assertEqual(got["code"], [])
            self.assertEqual(got["noTld"], [])
            # Credential-shaped: only the real www host links,
            # never an href carrying the @evil authority.
            for link in got["cred"]:
                self.assertNotIn("@", link["href"])
                self.assertNotIn("evil", link["href"])
            self.assertEqual(got["credScheme"], [])
            hrefs = [row["href"] for row in got["panel"]]
            self.assertIn("https://www.example.com/docs", hrefs)
            self.assertIn("mailto:help@example.com", hrefs)
            self.assertIn("https://example.org/y", hrefs)
            self.assertNotIn(
                "https://www.hidden.example", hrefs)
            self.assertNotIn("mailto:pass@cred.example", hrefs)

    def test_mailto_no_blank_tab_wiring(self):
        for source in (JS, CONSOLE):
            self.assertTrue("mailto:" in source,
                            "mailto autolink missing")
            # The rich anchor only forces a new tab for
            # http(s); mail opens the mail app in place.
            self.assertTrue(
                re.search(
                    r"indexOf\(\"mailto:\"\)|"
                    r"startsWith\(\"mailto:\"\)|"
                    r"/\^mailto:[/|]",
                    source),
                "mailto no-blank-tab guard missing")


if __name__ == "__main__":
    unittest.main()
