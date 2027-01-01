"""Devon web emoji picker in the composer.

Before: neither web composer offered any emoji insertion —
the owner had to use an OS picker or copy emoji from
elsewhere, and reactions were the only emoji in either UI.

After: an Emoji button in both composers opens a picker with
a curated in-page catalog (no external assets, no fetch),
search by name/keyword, a persisted recent row, insert at
the caret (replacing any selection), Esc/outside-click
close, and arrow-key grid navigation. Inserting saves the
draft like typing does and never sends.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class EmojiLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* emoji:start.*?/\* emoji:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(self._extract(JS), self._extract(CONSOLE),
                         "pure emoji block must be identical")
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {EMOJI_CATALOG, emojiKnown, emojiName," +
    " cleanEmojiRecents, emojiNextRecents, emojiSearch," +
    " emojiInsert, emojiMove};")();
  const fire = f.emojiSearch("fire", 96);
  const loveHeart = f.emojiSearch("love heart", 96);
  return {
    catalog: f.EMOJI_CATALOG.length,
    unique: new Set(f.EMOJI_CATALOG.map(e => e[0])).size,
    known: [f.emojiKnown("\\u{1F525}"), f.emojiKnown("x"),
      f.emojiKnown(""), f.emojiKnown(7), f.emojiKnown(null)],
    name: f.emojiName("\\u{1F525}"),
    nameBad: f.emojiName("x"),
    cleaned: f.cleanEmojiRecents(
      ["\\u{1F525}", "junk", "\\u{1F525}", "\\u2764\\uFE0F", 3]),
    cleanedBad: f.cleanEmojiRecents("nope"),
    cleanedCap: f.cleanEmojiRecents(
      f.EMOJI_CATALOG.map(e => e[0])).length,
    next: f.emojiNextRecents(
      ["\\u2764\\uFE0F", "\\u{1F525}"], "\\u{1F525}"),
    nextBad: f.emojiNextRecents(["\\u{1F525}"], "junk"),
    empty: f.emojiSearch("", 5).map(i => i.e),
    emptyCap: f.emojiSearch("", 9999).length,
    fire: fire.map(i => i.name),
    loveHeart: loveHeart.map(i => i.name),
    noMatch: f.emojiSearch("zzzznope", 96),
    badQuery: f.emojiSearch(42, 3).length,
    insertMid: f.emojiInsert("hello world", 5, 5, "\\u{1F525}"),
    insertReplace: f.emojiInsert("hello world", 6, 11,
      "\\u{1F525}"),
    insertEnd: f.emojiInsert("hi", null, null, "\\u{1F525}"),
    insertSwap: f.emojiInsert("hello", 4, 1, "\\u{1F525}"),
    insertClamp: f.emojiInsert("hi", 99, 99, "\\u{1F525}"),
    insertBad: f.emojiInsert("hi", 0, 0, "junk"),
    insertBadText: f.emojiInsert(7, 0, 0, "\\u{1F525}"),
    moves: [f.emojiMove(0, 16, 1), f.emojiMove(15, 16, 1),
      f.emojiMove(0, 16, -1), f.emojiMove(0, 16, 8),
      f.emojiMove(3, 16, -8), f.emojiMove(-1, 16, 1),
      f.emojiMove(-1, 16, -1), f.emojiMove(0, 0, 1)]
  };
});
console.log(JSON.stringify(out));
"""
        raw = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)
        first, second = json.loads(raw.stdout)
        self.assertEqual(first, second)
        self.assertGreaterEqual(first["catalog"], 120)
        self.assertEqual(first["catalog"], first["unique"])
        self.assertEqual(first["known"],
                         [True, False, False, False, False])
        self.assertEqual(first["name"], "fire")
        self.assertEqual(first["nameBad"], "")
        self.assertEqual(first["cleaned"], ["\U0001F525", "❤️"])
        self.assertEqual(first["cleanedBad"], [])
        self.assertEqual(first["cleanedCap"], 16)
        self.assertEqual(first["next"], ["\U0001F525", "❤️"])
        self.assertEqual(first["nextBad"], ["\U0001F525"])
        self.assertEqual(len(first["empty"]), 5)
        self.assertEqual(first["emptyCap"], first["catalog"])
        self.assertEqual(first["fire"][0], "fire")
        self.assertTrue(first["loveHeart"])
        self.assertTrue(all("heart" in n
                            for n in first["loveHeart"]))
        self.assertEqual(first["noMatch"], [])
        self.assertEqual(first["badQuery"], 3)
        self.assertEqual(first["insertMid"],
                         {"text": "hello\U0001F525 world",
                          "caret": 7})
        self.assertEqual(first["insertReplace"],
                         {"text": "hello \U0001F525", "caret": 8})
        self.assertEqual(first["insertEnd"],
                         {"text": "hi\U0001F525", "caret": 4})
        self.assertEqual(first["insertSwap"],
                         {"text": "h\U0001F525o", "caret": 3})
        self.assertEqual(first["insertClamp"],
                         {"text": "hi\U0001F525", "caret": 4})
        self.assertIsNone(first["insertBad"])
        self.assertIsNone(first["insertBadText"])
        self.assertEqual(first["moves"],
                         [1, 0, 15, 8, 11, 0, 15, -1])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            for needle in ("emojiSearch(", "emojiInsert(",
                           "emojiNextRecents(",
                           "cleanEmojiRecents(", "emojiMove(",
                           "No emoji matches", "Recent",
                           "aria-expanded", "Escape"):
                self.assertIn(needle, source)
        self.assertIn('id="chat-emoji-btn"', HTML)
        self.assertIn('id="chat-emoji-search"', HTML)
        self.assertIn('id="chat-emoji-grid"', HTML)
        self.assertIn(".chat-emoji-grid", CSS)
        self.assertIn('id="emojibtn"', CONSOLE)
        self.assertIn('id="emojisearch"', CONSOLE)
        self.assertIn('id="emojigrid"', CONSOLE)
        self.assertIn("button.emojiitem", CONSOLE)
        # Inserting never sends and saves the draft, both UIs.
        pick = JS.split("function emojiPick")[1].split(
            "function emojiSetOpen")[0]
        self.assertNotIn("requestSubmit", pick)
        self.assertIn("saveDraft()", pick)
        cpick = CONSOLE.split("function emojiPick")[1].split(
            "function emojiSetOpen")[0]
        self.assertNotIn("requestSubmit", cpick)
        self.assertIn("saveDraft()", cpick)
        # No external assets for the picker.
        for source in (JS, CONSOLE, HTML):
            self.assertNotIn("emoji-api", source)
        script = re.search(r"<script>(.*)</script>", CONSOLE, re.S)
        self.assertIsNotNone(script)
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False) as fh:
            fh.write(script.group(1))
            tmp = fh.name
        raw = subprocess.run(["node", "--check", tmp],
                             capture_output=True, text=True,
                             timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)


if __name__ == "__main__":
    unittest.main()
