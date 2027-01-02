"""Devon web proto-id map guard 2 (panels/sync).

Before: plain-object id maps remained in slash,
scheduled, outbox, reactions panel, voice and
attachments panels, marks/content overviews and
sync plans. A synced id/name "__proto__" (likewise
constructor) was dropped as already-seen from
scheduled/slash/outbox/voice/attachments, counted
as retained in marks with no such entry, crashed
the reactions panel (byId["__proto__"] read
Object.prototype, hit.entry undefined), zeroed
content distinctMessages, and marks kindsById
wrote kind flags onto Object.prototype itself.
After: every id/name/href/emoji/device-keyed map
is null-prototype in both UIs; proto ids behave
like any other id and nothing pollutes the
prototype. Landed not live.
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
         "slash", "scheduled", "saved", "pins",
         "reactions", "reactions-panel", "outbox",
         "transcript-export", "voice-panel",
         "attachments-overview", "marks-overview",
         "links-panel", "code-panel", "media-gallery",
         "content-overview", "medialabel", "rich-render",
         "reply-quote", "code-render")


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class ProtoMaps2Tests(unittest.TestCase):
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
    "; return {sched: scheduledCleanList," +
    " slash: cleanSlashCommands," +
    " outbox: cleanOutbox, voice: buildVoicePanel," +
    " att: buildAttachmentsOverview," +
    " marks: buildMarksOverview," +
    " content: buildContentOverview," +
    " react: buildReactionsPanel};")();
  const now = 1700000000, res = [];
  res.push(JSON.stringify([
    p.sched([{id: "__proto__", text: "a", send_at: now},
      {id: "__proto__", text: "dup", send_at: now},
      {id: "constructor", text: "b", send_at: now},
      {id: "s-1", text: "c", send_at: now}])
      .map(function (x) { return x.id; }),
    p.slash([{name: "__proto__"},
      {name: "constructor"}, {name: "help"}])
      .map(function (x) { return x.name; }),
    p.outbox([
      {client_id: "__proto__", payload: {text: "a"}},
      {client_id: "o-1", payload: {text: "b"}}])
      .map(function (x) { return x.client_id; })]));
  const vent = [{id: "m-1", role: "you", text: "v",
    ts: now, seq: 1, attachments: [
      {id: "__proto__", kind: "audio", voice: true},
      {id: "__proto__", kind: "audio", voice: true},
      {id: "a-1", kind: "audio"}]}];
  const vp = p.voice(vent, 0, "", "all", null);
  const ao = p.att(vent, 0, "", "all", "all", null);
  res.push(JSON.stringify(
    [vp.total, vp.voice, ao.total, ao.counts.audio]));
  const saved = [
    {id: "__proto__", role: "you",
     text: "proto saved", seq: 1},
    {id: "m-9", role: "you", text: "plain", seq: 2}];
  const mo = p.marks([], saved, [], [], 0, "",
    "all", "UTC", null);
  res.push(JSON.stringify([
    mo.items.map(function (r) {
      return [r.entryId, r.retained]; }),
    mo.distinct, mo.retained, mo.outside,
    ({}).saved === true, ({}).pinned === true]));
  const rp = p.react(
    [{id: "__proto__", role: "you", text: "hi proto",
      ts: now, seq: 1}],
    [{id: "__proto__", emoji: "❤️", seq: 1}],
    0, "", "UTC", null);
  const rp2 = p.react([],
    [{id: "__proto__", emoji: "❤️", seq: 1}],
    0, "", "UTC", null);
  res.push(JSON.stringify(
    [rp.total, rp.outside, rp2.total, rp2.outside]));
  const co = p.content(
    [{id: "__proto__", role: "you",
      text: "see https://example.com/x\n```js\n1\n```",
      ts: now, seq: 1}], 0, "", "all", "UTC", null);
  res.push(JSON.stringify(
    [co.counts, co.distinctMessages, co.items.length]));
  const junk = [null, 42, "x", [],
    {id: "__proto__", role: "you",
     text: "SECRET " + "x".repeat(5000),
     ts: NaN, seq: Infinity, token: "SECRET"}];
  res.push(JSON.stringify([
    p.sched(junk).length,
    p.voice(junk, 0, "", "all", null).total,
    p.att(junk, 0, "", "all", "all", null).total,
    p.marks(junk, saved, [], [], 0, "",
      "all", "UTC", null).distinct]));
  return res;
});
console.log(JSON.stringify(out));
"""
        r = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[:2000])
        a, b = json.loads(r.stdout)
        self.assertEqual(a, b)
        self.assertEqual(json.loads(a[0]), [
            ["__proto__", "constructor", "s-1"],
            ["__proto__", "constructor", "help"],
            ["__proto__", "o-1"]])
        self.assertEqual(json.loads(a[1]), [2, 1, 2, 2])
        self.assertEqual(json.loads(a[2]), [
            # Saved newest first (consol66).
            [["m-9", False], ["__proto__", False]],
            2, 0, 2, False, False])
        self.assertEqual(json.loads(a[3]), [1, 0, 0, 1])
        self.assertEqual(json.loads(a[4]), [
            {"link": 1, "code": 1, "media": 0}, 1, 2])


if __name__ == "__main__":
    unittest.main()
