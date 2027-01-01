"""Devon web open-thread refresh honesty (audit19).

Before: the open reply-thread bar was rebuilt only when the
device-name signature changed (sentNameRender). Editing,
deleting, clearing everywhere, or trimming a message in the
open thread on another device synced the transcript and every
panel, but the thread bar kept showing the old words
indefinitely - deleted/cleared text stayed readable there,
and new replies in the thread never appeared.

After: a pure threadRefreshSignature (identical in both UIs)
fingerprints exactly what the bar shows; every transcript
render refreshes the open thread bar when that signature
changed (and only then, so focus/scroll survive unchanged
syncs). A cleared focus falls to the honest retained-window
empty state; a deleted item renders wordless.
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
class ThreadRefreshTests(unittest.TestCase):
    def _extract(self, source):
        parts = []
        for marker in ("reply-quote", "thread"):
            match = re.search(
                r"/\* " + marker + r":start.*?"
                r"/\* " + marker + r":end \*/", source, re.S)
            self.assertIsNotNone(match, marker)
            parts.append(match.group(0))
        return "\n".join(parts), parts[1]

    def test_signature_both_uis(self):
        extracted = [self._extract(JS),
                     self._extract(CONSOLE)]
        self.assertEqual(extracted[0][1], extracted[1][1],
                         "pure thread block must be identical")
        blocks = [e[0] for e in extracted]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {buildThread, threadRefreshSignature};")();
  const parent = {id: "p1", role: "user", text: "parent words"};
  const focus = {id: "f1", role: "devon", text: "focus words",
    quote: {id: "p1", role: "you", text: "parent words"}};
  const reply = {id: "r1", role: "user", text: "reply words",
    quote: {id: "f1", role: "devon", text: "focus words"}};
  const sig = function (entries, id) {
    return f.threadRefreshSignature(
      f.buildThread(entries, id || "f1", null));
  };
  const base = sig([parent, focus]);
  return {
    stable: base === sig([parent, focus]),
    edited: base !== sig([parent,
      Object.assign({}, focus, {text: "edited words",
        edited: true})]),
    parentEdited: base !== sig([
      Object.assign({}, parent, {text: "new parent",
        edited: true}), focus]),
    deleted: base !== sig([parent,
      {id: "f1", role: "devon", deleted: true,
       quote: focus.quote}]),
    cleared: base !== sig([]),
    replyAdded: base !== sig([parent, focus, reply]),
    junkStable: f.threadRefreshSignature(null) ===
      f.threadRefreshSignature(undefined) &&
      f.threadRefreshSignature(null) !== base,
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
        for source, name in ((JS, "web"), (CONSOLE, "console")):
            # Defined once, called from the transcript render.
            self.assertTrue(
                source.count("refreshOpenThread") >= 2, name)
            self.assertTrue(
                "threadRefreshSignature(" in source, name)


if __name__ == "__main__":
    unittest.main()
