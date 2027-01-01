"""Devon web stats/search origin-device naming.

Before: sent/edited/deleted/saved/pinned/scheduled/
reaction/draft/quoted/thread/attachment/activity/
link/code rows named their origin device, but the
Stats panel never broke your messages down by
sending device and transcript search could not find
a message by device name (search fields were text,
captions and attachment names only). After: Stats
reads "Your delivered messages sent on My Phone
x2" and searching the device name matches, with a
"sent on My Phone" search line; both UIs compose
the owner-chosen label already synced with presence
for delivered owner entries only. Claimed names
never ride (only the random tag already on the
entry is read), junk tags/labels name none,
Devon/deleted/queued/undelivered entries name
none, legacy entries read as before. Landed not
live.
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


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class StatsSearchNameTests(unittest.TestCase):
    def test_pure_both_uis(self):
        for marker in ("transcript-stats",
                       "search-filters"):
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        names = ("timestamps", "reply-quote", "pins",
                 "saved", "remind", "reactions",
                 "transcript-export",
                 "placevisibility",
                 "transcript-stats",
                 "transcript-search",
                 "search-filters")
        blocks = [
            "\n".join(_extract(JS, m) for m in names),
            "\n".join(_extract(CONSOLE, m)
                      for m in names)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {stats: buildTranscriptStats," +
    " lines: transcriptStatsLines," +
    " find: findFilteredMatches," +
    " plain: findTranscriptMatches," +
    " fields: entrySearchFields};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "desk-tag-22", ui: "console",
     last_seen: now - 60, label: "Desk"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const entries = [
    {id: "e1", role: "you", text: "alpha",
     ts: now, seq: 1, sent_device: "phone-tag-1",
     name: "Claimed Name"},
    {id: "e2", role: "you", text: "beta",
     ts: now, seq: 2, sent_device: "phone-tag-1"},
    {id: "e3", role: "you", text: "gamma",
     ts: now, seq: 3, sent_device: "desk-tag-22"},
    {id: "e4", role: "devon", text: "delta",
     ts: now, seq: 4, sent_device: "phone-tag-1"},
    {id: "e5", role: "you", text: "legacy",
     ts: now, seq: 5},
    {id: "e6", role: "you", text: "junk",
     ts: now, seq: 6,
     sent_device: "me@secretplace.example"},
    {id: "e7", role: "you", text: "junklabel",
     ts: now, seq: 7, sent_device: "tablet-tag-3"},
    {id: "e8", role: "you", text: "",
     ts: now, seq: 8, deleted: true,
     sent_device: "phone-tag-1"},
    {id: "e9", role: "you", text: "queued",
     ts: now, seq: 9, queued: true,
     sent_device: "phone-tag-1"},
    {id: "e10", role: "you", text: "failed",
     ts: now, seq: 10, undelivered: true,
     sent_device: "phone-tag-1"}];
  const stats = p.stats(entries, [], [], 0, "UTC",
    [], [], presence);
  const find = function (q) {
    return p.find(entries, q, {}, [], [], now,
      "UTC", presence);
  };
  return {
    sentDevices: stats.sentDevices,
    lines: p.lines(stats),
    legacyLines: p.lines(p.stats(
      [entries[4]], [], [], 0, "UTC", [], [],
      presence)),
    phoneSearch: find("my phone"),
    deskSearch: find("desk"),
    sentOnSearch: find("sent on"),
    plainSearch: p.plain(entries, "my phone",
      presence),
    fields: entries.map(function (e) {
      return p.fields(e, presence)
        .filter(function (f) {
          return f.field === "device";
        }).map(function (f) { return f.text; });
    })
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
        self.assertNotIn("Claimed", json.dumps(web))
        self.assertEqual(
            web["sentDevices"],
            [{"name": "My Phone", "count": 2},
             {"name": "Desk", "count": 1}])
        self.assertIn(
            "Your delivered messages sent on "
            "My Phone \u00d72, Desk \u00d71.",
            web["lines"])
        self.assertFalse(any(
            "sent on" in line
            for line in web["legacyLines"]))
        self.assertEqual(
            [(m["index"], m["field"])
             for m in web["phoneSearch"]],
            [(0, "device"), (1, "device")])
        self.assertEqual(
            [(m["index"], m["field"])
             for m in web["deskSearch"]],
            [(2, "device")])
        self.assertEqual(len(web["sentOnSearch"]), 3)
        self.assertEqual(len(web["plainSearch"]), 2)
        self.assertEqual(
            web["fields"],
            [["sent on My Phone"],
             ["sent on My Phone"],
             ["sent on Desk"],
             [], [], [], [], [], [], []])

    def test_wiring_both_uis(self):
        self.assertIn(
            "Date.now()/1000,tzName,presenceSynced)",
            CONSOLE)
        self.assertIn(
            "entrySearchFields(e,presenceSynced)",
            CONSOLE)
        self.assertIn(
            "reminderList,\npresenceSynced))", CONSOLE)
        self.assertIn(
            "chatTimezone, presenceSynced)", JS)
        self.assertIn(
            "entrySearchFields(e, presenceSynced)",
            JS)
        self.assertIn(
            "chatReminders, presenceSynced)", JS)


if __name__ == "__main__":
    unittest.main()
