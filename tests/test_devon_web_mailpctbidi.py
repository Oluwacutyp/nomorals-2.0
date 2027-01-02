"""Devon web percent-encoded bidi mail header refusal.

Before: a raw bidi or invisible format character
in a mailto header refused whole in every form,
but the same character percent-encoded
(``mailto:a@example.com?subject=Hi%E2%80%AEevil``,
the form a template generator emits) linked,
listed and spoke whole -- compose opened with
the bidi override in the subject, exactly what
the raw refusal exists to keep out. Audit226's
named residual. An empty-label junk mailto also
spoke its address in read-aloud while render
and panel refused it.

After: a percent-encoded bidi/invisible format
character in any mail header refuses whole in
both UIs -- render literal with no tail mint,
panel lists nothing, speech drops the junk
form -- while encoded letters, emoji sequences
(joiner, variation selector, tag flag),
unicode spaces and a body break link, list and
speak whole as before. An empty-label junk
mailto speaks nothing; a valid empty-label
mailto speaks its address or subject words as
before. Code and spoiler forms stay literal
or hidden.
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
class MailPctBidiTests(unittest.TestCase):
    def test_mail_pct_bidi_both_uis(self):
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
  const B = "\u202e";
  const RLO = "%E2%80%AE", ZWSP = "%E2%80%8B";
  const cases = {
    ok: "[mail](mailto:a@example.com" +
      "?subject=Hi%20there) end",
    okUni: "[mail](mailto:a@example.com" +
      "?subject=h%C3%A9llo) end",
    okEmoji: "[mail](mailto:a@example.com?subject=" +
      "%F0%9F%91%A8%E2%80%8D%F0%9F%91%A9" +
      "%E2%80%8D%F0%9F%91%A7) end",
    okHeart: "[mail](mailto:a@example.com?subject=" +
      "%E2%9D%A4%EF%B8%8F) end",
    okFlag: "[mail](mailto:a@example.com?subject=" +
      "%F0%9F%8F%B4%F3%A0%81%A7%F3%A0%81%A2" +
      "%F3%A0%81%A5%F3%A0%81%AE%F3%A0%81%A7" +
      "%F3%A0%81%BF) end",
    okNbsp: "[mail](mailto:a@example.com" +
      "?subject=Hi%C2%A0there) end",
    okBodyBreak: "[mail](mailto:a@example.com" +
      "?body=Hi%0Athere) end",
    okDouble: "[mail](mailto:a@example.com" +
      "?subject=Hi%25E2%2580%25AEevil) end",
    okEmpty: "[](mailto:a@example.com" +
      "?subject=Hi%20there) end",
    okEmptyNoAddr: "[](mailto:?subject=Hi%20there) end",
    pctBidi: "[mail](mailto:a@example.com?subject=Hi" +
      RLO + "evil) end",
    pctBidiLower: "[mail](mailto:a@example.com" +
      "?subject=Hi%e2%80%aeevil) end",
    pctZwsp: "[mail](mailto:a@example.com?subject=Hi" +
      ZWSP + "there) end",
    pctBody: "[mail](mailto:a@example.com?body=Hi" +
      RLO + "evil) end",
    pctCc: "[mail](mailto:a@example.com?cc=b" +
      RLO + "@example.org) end",
    pctSecond: "[mail](mailto:a@example.com" +
      "?subject=Hi&body=Yo" + ZWSP + "there) end",
    pctSoftHyphen: "[mail](mailto:a@example.com" +
      "?subject=Hi%C2%ADthere) end",
    pctBom: "[mail](mailto:a@example.com?subject=" +
      "%EF%BB%BFHi) end",
    pctAstral: "[mail](mailto:a@example.com?subject=Hi" +
      "%F3%A0%80%81evil) end",
    pctAngle: "<mailto:a@example.com?subject=Hi" +
      RLO + "evil> end",
    pctAngleDest: "[mail](<mailto:a@example.com" +
      "?subject=Hi" + RLO + "evil>) end",
    pctHtml: "<a href=\"mailto:a@example.com" +
      "?subject=Hi" + RLO + "evil\">mail</a> end",
    pctRef: "[mail][m]\n\n[m]: mailto:a@example.com" +
      "?subject=Hi" + RLO + "evil",
    pctTable: "| a |\n|---|\n" +
      "| [mail](mailto:a@example.com?subject=Hi" +
      RLO + "evil) |",
    pctNoAddr: "[mail](mailto:?subject=Hi" +
      RLO + "evil) end",
    pctLinkedImg: "[![desk](https://example.com/a.png)]" +
      "(mailto:a@example.com?subject=Hi" +
      RLO + "evil) end",
    emptyJunkAngle: "[](<mailto:a@example.com" +
      "?subject=Hi" + B + "evil>) end",
    emptyJunkPct: "[](mailto:a@example.com?subject=Hi" +
      RLO + "evil) end",
    emptyJunkUnknown: "[](mailto:a@example.com" +
      "?x-custom=Hi) end",
    emptyJunkHtml: "<a href=\"mailto:a@example.com" +
      "?subject=Hi" + RLO + "evil\"></a> end",
    spoiler: "||[mail](mailto:a@example.com?subject=Hi" +
      RLO + "evil)|| shown",
    code: "`[mail](mailto:a@example.com?subject=Hi" +
      RLO + "evil)` code",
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
        subj = ("mailto:a@example.com"
                "?subject=Hi%20there")
        self.assertEqual(o["ok"]["links"],
                         ["link:" + subj + "|mail"])
        self.assertEqual(o["ok"]["panel"],
                         [subj + "|mail"])
        uni = ("mailto:a@example.com"
               "?subject=h%C3%A9llo")
        self.assertEqual(o["okUni"]["links"],
                         ["link:" + uni + "|mail"])
        self.assertEqual(o["okUni"]["panel"],
                         [uni + "|mail"])
        emoji = ("mailto:a@example.com?subject="
                 "%F0%9F%91%A8%E2%80%8D%F0%9F%91%A9"
                 "%E2%80%8D%F0%9F%91%A7")
        self.assertEqual(o["okEmoji"]["links"],
                         ["link:" + emoji + "|mail"])
        self.assertEqual(o["okEmoji"]["panel"],
                         [emoji + "|mail"])
        heart = ("mailto:a@example.com?subject="
                 "%E2%9D%A4%EF%B8%8F")
        self.assertEqual(o["okHeart"]["links"],
                         ["link:" + heart + "|mail"])
        flag = ("mailto:a@example.com?subject="
                "%F0%9F%8F%B4%F3%A0%81%A7%F3%A0%81%A2"
                "%F3%A0%81%A5%F3%A0%81%AE%F3%A0%81%A7"
                "%F3%A0%81%BF")
        self.assertEqual(o["okFlag"]["links"],
                         ["link:" + flag + "|mail"])
        nbsp = ("mailto:a@example.com?subject="
                "Hi%C2%A0there")
        self.assertEqual(o["okNbsp"]["links"],
                         ["link:" + nbsp + "|mail"])
        self.assertEqual(
            o["okBodyBreak"]["links"],
            ["link:mailto:a@example.com"
             "?body=Hi%0Athere|mail"])
        self.assertEqual(
            o["okDouble"]["links"],
            ["link:mailto:a@example.com"
             "?subject=Hi%25E2%2580%25AEevil|mail"])
        self.assertEqual(o["okEmpty"]["speech"],
                         "a@example.com end")
        self.assertEqual(o["okEmptyNoAddr"]["speech"],
                         "Hi there end")
        # A percent-encoded bidi/invisible format
        # character in any header refuses whole in
        # every form, exactly as the raw form does:
        # no render link or tail mint, no panel
        # mail, speech never names it as real.
        for key in ("pctBidi", "pctBidiLower",
                    "pctZwsp", "pctBody", "pctCc",
                    "pctSecond", "pctSoftHyphen",
                    "pctBom", "pctAstral", "pctAngle",
                    "pctAngleDest", "pctHtml",
                    "pctRef", "pctTable", "pctNoAddr"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        for key in ("pctBidi", "pctAngleDest",
                    "pctHtml", "pctNoAddr"):
            self.assertEqual(o[key]["speech"],
                             "mail end", key)
        self.assertEqual(o["pctAngle"]["speech"],
                         "end")
        self.assertEqual(
            o["pctRef"]["speech"],
            "[mail][m]. [m]: mailto:a@example.com"
            "?subject=Hi%E2%80%AEevil")
        # A junk linked-image mailto degrades to
        # the image alone; the panel lists no mail.
        self.assertEqual(
            o["pctLinkedImg"]["links"],
            ["image:https://example.com/a.png|desk"])
        self.assertNotIn(
            "mailto:",
            " ".join(o["pctLinkedImg"]["panel"]))
        # An empty-label junk mailto speaks
        # nothing, matching render and panel.
        for key in ("emptyJunkAngle", "emptyJunkPct",
                    "emptyJunkUnknown",
                    "emptyJunkHtml"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
            self.assertEqual(o[key]["speech"], "end",
                             key)
        self.assertEqual(o["spoiler"]["links"], [])
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])
        self.assertEqual(o["code"]["links"], [])
        self.assertEqual(o["code"]["panel"], [])


if __name__ == "__main__":
    unittest.main()
