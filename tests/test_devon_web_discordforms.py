"""Devon web Discord chat forms.

Before: ``<t:1700000000:F>`` rendered as literal angle
soup in both UIs and read-aloud dropped the time
entirely (``at and ok``); ``<:wave:123>`` was mangled
by emoji-shortcode expansion into ``<wave-emoji123>``
and ``<@987>`` / ``<#123>`` / ``<@&111>`` mentions
vanished from speech.

After: Discord timestamps render as a real local
date/time (every style, relative included) through a
semantic time token, custom emoji render as the known
emoji or their ``:name:``, and user/role/channel
mentions render and speak as honest generic words.
Code spans, spoilers (hidden), invalid epochs/styles
and escaped forms stay literal; speech speaks the
time instead of dropping it. Raw text is unmutated.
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
class DiscordFormTests(unittest.TestCase):
    def test_discord_forms_both_uis(self):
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
        self.assertEqual(
            _grab(JS, "function readAloudSpeechText", "\n}\n"),
            _grab(CONSOLE, "function readAloudSpeechText",
                  "\n}\n"),
            "speech function must be identical")
        # The DOM builds a semantic <time> in both UIs.
        for source in (JS, CONSOLE):
            self.assertIn('t.type === "time"', source)
            self.assertIn('createElement("time")', source)
            self.assertIn('t.type === "mention"', source)
        script = r"""
const blocks = JSON.parse(
  require("fs").readFileSync(0, "utf8"));
