"""Devon web edited/deleted panel.

Before: edited and deleted entries lived only as
transcript bubbles with an (edited) mark or a tombstone —
no panel listing them, no jump, and nothing saying the
earlier wording is not kept.

After: both UIs gain an Edited & deleted (n) panel over
the retained window with search, edited/deleted filter
and Jump to message. Edited rows show current words
only; deleted rows are wordless whatever a forged entry
smuggles in; times are original send times. Identical
pure logic both UIs; textContent-only; no server change.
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


class EditedPanelLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "edited-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "edited-panel")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {role: "user", text: "ship the Cat plan",
   edited: true, ts: 1700000000,
   prior_text: "smuggled earlier words"},
  {role: "devon", text: "a reply", edited: true},
  {role: "user", text: "", deleted: true,
   id: "e-3", ts: 1700000060},
  {role: "devon", text: "SECRETDELETEDWORDS",
   deleted: true, id: "e-4"},
  {role: "user", text: "normal"},
  {role: "user", text: "failed", edited: true,
   undelivered: true},
  {role: "user", text: "queued", deleted: true,
   queued: true},
  {role: "stranger", text: "forged", edited: true},
  {role: "you", text: "caption words", edited: true,
   attachments: [{id: "m1", kind: "image",
     name: "dog.png", data_b64: "SECRETBYTES"}]}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildEditedPanel, editedPanelHeader," +
    " editedItemLabel, editedPanelKind};");
  const api = f();
  const all = api.buildEditedPanel(entries, "", "all");
  const edited = api.buildEditedPanel(
    entries, "", "edited");
  const deleted = api.buildEditedPanel(
    entries, "", "deleted");
  const cat = api.buildEditedPanel(entries, "CAT", "all");
  const gone = api.buildEditedPanel(
    entries, "deleted", "all");
  const none = api.buildEditedPanel(
    entries, "zebra", "all");
  const junk = api.buildEditedPanel(
    entries, "", "junk-filter");
  const empty = api.buildEditedPanel([], "", "all");
  return {all, edited, deleted, cat, gone, none, junk,
    empty,
    header: api.editedPanelHeader(all),
    noneHeader: api.editedPanelHeader(none),
    emptyHeader: api.editedPanelHeader(empty),
    labels: all.items.map(api.editedItemLabel),
    kinds: entries.map(api.editedPanelKind)};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        # Edited + deleted only: normal, undelivered,
        # queued and forged-role entries never list.
        self.assertEqual(r["all"]["total"], 5)
        self.assertEqual(r["all"]["edited"], 3)
        self.assertEqual(r["all"]["deleted"], 2)
        self.assertEqual(
            [i["index"] for i in r["all"]["items"]],
            [0, 1, 2, 3, 8])
        self.assertEqual(
            [i["kind"] for i in r["all"]["items"]],
            ["edited", "edited", "deleted", "deleted",
             "edited"])
        self.assertEqual(
            [i["index"] for i in r["edited"]["items"]],
            [0, 1, 8])
        self.assertEqual(
            [i["index"] for i in r["deleted"]["items"]],
            [2, 3])
        # Junk filter falls back to all.
        self.assertEqual(r["junk"]["filter"], "all")
        self.assertEqual(len(r["junk"]["items"]), 5)
        # Deleted rows wordless; smuggled prior words and
        # payload bytes never enter a row.
        blob = json.dumps(r["all"])
        self.assertNotIn("SECRETDELETEDWORDS", blob)
        self.assertNotIn("smuggled earlier", blob)
        self.assertNotIn("SECRETBYTES", blob)
        self.assertNotIn("data_b64", blob)
        self.assertEqual(r["all"]["items"][3]["preview"],
                         "This message was deleted.")
        # Search covers current words, kind and names.
        self.assertEqual(
            [i["index"] for i in r["cat"]["items"]], [0])
        self.assertEqual(
            [i["index"] for i in r["gone"]["items"]],
            [2, 3])
        self.assertEqual(r["none"]["items"], [])
        self.assertIn("matches that search or filter",
                      r["noneHeader"])
        # Honest scope words.
        self.assertIn("retained window", r["header"])
        self.assertIn("earlier wording is not kept",
                      r["header"])
        self.assertIn("edit and deletion times",
                      r["header"])
        self.assertIn("none in this window",
                      r["emptyHeader"])
        self.assertIn("Edited · you: ship the Cat plan",
                      r["labels"][0])
        self.assertIn("current words", r["labels"][0])
        self.assertIn("Deleted · Devon", r["labels"][3])
        self.assertIn("words not kept", r["labels"][3])
        self.assertIn("send time not recorded",
                      r["labels"][1])
        self.assertEqual(r["kinds"][5], "")
        self.assertEqual(r["kinds"][6], "")


class EditedPanelWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in ('id="chat-edited-toggle"',
                       'id="chat-edited-bar"',
                       'id="chat-edited-search"',
                       'id="chat-edited-filter"',
                       'id="chat-edited-list"',
                       'id="chat-edited-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderEditedPanel",
                       "buildEditedPanel(chatTranscript,",
                       "editedPanelHeader(panel)",
                       "editedItemLabel(row)",
                       "jumpToEditedItem(r)",
                       '"Jump to message"',
                       "editedPanelKind(entry) !== row.kind"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="editedtoggle"',
                       'id="editedbar"',
                       'id="editedsearch"',
                       'id="editedfilter"',
                       'id="editedlist"',
                       'id="editedclose"',
                       "renderEditedPanel",
                       "buildEditedPanel(transcript,",
                       "editedPanelHeader(panel)",
                       "editedItemLabel(row)",
                       "jumpToEditedItem(r)",
                       '"Jump to message"',
                       "editedPanelKind(entry)!==row.kind"):
            self.assertIn(needle, page)
        self.assertNotIn('editedlist").innerHTML', page)
        self.assertNotIn(
            '$("chat-edited-list").innerHTML', JS)


if __name__ == "__main__":
    unittest.main()
