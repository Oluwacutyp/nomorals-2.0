"""Devon web duplicate pending transcript rows.

Consol71 collapsed duplicate entry ids, but a
pending send has no entry id yet: its identity
is client_id. A persisted queued copy beside its
undelivered copy rendered both (one send, two
rows, two Cancel/Resend doors), a sending copy
beside its queued recovery copy recovered twice,
duplicate pending copies filled the retained
100 and evicted honest entries, and a delivered
row beside a stale queued copy of the same send
showed the message as both delivered and still
queued.

After: duplicate client_id pending rows
collapse to one row in both UIs -- delivered
(seq) over pending, deleted over edited over
plain, newer ts wins, then undelivered over
queued over sending, later copy wins ties;
rows with neither id nor client_id never merge.
Landed not live.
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
    "; return {dedupe: dedupeTranscriptEntries};")();
  const mode = process.argv[1];
  const queued = {role: "you", text: "hello",
    queued: true, client_id: "c-1", ts: 100};
  const undelivered = {role: "you", text: "hello",
    undelivered: true, client_id: "c-1", ts: 100};
  const sending = {role: "you", text: "hello",
    sending: true, client_id: "c-1", ts: 100};
  if (mode === "state") {
    // One pending send, one row: terminal
    // undelivered beats stale queued/sending,
    // either order.
    let out = p.dedupe([queued, undelivered]);
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].undelivered, true);
    out = p.dedupe([undelivered, queued]);
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].undelivered, true);
    out = p.dedupe([sending, queued]);
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].queued, true);
    // A newer re-queue beats the older
    // undelivered copy it was resent from.
    out = p.dedupe([undelivered,
      {role: "you", text: "hello", queued: true,
       client_id: "c-1", ts: 200}]);
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].queued, true);
    // Delivered row (entry id + seq, same
    // client_id) beats its stale queued copy.
    out = p.dedupe([queued,
      {id: "t-7", role: "you", seq: 7,
       text: "hello", client_id: "c-1", ts: 110}]);
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].id, "t-7");
    assert.strictEqual(out[0].queued, undefined);
    // Distinct pending sends and id-less,
    // client-less local rows never merge.
    out = p.dedupe([queued,
      {role: "you", text: "other", queued: true,
       client_id: "c-2", ts: 100},
      {role: "devon", text: "local one"},
      {role: "devon", text: "local two"}]);
    assert.strictEqual(out.length, 4);
  } else if (mode === "cap") {
    // 100 duplicate pending copies must not
    // evict the honest entry ahead of them.
    const rows = [{id: "honest", role: "you",
      seq: 1, text: "honest"}];
    for (let i = 0; i < 100; i++)
      rows.push({role: "you", text: "copy " + i,
        queued: true, client_id: "c-dup",
        ts: 100 + i});
    const kept = p.dedupe(rows).slice(-100);
    assert.strictEqual(kept.length, 2);
    assert.strictEqual(kept[0].id, "honest");
    assert.strictEqual(kept[1].text, "copy 99");
  } else if (mode === "bridge") {
    // A row carrying both ids bridges an
    // id-only copy and a client-only copy of
    // the same send into one row.
    const out = p.dedupe([
      {id: "t-7", role: "you", seq: 7,
       text: "hello"},
      queued,
      {id: "t-7", role: "you", seq: 7,
       text: "hello", client_id: "c-1", ts: 110}]);
    assert.strictEqual(out.length, 1);
    assert.strictEqual(out[0].id, "t-7");
  } else {
    throw new Error("bad mode " + mode);
  }
});
"""


class DupPendingTests(unittest.TestCase):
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

    def test_pending_states_collapse(self):
        self._run("state")

    def test_pending_duplicates_never_fill_cap(self):
        self._run("cap")

    def test_both_ids_bridge_copies(self):
        self._run("bridge")


if __name__ == "__main__":
    unittest.main()
