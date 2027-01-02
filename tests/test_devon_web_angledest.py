"""Devon web angle-autolink and HTML destinations.

Before: an escaped punctuation mark inside an angle
autolink (``<https://example.com/a\\)b>``) or an HTML
href/src listed in the links panel but rendered as
literal words; ``a\\<b`` listed truncated and spoke
"<link"; ``<mailto:user@example.com>`` never linked
and a markdown mailto link never listed, though bare,
angle-email and HTML mailto forms did both. A
credentialed angle autolink with an escaped paren
leaked its tail as a mailto link in render and panel,
and speech spoke the password whole.

After: escaped marks ride angle-autolink and HTML
destinations whole in both UIs, render, panel and
speech agreeing; mailto links and lists in every
form; a credentialed destination stands literal,
mints no email tail, and its password never lists
or speaks. Code, spoiler-hidden and escaped forms
stay literal or hidden.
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
    def test_angle_and_html_destinations_both_uis(self):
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
    angleEsc: "<https://example.com/a\\)b> end",
    angleEscLt: "<https://example.com/a\\<b> end",
    angleEscGt: "<https://example.com/a\\>b> end",
    angleMailto: "<mailto:user@example.com> end",
    angleMailtoEsc: "<mailto:user\\@example.com> end",
    mdMailto: "[mail](mailto:user@example.com) end",
    refMailto: "[mail][id]\n\n[id]:" +
      " mailto:user@example.com",
    htmlEsc: '<a href="https://example.com/a\\)b">' +
      "docs</a> end",
    htmlEscQuote: '<a href="https://example.com/a' +
      '\\"b">docs</a> end',
    htmlEscLt: '<a href="https://example.com/a' +
      '\\<b">docs</a> end',
    htmlImgEsc: '<img src="https://example.com/a' +
      '\\)b.png" alt="pic"> end',
    htmlMailtoEsc: '<a href="mailto:user\\@' +
      'example.com">mail</a> end',
    angleCred: "<https://user:pass@example.com/x> end",
    angleCredEsc: "<https://user:pa\\)ss@" +
      "example.com/x> end",
    htmlCredEmpty: '<a href="https://user:pass@' +
      'example.com/x"></a> end',
    mdCredEmpty: "[](https://user:pass@" +
      "example.com/x) end",
    spoiler: "||<https://example.com/a\\)b>|| shown",
    code: "`<https://example.com/a\\)b>` code",
    escaped: "\\<https://example.com/a\\)b> end",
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
        self.assertEqual(o["angleEsc"]["links"], [
            "link:https://example.com/a)b|"
            "https://example.com/a)b"])
        self.assertEqual(o["angleEsc"]["panel"], [
            "https://example.com/a)b|"
            "https://example.com/a)b"])
        self.assertIn("example.com/a)b",
                      o["angleEsc"]["speech"])
        self.assertEqual(o["angleEscLt"]["links"], [
            "link:https://example.com/a%3Cb|"
            "https://example.com/a%3Cb"])
        self.assertEqual(o["angleEscLt"]["panel"], [
            "https://example.com/a%3Cb|"
            "https://example.com/a%3Cb"])
        self.assertIn("example.com/a%3Cb",
                      o["angleEscLt"]["speech"])
        self.assertEqual(o["angleEscGt"]["links"], [
            "link:https://example.com/a%3Eb|"
            "https://example.com/a%3Eb"])
        self.assertEqual(o["angleEscGt"]["panel"], [
            "https://example.com/a%3Eb|"
            "https://example.com/a%3Eb"])
        for key in ("angleMailto", "angleMailtoEsc"):
            self.assertEqual(o[key]["links"], [
                "link:mailto:user@example.com|"
                "user@example.com"], key)
            self.assertEqual(o[key]["panel"], [
                "mailto:user@example.com|"
                "user@example.com"], key)
            self.assertIn("user@example.com",
                          o[key]["speech"], key)
        for key in ("mdMailto", "refMailto"):
            self.assertEqual(o[key]["links"], [
                "link:mailto:user@example.com|mail"],
                key)
            self.assertEqual(o[key]["panel"], [
                "mailto:user@example.com|mail"], key)
        self.assertEqual(o["htmlEsc"]["links"], [
            "link:https://example.com/a)b|docs"])
        self.assertEqual(o["htmlEsc"]["panel"], [
            "https://example.com/a)b|docs"])
        self.assertEqual(o["htmlEscQuote"]["links"], [
            "link:https://example.com/a%22b|docs"])
        self.assertEqual(o["htmlEscQuote"]["panel"], [
            "https://example.com/a%22b|docs"])
        self.assertEqual(o["htmlEscLt"]["links"], [
            "link:https://example.com/a%3Cb|docs"])
        self.assertEqual(o["htmlEscLt"]["panel"], [
            "https://example.com/a%3Cb|docs"])
        self.assertEqual(o["htmlImgEsc"]["links"], [
            "image:https://example.com/a)b.png|pic"])
        self.assertEqual(o["htmlImgEsc"]["panel"], [
            "https://example.com/a)b.png|pic"])
        self.assertEqual(o["htmlMailtoEsc"]["links"], [
            "link:mailto:user@example.com|mail"])
        self.assertEqual(o["htmlMailtoEsc"]["panel"], [
            "mailto:user@example.com|mail"])
        for key in ("angleCred", "angleCredEsc",
                    "htmlCredEmpty", "mdCredEmpty"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
            self.assertNotIn("pass", o[key]["speech"],
                             key)
            self.assertNotIn("pa)ss", o[key]["speech"],
                             key)
            self.assertNotIn("ss@example",
                             o[key]["speech"], key)
        self.assertIn("example.com",
                      o["angleCred"]["speech"])
        self.assertIn("example.com",
                      o["angleCredEsc"]["speech"])
        for key in ("code", "escaped"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        # Inside a spoiler the link waits behind the
        # reveal: panel and speech never reveal it.
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
