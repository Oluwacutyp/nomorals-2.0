"""Devon web Browser/Pairing auto-refresh (audit73).

Before: Status auto-refreshed every 15s, but Browser and
Pairing only refreshed on route entry or manual Refresh.
Pairing-code age, Telegram expiry, linked status and
browser session age froze until the user remembered to
tap Refresh -- exactly while waiting for a phone approval
or a login code to land.

After: the same 15s cadence refreshes whichever of
Browser/Pairing is current, guarded so a tick never wipes
a typed Telegram code/password, never races a pairing
action or an in-flight refresh, and never runs behind
the settings modal or in a hidden tab. Focus on a card
button/link is stashed and restored by stable key.
Overlapping refreshes are generation-guarded so a slow
earlier fetch cannot overwrite a newer render.
"""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class ViewRefreshTests(unittest.TestCase):
    def test_plan_pure(self):
        block = _slice(JS, "/* viewrefresh:start",
                       "/* viewrefresh:end */")
        script = block + """
var clean = {hidden: false, settingsOpen: false,
  dirtyInput: false, actionBusy: false,
  refreshBusy: false};
function plan(view, patch) {
  var g = Object.assign({}, clean, patch || {});
  return viewRefreshPlan(view, g);
}
console.log(JSON.stringify({
  browser: plan("browser"),
  pair: plan("pair"),
  chat: plan("chat"),
  status: plan("status"),
  junkView: plan("banana"),
  nullGuard: viewRefreshPlan("pair", null),
  hidden: plan("pair", {hidden: true}),
  settings: plan("pair", {settingsOpen: true}),
  dirty: plan("pair", {dirtyInput: true}),
  dirtyBrowser: plan("browser", {dirtyInput: true}),
  action: plan("pair", {actionBusy: true}),
  refresh: plan("browser", {refreshBusy: true}),
  truthyJunk: plan("pair", {hidden: "yes"}),
  focusOk: viewFocusPlan("pair|toggle|whatsapp~main",
    "pair", ["pair|toggle|whatsapp~main",
             "pair|start|whatsapp~main"]),
  focusGone: viewFocusPlan("pair|toggle|gone",
    "pair", ["pair|start|whatsapp~main"]),
  focusWrongView: viewFocusPlan(
    "browser|link|s1", "pair", ["browser|link|s1"]),
  focusJunk: viewFocusPlan("pair|toggle",
    "pair", ["pair|toggle"]),
  focusKey: viewFocusKey("pair", "toggle",
    "whatsapp~main"),
  focusKeyPipe: viewFocusKey("pair", "toggle", "a|b"),
  focusKeyJunk: viewFocusKey("chat", "toggle", "x")
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        self.assertEqual(r["browser"],
                         {"refresh": "browser", "reason": ""})
        self.assertEqual(r["pair"],
                         {"refresh": "pair", "reason": ""})
        for key in ("chat", "status", "junkView"):
            self.assertEqual(r[key]["refresh"], "", key)
        self.assertEqual(r["nullGuard"]["refresh"], "")
        self.assertEqual(r["hidden"],
                         {"refresh": "", "reason": "hidden"})
        self.assertEqual(r["settings"]["reason"], "settings")
        self.assertEqual(r["dirty"]["reason"], "input")
        # Browser cards hold no inputs; a dirty flag from
        # elsewhere must not freeze Browser.
        self.assertEqual(r["dirtyBrowser"]["refresh"],
                         "browser")
        self.assertEqual(r["action"]["reason"], "action")
        self.assertEqual(r["refresh"]["reason"], "refresh")
        self.assertEqual(r["truthyJunk"]["refresh"], "")
        self.assertEqual(r["focusOk"],
                         "pair|toggle|whatsapp~main")
        self.assertIsNone(r["focusGone"])
        self.assertIsNone(r["focusWrongView"])
        self.assertIsNone(r["focusJunk"])
        self.assertEqual(r["focusKey"],
                         "pair|toggle|whatsapp~main")
        self.assertEqual(r["focusKeyPipe"], "")
        self.assertEqual(r["focusKeyJunk"], "")

    def test_wiring(self):
        # Timer scheduled at boot on the Status cadence,
        # routed through the pure plan.
        self.assertIn("scheduleViewRefresh();", JS)
        self.assertIn("viewRefreshPlan(currentView", JS)
        self.assertIn("15000", _slice(
            JS, "function scheduleViewRefresh()",
            "/* ── browser card"))
        # Guard inputs are read from the live DOM/state:
        # typed tg code/password, settings modal, hidden
        # tab, in-flight pairing action / refresh.
        guard = _slice(JS, "function viewRefreshGuard()",
                       "function scheduleViewRefresh()")
        for needle in ("document.hidden", "settings-modal",
                       "pairActionBusy", "viewRefreshBusy",
                       "tg-form"):
            self.assertIn(needle, guard)
        # Generation guard: stale settles never render.
        self.assertIn("viewRefreshGen", JS)
        browser = _slice(JS, "function refreshBrowser()",
                         "/* ── pairing")
        self.assertIn("viewRefreshGen", browser)
        pair = _slice(JS, "function refreshPair()",
                      "/* ── settings modal")
        self.assertIn("viewRefreshGen", pair)
        # pairAction bumps generation + busy counter so a
        # refresh fetch started before an action cannot
        # overwrite the action's render.
        action = _slice(JS, "function pairAction(",
                        "function toggleLabel(")
        self.assertIn("pairActionBusy", action)
        self.assertIn("viewRefreshGen", action)
        # Focus stash/restore around both card wipes, and
        # controls tagged with stable keys.
        self.assertIn("viewFocusStash(", browser)
        self.assertIn("viewFocusRestore(", browser)
        self.assertIn("viewFocusStash(", _slice(
            JS, "function renderPair(", "function refreshPair()"))
        self.assertIn("data-view-focus", JS)


if __name__ == "__main__":
    unittest.main()
