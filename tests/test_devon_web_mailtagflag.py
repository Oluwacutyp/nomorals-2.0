"""Devon web mailto tag-flag / hash-star keycap headers.

Before: a mailto whose subject carried a
tag-sequence flag (England/Scotland/Wales:
black flag + tag characters + cancel tag) or a
hash/star keycap never linked or listed in
markdown, angle, HTML, reference, table or
linked-image form in either UI, because the tag
characters ride the invisible class and a raw
``#`` was refused as a fragment; the bare angle
panel listed a truncated black-flag mail.
Audit215's named residual.

After: a bounded tag sequence (black flag, 2-10
tag letters/digits, cancel tag) and the hash/star
keycaps link and list whole in both UIs,
percent-encoded UTF-8 in the href (the hash as
``%23``, never a fragment) so compose opens with
the author's flag; empty-label and read-aloud
words decode back. A stray tag character, a tag
sequence with no cancel tag, a plain ``#``
fragment and bidi forms still refuse whole; code
and spoiler forms stay literal or hidden.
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
class MailTagFlagTests(unittest.TestCase):
    def test_mail_tag_flag_both_uis(self):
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
  const eng = "\u{1F3F4}\u{E0067}\u{E0062}" +
    "\u{E0065}\u{E006E}\u{E0067}\u{E007F}";
  const sco = "\u{1F3F4}\u{E0067}\u{E0062}" +
    "\u{E0073}\u{E0063}\u{E0074}\u{E007F}";
  const wal = "\u{1F3F4}\u{E0067}\u{E0062}" +
    "\u{E0077}\u{E006C}\u{E0073}\u{E007F}";
  const hash = "#\uFE0F\u20E3";
  const star = "*\uFE0F\u20E3";
  const cases = {
    england:
      "[mail](mailto:a@example.com?subject=" + eng + ") end",
    scotland:
      "[mail](mailto:a@example.com?subject=" + sco + ") end",
    wales:
      "[mail](mailto:a@example.com?subject=" + wal + ") end",
    hash: "[mail](mailto:a@example.com?subject=" + hash + ") end",
    star: "[mail](mailto:a@example.com?subject=" + star + ") end",
    share: "[share](mailto:?subject=Hi%20" + eng +
      "&body=" + hash + ") end",
    angle: "<mailto:a@example.com?subject=" + eng + "> end",
    mdAngle:
      "[mail](<mailto:a@example.com?subject=" + sco + ">) end",
    html: '<a href="mailto:a@example.com' +
      '?subject=' + eng + '">mail</a> end',
    ref: "[mail][id] end\n\n" +
      "[id]: mailto:a@example.com?subject=" + eng,
    table: "| a |\n|---|\n" +
      "| [mail](mailto:a@example.com?subject=" + eng + ") |",
    empty: "[](mailto:a@example.com?subject=" + eng + ") end",
    emptyShare: "[](mailto:?subject=" + eng + ") end",
    emptyHash: "[](mailto:?subject=" + hash + ") end",
    title: '[mail](mailto:a@example.com?subject=' + eng +
      ' "Desk") end',
    linkedImg: "[![desk](" + img +
      ")](mailto:a@example.com?subject=" + eng + ") end",
    strayTag: "[mail](mailto:a@example.com" +
      "?subject=Hi\u{E0067}there) end",
    noCancel: "[mail](mailto:a@example.com?subject=" +
      "\u{1F3F4}\u{E0067}\u{E0062}\u{E0065}) end",
    tagLead: "[mail](mailto:a@example.com" +
      "?subject=\u{E0067}\u{E0062}\u{E007F}) end",
    hashFrag: "[mail](mailto:a@example.com" +
      "?subject=Hi#x) end",
    hashNoKey: "[mail](mailto:a@example.com" +
      "?subject=#\uFE0F) end",
    bidi: "[mail](mailto:a@example.com" +
      "?subject=" + eng + "\u202ethere) end",
    spoiler:
      "||[mail](mailto:a@example.com?subject=" + eng + ")|| shown",
    code: "`[mail](mailto:a@example.com?subject=" + eng + ")` code",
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
        eng = ("mailto:a@example.com?subject="
               "%F0%9F%8F%B4%F3%A0%81%A7"
               "%F3%A0%81%A2%F3%A0%81%A5"
               "%F3%A0%81%AE%F3%A0%81%A7"
               "%F3%A0%81%BF")
        sco = ("mailto:a@example.com?subject="
               "%F0%9F%8F%B4%F3%A0%81%A7"
               "%F3%A0%81%A2%F3%A0%81%B3"
               "%F3%A0%81%A3%F3%A0%81%B4"
               "%F3%A0%81%BF")
        wal = ("mailto:a@example.com?subject="
               "%F0%9F%8F%B4%F3%A0%81%A7"
               "%F3%A0%81%A2%F3%A0%81%B7"
               "%F3%A0%81%AC%F3%A0%81%B3"
               "%F3%A0%81%BF")
        for key, href in (("england", eng),
                          ("scotland", sco),
                          ("wales", wal)):
            self.assertEqual(o[key]["links"],
                             ["link:" + href + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [href + "|mail"], key)
        for key in ("html", "ref", "title", "table"):
            self.assertEqual(o[key]["links"],
                             ["link:" + eng + "|mail"],
                             key)
            self.assertEqual(o[key]["panel"],
                             [eng + "|mail"], key)
        self.assertEqual(o["mdAngle"]["links"],
                         ["link:" + sco + "|mail"])
        self.assertEqual(o["mdAngle"]["panel"],
                         [sco + "|mail"])
        hash_href = ("mailto:a@example.com"
                     "?subject=%23%EF%B8%8F%E2%83%A3")
        self.assertEqual(o["hash"]["links"],
                         ["link:" + hash_href + "|mail"])
        self.assertEqual(o["hash"]["panel"],
                         [hash_href + "|mail"])
        self.assertNotIn("#", hash_href)
        star_href = ("mailto:a@example.com"
                     "?subject=*%EF%B8%8F%E2%83%A3")
        self.assertEqual(o["star"]["links"],
                         ["link:" + star_href + "|mail"])
        self.assertEqual(o["star"]["panel"],
                         [star_href + "|mail"])
        share = ("mailto:?subject=Hi%20"
                 "%F0%9F%8F%B4%F3%A0%81%A7"
                 "%F3%A0%81%A2%F3%A0%81%A5"
                 "%F3%A0%81%AE%F3%A0%81%A7"
                 "%F3%A0%81%BF"
                 "&body=%23%EF%B8%8F%E2%83%A3")
        self.assertEqual(o["share"]["links"],
                         ["link:" + share + "|share"])
        self.assertEqual(o["share"]["panel"],
                         [share + "|share"])
        self.assertEqual(
            o["angle"]["links"],
            ["link:" + eng + "|a@example.com"])
        self.assertEqual(
            o["angle"]["panel"],
            [eng + "|a@example.com"])
        eng_flag = ("\U0001f3f4\U000e0067\U000e0062"
                    "\U000e0065\U000e006e\U000e0067"
                    "\U000e007f")
        self.assertIn("subject " + eng_flag,
                      o["angle"]["speech"])
        self.assertNotIn("%F0", o["angle"]["speech"])
        self.assertEqual(
            o["empty"]["links"],
            ["link:" + eng + "|a@example.com"])
        self.assertEqual(
            o["empty"]["panel"],
            [eng + "|a@example.com"])
        noaddr = eng.replace("mailto:a@example.com",
                             "mailto:")
        self.assertEqual(o["emptyShare"]["links"],
                         ["link:" + noaddr + "|" +
                          eng_flag])
        self.assertEqual(o["emptyShare"]["panel"],
                         [noaddr + "|" + eng_flag])
        self.assertIn(eng_flag,
                      o["emptyShare"]["speech"])
        hash_noaddr = ("mailto:?subject="
                       "%23%EF%B8%8F%E2%83%A3")
        hash_key = "#️⃣"
        self.assertEqual(o["emptyHash"]["links"],
                         ["link:" + hash_noaddr + "|" +
                          hash_key])
        self.assertEqual(o["emptyHash"]["panel"],
                         [hash_noaddr + "|" + hash_key])
        self.assertEqual(
            o["linkedImg"]["links"],
            ["linked-image:" + eng + "|desk"])
        self.assertEqual(o["linkedImg"]["panel"],
                         [eng + "|desk"])
        for key in ("strayTag", "noCancel", "tagLead",
                    "hashFrag", "hashNoKey", "bidi",
                    "code"):
            self.assertEqual(o[key]["links"], [], key)
            self.assertEqual(o[key]["panel"], [], key)
        self.assertEqual(o["spoiler"]["panel"], [])
        self.assertNotIn("a@example.com",
                         o["spoiler"]["speech"])


if __name__ == "__main__":
    unittest.main()
