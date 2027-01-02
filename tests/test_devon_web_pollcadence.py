"""Devon web poll cadence: single-flight, adaptive.

Before: both UIs polled on a fixed 1.5s setInterval with no
in-flight guard. On a slow link a poll (parts + typing, plus
a transcript sync every tenth tick) routinely takes longer
than 1.5s, so ticks piled up overlapping fetches competing
for the same thin connection and answers could land out of
order. The same fixed rate also ran while the tab was
hidden and while the browser was offline, waking the radio
forty times a minute for fetches that could not succeed.

After: one identical pure plan in both UIs. Visible and
online keeps today's 1.5s; hidden backs off to 10s (badge
and notifications still land, just not instantly); offline
backs off to 30s; a tick that finds a poll already in
flight skips instead of overlapping. Returning to the tab
or regaining the connection polls (and syncs) immediately,
so the backoff is never felt by a person looking at Devon.
Junk state never backs off: only a strict hidden/offline
reading slows the poll.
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
class PollCadenceTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* poll-cadence:start.*?"
            r"/\* poll-cadence:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure poll-cadence block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {pollCadencePlan, pollTickPlan};")();
  return {
    visible: f.pollTickPlan(false, false, true),
    hidden: f.pollTickPlan(false, true, true),
    offline: f.pollTickPlan(false, false, false),
    hiddenOffline: f.pollTickPlan(false, true, false),
    inflight: f.pollTickPlan(true, false, true),
    inflightHidden: f.pollTickPlan(true, true, true),
    junk: f.pollTickPlan("yes", "hidden", "offline"),
    junkCadence: f.pollCadencePlan(null, undefined),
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
        self.assertEqual(r["visible"],
                         {"run": True, "delayMs": 1500,
                          "reason": "visible"})
        self.assertEqual(r["hidden"],
                         {"run": True, "delayMs": 10000,
                          "reason": "hidden"})
        self.assertEqual(r["offline"],
                         {"run": True, "delayMs": 30000,
                          "reason": "offline"})
        self.assertEqual(r["hiddenOffline"]["delayMs"], 30000)
        self.assertEqual(r["inflight"],
                         {"run": False, "delayMs": 1500,
                          "reason": "inflight"})
        self.assertEqual(r["inflightHidden"],
                         {"run": False, "delayMs": 10000,
                          "reason": "inflight"})
        # Junk never backs off and never blocks a poll.
        self.assertEqual(r["junk"],
                         {"run": True, "delayMs": 1500,
                          "reason": "visible"})
        self.assertEqual(r["junkCadence"],
                         {"delayMs": 1500, "reason": "visible"})

    def test_wiring_both_uis(self):
        # No fixed-rate poll interval survives in either UI.
        self.assertNotIn("setInterval(poll,1500)", CONSOLE)
        self.assertNotIn("chatPollTimer = setInterval", JS)
        # Both UIs consult the plan and guard single-flight.
        for source in (JS, CONSOLE):
            self.assertIn("pollTickPlan(", source)
            self.assertIn("pollCadencePlan(", source)
        self.assertIn("chatPollInFlight", JS)
        self.assertIn("pollInFlight", CONSOLE)
        # Return-to-tab and reconnect poll immediately.
        self.assertIn("runConsolePollTick(true)", JS)
        self.assertIn("runPollTick(true)", CONSOLE)


if __name__ == "__main__":
    unittest.main()
