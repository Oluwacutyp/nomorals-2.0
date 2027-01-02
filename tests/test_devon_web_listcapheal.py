"""Devon web list cap-before-clean tails.

Consol60-63 healed the mark/activity/attachment
cleaners, but the remaining list consumers still
sliced the raw list to its cap before cleaning:
filterPins/filterSaved/filterReminders sliced the
retained-id list to 500 (junk, bad-id or duplicate
ids made an honest pin/saved/reminder read as
outside the retained window), buildThread and
buildThreadsPanel sliced entries to 500 (junk,
duplicate or undelivered rows made an honest
thread vanish / read as not retained),
searchIdSet sliced to 1000 (the saved/pinned
search filter missed the honest entry),
cleanImportEntry sliced entry reminders to ten
and parseTranscriptImport sliced entries to 5000
(junk rows in an export file evicted the honest
reminder/entry from the preview), and
homeDeviceBreakdown sliced items to 10000 (junk
rows erased the named-device breakdown).

After: every consumer cleans (and dedupes by
valid id where ids ride) the whole list and caps
the survivors in the same order; honest over-cap
rows still cap. Landed not live.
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
NAMES = ("timestamps", "reply-quote", "pins", "saved",
         "remind", "thread", "threads-panel",
         "reactions", "transcript-export",
         "import-preview", "search-filters",
         "home-overview")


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
    "; return {filterPins: filterPins," +
    " filterSaved: filterSaved," +
    " filterReminders: filterReminders," +
    " buildThread: buildThread," +
    " buildThreadsPanel: buildThreadsPanel," +
    " searchIdSet: searchIdSet," +
    " entryMatchesSearchFilters:" +
    " entryMatchesSearchFilters," +
    " parseTranscriptImport: parseTranscriptImport," +
    " homeDeviceBreakdown: homeDeviceBreakdown};")();
  const junk500 = Array.from({length: 500}, () => null);
  const bad500 = Array.from({length: 500},
    (_, i) => "bad id " + i);
  const dup500 = Array.from({length: 500}, () => "dup1");
  const pin = [{id: "honest1", role: "you", seq: 5,
    text: "honest pin"}];
  const saved = [{id: "honest1", role: "you", seq: 5,
    text: "honest saved"}];
  const rem = [{reminder_id: "r-honest", id: "honest1",
    remind_at: 1893456000, role: "you", seq: 5,
    text: "honest rem"}];
  const honest = {id: "honest1", role: "you", seq: 5,
    text: "honest thread root"};
  const reply = {id: "reply1", role: "devon", seq: 6,
    text: "honest reply",
    quote: {id: "honest1", role: "you",
      text: "honest thread root"}};
  const junkEntries = Array.from({length: 500},
    () => null);
  const dupEntries = Array.from({length: 500}, () =>
    ({id: "dup1", role: "you", seq: 1, text: "dup"}));
  const undel = Array.from({length: 500}, (_, i) =>
    ({id: "undel" + i, role: "you", seq: 1, text: "u",
      undelivered: true}));
  const junk1000 = Array.from({length: 1000},
    () => null);
  const dup1000 = Array.from({length: 1000},
    () => ({id: "dup1"}));
  function imp(entries) {
    return p.parseTranscriptImport(JSON.stringify({
      kind: "devon-transcript-export", version: 2,
      entries: entries}));
  }
  function impEntry(rems) {
    return {id: "honest1", role: "you", seq: 5,
      ts: 1767225600, text: "honest import",
      reminders: rems};
  }
  const honestRem = {reminder_id: "r-honest",
    remind_at: 1893456000};
  const mode = process.argv[1];
  if (mode === "junkcap") {
    for (const rows of [junk500, bad500]) {
      const ids = rows.concat(["honest1"]);
      assert.strictEqual(p.filterPins(
        pin, 0, "", "all", "all", ids).retained, 1);
      assert.strictEqual(p.filterPins(
        pin, 0, "", "all", "all", ids)
        .items[0].retained, true);
      assert.strictEqual(p.filterSaved(
        saved, 0, "", "all", "all", ids).retained, 1);
      assert.strictEqual(p.filterReminders(
        rem, 0, "", "all", "all", ids).retained, 1);
    }
    const thread = p.buildThread(
      junkEntries.concat([honest, reply]), "honest1");
    assert.ok(thread);
    assert.strictEqual(thread.items.length, 2);
    assert.ok(p.buildThread(
      undel.concat([honest]), "honest1"));
    const panel = p.buildThreadsPanel(
      junkEntries.concat([honest, reply]), 0, "", "");
    assert.strictEqual(panel.total, 1);
    assert.strictEqual(
      p.searchIdSet(junk1000.concat(["honest1"]))
        .honest1, true);
    assert.strictEqual(p.entryMatchesSearchFilters(
      honest, {saved: true},
      junk1000.concat(["honest1"]), [], 0, ""), true);
    const rems = imp([impEntry(
      Array.from({length: 10}, () => null)
        .concat([honestRem]))])
      .preview.entries[0].reminders;
    assert.deepStrictEqual(
      rems.map(r => r.reminder_id), ["r-honest"]);
    const junk5000 = Array.from({length: 5000},
      () => null);
    const r = imp(junk5000.concat(
      [impEntry([honestRem])]));
    assert.strictEqual(r.preview.summary.total, 1);
    assert.strictEqual(r.preview.summary.dropped,
      5000);
    assert.strictEqual(
      r.preview.entries[0].id, "honest1");
    const home = p.homeDeviceBreakdown({items:
      Array.from({length: 10000}, () => null)
        .concat([{deviceName: "Phone"}])});
    assert.deepStrictEqual(home.devices,
      [{name: "Phone", count: 1}]);
  } else if (mode === "dupcap") {
    const ids = dup500.concat(["honest1"]);
    assert.strictEqual(p.filterPins(
      pin, 0, "", "all", "all", ids).retained, 1);
    assert.strictEqual(p.filterSaved(
      saved, 0, "", "all", "all", ids).retained, 1);
    assert.strictEqual(p.filterReminders(
      rem, 0, "", "all", "all", ids).retained, 1);
    assert.ok(p.buildThread(
      dupEntries.concat([honest]), "honest1"));
    assert.strictEqual(p.buildThreadsPanel(
      dupEntries.concat([honest, reply]),
      0, "", "").total, 1);
    assert.strictEqual(
      p.searchIdSet(dup1000.concat([{id: "honest1"}]))
        .honest1, true);
    const rems = imp([impEntry(
      Array.from({length: 10}, () =>
        ({reminder_id: "r-dup",
          remind_at: 1893456000}))
        .concat([honestRem]))])
      .preview.entries[0].reminders;
    assert.deepStrictEqual(
      rems.map(r => r.reminder_id),
      ["r-dup", "r-honest"]);
  } else if (mode === "honestcap") {
    const manyIds = Array.from({length: 502},
      (_, i) => "id" + i);
    assert.strictEqual(p.filterPins(
      [{id: "id501", role: "you", seq: 5, text: "x"}],
      0, "", "all", "all", manyIds).retained, 0);
    assert.strictEqual(p.filterPins(
      [{id: "id499", role: "you", seq: 5, text: "x"}],
      0, "", "all", "all", manyIds).retained, 1);
    const manyThread = Array.from({length: 502},
      (_, i) => ({id: "t" + i, role: "you",
        seq: i + 1, text: "m" + i}));
    /* Newest 500 survive (consol68): the latest
     * entry opens, and the focus always does. */
    assert.ok(p.buildThread(manyThread, "t501"));
    assert.ok(p.buildThread(manyThread, "t499"));
    assert.ok(p.buildThread(manyThread, "t0"));
    const manyPairs = [];
    for (let i = 0; i < 251; i++) {
      manyPairs.push({id: "root" + i, role: "you",
        seq: i * 2 + 1, text: "root" + i});
      manyPairs.push({id: "rep" + i, role: "devon",
        seq: i * 2 + 2, text: "rep" + i,
        quote: {id: "root" + i, role: "you",
          text: "root" + i}});
    }
    assert.strictEqual(p.buildThreadsPanel(
      manyPairs, 0, "", "").total, 250);
    const manySearch = Array.from({length: 1002},
      (_, i) => "id" + i);
    assert.strictEqual(
      p.searchIdSet(manySearch).id1001, undefined);
    assert.strictEqual(
      p.searchIdSet(manySearch).id999, true);
    const manyRems = Array.from({length: 12},
      (_, i) => ({reminder_id: "r" + i,
        remind_at: 1893456000}));
    assert.deepStrictEqual(
      imp([impEntry(manyRems)])
        .preview.entries[0].reminders
        .map(r => r.reminder_id),
      manyRems.slice(0, 10).map(r => r.reminder_id));
    const manyEntries = Array.from({length: 5002},
      (_, i) => ({id: "e" + i, role: "you",
        seq: i + 1, text: "m" + i}));
    const r = imp(manyEntries);
    assert.strictEqual(r.preview.summary.total, 5000);
    assert.strictEqual(r.preview.summary.dropped, 2);
    assert.strictEqual(
      r.preview.entries[4999].id, "e4999");
    const manyDevices = Array.from({length: 10002},
      (_, i) => ({deviceName:
        i < 10001 ? "Phone" : "Tablet"}));
    assert.deepStrictEqual(
      p.homeDeviceBreakdown({items: manyDevices})
        .devices, [{name: "Phone", count: 10000}]);
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""


class ListCapHealTests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        for marker in NAMES:
            if marker == "reply-quote":
                continue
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

    def test_junk_rows_do_not_evict_honest(self):
        self._run("junkcap")

    def test_duplicate_rows_do_not_evict_honest(self):
        self._run("dupcap")

    def test_honest_cap_order_unchanged(self):
        self._run("honestcap")


if __name__ == "__main__":
    unittest.main()
