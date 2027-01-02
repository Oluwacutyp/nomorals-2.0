"""Devon web message share sheet (audit103).

Before: every entry had Copy, but nothing called the
Web Share API (0 hits for navigator.share in either
UI), so sending a Devon reply on to another app on a
phone meant copy, switch apps, paste -- and the
installed app (audit99) still had no share sheet.

After: one identical messageshare block in both UIs.
Entries get a Share button only where the browser
really has a share sheet (no dead button elsewhere);
it shares the entry's raw words only, exactly what
Copy carries -- never the quote, stamp, labels,
attachment descriptors, a link, or any credential.
A cancelled sheet is silent; a refused share names
Copy as the road that still works. Deleted and
attachment-only entries say so in words, like Copy.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class MessageShareTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* messageshare:start.*?"
            r"/\* messageshare:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure messageshare block identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
(async function () {
const out = [];
for (const block of blocks) {
  const f = new Function(block +
    ";return {shareSupported, shareTextPlan," +
    " shareMessageText};")();
  const calls = [];
  const nav = {share: function (data) {
    calls.push(data); return Promise.resolve(); }};
  const shared = await f.shareMessageText(nav, "hello");
  const cancelled = await f.shareMessageText(
    {share: function () {
      const e = new Error("x"); e.name = "AbortError";
      return Promise.reject(e); }}, "hello");
  const refused = await f.shareMessageText(
    {share: function () {
      throw new Error("no"); }}, "hello");
  const failed = await f.shareMessageText(
    {share: function () {
      return Promise.reject(new Error("no")); }},
    "hello");
  out.push({shared, cancelled, refused, failed, calls,
    supported: f.shareSupported(nav),
    unsupported: f.shareSupported({}),
    junkNav: f.shareSupported(null),
    plan: f.shareTextPlan("words", nav),
    empty: f.shareTextPlan("   ", nav),
    junkText: f.shareTextPlan(null, nav),
    noApi: f.shareTextPlan("words", {}),
    canShareNo: f.shareTextPlan("words",
      {share: function () {},
       canShare: function () { return false; }}),
    unavailable: await f.shareMessageText({}, "words")});
}
console.log(JSON.stringify(out));
})();
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        # Words only: no title, no link, nothing else rides.
        self.assertEqual(r["calls"], [{"text": "hello"}])
        self.assertEqual(r["plan"], {"text": "words"})
        self.assertEqual(r["shared"], "shared")
        # Cancelling the sheet is silent, never an error.
        self.assertEqual(r["cancelled"], "cancelled")
        self.assertEqual(r["refused"], "failed")
        self.assertEqual(r["failed"], "failed")
        self.assertEqual(r["unavailable"], "unavailable")
        self.assertTrue(r["supported"])
        # No share API means no button, never a dead one.
        self.assertFalse(r["unsupported"])
        self.assertFalse(r["junkNav"])
        self.assertIsNone(r["empty"])
        self.assertIsNone(r["junkText"])
        self.assertIsNone(r["noApi"])
        self.assertIsNone(r["canShareNo"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            block = self._extract(source)
            self.assertIn("nav.share", block)
            self.assertIn("AbortError", block)
            # Text and media entries both carry the button
            # beside Copy (definition + wiring sites).
            self.assertGreaterEqual(
                source.count("shareButton("), 3,
                "definition + text + media wiring")
            # Share carries exactly what Copy carries.
            self.assertIn("copyEntryText", source)
            self.assertIn("Share failed", source)


if __name__ == "__main__":
    unittest.main()
