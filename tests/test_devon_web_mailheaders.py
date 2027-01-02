"""Devon web mailto header parameters.

Before: a prefilled-email destination carrying headers
(``[mail](mailto:a@example.com?subject=Hi%20there)``,
the form every contact button uses) never linked or
listed in any form -- markdown, angle, HTML, reference
and table forms rendered as literal words, the
reference definition itself showed raw, an angle form
listed the bare address with the subject silently
dropped, and read-aloud spoke the raw query; the bare
mailto and sms ``?&body=`` forms did all of it.

After: mailto subject/body/cc/bcc/to headers link,
list and speak in both UIs under a tight grammar
(percent-encoded values, a ``%0A`` break allowed in
the body only, never as a smuggled extra header);
unknown headers still refuse; code and spoiler-hidden forms stay
literal or hidden.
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
class MailHeadersTests(unittest.TestCase):
    def test_mail_headers_both_uis(self):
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
    subject:
      "[mail](mailto:a@example.com?subject=Hi%20there) end",
    subjBody: "[mail](mailto:a@example.com" +
      "?subject=Hi&body=Line%20one) end",
    cc: "[mail](mailto:a@example.com" +
      "?cc=c@example.org&subject=Hi) end",
    angle: "<mailto:a@example.com?subject=Hi%20there> end",
    mdAngle:
      "[mail](<mailto:a@example.com?subject=Hi>) end",
    html: '<a href="mailto:a@example.com' +
      '?subject=Hi%20there">mail</a> end',
    htmlAmp: '<a href="mailto:a@example.com' +
      '?subject=Hi&amp;body=Yo">mail</a> end',
    ref: "[mail][id] end\n\n" +
      "[id]: mailto:a@example.com?subject=Hi%20there",
    empty: "[](mailto:a@example.com?subject=Hi) end",
    title: '[mail](mailto:a@example.com?subject=Hi' +
      ' "Desk") end',
    table: "| a |\n|---|\n" +
      "| [mail](mailto:a@example.com?subject=Hi) |",
    bodyBreak:
      "[mail](mailto:a@example.com?body=One%0ATwo) end",
    plain: "[mail](mailto:a@example.com) end",
    badHeader:
      "[mail](mailto:a@example.com?x-custom=1) end",
    injSubject: "[mail](mailto:a@example.com" +
      "?subject=Hi%0ABcc:%20evil@example.org) end",
    multi:
      "[mail](mailto:a@example.com,b@example.org) end",
    noAddr: "[share](mailto:?subject=Hi) end",
    spoiler:
      "||[mail](mailto:a@example.com?subject=Hi)|| shown",
    code: "`[mail](mailto:a@example.com?subject=Hi)` code",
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
        subj = "mailto:a@example.com?subject=Hi%20there"
        for key in ("subject", "html", "ref"):
            self.assertEqual(o[key]["links"],
                             ["link:" + subj + "|mail"], key)
            self.assertEqual(o[key]["panel"],
                             [subj + "|mail"], key)
        both_h = ("mailto:a@example.com"
                  "?subject=Hi&body=Line%20one")
        self.assertEqual(o["subjBody"]["links"],
                         ["link:" + both_h + "|mail"])
        self.assertEqual(o["subjBody"]["panel"],
                         [both_h + "|mail"])
        cc = ("mailto:a@example.com"
              "?cc=c@example.org&subject=Hi")
        self.assertEqual(o["cc"]["links"],
                         ["link:" + cc + "|mail"])
        self.assertEqual(o["cc"]["panel"], [cc + "|mail"])
        self.assertEqual(o["angle"]["links"], [
            "link:" + subj + "|a@example.com"])
        self.assertEqual(o["angle"]["panel"], [
            subj + "|a@example.com"])
        self.assertIn("a@example.com",
                      o["angle"]["speech"])
        self.assertIn("Hi there", o["angle"]["speech"])
        self.assertNotIn("%20", o["angle"]["speech"])
        self.assertNotIn("subject=",
                         o["angle"]["speech"])
        hi = "mailto:a@example.com?subject=Hi"
        for key in ("mdAngle", "title", "table"):
            self.assertEqual(o[key]["links"],
                             ["link:" + hi + "|mail"], key)
            self.assertEqual(o[key]["panel"],
                             [hi + "|mail"], key)
        amp = "mailto:a@example.com?subject=Hi&body=Yo"
        self.assertEqual(o["htmlAmp"]["links"],
                         ["link:" + amp + "|mail"])
        self.assertEqual(o["htmlAmp"]["panel"],
                         [amp + "|mail"])
        self.assertEqual(o["empty"]["links"], [
            "link:" + hi + "|a@example.com"])
        self.assertEqual(o["empty"]["panel"], [
            hi + "|a@example.com"])
        self.assertIn("a@example.com",
                      o["empty"]["speech"])
        self.assertNotIn("subject=",
                         o["empty"]["speech"])
        brk = "mailto:a@example.com?body=One%0ATwo"
        self.assertEqual(o["bodyBreak"]["links"],
                         ["link:" + brk + "|mail"])
        self.assertEqual(o["bodyBreak"]["panel"],
                         [brk + "|mail"])
        plain = "mailto:a@example.com"
        self.assertEqual(o["plain"]["links"],
                         ["link:" + plain + "|mail"])
        self.assertEqual(o["plain"]["panel"],
                         [plain + "|mail"])
        multi = "mailto:a@example.com,b@example.org"
        self.assertEqual(o["multi"]["links"],
                         ["link:" + multi + "|mail"])
        self.assertEqual(o["multi"]["panel"],
                         [multi + "|mail"])
        noaddr = "mailto:?subject=Hi"
        self.assertEqual(o["noAddr"]["links"],
                         ["link:" + noaddr + "|share"])
        self.assertEqual(o["noAddr"]["panel"],
                         [noaddr + "|share"])
        for key in ("badHeader", "injSubject",
                    "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])
