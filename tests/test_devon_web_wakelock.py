"""Devon web wake lock (audit105).

Before: voice recording runs up to 5:00 and dictation
listens until stopped, but nothing asked the screen to
stay awake (0 wakeLock hits in either UI), so a phone
whose screen timeout is shorter than the take locked
mid-recording and the microphone work was lost.

After: one identical wakelock block in both UIs plans
a screen wake lock only while recording or dictating,
only where the browser supports it and the page is
visible; wiring acquires on capture start, releases on
every stop/error/end path, and re-acquires when the
page becomes visible again mid-capture (the browser
drops the lock on hide). Refused or unsupported never
breaks capture.
"""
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
class WakeLockTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* wakelock:start.*?"
            r"/\* wakelock:end \*/", source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_plan_both_uis(self):
        blocks = [self._extract(JS), self._extract(CONSOLE)]
        self.assertEqual(blocks[0], blocks[1],
                         "pure wakelock block identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = [];
for (const block of blocks) {
  const f = new Function(block +
    ";return {wakeLockPlan, wakeLockAction};")();
  const base = {supported: true, visible: true};
  out.push({
    recording: f.wakeLockPlan(
      {...base, recording: true}),
    dictating: f.wakeLockPlan(
      {...base, dictating: true}),
    both: f.wakeLockPlan(
      {...base, recording: true, dictating: true}),
    idle: f.wakeLockPlan({...base}),
    unsupported: f.wakeLockPlan(
      {recording: true, supported: false,
       visible: true}),
    hidden: f.wakeLockPlan(
      {recording: true, supported: true,
       visible: false}),
    junk: f.wakeLockPlan(null),
    junkFlags: f.wakeLockPlan(
      {recording: "yes", dictating: 1,
       supported: true, visible: true}),
    acquire: f.wakeLockAction({want: true}, false),
    keep: f.wakeLockAction({want: true}, true),
    release: f.wakeLockAction({want: false}, true),
    none: f.wakeLockAction({want: false}, false),
    junkPlan: f.wakeLockAction(null, true),
  });
}
console.log(JSON.stringify(out));
"""
        import json
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["recording"],
                         {"want": True, "reason": "recording"})
        self.assertEqual(r["dictating"],
                         {"want": True, "reason": "dictating"})
        self.assertEqual(r["both"]["want"], True)
        self.assertEqual(r["idle"],
                         {"want": False, "reason": "idle"})
        self.assertEqual(r["unsupported"]["want"], False)
        self.assertEqual(r["hidden"]["want"], False)
        self.assertEqual(r["junk"]["want"], False)
        self.assertEqual(r["junkFlags"]["want"], False)
        self.assertEqual(r["acquire"], "acquire")
        self.assertEqual(r["keep"], "none")
        self.assertEqual(r["release"], "release")
        self.assertEqual(r["none"], "none")
        self.assertEqual(r["junkPlan"], "release")

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("navigator.wakeLock.request", source)
            self.assertIn('"screen"', source)
            # acquire/release driven from capture lifecycle
            self.assertGreaterEqual(
                source.count("syncWakeLock()"), 6)
            # re-acquire after the browser drops it on hide
            self.assertIn("visibilitychange", source)
            # refused lock is caught, never breaks capture
            self.assertRegex(
                source,
                r"wakeLock\.request\(.screen.\)"
                r"[\s\S]{0,600}\.catch\(")


if __name__ == "__main__":
    unittest.main()
