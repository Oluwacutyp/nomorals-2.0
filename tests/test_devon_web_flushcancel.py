"""Devon web outbox-flush in-flight cancel fate.

Before: cancelling the queued message whose flush was
already dispatched took the ordinary queued-cancel path:
the confirm said it "has not been sent and will not be
sent", the entry and outbox item were removed, the words
went back into the composer, and the meta said "cancelled
-- it was not sent". But the fetch was already on the
wire: when it settled successfully Devon had the message,
the user had been told the opposite, and resending the
restored words minted a fresh client_id, so Devon got it
twice. A retryable settle likewise re-registered the
cancelled item's preview. After: cancelling the flushing
item is honest like audit60's dispatched stop -- abort is
not unsend, the entry stays undelivered/unconfirmed under
its original client_id (resend dedupes), words are not
restored to the composer, a success settle names that it
had already reached Devon, an abort/retryable settle
never requeues or re-registers it, and a server
outbox_cancelled settle (truly not sent) restores words.
Cancelling any other queued item is unchanged.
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
        block_app = _extract(JS, "flushcancel")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "flushcancel")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// The flushing item: dispatched, honest unconfirmed.
let p = flushCancelPlan("c-1", "c-1", false);
assert.strictEqual(p.action, "unconfirmed");
assert.ok(p.confirm.includes("already sending"));
assert.ok(p.confirm.includes("does not unsend"));
assert.ok(p.confirm.includes("cannot get it twice"));
assert.ok(!p.confirm.includes("will not be sent"));
assert.ok(p.note.includes("unconfirmed"));
assert.ok(!p.note.includes("was not sent"));
// Attachments in the flushing item: attach-again named.
p = flushCancelPlan("c-1", "c-1", true);
assert.strictEqual(p.action, "unconfirmed");
assert.ok(p.confirm.includes("attached again"));
assert.ok(p.note.includes("attached again"));
// Any other queued item, or nothing flushing: the
// ordinary queued cancel, unchanged.
for (const pair of [["c-1", "c-2"], [null, "c-1"],
                    ["", "c-1"], [7, "c-1"],
                    ["c-1", null], ["c-1", ""]]) {
  p = flushCancelPlan(pair[0], pair[1], false);
  assert.strictEqual(p.action, "queued",
    JSON.stringify(pair));
}
// Settles after a flush cancel.
let s = flushCancelSettlePlan(true, "success");
assert.strictEqual(s.action, "delivered");
assert.ok(s.note.includes("already reached Devon"));
for (const outcome of ["abort", "retryable"]) {
  s = flushCancelSettlePlan(true, outcome);
  assert.strictEqual(s.action, "unconfirmed", outcome);
  assert.ok(s.note.includes("unconfirmed"), outcome);
}
s = flushCancelSettlePlan(true, "outbox_cancelled");
assert.strictEqual(s.action, "notsent");
assert.ok(s.note.includes("was not sent"));
s = flushCancelSettlePlan(true, "fatal");
assert.strictEqual(s.action, "fatal");
// Junk outcome after a cancel never requeues: safe
// unconfirmed, never a claimed not-sent.
s = flushCancelSettlePlan(true, "junk");
assert.strictEqual(s.action, "unconfirmed");
s = flushCancelSettlePlan(true, null);
assert.strictEqual(s.action, "unconfirmed");
// No cancel: every settle is the normal path.
for (const outcome of ["success", "abort",
    "retryable", "fatal", "outbox_cancelled", null]) {
  s = flushCancelSettlePlan(false, outcome);
  assert.strictEqual(s.action, "normal",
    String(outcome));
}
console.log("flushcancel ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("flushcancel ok", out.stdout)

    def test_wiring_both_uis(self):
        con = web_mod._CONSOLE_PAGE
        for src, name in ((JS, "app"), (con, "console")):
            # Cancel consults the flush plan; the flush
            # tracks its dispatched item and abort door.
            self.assertTrue("flushCancelPlan(" in src, name)
            self.assertTrue(
                "flushCancelSettlePlan(" in src, name)
            self.assertTrue("outboxFlushId" in src, name)
            self.assertTrue(
                "outboxFlushCancelled" in src, name)
            # A delivered-after-cancel settle clears the
            # undelivered flag audit61 set at cancel time.
            self.assertTrue(
                "delete mine.undelivered" in src, name)


if __name__ == "__main__":
    unittest.main()
