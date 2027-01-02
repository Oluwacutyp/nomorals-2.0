"""Devon web duplicate transcript rows.

Consol69/70 healed duplicate snapshot rows, but
the transcript itself never deduped: a persisted
stale copy beside its deleted tombstone rendered
both (deleted words resurrected), a stale copy
beside its edited replacement showed both texts,
duplicate copies filled the retained 100 and
evicted honest entries at load/save, and an
update mapped every duplicate to itself so the
copies multiplied forever.

After: duplicate entry ids collapse to one row
in both UIs -- higher seq wins, then deleted
over edited over plain, later copy wins ties;
no-id local rows are never collapsed. Load and
save dedupe before the 100 cap, and an update
collapses its duplicates to one. Landed not
live.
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
    "; return {dedupe: dedupeTranscriptEntries," +
    " update: applyTranscriptUpdate};")();
  const mode = process.argv[1];
  const plain = {id: "e1", role: "you", seq: 1,
    text: "stale words"};
  const edited = {id: "e1", role: "you", seq: 1,
    text: "edited words", edited: true};
  const gone = {id: "e1", role: "you", seq: 1,
    text: "", deleted: true};
  if (mode === "state") {
    // Deleted wins over stale plain, either order.
    let out = p.dedupe([plain, gone]);
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].deleted, true);
    out = p.dedupe([gone, plain]);
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].deleted, true);
    // Edited wins over stale plain, either order.
    out = p.dedupe([edited, plain]);
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].text, "edited words");
    out = p.dedupe([plain, edited]);
    assert.strictEqual(out[0].text, "edited words");
    // Higher seq copy wins; no-id rows never merge.
    out = p.dedupe([
      {id: "e2", role: "devon", seq: 5, text: "new"},
      {id: "e2", role: "devon", seq: 3, text: "old"},
      {role: "devon", text: "local one"},
      {role: "devon", text: "local two"}]);
    assert.strictEqual(out.length, 3);
    assert.strictEqual(out[0].text, "new");
  } else if (mode === "cap") {
    // 100 duplicate copies must not evict the
    // honest entry ahead of them at the cap.
    const rows = [{id: "honest", role: "you",
      seq: 1, text: "honest"}];
    for (let i = 0; i < 100; i++)
      rows.push({id: "dup", role: "devon", seq: 2,
        text: "copy " + i});
    const kept = p.dedupe(rows).slice(-100);
    assert.strictEqual(kept.length, 2);
    assert.strictEqual(kept[0].id, "honest");
    assert.strictEqual(kept[1].text, "copy 99");
  } else if (mode === "update") {
    // An update collapses duplicates to one row.
    const out = p.update([plain, plain,
      {id: "e9", role: "devon", seq: 9,
       text: "other"}], gone);
    assert.strictEqual(out.length, 2);
    assert.strictEqual(
      out.filter(e => e.id === "e1").length, 1);
    assert.strictEqual(out[0].deleted, true);
  } else {
    throw new Error("bad mode " + mode);
  }
});
"""


class DupTranscriptTests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        self.assertEqual(_extract(JS, "edit-delete"),
                         _extract(CONSOLE, "edit-delete"))
        blocks = [_extract(JS, "edit-delete"),
                  _extract(CONSOLE, "edit-delete")]
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_deleted_and_edited_win(self):
        self._run("state")

    def test_duplicates_never_fill_cap(self):
        self._run("cap")

    def test_update_collapses_duplicates(self):
        self._run("update")

    def test_load_and_save_dedupe_before_cap(self):
        # Both UIs dedupe before the retained-100
        # slice at load and at save, so duplicate
        # copies never evict honest entries.
        self.assertIn(
            "dedupeTranscriptEntries(transcript)"
            ".slice(-100)", CONSOLE)
        self.assertIn(
            "dedupeTranscriptEntries(raw.map(cleanEntry)"
            ".filter(Boolean)).slice(-100)", CONSOLE)
        self.assertIn(
            "dedupeTranscriptEntries(chatTranscript)"
            ".slice(-100)", JS)
        self.assertIn(
            "dedupeTranscriptEntries(saved.transcript"
            ".map(cleanChatEntry).filter(Boolean))"
            ".slice(-100)", JS)


if __name__ == "__main__":
    unittest.main()
