"""Devon web cleared parts must not resurrect locally.

Before: "Clear this browser" persisted a local floor, but
the console UI kept its session and its parts poll had no
floor check, so an unread reply part at or below the floor
rendered (and persisted) the cleared words right back in
this browser. The vercel UI dodged that only by rotating
its session -- orphaning typing/in-flight drain -- while
its done note claimed "session untouched". After: both
UIs share a pure partfloor plan (a part shows only above
the local floor; junk seq cannot prove it is new once a
floor exists), both polls skip floored parts, and the
vercel clear no longer rotates the session, so the done
note is true in both UIs.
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
        block_app = _extract(JS, "partfloor")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "partfloor")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
// Above the floor: a genuinely new reply still shows.
assert.strictEqual(partFloorShow(11, 10), true);
assert.strictEqual(partFloorShow(1, 0), true);
// At/below the floor: cleared here, never resurrect.
assert.strictEqual(partFloorShow(10, 10), false);
assert.strictEqual(partFloorShow(3, 10), false);
// Junk seq cannot prove newness once a floor exists;
// with no floor, legacy parts still show.
for (const bad of [0, -1, NaN, "x", null, undefined]) {
  assert.strictEqual(partFloorShow(bad, 10), false, bad);
  assert.strictEqual(partFloorShow(bad, 0), true, bad);
}
// Junk floor degrades to no floor, never hides new parts.
for (const bad of [-1, NaN, "x", null, undefined]) {
  assert.strictEqual(partFloorShow(5, bad), true, bad);
}
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_polls_skip_floored_parts(self):
        # Vercel poll guards before rendering a part, and
        # clear-this-browser no longer rotates the session
        # its done note calls untouched.
        i = JS.index("function pollConsole()")
        seg = JS[i:i + 1600]
        self.assertIn(
            "partFloorShow(entrySeqs[i], chatSyncFloor)",
            seg)
        j = JS.index('$("chat-clear").addEventListener')
        clear_seg = JS[j:j + 1600]
        self.assertNotIn("newChatSession", clear_seg)
        self.assertNotIn("function newChatSession()", JS)
        # Console poll guards the same way against syncFloor.
        con = web_mod._CONSOLE_PAGE
        k = con.index("function poll(){")
        seg2 = con[k:k + 900]
        self.assertIn("partFloorShow(seqs[i],syncFloor)",
                      seg2)


if __name__ == "__main__":
    unittest.main()
