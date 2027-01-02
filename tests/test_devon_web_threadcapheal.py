"""Devon web thread cap-order tails.

buildThread/buildThreadsPanel capped the cleaned
entries at the FIRST 500 in input order. The
transcript is chronological, so once a session
passes 500 entries the newest reply thread never
listed in the panel and its Thread button opened
nothing, while ancient solo rows held the cap.

After: both clean the whole list, order by
seq/index and keep the newest 500; buildThread
always keeps its focus entry. Honest over-cap
still caps. Landed not live.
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
NAMES = ("reply-quote", "timestamps", "thread",
         "threads-panel")

SCRIPT = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const assert = require("assert");
function oldRows(n) {
  return Array.from({length: n}, (_, i) => ({
    id: "e-old" + i, seq: i + 1, role: "you",
    ts: 1767225600 + i, text: "old " + i}));
}
blocks.forEach(function (block) {
  const p = new Function(block +
    "; return {buildThread: buildThread," +
    " buildThreadsPanel: buildThreadsPanel};")();
  const mode = process.argv[1];
  if (mode === "panel") {
    const entries = oldRows(500).concat([
      {id: "e-root", seq: 501, role: "you",
       ts: 1767226200, text: "new root"},
      {id: "e-reply", seq: 502, role: "devon",
       ts: 1767226260, text: "new reply",
       quote: {id: "e-root", role: "you",
         text: "new root"}}]);
    const panel = p.buildThreadsPanel(
      entries, 0, "", "America/Denver");
    assert.strictEqual(panel.total, 1);
    assert.strictEqual(panel.threads[0].rootId,
      "e-root");
    assert.strictEqual(panel.threads[0].count, 2);
    assert.strictEqual(panel.threads[0].latestId,
      "e-reply");
  } else if (mode === "focus") {
    const entries = oldRows(500).concat([
      {id: "e-root", seq: 501, role: "you",
       ts: 1767226200, text: "new root"},
      {id: "e-reply", seq: 502, role: "devon",
       ts: 1767226260, text: "new reply",
       quote: {id: "e-root", role: "you",
         text: "new root"}}]);
    const thread = p.buildThread(entries, "e-reply");
    assert.ok(thread);
    assert.deepStrictEqual(
      thread.items.map((i) => i.id),
      ["e-root", "e-reply"]);
  } else if (mode === "oldfocus") {
    const entries = [
      {id: "e-ancient", seq: 1, role: "you",
       ts: 1767225600, text: "ancient root"},
      {id: "e-ancient-reply", seq: 2, role: "devon",
       ts: 1767225660, text: "ancient reply",
       quote: {id: "e-ancient", role: "you",
         text: "ancient root"}}]
      .concat(oldRows(600).map((e, i) => ({
        id: "e-mid" + i, seq: i + 3, role: "you",
        ts: 1767225700 + i, text: "mid " + i})));
    const thread = p.buildThread(
      entries, "e-ancient-reply");
    assert.ok(thread);
    assert.ok(thread.items.some(
      (i) => i.id === "e-ancient-reply" &&
        i.relation === "focus"));
    const panel = p.buildThreadsPanel(
      entries, 0, "", "America/Denver");
    assert.strictEqual(panel.total, 0);
  }
});
console.log("ok");
"""


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class ThreadCapHealTests(unittest.TestCase):
    def _run(self, mode):
        blocks = [
            "\n".join(_extract(JS, n) for n in NAMES),
            "\n".join(_extract(CONSOLE, n)
                      for n in NAMES),
        ]
        proc = subprocess.run(
            ["node", "-e", SCRIPT, mode],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr[-2000:])

    def test_panel_keeps_newest_thread(self):
        self._run("panel")

    def test_thread_keeps_newest_focus(self):
        self._run("focus")

    def test_old_focus_kept_panel_caps(self):
        self._run("oldfocus")


if __name__ == "__main__":
    unittest.main()
