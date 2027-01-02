"""Devon web spoiler text.

Before: Discord-style ||spoiler|| rendered as literal
pipes with the hidden words in plain sight in both UIs,
read-aloud spoke the spoiler aloud, and a link inside a
spoiler was listed in the links panel under its label --
the one form whose whole point is not showing the
content until the reader chooses.

After: ||...|| is a spoiler token. It renders as a
tap-to-reveal button whose label and aria-label carry
none of the hidden words; revealing swaps in the rich
children (links and images then work as usual).
Read-aloud says a spoiler is hidden instead of speaking
it, and the links panel lists nothing from inside a
spoiler. Code spans, escaped pipes and spaced logical-or
expressions stay literal; raw text is unmutated.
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
class SpoilerTests(unittest.TestCase):
    def _run(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function appendRichInline",
                      "function copyCodeBlockText")
                .replace("function copyCodeBlockText", ""),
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
    " readAloudSpeechText, appendRichInline};")();
  const plain = "The killer is ||the butler|| tonight";
  const linked = "See ||[docs](https://example.com/x)||" +
    " and [open](https://open.example) end";
  return {
    plain: f.parseRichInline(plain),
    rich: f.parseRichInline(
      "||**bold** [docs](https://example.com)||"),
    codeSpan: f.parseRichInline("`||not hidden||`"),
    escaped: f.parseRichInline(
      "\\|\\|not hidden\\|\\|"),
    logicalOr: f.parseRichInline("a || b || c"),
    empty: f.parseRichInline("a |||| b"),
    unclosed: f.parseRichInline("a ||never closed"),
    inLink: f.parseRichInline(
      "[||label||](https://example.com)"),
    panel: f.extractEntryLinks(linked),
    speech: f.readAloudSpeechText(plain),
    speechLinked: f.readAloudSpeechText(linked),
    dom: (function () {
      function el(tag) {
        return { tag: tag, children: [], attrs: {},
          listeners: {}, parentNode: null,
          setAttribute: function (k, v) {
            this.attrs[k] = v; },
          addEventListener: function (k, fn) {
            this.listeners[k] = fn; },
          appendChild: function (c) {
            c.parentNode = this;
            this.children.push(c); },
          replaceChild: function (next, old) {
            const at = this.children.indexOf(old);
            next.parentNode = this;
            this.children[at] = next; } };
      }
      global.document = {
        createElement: el,
        createTextNode: function (t) {
          return { text: t }; }
      };
      const parent = el("p");
      f.appendRichInline(parent,
        f.parseRichInline(plain),
        "rich-", "code", null);
      const before = parent.children.map(function (c) {
        return { tag: c.tag, text: c.text,
          label: c.textContent,
          aria: c.attrs && c.attrs["aria-label"] };
      });
      const btn = parent.children[1];
      if (btn && btn.listeners.click) {
        btn.listeners.click();
      }
      const after = parent.children.map(function (c) {
        return { tag: c.tag, text: c.text,
          kids: (c.children || []).map(
            function (k) { return k.text; }) };
      });
      return { before: before, after: after };
    })()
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
        speech = [(r.pop("speech"),
                   r.pop("speechLinked"))
                  for r in results]
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        results[0]["speech"] = speech
        return results[0]

    def test_spoiler_hidden_until_revealed_both_uis(self):
        r = self._run()
        self.assertEqual(r["plain"], [
            {"type": "text", "text": "The killer is "},
            {"type": "spoiler", "children": [
                {"type": "text", "text": "the butler"}]},
            {"type": "text", "text": " tonight"}])
        rich = json.dumps(r["rich"])
        self.assertIn('"spoiler"', rich)
        self.assertIn('"strong"', rich)
        self.assertIn('"link"', rich)
        self.assertEqual(r["codeSpan"][0]["type"], "code")
        self.assertNotIn(
            "spoiler", json.dumps(r["escaped"]))
        self.assertIn("||not hidden||",
                      json.dumps(r["escaped"]))
        self.assertNotIn(
            "spoiler", json.dumps(r["logicalOr"]))
        self.assertNotIn(
            "spoiler", json.dumps(r["empty"]))
        self.assertNotIn(
            "spoiler", json.dumps(r["unclosed"]))
        # Inside a link label the spoiler still hides
        # (audit156): the reveal tap is guarded so it
        # never navigates.
        self.assertEqual(r["inLink"], [
            {"type": "link",
             "href": "https://example.com",
             "children": [
                 {"type": "spoiler", "children": [
                     {"type": "text",
                      "text": "label"}]}]}])
        # Panel lists only the open link, never the
        # spoiler's destination or label.
        self.assertEqual(r["panel"], [
            {"href": "https://open.example",
             "label": "open"}])
        for speech, linked_speech in r["speech"]:
            self.assertNotIn("butler", speech)
            self.assertIn("poiler", speech)
            self.assertNotIn("docs", linked_speech)
            self.assertIn("open", linked_speech)
        before = json.dumps(r["dom"]["before"])
        self.assertNotIn("butler", before)
        self.assertIn("poiler", before)
        after = json.dumps(r["dom"]["after"])
        self.assertIn("butler", after)


if __name__ == "__main__":
    unittest.main()
