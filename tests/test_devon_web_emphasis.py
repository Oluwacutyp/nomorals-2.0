"""Devon web nested/triple emphasis: ***both*** and friends.

Before: triple emphasis -- the form a model emits for a
bold-italic word -- rendered garbled in both UIs:
"***both***" became bold "*both" plus a stray "*", and an
italic wrapping a bold ("*italic **bold** end*") broke
into italic "italic *" plus loose words. The same garble
hit the shared-closing forms "**bold *it***" and
"*it **bold***".

After: ***both*** and ___both___ are strong wrapping em,
an em may wrap a strong (and the reverse at a shared
*** closing), with no stray markers left. Plain *em*,
**strong**, snake_case, multiplication stars and code
spans stay exactly as before. Raw text is unmutated, so
search, export and copy see exactly what Devon sent.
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


def _text(t):
    return {"type": "text", "text": t}


def _wrap(kind, *children):
    return {"type": kind, "children": list(children)}


@unittest.skipUnless(shutil.which("node"), "node required")
class EmphasisTests(unittest.TestCase):
    def _run(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "function appendRichInline",
                      "function copyCodeBlockText")
                .replace("function copyCodeBlockText", ""),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        self.assertEqual(
            _grab(JS, "/* rich-render:start",
                  "/* rich-render:end */"),
            _grab(CONSOLE, "/* rich-render:start",
                  "/* rich-render:end */"),
            "rich-render block must be identical")
        self.assertEqual(
            _grab(JS, "function appendRichInline",
                  "function copyCodeBlockText"),
            _grab(CONSOLE, "function appendRichInline",
                  "function copyCodeBlockText"),
            "appendRichInline must be identical")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, readAloudSpeechText," +
    " appendRichInline};")();
  const T = f.parseRichInline;
  return {
    triple: T("a ***both*** b"),
    tripleUnder: T("___both___ end"),
    triplePunct: T("***both***."),
    emStrong: T("*italic **nested bold** end*"),
    emStrongClose: T("*it **bold*** end"),
    emStrongOpen: T("***both** tail*"),
    emStrongOpenUnder: T("___both__ tail_"),
    strongEmClose: T("**bold *it*** end"),
    strongEmUnder: T("__bold _it___ end"),
    emStrongUnder: T("_it __bold___ end"),
    plain: T("*a* and **b** and __c__ and _d_"),
    snake: T("use snake_case_name here"),
    maths: T("2 * 3 * 4"),
    codeSpan: T("`***both***`"),
    four: T("****four****"),
    speech: f.readAloudSpeechText(
      "***both*** and *it **bold*** done"),
    dom: (function () {
      const made = [];
      global.document = {
        createElement: function (tag) {
          const el = { tag: tag, children: [],
            setAttribute: function () {},
            addEventListener: function () {},
            appendChild: function (c) {
              this.children.push(c); } };
          made.push(el);
          return el;
        },
        createTextNode: function (t) {
          return { text: t }; }
      };
      const parent = { children: [],
        appendChild: function (c) {
          this.children.push(c); } };
      f.appendRichInline(parent, T("***both***"),
        "rich-", "code", null);
      function shape(el) {
        return { tag: el.tag || "text",
          text: el.text || "",
          kids: (el.children || []).map(shape) };
      }
      return parent.children.map(shape);
    })()
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        speech = [r.pop("speech") for r in results]
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        results[0]["speech"] = speech
        return results[0]

    def test_emphasis_both_uis(self):
        r = self._run()
        both = _wrap("strong", _wrap("em", _text("both")))
        self.assertEqual(r["triple"],
                         [_text("a "), both, _text(" b")])
        self.assertEqual(r["tripleUnder"],
                         [both, _text(" end")])
        self.assertEqual(r["triplePunct"],
                         [both, _text(".")])
        self.assertEqual(r["emStrong"], [_wrap(
            "em", _text("italic "),
            _wrap("strong", _text("nested bold")),
            _text(" end"))])
        self.assertEqual(r["emStrongClose"], [
            _wrap("em", _text("it "),
                  _wrap("strong", _text("bold"))),
            _text(" end")])
        self.assertEqual(r["emStrongOpen"], [_wrap(
            "em", _wrap("strong", _text("both")),
            _text(" tail"))])
        self.assertEqual(r["emStrongOpenUnder"], [_wrap(
            "em", _wrap("strong", _text("both")),
            _text(" tail"))])
        self.assertEqual(r["strongEmClose"], [
            _wrap("strong", _text("bold "),
                  _wrap("em", _text("it"))),
            _text(" end")])
        self.assertEqual(r["strongEmUnder"], [
            _wrap("strong", _text("bold "),
                  _wrap("em", _text("it"))),
            _text(" end")])
        self.assertEqual(r["emStrongUnder"], [
            _wrap("em", _text("it "),
                  _wrap("strong", _text("bold"))),
            _text(" end")])
        self.assertEqual(r["plain"], [
            _wrap("em", _text("a")), _text(" and "),
            _wrap("strong", _text("b")), _text(" and "),
            _wrap("strong", _text("c")), _text(" and "),
            _wrap("em", _text("d"))])
        self.assertEqual(r["snake"],
                         [_text("use snake_case_name here")])
        self.assertEqual(r["maths"], [_text("2 * 3 * 4")])
        self.assertEqual(r["codeSpan"], [
            {"type": "code", "text": "***both***"}])
        self.assertEqual(r["four"], [_wrap(
            "strong", _wrap("strong", _text("four")))])
        for speech in r["speech"]:
            self.assertEqual(
                speech, "both and it bold done")
        self.assertEqual(r["dom"], [{
            "tag": "strong", "text": "", "kids": [{
                "tag": "em", "text": "", "kids": [{
                    "tag": "text", "text": "both",
                    "kids": []}]}]}])


if __name__ == "__main__":
    unittest.main()
