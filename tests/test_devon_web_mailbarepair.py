"""Devon web bare recipient-list autolink.

Before: a bare recipient list pasted from a mail
client (``a@example.com;b@example.org``, the
Outlook form, or the comma form) autolinked as
two single mails in render and panel, so tapping
either opened compose to only one recipient.
Audit224's named residual. The mailto form of
the same list has linked whole since audit211.

After: a bare list of up to five addresses joined
by comma/semicolon (bounded spaces after the
separator) links and lists whole, href
normalised to commas, label as authored, in both
UIs. A junk, doubled or trailing separator, a
space before the separator, four spaces after
it, and a sixth address stay outside the whole
link; code and spoiler forms stay literal/hidden.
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
class MailBarePairTests(unittest.TestCase):
    def test_mail_bare_pair_both_uis(self):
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
    semi: "mail a@example.com;b@example.org end",
    semiSpace: "mail a@example.com; b@example.org end",
    comma: "mail a@example.com,b@example.org end",
    commaSpace: "mail a@example.com, b@example.org end",
    triple: "mail a@example.com;b@example.org;c@example.net end",
    mixed: "mail a@example.com, b@example.org;c@example.net end",
    five: "mail a@example.com;b@example.org;c@example.net;d@example.io;e@example.co end",
    six: "mail a@example.com;b@example.org;c@example.net;d@example.io;e@example.co;f@example.dev end",
    sentence: "Mail a@example.com;b@example.org. Thanks",
    proseComma: "mail a@example.com;b@example.org, and thanks",
    table: "| a |\n|---|\n| a@example.com;b@example.org |",
    strong: "**a@example.com;b@example.org** end",
    junkSecond: "mail a@example.com;banana end",
    doubled: "mail a@example.com;;b@example.org end",
    trailing: "mail a@example.com; end",
    spaceBefore: "mail a@example.com ; b@example.org end",
    fourSpaces: "mail a@example.com;    b@example.org end",
    single: "mail a@example.com end",
    spoiler: "||a@example.com;b@example.org|| shown",
    code: "`a@example.com;b@example.org` code",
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
        for key, label in (
                ("semi", "a@example.com;b@example.org"),
                ("semiSpace",
                 "a@example.com; b@example.org"),
                ("comma", "a@example.com,b@example.org"),
                ("commaSpace",
                 "a@example.com, b@example.org"),
                ("sentence",
                 "a@example.com;b@example.org"),
                ("proseComma",
                 "a@example.com;b@example.org"),
                ("table", "a@example.com;b@example.org"),
                ("strong", "a@example.com;b@example.org")):
            self.assertEqual(
                o[key]["links"],
                ["link:" + pair + "|" + label], key)
            self.assertEqual(
                o[key]["panel"],
                [pair + "|" + label], key)
        self.assertIn("a@example.com", o["semi"]["speech"])
        self.assertIn("b@example.org", o["semi"]["speech"])
        triple = ("mailto:a@example.com,b@example.org,"
                  "c@example.net")
        self.assertEqual(
            o["triple"]["links"],
            ["link:" + triple +
             "|a@example.com;b@example.org;"
             "c@example.net"])
        self.assertEqual(
            o["triple"]["panel"],
            [triple + "|a@example.com;b@example.org;"
             "c@example.net"])
        self.assertEqual(
            o["mixed"]["links"],
            ["link:" + triple +
             "|a@example.com, b@example.org;"
             "c@example.net"])
        five = ("mailto:a@example.com,b@example.org,"
                "c@example.net,d@example.io,"
                "e@example.co")
        self.assertEqual(len(o["five"]["links"]), 1)
        self.assertTrue(
            o["five"]["links"][0].startswith(
                "link:" + five + "|"))
        self.assertEqual(len(o["five"]["panel"]), 1)
        # Sixth address stays outside the whole link
        # and lists as its own single mail.
        self.assertEqual(len(o["six"]["links"]), 2)
        self.assertTrue(
            o["six"]["links"][0].startswith(
                "link:" + five + "|"))
        self.assertEqual(
            o["six"]["links"][1],
            "link:mailto:f@example.dev|f@example.dev")
        self.assertEqual(len(o["six"]["panel"]), 2)
        single = "link:mailto:a@example.com|a@example.com"
        for key in ("junkSecond", "trailing",
                    "single"):
            self.assertEqual(o[key]["links"], [single],
                             key)
            self.assertEqual(
                o[key]["panel"],
                ["mailto:a@example.com|a@example.com"],
                key)
        # Doubled separator, space before it, and
        # four spaces after it do not join the pair:
        # two singles, as before.
        for key in ("doubled", "spaceBefore",
                    "fourSpaces"):
            self.assertEqual(
                o[key]["links"],
                [single,
                 "link:mailto:b@example.org|"
                 "b@example.org"], key)
            self.assertEqual(len(o[key]["panel"]), 2,
                             key)
        self.assertEqual(o["code"]["links"], [])
        self.assertEqual(o["code"]["panel"], [])
        # Spoiler renders the whole link hidden;
        # panel and speech never reveal it.
        self.assertEqual(
            o["spoiler"]["links"],
            ["link:" + pair +
             "|a@example.com;b@example.org"])
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
