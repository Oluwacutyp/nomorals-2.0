"""Devon web angle mailto junk refusal.

Before: a junk angle mailto
(``<mailto:a@example.com?subject=Hi<RLO>evil>``,
the bidi/invisible/unknown-header form every
other destination refuses whole) stood literal
in render, but the links panel listed a
truncated ``?subject=Hi`` mail -- a different
mail than the one written -- and read-aloud
spoke the raw bidi subject as if the mail were
real. A reference definition in angle form
listed and spoke the same truncated mail. A
junk form carrying a cc address, a sixth
recipient or a doubled separator minted a tail
link in render. An angle-bracket destination
carrying a raw bidi subject linked with the
bidi percent-encoded, where the bare and HTML
forms refuse. Audit225's named residuals.

After: junk angle mailto refuses whole in both
UIs -- render literal with no tail mint, panel
lists nothing, read-aloud drops it like every
other junk angle destination -- and a raw
bidi/invisible format
character in an angle destination's mail
headers refuses like the bare form. Valid
angle forms (raw unicode, emoji sequences,
tag flags, a unicode-space subject, an
invisible character in the recipient local
part -- audit235 later refused that form whole
in every destination) link, list and speak
whole as before;
code and spoiler forms stay literal or hidden.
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
class MailAngleJunkTests(unittest.TestCase):
    def test_mail_angle_junk_both_uis(self):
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
  const B = "\u202e", I = "\u200b";
  const cases = {
    ok: "<mailto:a@example.com?subject=Hi%20there> end",
    okSpace:
      "<mailto:a@example.com?subject=Hi there> end",
    okNoAddr: "<mailto:?subject=Hi%20there> end",
    okUni: "<mailto:a@example.com?subject=héllo> end",
    okEmoji:
      "<mailto:a@example.com?subject=👨‍👩‍👧> end",
    bidiSubj: "<mailto:a@example.com?subject=Hi" +
      B + "evil> end",
    invisSubj: "<mailto:a@example.com?subject=Hi" +
      I + "there> end",
    bidiBody: "<mailto:a@example.com?body=Hi" +
      B + "evil> end",
    bidiCc: "<mailto:a@example.com?cc=b" + B +
      "@example.org> end",
    ccThenBidi: "<mailto:a@example.com" +
      "?cc=b@example.org&subject=Hi" + B +
      "evil> end",
    unknown:
      "<mailto:a@example.com?x-custom=Hi> end",
    bare: "<mailto:> end",
    bareQ: "<mailto:?> end",
    junkRecip: "<mailto:banana?subject=Hi> end",
    six: "<mailto:a@example.com;b@example.org;" +
      "c@example.net;d@example.io;e@example.co;" +
      "f@example.dev> end",
    doubled:
      "<mailto:a@example.com;;b@example.org> end",
    trailingSep: "<mailto:a@example.com;> end",
    noAddrBidi: "<mailto:?subject=Hi" + B +
      "evil> end",
    multiInvis: "<mailto:a@example.com,b" + I +
      "@example.org> end",
    refAngleBidi: "[mail][m]\n\n[m]: " +
      "<mailto:a@example.com?subject=Hi" + B +
      "evil>",
    angleDestBidi: "[mail](<mailto:a@example.com" +
      "?subject=Hi" + B + "evil>) end",
    angleDestInvis: "[mail](<mailto:a@example.com" +
      "?subject=Hi" + I + "there>) end",
    angleDestBody: "[mail](<mailto:a@example.com" +
      "?body=Hi" + B + "evil>) end",
    angleDestCc: "[mail](<mailto:a@example.com" +
      "?cc=b" + B + "@example.org>) end",
    emptyAngleDest: "[](<mailto:a@example.com" +
      "?subject=Hi" + B + "evil>) end",
    titleAngleDest: "[mail](<mailto:a@example.com" +
      "?subject=Hi" + B + "evil> \"T\") end",
    tableAngleDest: "| a |\n|---|\n" +
      "| [mail](<mailto:a@example.com?subject=Hi" +
      B + "evil>) |",
    linkedImgJunk:
      "[![desk](https://example.com/a.png)]" +
      "(<mailto:a@example.com?subject=Hi" + B +
      "evil>) end",
    emojiAngleDest: "[mail](<mailto:a@example.com" +
      "?subject=👨‍👩‍👧>) end",
    heartAngleDest: "[mail](<mailto:a@example.com" +
      "?subject=❤️>) end",
    flagAngleDest: "[mail](<mailto:a@example.com" +
      "?subject=🏴󠁧󠁢󠁥󠁮󠁧󠁿>) end",
    nbspAngleDest: "[mail](<mailto:a@example.com" +
      "?subject=Hi\u00a0there>) end",
    recipBidiAngleDest: "[mail](<mailto:a" + B +
      "b@example.com>) end",
    escAt: "<mailto:user\\@example.com> end",
    softLocal: "<mailto:user\nname@example.com> end",
    bareAngleEmail: "mail <chef@bücher.de> ok",
    crlfJunk: "<mailto:user\r\nname@example.com> end",
    escSecondJunk:
      "<mailto:a@example.com,b\\@example.org> end",
    spoiler: "||<mailto:a@example.com?subject=Hi" +
      B + "evil>|| shown",
    code: "`<mailto:a@example.com?subject=Hi" + B +
      "evil>` code",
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
        for key in ("ok", "okSpace"):
            self.assertEqual(
                o[key]["links"],
                ["link:" + subj + "|a@example.com"], key)
            self.assertEqual(
                o[key]["panel"],
                [subj + "|a@example.com"], key)
            self.assertEqual(
                o[key]["speech"],
                "a@example.com subject Hi there end",
                key)
        self.assertEqual(
            o["okNoAddr"]["links"],
            ["link:mailto:?subject=Hi%20there|Hi there"])
        self.assertEqual(
            o["okNoAddr"]["panel"],
            ["mailto:?subject=Hi%20there|Hi there"])
        self.assertEqual(o["okNoAddr"]["speech"],
                         "subject Hi there end")
        uni = ("mailto:a@example.com"
               "?subject=h%C3%A9llo")
        self.assertEqual(o["okUni"]["links"],
                         ["link:" + uni + "|a@example.com"])
        self.assertEqual(o["okUni"]["panel"],
                         [uni + "|a@example.com"])
        self.assertIn("subject héllo",
                      o["okUni"]["speech"])
        emoji = ("mailto:a@example.com?subject="
                 "%F0%9F%91%A8%E2%80%8D%F0%9F%91%A9"
                 "%E2%80%8D%F0%9F%91%A7")
        self.assertEqual(
            o["okEmoji"]["links"],
            ["link:" + emoji + "|a@example.com"])
        self.assertEqual(o["okEmoji"]["panel"],
                         [emoji + "|a@example.com"])
        # Junk angle mailto refuses whole: no render
        # link or tail mint, no truncated panel mail,
        # speech drops it like other junk angle
        # destinations, never speaking a raw bidi
        # subject as a real mail.
        for key in ("bidiSubj", "invisSubj", "bidiBody",
                    "bidiCc", "ccThenBidi", "unknown",
                    "bare", "bareQ", "junkRecip", "six",
                    "doubled", "trailingSep",
                    "noAddrBidi", "multiInvis",
                    "refAngleBidi"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        for key in ("bidiSubj", "unknown", "bare",
                    "bareQ", "six", "ccThenBidi"):
            self.assertEqual(o[key]["speech"], "end",
                             key)
        self.assertEqual(o["refAngleBidi"]["speech"],
                         "[mail][m]. [m]:")
        # An angle destination carrying a raw bidi or
        # invisible format character in its mail
        # headers refuses like the bare form.
        for key in ("angleDestBidi", "angleDestInvis",
                    "angleDestBody", "angleDestCc",
                    "emptyAngleDest", "titleAngleDest",
                    "tableAngleDest"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["angleDestBidi"]["speech"],
                         "mail end")
        # A junk linked-image mailto degrades to the
        # image alone; the panel lists no mail.
        self.assertEqual(
            o["linkedImgJunk"]["links"],
            ["image:https://example.com/a.png|desk"])
        self.assertNotIn(
            "mailto:",
            " ".join(o["linkedImgJunk"]["panel"]))
        # Valid angle destinations still link whole:
        # emoji sequences, tag flags and a
        # unicode-space subject encode as before.
        # An invisible character in the recipient
        # local part refuses whole since audit235.
        self.assertEqual(
            o["emojiAngleDest"]["links"],
            ["link:" + emoji + "|mail"])
        self.assertEqual(o["emojiAngleDest"]["panel"],
                         [emoji + "|mail"])
        heart = ("mailto:a@example.com?subject="
                 "%E2%9D%A4%EF%B8%8F")
        self.assertEqual(o["heartAngleDest"]["links"],
                         ["link:" + heart + "|mail"])
        flag = ("mailto:a@example.com?subject="
                "%F0%9F%8F%B4%F3%A0%81%A7%F3%A0%81%A2"
                "%F3%A0%81%A5%F3%A0%81%AE%F3%A0%81%A7"
                "%F3%A0%81%BF")
        self.assertEqual(o["flagAngleDest"]["links"],
                         ["link:" + flag + "|mail"])
        nbsp = ("mailto:a@example.com?subject="
                "Hi%C2%A0there")
        self.assertEqual(o["nbspAngleDest"]["links"],
                         ["link:" + nbsp + "|mail"])
        self.assertEqual(
            o["recipBidiAngleDest"]["links"], [])
        self.assertEqual(
            o["recipBidiAngleDest"]["panel"], [])
        # The established escaped-@ and soft-break
        # local-part angle forms link, list and speak
        # as the address render offers; a bare angle
        # email still lists whole. A CRLF form and an
        # escaped-@ second recipient refuse whole
        # with no tail mint in panel or speech.
        self.assertEqual(
            o["escAt"]["links"],
            ["link:mailto:user@example.com"
             "|user@example.com"])
        self.assertEqual(
            o["escAt"]["panel"],
            ["mailto:user@example.com"
             "|user@example.com"])
        self.assertEqual(o["escAt"]["speech"],
                         "user@example.com end")
        soft = "mailto:user%0Aname@example.com"
        self.assertEqual(
            o["softLocal"]["links"],
            ["link:" + soft + "|user name@example.com"])
        self.assertEqual(
            o["softLocal"]["panel"],
            [soft + "|user name@example.com"])
        self.assertEqual(o["softLocal"]["speech"],
                         "user name@example.com end")
        self.assertEqual(
            o["bareAngleEmail"]["panel"],
            ["mailto:chef@bücher.de|chef@bücher.de"])
        for key in ("crlfJunk", "escSecondJunk"):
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
