"""Devon web marks overview.

Before: saved, pinned and reacted messages each
lived in their own panel with their own count;
nothing answered "what have I marked, how many
distinct messages is that, and which marks point
outside this browser's retained window" in one
place.

After: both UIs gain a Marks (n) overview over
all three kinds — counts per kind, distinct and
multi-marked messages, retained versus outside
totals, reactions by emoji, search with kind
filter, and per-row Jump to message (retained)
or Open the kind panel. Rows rebuild only
through the existing cleaners; forged items and
smuggled fields never list; deleted or aged-out
saved/pinned messages stay wordless; reactions
outside the window are counted, never worded;
clear-floor marks stay hidden. Identical pure
logic both UIs; textContent-only; no server
change.
"""
import json
import pathlib
import re
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class MarksOverviewLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        def block(source):
            return "\n".join(
                _extract(source, m) for m in (
                    "timestamps", "pins", "saved",
                    "reactions", "reactions-panel",
                    "marks-overview"))
        blocks = [block(JS), block(web_mod._CONSOLE_PAGE)]
        self.assertEqual(
            _extract(JS, "marks-overview"),
            _extract(web_mod._CONSOLE_PAGE,
                     "marks-overview"))
        script = r"""
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const entries = [
  {id: "e-cleared", seq: 2, role: "you",
   text: "cleared words"},
  {id: "e1", seq: 3, role: "devon", ts: 1767225600,
   text: "zebra plan shipped"},
  {id: "e2", seq: 4, role: "you", text: "",
   attachments: [{id: "m-1", kind: "image",
     name: "cat.png", caption: ""}]},
  {id: "e3", seq: 5, role: "devon", deleted: true,
   text: "gone words"},
  {id: "e-x", role: "system", text: "forged words"}];
const saved = [
  {id: "e1", seq: 3, role: "devon",
   text: "zebra plan shipped", token: "SECRETTOKEN"},
  {id: "e-out", seq: 20, role: "user",
   text: "outside saved"},
  {id: "e-gone", seq: 21, deleted: true,
   text: "SECRETDELETEDWORDS"},
  {id: "e-cleared", seq: 2, role: "you",
   text: "cleared saved"},
  {id: "bad id!", role: "you", text: "forged saved"},
  {id: "e1", seq: 3, role: "devon",
   text: "duplicate saved"}];
const pins = [
  {id: "e1", seq: 3, role: "devon",
   text: "zebra plan shipped", edited: true},
  {id: "e2", seq: 4, role: "you", text: "",
   attachment_kind: "image",
   attachment_name: "cat.png", attachment_count: 1,
   data_b64: "SECRETBYTES"},
  {id: "e-aged", seq: 22, unavailable: true,
   text: "SECRETAGEDWORDS"},
  {id: "e-cleared", seq: 2, role: "you",
   text: "cleared pinned"}];
const reactions = [
  {id: "e1", seq: 3, emoji: "🔥"},
  {id: "e2", seq: 4, emoji: "❤️"},
  {id: "e-out", seq: 20, emoji: "🔥"},
  {id: "e3", seq: 5, emoji: "👍"},
  {id: "e-cleared", seq: 2, emoji: "🎉"},
  {id: "e-bad", emoji: "<script>"},
  {id: "e1", seq: 3, emoji: "😂"}];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildMarksOverview," +
    " marksOverviewLines, marksRowLabel};")();
  const all = fns.buildMarksOverview(entries, saved,
    pins, reactions, 2, "", "all", "America/Denver");
  const zebra = fns.buildMarksOverview(entries, saved,
    pins, reactions, 2, "zebra", "all",
    "America/Denver");
  const pinnedOnly = fns.buildMarksOverview(entries,
    saved, pins, reactions, 2, "", "pinned",
    "America/Denver");
  const none = fns.buildMarksOverview(entries, saved,
    pins, reactions, 2, "nope-nope", "all",
    "America/Denver");
  const junk = fns.buildMarksOverview(entries, saved,
    pins, reactions, 2, "", "bogus",
    "America/Denver");
  const empty = fns.buildMarksOverview([], [], [],
    [], 0, "", "all", "");
  const forged = fns.buildMarksOverview(
    [{id: "e-x", role: "system", text: "forged"}],
    [{id: "bad id!", role: "you", text: "forged"}],
    [{id: "e-y", role: "system", text: "forged"}],
    [{id: "e-z", emoji: "<b>"}], 0, "", "all", "");
  return {all, zebra, pinnedOnly, none, junk, empty,
    forged, lines: fns.marksOverviewLines(all),
    noneLines: fns.marksOverviewLines(none),
    emptyLines: fns.marksOverviewLines(empty),
    labels: all.items.map(fns.marksRowLabel)};
});
console.log(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        a, b = json.loads(result.stdout)
        self.assertEqual(a, b)
        r = a
        all_ = r["all"]
        # saved e1/e-out/e-gone, pinned e1/e2/e-aged,
        # reactions e1/e2/e-out/e3 = 10 marks on
        # e1,e-out,e-gone,e2,e-aged,e3 = 6 distinct;
        # e1 (all three), e2 (pin+reaction),
        # e-out (saved+reaction) multi-marked.
        self.assertEqual(all_["total"], 10)
        self.assertEqual(all_["counts"],
                         {"saved": 3, "pinned": 3,
                          "reaction": 4})
        self.assertEqual(all_["distinct"], 6)
        self.assertEqual(all_["multi"], 3)
        # retained rows: saved e1, pinned e1/e2,
        # reactions e1/e2; outside: saved e-out/e-gone,
        # pinned e-aged, reactions e-out/e3.
        self.assertEqual(all_["retained"], 5)
        self.assertEqual(all_["outside"], 5)
        self.assertEqual(all_["gone"], 2)
        self.assertEqual(all_["emojiCounts"],
                         {"🔥": 2, "❤️": 1, "👍": 1})
        self.assertEqual(
            [(i["kind"], i["entryId"])
             for i in all_["items"]],
            # Saved newest first, reactions
            # oldest first (consol66).
            [("saved", "e-gone"), ("saved", "e-out"),
             ("saved", "e1"), ("pinned", "e1"),
             ("pinned", "e2"), ("pinned", "e-aged"),
             ("reaction", "e2"), ("reaction", "e1")])
        blob = json.dumps(r)
        for secret in ("SECRETTOKEN", "SECRETBYTES",
                       "SECRETDELETEDWORDS",
                       "SECRETAGEDWORDS", "data_b64",
                       "forged saved", "duplicate saved",
                       "cleared saved", "cleared pinned",
                       "cleared words", "gone words",
                       "forged words"):
            self.assertNotIn(secret, blob)
        self.assertEqual(
            [(i["kind"], i["entryId"])
             for i in r["zebra"]["items"]],
            [("saved", "e1"), ("pinned", "e1"),
             ("reaction", "e1")])
        self.assertEqual(
            [i["entryId"]
             for i in r["pinnedOnly"]["items"]],
            ["e1", "e2", "e-aged"])
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["junk"]["kind"], "all")
        self.assertEqual(len(r["junk"]["items"]), 8)
        self.assertEqual(r["empty"]["total"], 0)
        self.assertEqual(r["forged"]["total"], 0)
        lines = "\n".join(r["lines"])
        self.assertIn("Marks — 10 mark(s) on 6 "
                      "distinct message(s)", lines)
        self.assertIn("3 saved, 3 pinned, 4 "
                      "reaction(s)", lines)
        self.assertIn("5 in this browser's retained "
                      "window, 5 outside it", lines)
        self.assertIn("held by Devon and synced",
                      lines)
        self.assertIn("3 message(s) carry more than "
                      "one kind of mark", lines)
        self.assertIn("Reactions by emoji: 👍 ×1, "
                      "❤️ ×1, 🔥 ×2", lines)
        self.assertIn("2 saved or pinned message(s) "
                      "were deleted or aged out", lines)
        self.assertIn("No mark matches",
                      "\n".join(r["noneLines"]))
        self.assertIn("nothing marked yet",
                      "\n".join(r["emptyLines"]))
        labels = "\n".join(r["labels"])
        self.assertIn("Saved · Devon: zebra plan "
                      "shipped", labels)
        self.assertIn("Pinned · Devon: zebra plan "
                      "shipped (edited)", labels)
        self.assertIn("[image: cat.png]", labels)
        self.assertIn("message was deleted", labels)
        self.assertIn("no longer in the synced "
                      "transcript", labels)
        self.assertIn("Reaction 🔥 · Devon: zebra",
                      labels)
        self.assertIn("outside this browser's "
                      "retained window", labels)


class MarksOverviewWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in (
                'id="chat-marks-toggle"',
                'id="chat-marks-bar"',
                'id="chat-marks-head"',
                'id="chat-marks-search"',
                'id="chat-marks-kind"',
                'id="chat-marks-list"',
                'id="chat-marks-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderMarksOverview",
                       "buildMarksOverview(chatTranscript,",
                       "marksOverviewLines(ov)",
                       "marksRowLabel(row)",
                       "marksRowAction(r)",
                       '"Jump to message"',
                       '"Open saved"',
                       '"Open pinned"',
                       '"Open reactions"',
                       "e.id === row.entryId"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="markstoggle"',
                       'id="marksbar"',
                       'id="markshead"',
                       'id="markssearch"',
                       'id="markskind"',
                       'id="markslist"',
                       'id="marksclose"',
                       "renderMarksOverview",
                       "buildMarksOverview(transcript,",
                       "marksOverviewLines(ov)",
                       "marksRowLabel(row)",
                       "marksRowAction(r)",
                       '"Jump to message"',
                       '"Open saved"',
                       '"Open pinned"',
                       '"Open reactions"',
                       "e.id===row.entryId"):
            self.assertIn(needle, page)
        self.assertNotIn('markslist").innerHTML', page)
        self.assertNotIn(
            'chat-marks-list").innerHTML', JS)
