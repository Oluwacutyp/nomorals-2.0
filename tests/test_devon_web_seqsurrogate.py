"""Devon web seq/surrogate coherence (consol21 probe).

Before: pin/saved/reaction cleaners kept seq=Infinity and
1e21 (JSON null / precision-lost, export-import dropped it,
clear-floor Infinity hid everything), unlike cleanReadSeq's
finite safe-integer law; snapshot caps sliced at 1000/2000/
20000 code units, splitting an astral character at the cap
into a lone high surrogate in quote/pin/saved/draft/caption.
After: seq/floor finite and <= MAX_SAFE_INTEGER everywhere;
snapshot caps never leave a lone surrogate.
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


@unittest.skipUnless(shutil.which("node"), "node required")
class SeqSurrogateUiTests(unittest.TestCase):
    def _block(self, source, name):
        m = re.search(
            r"/\* " + name + r":start.*?/\* " +
            name + r":end \*/", source, re.S)
        self.assertIsNotNone(m, name)
        return m.group(0)

    def test_both_uis(self):
        names = ("reply-quote", "draft", "pins", "saved",
                 "remind", "reactions", "scheduled",
                 "transcript-export")
        for name in names[1:]:
            self.assertEqual(
                self._block(JS, name),
                self._block(CONSOLE, name), name)
        variants = [
            [self._block(JS, n) for n in names],
            [self._block(CONSOLE, n) for n in names],
        ]
        for blocks in variants:
            self._run_ui(blocks)

    def _run_ui(self, blocks):
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const f = new Function(blocks.join("\n") +
  ";return {cleanQuote, cleanDraft, cleanPin, cleanPins," +
  " visiblePins, cleanSavedItem, cleanReminderItem," +
  " cleanReactions, visibleReactions, scheduledCleanList," +
  " buildTranscriptExport};")();
const EM = "\u{1F600}";
const lone = s => /[\uD800-\uDBFF]$/.test(s) ||
  /^[\uDC00-\uDFFF]/.test(s);
const snap = "x".repeat(999) + EM + "tail";
const q = f.cleanQuote({id: "t-1", role: "you", text: snap});
const pin = f.cleanPin(
  {id: "t-1", role: "you", text: snap, seq: Infinity});
const pinHuge = f.cleanPin(
  {id: "t-2", role: "you", text: "a", seq: 1e21});
const pinOk = f.cleanPin(
  {id: "t-3", role: "you", text: "a", seq: 9007199254740991});
const saved = f.cleanSavedItem(
  {id: "t-1", role: "you", text: snap, seq: Infinity});
const rem = f.cleanReminderItem(
  {reminder_id: "r-1", id: "t-1", role: "you", text: snap,
   seq: Infinity, remind_at: 2000000000});
const draft = f.cleanDraft(
  {text: "x".repeat(19999) + EM + "tail"});
const react = f.cleanReactions(
  [{id: "t-1", emoji: "\u2764\uFE0F", seq: Infinity},
   {id: "t-2", emoji: "\u2764\uFE0F", seq: 3}]);
const exp = f.buildTranscriptExport(
  [{id: "t-9", role: "you", text: "hi", seq: Infinity}], [], [], 0, "", [], [], null);
console.log(JSON.stringify({
  qLen: q.text.length, qLone: lone(q.text),
  qTrunc: q.text_truncated === true,
  pinLen: pin.text.length, pinLone: lone(pin.text),
  pinSeq: pin.seq === undefined ? null : pin.seq,
  pinHugeSeq: pinHuge.seq === undefined ? null : pinHuge.seq,
  pinOkSeq: pinOk.seq,
  savedLone: lone(saved.text),
  savedSeq: saved.seq === undefined ? null : saved.seq,
  remLone: lone(rem.text),
  remSeq: rem.seq === undefined ? null : rem.seq,
  draftLen: draft.text.length, draftLone: lone(draft.text),
  reactSeqs: react.map(r => r.seq === undefined ? null : r.seq),
  visibleInfFloor: f.visiblePins([pinOk], Infinity).length,
  visibleOkFloor: f.visiblePins([pinOk], 5).length,
  expSeq: exp.entries[0].seq === undefined
    ? null : exp.entries[0].seq,
}));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertEqual((r["qLen"], r["qLone"], r["qTrunc"]),
                         (999, False, True))
        self.assertEqual((r["pinLen"], r["pinLone"]), (999, False))
        self.assertIsNone(r["pinSeq"])
        self.assertIsNone(r["pinHugeSeq"])
        self.assertEqual(r["pinOkSeq"], 9007199254740991)
        self.assertFalse(r["savedLone"])
        self.assertIsNone(r["savedSeq"])
        self.assertFalse(r["remLone"])
        self.assertIsNone(r["remSeq"])
        self.assertEqual((r["draftLen"], r["draftLone"]),
                         (19999, False))
        self.assertEqual(r["reactSeqs"], [None, 3])
        self.assertEqual(r["visibleInfFloor"], 1)
        self.assertEqual(r["visibleOkFloor"], 1)
        self.assertIsNone(r["expSeq"])
