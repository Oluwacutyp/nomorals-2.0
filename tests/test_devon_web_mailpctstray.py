"""Devon web mailto stray encoded sequence chars.

Before: a mailto subject carrying a stray
percent-encoded variation selector, tag
character or joiner (subject=Hi%E2%80%8D, the
form a template generator emits when it
truncates an emoji sequence) linked, listed
and spoke whole in markdown, HTML, reference,
table, body, cc and empty-label form, and a
stray raw one in an angle-bracket destination
encoded and linked too -- while the raw stray
form refused whole in every other form, an
ASCII-base encoded joiner (a%E2%80%8Db) linked
while the raw form refused, and a doubled
encoded variation selector linked while the
raw doubled form refused. Audit230's named
residual.

After: the percent token in every header
grammar refuses a stray encoded variation
selector, tag character or joiner (any hex
case), and an explicit encoded-sequence
branch rides before it -- an encoded or raw
non-ASCII base carrying an encoded variation
selector or skin tone, joined by encoded
joiners to further bases, plus the encoded
tag-flag and keycap forms -- so a real
encoded family, heart, rainbow flag,
professional, tag flag, keycap and Persian
ZWNJ subject still links, lists and speaks
whole, a mixed raw-base/encoded-joiner form
links whole, and an angle-bracket destination
carrying a valid raw sequence still encodes
and links while a stray raw one now refuses
whole like the bare and HTML forms. A stray,
leading, trailing or doubled encoded sequence
character, one after an ASCII letter, an
encoded ASCII letter or an encoded space, a
tag flag with no cancel tag, and code/spoiler
forms refuse, stay literal or stay hidden.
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
class MailPctStrayTests(unittest.TestCase):
    def test_mail_pct_stray_both_uis(self):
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
  const fam = "%F0%9F%91%A8%E2%80%8D%F0%9F%91%A9" +
    "%E2%80%8D%F0%9F%91%A7";
  const heart = "%E2%9D%A4%EF%B8%8F";
  const fa = "%D9%85%DB%8C%E2%80%8C%D8%AE" +
    "%D9%88%D8%A7%D9%87%D9%85";
  const cases = {
    md: "[mail](mailto:a@example.com?subject=" +
      fam + ") end",
    html: '<a href="mailto:a@example.com?subject=' +
      fam + '">mail</a> end',
    ref: "[mail][id] end\n\n[id]: " +
      "mailto:a@example.com?subject=" + fam,
    table: "| a |\n|---|\n| [mail]" +
      "(mailto:a@example.com?subject=" + fam +
      ") |",
    title: "[mail](mailto:a@example.com?subject=" +
      fam + ' "Desk") end',
    linkedImg: "[![desk](" + img + ")]" +
      "(mailto:a@example.com?subject=" + fam +
      ") end",
    body: "[mail](mailto:a@example.com?body=" +
      fam + ") end",
    heart: "[mail](mailto:a@example.com?subject=" +
      heart + ") end",
    rainbow: "[mail](mailto:a@example.com" +
      "?subject=%F0%9F%8F%B3%EF%B8%8F" +
      "%E2%80%8D%F0%9F%8C%88) end",
    prof: "[mail](mailto:a@example.com?subject=" +
      "%F0%9F%91%A9%F0%9F%8F%BD%E2%80%8D" +
      "%F0%9F%92%BC) end",
    tagFlag: "[mail](mailto:a@example.com" +
      "?subject=%F0%9F%8F%B4%F3%A0%81%A7" +
      "%F3%A0%81%A2%F3%A0%81%A5%F3%A0%81%AE" +
      "%F3%A0%81%A7%F3%A0%81%BF) end",
    keycapHash: "[mail](mailto:a@example.com" +
      "?subject=%23%EF%B8%8F%E2%83%A3) end",
    keycapDigit: "[mail](mailto:a@example.com" +
      "?subject=1%EF%B8%8F%E2%83%A3) end",
    persian: "[mail](mailto:a@example.com" +
      "?subject=" + fa + ") end",
    mixedJoiner: "[mail](mailto:a@example.com" +
      "?subject=\u{1F468}%E2%80%8D" +
      "\u{1F469}) end",
    mixedVs: "[mail](mailto:a@example.com" +
      "?subject=\u2764%EF%B8%8F) end",
    mixedPersian: "[mail](mailto:a@example.com" +
      "?subject=\u0645\u06cc%E2%80%8C" +
      "\u062e\u0648\u0627\u0647\u0645) end",
    lowerFamily: "[mail](mailto:a@example.com" +
      "?subject=%f0%9f%91%a8%e2%80%8d" +
      "%f0%9f%91%a9) end",
    angleFamily: "[mail](<mailto:a@example.com" +
      "?subject=\u{1F468}\u200d\u{1F469}" +
      "\u200d\u{1F467}>) end",
    anglePersian: "[mail](<mailto:a@example.com" +
      "?subject=\u0645\u06cc\u200c\u062e" +
      "\u0648\u0627\u0647\u0645>) end",
    angleHeart: "[mail](<mailto:a@example.com" +
      "?subject=\u2764\ufe0f>) end",
    angleKeycap: "[mail](<mailto:a@example.com" +
      "?subject=1\ufe0f\u20e3>) end",
    emptyHeart: "[](mailto:?subject=" + heart +
      ") end",
    strayVs: "[mail](mailto:a@example.com" +
      "?subject=Hi%EF%B8%8F) end",
    strayTag: "[mail](mailto:a@example.com" +
      "?subject=Hi%F3%A0%81%A7) end",
    strayZwj: "[mail](mailto:a@example.com" +
      "?subject=Hi%E2%80%8D) end",
    strayZwnj: "[mail](mailto:a@example.com" +
      "?subject=Hi%E2%80%8C) end",
    strayLower: "[mail](mailto:a@example.com" +
      "?subject=Hi%e2%80%8d) end",
    angleStrayVs: "[mail](<mailto:a@example.com" +
      "?subject=Hi\ufe0f>) end",
    angleStrayZwj: "[mail](<mailto:a@example.com" +
      "?subject=Hi\u200d>) end",
    bodyStray: "[mail](mailto:a@example.com" +
      "?body=Hi%EF%B8%8F) end",
    ccStray: "[mail](mailto:a@example.com" +
      "?cc=b@example.org%EF%B8%8F) end",
    htmlStray: '<a href="mailto:a@example.com' +
      '?subject=Hi%EF%B8%8F">mail</a> end',
    bareAngleStray: "<mailto:a@example.com" +
      "?subject=Hi%E2%80%8D> end",
    refStray: "[mail][id] end\n\n[id]: " +
      "mailto:a@example.com?subject=Hi%E2%80%8D",
    tableStray: "| a |\n|---|\n| [mail]" +
      "(mailto:a@example.com?subject=" +
      "Hi%F3%A0%81%A7) |",
    emptyStray: "[](mailto:?subject=" +
      "Hi%E2%80%8D) end",
    linkedImgStray: "[![desk](" + img + ")]" +
      "(mailto:a@example.com?subject=" +
      "Hi%E2%80%8D) end",
    asciiJoiner: "[mail](mailto:a@example.com" +
      "?subject=a%E2%80%8Db) end",
    asciiVs: "[mail](mailto:a@example.com" +
      "?subject=a%EF%B8%8F) end",
    encAsciiJoiner: "[mail](mailto:a@example.com" +
      "?subject=%41%E2%80%8D%42) end",
    doubleVs: "[mail](mailto:a@example.com" +
      "?subject=" + heart + "%EF%B8%8F) end",
    joinerTrail: "[mail](mailto:a@example.com" +
      "?subject=%F0%9F%91%A8%E2%80%8D) end",
    joinerLead: "[mail](mailto:a@example.com" +
      "?subject=%E2%80%8D%F0%9F%91%A8) end",
    tagNoCancel: "[mail](mailto:a@example.com" +
      "?subject=%F0%9F%8F%B4%F3%A0%81%A7" +
      "%F3%A0%81%A2) end",
    spaceVs: "[mail](mailto:a@example.com" +
      "?subject=%C2%A0%EF%B8%8F) end",
    spoiler: "||[mail](mailto:a@example.com" +
      "?subject=" + fam + ")|| shown",
    code: "`[mail](mailto:a@example.com" +
      "?subject=" + fam + ")` code",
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
        fam = ("%F0%9F%91%A8%E2%80%8D%F0%9F%91%A9"
               "%E2%80%8D%F0%9F%91%A7")
        href = ("mailto:a@example.com?subject=" + fam)
        for key in ("md", "html", "ref", "table",
                    "title"):
            self.assertEqual(o[key]["links"],
                             ["link:" + href + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [href + "|mail"], key)
        self.assertEqual(o["linkedImg"]["links"],
                         ["linked-image:" + href +
                          "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [href + "|desk"])
        self.assertEqual(
            o["body"]["links"],
            ["link:mailto:a@example.com?body=" +
             fam + "|mail"])
        for key in ("heart", "rainbow", "prof",
                    "tagFlag", "keycapHash",
                    "keycapDigit", "persian",
                    "mixedJoiner", "mixedVs",
                    "mixedPersian", "lowerFamily",
                    "angleFamily", "anglePersian",
                    "angleHeart", "angleKeycap"):
            self.assertEqual(len(o[key]["links"]), 1,
                             key)
            self.assertIn("mailto:",
                          o[key]["links"][0], key)
            self.assertEqual(len(o[key]["panel"]), 1,
                             key)
        self.assertEqual(
            o["emptyHeart"]["links"],
            ["link:mailto:?subject="
             "%E2%9D%A4%EF%B8%8F|❤️"])
        self.assertIn("❤️", o["emptyHeart"]["speech"])
        for key in ("strayVs", "strayTag", "strayZwj",
                    "strayZwnj", "strayLower",
                    "angleStrayVs", "angleStrayZwj",
                    "bodyStray", "ccStray",
                    "htmlStray", "bareAngleStray",
                    "refStray", "tableStray",
                    "emptyStray", "asciiJoiner",
                    "asciiVs", "encAsciiJoiner",
                    "doubleVs", "joinerTrail",
                    "joinerLead", "tagNoCancel",
                    "spaceVs", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertNotIn("Hi",
                         o["emptyStray"]["speech"])
        self.assertNotIn(
            "mailto:",
            " ".join(o["linkedImgStray"]["links"]))
        self.assertNotIn(
            "mailto:",
            " ".join(o["linkedImgStray"]["panel"]))
        self.assertEqual(o["spoiler"]["panel"], [])


if __name__ == "__main__":
    unittest.main()
