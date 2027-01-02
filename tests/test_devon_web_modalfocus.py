"""Devon web modal focus (audit87).

Before: Settings and Keyboard-shortcuts declared
aria-modal="true" but Tab walked straight out of them
into the page behind -- only the lightbox trapped Tab.
Closing Settings (Close, Escape, backdrop, or Save)
also dropped keyboard focus to the page body: no
opener was captured, unlike shortcuts/lightbox which
return focus. A keyboard user tabbed from the top to
get back, and could tab through controls hidden
behind the modal while it was open.

After: pure identical modalfocus block in both UIs.
modalTabPlan wraps Tab/Shift+Tab at the dialog edges
(and pulls focus back in when it is not on a dialog
control); modalReturnPlan returns focus to the
opener only when focus was inside the dialog or on
the body, falling back to the Settings button for a
deep-link open with no opener, and never steals
focus the user already moved elsewhere. Wired to
Settings + shortcuts in the vercel UI and shortcuts
in the console UI; the lightbox keeps its own trap.
"""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class ModalFocusTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* modalfocus:start",
                   "/* modalfocus:end */"),
            _slice(PY, "/* modalfocus:start",
                   "/* modalfocus:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  wrapFwd: modalTabPlan(5, 4, false),
  wrapBack: modalTabPlan(5, 0, true),
  midFwd: modalTabPlan(5, 2, false),
  midBack: modalTabPlan(5, 2, true),
  singleFwd: modalTabPlan(1, 0, false),
  singleBack: modalTabPlan(1, 0, true),
  outsideFwd: modalTabPlan(5, -1, false),
  outsideBack: modalTabPlan(5, -1, true),
  none: modalTabPlan(0, -1, false),
  junkCount: modalTabPlan("5", 0, false),
  junkIndex: modalTabPlan(5, "x", false),
  junkShift: modalTabPlan(5, 4, "yes"),
  retOpener: modalReturnPlan(true, "inside"),
  retBody: modalReturnPlan(true, "body"),
  retFallback: modalReturnPlan(false, "inside"),
  retMoved: modalReturnPlan(true, "elsewhere"),
  retJunk: modalReturnPlan("yes", "inside"),
  retJunkWhere: modalReturnPlan(true, "banana")
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r["wrapFwd"], 0)
        self.assertEqual(r["wrapBack"], 4)
        # mid-dialog Tab is the browser's own business
        self.assertEqual(r["midFwd"], -1)
        self.assertEqual(r["midBack"], -1)
        self.assertEqual(r["singleFwd"], 0)
        self.assertEqual(r["singleBack"], 0)
        # focus not on a dialog control is pulled back in
        self.assertEqual(r["outsideFwd"], 0)
        self.assertEqual(r["outsideBack"], 4)
        self.assertEqual(r["none"], -1)
        self.assertEqual(r["junkCount"], -1)
        self.assertEqual(r["junkIndex"], -1)
        self.assertEqual(r["junkShift"], -1)
        self.assertEqual(r["retOpener"], "opener")
        self.assertEqual(r["retBody"], "opener")
        self.assertEqual(r["retFallback"], "fallback")
        # focus already moved by the user is never stolen
        self.assertEqual(r["retMoved"], "")
        self.assertEqual(r["retJunk"], "fallback")
        self.assertEqual(r["retJunkWhere"], "")

    def test_wiring_both_uis(self):
        # vercel: trap on settings + shortcuts, settings
        # captures and returns to its opener
        self.assertIn("modalTabPlan(", JS)
        self.assertIn("modalReturnPlan(", JS)
        self.assertIn("settingsReturnFocus", JS)
        self.assertIn('trapModalTab($("settings-modal")',
                      JS)
        self.assertIn('trapModalTab($("shortcuts-modal")',
                      JS)
        # console: trap on shortcuts
        self.assertIn("modalTabPlan(", PY)
        self.assertIn("trapModalTab(document.getElementById"
                      '("shortcutsmodal")', PY)


if __name__ == "__main__":
    unittest.main()
