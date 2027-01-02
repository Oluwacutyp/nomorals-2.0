"""Devon web spoiler inside a link label, alt, or title.

Before: ``[||secret label||](https://example.com/x)``
rendered the hidden words as plain link text in both
UIs -- the tokenizer flattened a spoiler inside a link
label because there is no button to nest inside an
anchor. The same leak stood in an HTML anchor label,
an image alt (``![||secret alt||](...)`` showed the
words on the load button), a linked-image alt, and a
link title tooltip, even though the links panel and
read-aloud already hid them.

After: a spoiler inside a link label stays a spoiler
token (tap reveals without navigating; a second tap
on the revealed words follows the link), and alt and
title text mask spoiler spans as "Spoiler". Normal
labels, logical-or in a label, and spoilers outside
links are unchanged. Raw text is unmutated.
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
class SpoilerLinkLabelTests(unittest.TestCase):
    def test_spoiler_in_link_label_both_uis(self):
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
        # The reveal tap inside an anchor must not
        # navigate: both DOM renderers guard the click.
        for source in (JS, CONSOLE):
            self.assertTrue(
                'reveal.addEventListener("click", '
                'function (ev) {' in source,
                "spoiler reveal click must take the event")
            self.assertTrue(
                "ev.preventDefault();" in source,
                "spoiler reveal must not navigate")
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  const whole = "[||secret label||]" +
    "(https://example.com/x)";
  const part = "[see ||secret|| now]" +
    "(https://example.com/x)";
  const nested = "[||outer ||inner|| end||]" +
    "(https://example.com/x)";
  const innerLink = "[||see https://example.com/h||]" +
    "(https://example.com/x)";
  const html = '<a href="https://example.com/x">' +
    "||secret||</a>";
  const unsafe = '<a href="javascript:alert(1)">' +
    "||secret||</a> tail";
  const ref = "[||secret||][d]\n\n" +
    "[d]: https://example.com/d";
  const img = "![||secret alt||]" +
    "(https://example.com/i.png)";
  const imgPart = "![chart ||secret|| here]" +
    "(https://example.com/i.png)";
  const linkedImg = "[![||secret||]" +
    "(https://example.com/i.png)]" +
    "(https://example.com/d)";
  const title = '[x](https://example.com ' +
    '"||secret title||")';
  const htmlImg = '<img src="https://example.com/i.png"' +
    ' alt="||secret||">';
  const normal = "[plain label](https://example.com/x)";
  const logical = "[a || b](https://example.com/x)";
  const outside = "||secret|| " +
    "[label](https://example.com/x)";
  const refBlocks = f.parseRichBlocks(ref);
  return {
    whole: f.parseRichInline(whole),
    part: f.parseRichInline(part),
    nested: f.parseRichInline(nested),
    innerLink: f.parseRichInline(innerLink),
    html: f.parseRichInline(html),
    unsafe: f.parseRichInline(unsafe),
    refInline: f.parseRichInline(refBlocks[0].text),
    img: f.parseRichInline(img),
    imgPart: f.parseRichInline(imgPart),
    linkedImg: f.parseRichInline(linkedImg),
    title: f.parseRichInline(title),
    htmlImg: f.parseRichInline(htmlImg),
    normal: f.parseRichInline(normal),
    logical: f.parseRichInline(logical),
    outside: f.parseRichInline(outside),
    panel: f.extractEntryLinks(whole),
    speech: f.readAloudSpeechText(whole),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        r = results[0]
        spoiler = lambda text: {
            "type": "spoiler",
            "children": [{"type": "text", "text": text}]}
        self.assertEqual(r["whole"], [{
            "type": "link",
            "href": "https://example.com/x",
            "children": [spoiler("secret label")]}])
        self.assertEqual(r["part"], [{
            "type": "link",
            "href": "https://example.com/x",
            "children": [
                {"type": "text", "text": "see "},
                spoiler("secret"),
                {"type": "text", "text": " now"}]}])
        self.assertEqual(r["nested"], [{
            "type": "link",
            "href": "https://example.com/x",
            "children": [{
                "type": "spoiler",
                "children": [
                    {"type": "text", "text": "outer "},
                    spoiler("inner"),
                    {"type": "text", "text": " end"}]}]}])
        # No nested link token inside the label spoiler.
        self.assertEqual(r["innerLink"], [{
            "type": "link",
            "href": "https://example.com/x",
            "children": [spoiler(
                "see https://example.com/h")]}])
        self.assertEqual(r["html"], [{
            "type": "link",
            "href": "https://example.com/x",
            "children": [spoiler("secret")]}])
        self.assertEqual(r["unsafe"], [
            spoiler("secret"),
            {"type": "text", "text": " tail"}])
        self.assertEqual(r["refInline"], [{
            "type": "link",
            "href": "https://example.com/d",
            "children": [spoiler("secret")]}])
        self.assertEqual(r["img"], [{
            "type": "image",
            "href": "https://example.com/i.png",
            "alt": "Spoiler"}])
        self.assertEqual(r["imgPart"][0]["alt"],
                         "chart Spoiler here")
        self.assertEqual(r["linkedImg"][0]["type"],
                         "linked-image")
        self.assertEqual(r["linkedImg"][0]["alt"],
                         "Spoiler")
        self.assertEqual(r["title"][0]["title"], "Spoiler")
        self.assertEqual(r["htmlImg"], [{
            "type": "image",
            "href": "https://example.com/i.png",
            "alt": "Spoiler"}])
        self.assertEqual(r["normal"], [{
            "type": "link",
            "href": "https://example.com/x",
            "children": [
                {"type": "text", "text": "plain label"}]}])
        self.assertEqual(r["logical"], [{
            "type": "link",
            "href": "https://example.com/x",
            "children": [
                {"type": "text", "text": "a || b"}]}])
        self.assertEqual(r["outside"], [
            spoiler("secret"),
            {"type": "text", "text": " "},
            {"type": "link",
             "href": "https://example.com/x",
             "children": [
                 {"type": "text", "text": "label"}]}])
        self.assertNotIn("secret",
                         json.dumps(r["panel"]))
        self.assertNotIn("secret", r["speech"])


if __name__ == "__main__":
    unittest.main()
