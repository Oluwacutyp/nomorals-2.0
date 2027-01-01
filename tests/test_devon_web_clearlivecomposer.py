"""Devon web clear vs live composer capture.

Before: with a voice recording in progress (or a finished
note ready), dictation listening, or words plus a chosen
schedule time sitting in the box, both clear
confirmations said nothing about any of it. The mic kept
recording/listening through the clear unnamed, and the
schedule words stayed unscheduled unnamed beside a
confirmation talking about scheduled messages not being
cancelled. Worse, dictation composed every result from
the box as it was when dictation started, so words a
clear restored into the box (an unsaved edit put back)
were silently overwritten by the next spoken result.

After: both confirmations name the live capture first --
recording/finished note and dictation survive the clear
and stay sendable, schedule words plus chosen time stay
in the box unscheduled. Dictation rebases over words
appended after it started (the clear-restore shape) so
they survive the next result, and stops by name instead
of clobbering when the box changed some other way.
Nothing live, no extra line. Junk never names/stops.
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
        blocks = []
        for marker in ("clearconfirm", "dictation"):
            app = _extract(JS, marker)
            con = _extract(web_mod._CONSOLE_PAGE, marker)
            self.assertEqual(app, con, marker)
            blocks.append(app)
        script = "\n".join(blocks) + r"""
const assert = require("assert");
// Recording in progress: survival named in both confirms.
var rec = { recording: true };
for (const t of [clearEverywhereConfirmText(0, 0, 0, null, rec),
    clearLocalConfirmText(9, 0, null, rec)]) {
  assert.ok(t.indexOf("recording") >= 0, t);
  assert.ok(t.indexOf("does not stop") >= 0, t);
}
// Finished note ready: named as staying sendable.
var ready = { recorded: true };
for (const t of [clearEverywhereConfirmText(0, 0, 0, null, ready),
    clearLocalConfirmText(9, 0, null, ready)]) {
  assert.ok(t.indexOf("voice note") >= 0, t);
  assert.ok(t.indexOf("still") >= 0, t);
}
// Dictation listening: survival named in both confirms.
var dic = { dictating: true };
for (const t of [clearEverywhereConfirmText(0, 0, 0, null, dic),
    clearLocalConfirmText(9, 0, null, dic)]) {
  assert.ok(t.indexOf("Dictation") >= 0, t);
  assert.ok(t.indexOf("does not stop") >= 0, t);
}
// Schedule words + chosen time: unscheduled fate named.
var sched = { scheduleWords: true };
for (const t of [clearEverywhereConfirmText(1, 0, 0, null, sched),
    clearLocalConfirmText(9, 0, null, sched)]) {
  assert.ok(t.indexOf("not scheduled yet") >= 0, t);
  assert.ok(t.indexOf("chosen time") >= 0, t);
}
// Nothing live / junk adds no line, never wedges.
for (const bad of [null, undefined, 0, "live", {},
    { recording: "yes" }, { dictating: 1 },
    { scheduleWords: "words" }, { recorded: [] }]) {
  var t = clearEverywhereConfirmText(0, 0, 0, null, bad);
  assert.ok(t.indexOf("does not stop") < 0,
    JSON.stringify(bad));
  assert.ok(t.indexOf("not scheduled yet") < 0,
    JSON.stringify(bad));
  var l = clearLocalConfirmText(9, 0, null, bad);
  assert.ok(l.indexOf("does not stop") < 0,
    JSON.stringify(bad));
}
// Dictation rebase: words appended after dictation
// started (clear restoring an unsaved edit) survive the
// next spoken result instead of being overwritten.
var base = "hello", written = "hello there";
var current = "hello there\n\nrestored edit words";
var plan = dictationRebasePlan(base, 5, 5, written, current);
assert.strictEqual(plan.stop, false);
var done = dictationCompose(plan.base, plan.start,
  plan.end, "there friend", "");
assert.ok(done.text.indexOf("restored edit words") >= 0,
  done.text);
assert.ok(done.text.indexOf("there friend") >= 0, done.text);
// Append before any result also rebases.
plan = dictationRebasePlan("hi", 2, 2, "hi",
  "hi\n\nrestored");
assert.strictEqual(plan.stop, false);
done = dictationCompose(plan.base, plan.start, plan.end,
  "there", "");
assert.ok(done.text.indexOf("restored") >= 0, done.text);
assert.ok(done.text.indexOf("there") >= 0, done.text);
// Box unchanged: no rebase, no stop.
plan = dictationRebasePlan(base, 5, 5, written, written);
assert.strictEqual(plan.stop, false);
assert.strictEqual(plan.base, base);
// Box changed some other way: stop by name, never clobber.
plan = dictationRebasePlan(base, 5, 5, written,
  "completely different words");
assert.strictEqual(plan.stop, true);
assert.ok(plan.note.indexOf("Dictation stopped") >= 0,
  plan.note);
assert.ok(plan.note.indexOf("kept") >= 0, plan.note);
// Junk never stops or rebases into nonsense.
for (const junk of [null, undefined, 7, {}]) {
  plan = dictationRebasePlan(junk, junk, junk, junk, junk);
  assert.strictEqual(plan.stop, false);
  assert.strictEqual(typeof plan.base, "string");
}
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Live capture state reaches both confirmations.
            self.assertGreaterEqual(
                source.count("clearLiveComposerState()"), 3)
            # Dictation rebases / stops before composing.
            self.assertIn("dictationRebasePlan(", source)
            self.assertIn("dictationState.written", source)
        # Each UI reads its own schedule-time input.
        self.assertIn("chat-sched-when", JS)
        self.assertIn("schedwhen", web_mod._CONSOLE_PAGE)


if __name__ == "__main__":
    unittest.main()
