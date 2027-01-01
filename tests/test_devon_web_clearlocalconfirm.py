"""Devon web clear-this-browser confirmation.

Before: "Clear everywhere" asked first (audit30), but the
adjacent "Clear this browser" fired on a single click. It
persists a local floor, so the history it hides cannot be
brought back in this browser (no undo), pins/saved/
reminders for those messages stop showing here, and the
vercel UI even started a new chat session while the done
note claimed the session was untouched. After: both UIs
confirm first with words naming exactly that -- local
only, no undo here, synced copy stays on Devon and other
devices, queued/undelivered stay, scheduled still send --
and cancelling leaves everything untouched.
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
        block_app = _extract(JS, "clearconfirm")
        block_con = _extract(web_mod._CONSOLE_PAGE,
                             "clearconfirm")
        self.assertEqual(block_app, block_con)
        script = block_app + r"""
const assert = require("assert");
const t = clearLocalConfirmText(12);
assert.ok(t.includes("this browser only"), t);
assert.ok(t.includes("12"), t);
assert.ok(/cannot be undone|no undo/i.test(t), t);
assert.ok(t.includes("other devices"), t);
assert.ok(/pins/i.test(t) && /saved/i.test(t) &&
  /reminders/i.test(t), t);
assert.ok(/queued/i.test(t) &&
  /undelivered/i.test(t), t);
assert.ok(/scheduled/i.test(t) &&
  /still send/i.test(t), t);
assert.ok(/memory/i.test(t), t);
// Junk / empty counts degrade to honest generic words,
// never NaN or a negative count.
for (const bad of [0, -3, NaN, "x", null, undefined]) {
  const s = clearLocalConfirmText(bad);
  assert.ok(s.includes("this browser only"), s);
  assert.ok(!/NaN|-\d/.test(s), s);
}
// Fractional counts floor, like the everywhere text.
assert.ok(clearLocalConfirmText(2.9).includes("2 "));
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ok", out.stdout)

    def test_wiring_both_uis_confirm_before_clear(self):
        # Vercel UI: confirm gates the local clear handler,
        # before the floor is persisted.
        i = JS.index('$("chat-clear").addEventListener')
        seg = JS[i:i + 400]
        self.assertIn("confirm(clearLocalConfirmText(", seg)
        self.assertLess(seg.index("confirm("),
                        seg.index("chatSyncFloor ="))
        # Console UI: same, before syncFloor moves.
        con = web_mod._CONSOLE_PAGE
        j = con.index('getElementById("clear").onclick')
        seg2 = con[j:j + 300]
        self.assertIn("confirm(clearLocalConfirmText(", seg2)
        self.assertLess(seg2.index("confirm("),
                        seg2.index("syncFloor="))


if __name__ == "__main__":
    unittest.main()
