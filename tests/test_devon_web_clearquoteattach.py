"""Devon web clear vs reply quote, picks and listening.

Before: a reply quote pointing at a queued or still-sending
message -- an entry both clears keep -- was dropped
silently by both clears anyway (clear-this-browser called
clearReply unconditionally; clear-everywhere cleared the
captured quote on settle without checking the entry had
survived). A quote pointing at a cleared message also
vanished unnamed, so words left in the box sent unquoted
without warning; picked files staying attached and
read-aloud stopping on the clear were likewise unnamed
in both confirmations.

After: a quote whose entry survives the clear survives
with it; both confirmations name the quote fate first
(removed, words stay, send goes unquoted / kept with its
message), name picked files staying attached, and name
listening stopping. Nothing attached, no extra line.
Junk never names or keeps.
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
        app = _extract(JS, "clearconfirm")
        con = _extract(web_mod._CONSOLE_PAGE, "clearconfirm")
        self.assertEqual(app, con, "clearconfirm")
        script = app + r"""
const assert = require("assert");
// Quote fate: kept entry keeps its quote; cleared,
// deleted or absent parent loses it; junk never keeps.
var entries = [
  { id: "q1", queued: true },
  { id: "s1", sending: true },
  { id: "u1", undelivered: true },
  { id: "d1", queued: true, deleted: true },
  { id: "m1" }];
assert.strictEqual(clearQuoteFate("q1", entries), "kept");
assert.strictEqual(clearQuoteFate("s1", entries), "kept");
assert.strictEqual(clearQuoteFate("u1", entries), "kept");
assert.strictEqual(clearQuoteFate("d1", entries), "cleared");
assert.strictEqual(clearQuoteFate("m1", entries), "cleared");
assert.strictEqual(clearQuoteFate("gone", entries), "cleared");
assert.strictEqual(clearQuoteFate(null, entries), "");
assert.strictEqual(clearQuoteFate("", entries), "");
assert.strictEqual(clearQuoteFate(7, entries), "");
assert.strictEqual(clearQuoteFate("q1", null), "cleared");
assert.strictEqual(clearQuoteFate("q1", "junk"), "cleared");
// Kept-check used on settle (post-floor arrivals kept too).
assert.strictEqual(clearQuoteKept("m1", entries), true);
assert.strictEqual(clearQuoteKept("gone", entries), false);
assert.strictEqual(clearQuoteKept(null, entries), false);
assert.strictEqual(
  clearQuoteKept("d1", entries), false);
// Quote removed: fate named in both confirms.
var gone = { quote: "cleared" };
for (const t of [
    clearEverywhereConfirmText(0, 0, 0, null, null, gone),
    clearLocalConfirmText(9, 0, null, null, gone)]) {
  assert.ok(t.indexOf("reply quote") >= 0, t);
  assert.ok(t.indexOf("removed") >= 0, t);
  assert.ok(t.indexOf("not quote") >= 0, t);
}
// Quote kept with its surviving message: named as staying.
var kept = { quote: "kept" };
for (const t of [
    clearEverywhereConfirmText(0, 0, 0, null, null, kept),
    clearLocalConfirmText(9, 0, null, null, kept)]) {
  assert.ok(t.indexOf("reply quote") >= 0, t);
  assert.ok(t.indexOf("stays") >= 0, t);
  assert.ok(t.indexOf("will be removed") < 0, t);
}
// Picked files stay attached: counted and named.
var picks = { picks: 3 };
for (const t of [
    clearEverywhereConfirmText(0, 0, 0, null, null, picks),
    clearLocalConfirmText(9, 0, null, null, picks)]) {
  assert.ok(t.indexOf("3 picked file") >= 0, t);
  assert.ok(t.indexOf("stay attached") >= 0, t);
}
// Listening stops: named in both confirms.
var listen = { listening: true };
for (const t of [
    clearEverywhereConfirmText(0, 0, 0, null, null, listen),
    clearLocalConfirmText(9, 0, null, null, listen)]) {
  assert.ok(t.indexOf("read aloud") >= 0, t);
  assert.ok(t.indexOf("stops") >= 0, t);
}
// Nothing attached / junk adds no line, never wedges.
for (const bad of [null, undefined, 0, "attach", {},
    { quote: "maybe" }, { picks: "3" }, { picks: -2 },
    { listening: "yes" }, { quote: 7 }]) {
  var t = clearEverywhereConfirmText(0, 0, 0, null, null, bad);
  assert.ok(t.indexOf("reply quote") < 0,
    JSON.stringify(bad));
  assert.ok(t.indexOf("picked file") < 0,
    JSON.stringify(bad));
  assert.ok(t.indexOf("read aloud") < 0,
    JSON.stringify(bad));
  var l = clearLocalConfirmText(9, 0, null, null, bad);
  assert.ok(l.indexOf("reply quote") < 0,
    JSON.stringify(bad));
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
            # Attach state reaches both confirmations.
            self.assertGreaterEqual(
                source.count("clearComposerAttachState()"), 3)
            # Quote survival checked, not dropped blindly.
            self.assertIn("clearQuoteFate(", source)
            self.assertIn("clearQuoteKept(", source)


if __name__ == "__main__":
    unittest.main()
