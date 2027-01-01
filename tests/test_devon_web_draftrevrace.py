"""Devon web stale draft revision race.

Before: the synced composer draft was applied
unconditionally from every door. A slow transcript sync
begun at draft rev 5 could settle after a typing flush
landed rev 6: the base regressed to rev 5, queued ops
based on rev 6 were dropped as mismatched, and the older
draft was applied over the composer (it equalled the
newer base), silently reverting the user's words. A
flush/409 settle arriving after a newer sync regressed
the base the same way. After: a pure draftrev plan
ignores any synced draft older than the known base
(retiring only the flushed op), lets an equal revision
flush queued ops without re-applying, and applies only
a newer (or first) revision.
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
        block_app = _extract(JS, "draftrev")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "draftrev")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// First sync (no base yet) accepts and applies.
assert.deepStrictEqual(draftRevPlan(undefined, 5),
  { action: "newer", apply: true });
assert.deepStrictEqual(draftRevPlan(null, 0),
  { action: "newer", apply: true });
// A newer revision from another device applies.
assert.deepStrictEqual(draftRevPlan(5, 6),
  { action: "newer", apply: true });
// Equal revision: queued ops may flush, but the draft
// is not re-applied over the composer.
assert.deepStrictEqual(draftRevPlan(6, 6),
  { action: "same", apply: false });
// Stale sync settling after a flush landed rev 6:
// ignored entirely, never reverts base or composer.
assert.deepStrictEqual(draftRevPlan(6, 5),
  { action: "stale", apply: false });
assert.deepStrictEqual(draftRevPlan(6, 0),
  { action: "stale", apply: false });
// Junk synced revisions never apply; junk base is a
// first sync only when the synced revision is clean.
for (const junk of [null, undefined, "6", -1, 1.5,
                    NaN, Infinity, {}]) {
  assert.deepStrictEqual(draftRevPlan(6, junk),
    { action: "ignore", apply: false }, String(junk));
}
assert.deepStrictEqual(draftRevPlan("x", 3),
  { action: "newer", apply: true });
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            # NoteSync, flush success and 409 settle all
            # consult the plan; stale settles retire the
            # flushed op without regressing the base.
            self.assertGreaterEqual(
                source.count("draftRevPlan("), 4)
            self.assertIn(
                'revPlan.action === "stale"', source)
            self.assertIn(
                'revPlan.action !== "same"', source)


if __name__ == "__main__":
    unittest.main()
