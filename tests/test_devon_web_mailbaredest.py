"""Devon web mailto bare-destination space lists.

Before: ``[mail](mailto:a@example.com; b@example.org)``
(the mail-client paste form without angle brackets)
never linked whole; the destination ended at the
space and only the second address minted as a bare
autolink, so compose/panel named one recipient the
author never singled out. Audit221's named residual.
The same held for comma/tab, cc/to header lists,
title, empty-label, linked-image, table and bare
reference-definition forms.

After: bare destinations carrying a recipient (or
cc/to) separator plus spaces/tabs link/list/speak
whole in both UIs, normalised to the comma form,
capped at five. Four spaces, a space before the
separator, a trailing separator, a sixth or junk
recipient and bidi forms refuse whole with no tail
mint; code and spoiler forms stay literal/hidden.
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
class MailBareDestTests(unittest.TestCase):
    def test_mail_baredest_both_uis(self):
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
    semi: "[mail](mailto:a@example.com; b@example.org) end",
    comma: "[mail](mailto:a@example.com, b@example.org) end",
    tab: "[mail](mailto:a@example.com;\tb@example.org) end",
    twoSpaces: "[mail](mailto:a@example.com;  b@example.org) end",
    mixed: "[mail](mailto:a@example.com, b@example.org;c@example.net) end",
    five: "[mail](mailto:a@example.com; b@example.org; c@example.net; d@example.io; e@example.dev) end",
    hdr: "[mail](mailto:a@example.com; b@example.org?subject=Hi) end",
    cc: "[mail](mailto:a@example.com?cc=b@example.org; c@example.net) end",
    toEmpty: "[](mailto:?to=b@example.org; c@example.net) end",
    empty: "[](mailto:a@example.com; b@example.org) end",
    title: '[mail](mailto:a@example.com; b@example.org "Desk") end',
    linkedImg: "[![desk](" + img + ")](mailto:a@example.com; b@example.org) end",
    table: "| a |\n|---|\n| [mail](mailto:a@example.com; b@example.org) |",
    ref: "[mail][id] end\n\n[id]: mailto:a@example.com; b@example.org",
    refTitle: '[mail][id] end\n\n[id]: mailto:a@example.com; b@example.org "Desk"',
    fourSpaces: "[mail](mailto:a@example.com;    b@example.org) end",
    spaceBefore: "[mail](mailto:a@example.com ;b@example.org) end",
    trailing: "[mail](mailto:a@example.com; b@example.org; ) end",
    six: "[mail](mailto:a@example.com; b@example.org; c@example.net; d@example.io; e@example.dev; f@example.app) end",
    junk: "[mail](mailto:a@example.com; banana) end",
    bidi: "[mail](mailto:a@example.com; b@example.org?subject=Hi\u202ethere) end",
    spoiler: "||[mail](mailto:a@example.com; b@example.org)|| shown",
    code: "`[mail](mailto:a@example.com; b@example.org)` code",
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
        for key in ("semi", "comma", "tab", "twoSpaces",
                    "title", "table", "ref", "refTitle"):
            self.assertEqual(o[key]["links"],
                             ["link:" + pair + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [pair + "|mail"], key)
            self.assertNotIn("b@example.org",
                             o[key]["speech"], key)
        hdr = pair + "?subject=Hi"
        self.assertEqual(o["hdr"]["links"],
                         ["link:" + hdr + "|mail"])
        self.assertEqual(o["hdr"]["panel"],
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
        cc = ("mailto:a@example.com"
              "?cc=b@example.org,c@example.net")
        self.assertEqual(o["cc"]["links"],
                         ["link:" + cc + "|mail"])
        self.assertEqual(o["cc"]["panel"],
                         [cc + "|mail"])
        to = "mailto:?to=b@example.org,c@example.net"
        self.assertEqual(
            o["toEmpty"]["links"],
            ["link:" + to + "|b@example.org,c@example.net"])
        self.assertEqual(
            o["toEmpty"]["panel"],
            [to + "|b@example.org,c@example.net"])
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
        for key in ("fourSpaces", "spaceBefore",
                    "trailing", "six", "junk",
                    "bidi", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
