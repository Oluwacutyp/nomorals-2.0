"""Devon web internationalised (IDN) host links.

Before: a host with a non-ASCII label linked to the
wrong site or nowhere -- ``münchen.de`` autolinked
as ``https://nchen.de``, ``www.münchen.de`` and
``bücher.de/katalog`` truncated likewise, an email
at an IDN host listed only its ASCII tail, and
``[docs](https://münchen.de)`` / the bare scheme
form never linked at all.

After: IDN hosts link whole in both UIs and list
whole in the links panel -- bare, www, scheme,
markdown, angle and email forms, combining marks
included. Underscore hosts, filenames, code spans
and spoiler-hidden forms stay literal/hidden, and
credentialed destinations still link nowhere.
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
class IdnHostTests(unittest.TestCase):
    def test_idn_hosts_both_uis(self):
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
    bare: "visit münchen.de and bücher.de/katalog" +
      " or sub.münchen.de, café.fr!",
    www: "see www.münchen.de/path end",
    scheme: "see https://münchen.de/path?q=1 end",
    markdown: "[docs](https://münchen.de) and" +
      " <https://bücher.de> end",
    email: "mail user@münchen.de or" +
      " <chef@bücher.de> ok",
    marks: "visit mu\u0308nchen.de and" +
      " münchen-west123.de end",
    unicodeTld: "visit 例え.テスト/path and" +
      " www.例え.テスト end",
    plain: "my_site.com file.txt 例え.テスト done",
    code: "`münchen.de` and münchen.de",
    spoiler: "||münchen.de/secret|| münchen.de/open",
    credential: "[x](https://user:pass@münchen.de)" +
      " https://user:pass@bücher.de end",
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
        self.assertEqual(o["bare"]["links"], [
            "https://münchen.de|münchen.de",
            "https://bücher.de/katalog|"
            "bücher.de/katalog",
            "https://sub.münchen.de|sub.münchen.de",
            "https://café.fr|café.fr"])
        self.assertEqual(o["bare"]["panel"],
                         o["bare"]["links"])
        self.assertIn("münchen.de", o["bare"]["speech"])
        self.assertEqual(o["www"]["links"], [
            "https://www.münchen.de/path|"
            "www.münchen.de/path"])
        self.assertEqual(o["www"]["panel"],
                         o["www"]["links"])
        self.assertEqual(o["scheme"]["links"], [
            "https://münchen.de/path?q=1|"
            "https://münchen.de/path?q=1"])
        self.assertEqual(o["scheme"]["panel"], [
            "https://münchen.de/path?q=1|"
            "https://münchen.de/path?q=1"])
        self.assertEqual(o["markdown"]["links"], [
            "https://münchen.de|docs",
            "https://bücher.de|https://bücher.de"])
        self.assertEqual(o["markdown"]["panel"], [
            "https://münchen.de|docs",
            "https://bücher.de|https://bücher.de"])
        self.assertEqual(o["email"]["links"], [
            "mailto:user@münchen.de|user@münchen.de",
            "mailto:chef@bücher.de|chef@bücher.de"])
        self.assertEqual(o["email"]["panel"],
                         o["email"]["links"])
        self.assertIn("user@münchen.de",
                      o["email"]["speech"])
        self.assertEqual(o["marks"]["links"], [
            "https://mu\u0308nchen.de|"
            "mu\u0308nchen.de",
            "https://münchen-west123.de|"
            "münchen-west123.de"])
        self.assertEqual(o["marks"]["panel"],
                         o["marks"]["links"])
        self.assertEqual(o["unicodeTld"]["links"], [
            "https://例え.テスト/path|例え.テスト/path",
            "https://www.例え.テスト|www.例え.テスト"])
        # Panel scans www forms before bare domains.
        self.assertEqual(o["unicodeTld"]["panel"], [
            "https://www.例え.テスト|www.例え.テスト",
            "https://例え.テスト/path|"
            "例え.テスト/path"])
        self.assertEqual(o["plain"]["links"], [])
        self.assertEqual(o["plain"]["panel"], [])
        self.assertEqual(o["code"]["links"], [
            "https://münchen.de|münchen.de"])
        self.assertEqual(o["code"]["panel"],
                         o["code"]["links"])
        self.assertEqual(o["spoiler"]["panel"], [
            "https://münchen.de/open|"
            "münchen.de/open"])
        self.assertNotIn("secret",
                         o["spoiler"]["speech"])
        self.assertEqual(o["credential"]["links"], [])
        self.assertEqual(o["credential"]["panel"], [])
        self.assertNotIn("pass",
                         o["credential"]["speech"])


if __name__ == "__main__":
    unittest.main()
