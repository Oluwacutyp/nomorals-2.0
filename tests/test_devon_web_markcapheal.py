"""Devon web browser mark cap-before-clean order tails.

The server store heals squat rows before its caps
apply (consol59), but the browser cleaners for the
four synced mark lists truncated the raw list to
its cap BEFORE cleaning/deduping: a cap full of
junk or duplicate pin/saved/reminder/reaction rows
in a sync payload or transcript-export file pushed
the honest row past the cut, and the clean then
dropped the junk into an empty list -- the real
pin, saved message, reminder and reaction vanished
from both UIs even though the server still held
them. Sibling cleaners (recents, favourites,
outbox) already clean the whole list, then cap.

After: cleanPins/cleanSaved/cleanReminders/
cleanReactions clean and dedupe the whole list,
then cap what survives in the same order; honest
over-cap rows still cap. Landed not live.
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
NAMES = ("pins", "saved", "remind", "reactions")


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


SCRIPT = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const assert = require("assert");
const fill = (n, row) =>
  Array.from({length: n}, () => row);
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {pins: cleanPins, saved: cleanSaved," +
    " reminders: cleanReminders," +
    " reactions: cleanReactions, isPinned: isPinned," +
    " visiblePins: visiblePins, isSaved: isSaved," +
    " visibleSaved: visibleSaved," +
    " visibleReminders: visibleReminders," +
    " reactionFor: reactionFor," +
    " visibleReactions: visibleReactions};")();
  const junkPin = {id: "bad id!", role: "you",
    text: "x"};
  const honestPin = {id: "t-1", role: "you",
    text: "keep", seq: 1};
  const junkSaved = {id: "bad id!", role: "you",
    text: "x"};
  const honestSaved = {id: "t-2", role: "devon",
    text: "keep", seq: 2};
  const junkRem = {reminder_id: "t-9", id: "t-1",
    role: "you", text: "x",
    remind_at: 4102444700};
  const honestRem = {reminder_id: "r-1", id: "t-1",
    role: "you", text: "keep",
    remind_at: 4102444700, seq: 1};
  const junkReact = {id: "t-3", emoji: "💩"};
  const honestReact = {id: "t-3", emoji: "👍",
    seq: 3};
  const mode = process.argv[1];
  if (mode === "junk") {
    assert.deepStrictEqual(
      p.pins(fill(20, junkPin).concat([honestPin]))
        .map(r => r.id), ["t-1"]);
    assert.deepStrictEqual(
      p.saved(fill(200, junkSaved)
        .concat([honestSaved])).map(r => r.id),
      ["t-2"]);
    assert.deepStrictEqual(
      p.reminders(fill(50, junkRem)
        .concat([honestRem]))
        .map(r => r.reminder_id), ["r-1"]);
    assert.deepStrictEqual(
      p.reactions(fill(500, junkReact)
        .concat([honestReact]))
        .map(r => r.id + r.emoji), ["t-3👍"]);
  } else if (mode === "dupcap") {
    // Duplicate rows never evict the second honest.
    assert.deepStrictEqual(
      p.pins(fill(20, honestPin).concat(
        [{id: "t-7", role: "devon", text: "second",
          seq: 7}])).map(r => r.id), ["t-1", "t-7"]);
    assert.deepStrictEqual(
      p.reactions(fill(500, honestReact).concat(
        [{id: "t-8", emoji: "❤️", seq: 8}]))
        .map(r => r.id), ["t-3", "t-8"]);
    // Honest over-cap rows still cap, same order.
    const manyPins = Array.from({length: 25},
      (_, i) => ({id: "t-" + (i + 1), role: "you",
        text: "m" + i, seq: i + 1}));
    assert.deepStrictEqual(
      p.pins(manyPins).map(r => r.id),
      manyPins.slice(0, 20).map(r => r.id));
    const manySaved = Array.from({length: 205},
      (_, i) => ({id: "t-" + (i + 1), role: "you",
        text: "m" + i, seq: i + 1}));
    assert.strictEqual(p.saved(manySaved).length,
      200);
    // Newest saved first (consol66): the
    // 200 survivors are t-205..t-6.
    assert.strictEqual(
      p.saved(manySaved)[0].id, "t-205");
    assert.strictEqual(
      p.saved(manySaved)[199].id, "t-6");
    const manyRem = Array.from({length: 55},
      (_, i) => ({reminder_id: "r-" + (i + 1),
        id: "t-1", role: "you", text: "m" + i,
        remind_at: 4102444700 - i, seq: 1}));
    const cappedRem = p.reminders(manyRem);
    assert.strictEqual(cappedRem.length, 50);
    // Soonest 50 survivors (consol65: sort
    // by remind_at before the cap, like the
    // server store; far-future rows cap out).
    assert.strictEqual(
      cappedRem[0].reminder_id, "r-55");
    assert.strictEqual(
      cappedRem[49].reminder_id, "r-6");
    const manyReact = Array.from({length: 505},
      (_, i) => ({id: "t-" + (i + 1),
        emoji: "👍", seq: i + 1}));
    assert.strictEqual(
      p.reactions(manyReact).length, 500);
    assert.strictEqual(
      p.reactions(manyReact)[499].id, "t-500");
  } else if (mode === "doors") {
    const pinList = fill(20, junkPin)
      .concat([honestPin]);
    assert.strictEqual(p.isPinned(pinList, "t-1"),
      true);
    assert.deepStrictEqual(
      p.visiblePins(pinList, 0).map(r => r.id),
      ["t-1"]);
    const savedList = fill(200, junkSaved)
      .concat([honestSaved]);
    assert.strictEqual(p.isSaved(savedList, "t-2"),
      true);
    assert.deepStrictEqual(
      p.visibleSaved(savedList, 0).map(r => r.id),
      ["t-2"]);
    assert.deepStrictEqual(
      p.visibleReminders(
        fill(50, junkRem).concat([honestRem]), 0)
        .map(r => r.reminder_id), ["r-1"]);
    const reactList = fill(500, junkReact)
      .concat([honestReact]);
    assert.strictEqual(
      p.reactionFor(reactList, "t-3"), "👍");
    assert.deepStrictEqual(
      p.visibleReactions(reactList, 0)
        .map(r => r.id), ["t-3"]);
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""


class MarkCapHealTests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        blocks = [
            "\n".join(_extract(JS, m) for m in NAMES),
            "\n".join(_extract(CONSOLE, m)
                      for m in NAMES)]
        self.assertEqual(blocks[0], blocks[1])
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_junk_rows_do_not_evict_honest_marks(self):
        self._run("junk")

    def test_dup_rows_and_honest_cap_order(self):
        self._run("dupcap")

    def test_mark_doors_see_honest_after_junk(self):
        self._run("doors")


if __name__ == "__main__":
    unittest.main()
