"""Devon web plain-image mailto panel phantom.

Before: a plain image whose src was a mailto
(``![desk](mailto:a@example.com?subject=Hi)``)
rendered as plain "Image: desk" words and spoke
as an image in both UIs -- a mailto is not an
image file, exactly as a relative or data: src
degrades -- yet the links panel listed the
mailto under the alt text, offering a compose
link the reader was never shown. The HTML form
(``<img src="mailto:...">``) listed nothing, so
the panel also disagreed with itself. Audit227's
named residual.

After: the panel lists nothing for a plain-image
mailto in markdown, angle, title, reference,
collapsed, shortcut, table and quote forms,
matching render and speech; an escaped bang is
still a plain mail link and lists, a linked
image to a mailto still lists its destination,
and https/tel plain images list exactly as
before. Code and spoiler forms stay literal or
hidden.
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
class MailImgPanelTests(unittest.TestCase):
    def test_mail_img_panel_both_uis(self):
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
    imgMail: "![desk](mailto:a@example.com" +
      "?subject=Hi) end",
    imgMailPlain: "![desk](mailto:a@example.com) end",
    imgMailAngle: "![desk](<mailto:a@example.com" +
      "?subject=Hi>) end",
    imgMailTitle: "![desk](mailto:a@example.com" +
      " \"Write\") end",
    imgMailMulti: "![desk](mailto:a@example.com" +
      ";b@example.org?subject=Hi) end",
    imgMailNoAddr: "![desk](mailto:?subject=Hi%20there)" +
      " end",
    imgMailEmpty: "![](mailto:a@example.com) end",
    imgMailRef: "![desk][m]\n\n[m]: mailto:a@example.com" +
      "?subject=Hi",
    imgMailCollapsed: "![desk][]\n\n[desk]: " +
      "mailto:a@example.com",
    imgMailShortcut: "![desk]\n\n[desk]: " +
      "mailto:a@example.com",
    imgMailTable: "| a |\n|---|\n" +
      "| ![desk](mailto:a@example.com) |",
    imgMailQuote: "> ![desk](mailto:a@example.com) end",
    imgMailHtml: "<img src=\"mailto:a@example.com\"" +
      " alt=\"desk\"> end",
    imgMailJunk: "![desk](mailto:a@example.com" +
      "?x-custom=Hi) end",
    escBang: "\\![desk](mailto:a@example.com) end",
    linkedImg: "[![desk](https://example.com/a.png)]" +
      "(mailto:a@example.com) end",
    plainMail: "[desk](mailto:a@example.com" +
      "?subject=Hi) end",
    imgHttps: "![desk](https://example.com/a.png) end",
    imgTel: "![desk](tel:+15551234567) end",
    spoiler: "||![desk](mailto:a@example.com)|| shown",
    code: "`![desk](mailto:a@example.com)` code",
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    o[k] = {
      links: f.parseRichBlocks(cases[k])
        .reduce(function (acc, b) {
          if (b.text)
            links(f.parseRichInline(b.text), acc);
          (b.rows || []).forEach(function (r) {
            r.forEach(function (c) {
              links(f.parseRichInline(c), acc); });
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
        # A plain-image mailto is image words in
        # render and speech, so the panel lists
        # nothing for it in every form -- no
        # phantom compose link under the alt text.
        for key in ("imgMail", "imgMailPlain",
                    "imgMailAngle", "imgMailTitle",
                    "imgMailMulti", "imgMailNoAddr",
                    "imgMailEmpty", "imgMailRef",
                    "imgMailCollapsed",
                    "imgMailShortcut", "imgMailTable",
                    "imgMailQuote", "imgMailHtml",
                    "imgMailJunk"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["imgMail"]["speech"],
                         "Image: desk. end")
        self.assertEqual(o["imgMailEmpty"]["speech"],
                         "Image skipped. end")
        # An escaped bang is a plain mail link,
        # not an image: it links and lists.
        self.assertEqual(
            o["escBang"]["links"],
            ["link:mailto:a@example.com|desk"])
        self.assertEqual(
            o["escBang"]["panel"],
            ["mailto:a@example.com|desk"])
        # A linked image to a mailto and a plain
        # mail link still list their destination.
        self.assertEqual(
            o["linkedImg"]["links"],
            ["linked-image:mailto:a@example.com|desk"])
        self.assertEqual(
            o["linkedImg"]["panel"],
            ["mailto:a@example.com|desk"])
        self.assertEqual(
            o["plainMail"]["panel"],
            ["mailto:a@example.com?subject=Hi|desk"])
        # Https and tel plain images list exactly
        # as before.
        self.assertEqual(
            o["imgHttps"]["links"],
            ["image:https://example.com/a.png|desk"])
        self.assertEqual(
            o["imgHttps"]["panel"],
            ["https://example.com/a.png|desk"])
        self.assertEqual(
            o["imgTel"]["links"],
            ["link:tel:+15551234567|desk"])
        self.assertEqual(
            o["imgTel"]["panel"],
            ["tel:+15551234567|desk"])
        self.assertEqual(o["spoiler"]["links"], [])
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertEqual(o["code"]["links"], [])
        self.assertEqual(o["code"]["panel"], [])


if __name__ == "__main__":
    unittest.main()
