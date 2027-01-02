"""Devon web mailto multi-recipient destinations.

Before: a mailto naming two recipients
(``[mail](mailto:a@example.com,b@example.org)``, the
RFC 6068 form a team contact button uses) never linked
or listed in markdown, HTML or table form; the angle
form linked only the second recipient and the panel
listed two separate single mails; a reference
definition minted the second address as a bare email
and dropped the subject. The single-recipient and
header forms did all of it (audit210).

After: up to five comma-separated recipients link,
list and speak whole in both UIs, headers riding
behind them; a junk recipient, a doubled comma or a
sixth recipient refuses whole (no tail mint); code
and spoiler-hidden forms stay literal or hidden.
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
class MailMultiTests(unittest.TestCase):
    def test_mail_multi_both_uis(self):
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
    multi:
      "[mail](mailto:a@example.com,b@example.org) end",
    multiSubj: "[mail](mailto:a@example.com," +
      "b@example.org?subject=Hi%20there) end",
    three: "[mail](mailto:a@example.com," +
      "b@example.org,c@example.net?cc=d@example.io) end",
    angle: "<mailto:a@example.com,b@example.org" +
      "?subject=Hi> end",
    bareAngle: "<a@example.com,b@example.org> end",
    mdAngle: "[mail](<mailto:a@example.com," +
      "b@example.org>) end",
    html: '<a href="mailto:a@example.com,' +
      'b@example.org?subject=Hi">mail</a> end',
    ref: "[mail][id] end\n\n" +
      "[id]: mailto:a@example.com,b@example.org" +
      "?subject=Hi",
    empty:
      "[](mailto:a@example.com,b@example.org) end",
    title: '[mail](mailto:a@example.com,' +
      'b@example.org "Desk") end',
    table: "| a |\n|---|\n" +
      "| [mail](mailto:a@example.com," +
      "b@example.org) |",
    plain: "[mail](mailto:a@example.com) end",
    badTail:
      "[mail](mailto:a@example.com,notanaddr) end",
    badDouble: "[mail](mailto:a@example.com,," +
      "b@example.org) end",
    badSix: "[mail](mailto:a@example.com," +
      "b@example.org,c@example.net,d@example.io," +
      "e@example.com,f@example.org) end",
    spoiler: "||[mail](mailto:a@example.com," +
      "b@example.org)|| shown",
    code: "`[mail](mailto:a@example.com," +
      "b@example.org)` code",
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
        multi = "mailto:a@example.com,b@example.org"
        for key in ("multi", "mdAngle", "title",
                    "table"):
            self.assertEqual(o[key]["links"],
                             ["link:" + multi + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [multi + "|mail"], key)
        subj = multi + "?subject=Hi%20there"
        self.assertEqual(o["multiSubj"]["links"],
                         ["link:" + subj + "|mail"])
        self.assertEqual(o["multiSubj"]["panel"],
                         [subj + "|mail"])
        three = ("mailto:a@example.com,b@example.org,"
                 "c@example.net?cc=d@example.io")
        self.assertEqual(o["three"]["links"],
                         ["link:" + three + "|mail"])
        self.assertEqual(o["three"]["panel"],
                         [three + "|mail"])
        angle = multi + "?subject=Hi"
        self.assertEqual(o["angle"]["links"], [
            "link:" + angle +
            "|a@example.com,b@example.org"])
        self.assertEqual(o["angle"]["panel"], [
            angle + "|a@example.com,b@example.org"])
        self.assertIn("a@example.com", o["angle"]["speech"])
        self.assertIn("b@example.org", o["angle"]["speech"])
        self.assertIn("Hi", o["angle"]["speech"])
        self.assertNotIn("subject=",
                         o["angle"]["speech"])
        self.assertEqual(o["bareAngle"]["links"], [
            "link:" + multi +
            "|a@example.com,b@example.org"])
        self.assertEqual(o["bareAngle"]["panel"], [
            multi + "|a@example.com,b@example.org"])
        for key in ("html", "ref"):
            self.assertEqual(o[key]["links"],
                             ["link:" + angle + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [angle + "|mail"], key)
        self.assertNotIn("[id]:", o["ref"]["speech"])
        self.assertEqual(o["empty"]["links"], [
            "link:" + multi +
            "|a@example.com,b@example.org"])
        self.assertEqual(o["empty"]["panel"], [
            multi + "|a@example.com,b@example.org"])
        plain = "mailto:a@example.com"
        self.assertEqual(o["plain"]["links"],
                         ["link:" + plain + "|mail"])
        self.assertEqual(o["plain"]["panel"],
                         [plain + "|mail"])
        for key in ("badTail", "badDouble", "badSix",
                    "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
