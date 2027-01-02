"""Devon web storage-persistence protection.

Before: both UIs keep the draft, the offline outbox, saved
and scheduled messages in this browser's local storage, but
neither ever asked the browser to protect that storage
(navigator.storage.persist), so under storage pressure the
browser could silently evict it and queued messages would
vanish without ever sending.

After: both UIs ask for persistent storage only when the
app is installed or something real is at risk (a saved
draft or queued messages), never when already protected,
and not again for 30 days after an ask that did not grant
protection, because some browsers prompt for it.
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
NOW = 1800000000000
DAY = 86400000


@unittest.skipUnless(shutil.which("node"), "node required")
class StoragePersistTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* storage-persist:start.*?"
            r"/\* storage-persist:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_persist_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure persist block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const NOW = %d, DAY = %d;
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {storagePersistPlan};")();
  const p = f.storagePersistPlan;
  return {
    installed: p(true, false, true, false, 0, NOW),
    atRisk: p(true, false, false, true, 0, NOW),
    nothingAtRisk: p(true, false, false, false, 0, NOW),
    already: p(true, true, true, true, 0, NOW),
    unsupported: p(false, false, true, true, 0, NOW),
    junkSupported: p("yes", false, true, true, 0, NOW),
    junkInstalled: p(true, false, "yes", false, 0, NOW),
    askedYesterday: p(true, false, true, false,
      NOW - DAY, NOW),
    asked31DaysAgo: p(true, false, true, false,
      NOW - 31 * DAY, NOW),
    junkLastAsked: p(true, false, true, false,
      "yesterday", NOW),
    futureLastAsked: p(true, false, true, false,
      NOW + DAY, NOW),
  };
});
console.log(JSON.stringify(out));
""" % (NOW, DAY)
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for r in json.loads(proc.stdout):
            self.assertEqual(r["installed"], {"request": True})
            self.assertEqual(r["atRisk"], {"request": True})
            # No prompt for a casual visit with nothing
            # to lose, none when already protected or
            # unsupported, and junk never triggers an ask.
            for key in ("nothingAtRisk", "already",
                        "unsupported", "junkSupported",
                        "junkInstalled", "askedYesterday",
                        "futureLastAsked"):
                self.assertEqual(r[key], {"request": False},
                                 key)
            # A refused ask is retried after 30 days, and
            # a junk record does not block protection.
            self.assertEqual(r["asked31DaysAgo"],
                             {"request": True})
            self.assertEqual(r["junkLastAsked"],
                             {"request": True})

    def test_wiring_both_uis(self):
        for src in (JS, CONSOLE):
            self.assertIn("protectDevonStorage", src)
            self.assertIn("storagePersistPlan", src)
            self.assertIn(".persisted()", src)
            self.assertIn(".persist()", src)
            self.assertIn(
                "devon.storage.persist.asked.v1", src)
        # Each UI checks its own draft/outbox keys for
        # something real at risk at boot.
        self.assertIn("devon.web.draft.v1", JS)
        self.assertIn("devon.web.outbox.v1", JS)
        self.assertIn("devon.console.draft.v1", CONSOLE)
        self.assertIn("devon.console.outbox.v1", CONSOLE)


if __name__ == "__main__":
    unittest.main()
