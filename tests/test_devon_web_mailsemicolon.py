"""Devon web mailto semicolon recipients.

Before: semicolon-separated recipients
(``mailto:a@example.com;b@example.org``, the Outlook
form) never linked or listed in markdown, angle,
HTML, reference, table or linked-image form in
either UI, and the bare angle form split/minted the
second address. Audit217's named residual.

After: up to five recipients separated by commas,
semicolons or a mix link and list whole in both
UIs, normalised to the comma form in href, label
and speech so compose opens with every recipient.
A doubled, leading or trailing separator, a sixth
recipient, a junk recipient, bidi forms still refuse
whole; code and spoiler forms stay literal/hidden.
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
class MailSemicolonTests(unittest.TestCase):
    def test_mail_semicolon_both_uis(self):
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
  const img = "https://example.com/a.png";
  const cases = {
    semi: "[mail](mailto:a@example.com;b@example.org) end",
    semiHdr: "[mail](mailto:a@example.com;b@example.org?subject=Hi) end",
    mixed: "[mail](mailto:a@example.com,b@example.org;c@example.net) end",
    five: "[mail](mailto:a@example.com;b@example.org;c@example.net;d@example.io;e@example.dev) end",
    angle: "<mailto:a@example.com;b@example.org> end",
    angleHdr: "<mailto:a@example.com;b@example.org?subject=Hi> end",
    bareAngle: "<a@example.com;b@example.org> end",
    mdAngle: "[mail](<mailto:a@example.com;b@example.org>) end",
    html: '<a href="mailto:a@example.com;b@example.org">mail</a> end',
    ref: "[mail][id] end\n\n[id]: mailto:a@example.com;b@example.org",
    table: "| a |\n|---|\n| [mail](mailto:a@example.com;b@example.org) |",
    empty: "[](mailto:a@example.com;b@example.org) end",
    title: '[mail](mailto:a@example.com;b@example.org "Desk") end',
    linkedImg: "[![desk](" + img + ")](mailto:a@example.com;b@example.org) end",
    doubled: "[mail](mailto:a@example.com;;b@example.org) end",
    semiComma: "[mail](mailto:a@example.com;,b@example.org) end",
    trailing: "[mail](mailto:a@example.com;b@example.org;) end",
    leading: "[mail](mailto:;a@example.com;b@example.org) end",
    six: "[mail](mailto:a@example.com;b@example.org;c@example.net;d@example.io;e@example.dev;f@example.app) end",
    junk: "[mail](mailto:a@example.com;banana) end",
    bidi: "[mail](mailto:a@example.com;b@example.org?subject=Hi\u202ethere) end",
    spoiler: "||[mail](mailto:a@example.com;b@example.org)|| shown",
    code: "`[mail](mailto:a@example.com;b@example.org)` code",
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
        pair = "mailto:a@example.com,b@example.org"
        pair_label = "a@example.com,b@example.org"
        for key in ("semi", "html", "ref", "title",
                    "table", "mdAngle"):
            self.assertEqual(o[key]["links"],
                             ["link:" + pair + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [pair + "|mail"], key)
        hdr = pair + "?subject=Hi"
        self.assertEqual(o["semiHdr"]["links"],
                         ["link:" + hdr + "|mail"])
        self.assertEqual(o["semiHdr"]["panel"],
                         [hdr + "|mail"])
        mixed = ("mailto:a@example.com,b@example.org"
                 ",c@example.net")
        self.assertEqual(o["mixed"]["links"],
                         ["link:" + mixed + "|mail"])
        self.assertEqual(o["mixed"]["panel"],
                         [mixed + "|mail"])
        five = ("mailto:a@example.com,b@example.org,"
                "c@example.net,d@example.io,"
                "e@example.dev")
        self.assertEqual(o["five"]["links"],
                         ["link:" + five + "|mail"])
        self.assertEqual(o["five"]["panel"],
                         [five + "|mail"])
        for key in ("angle", "bareAngle"):
            self.assertEqual(
                o[key]["links"],
                ["link:" + pair + "|" + pair_label], key)
            self.assertEqual(
                o[key]["panel"],
                [pair + "|" + pair_label], key)
            self.assertIn(pair_label,
                          o[key]["speech"], key)
            self.assertNotIn(";", o[key]["speech"], key)
        self.assertEqual(
            o["angleHdr"]["links"],
            ["link:" + hdr + "|" + pair_label])
        self.assertEqual(
            o["angleHdr"]["panel"],
            [hdr + "|" + pair_label])
        self.assertIn("subject Hi",
                      o["angleHdr"]["speech"])
        self.assertEqual(
            o["empty"]["links"],
            ["link:" + pair + "|" + pair_label])
        self.assertEqual(
            o["empty"]["panel"],
            [pair + "|" + pair_label])
        self.assertIn(pair_label, o["empty"]["speech"])
        self.assertEqual(
            o["linkedImg"]["links"],
            ["linked-image:" + pair + "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [pair + "|desk"])
        for key in ("doubled", "semiComma",
                    "trailing", "leading", "six",
                    "junk", "bidi", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
