"""Devon web device/activity ageing (audit72).

Before: Devices presence ("online" / "last seen x ago"),
the Elsewhere age, and the other-device typing/recording/
dictating "now" bars only re-rendered when a transcript
sync or heartbeat settled. In an offline or unreachable
chat those settles stop, so a device read "online"
forever, Elsewhere kept its birth age, and "typing now"
never expired -- even though every summary is a pure
function of now and the 30s local label-age tick (audit68)
already ran.

After: the same local tick recomputes the five device/
activity texts from the last synced state and re-renders
those bars only when a text actually changed (signature
plan), with no fetch. Focus/typed device name survive via
the audit70 nav-focus restore in those renders.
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


class DeviceAgeTests(unittest.TestCase):
    def test_summaries_age_purely_with_now(self):
        # The pure blocks the tick recomputes: identical in
        # both UIs, and ageing is purely a function of now.
        blocks = []
        for start, end in (
                ("/* placevisibility:start",
                 "/* placevisibility:end */"),
                ("/* presence:start", "/* presence:end */"),
                ("/* ownertyping:start",
                 "/* ownertyping:end */"),
                ("/* labelage:start", "/* labelage:end */")):
            block = _slice(JS, start, end)
            self.assertEqual(block, _slice(CONSOLE, start, end),
                             start)
            blocks.append(block)
        # placevisibility needs recentEntry/cleanPlaceDevice
        # neighbours; stub the two it calls.
        stub = """
function recentEntry(hash) {
  return {hash: hash, label: "Chat"};
}
"""
        script = stub + "\n".join(blocks) + """
var own = "owndevice1", other = "otherdev1";
var presence = [{device: other, ui: "web",
  last_seen: 1000, label: ""}];
var typing = [{device: other, ui: "web", until: 1010}];
var place = {device: other, hash: "#/chat", ts: 1000};
function texts(now) {
  var e = elsewherePlace(place, own, "#/status", now,
    presence);
  return [presenceSummaryText(presence, own, now),
    e ? e.label + " · " + e.age : "",
    ownerTypingSummaryText(typing, own, now, presence)];
}
var at1005 = texts(1005), at1200 = texts(1200);
var plan1 = timeLabelAgePlan(null, at1005);
var planSame = timeLabelAgePlan(plan1.signature, at1005);
var planAged = timeLabelAgePlan(plan1.signature, at1200);
console.log(JSON.stringify({at1005: at1005,
  at1200: at1200, same: planSame.render,
  aged: planAged.render,
  junk: timeLabelAgePlan(plan1.signature, null)}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        self.assertIn("online", got["at1005"][0])
        self.assertIn("just now", got["at1005"][1])
        self.assertIn("Typing", got["at1005"][2])
        # Offline ageing: online flips to last-seen, the
        # Elsewhere age grows, typing expires.
        self.assertIn("last seen 3m ago", got["at1200"][0])
        self.assertIn("3m ago", got["at1200"][1])
        self.assertEqual(got["at1200"][2], "")
        self.assertFalse(got["same"])
        self.assertTrue(got["aged"])
        self.assertFalse(got["junk"]["render"])

    def _tick_reages(self, source, name):
        if True:
            tick = _slice(source,
                          "function timeLabelAgeTick",
                          "setInterval(timeLabelAgeTick")
            for needle in ("presenceSummaryText",
                           "elsewherePlace",
                           "ownerTypingSummaryText",
                           "ownerRecordingSummaryText",
                           "ownerDictatingSummaryText",
                           "presenceRender()",
                           "placeRender()",
                           "ownerTypingRender()",
                           "ownerRecordingRender()",
                           "ownerDictatingRender()"):
                self.assertIn(needle, tick, name + " " + needle)
            # Local only: ageing must work offline.
            self.assertNotIn("api(", tick, name)
            self.assertNotIn("call(", tick, name)



class DeviceAgeWiringTests(unittest.TestCase):
    def test_tick_reages_web(self):
        DeviceAgeTests()._tick_reages(JS, "web")

    def test_tick_reages_console(self):
        DeviceAgeTests()._tick_reages(CONSOLE, "console")


if __name__ == "__main__":
    unittest.main()
