"""Devon web links panel: retained-window links list.

Before: links lived only inside their message bubble; neither
UI could browse every link shared in the window.

After: a Links panel in both UIs over the retained window —
every http/https link (markdown or bare, message text and
attachment captions) with sender and recorded time,
jump-to-message, and a search filter, with honest
retained-window scope. Only hrefs passing safeRichHref list;
javascript:/data:/credential/protocol-relative forms and
code-span links never list. Cleared/forged/deleted entries
list nothing. Identical pure logic both UIs; textContent-only.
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
class LinksPanelLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/",
            source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = r"""
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const entries = [
  {id: "e-c", seq: 2, role: "you",
   text: "cleared https://cleared.example/x"},
  {id: "e-1", seq: 3, role: "you", ts: 1767225600,
   text: "see [Docs](https://example.com/docs) and " +
     "https://example.com/docs again, plus " +
     "(https://bare.example/a)."},
  {id: "e-2", seq: 4, role: "devon",
   text: "bad javascript:alert(1) data:text/html,x " +
     "//proto.example/x https://user:pass@cred.example/ " +
     "`https://code.example/` ok https://good.example/y",
   attachments: [{id: "m-1", kind: "image",
     caption: "cap https://cap.example/z"}]},
  {id: "e-3", seq: 5, role: "devon", deleted: true,
   text: "gone https://gone.example/"},
  {id: "e-x", role: "system",
   text: "forged https://forged.example/"},
  {id: "bad id!", seq: 6, role: "user",
   text: "noid https://noid.example/"},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildLinksPanel, linksHeader," +
    " linkItemLabel, extractEntryLinks};")();
  const all = fns.buildLinksPanel(entries, 2, "",
    "America/Denver");
  const docs = fns.buildLinksPanel(entries, 2, "DOCS",
    "America/Denver");
  const none = fns.buildLinksPanel(entries, 2, "zzz",
    "America/Denver");
  const empty = fns.buildLinksPanel([], 0, "", "");
  return {all: all, docs: docs, none: none, empty: empty,
    header: fns.linksHeader(all),
    docsHeader: fns.linksHeader(docs),
    noneHeader: fns.linksHeader(none),
    emptyHeader: fns.linksHeader(empty),
    labels: all.items.map(fns.linkItemLabel)};
});
console.log(JSON.stringify(out));
"""
        names = ["timestamps", "rich-render", "links-panel"]
        blocks = [
            "\n".join(self._extract(JS, n) for n in names),
            "\n".join(self._extract(web_mod._CONSOLE_PAGE, n)
                      for n in names),
        ]
        self.assertEqual(
            self._extract(JS, "links-panel"),
            self._extract(web_mod._CONSOLE_PAGE,
                          "links-panel"))
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        hrefs = [i["href"] for i in r["all"]["items"]]
        # Markdown + bare + caption list; dup in one entry once.
        self.assertEqual(hrefs, [
            "https://example.com/docs",
            "https://bare.example/a",
            "https://good.example/y",
            "https://cap.example/z",
            "https://noid.example/",
        ])
        self.assertEqual(r["all"]["total"], 5)
        blob = json.dumps(r)
        for bad in ("cleared.example", "gone.example",
                    "forged.example", "cred.example",
                    "code.example", "proto.example",
                    "javascript:", "data:text"):
            self.assertNotIn(bad, blob)
        by_href = {i["href"]: i for i in r["all"]["items"]}
        self.assertEqual(
            by_href["https://example.com/docs"]["label"],
            "Docs")
        self.assertEqual(
            by_href["https://example.com/docs"]["entryId"],
            "e-1")
        self.assertEqual(
            by_href["https://noid.example/"]["entryId"], "")
        self.assertEqual(
            by_href["https://noid.example/"]["role"], "you")
        # Sender + recorded time (Denver) / honest no-time.
        self.assertIn("America/Denver",
                      by_href["https://example.com/docs"]
                      ["when"])
        self.assertEqual(
            by_href["https://good.example/y"]["when"],
            "Time not recorded")
        # Search filter composes, case-insensitive.
        self.assertEqual(
            [i["href"] for i in r["docs"]["items"]],
            ["https://example.com/docs"])
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["none"]["total"], 5)
        # Honest scope words.
        self.assertIn("retained window only", r["header"])
        self.assertIn("only http/https links list",
                      r["header"])
        self.assertIn("Showing 1 matching", r["docsHeader"])
        self.assertIn("No link in this window matches",
                      r["noneHeader"])
        self.assertIn("Nothing here yet", r["emptyHeader"])
        self.assertIn("Docs · from You", r["labels"][0])
        self.assertIn("(https://example.com/docs)",
                      r["labels"][0])

    def test_wiring_both_uis(self):
        self.assertIn('id="chat-links-toggle"', HTML)
        self.assertIn('id="chat-links-bar"', HTML)
        self.assertIn('id="chat-links-search"', HTML)
        self.assertIn("buildLinksPanel(chatTranscript", JS)
        self.assertIn("renderLinks();", JS)
        self.assertIn('a.rel = "noopener noreferrer"', JS)
        self.assertIn("jumpToGalleryItem(it)", JS)
        page = web_mod._CONSOLE_PAGE
        self.assertIn('id="linkstoggle"', page)
        self.assertIn('id="linksbar"', page)
        self.assertIn('id="linkssearch"', page)
        self.assertIn("buildLinksPanel(transcript", page)
        self.assertIn("renderLinks();", page)
        self.assertIn('a.rel="noopener noreferrer"', page)
        self.assertNotIn('chat-links-list").innerHTML', JS)
        self.assertNotIn('linkslist").innerHTML', page)


if __name__ == "__main__":
    unittest.main()
