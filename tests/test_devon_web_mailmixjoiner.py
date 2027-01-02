"""Devon web mailto mixed encoded-base/raw-joiner.

Before: a mailto subject whose sequence bases
were percent-encoded but whose joiner or
variation selector rode raw
(subject=%F0%9F%91%A8<ZWJ>%F0%9F%91%A9, the
form a template generator emits when it
encodes emoji and letters but leaves the
joiner alone) never linked, listed or spoke
in markdown, HTML, reference, table, body or
empty-label form, and bare angle refused
whole -- while the mirror form, raw bases
joined by an encoded joiner, linked whole,
and the angle-bracket destination encoded
and linked. Audit231's named residual.

After: an encoded base may carry a raw
variation selector or skin tone, or be
joined by a raw joiner to further bases, and
the chain after a first encoded connector
may likewise ride raw, so the mixed family,
heart, rainbow, professional and Persian
ZWNJ subjects link, list and speak whole
with the raw characters percent-encoded in
the href. A purely raw stray or
ZWNJ-between-emoji or letter-plus-selector
form still refuses whole, as do an encoded
ASCII base with a raw joiner, a trailing raw
joiner, a doubled selector in either
encoding, and code/spoiler forms. Residual,
as before: an encoded ZWNJ between encoded
emoji and an encoded selector after an
encoded letter link sequence-shaped; the
grammar cannot see the base's script.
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
class MailMixJoinerTests(unittest.TestCase):
    def test_mail_mix_joiner_both_uis(self):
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
  const fam = "%F0%9F%91%A8\u200d%F0%9F%91%A9" +
    "\u200d%F0%9F%91%A7";
  const fa = "%D9%85%DB%8C\u200c%D8%AE" +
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
    bareAngle: "<mailto:a@example.com?subject=" +
      fam + "> end",
    heart: "[mail](mailto:a@example.com?subject=" +
      "%E2%9D%A4\ufe0f) end",
    heart15: "[mail](mailto:a@example.com" +
      "?subject=%E2%9D%A4\ufe0e) end",
    rainbow: "[mail](mailto:a@example.com" +
      "?subject=%F0%9F%8F%B3\ufe0f" +
      "\u200d%F0%9F%8C%88) end",
    prof: "[mail](mailto:a@example.com?subject=" +
      "%F0%9F%91%A9\u{1F3FD}\u200d" +
      "%F0%9F%92%BC) end",
    persian: "[mail](mailto:a@example.com" +
      "?subject=" + fa + ") end",
    encRawBase: "[mail](mailto:a@example.com" +
      "?subject=%F0%9F%91%A8\u200d" +
      "\u{1F469}) end",
    chainMix: "[mail](mailto:a@example.com" +
      "?subject=\u{1F468}%E2%80%8D" +
      "%F0%9F%91%A9\u200d%F0%9F%91%A7) end",
    angle: "[mail](<mailto:a@example.com" +
      "?subject=" + fam + ">) end",
    emptyFam: "[](mailto:?subject=" + fam +
      ") end",
    emptyFa: "[](mailto:?subject=" + fa + ") end",
    encZwnjEmoji: "[mail](mailto:a@example.com" +
      "?subject=%F0%9F%91%A8%E2%80%8C" +
      "%F0%9F%91%A9) end",
    encBaseRawZwnjEmoji: "[mail]" +
      "(mailto:a@example.com?subject=" +
      "%F0%9F%91%A8\u200c%F0%9F%91%A9) end",
    encLetterRawVs: "[mail](mailto:a@example.com" +
      "?subject=%D9%85\ufe0f) end",
    rawZwnjEmoji: "[mail](mailto:a@example.com" +
      "?subject=\u{1F468}\u200c\u{1F469}) end",
    rawLetterVs: "[mail](mailto:a@example.com" +
      "?subject=\u0645\ufe0f) end",
    rawSymbolZwnj: "[mail](mailto:a@example.com" +
      "?subject=\u2605\u200c\u0645) end",
    encAsciiJoiner: "[mail](mailto:a@example.com" +
      "?subject=%41\u200d%42) end",
    asciiJoiner: "[mail](mailto:a@example.com" +
      "?subject=a\u200db) end",
    joinerTrail: "[mail](mailto:a@example.com" +
      "?subject=%F0%9F%91%A8\u200d) end",
    joinerAscii: "[mail](mailto:a@example.com" +
      "?subject=%F0%9F%91%A8\u200db) end",
    doubleRawVs: "[mail](mailto:a@example.com" +
      "?subject=%E2%9D%A4\ufe0f\ufe0f) end",
    encThenRawVs: "[mail](mailto:a@example.com" +
      "?subject=%E2%9D%A4%EF%B8%8F\ufe0f) end",
    rawThenEncVs: "[mail](mailto:a@example.com" +
      "?subject=%E2%9D%A4\ufe0f%EF%B8%8F) end",
    strayJoiner: "[mail](mailto:a@example.com" +
      "?subject=Hi\u200d) end",
    strayVs: "[mail](mailto:a@example.com" +
      "?subject=Hi\ufe0f) end",
    junkLinkedImg: "[![desk](" + img + ")]" +
      "(mailto:a@example.com?subject=Hi\u200d) end",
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
                    "title", "angle"):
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
        self.assertEqual(len(o["bareAngle"]["links"]), 1)
        self.assertIn("mailto:",
                      o["bareAngle"]["links"][0])
        for key in ("heart", "heart15", "rainbow",
                    "prof", "persian", "encRawBase",
                    "chainMix", "encZwnjEmoji",
                    "encBaseRawZwnjEmoji",
                    "encLetterRawVs"):
            self.assertEqual(len(o[key]["links"]), 1,
                             key)
            self.assertIn("mailto:",
                          o[key]["links"][0], key)
            self.assertEqual(len(o[key]["panel"]), 1,
                             key)
        self.assertEqual(
            o["emptyFam"]["links"],
            ["link:mailto:?subject=" + fam +
             "|\U0001F468\u200d\U0001F469"
             "\u200d\U0001F467"])
        self.assertIn("\U0001F468\u200d\U0001F469",
                      o["emptyFam"]["speech"])
        self.assertIn(
            "\u0645\u06cc\u200c\u062e\u0648\u0627"
            "\u0647\u0645",
            o["emptyFa"]["speech"])
        for key in ("rawZwnjEmoji", "rawLetterVs",
                    "rawSymbolZwnj", "encAsciiJoiner",
                    "asciiJoiner", "joinerTrail",
                    "joinerAscii", "doubleRawVs",
                    "encThenRawVs", "rawThenEncVs",
                    "strayJoiner", "strayVs", "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertNotIn(
            "mailto:",
            " ".join(o["junkLinkedImg"]["links"]))
        self.assertNotIn(
            "mailto:",
            " ".join(o["junkLinkedImg"]["panel"]))
        self.assertEqual(o["spoiler"]["panel"], [])


if __name__ == "__main__":
    unittest.main()
