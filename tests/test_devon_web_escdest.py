"""Devon web escaped punctuation in destinations.

Before: a backslash-escaped punctuation mark inside a
link destination or title broke the whole construct --
``[docs](https://example.com/a\\)b)`` rendered literal,
the links panel listed a truncated href carrying the
escape-mask sentinel, and speech mangled the tail.
Angle destinations (``a\\>b``), images, linked images,
reference definitions and escaped title quotes failed
alike, and a credentialed destination with an escaped
paren leaked its tail into panel and speech.

After: escaped punctuation rides the destination whole
in both UIs -- bare, angle, image, linked-image and
reference forms link and list the whole address, titles
keep their escaped quotes, and code, spoiler-hidden,
escaped-construct and credentialed forms stay literal,
hidden or refused, password never listed or spoken.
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
class EscapedDestTests(unittest.TestCase):
    def test_escaped_destinations_both_uis(self):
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
          t.type === "linked-image")
        acc.push(t.type + ":" + t.href + "|" +
          (t.alt !== undefined ? t.alt
            : (t.children || []).map(function (c) {
                return c.text || ""; }).join("")) +
          (t.title ? "|title=" + t.title : ""));
      if (t.children) links(t.children, acc);
    });
    return acc;
  }
  const cases = {
    bare: "[docs](https://example.com/a\\)b) and" +
      " [open](https://example.com/a\\(b) end",
    backslash: "[docs](https://example.com/a\\\\b)" +
      " end",
    angle: "[docs](<https://example.com/a\\>b>) and" +
      " [lt](<https://example.com/a\\<b>) end",
    image: "![alt](https://example.com/a\\)b.png)" +
      " end",
    linked: "[![alt](https://example.com/i.png)]" +
      "(https://example.com/a\\)b) end",
    refBare: "[go][id]\n\n[id]:" +
      " https://example.com/a\\)b",
    refAngle: "[go][id]\n\n[id]:" +
      " <https://example.com/a\\>b>",
    titles: "[a](https://example.com \"ti\\\"tle\")" +
      " [b](https://example.org 'ti\\'tle')" +
      " [c](https://example.net (ti\\)tle)) end",
    refTitle: "[go][id]\n\n[id]:" +
      " https://example.com \"ti\\\"tle\"",
    wrappedTitle: "[go][id]\n\n[id]:" +
      " https://example.com\n\"ti\\\"tle\"",
    scanTitle: "[go][id]\n\n[id]:" +
      " https://example.com \"ti\ntle \\\"x\\\"\"",
    credential: "[docs]" +
      "(https://user:pa\\)ss@example.com) end",
    spoiler: "||[docs](https://example.com/a\\)b)||" +
      " shown",
    code: "`[docs](https://example.com/a\\)b)` code",
    escaped: "\\[docs\\]" +
      "(https://example.com/a\\)b) end",
    unusedDef: "[id]: https://example.com/a\\)b",
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      links: f.parseRichBlocks(cases[k])
        .reduce(function (acc, b) {
          return b.text
            ? links(f.parseRichInline(b.text), acc)
            : acc;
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
        self.assertEqual(o["bare"]["links"], [
            "link:https://example.com/a)b|docs",
            "link:https://example.com/a(b|open"])
        self.assertEqual(o["bare"]["panel"], [
            "https://example.com/a)b|docs",
            "https://example.com/a(b|open"])
        self.assertEqual(o["bare"]["speech"].strip(),
                         "docs and open end")
        self.assertEqual(o["backslash"]["links"], [
            "link:https://example.com/a%5Cb|docs"])
        self.assertEqual(o["backslash"]["panel"], [
            "https://example.com/a%5Cb|docs"])
        self.assertEqual(o["angle"]["links"], [
            "link:https://example.com/a%3Eb|docs",
            "link:https://example.com/a%3Cb|lt"])
        self.assertEqual(o["angle"]["panel"], [
            "https://example.com/a%3Eb|docs",
            "https://example.com/a%3Cb|lt"])
        self.assertEqual(o["image"]["links"], [
            "image:https://example.com/a)b.png|alt"])
        self.assertEqual(o["image"]["panel"], [
            "https://example.com/a)b.png|alt"])
        self.assertIn("Image: alt",
                      o["image"]["speech"])
        self.assertEqual(o["linked"]["links"], [
            "linked-image:https://example.com/a)b|alt"])
        self.assertEqual(o["linked"]["panel"], [
            "https://example.com/a)b|alt"])
        self.assertEqual(o["refBare"]["links"], [
            "link:https://example.com/a)b|go"])
        self.assertEqual(o["refBare"]["panel"], [
            "https://example.com/a)b|go"])
        self.assertEqual(o["refBare"]["speech"].strip(),
                         "go.")
        self.assertEqual(o["refAngle"]["links"], [
            "link:https://example.com/a%3Eb|go"])
        self.assertEqual(o["refAngle"]["panel"], [
            "https://example.com/a%3Eb|go"])
        self.assertEqual(o["titles"]["links"], [
            'link:https://example.com|a|title=ti"tle',
            "link:https://example.org|b|title=ti'tle",
            "link:https://example.net|c|title=ti)tle"])
        self.assertEqual(o["titles"]["panel"], [
            "https://example.com|a",
            "https://example.org|b",
            "https://example.net|c"])
        self.assertEqual(o["refTitle"]["links"], [
            'link:https://example.com|go|title=ti"tle'])
        self.assertEqual(o["wrappedTitle"]["links"], [
            'link:https://example.com|go|title=ti"tle'])
        self.assertEqual(o["scanTitle"]["links"], [
            "link:https://example.com|go|"
            'title=ti tle "x"'])
        self.assertEqual(o["credential"]["links"], [])
        self.assertEqual(o["credential"]["panel"], [])
        self.assertNotIn("ss@example",
                         o["credential"]["speech"])
        self.assertNotIn("pa",
                         o["credential"]["speech"]
                         .replace("docs", ""))
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("example",
                         o["spoiler"]["speech"])
        self.assertEqual(o["code"]["links"], [])
        self.assertEqual(o["code"]["panel"], [])
        self.assertEqual(o["escaped"]["links"], [])
        self.assertEqual(o["escaped"]["panel"], [])
        for case in o.values():
            for entry in case["panel"]:
                self.assertNotIn("\ue009", entry)
            self.assertNotIn("\ue009", case["speech"])


if __name__ == "__main__":
    unittest.main()
