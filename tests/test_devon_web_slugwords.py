"""Devon web heading slug keeps visible underscore/Discord words.

Before: ``## snake_case guide`` minted ``snakecase-guide``
so the GitHub-style contents jump ``[go](#snake_case-guide)``
missed, in code spans, link labels, image alt and HTML
alike; a Discord mention heading ``## Hey <@123456> team``
minted ``hey--team`` while the heading rendered ``@user``
(speech likewise), so ``#hey-user-team`` missed, and an
unknown custom emoji's visible ``:my_emoji:`` name dropped
whole.  Emphasis underscores already dropped correctly.

After: an underscore between word characters, inside a
code span, or escaped rides the slug; emphasis/boundary
underscores drop.  Discord mention/role/channel forms
slug their rendered generic word and an unknown custom
emoji slugs its visible name, in both UIs.  The id never
rides the slug: code-span, escaped, invalid and
spoiler-hidden forms mint no generic word and no id, a
known custom emoji drops like a rendered shortcode, and
a timestamp drops rather than minting a locale/relative
date anchor that would rot.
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
class SlugWordsTests(unittest.TestCase):
    def test_slug_visible_words_both_uis(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join([
                _grab(source, "/* code-render:start",
                      "/* code-render:end */"),
                _grab(source, "/* rich-render:start",
                      "/* rich-render:end */"),
                _grab(source, "/* links-panel:start",
                      "/* links-panel:end */"),
                _grab(source, "function readAloudSpeechText",
                      "\n}\n"),
            ]))
        for name in ("code-render", "rich-render",
                     "links-panel"):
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
    "\nfunction stampParts() { return null; }" +
    ";return {parseRichBlocks, extractEntryLinks," +
    " readAloudSpeechText};")();
  const cases = {
    snake: "## snake_case guide\n\n" +
      "[go](#snake_case-guide)",
    snakeMulti: "## a_b_c and x_1_y",
    emUnder: "## _italic_ and __bold__ " +
      "and ___both___",
    emInner: "## _a_b_ end",
    trailUnder: "## word_ and _word",
    codeSnake: "## Run `snake_case` now",
    codeUnder: "## Run `_x_` now",
    escUnder: "## \\_x\\_ end",
    altSnake: "## ![snake_case alt]" +
      "(https://example.com/i.png) guide",
    linkSnake: "## [snake_case docs]" +
      "(https://example.com) guide",
    htmlSnake: "## <b>snake_case</b> guide",
    shortUnknown: "## :my_emoji: party",
    mention: "## Hey <@123456> team\n\n" +
      "[go](#hey-user-team)",
    mentionNick: "## Hey <@!123456> team",
    role: "## Hey <@&123456> team",
    channel: "## In <#123456> today",
    customUnknown: "## Party <:my_emoji:123456> time",
    customAnim: "## Party <a:wave_hand:123456> time",
    customKnown: "## Party <:smile:123456> time",
    timestamp: "## Party <t:1893456000:D> time",
    codeMention: "## Run `<@123456>` now",
    escMention: "## \\<@123456> team",
    spoilerMention: "## Hey ||<@123456> secret|| team",
    spoilerSnake: "## snake_case " +
      "||hidden_words|| end",
    invalidMention: "## Hey <@abc> team"
  };
  const o = {};
  Object.keys(cases).forEach(function (k) {
    const t = cases[k];
    o[k] = {
      anchors: f.parseRichBlocks(t)
        .filter(function (b) {
          return b.type === "heading"; })
        .map(function (b) { return b.anchor; }),
      links: f.extractEntryLinks(t),
      speech: f.readAloudSpeechText(t)
    };
  });
  return o;
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1],
                         "both UIs must agree")
        o = results[0]
        want = {
            "snake": ["snake_case-guide"],
            "snakeMulti": ["a_b_c-and-x_1_y"],
            "emUnder": ["italic-and-bold-and-both"],
            "emInner": ["a_b-end"],
            "trailUnder": ["word-and-word"],
            "codeSnake": ["run-snake_case-now"],
            "codeUnder": ["run-_x_-now"],
            "escUnder": ["_x_-end"],
            "altSnake": ["snake_case-alt-guide"],
            "linkSnake": ["snake_case-docs-guide"],
            "htmlSnake": ["snake_case-guide"],
            "shortUnknown": ["my_emoji-party"],
            "mention": ["hey-user-team"],
            "mentionNick": ["hey-user-team"],
            "role": ["hey-role-team"],
            "channel": ["in-channel-today"],
            "customUnknown": ["party-my_emoji-time"],
            "customAnim": ["party-wave_hand-time"],
            "customKnown": ["party--time"],
            "timestamp": ["party--time"],
            "codeMention": ["run--now"],
            "escMention": ["-team"],
            "spoilerMention": ["hey--team"],
            "spoilerSnake": ["snake_case--end"],
            "invalidMention": ["hey--team"],
        }
        for case, anchors in want.items():
            self.assertEqual(o[case]["anchors"], anchors,
                             case)
            for anchor in anchors:
                self.assertNotIn("123456", anchor, case)
                self.assertNotIn("hidden", anchor, case)
                self.assertNotIn("secret", anchor, case)
        # Internal jumps never list; speech unchanged.
        self.assertEqual(o["snake"]["links"], [])
        self.assertEqual(o["mention"]["links"], [])
        self.assertIn("snake_case guide",
                      o["snake"]["speech"])
        self.assertIn("Hey @user team",
                      o["mention"]["speech"])


if __name__ == "__main__":
    unittest.main()
