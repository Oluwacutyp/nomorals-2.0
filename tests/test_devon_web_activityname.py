"""Devon web activity naming composition.

Before: device naming labelled the Devices
bar, but typing/recording/dictating and
Elsewhere bars still said only Web or
Console, so two same-kind devices stayed
indistinguishable exactly where activity
mattered. After: those bars compose the
owner-chosen label already synced with
presence, matched by the same random tag
— no new words ride anywhere; unnamed or
junk-labelled devices read as before.
Landed not live.
"""
import json
import pathlib
import re
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
DEPS = ["panel-nav", "panel-deeplink",
        "msg-deeplink", "thread-deeplink",
        "search-deeplink", "view-deeplink",
        "settings-deeplink", "browser-deeplink",
        "pair-deeplink", "status-deeplink",
        "breadcrumbs", "recents",
        "placevisibility", "presence",
        "ownertyping", "ownerrecording",
        "ownerdictating"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class ActivityNameTests(unittest.TestCase):
    def test_pure_composition_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        for marker in ("presence", "ownertyping",
                       "ownerrecording",
                       "ownerdictating",
                       "placevisibility"):
            self.assertEqual(
                _extract(JS, marker),
                _extract(CONSOLE, marker), marker)
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {labelFor: deviceLabelFor," +
    " name: deviceActivityName," +
    " typing: ownerTypingSummaryText," +
    " recording: ownerRecordingSummaryText," +
    " dictating: ownerDictatingSummaryText," +
    " elsewhere: elsewherePlace};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "desk-tag-2", ui: "web",
     last_seen: now - 60, label: "Desk"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"},
    {device: "own-tag-4", ui: "web",
     last_seen: now - 10, label: "Laptop"}];
  const act = [
    {device: "phone-tag-1", ui: "web",
     until: now + 10},
    {device: "desk-tag-2", ui: "web",
     until: now + 9},
    {device: "tablet-tag-3", ui: "console",
     until: now + 8},
    {device: "own-tag-4", ui: "web",
     until: now + 10}];
  return {
    labelFor: p.labelFor("phone-tag-1", presence),
    junkLabel: p.labelFor("tablet-tag-3",
      presence),
    noPresence: p.labelFor("phone-tag-1",
      undefined),
    typing: p.typing(act, "own-tag-4", now,
      presence),
    recording: p.recording(act, "own-tag-4",
      now, presence),
    dictating: p.dictating(act, "own-tag-4",
      now, presence),
    unnamed: p.typing(act, "own-tag-4", now),
    elsewhere: p.elsewhere(
      {device: "phone-tag-1",
       hash: "#/chat/panel/home", ts: now - 120},
      "own-tag-4", "#/chat", now, presence),
    elsewhereUnnamed: p.elsewhere(
      {device: "tablet-tag-3",
       hash: "#/chat/panel/home", ts: now - 120},
      "own-tag-4", "#/chat", now, presence)
  };
});
process.stdout.write(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        web, console = json.loads(result.stdout)
        self.assertEqual(web, console)
        self.assertNotIn("secretplace",
                         json.dumps(web))
        self.assertEqual(web["labelFor"], "My Phone")
        self.assertEqual(web["junkLabel"], "")
        self.assertEqual(web["noPresence"], "")
        self.assertEqual(
            web["typing"],
            "Typing on My Phone (Web) and "
            "Desk (Web) and Console now")
        self.assertEqual(
            web["recording"],
            "Recording a voice note on "
            "My Phone (Web) and Desk (Web) and "
            "Console now")
        self.assertEqual(
            web["dictating"],
            "Dictating on My Phone (Web) and "
            "Desk (Web) and Console now")
        self.assertEqual(
            web["unnamed"],
            "Typing on Web and Web and Console now")
        self.assertEqual(
            web["elsewhere"]["deviceName"],
            "My Phone")
        self.assertEqual(
            web["elsewhereUnnamed"]["deviceName"],
            "")

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            for needle in (
                    "deviceLabelFor",
                    "deviceActivityName",
                    "Elsewhere on ",
                    "presenceSynced);"):
                self.assertIn(needle, source,
                              f"{name}: {needle}")

        def state(source):
            start = source.index(
                "var PLACE_DEVICE_KEY")
            end = source.index(
                "var EMOJI_RECENTS_KEY", start)
            return source[start:end]
        self.assertEqual(state(JS), state(CONSOLE))


if __name__ == "__main__":
    unittest.main()
