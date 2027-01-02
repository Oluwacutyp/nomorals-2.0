"""Devon web duplicate snapshot tie parity.

Before: duplicate pin/saved/reminder/reaction/
scheduled rows kept the first copy when their
timestamps tied at the same second, so a stale
deleted pin (or old reaction/scheduled text)
first in the payload blocked the honest later
row at the same second -- while media and
transcript duplicates already let the later
row win. Server pin/saved/favourite/recent/
scheduled loaders tied the same way.

After: on a same-second timestamp tie the
later duplicate wins; a strictly newer first
row and a missing-time first row still stand. Landed not live.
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
TS = 1700000000


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class DupTieTests(unittest.TestCase):
    def test_later_duplicate_wins_tie_both_uis(self):
        markers = ["pins", "saved", "remind",
                   "reactions", "scheduled"]
        blocks = [[_extract(source, m)
                   for m in markers]
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const TS = 1700000000;
const out = blocks.map(function (set) {
  const p = new Function(set.join("\n") +
    "; return {pins: cleanPins, saved: cleanSaved," +
    " rem: cleanReminders, react: cleanReactions," +
    " sched: scheduledCleanList};")();
  const pin = p.pins([
    {id: "t-1", deleted: true, pinned_ts: TS},
    {id: "t-1", role: "you", text: "alive",
     pinned_ts: TS}])[0];
  const pinNewer = p.pins([
    {id: "t-1", role: "you", text: "newer",
     pinned_ts: TS + 9},
    {id: "t-1", deleted: true, pinned_ts: TS}])[0];
  const saved = p.saved([
    {id: "t-2", deleted: true, saved_ts: TS, seq: 5},
    {id: "t-2", role: "devon", text: "kept",
     saved_ts: TS, seq: 5}])[0];
  const rem = p.rem([
    {reminder_id: "r-1", id: "t-3", deleted: true,
     remind_at: TS + 3600, created_ts: TS},
    {reminder_id: "r-1", id: "t-3", role: "you",
     text: "ping", remind_at: TS + 3600,
     created_ts: TS}])[0];
  const react = p.react([
    {id: "t-4", emoji: "\u{1F525}", reacted_ts: TS},
    {id: "t-4", emoji: "\u{1F389}",
     reacted_ts: TS}])[0];
  const sched = p.sched([
    {id: "s-1", text: "stale", send_at: TS + 3600,
     created_ts: TS},
    {id: "s-1", text: "fresh", send_at: TS + 3600,
     created_ts: TS}])[0];
  return [pin.text || "deleted",
          pinNewer.text || "deleted",
          saved.text || "deleted",
          rem.text || "deleted",
          react.emoji, sched.text];
});
console.log(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        for ui in json.loads(result.stdout):
            self.assertEqual(
                ui, ["alive", "newer", "kept", "ping",
                     "\U0001F389", "fresh"])

    def test_server_loaders_later_duplicate_wins_tie(self):
        import tempfile
        store = {
            "version": 1, "seq": 2, "epoch": 1,
            "entries": [
                {"id": "t-1", "seq": 1,
                 "role": "you", "text": "one",
                 "ts": TS},
                {"id": "t-2", "seq": 2,
                 "role": "devon", "text": "two",
                 "ts": TS}],
            "pins": [
                {"id": "t-1", "seq": 1,
                 "pinned_ts": TS,
                 "device": "devold00"},
                {"id": "t-1", "seq": 1,
                 "pinned_ts": TS,
                 "device": "devnew00"}],
            "saved": [
                {"id": "t-2", "seq": 2,
                 "saved_ts": TS,
                 "device": "devold00"},
                {"id": "t-2", "seq": 2,
                 "saved_ts": TS,
                 "device": "devnew00"}],
        }
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td) / "transcript.json"
            path.write_text(json.dumps(store))
            adapter = web_mod.WebAdapter(
                transcript_dir=td)
            self.assertEqual(
                adapter._pins[0]["device"],
                "devnew00")
            self.assertEqual(
                adapter._saved[0]["device"],
                "devnew00")