const out = blocks.map(function (src) {
  const f = new Function(src +
    ";return {parseRichInline, parseRichBlocks," +
    " extractEntryLinks, readAloudSpeechText};")();
  function flat(toks) {
    return toks.map(function (t) {
      if (t.children) return flat(t.children);
      if (t.type === "image") return "IMG:" + t.alt;
      if (t.type === "linked-image")
        return "LIMG:" + t.alt;
      return t.text || "";
    }).join("");
  }
  const epoch = 1700000000;
  const when = new Date(epoch * 1000);
  const fmt = function (opts) {
    return new Intl.DateTimeFormat(undefined, opts)
      .format(when);
  };
  const soon = Math.floor(Date.now() / 1000) + 172800;
  const cases = {
    full: "at <t:" + epoch + ":F> ok",
    styles: "<t:" + epoch + ":t>|<t:" + epoch +
      ":T>|<t:" + epoch + ":d>|<t:" + epoch +
      ":D>|<t:" + epoch + ":f>|<t:" + epoch +
      ":s>|<t:" + epoch + ":S>|<t:" + epoch + ">",
    relative: "was <t:" + epoch + ":R> soon <t:" +
      soon + ":R>",
    custom: "wave <:wave:123456789> spin" +
      " <a:spin:987> named <:party_blob:42> end",
    mentions: "hey <@987654> <@!987654> <@&111>" +
      " in <#123456> ok",
    invalid: "at <t:abc:F> <t:" + epoch + ":Z>" +
      " <t:999999999999:F> <:wave:abc> ok",
    code: "`<t:" + epoch + ":F>` and <t:" + epoch +
      ":d>",
    inLink: "[meet <t:" + epoch +
      ":t>](https://example.com/x)",
    inSpoiler: "||at <t:" + epoch + ":t> <@987>|| end",
    table: "| When |\n|---|\n| <t:" + epoch + ":D> |",
    heading: "## Meet <t:" + epoch + ":d>\n\nbody",
    alt: "![chart <t:" + epoch +
      ":d>](https://example.com/i.png)",
    plain: "a < b and c > d, <tag> words, @anu #room",
  };
  const o = { expected: {
    F: fmt({weekday: "long", year: "numeric",
      month: "long", day: "numeric", hour: "numeric",
      minute: "2-digit"}),
    t: fmt({hour: "numeric", minute: "2-digit"}),
    d: fmt({year: "numeric", month: "numeric",
      day: "numeric"}),
  } };
  for (const [k, v] of Object.entries(cases)) {
    o[k] = {
      flat: flat(f.parseRichInline(v)),
      toks: f.parseRichInline(v),
      blocks: f.parseRichBlocks(v),
      links: f.extractEntryLinks(v),
      speech: f.readAloudSpeechText(v),
    };
  }
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        both = json.loads(proc.stdout)
        # Relative words may tick between the two runs;
        # everything else must agree exactly.
        for side in both:
            side["relative"]["flat"] = re.sub(
                r"\d+", "N", side["relative"]["flat"])
            side["relative"]["speech"] = re.sub(
                r"\d+", "N", side["relative"]["speech"])
            for tok in side["relative"]["toks"]:
                if tok.get("type") == "time":
                    tok["text"] = re.sub(
                        r"\d+", "N", tok["text"])
        self.assertEqual(both[0], both[1],
                         "UIs must agree")
        d = both[0]
        self.assertEqual(
            d["full"]["flat"],
            "at " + d["expected"]["F"] + " ok")
        time_toks = [t for t in d["full"]["toks"]
                     if t.get("type") == "time"]
        self.assertEqual(len(time_toks), 1)
        self.assertEqual(time_toks[0]["epoch"], 1700000000)
        self.assertEqual(time_toks[0]["style"], "F")
        self.assertEqual(
            time_toks[0]["datetime"],
            "2023-11-14T22:13:20.000Z")
        parts = d["styles"]["flat"].split("|")
        self.assertEqual(len(parts), 8)
        self.assertEqual(parts[0], d["expected"]["t"])
        self.assertEqual(parts[2], d["expected"]["d"])
        for part in parts:
            self.assertNotIn("<t:", part)
            self.assertTrue(part.strip())
        # Default style is the short date/time (f).
        self.assertEqual(parts[7], parts[4])
        self.assertRegex(d["relative"]["flat"],
                         r"was .*ago soon .*")
        self.assertNotIn("<t:", d["relative"]["flat"])
        self.assertEqual(
            d["custom"]["flat"],
            "wave \U0001F44B spin :spin:" +
            " named :party_blob: end")
        self.assertEqual(
            d["mentions"]["flat"],
            "hey @user @user @role in #channel ok")
        self.assertEqual(
            d["invalid"]["flat"],
            "at <t:abc:F> <t:1700000000:Z>" +
            " <t:999999999999:F> <:wave:abc> ok")
        self.assertTrue(
            d["code"]["flat"].startswith(
                "<t:1700000000:F> and "))
        self.assertNotIn("<t:1700000000:d>",
                         d["code"]["flat"])
        self.assertEqual(
            d["inLink"]["flat"],
            "meet " + d["expected"]["t"])
        self.assertEqual(
            d["inLink"]["links"],
            [{"href": "https://example.com/x",
              "label": "meet " + d["expected"]["t"]}])
        self.assertIn(d["expected"]["t"],
                      d["inSpoiler"]["flat"])
        self.assertNotIn("987", d["inSpoiler"]["speech"])
        self.assertNotIn(
            d["expected"]["t"], d["inSpoiler"]["speech"])
        self.assertEqual(d["table"]["blocks"][0]["type"],
                         "table")
        self.assertEqual(d["heading"]["blocks"][0]["type"],
                         "heading")
        self.assertEqual(
            d["alt"]["flat"],
            "IMG:chart " + d["expected"]["d"])
        self.assertEqual(
            d["plain"]["flat"],
            "a < b and c > d, <tag> words, @anu #room")
        # Speech speaks the time / mentions, never drops.
        self.assertIn("2023", d["full"]["speech"])
        self.assertNotIn("<t:", d["full"]["speech"])
        self.assertIn("@user", d["mentions"]["speech"])
        self.assertIn("#channel", d["mentions"]["speech"])
        self.assertIn("\U0001F44B", d["custom"]["speech"])
        self.assertRegex(d["relative"]["speech"], r"ago")


if __name__ == "__main__":
    unittest.main()
