"""Devon web day-rollover ageing (audit71).

Before: the 30s label-age tick (audit68) aged reminder and
scheduled countdowns, but nothing aged the calendar day.
In an idle or offline chat left open across midnight in
the chat timezone, the date divider kept calling
yesterday's messages "Today", a search date filter set to
today/yesterday/last-7-days kept matching the old day, and
the activity/home "today" buckets kept yesterday's counts
-- until some unrelated transcript change rebuilt the page.

After: the same local tick tracks the current day in the
chat timezone (pure identical dayAgePlan in the labelage
block); the first tick only seeds, junk never renders, and
a real day change rebuilds the transcript once (dividers,
search date filter, activity/home buckets) plus the
scheduled list, with no fetch.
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


class DayAgeTests(unittest.TestCase):
    def test_pure_plan_identical_and_true(self):
        block = _block(JS)
        self.assertEqual(block, _block(CONSOLE))
        script = block + """
var first = dayAgePlan(null, "2027-01-01");
console.log(JSON.stringify({
  first: first,
  same: dayAgePlan(first.day, "2027-01-01"),
  next: dayAgePlan(first.day, "2027-01-02"),
  back: dayAgePlan("2027-01-02", "2027-01-01"),
  junkDay: dayAgePlan(first.day, "banana"),
  junkDate: dayAgePlan(first.day, "2027-02-30"),
  junkPrev: dayAgePlan("banana", "2027-01-01"),
  empty: dayAgePlan(first.day, ""),
  nul: dayAgePlan(first.day, null)
}));"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        # First tick seeds only: the page just rendered.
        self.assertFalse(got["first"]["render"])
        self.assertEqual(got["first"]["day"], "2027-01-01")
        self.assertFalse(got["same"]["render"])
        self.assertTrue(got["next"]["render"])
        self.assertEqual(got["next"]["day"], "2027-01-02")
        # Clock/timezone moving the day back is a real
        # change too: labels must follow, not freeze.
        self.assertTrue(got["back"]["render"])
        for key in ("junkDay", "junkDate", "empty", "nul"):
            self.assertFalse(got[key]["render"], key)
            self.assertEqual(got[key]["day"], "2027-01-01",
                             key)
        self.assertFalse(got["junkPrev"]["render"])
        self.assertEqual(got["junkPrev"]["day"],
                         "2027-01-01")

    def test_tick_wired_both_uis(self):
        cases = (
            (JS, "web", "chatTimezone", "renderChatAll()"),
            (CONSOLE, "console", "tzName", "renderAll()"),
        )
        for source, name, tz, render in cases:
            tick = _slice(source,
                          "function timeLabelAgeTick",
                          "setInterval(timeLabelAgeTick")
            self.assertIn("dayAgePlan", tick, name)
            self.assertIn("stampParts", tick, name)
            self.assertIn(tz, tick, name)
            self.assertIn(render, tick, name)
            self.assertIn("renderScheduled()", tick, name)
            # Local only: ageing must work offline.
            self.assertNotIn("api(", tick, name)
            self.assertNotIn("call(", tick, name)


if __name__ == "__main__":
    unittest.main()
