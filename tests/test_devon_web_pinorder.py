"""Devon web pin snapshot order before the cap.

Every other snapshot cleaner sorts by its own
order before capping (saved newest first,
reactions oldest entry first, reminders soonest
first, outbox earliest queued first), and the
server load sorts pins oldest pinned first
before its cap. The browser pin cleaner alone
capped in input order: a shuffled sync or
import payload with more than twenty pins
evicted the oldest honest pin behind twenty
newer rows, and a shuffled list under the cap
displayed in payload order instead of the
server's oldest-pin-first order.

After: cleanPins sorts oldest pinned first
(pinned_ts, input order on ties, like the
server load) before the twenty cap in both
UIs. Landed not live.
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
const NOW = Math.floor(Date.now() / 1000);
function pin(id, ts) {
  return {id: id, role: "you", text: id,
    seq: 1, pinned_ts: ts};
}
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {cleanPins: cleanPins};")();
  const mode = process.argv[1];
  if (mode === "cap") {
    // Twenty newer pins ahead of the oldest
    // honest pin must never evict it: the cap
    // keeps the twenty oldest, like the server.
    const rows = [];
    for (let i = 1; i <= 20; i++)
      rows.push(pin("t-new" + i, NOW - 1000 + i));
    rows.push(pin("t-oldest", NOW - 100000));
    const out = p.cleanPins(rows);
    assert.strictEqual(out.length, 20);
    assert.strictEqual(out[0].id, "t-oldest");
    assert.strictEqual(
      out.some(function (r) {
        return r.id === "t-new20";
      }), false);
  } else if (mode === "order") {
    // Shuffled under the cap displays oldest
    // pinned first; equal or missing pinned_ts
    // keeps input order, like the server load.
    const out = p.cleanPins([
      pin("t-c", NOW - 100),
      pin("t-a", NOW - 300),
      pin("t-b", NOW - 200)]);
    assert.deepStrictEqual(
      out.map(function (r) { return r.id; }),
      ["t-a", "t-b", "t-c"]);
    const tied = p.cleanPins([
      {id: "t-x", role: "you", text: "x", seq: 1},
      {id: "t-y", role: "you", text: "y", seq: 2},
      pin("t-z", NOW - 100)]);
    assert.deepStrictEqual(
      tied.map(function (r) { return r.id; }),
      ["t-x", "t-y", "t-z"]);
  } else if (mode === "dup") {
    // The duplicate winner's pinned_ts decides
    // its place; a future pinned_ts never
    // sorts a pin to the back past honest rows
    // it could evict at the cap.
    const out = p.cleanPins([
      {id: "t-dup", role: "you", text: "stale",
       seq: 1, pinned_ts: NOW - 300},
      {id: "t-dup", role: "you", text: "honest",
       seq: 1, pinned_ts: NOW - 100},
      pin("t-mid", NOW - 200)]);
    assert.deepStrictEqual(
      out.map(function (r) { return r.id; }),
      ["t-mid", "t-dup"]);
    assert.strictEqual(out[1].text, "honest");
    const rows = [pin("t-future", NOW + 100000)];
    for (let i = 1; i <= 20; i++)
      rows.push(pin("t-h" + i, NOW - 1000 + i));
    const capped = p.cleanPins(rows);
    assert.strictEqual(capped.length, 20);
    assert.strictEqual(
      capped.some(function (r) {
        return r.id === "t-h20";
      }), false);
  } else {
    throw new Error("bad mode " + mode);
  }
});
"""


class PinOrderTests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        self.assertEqual(_extract(JS, "pins"),
                         _extract(CONSOLE, "pins"))
        blocks = [_extract(JS, "pins"),
                  _extract(CONSOLE, "pins")]
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_cap_keeps_oldest_pin(self):
        self._run("cap")

    def test_shuffled_pins_oldest_first(self):
        self._run("order")

    def test_duplicate_winner_place(self):
        self._run("dup")


if __name__ == "__main__":
    unittest.main()
