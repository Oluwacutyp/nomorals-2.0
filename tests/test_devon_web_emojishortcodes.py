"""Devon web emoji shortcodes.

Before: ``:rocket:`` / ``:tada:`` / ``:+1:`` rendered as
literal colon soup in both UIs and read-aloud mangled
them into spaceless words (``ship:rocket:tada:``),
even though the same emoji sent as characters render
and speak fine.

After: known GitHub/Discord-style shortcodes render as
the emoji in both UIs (link labels, spoilers, tables,
headings and image alt included), ``flag_xx`` builds
the regional-indicator flag, and a ``skin-tone-N``
shortcode right after an emoji applies its modifier.
Unknown names, clock times, code spans and escaped
colons stay literal; speech speaks the emoji instead
of the mangled name, and the links panel lists the
visible emoji label. Raw text is unmutated.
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
class EmojiShortcodeTests(unittest.TestCase):
    def test_emoji_shortcodes_both_uis(self):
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
  const cases = {
    basic: "ship :rocket: :tada: :+1: :-1: :heart:" +
      " :fire: :eyes: :100: :warning:" +
      " :white_check_mark: :x: :bug: :sparkles: done",
    faces: ":joy: :thinking: :clap: :pray: :wave:" +
      " :muscle: :ok_hand: :raised_hands: :smile:",
    skin: ":wave::skin-tone-3: hi :skin-tone-3: bye",
    flag: ":flag_ng: :flag_us: :us: ok",
    unknown: ":not_a_real_emoji_xyz: and :banana_split:",
    time: "meet 12:30:45 sharp, ratio 1:2, key: value",
    code: "`:rocket:` and :rocket:",
    escaped: "\\:rocket: literal",
    inLink: "[:rocket: launch](https://example.com/x)",
    inSpoiler: "||:rocket: secret|| end",
    table: "| A |\n|---|\n| :rocket: cell |",
    heading: "## Launch :rocket:\n\nbody",
    alt: "![chart :rocket:](https://example.com/i.png)",
    urlPath: "see https://example.com/:rocket:/x now",
    email: "mail user@example.com at 9:30 ok",
    deflist: "Term :rocket:\n: definition here",
  };
  const o = {};
  for (const [k, v] of Object.entries(cases)) {
    o[k] = {
      flat: flat(f.parseRichInline(v)),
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
        self.assertEqual(both[0], both[1],
                         "UIs must agree")
        d = both[0]
        self.assertEqual(
            d["basic"]["flat"],
            "ship \U0001F680 \U0001F389 \U0001F44D "
            "\U0001F44E \u2764\uFE0F \U0001F525 "
            "\U0001F440 \U0001F4AF \u26A0\uFE0F "
            "\u2705 \u274C \U0001F41B \u2728 done")
        self.assertEqual(
            d["faces"]["flat"],
            "\U0001F602 \U0001F914 \U0001F44F "
            "\U0001F64F \U0001F44B \U0001F4AA "
            "\U0001F44C \U0001F64C \U0001F604")
        self.assertEqual(
            d["skin"]["flat"],
            "\U0001F44B\U0001F3FD hi :skin-tone-3: bye")
        self.assertEqual(
            d["flag"]["flat"],
            "\U0001F1F3\U0001F1EC "
            "\U0001F1FA\U0001F1F8 "
            "\U0001F1FA\U0001F1F8 ok")
        self.assertEqual(
            d["unknown"]["flat"],
            ":not_a_real_emoji_xyz: and :banana_split:")
        self.assertEqual(
            d["time"]["flat"],
            "meet 12:30:45 sharp, ratio 1:2, key: value")
        self.assertEqual(
            d["code"]["flat"], ":rocket: and \U0001F680")
        self.assertEqual(
            d["escaped"]["flat"], ":rocket: literal")
        self.assertEqual(
            d["inLink"]["flat"], "\U0001F680 launch")
        self.assertEqual(
            d["inLink"]["links"],
            [{"href": "https://example.com/x",
              "label": "\U0001F680 launch"}])
        self.assertEqual(
            d["inSpoiler"]["flat"],
            "\U0001F680 secret end")
        self.assertNotIn("rocket",
                         d["inSpoiler"]["speech"])
        # Blocks keep raw text; the inline pass over the
        # cell / heading words is what renders the emoji.
        self.assertEqual(d["table"]["blocks"][0]["type"],
                         "table")
        self.assertEqual(d["heading"]["blocks"][0]["type"],
                         "heading")
        self.assertEqual(
            d["alt"]["flat"], "IMG:chart \U0001F680")
        self.assertIn("https://example.com/:rocket:/x",
                      json.dumps(d["urlPath"]["links"]))
        self.assertEqual(
            d["email"]["flat"],
            "mail user@example.com at 9:30 ok")
        self.assertEqual(
            d["basic"]["speech"],
            "ship \U0001F680 \U0001F389 \U0001F44D "
            "\U0001F44E \u2764\uFE0F \U0001F525 "
            "\U0001F440 \U0001F4AF \u26A0\uFE0F "
            "\u2705 \u274C \U0001F41B \u2728 done")
        self.assertEqual(
            d["unknown"]["speech"],
            ":not_a_real_emoji_xyz: and :banana_split:")
        self.assertEqual(
            d["time"]["speech"],
            "meet 12:30:45 sharp, ratio 1:2, key: value")


if __name__ == "__main__":
    unittest.main()
