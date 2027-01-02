"""Devon web linked-image mailto destinations.

Before: a linked image whose destination is a
mailto (``[![desk](img)](mailto:a@example.com)``,
the badge/banner a reader taps to write) degraded
to the plain image in both UIs and the links panel
listed the image file instead of the mail, in
markdown, angle, HTML, reference and table form.
The http and tel destinations did all of it.

After: a linked-image mailto (addressed, header,
multi-recipient and no-address forms) links and
lists whole in both UIs; a junk or bare mailto
still degrades to the image alone; code and
spoiler-hidden forms stay literal or hidden.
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
class MailLinkedImgTests(unittest.TestCase):
    def test_mail_linkedimg_both_uis(self):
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
                return c.text || ""; }).join("")) +
          (t.src ? "|src=" + t.src : ""));
      if (t.children) links(t.children, acc);
    });
    return acc;
  }
  const img = "https://example.com/a.png";
  const li = function (dest) {
    return "[![desk](" + img + ")](" + dest +
      ") end"; };
  const cases = {
    mail: li("mailto:a@example.com?subject=Hi"),
    noAddr: li("mailto:?subject=Hi"),
    multi: li("mailto:a@example.com," +
      "b@example.org?subject=Hi"),
    angle: li("<mailto:a@example.com>"),
    title: li('mailto:a@example.com "Desk"'),
    html: '<a href="mailto:a@example.com' +
      '?subject=Hi"><img src="' + img +
      '" alt="desk"></a> end',
    ref: "[![desk](" + img + ")][id] end\n\n" +
      "[id]: mailto:a@example.com",
    table: "| a |\n|---|\n| [![desk](" + img +
      ")](mailto:a@example.com) |",
    http: li("https://example.com/x"),
    junk: li("mailto:a@example.com?x=1"),
    bare: li("mailto:"),
    spoiler: "||" + li("mailto:a@example.com") +
      "|| shown",
    code: "`" + li("mailto:a@example.com") +
      "` code",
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
        img = "https://example.com/a.png"
        mail = "mailto:a@example.com?subject=Hi"
        for key in ("mail", "html"):
            self.assertEqual(
                o[key]["links"],
                ["linked-image:" + mail +
                 "|desk|src=" + img], key)
            self.assertEqual(o[key]["panel"],
                             [mail + "|desk"], key)
        noaddr = "mailto:?subject=Hi"
        self.assertEqual(
            o["noAddr"]["links"],
            ["linked-image:" + noaddr +
             "|desk|src=" + img])
        self.assertEqual(o["noAddr"]["panel"],
                         [noaddr + "|desk"])
        multi = ("mailto:a@example.com,"
                 "b@example.org?subject=Hi")
        self.assertEqual(
            o["multi"]["links"],
            ["linked-image:" + multi +
             "|desk|src=" + img])
        self.assertEqual(o["multi"]["panel"],
                         [multi + "|desk"])
        plain = "mailto:a@example.com"
        for key in ("angle", "title", "ref", "table"):
            self.assertEqual(
                o[key]["links"],
                ["linked-image:" + plain +
                 "|desk|src=" + img], key)
            self.assertEqual(o[key]["panel"],
                             [plain + "|desk"], key)
        self.assertEqual(
            o["http"]["links"],
            ["linked-image:https://example.com/x" +
             "|desk|src=" + img])
        for key in ("junk", "bare"):
            self.assertEqual(
                o[key]["links"],
                ["image:" + img + "|desk"], key)
            self.assertEqual(o[key]["panel"],
                             [img + "|desk"], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("mailto",
                         o["spoiler"]["speech"])
        self.assertEqual(o["code"]["links"], [])
        self.assertEqual(o["code"]["panel"], [])


if __name__ == "__main__":
    unittest.main()
