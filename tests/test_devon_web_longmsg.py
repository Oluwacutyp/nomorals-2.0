"""Devon web long-message collapse (audit78).

Before: long messages rendered in full in both UIs with
no collapse -- a 20k reply buried the transcript and
every neighbouring message with it.

After: pure identical longmsg block in both UIs. A
message over 1500 characters or 24 lines renders
collapsed behind a Show more toggle naming its size;
Show less re-collapses. The expanded choice survives
rebuilds by entry key, and search/deep-link jumps
expand the target so a highlighted match is never
clipped. Short messages and junk never collapse.
"""
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
PY = (ROOT / "nomorals/social/chat/web.py").read_text()
CSS = (ROOT / "web/vercel/styles.css").read_text()


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


class LongMsgTests(unittest.TestCase):
    def test_plan_pure(self):
        blocks = [
            _slice(JS, "/* longmsg:start",
                   "/* longmsg:end */"),
            _slice(PY, "/* longmsg:start",
                   "/* longmsg:end */"),
        ]
        self.assertEqual(blocks[0], blocks[1])
        script = blocks[0] + """
console.log(JSON.stringify({
  empty: longMsgPlan(""),
  short: longMsgPlan("hello"),
  atChars: longMsgPlan("x".repeat(1500)),
  overChars: longMsgPlan("x".repeat(20000)),
  atLines: longMsgPlan(Array(24).fill("a").join("\\n")),
  overLines: longMsgPlan(Array(25).fill("a").join("\\n")),
  junkNull: longMsgPlan(null),
  junkNum: longMsgPlan(42),
  keyId: longMsgKey({id: "abc-1_X"}),
  keySeq: longMsgKey({seq: 7}),
  keyClient: longMsgKey({client_id: "c1"}),
  keyJunk: longMsgKey({id: "bad id!"}),
  keyNull: longMsgKey(null),
  keyProto: longMsgKey({id: "__proto__"})
}));
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        for key in ("empty", "short", "atChars", "atLines",
                    "junkNull", "junkNum"):
            self.assertEqual(
                r[key]["collapsible"], False, key)
        self.assertTrue(r["overChars"]["collapsible"])
        self.assertIn("20,000", r["overChars"]["moreLabel"])
        self.assertEqual(
            r["overChars"]["lessLabel"], "Show less")
        self.assertTrue(r["overLines"]["collapsible"])
        self.assertEqual(r["keyId"], "id:abc-1_X")
        self.assertEqual(r["keySeq"], "seq:7")
        self.assertEqual(r["keyClient"], "client:c1")
        self.assertEqual(r["keyJunk"], "")
        self.assertEqual(r["keyNull"], "")
        self.assertEqual(r["keyProto"], "")

    def test_wiring_both_uis(self):
        for source, name in ((JS, "vercel"),
                             (PY, "console")):
            self.assertIn("longMsgToggle(", source, name)
            self.assertIn("expandLongMsg(", source, name)
            self.assertIn("longmsg-collapsed", source, name)
            self.assertIn("aria-expanded", source, name)
        self.assertIn(".longmsg-collapsed", CSS)
        self.assertIn(".longmsg-collapsed", PY)


if __name__ == "__main__":
    unittest.main()
