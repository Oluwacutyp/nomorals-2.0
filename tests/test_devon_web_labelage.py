"""Devon web time-label ageing (audit68).

Before: reminder rows say "in 2 minutes" / "due" from
reminderLabel(item, Date.now()), but renderReminders only
runs when the reminder list changes or the transcript
rebuilds. In an idle chat an open reminders panel (and the
pending/home overviews fed by it) kept the label it was
born with forever: "in 2 minutes" still showed ten minutes
later and never flipped to due. Scheduled rows had a 30s
api refresh, but a failed refresh froze their labels the
same way, with no local re-render.

After: a 30s tick recomputes the reminder and scheduled
time labels and re-renders locally only when a label
actually changed (pure identical timeLabelAgePlan), so
countdowns stay true and flip to due in an idle or offline
chat, without rebuilding rows (and eating clicks/focus)
when nothing aged.
"""
import json
import pathlib
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


def _block(source):
    return _slice(source, "/* labelage:start",
                  "/* labelage:end */")


class LabelAgeTests(unittest.TestCase):
    def test_pure_plan_identical_and_true(self):
        block = _block(JS)
        self.assertEqual(block, _block(CONSOLE))
        script = block + """
var before=["in 2 minutes","in 1 hour"];
var aged=["due","in 1 hour"];
var first=timeLabelAgePlan(null, before);
console.log(JSON.stringify({
  first: first,
  same: timeLabelAgePlan(first.signature, before),
  aged: timeLabelAgePlan(first.signature, aged),
  empty: timeLabelAgePlan("", []),
  junk: timeLabelAgePlan(42, "nope"),
  junkRows: timeLabelAgePlan("", [null, 7, "in 1 hour"])
}));"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        self.assertTrue(got["first"]["render"])
        self.assertFalse(got["same"]["render"])
        self.assertTrue(got["aged"]["render"])
        self.assertNotEqual(got["aged"]["signature"],
                            got["first"]["signature"])
        self.assertFalse(got["empty"]["render"])
        self.assertFalse(got["junk"]["render"])
        self.assertTrue(got["junkRows"]["render"])

    def test_tick_wired_both_uis(self):
        cases = (
            (JS, "web", "chatReminders", "chatSyncFloor"),
            (CONSOLE, "console", "reminderList",
             "syncFloor"),
        )
        for source, name, reminders, floor in cases:
            self.assertIn("timeLabelAgePlan", source, name)
            self.assertIn("setInterval(timeLabelAgeTick",
                          source, name)
            tick = _slice(source,
                          "function timeLabelAgeTick",
                          "setInterval(timeLabelAgeTick")
            self.assertIn("reminderLabel", tick, name)
            self.assertIn(reminders, tick, name)
            self.assertIn(floor, tick, name)
            self.assertIn("scheduledLabel", tick, name)
            self.assertIn("renderReminders()", tick, name)
            self.assertIn("renderScheduled()", tick, name)
            # Local re-render only: the tick must not fetch,
            # so labels age true even while offline.
            self.assertNotIn("api(", tick, name)
            self.assertNotIn("call(", tick, name)


if __name__ == "__main__":
    unittest.main()
