"""Devon web clear-everywhere in-flight race.

Before: "Clear everywhere" stayed live while its request
was in flight, so a second confirmed clear could wipe a
message sent after the first. Its success settle also
dropped every synced entry (including one that arrived
after the clear point, seq above the new floor), and
unconditionally cleared the reply quote and transcript
search -- destroying a quote picked or search typed while
the clear was in flight, and rewriting the saved draft
without that quote.
After: one clear in flight at a time (a second click is
named busy, never sent; the button disables), entries
above the clear floor stay, and the settle only clears
the reply/search that were captured at click time.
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
        block_app = _extract(JS, "clearflight")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "clearflight")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Nothing in flight: the clear may send.
assert.strictEqual(clearFlightBeginPlan(false).send, true);
// A clear already in flight: never a second send, and
// the refusal names the busy fate instead of silence.
let plan = clearFlightBeginPlan(true);
assert.strictEqual(plan.send, false);
assert.ok(plan.note.includes("lready clearing"), plan.note);
assert.ok(plan.note.includes("not sent"), plan.note);
// Junk in-flight values never block a real clear.
for (const junk of [null, undefined, 0, "", {}]) {
  assert.strictEqual(clearFlightBeginPlan(junk).send, true);
}
// Pending entries stay whatever the floor says.
for (const key of ["queued", "undelivered", "sending"]) {
  const e = { seq: 3 }; e[key] = true;
  assert.strictEqual(clearFlightKeepEntry(e, 10), true, key);
}
// A synced entry above the clear floor arrived after
// the clear point and stays; at or below it goes.
assert.strictEqual(
  clearFlightKeepEntry({ seq: 11 }, 10), true);
assert.strictEqual(
  clearFlightKeepEntry({ seq: 10 }, 10), false);
assert.strictEqual(
  clearFlightKeepEntry({ seq: 3 }, 10), false);
// Junk entries/floors never keep a synced entry.
for (const junk of [null, undefined, 42, "", {}]) {
  assert.strictEqual(clearFlightKeepEntry(junk, 10), false);
}
assert.strictEqual(
  clearFlightKeepEntry({ seq: 11 }, "10"), false);
assert.strictEqual(
  clearFlightKeepEntry({ seq: "11" }, 10), false);
// Settle clears only the captured reply/search.
let done = clearFlightDonePlan("msg-1", "msg-1", "a|all",
  "a|all");
assert.strictEqual(done.clearReply, true);
assert.strictEqual(done.clearSearch, true);
// Quote picked / search typed in flight survives.
done = clearFlightDonePlan("msg-1", "msg-2", "a|all",
  "b|all");
assert.strictEqual(done.clearReply, false);
assert.strictEqual(done.clearSearch, false);
// No quote at click, one picked in flight: kept.
done = clearFlightDonePlan(null, "msg-2", "", "b|all");
assert.strictEqual(done.clearReply, false);
assert.strictEqual(done.clearSearch, false);
// Junk captured values never clear anything.
for (const junk of [42, {}, undefined]) {
  done = clearFlightDonePlan(junk, junk, junk, junk);
  assert.strictEqual(done.clearReply, false);
  assert.strictEqual(done.clearSearch, false);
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
            # The in-flight guard gates every clear.
            self.assertIn("clearFlightBeginPlan(", source)
            self.assertIn("clearFlightInFlight", source)
            # The settle keeps post-clear entries and only
            # clears the captured reply/search.
            self.assertIn("clearFlightKeepEntry(", source)
            self.assertIn("clearFlightDonePlan(", source)
            self.assertIn("clearFlightSearchSnapshot(",
                          source)


if __name__ == "__main__":
    unittest.main()
