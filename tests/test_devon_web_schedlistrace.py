"""Devon web stale scheduled-list refresh race.

Before: the scheduled list refreshed every 30s with no
generation guard, and schedule/reschedule settles applied
their returned list unconditionally. A slow refresh begun
before a cancel could settle after it and resurrect the
cancelled row (inviting a second cancel), and a refresh
begun before a schedule could settle after it and drop
the new row (inviting a duplicate schedule that sends
twice). After: every refresh bumps a list generation and
only the latest may apply; a schedule/reschedule/cancel
mutation bumps a mutation counter, and its settle applies
its list only if no newer mutation began, otherwise it
refreshes fresh instead of applying a stale snapshot.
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
        block_app = _extract(JS, "schedlist")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "schedlist")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// A refresh begun before a cancel settles after the
// cancel's own refresh began: stale, never applies, so
// the cancelled row cannot resurrect.
let gen = schedListNextGen(0);
const staleRefresh = gen;
gen = schedListNextGen(gen); // cancel settle refresh
assert.strictEqual(
  schedListApplyPlan(gen, staleRefresh).apply, false);
assert.strictEqual(
  schedListApplyPlan(gen, gen).apply, true);
// Two refreshes: only the latest begun may apply.
let g2 = schedListNextGen(0);
const first = g2;
g2 = schedListNextGen(g2);
assert.strictEqual(schedListApplyPlan(g2, first).apply,
  false);
assert.strictEqual(schedListApplyPlan(g2, g2).apply,
  true);
// A mutation settle with no newer mutation begun
// applies its list; one superseded by a newer mutation
// (reordered responses) must not apply its stale
// snapshot -- it refreshes instead.
let mut = schedListNextGen(0);
const older = mut;
assert.strictEqual(
  schedListMutationSettlePlan(mut, older).apply, true);
mut = schedListNextGen(mut);
assert.strictEqual(
  schedListMutationSettlePlan(mut, older).apply, false);
assert.strictEqual(
  schedListMutationSettlePlan(mut, mut).apply, true);
// Junk generations never apply and never wedge the
// next refresh or mutation.
for (const junk of [null, undefined, "x", -1, 1.5, {}]) {
  assert.strictEqual(schedListNextGen(junk), 1,
    String(junk));
  assert.strictEqual(
    schedListApplyPlan(3, junk).apply, false,
    String(junk));
  assert.strictEqual(
    schedListMutationSettlePlan(3, junk).apply, false,
    String(junk));
}
assert.strictEqual(schedListApplyPlan(0, 0).apply,
  false);
assert.strictEqual(
  schedListMutationSettlePlan(0, 0).apply, false);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # Refresh door guards its settle; schedule,
            # reschedule and cancel mutations bump the
            # mutation counter; schedule/reschedule
            # settles check supersession before applying.
            self.assertGreaterEqual(
                source.count("schedListApplyPlan("), 2)
            self.assertGreaterEqual(
                source.count("schedListMutationSettlePlan("),
                3)
            self.assertGreaterEqual(
                source.count("schedListNextGen("), 5)


if __name__ == "__main__":
    unittest.main()
