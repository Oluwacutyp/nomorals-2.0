"""Devon web browser activity cap-before-window order tails.

The server cleaners drop future/stale presence and
expired/far-future typing/recording/dictating rows
before their cap applies, but the browser cleaners
sorted by last_seen/until descending and capped at
12 before the row builders filtered to the honest
window: twelve future-dated rows filled the cap,
the honest current device was evicted, and the
window filter then dropped the future rows into an
empty list -- a device online / typing / recording
/ dictating now vanished from both UIs. A future
row for the honest device itself also won the
dedupe and then filtered away.

After: the browser cleaners take ``now`` and drop
out-of-window rows before dedupe/sort/cap, exactly
like the server; honest over-cap rows still cap.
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
NAMES = ("placevisibility", "presence", "ownertyping",
         "ownerrecording", "ownerdictating")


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
const now = 1800000000;
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {presenceRows: presenceRows," +
    " typingRows: ownerTypingRows," +
    " recordingRows: ownerRecordingRows," +
    " dictatingRows: ownerDictatingRows," +
    " cleanPresence: cleanPresence," +
    " cleanTyping: cleanOwnerTyping};")();
  const futurePresence = Array.from({length: 12},
    (_, i) => ({device: "future-dev-" + i,
      ui: "web", last_seen: now + 86400 + i}));
  const honestPresence = {device: "honest-dev",
    ui: "web", last_seen: now - 10};
  const futureActivity = Array.from({length: 12},
    (_, i) => ({device: "future-dev-" + i,
      ui: "web", until: now + 3600 + i}));
  const honestActivity = {device: "honest-dev",
    ui: "console", until: now + 10};
  const mode = process.argv[1];
  if (mode === "futurecap") {
    assert.deepStrictEqual(
      p.presenceRows(
        futurePresence.concat([honestPresence]),
        "own-dev", now).map(r => r.device),
      ["honest-dev"]);
    for (const rows of [p.typingRows,
        p.recordingRows, p.dictatingRows]) {
      assert.deepStrictEqual(
        rows(futureActivity.concat([honestActivity]),
          "own-dev", now).map(r => r.device),
        ["honest-dev"]);
    }
  } else if (mode === "samed") {
    // A future row for the honest device itself
    // never replaces then erases its honest row.
    assert.deepStrictEqual(
      p.presenceRows(
        [{device: "honest-dev", ui: "console",
          last_seen: now + 86400}, honestPresence],
        "own-dev", now).map(r => r.device + r.ui),
      ["honest-devweb"]);
    assert.deepStrictEqual(
      p.typingRows(
        [{device: "honest-dev", ui: "web",
          until: now + 3600}, honestActivity],
        "own-dev", now).map(r => r.device + r.ui),
      ["honest-devconsole"]);
    // Stale/expired rows never evict either.
    const stale = Array.from({length: 12},
      (_, i) => ({device: "stale-dev-" + i,
        ui: "web",
        last_seen: now - 40 * 86400 - i}));
    assert.deepStrictEqual(
      p.presenceRows(stale.concat([honestPresence]),
        "own-dev", now).map(r => r.device),
      ["honest-dev"]);
  } else if (mode === "honestcap") {
    // Honest over-cap rows still cap at 12,
    // freshest first; no-now clean is unchanged.
    const manyPresence = Array.from({length: 15},
      (_, i) => ({device: "device-" + i, ui: "web",
        last_seen: now - i}));
    const capped = p.presenceRows(manyPresence,
      "own-dev", now);
    assert.strictEqual(capped.length, 12);
    assert.strictEqual(capped[0].device, "device-0");
    assert.strictEqual(capped[11].device, "device-11");
    const manyTyping = Array.from({length: 15},
      (_, i) => ({device: "device-" + i, ui: "web",
        until: now + 20 - i}));
    const cappedTyping = p.typingRows(manyTyping,
      "own-dev", now);
    assert.strictEqual(cappedTyping.length, 12);
    assert.strictEqual(cappedTyping[0].device,
      "device-0");
    assert.strictEqual(
      p.cleanPresence(futurePresence).length, 12);
    assert.strictEqual(
      p.cleanTyping(futureActivity).length, 12);
  } else {
    throw new Error("bad mode " + mode);
  }
});
console.log("ok");
"""


class ActivityCapHealTests(unittest.TestCase):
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

    def test_future_rows_do_not_evict_honest(self):
        self._run("futurecap")

    def test_same_device_future_never_erases(self):
        self._run("samed")

    def test_honest_cap_order_unchanged(self):
        self._run("honestcap")


if __name__ == "__main__":
    unittest.main()
