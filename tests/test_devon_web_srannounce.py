"""Devon web screen-reader announcements.

Before: both UIs put aria-live="polite" on the whole
transcript log, and every render rebuilds that log from
scratch (log.innerHTML = "" then re-append every entry).
A screen reader therefore hears the entire transcript
re-announced as additions on every poll/edit/reaction
render, drowning the one genuinely new message.

After: the log itself is not a live region. A visually
hidden polite announcer speaks only genuinely new Devon
messages that arrive after the first render baseline:
never history, never the user's own sends, never edits
or rebuilds of already-seen entries, never junk.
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
INDEX = (ROOT / "web/vercel/index.html").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class SrAnnounceTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* sr-announce:start.*?"
            r"/\* sr-announce:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_announce_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure announce block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {srAnnouncePlan};")();
  const p = f.srAnnouncePlan;
  const hist = [
    {role: "you", seq: 1, text: "hi"},
    {role: "devon", seq: 2, text: "old reply"},
  ];
  const base = p(null, hist);
  const rebuild = p(base, hist);
  const edited = p(base, [
    {role: "you", seq: 1, text: "hi"},
    {role: "devon", seq: 2, text: "old reply (edited)"},
  ]);
  const own = p(base, hist.concat([
    {role: "you", seq: 3, text: "mine"}]));
  const one = p(base, hist.concat([
    {role: "devon", seq: 3, text: "  fresh\\n  answer  "}]));
  const again = p(one, hist.concat([
    {role: "devon", seq: 3, text: "fresh answer"}]));
  const many = p(base, hist.concat([
    {role: "devon", seq: 3, text: "a"},
    {role: "devon", seq: 4, text: "b"},
    {role: "devon", seq: 5, text: "c", deleted: true},
  ]));
  const mediaOnly = p(base, hist.concat([
    {role: "devon", seq: 3, text: ""}]));
  const junk = p(base, [
    null, "x", {role: "devon", seq: "9", text: "no"},
    {role: "devon", seq: NaN, text: "no"},
    {role: "system", seq: 9, text: "no"},
  ]);
  const junkState = p({ready: "yes", seq: "9"}, hist);
  const long = p(base, hist.concat([
    {role: "devon", seq: 3, text: "x".repeat(400)}]));
  return {base, rebuild, edited, own, one, again, many,
          mediaOnly, junk, junkState,
          longText: long.text, longSeq: long.seq};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for r in json.loads(proc.stdout):
            # First render is a silent baseline: history is
            # never announced.
            self.assertEqual(r["base"],
                             {"ready": True, "seq": 2, "text": ""})
            # Rebuilds, edits and own sends stay silent.
            for key in ("rebuild", "edited", "own", "again",
                        "junk"):
                self.assertEqual(r[key]["text"], "", key)
            self.assertEqual(r["one"]["text"],
                             "Devon: fresh answer")
            self.assertEqual(r["one"]["seq"], 3)
            # A batch announces once, as a count; deleted
            # entries do not count.
            self.assertEqual(r["many"]["text"],
                             "2 new messages from Devon")
            self.assertEqual(r["many"]["seq"], 5)
            self.assertEqual(r["mediaOnly"]["text"],
                             "Devon sent a message")
            # Junk state re-baselines silently.
            self.assertEqual(r["junkState"],
                             {"ready": True, "seq": 2, "text": ""})
            # Snippets are bounded.
            self.assertTrue(len(r["longText"]) <= 150)
            self.assertEqual(r["longSeq"], 3)

    def test_wiring_both_uis(self):
        # The rebuilt log is no longer a live region in
        # either UI; a hidden announcer is.
        self.assertTrue('id="log" aria-live' not in CONSOLE)
        self.assertTrue('id="chat-log" class="chat-log" '
                        'aria-live' not in INDEX)
        self.assertTrue('id="srannouncer"' in CONSOLE)
        self.assertTrue('id="chat-sr-announcer"' in INDEX)
        for src in (JS, CONSOLE):
            self.assertTrue("srAnnouncePlan" in src)
            self.assertTrue("announceNewMessages" in src)


if __name__ == "__main__":
    unittest.main()
