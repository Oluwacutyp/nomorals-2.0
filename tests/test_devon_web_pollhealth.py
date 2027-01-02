"""Devon web poll health: a dead server must not look alive.

Before: the Vercel UI swallowed every poll failure
("surfaced on send; stay quiet"), so if Devon's server
died or the token was revoked while the tab sat open, the
connection bar kept claiming "Connected" from the last
probe and replies simply never arrived -- the offline
banner only answers the browser being offline, not the
server being gone. The console UI surfaced each failure
raw in the meta line, flickering on a single transient
blip and never announcing recovery.

After: one identical pure poll-health plan in both UIs.
Consecutive poll failures are counted; a rejected token
(401/403) is named at once, three failures in a row name
Devon unreachable, a single blip and junk readings never
cry wolf, the browser-offline banner keeps ownership
while offline, and the first success clears the warning
and restores the connected state.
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
class PollHealthTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* poll-health:start.*?"
            r"/\* poll-health:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure poll-health block must "
                         "be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {pollHealthPlan, pollHealthNext};")();
  return {
    ok: f.pollHealthPlan(0, null, true),
    blip: f.pollHealthPlan(1, null, true),
    two: f.pollHealthPlan(2, 500, true),
    three: f.pollHealthPlan(3, null, true),
    many: f.pollHealthPlan(40, 502, true),
    auth403: f.pollHealthPlan(1, 403, true),
    auth401: f.pollHealthPlan(0, 401, true),
    offline: f.pollHealthPlan(9, null, false),
    offlineAuth: f.pollHealthPlan(9, 403, false),
    junkStreak: f.pollHealthPlan("3", null, true),
    junkStatus: f.pollHealthPlan(1, "403", true),
    junkOnline: f.pollHealthPlan(3, null, "yes"),
    negStreak: f.pollHealthPlan(-5, null, true),
    nextOk: f.pollHealthNext(7, true),
    nextFail: f.pollHealthNext(2, false),
    nextJunk: f.pollHealthNext("x", false),
    nextJunkOk: f.pollHealthNext(3, "yes"),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        # A blip never cries wolf.
        for key in ("ok", "blip", "two", "junkStreak",
                    "junkStatus", "negStreak"):
            self.assertFalse(r[key]["show"], key)
        # Three in a row names Devon unreachable.
        for key in ("three", "many", "junkOnline"):
            self.assertTrue(r[key]["show"], key)
            self.assertEqual(r[key]["kind"], "unreachable",
                             key)
            self.assertTrue(
                "keeps checking" in r[key]["text"], key)
        # A rejected token is named at once, not after
        # three silent polls.
        for key in ("auth403", "auth401"):
            self.assertTrue(r[key]["show"], key)
            self.assertEqual(r[key]["kind"], "auth", key)
            self.assertTrue("token" in r[key]["text"], key)
        # While the browser is offline the offline banner
        # owns the message; health never fights it.
        for key in ("offline", "offlineAuth"):
            self.assertFalse(r[key]["show"], key)
        # Streak arithmetic: success resets, failure
        # counts, junk never counts as success.
        self.assertEqual(r["nextOk"], 0)
        self.assertEqual(r["nextFail"], 3)
        self.assertEqual(r["nextJunk"], 1)
        self.assertEqual(r["nextJunkOk"], 4)

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertTrue("pollHealthPlan(" in source)
            self.assertTrue("pollHealthNext(" in source)
        # Vercel: the warning rides the connection bar and
        # recovery re-probes instead of leaving "bad" up.
        self.assertTrue('setConn("bad", health.text)' in JS)
        self.assertTrue("chatPollFailStreak" in JS)
        # Console: the warning rides the meta line, a
        # rejected token still opens the token box, and
        # recovery clears only its own warning text.
        self.assertTrue("pollFailStreak" in CONSOLE)
        self.assertTrue("pollHealthText" in CONSOLE)


if __name__ == "__main__":
    unittest.main()
