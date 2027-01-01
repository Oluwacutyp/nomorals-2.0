"""Devon web send composer race.

Before: sending captured the composer, but only the text box
(vercel) was disabled while the request was in flight -- and
the console box was not disabled at all. Reply buttons,
paste/drop/attach and voice recording all stayed live, yet
success (or queueing) unconditionally cleared the reply
quote, emptied the picked files, destroyed any recording and
deleted the draft. A quote picked, a pasted screenshot (only
copy in this browser), a finished voice note, or words typed
in the console box while sending were never part of the sent
message, but were silently destroyed when it landed.
After: captured() clears only what was actually sent --
identity-matched reply, picks and recording -- and anything
added in flight stays for the next message, saved as the
draft and said in words.
"""
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()


def _extract(source, marker):
    m = re.search(
        r"/\* " + marker + r":start.*?/\* " + marker +
        r":end \*/", source, re.S)
    assert m is not None, marker
    return m.group(0)


class UiLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis_identical_and_node(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        block_app = _extract(JS, "sendcomposer")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "sendcomposer")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
const reply = { id: "m1" }, reply2 = { id: "m2" };
const pickA = { name: "a" }, pickB = { name: "b" };
const rec = { name: "voice" }, rec2 = { name: "voice2" };
// Untouched composer: clear exactly what was sent.
let plan = sendCapturedPlan(
  { reply, picks: [pickA], recorded: rec },
  { reply, picks: [pickA], recorded: rec, text: "" });
assert.strictEqual(plan.clearReply, true);
assert.deepStrictEqual(plan.keepPicks, []);
assert.strictEqual(plan.clearRecorded, true);
assert.strictEqual(plan.saveDraft, false);
assert.strictEqual(plan.kept, false);
assert.strictEqual(sendCapturedKeptNote(plan), "");
// Nothing sent, nothing added: nothing to clear or keep.
plan = sendCapturedPlan(
  { reply: null, picks: [], recorded: null },
  { reply: null, picks: [], recorded: null, text: "" });
assert.deepStrictEqual(
  [plan.clearReply, plan.clearRecorded, plan.saveDraft,
   plan.kept], [false, false, false, false]);
// A quote picked in flight survives; the sent one does not
// take it down with it.
plan = sendCapturedPlan(
  { reply, picks: [], recorded: null },
  { reply: reply2, picks: [], recorded: null, text: "" });
assert.strictEqual(plan.clearReply, false);
assert.strictEqual(plan.saveDraft, true);
assert.strictEqual(plan.kept, true);
assert.ok(sendCapturedKeptNote(plan).includes("still"));
// Even re-picking the same message is a new quote object
// and survives for the next message.
plan = sendCapturedPlan(
  { reply, picks: [], recorded: null },
  { reply: { id: "m1" }, picks: [], recorded: null,
    text: "" });
assert.strictEqual(plan.clearReply, false);
assert.strictEqual(plan.kept, true);
// A file pasted/attached in flight survives; sent picks go.
plan = sendCapturedPlan(
  { reply: null, picks: [pickA], recorded: null },
  { reply: null, picks: [pickA, pickB], recorded: null,
    text: "" });
assert.deepStrictEqual(plan.keepPicks, [pickB]);
assert.strictEqual(plan.saveDraft, true);
// A sent pick removed in flight stays removed.
plan = sendCapturedPlan(
  { reply: null, picks: [pickA], recorded: null },
  { reply: null, picks: [], recorded: null, text: "" });
assert.deepStrictEqual(plan.keepPicks, []);
assert.strictEqual(plan.kept, false);
// A voice note finished in flight survives; the sent
// recording is the only one cleared.
plan = sendCapturedPlan(
  { reply: null, picks: [], recorded: rec },
  { reply: null, picks: [], recorded: rec2, text: "" });
assert.strictEqual(plan.clearRecorded, false);
assert.strictEqual(plan.kept, true);
plan = sendCapturedPlan(
  { reply: null, picks: [], recorded: null },
  { reply: null, picks: [], recorded: rec2, text: "" });
assert.strictEqual(plan.clearRecorded, false);
assert.strictEqual(plan.kept, true);
// Words typed in flight (console box) keep their draft.
plan = sendCapturedPlan(
  { reply, picks: [pickA], recorded: rec },
  { reply, picks: [pickA], recorded: rec,
    text: "next message" });
assert.strictEqual(plan.clearReply, true);
assert.strictEqual(plan.saveDraft, true);
assert.strictEqual(plan.kept, true);
// Junk sent-state never destroys what is here now.
plan = sendCapturedPlan(null,
  { reply: reply2, picks: [pickB], recorded: rec2,
    text: "words" });
assert.strictEqual(plan.clearReply, false);
assert.deepStrictEqual(plan.keepPicks, [pickB]);
assert.strictEqual(plan.clearRecorded, false);
assert.strictEqual(plan.saveDraft, true);
// Junk current-state clears nothing by identity.
plan = sendCapturedPlan(
  { reply, picks: [pickA], recorded: rec }, null);
assert.strictEqual(plan.clearReply, false);
assert.deepStrictEqual(plan.keepPicks, []);
assert.strictEqual(plan.clearRecorded, false);
assert.strictEqual(plan.saveDraft, false);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_captured_uses_plan_both_uis(self):
        # Vercel sendChat captures sent identity, plans in
        # captured(), and never clears unconditionally.
        j = JS.index("function sendChat(text, items)")
        seg = JS[j:j + 7600]
        self.assertIn("sentPicks", seg)
        self.assertIn("sentRecorded", seg)
        self.assertIn("sendCapturedPlan(", seg)
        self.assertIn("plan.clearReply", seg)
        self.assertIn("plan.keepPicks", seg)
        self.assertIn("plan.clearRecorded", seg)
        self.assertIn("plan.saveDraft", seg)
        self.assertIn("sendCapturedKeptNote(", seg)
        self.assertNotIn("pickedFiles = [];", seg)
        # Console submit handler, same shape.
        con = web_mod._CONSOLE_PAGE
        k = con.index('document.getElementById("f").onsubmit')
        seg = con[k:k + 7600]
        self.assertIn("sentPicks", seg)
        self.assertIn("sentRecorded", seg)
        self.assertIn("sendCapturedPlan(", seg)
        self.assertIn("plan.clearReply", seg)
        self.assertIn("plan.keepPicks", seg)
        self.assertIn("plan.clearRecorded", seg)
        self.assertIn("plan.saveDraft", seg)
        self.assertIn("sendCapturedKeptNote(", seg)
        self.assertNotIn("pickedFiles=[];", seg)


if __name__ == "__main__":
    unittest.main()
