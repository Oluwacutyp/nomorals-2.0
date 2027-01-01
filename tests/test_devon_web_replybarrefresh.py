"""Devon web reply-bar refresh honesty (audit20).

Before: the pending reply quote was a frozen snapshot taken
when Reply was tapped (or the draft restored). Editing the
parent on another device synced the transcript and every
panel, but the reply bar - and the saved draft quote - kept
showing the edited-out words indefinitely, while sending
quoted the current words server-side. Clearing everywhere
on another device (epoch bump) likewise left the cleared
words readable in the bar and draft, and the send then
refused. Editing the parent in this browser cleared the
reply outright instead of following the edit.

After: a pure replyBarRefreshPlan (both UIs) rebuilds the
pending quote from the current transcript entry on every
transcript render - edited words follow, a deleted parent
clears the reply, an unresolved quote regains its words
when the entry arrives, and a parent merely absent from
this browser's retained window changes nothing (it may
still resolve server-side). An epoch bump clears the
reply; a legacy import remaps the pending id to the
imported entry id.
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
class ReplyBarRefreshTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* reply-quote:start.*?"
            r"/\* reply-quote:end \*/", source, re.S)
        self.assertIsNotNone(match, "reply-quote block")
        return match.group(0)

    def test_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {cleanQuote, quoteLabel," +
    " replyBarRefreshPlan};")();
  const pending = {id: "p1", role: "you",
    text: "old words", device: "devtag123"};
  const parent = {id: "p1", role: "user",
    text: "old words", sent_device: "devtag123"};
  const plan = function (p, entries) {
    return f.replyBarRefreshPlan(p, entries);
  };
  const edited = plan(pending, [Object.assign({},
    parent, {text: "new words", edited: true})]);
  const unresolved = {id: "p1", unresolved: true};
  const regained = plan(unresolved, [parent]);
  return {
    nonePending: plan(null, [parent]).action === "none",
    junkPending: plan({id: "p 1"}, [parent]).action ===
      "none",
    unchanged: plan(pending, [parent]).action === "none",
    editedUpdates: edited.action === "update" &&
      edited.quote.text === "new words" &&
      edited.quote.edited === true &&
      edited.quote.device === "devtag123" &&
      f.quoteLabel(edited.quote, null).indexOf(
        "old words") === -1,
    deletedClears: plan(pending,
      [{id: "p1", role: "user", deleted: true}])
      .action === "clear",
    absentKeeps: plan(pending, []).action === "none" &&
      plan(pending, [{id: "x1", role: "devon",
        text: "other"}]).action === "none",
    unresolvedRegains: regained.action === "update" &&
      regained.quote.text === "old words",
    unresolvedAbsent: plan(unresolved, []).action ===
      "none",
    devonParent: plan(
      {id: "d1", role: "devon", text: "old"},
      [{id: "d1", role: "devon", text: "new",
        edited: true, sent_device: "devtag123"}])
      .quote.device === undefined,
    junkEntries: plan(pending, null).action === "none" &&
      plan(pending, [null, "x", 7]).action === "none",
    claimedNameStrips: plan(pending,
      [Object.assign({}, parent,
        {text: "new words", edited: true,
         device: "My Phone"})]).quote.device ===
        "devtag123",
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
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            # Defined once, called from the transcript
            # render and the device-name render.
            self.assertTrue(
                source.count("refreshReplyBar") >= 3, name)
            self.assertTrue(
                "replyBarRefreshPlan(" in source, name)


if __name__ == "__main__":
    unittest.main()
