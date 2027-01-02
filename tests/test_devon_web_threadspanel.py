"""Devon web threads panel: browse every reply thread.

Before: a thread opened only from a Thread button on its
own message; neither UI could browse every reply thread in
the window.

After: a Threads panel in both UIs over the retained
window — every thread with root, message count and latest
reply, newest activity first, open-thread, jump-to-message
and a search filter, with honest retained-window scope.
Partial threads (parent outside the window) say so and
never invent the parent's words; deleted entries are
wordless. Cleared/forged/queued/undelivered entries list
nothing. Identical pure logic both UIs; textContent-only.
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
HTML = (ROOT / "web/vercel/index.html").read_text()


@unittest.skipUnless(shutil.which("node"), "node required")
class ThreadsPanelLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/",
            source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const entries = [
  {id: "e-c", seq: 2, role: "you", text: "cleared root"},
  {id: "e-cr", seq: 3, role: "devon", text: "cleared reply",
   quote: {id: "e-c", role: "you", text: "cleared root"}},
  {id: "e-1", seq: 4, role: "you", ts: 1767225600,
   text: "ship it today"},
  {id: "e-2", seq: 5, role: "devon", text: "on it",
   quote: {id: "e-1", role: "you", text: "ship it today"}},
  {id: "e-3", seq: 6, role: "you", text: "",
   attachments: [{id: "m-1", kind: "image",
     name: "cat.png", caption: ""}],
   quote: {id: "e-2", role: "devon", text: "on it"}},
  {id: "e-solo", seq: 7, role: "devon", text: "alone"},
  {id: "e-p", seq: 8, role: "devon", text: "partial reply",
   quote: {id: "e-gone", unresolved: true}},
  {id: "e-d", seq: 9, role: "you", deleted: true,
   text: "gone root words"},
  {id: "e-dr", seq: 10, role: "devon", text: "after delete",
   quote: {id: "e-d", deleted: true}},
  {id: "e-x", role: "system", text: "forged words"},
  {id: "e-q", seq: 11, role: "you", queued: true,
   text: "queued words",
   quote: {id: "e-1", role: "you", text: "ship it today"}},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildThreadsPanel, threadsHeader," +
    " threadItemLabel};")();
  const all = fns.buildThreadsPanel(entries, 3, "",
    "America/Denver");
  const ship = fns.buildThreadsPanel(entries, 3, "SHIP",
    "America/Denver");
  const none = fns.buildThreadsPanel(entries, 3, "zzz",
    "America/Denver");
  const empty = fns.buildThreadsPanel([], 0, "", "");
  return {all: all, ship: ship, none: none, empty: empty,
    header: fns.threadsHeader(all),
    shipHeader: fns.threadsHeader(ship),
    noneHeader: fns.threadsHeader(none),
    emptyHeader: fns.threadsHeader(empty),
    labels: all.threads.map(fns.threadItemLabel)};
});
console.log(JSON.stringify(out));
"""
        names = ["reply-quote", "timestamps", "thread",
                 "threads-panel"]
        blocks = [
            "\n".join(self._extract(JS, n) for n in names),
            "\n".join(self._extract(web_mod._CONSOLE_PAGE, n)
                      for n in names),
        ]
        self.assertEqual(
            self._extract(JS, "threads-panel"),
            self._extract(web_mod._CONSOLE_PAGE,
                          "threads-panel"))
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        # Three threads, newest activity first: deleted-root,
        # partial, then the ship chain. Solo/cleared/forged/
        # queued list nothing.
        self.assertEqual(r["all"]["total"], 3)
        self.assertEqual(
            [t["rootId"] for t in r["all"]["threads"]],
            ["e-d", "e-p", "e-1"])
        by_root = {t["rootId"]: t
                   for t in r["all"]["threads"]}
        ship = by_root["e-1"]
        self.assertEqual(ship["count"], 3)
        self.assertEqual(ship["latestId"], "e-3")
        self.assertEqual(ship["latestPreview"],
                         "[image: cat.png]")
        self.assertIn("America/Denver", ship["rootWhen"])
        self.assertEqual(by_root["e-p"]["count"], 1)
        self.assertEqual(by_root["e-p"]["missing"],
                         "unresolved")
        self.assertTrue(by_root["e-d"]["rootDeleted"])
        blob = json.dumps(r)
        for bad in ("cleared root", "cleared reply",
                    "gone root words", "forged words",
                    "queued words", "alone"):
            self.assertNotIn(bad, blob)
        # Search composes, case-insensitive, over members.
        self.assertEqual(r["ship"]["matching"], 1)
        self.assertEqual(r["ship"]["threads"][0]["rootId"],
                         "e-1")
        self.assertEqual(r["none"]["threads"], [])
        self.assertEqual(r["none"]["total"], 3)
        # Honest scope words.
        self.assertIn("retained window only", r["header"])
        self.assertIn("Showing 1 matching",
                      r["shipHeader"])
        self.assertIn("No reply thread in this window",
                      r["noneHeader"])
        self.assertIn("Nothing here yet",
                      r["emptyHeader"])
        self.assertTrue(any("3 messages" in label
                            for label in r["labels"]))
        self.assertTrue(any("Latest:" in label
                            for label in r["labels"]))
        self.assertTrue(any("Earlier message is no longer"
                            in label
                            for label in r["labels"]))
        self.assertTrue(any("This message was deleted."
                            in label
                            for label in r["labels"]))

    def test_wiring_both_uis(self):
        self.assertIn('id="chat-threads-toggle"', HTML)
        self.assertIn('id="chat-threads-bar"', HTML)
        self.assertIn('id="chat-threads-search"', HTML)
        self.assertIn("buildThreadsPanel(chatTranscript", JS)
        self.assertIn("renderThreadsPanel();", JS)
        self.assertIn('"Open thread"', JS)
        self.assertIn("openThread(entry ||", JS)
        self.assertIn("label.textContent =", JS)
        page = web_mod._CONSOLE_PAGE
        self.assertIn('id="threadstoggle"', page)
        self.assertIn('id="threadsbar"', page)
        self.assertIn('id="threadssearch"', page)
        self.assertIn("buildThreadsPanel(transcript", page)
        self.assertIn("renderThreadsPanel();", page)
        self.assertIn('"Open thread"', page)
        self.assertIn("openThread(entry||", page)
        self.assertIn("label.textContent=threadItemLabel",
                      page)
        self.assertNotIn(
            'chat-threads-list").innerHTML', JS)
        self.assertNotIn('threadslist").innerHTML', page)


if __name__ == "__main__":
    unittest.main()
