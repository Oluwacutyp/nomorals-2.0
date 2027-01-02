"""Devon web relative angle autolinks.

Before: a relative destination in angle brackets
never linked or listed -- ``</guide/start>``,
``</guide/my page>``, ``<guide.html>``, ``<./guide>``,
``<../guide>``, ``<?page=2>`` and ``<guide#install>``
rendered literal, the links panel listed none, and
read-aloud dropped the whole construct, though the
markdown relative forms and the absolute angle forms
did all of it.

After: a relative angle autolink links, lists and
speaks whole in both UIs under a tight shape gate
(a path, file, query or fragment form; a bare word
or HTML tag still stands literal, a
protocol-relative host still refuses, and code,
spoiler-hidden and escaped forms stay literal or
hidden).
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
class RelAngleTests(unittest.TestCase):
    def test_relative_angle_both_uis(self):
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
  const cases = {
    relPath: "</guide/start> end",
    relSpace: "</guide/my page> end",
    relFile: "<guide.html> end",
    relDot: "<./guide> end",
    relUp: "<../guide> end",
    relQuery: "<?page=2> end",
    relFrag: "<guide#install> end",
    relNested: "<guide/start> end",
    relTable: "| a |\n|---|\n| </guide/a|b> |",
    protoRel: "<//example.com/x> end",
    bareWord: "<guide> end",
    htmlTag: "<div> end",
    voidTag: "<br/> end",
    spoiler: "||</guide/start>|| shown",
    code: "`</guide/start>` code",
    escaped: "\\</guide/start> end",
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      links: f.parseRichBlocks(cases[k])
        .reduce(function (acc, b) {
          if (b.text)
            links(f.parseRichInline(b.text), acc);
          (b.rows || []).forEach(function (row) {
            row.forEach(function (cell) {
              links(f.parseRichInline(cell), acc);
            });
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
        for key, href in (
                ("relPath", "/guide/start"),
                ("relSpace", "/guide/my%20page"),
                ("relFile", "guide.html"),
                ("relDot", "./guide"),
                ("relUp", "../guide"),
                ("relQuery", "?page=2"),
                ("relFrag", "guide#install"),
                ("relNested", "guide/start")):
            self.assertEqual(o[key]["links"], [
                "link:" + href + "|" + href], key)
            self.assertEqual(o[key]["panel"], [
                href + "|" + href], key)
            self.assertIn("end", o[key]["speech"], key)
            self.assertNotIn("<", o[key]["speech"], key)
        self.assertIn("/guide/start",
                      o["relPath"]["speech"])
        self.assertIn("/guide/my page",
                      o["relSpace"]["speech"])
        self.assertEqual(o["relTable"]["links"], [
            "link:/guide/a|b|/guide/a|b"])
        self.assertEqual(o["relTable"]["panel"], [
            "/guide/a|b|/guide/a|b"])
        for key in ("protoRel", "bareWord", "htmlTag",
                    "voidTag", "code", "escaped"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        # Escaped, like the scheme forms: no link,
        # no panel entry, speech keeps it inert.
        self.assertEqual(o["escaped"]["speech"],
                         "link end")
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("/guide",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
