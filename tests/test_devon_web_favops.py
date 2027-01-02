"""Devon web favourite-ops queue eviction.

Before: offline pin/unpin ops queue in the
browser, last op per place wins, capped at
twice the favourites cap with the earliest
ops evicted. Unpinning all twelve synced
places, pinning twelve new ones, unpinning
those and pinning twelve more queued
thirty-six ops -- the cap evicted the
earliest twelve, the real unpins, so the
synced places resurrected on reconnect and
the new pins hit a full list. A toggle back
to the synced state queued a net-zero op
instead of cancelling the queued one.

After: a toggle back to the synced state
cancels its queued op (never the op in
flight), so toggle-generated ops stay
within the cap, and an over-cap stored
queue evicts pin ops before unpin ops, so
a removal is never silently lost. Landed
not live.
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
DEPS = ["panel-nav", "panel-deeplink",
        "msg-deeplink", "thread-deeplink",
        "search-deeplink", "view-deeplink",
        "settings-deeplink", "browser-deeplink",
        "pair-deeplink", "status-deeplink",
        "breadcrumbs", "recents", "favourites"]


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
const panels = ["home", "saved", "remind",
  "gallery", "links", "code", "reactions",
  "threads", "outbox", "undelivered", "edited",
  "quoted", "voice", "documents", "images",
  "video", "attachments", "activity", "pending",
  "marks", "conversation", "content", "stats"]
  .map(function (p) {
    return "#/chat/panel/" + p;
  });
const sessions = [];
for (let i = 1; i <= 13; i++)
  sessions.push("#/browser/session/S" + i);
const base = panels.slice(0, 12);
const fresh = panels.slice(12).concat(
  sessions.slice(0, 1));
const other = sessions.slice(1);
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {hashes: cleanFavouriteHashes," +
    " ops: cleanFavouriteOps," +
    " apply: applyFavouriteOps," +
    " after: favouriteOpsAfterToggle};")();
  base.concat(fresh, other).forEach(
    function (h) {
      assert.strictEqual(
        p.hashes([h]).length, 1, h);
    });
  const mode = process.argv[1];
  if (mode === "cleaner") {
    // Stored over-cap queue: unpin the synced
    // twelve, pin twelve new, unpin those.
    // The real unpins must survive the cap.
    const raw = [];
    base.forEach(function (h) {
      raw.push({hash: h, pinned: false});
    });
    fresh.forEach(function (h) {
      raw.push({hash: h, pinned: true});
    });
    fresh.forEach(function (h) {
      raw.push({hash: h, pinned: false});
    });
    const ops = p.ops(raw);
    assert.strictEqual(ops.length, 24);
    base.forEach(function (h) {
      assert.ok(ops.some(function (op) {
        return op.hash === h &&
          op.pinned === false;
      }), "unpin lost: " + h);
    });
    assert.deepStrictEqual(
      p.apply(p.hashes(base), ops), []);
  } else if (mode === "toggle") {
    // Toggle sequence through the helper:
    // unpin synced, pin new, unpin new (back
    // to synced state cancels), pin other.
    let ops = [];
    base.forEach(function (h) {
      ops = p.after(base, ops, h, false, "");
    });
    fresh.forEach(function (h) {
      ops = p.after(base, ops, h, true, "");
    });
    fresh.forEach(function (h) {
      ops = p.after(base, ops, h, false, "");
    });
    other.forEach(function (h) {
      ops = p.after(base, ops, h, true, "");
    });
    assert.strictEqual(ops.length, 24);
    base.forEach(function (h) {
      assert.ok(ops.some(function (op) {
        return op.hash === h &&
          op.pinned === false;
      }), "unpin lost: " + h);
    });
    const applied = p.apply(p.hashes(base), ops)
      .map(function (e) { return e.hash; })
      .sort();
    assert.deepStrictEqual(
      applied, other.slice().sort());
  } else if (mode === "inflight") {
    // The op in flight is never cancelled:
    // toggling back queues the reversal so it
    // flushes after the in-flight op lands.
    const x = base[0];
    assert.deepStrictEqual(
      p.after([], [{hash: x, pinned: true}],
        x, false, x),
      [{hash: x, pinned: false}]);
    assert.deepStrictEqual(
      p.after([x], [{hash: x, pinned: false}],
        x, true, x),
      [{hash: x, pinned: true}]);
    // Not in flight: back to synced cancels.
    assert.deepStrictEqual(
      p.after([], [{hash: x, pinned: true}],
        x, false, ""),
      []);
    assert.deepStrictEqual(
      p.after([x], [{hash: x, pinned: false}],
        x, true, ""),
      []);
  } else {
    throw new Error("bad mode " + mode);
  }
});
"""


class FavouriteOpsTests(unittest.TestCase):
    def _run(self, mode):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        self.assertEqual(
            _extract(JS, "favourites"),
            _extract(CONSOLE, "favourites"))
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr + proc.stdout)

    def test_cleaner_keeps_unpins(self):
        self._run("cleaner")

    def test_toggle_cancels_net_zero(self):
        self._run("toggle")

    def test_inflight_never_cancelled(self):
        self._run("inflight")

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertTrue(
                "favouriteOpsAfterToggle(" in source,
                "toggle helper unwired")
            self.assertTrue(
                "favouritesFlushingHash" in source,
                "in-flight hash untracked")


if __name__ == "__main__":
    unittest.main()
