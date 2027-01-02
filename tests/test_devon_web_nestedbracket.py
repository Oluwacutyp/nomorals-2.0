"""Devon web nested-bracket link labels.

Before: ``[a [b] c](https://example.com/x)`` was not a
link in either UI. The label stopped at the first ``]``,
so the bracket soup stood literal, the bare URL linked
under its own address, the links panel listed the bare
URL, and read-aloud spoke the brackets and ``(link)``.
Citation-style labels (``[see [1] note](...)``) are
ordinary markdown a model writes.

After: labels balance. Inline links, images, linked
images and reference-style links carry nested-bracket
labels whole; the panel lists under the chosen label;
speech speaks the label words. Brackets inside a code
span or escaped never count. Unbalanced, empty-label
and unsafe-destination forms stay literal, and a plain
bracketed phrase with no destination is untouched.
Raw text is unmutated.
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
class NestedBracketTests(unittest.TestCase):
    def test_nested_bracket_both_uis(self):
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
        self.assertEqual(
            _grab(JS, "function readAloudSpeechText", "\n}\n"),
            _grab(CONSOLE, "function readAloudSpeechText",
                  "\n}\n"),
            "speech function must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  const link = "[see [1] note](https://example.com/x)" +
    " tail";
  const ref = "[see [1] note][d] and [a [b] c][]" +
    " and [a [b] c]\n\n[d]: https://example.com/d" +
    "\n[a [b] c]: https://example.com/c";
  return {
    link: f.parseRichInline(link),
    deep: f.parseRichInline(
      "[a [b [c] d] e](https://example.com/deep)"),
    titled: f.parseRichInline(
      "[a [b]](https://example.com/t \"Title\")"),
    image: f.parseRichInline(
      "![chart [2024]](https://example.com/i.png)"),
    linked: f.parseRichInline(
      "[![chart [2024]](https://example.com/i.png)]" +
      "(https://example.com/dest)"),
    codeLabel: f.parseRichInline(
      "[see `x]y`](https://example.com/code)"),
    refBlocks: f.parseRichBlocks(ref),
    unbalanced: f.parseRichInline(
      "[a [b](https://example.com/u) tail"),
    plain: f.parseRichInline("a [bracketed] phrase"),
    unsafe: f.parseRichInline(
      "[a [b]](javascript:alert(1)) tail"),
    panel: f.extractEntryLinks(link),
    panelRef: f.extractEntryLinks(ref),
    speech: f.readAloudSpeechText(link),
    speechImage: f.readAloudSpeechText(
      "![chart [2024]](https://example.com/i.png) end")
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        r = results[0]

        def texts(tokens):
            out = []
            for tok in tokens:
                if tok.get("text"):
                    out.append(tok["text"])
                out.extend(texts(tok.get("children", [])))
            return out

        # One link, whole label, tail survives.
        self.assertEqual(
            [t["type"] for t in r["link"]],
            ["link", "text"])
        self.assertEqual(r["link"][0]["href"],
                         "https://example.com/x")
        self.assertEqual(texts(r["link"]),
                         ["see [1] note", " tail"])
        # Depth two and titled forms balance too.
        self.assertEqual(r["deep"][0]["type"], "link")
        self.assertEqual(texts(r["deep"]),
                         ["a [b [c] d] e"])
        self.assertEqual(r["titled"][0].get("title"),
                         "Title")
        # Image and linked-image alt balance.
        self.assertEqual(r["image"][0]["type"], "image")
        self.assertEqual(r["image"][0]["alt"],
                         "chart [2024]")
        self.assertEqual(r["linked"][0]["type"],
                         "linked-image")
        self.assertEqual(r["linked"][0]["alt"],
                         "chart [2024]")
        self.assertEqual(r["linked"][0]["href"],
                         "https://example.com/dest")
        # A bracket inside a code span never closes.
        self.assertEqual(r["codeLabel"][0]["type"],
                         "link")
        self.assertIn("code", [
            t["type"]
            for t in r["codeLabel"][0]["children"]])
        # Reference forms resolve with nested labels.
        ref_text = json.dumps(r["refBlocks"])
        self.assertIn("https://example.com/d", ref_text)
        self.assertIn("https://example.com/c", ref_text)
        self.assertNotIn("]: https", ref_text)
        # Unbalanced / plain / unsafe stay literal,
        # nothing links anywhere unsafe.
        self.assertNotIn("link", [
            t["type"] for t in r["plain"]])
        for tok in r["unsafe"]:
            self.assertNotEqual(tok.get("href"),
                                "javascript:alert(1)")
        # Panel lists under the chosen label.
        self.assertEqual(
            r["panel"],
            [{"href": "https://example.com/x",
              "label": "see [1] note"}])
        self.assertEqual(
            [link["label"] for link in r["panelRef"]],
            ["see [1] note", "a [b] c"])
        # Speech speaks the label, no bracket soup.
        self.assertIn("see [1] note", r["speech"])
        self.assertNotIn("(link)", r["speech"])
        self.assertIn("chart [2024]", r["speechImage"])


if __name__ == "__main__":
    unittest.main()
