"""Devon web mailto no-address destinations.

Before: a share-by-email destination naming no
recipient (``[share](mailto:?subject=Hi%20there)``,
the RFC 6068 form a share button uses so the reader
picks who it goes to) never linked or listed in
markdown, angle, HTML, reference or table form; the
reference definition showed raw and an empty label
spoke the raw query. The addressed and header forms
did all of it (audit210/211).

After: a no-address mailto carrying bounded headers
links, lists and speaks whole in both UIs, showing
the subject words (or the ``to`` recipient, else
"email") where a label is needed; a bare ``mailto:``
or ``mailto:?``, an unknown header and a smuggled
``%0A`` subject refuse whole; code and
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
class MailNoAddrTests(unittest.TestCase):
    def test_mail_noaddr_both_uis(self):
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
    noAddr: "[share](mailto:?subject=Hi%20there" +
      "&body=Yo) end",
    noAddrTo: "[share](mailto:?to=a@example.com" +
      "&subject=Hi) end",
    angle: "<mailto:?subject=Hi%20there> end",
    angleTo: "<mailto:?to=a@example.com> end",
    mdAngle: "[share](<mailto:?subject=Hi>) end",
    html: '<a href="mailto:?subject=Hi">share</a> end',
    htmlAmp: '<a href="mailto:?subject=Hi&amp;' +
      'body=Yo">share</a> end',
    htmlEmpty:
      '<a href="mailto:?subject=Hi%20there"></a> end',
    ref: "[share][id] end\n\n" +
      "[id]: mailto:?subject=Hi",
    empty: "[](mailto:?subject=Hi%20there) end",
    emptyBody: "[](mailto:?body=Yo) end",
    title: '[share](mailto:?subject=Hi "Desk") end',
    table: "| a |\n|---|\n" +
      "| [share](mailto:?subject=Hi) |",
    plain: "[mail](mailto:a@example.com" +
      "?subject=Hi) end",
    bare: "[share](mailto:) end",
    bareQ: "[share](mailto:?) end",
    unknown: "[share](mailto:?subject=Hi&x=1) end",
    smuggle: "[share](mailto:?subject=Hi%0ABcc:" +
      "%20evil@example.com) end",
    spoiler: "||[share](mailto:?subject=Hi)|| shown",
    code: "`[share](mailto:?subject=Hi)` code",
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
        full = "mailto:?subject=Hi%20there&body=Yo"
        self.assertEqual(o["noAddr"]["links"],
                         ["link:" + full + "|share"])
        self.assertEqual(o["noAddr"]["panel"],
                         [full + "|share"])
        to = "mailto:?to=a@example.com&subject=Hi"
        self.assertEqual(o["noAddrTo"]["links"],
                         ["link:" + to + "|share"])
        self.assertEqual(o["noAddrTo"]["panel"],
                         [to + "|share"])
        subj = "mailto:?subject=Hi"
        for key in ("mdAngle", "html", "ref", "title",
                    "table"):
            self.assertEqual(o[key]["links"],
                             ["link:" + subj + "|share"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [subj + "|share"], key)
        amp = "mailto:?subject=Hi&body=Yo"
        self.assertEqual(o["htmlAmp"]["links"],
                         ["link:" + amp + "|share"])
        self.assertEqual(o["htmlAmp"]["panel"],
                         [amp + "|share"])
        angle = "mailto:?subject=Hi%20there"
        self.assertEqual(o["angle"]["links"],
                         ["link:" + angle + "|Hi there"])
        self.assertEqual(o["angle"]["panel"],
                         [angle + "|Hi there"])
        self.assertIn("Hi there", o["angle"]["speech"])
        self.assertNotIn("subject=",
                         o["angle"]["speech"])
        angle_to = "mailto:?to=a@example.com"
        self.assertEqual(o["angleTo"]["links"],
                         ["link:" + angle_to +
                          "|a@example.com"])
        self.assertEqual(o["angleTo"]["panel"],
                         [angle_to + "|a@example.com"])
        self.assertIn("a@example.com",
                      o["angleTo"]["speech"])
        for key in ("empty", "htmlEmpty"):
            self.assertEqual(o[key]["links"],
                             ["link:" + angle +
                              "|Hi there"], key)
            self.assertEqual(o[key]["panel"],
                             [angle + "|Hi there"], key)
            self.assertIn("Hi there",
                          o[key]["speech"], key)
            self.assertNotIn("subject=",
                             o[key]["speech"], key)
        body = "mailto:?body=Yo"
        self.assertEqual(o["emptyBody"]["links"],
                         ["link:" + body + "|email"])
        self.assertEqual(o["emptyBody"]["panel"],
                         [body + "|email"])
        plain = "mailto:a@example.com?subject=Hi"
        self.assertEqual(o["plain"]["links"],
                         ["link:" + plain + "|mail"])
        self.assertEqual(o["plain"]["panel"],
                         [plain + "|mail"])
        self.assertNotIn("[id]:", o["ref"]["speech"])
        for key in ("bare", "bareQ", "unknown",
                    "smuggle", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("subject",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
