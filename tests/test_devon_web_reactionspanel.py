"""Devon web reactions panel: grouped reacted messages.

Before: reactions lived only as a bar on each message bubble;
neither UI could browse every reacted message in the window.

After: a Reactions panel in both UIs over the retained
window — every reacted entry grouped by emoji with sender,
recorded time and preview, jump-to-message, toggle/replace
from the panel, and a search filter, with honest
retained-window scope. Reactions pointing outside the
window are counted, never worded. Cleared/forged/deleted
entries list nothing. Identical pure logic both UIs;
textContent-only.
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
class ReactionsPanelLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/",
            source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {id: "e-c", seq: 2, role: "you", text: "cleared words"},
  {id: "e-1", seq: 3, role: "you", ts: 1767225600,
   text: "ship it\ntoday please"},
  {id: "e-2", seq: 4, role: "devon", text: "",
   attachments: [{id: "m-1", kind: "image",
     name: "cat.png", caption: ""}]},
  {id: "e-3", seq: 5, role: "devon", deleted: true,
   text: "gone words"},
  {id: "e-4", seq: 6, role: "devon", text: "great work"},
  {id: "e-x", role: "system", text: "forged words"},
];
const reactions = [
  {id: "e-c", seq: 2, emoji: "🔥"},
  {id: "e-1", seq: 3, emoji: "🔥"},
  {id: "e-2", seq: 4, emoji: "❤️"},
  {id: "e-3", seq: 5, emoji: "👍"},
  {id: "e-4", seq: 6, emoji: "🔥"},
  {id: "e-x", emoji: "👍"},
  {id: "e-gone", seq: 9, emoji: "🎉"},
  {id: "e-bad", emoji: "<script>"},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildReactionsPanel, reactionsHeader," +
    " reactionItemLabel, nextReaction};")();
  const all = fns.buildReactionsPanel(entries, reactions,
    2, "", "America/Denver");
  const ship = fns.buildReactionsPanel(entries, reactions,
    2, "SHIP", "America/Denver");
  const none = fns.buildReactionsPanel(entries, reactions,
    2, "zzz", "America/Denver");
  const empty = fns.buildReactionsPanel([], [], 0, "", "");
  return {all: all, ship: ship, none: none, empty: empty,
    header: fns.reactionsHeader(all),
    shipHeader: fns.reactionsHeader(ship),
    noneHeader: fns.reactionsHeader(none),
    emptyHeader: fns.reactionsHeader(empty),
    labels: all.groups.flatMap((g) =>
      g.items.map(fns.reactionItemLabel)),
    toggleOff: fns.nextReaction("🔥", "🔥"),
    replace: fns.nextReaction("🔥", "❤️")};
});
console.log(JSON.stringify(out));
"""
        names = ["timestamps", "reactions", "reactions-panel"]
        blocks = [
            "\n".join(self._extract(JS, n) for n in names),
            "\n".join(self._extract(web_mod._CONSOLE_PAGE, n)
                      for n in names),
        ]
        self.assertEqual(
            self._extract(JS, "reactions-panel"),
            self._extract(web_mod._CONSOLE_PAGE,
                          "reactions-panel"))
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        # Grouped by emoji in bounded-set order.
        self.assertEqual(
            [(g["emoji"], g["count"])
             for g in r["all"]["groups"]],
            [("❤️", 1), ("🔥", 2)])
        self.assertEqual(r["all"]["total"], 3)
        # Deleted + forged + aged-out counted outside,
        # cleared-at-floor hidden entirely.
        self.assertEqual(r["all"]["outside"], 3)
        blob = json.dumps(r)
        for bad in ("cleared words", "gone words",
                    "forged words", "<script>"):
            self.assertNotIn(bad, blob)
        items = [i for g in r["all"]["groups"]
                 for i in g["items"]]
        by_id = {i["entryId"]: i for i in items}
        self.assertEqual(by_id["e-1"]["preview"],
                         "ship it today please")
        self.assertEqual(by_id["e-2"]["preview"],
                         "[image: cat.png]")
        self.assertIn("America/Denver", by_id["e-1"]["when"])
        self.assertEqual(by_id["e-2"]["when"],
                         "Time not recorded")
        # Search filter composes, case-insensitive.
        self.assertEqual(r["ship"]["matching"], 1)
        self.assertEqual(r["none"]["groups"], [])
        self.assertEqual(r["none"]["total"], 3)
        # Toggle/replace semantics from the panel.
        self.assertEqual(r["toggleOff"], "")
        self.assertEqual(r["replace"], "❤️")
        # Honest scope words.
        self.assertIn("retained window only", r["header"])
        self.assertIn("outside this window", r["header"])
        self.assertIn("Showing 1 matching", r["shipHeader"])
        self.assertIn("No reacted message in this window",
                      r["noneHeader"])
        self.assertIn("Nothing here yet", r["emptyHeader"])
        self.assertTrue(any("from You" in label
                            for label in r["labels"]))

    def test_wiring_both_uis(self):
        self.assertIn('id="chat-reactions-toggle"', HTML)
        self.assertIn('id="chat-reactions-bar"', HTML)
        self.assertIn('id="chat-reactions-search"', HTML)
        self.assertIn("buildReactionsPanel(chatTranscript", JS)
        self.assertIn("renderReactionsPanel();", JS)
        self.assertIn("nextReaction(it.emoji, em)", JS)
        self.assertIn("label.textContent =", JS)
        page = web_mod._CONSOLE_PAGE
        self.assertIn('id="reactionstoggle"', page)
        self.assertIn('id="reactionsbar"', page)
        self.assertIn('id="reactionssearch"', page)
        self.assertIn("buildReactionsPanel(transcript", page)
        self.assertIn("renderReactionsPanel();", page)
        self.assertIn("nextReaction(it.emoji,em)", page)
        self.assertIn("label.textContent=reactionItemLabel",
                      page)
        self.assertNotIn(
            'chat-reactions-list").innerHTML', JS)
        self.assertNotIn('reactionslist").innerHTML', page)


if __name__ == "__main__":
    unittest.main()
