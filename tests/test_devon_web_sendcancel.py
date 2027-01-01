"""Devon web in-flight send cancel.

Before: a send in flight had no cancel door at all and
the API fetch had no timeout -- in the Vercel UI the
composer and Send stayed disabled until the fetch
settled, so a hung connection locked the user out of
their own composer until reload, and in the console UI
the only escape was likewise reload/close (boot
recovery then re-queued it, sending words the user may
have wanted to stop). After: a Stop send door rides
every in-flight send in both UIs. Stopping while the
message is still being prepared (nothing dispatched)
is a true not-sent: the entry goes, words/attachments
stay in the composer. Stopping after dispatch aborts
the fetch but is honest that abort is not unsend: the
entry stays undelivered/unconfirmed under its original
client_id, so a resend dedupes server-side and Devon
cannot get it twice; attachment sends name that files
must be attached again. A settled send offers no door.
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
        block_app = _extract(JS, "sendcancel")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "sendcancel")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Preparing: nothing dispatched, true not-sent.
let p = sendCancelPlan("preparing", false);
assert.strictEqual(p.action, "notsent");
assert.ok(p.confirm.includes("Nothing has been sent"));
assert.ok(p.note.includes("nothing was sent"));
// Preparing with attachments: same not-sent fate.
p = sendCancelPlan("preparing", true);
assert.strictEqual(p.action, "notsent");
assert.ok(p.confirm.includes("attachments"));
// Dispatched: abort is not unsend, honest fate.
p = sendCancelPlan("sending", false);
assert.strictEqual(p.action, "unconfirmed");
assert.ok(p.confirm.includes("may already have"));
assert.ok(p.confirm.includes("does not unsend"));
assert.ok(p.confirm.includes("cannot get it twice"));
assert.ok(p.note.includes("unconfirmed"));
assert.ok(!p.note.includes("nothing was sent"));
// Dispatched with attachments: attach-again named.
p = sendCancelPlan("sending", true);
assert.strictEqual(p.action, "unconfirmed");
assert.ok(p.confirm.includes("attached again"));
assert.ok(p.note.includes("attached again"));
// Settled / junk phases offer no door.
for (const phase of ["done", "", null, undefined, 7]) {
  p = sendCancelPlan(phase, false);
  assert.strictEqual(p.action, "none", String(phase));
  assert.strictEqual(p.confirm, "");
  assert.strictEqual(p.note, "");
}
// Only our own abort counts as a cancel settle; a
// stray AbortError or a network failure never does.
assert.strictEqual(
  sendCancelIsAbort("AbortError", true), true);
assert.strictEqual(
  sendCancelIsAbort("AbortError", false), false);
assert.strictEqual(
  sendCancelIsAbort("TypeError", true), false);
assert.strictEqual(sendCancelIsAbort(null, true), false);
console.log("sendcancel ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("sendcancel ok", out.stdout)

    def test_wiring_both_uis(self):
        con = web_mod._CONSOLE_PAGE
        for src, name in ((JS, "app"), (con, "console")):
            # A Stop send door is offered in flight and
            # asks with the honest plan text first.
            self.assertTrue("Stop send" in src, name)
            self.assertTrue("sendCancelPlan(" in src, name)
            self.assertTrue("AbortController" in src, name)
            self.assertTrue("sendCancelIsAbort(" in src, name)
            # Dispatch is signalled so abort reaches fetch.
            self.assertTrue("signal" in src, name)
        # Vercel api(): signal forwarded, abort not
        # rewritten as unreachable/network.
        self.assertTrue("opts.signal" in JS)
        self.assertTrue('err.name === "AbortError"' in JS)


if __name__ == "__main__":
    unittest.main()
