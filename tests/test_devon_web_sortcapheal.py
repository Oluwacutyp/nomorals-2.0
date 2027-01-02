"""Devon web cap-before-sort tails.

The server loads scheduled/reminders sorted by due
time before capping at fifty (soonest first), but
the browser cleaners capped in input order before
sorting: scheduledCleanList stopped at fifty raw
rows and cleanReminders sliced fifty before its
remind_at sort, so fifty far-future rows evicted
the soonest scheduled send / reminder from both
UIs. Transcript stats capped sentDevices at the
first twelve names seen and its lines sliced
twelve before sorting by count, so the busiest
device vanished behind twelve one-offs. The
server _clean_media_list still sliced the raw
attachments list to ten before cleaning (the
browser consumers were healed in consol62/63),
so ten junk/duplicate rows evicted the honest
descriptor from synced history.

After: every consumer cleans the whole list,
sorts by due time / count where that is the
order, and caps the survivors; honest over-cap
rows still cap in that order. Landed not live.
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
NAMES = ("timestamps", "scheduled", "remind",
         "transcript-stats")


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
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {scheduledCleanList: scheduledCleanList," +
    " cleanReminders: cleanReminders," +
    " buildTranscriptStats: buildTranscriptStats," +
    " transcriptStatsLines: transcriptStatsLines};")();
  const farSched = Array.from({length: 50}, (_, i) =>
    ({id: "s" + i, text: "far " + i,
      send_at: 1893456000 + i * 86400}));
  const soonSched = {id: "soon", text: "soonest",
    send_at: 1767225600};
  const farRem = Array.from({length: 50}, (_, i) =>
    ({reminder_id: "r" + i, id: "e" + i,
      remind_at: 1893456000 + i * 86400,
      role: "you", text: "far " + i}));
  const soonRem = {reminder_id: "r-soon",
    id: "e-soon", remind_at: 1767225600,
    role: "you", text: "soonest"};
  const mode = process.argv[1];
  if (mode === "soonest") {
    const sched = p.scheduledCleanList(
      farSched.concat([soonSched]));
    assert.strictEqual(sched.length, 50);
    assert.strictEqual(sched[0].id, "soon");
    assert.strictEqual(sched[49].id, "s48");
    const rems = p.cleanReminders(
      farRem.concat([soonRem]));
    assert.strictEqual(rems.length, 50);
    assert.strictEqual(rems[0].reminder_id, "r-soon");
    assert.strictEqual(rems[49].reminder_id, "r48");
  } else if (mode === "devices") {
    const devices = Array.from({length: 12}, (_, i) =>
      ({name: "Dev" + i, count: 1}))
      .concat([{name: "Phone", count: 99}]);
    const stats = {total: 1, you: 1, devon: 0,
      characters: 1, sentDevices: devices,
      attachments: 0, voice: 0,
      media: {image: 0, audio: 0, video: 0,
        document: 0},
      saved: 0, savedOutside: 0, pinned: 0,
      pinnedOutside: 0, reminders: 0,
      remindersOutside: 0, reactions: 0,
      reactionsOutside: 0, reactionKinds: {}};
    const line = p.transcriptStatsLines(stats)
      .filter(l => l.indexOf("sent on") >= 0)[0];
    assert.ok(line.indexOf("Phone ×99") >= 0, line);
    assert.strictEqual(
      line.indexOf("Phone ×99"),
      line.indexOf("sent on ") + 8, line);
  } else if (mode === "honestcap") {
    const manySched = Array.from({length: 52},
      (_, i) => ({id: "s" + i, text: "m" + i,
        send_at: 1767225600 + i * 86400}));
    const sched = p.scheduledCleanList(
      manySched.slice().reverse());
    assert.deepStrictEqual(sched.map(x => x.id),
      manySched.slice(0, 50).map(x => x.id));
    const manyRem = Array.from({length: 52},
      (_, i) => ({reminder_id: "r" + i,
        id: "e" + i,
        remind_at: 1767225600 + i * 86400,
        role: "you", text: "m" + i}));
    const rems = p.cleanReminders(
      manyRem.slice().reverse());
    assert.deepStrictEqual(
      rems.map(x => x.reminder_id),
      manyRem.slice(0, 50).map(x => x.reminder_id));
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""


class SortCapHealTests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        for marker in NAMES:
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        blocks = [
            "\n".join(_extract(JS, m) for m in NAMES),
            "\n".join(_extract(CONSOLE, m)
                      for m in NAMES)]
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_soonest_survives_far_future_cap(self):
        self._run("soonest")

    def test_busiest_device_survives_stats_cap(self):
        self._run("devices")

    def test_honest_cap_order_unchanged(self):
        self._run("honestcap")

    def test_server_media_junk_does_not_evict(self):
        honest = {"id": "honest1", "kind": "image",
                  "name": "a.png"}
        junk = [None] * 10
        dup = [{"id": "dup1", "kind": "image",
                "name": "d.png"}] * 10
        self.assertEqual(
            [d["id"] for d in
             web_mod._clean_media_list(junk + [honest])],
            ["honest1"])
        self.assertEqual(
            [d["id"] for d in
             web_mod._clean_media_list(dup + [honest])],
            ["dup1", "honest1"])
        many = [{"id": "m%d" % i, "kind": "image"}
                for i in range(12)]
        self.assertEqual(
            [d["id"] for d in
             web_mod._clean_media_list(many)],
            ["m%d" % i for i in range(10)])


if __name__ == "__main__":
    unittest.main()
