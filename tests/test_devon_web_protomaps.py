"""Devon web proto-id map guard (stats/search/export).

Before: plain-object id maps read Object.prototype
as a found id. A synced entry whose id is
"__proto__" (likewise constructor/toString) matched
saved/pinned search filters with empty saved/pin
lists, crashed transcript export in the reminders
walk (remindersById["__proto__"].map), and proto-id
attachments/pins/saved/reactions were dropped as
already-seen in stats, activity and mark cleaning.
After: id-keyed maps in pins/saved/remind/reactions/
export/import/stats/search/activity are
null-prototype in both UIs; proto ids behave like
any other id. Landed not live.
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
NAMES = ("timestamps", "placevisibility", "presence",
         "reply-quote", "pins", "saved", "remind",
         "reactions", "transcript-export",
         "import-preview", "transcript-stats",
         "transcript-search", "search-filters",
         "activity-overview")


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class ProtoMapsTests(unittest.TestCase):
    def test_proto_ids_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in NAMES),
            "\n".join(_extract(CONSOLE, m)
                      for m in NAMES)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {stats: buildTranscriptStats," +
    " match: entryMatchesSearchFilters," +
    " exp: buildTranscriptExport," +
    " act: buildActivityOverview," +
    " pins: cleanPins, saved: cleanSaved," +
    " reactions: cleanReactions," +
    " imp: parseTranscriptImport};")();
  const now = 1700000000;
  const proto = {id: "__proto__", role: "you",
    text: "hello proto", ts: now, seq: 1};
  const ctor = {id: "constructor", role: "you",
    text: "hello ctor", ts: now, seq: 2};
  const plain = {id: "m-1", role: "you",
    text: "hello plain", ts: now, seq: 3};
  const pin = [{id: "__proto__", role: "you",
    text: "hello proto", seq: 1}];
  const att = {id: "m-2", role: "you", text: "pic",
    ts: now, seq: 4, attachments: [
      {id: "__proto__", kind: "image"},
      {id: "__proto__", kind: "image"},
      {id: "a-1", kind: "image"}]};
  const exp1 = p.exp([proto, plain], [], [], 0,
    "2023-11-14T22:13:20Z", [], []);
  const exp2 = p.exp([proto, plain], pin, [], 0,
    "2023-11-14T22:13:20Z",
    [{id: "__proto__", role: "you",
      text: "hello proto", seq: 1}],
    [{reminder_id: "r-1", id: "__proto__",
      role: "you", text: "hello proto",
      remind_at: now + 60, seq: 1}]);
  const imp = p.imp(JSON.stringify({
    kind: "devon-transcript-export", version: 2,
    entries: [proto, plain], pins: [], saved: [],
    reminders: []}));
  return {
    searchEmpty: [
      p.match(proto, {saved: true}, [], [],
        now, "UTC"),
      p.match(ctor, {pinned: true}, [], [],
        now, "UTC"),
      p.match(plain, {saved: true}, ["m-1"], [],
        now, "UTC")],
    statsPin: [
      p.stats([plain], pin, [], 0, "UTC", [],
        [], []).pinned,
      p.stats([plain], pin, [], 0, "UTC", [],
        [], []).pinnedOutside,
      p.stats([proto], pin, [], 0, "UTC", [],
        [], []).pinned],
    statsAtt: p.stats([att], [], [], 0, "UTC",
      [], [], []).attachments,
    expMarks: [exp1, exp2].map(function (e) {
      return e.entries.map(function (x) {
        return [x.id, !!x.pinned, !!x.saved,
          (x.reminders || []).length];
      });
    }),
    actAtt: p.act([att], 0, "UTC", now, "",
      "all", "all", []).buckets.today.attachments,
    cleanKept: [
      p.pins(pin).length,
      p.saved([{id: "__proto__", role: "you",
        text: "x", seq: 1}]).length,
      p.reactions([{id: "__proto__",
        emoji: "👍", seq: 1}]).length],
    impMarks: imp.preview.entries.map(
      function (x) {
        return [x.id, !!x.pinned, !!x.saved];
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
        self.assertEqual(web["searchEmpty"],
                         [False, False, True])
        self.assertEqual(web["statsPin"], [0, 1, 1])
        self.assertEqual(web["statsAtt"], 2)
        self.assertEqual(
            web["expMarks"],
            [[["__proto__", False, False, 0],
              ["m-1", False, False, 0]],
             [["__proto__", True, True, 1],
              ["m-1", False, False, 0]]])
        self.assertEqual(web["actAtt"], 2)
        self.assertEqual(web["cleanKept"], [1, 1, 1])
        self.assertEqual(
            web["impMarks"],
            [["__proto__", False, False],
             ["m-1", False, False]])


if __name__ == "__main__":
    unittest.main()
