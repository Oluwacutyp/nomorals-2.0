"""Devon web angle-bracket destinations may hold spaces.

Before: ``[docs](<https://example.com/my file.pdf>)`` --
the CommonMark form whose whole point is a destination
with spaces -- rendered as literal brackets around a
truncated autolink (``https://example.com/my``), listed
in the links panel under that truncated address, and
spoke as "[docs]( )".  Images, linked images, reference
definitions, empty labels and table cells (where the
pipe inside the destination also split the row) souped
the same way.

After: an angle destination may hold spaces, tabs and a
soft line break; they percent-encode (%20/%09/%0A) so
the href the reader taps, the panel lists and speech
names is the whole address, in both UIs.  Code spans,
escaped and spoiler-hidden forms stay literal/hidden;
unsafe and credentialed destinations still link
nowhere and list nothing; quotes percent-encode.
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
class AngleDestTests(unittest.TestCase):
    def test_angle_dest_spaces_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* code-render:start",
                      "/* code-render:end */"),
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("code-render", "rich-render",
                     "links-panel"):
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
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, parseRichInline," +
    " extractEntryLinks, readAloudSpeechText};")();
  const FILE = "https://example.com/my%20file.pdf";
  const PIC = "https://example.com/my%20pic.png";
  function toks(text) { return f.parseRichInline(text); }
  return {
    link: toks("[docs](<https://example.com/" +
      "my file.pdf>) end"),
    linkTitle: toks("[docs](<https://example.com/" +
      "my file.pdf> \"the title\")"),
    linkParen: toks(
      "[docs](<https://example.com/a)b c>)"),
    linkEntity: toks("[docs](<https://example.com/" +
      "a&amp;b c>)"),
    img: toks("![alt](<https://example.com/" +
      "my pic.png>)"),
    linked: toks("[![alt](<https://example.com/" +
      "my pic.png>)](<https://example.com/" +
      "my file.pdf>)"),
    refBlocks: f.parseRichBlocks(
      "[docs][d]\n\n[d]: <https://example.com/" +
      "my file.pdf> \"T\""),
    refWrapBlocks: f.parseRichBlocks(
      "[docs][d]\n\n[d]:\n" +
      "  <https://example.com/my file.pdf>"),
    refLinks: f.extractEntryLinks(
      "[docs][d]\n\n[d]: <https://example.com/" +
      "my file.pdf> \"T\""),
    emptyLabel: toks(
      "[](<https://example.com/my file.pdf>)"),
    table: f.parseRichBlocks(
      "| A | B |\n|---|---|\n" +
      "| [docs](<https://example.com/a|b c>) | x |"),
    spoiler: toks(
      "||[docs](<https://example.com/my file.pdf>)||"),
    code: toks(
      "`[docs](<https://example.com/my file.pdf>)`"),
    escaped: toks(
      "\\[docs](<https://example.com/my file.pdf>)"),
    unsafe: toks("[docs](<javascript:alert(1) x>)"),
    cred: toks(
      "[docs](<https://user:pass@example.com/a b>)"),
    quote: toks("[docs](<https://example.com/a\"b c>)"),
    tab: toks("[docs](<https://example.com/a\tb>)"),
    newline: toks("[docs](<https://example.com/a\nb>)"),
    blankLine: toks(
      "[docs](<https://example.com/a\n\nb>)"),
    heading: f.parseRichBlocks(
      "## See [docs](<https://example.com/" +
      "my file.pdf>) now"),
    headingParen: f.parseRichBlocks(
      "## See [docs](<https://example.com/a)b c>) now"),
    links: f.extractEntryLinks(
      "[docs](<https://example.com/my file.pdf>)"),
    imgLinks: f.extractEntryLinks(
      "![alt](<https://example.com/my pic.png>)"),
    spoilerLinks: f.extractEntryLinks(
      "||[docs](<https://example.com/my file.pdf>)||"),
    codeLinks: f.extractEntryLinks(
      "`[docs](<https://example.com/my file.pdf>)`"),
    escapedLinks: f.extractEntryLinks(
      "\\[docs](<https://example.com/my file.pdf>)"),
    unsafeLinks: f.extractEntryLinks(
      "[docs](<javascript:alert(1) x>)"),
    credLinks: f.extractEntryLinks(
      "[docs](<https://user:pass@example.com/a b>)"),
    quoteLinks: f.extractEntryLinks(
      "[docs](<https://example.com/a\"b c>)"),
    speech: f.readAloudSpeechText(
      "[docs](<https://example.com/my file.pdf>) end"),
    speechEmpty: f.readAloudSpeechText(
      "[](<https://example.com/my file.pdf>)"),
    speechRef: f.readAloudSpeechText(
      "[docs][d]\n\n[d]: <https://example.com/" +
      "my file.pdf>"),
    speechSpoiler: f.readAloudSpeechText(
      "||[docs](<https://example.com/my file.pdf>)||"),
    file: FILE, pic: PIC
  };
});
console.log(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        both = json.loads(result.stdout)
        self.assertEqual(both[0], both[1],
                         "both UIs must agree")
        got = both[0]
        file_href = got.pop("file")
        pic_href = got.pop("pic")
        self.assertEqual(got["link"], [
            {"type": "link", "href": file_href,
             "children": [{"type": "text",
                           "text": "docs"}]},
            {"type": "text", "text": " end"}])
        self.assertEqual(got["linkTitle"], [
            {"type": "link", "href": file_href,
             "children": [{"type": "text",
                           "text": "docs"}],
             "title": "the title"}])
        self.assertEqual(got["linkParen"][0]["href"],
                         "https://example.com/a)b%20c")
        self.assertEqual(got["linkEntity"][0]["href"],
                         "https://example.com/a&b%20c")
        self.assertEqual(got["img"], [
            {"type": "image", "href": pic_href,
             "alt": "alt"}])
        self.assertEqual(got["linked"], [
            {"type": "linked-image", "href": file_href,
             "src": pic_href, "alt": "alt"}])
        self.assertEqual(len(got["refBlocks"]), 1)
        self.assertEqual(len(got["refWrapBlocks"]), 1)
        self.assertEqual(got["refLinks"], [
            {"href": file_href, "label": "docs"}])
        self.assertEqual(got["emptyLabel"], [
            {"type": "link", "href": file_href,
             "children": [{"type": "text",
                           "text": file_href}]}])
        self.assertEqual(got["table"][0]["rows"], [[
            "[docs](<https://example.com/a|b c>)", "x"]])
        self.assertEqual(got["spoiler"][0]["type"],
                         "spoiler")
        self.assertEqual(
            got["spoiler"][0]["children"][0]["href"],
            file_href)
        self.assertEqual(got["code"], [
            {"type": "code",
             "text": "[docs](<https://example.com/"
                     "my file.pdf>)"}])
        self.assertEqual(got["escaped"], [
            {"type": "text",
             "text": "[docs](<https://example.com/"
                     "my file.pdf>)"}])
        for key in ("unsafe", "cred"):
            self.assertFalse(
                any(t.get("type") in ("link", "image",
                                      "linked-image")
                    for t in got[key]), key)
        self.assertEqual(got["quote"][0]["href"],
                         "https://example.com/a%22b%20c")
        self.assertEqual(got["tab"][0]["href"],
                         "https://example.com/a%09b")
        self.assertEqual(got["newline"][0]["href"],
                         "https://example.com/a%0Ab")
        self.assertFalse(
            any(t.get("href") ==
                "https://example.com/a%0A%0Ab"
                for t in got["blankLine"]))
        self.assertEqual(got["heading"][0]["anchor"],
                         "see-docs-now")
        self.assertEqual(
            got["headingParen"][0]["anchor"],
            "see-docs-now")
        self.assertEqual(got["links"], [
            {"href": file_href, "label": "docs"}])
        self.assertEqual(got["imgLinks"], [
            {"href": pic_href, "label": "alt"}])
        for key in ("spoilerLinks", "codeLinks",
                    "escapedLinks", "unsafeLinks",
                    "credLinks"):
            self.assertEqual(got[key], [], key)
        self.assertEqual(got["quoteLinks"], [
            {"href": "https://example.com/a%22b%20c",
             "label": "docs"}])
        self.assertEqual(got["speech"], "docs end")
        self.assertEqual(
            got["speechEmpty"],
            "example.com/my%20file.pdf")
        self.assertEqual(got["speechRef"], "docs.")
        self.assertEqual(got["speechSpoiler"],
                         "Spoiler hidden.")


if __name__ == "__main__":
    unittest.main()
