"""Devon web inline player vs sync rebuild (audit21).

Before: every transcript rebuild (any new message, edit or
delete syncing in) cleared the log and recreated every inline
audio/video element from scratch - a voice note or video
playing in the transcript stopped dead and lost its position
whenever anything else synced, and its bytes were refetched.
The voice/video panels and read-aloud already guard against
this; the inline player did not.

After: a pure inlinePlayerAdoptPlan (both UIs) decides which
active inline players survive a rebuild - only audio/video
whose media still sits in a non-deleted retained entry.
The rebuild stashes active players before clearing, reattaches
the same node (resuming if it was playing), and stops/drops
players whose entry was deleted or cleared.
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


@unittest.skipUnless(shutil.which("node"), "node required")
class InlinePlayerTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* inlineplayer:start.*?"
            r"/\* inlineplayer:end \*/", source, re.S)
        self.assertIsNotNone(match, "inlineplayer block")
        return match.group(0)

    def test_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {inlinePlayerKey," +
    " inlinePlayerAdoptPlan};")();
  const entries = [
    {id: "e1", role: "devon",
     media: {id: "m1", kind: "audio"}},
    {id: "e2", role: "you", deleted: true,
     attachments: [{id: "m2", kind: "video"}]},
    {id: "e3", role: "you",
     attachments: [{id: "m3", kind: "image"},
                   {id: "m4", kind: "video"}]},
  ];
  const plan = f.inlinePlayerAdoptPlan(
    ["audio:m1", "video:m2", "video:m4",
     "audio:m4", "audio:gone", "junk", "audio:m1"],
    entries);
  return {
    keyAudio: f.inlinePlayerKey("m1", "audio") ===
      "audio:m1",
    keyVideo: f.inlinePlayerKey("m-2_x", "video") ===
      "video:m-2_x",
    keyImage: f.inlinePlayerKey("m3", "image") === "",
    keyJunk: f.inlinePlayerKey("m 1", "audio") === "" &&
      f.inlinePlayerKey("", "audio") === "" &&
      f.inlinePlayerKey(null, "audio") === "" &&
      f.inlinePlayerKey("m1", "document") === "",
    keepSurvivors: JSON.stringify(plan.keep) ===
      JSON.stringify(["audio:m1", "video:m4"]),
    dropDeletedGoneKindMismatch:
      JSON.stringify(plan.drop) === JSON.stringify(
        ["video:m2", "audio:m4", "audio:gone", "junk"]),
    emptySaved: JSON.stringify(
      f.inlinePlayerAdoptPlan([], entries)) ===
      JSON.stringify({keep: [], drop: []}),
    junkInputs: JSON.stringify(
      f.inlinePlayerAdoptPlan(null, null)) ===
      JSON.stringify({keep: [], drop: []}) &&
      f.inlinePlayerAdoptPlan(["audio:m1"], null)
        .drop.length === 1,
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        for key, value in results[0].items():
            self.assertTrue(value, key)

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            # Stash before clear, adopt on render, drop
            # unadopted: defined + called in both UIs.
            self.assertTrue(
                source.count("stashInlinePlayers") >= 2, name)
            self.assertTrue(
                source.count("adoptInlinePlayer") >= 2, name)
            self.assertTrue(
                source.count("dropInlinePlayers") >= 2, name)
            self.assertTrue(
                "data-inline-player" in source, name)


if __name__ == "__main__":
    unittest.main()
