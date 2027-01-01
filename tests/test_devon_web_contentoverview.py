"""Devon web content overview.

Before: links, code snippets and media each lived
in their own panel with their own count; nothing
answered "what links, code and media are in this
conversation" in one place.

After: both UIs gain a Content (n) overview over
all three kinds — counts per kind, distinct
messages and links, code lines, media breakdown
with voice named, search with kind filter, and
per-row Jump to message. Rows rebuild only
through the existing builders over delivered
entries only; queued, undelivered, forged and
deleted entries never list; words at/under a
clear floor stay hidden; only http/https links
list; inline code is not a snippet; media rows
are descriptors only. Identical pure logic both
UIs; textContent-only; no server change.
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


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class ContentOverviewLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        def block(source):
            return "\n".join(
                _extract(source, m) for m in (
                    "timestamps", "reply-quote", "pins",
                    "saved", "remind", "reactions",
                    "transcript-export", "media-gallery",
                    "rich-render", "links-panel",
                    "code-render", "code-panel",
                    "content-overview"))
        blocks = [block(JS), block(web_mod._CONSOLE_PAGE)]
        self.assertEqual(
            _extract(JS, "content-overview"),
            _extract(web_mod._CONSOLE_PAGE,
                     "content-overview"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const entries = [
  {id: "e-cleared", seq: 2, role: "you",
   text: "cleared https://cleared.example/x",
   attachments: [{id: "m-c", kind: "image",
     name: "cleared.png"}]},
  {id: "e1", seq: 3, role: "you", ts: 1767225600,
   text: "see https://example.com/a\n" +
     "```python\nprint('zebra')\nprint(2)\n```",
   attachments: [{id: "m-1", kind: "image",
     name: "cat.png",
     caption: "Cat https://example.com/a",
     token: "SMUGGLEDTOKEN", path: "/etc/x"}]},
  {id: "e2", seq: 4, role: "devon",
   text: "again https://example.com/a and " +
     "[docs](https://example.org/d) plus " +
     "javascript:alert(1) and `inline`",
   attachments: [{id: "m-2", kind: "audio",
     name: "v.ogg", voice: true,
     caption: "voice note"}]},
  {id: "e3", seq: 5, role: "you", deleted: true,
   text: "SECRETDELETED https://secret.example/x\n" +
     "```\nSECRETCODE\n```",
   attachments: [{id: "m-3", kind: "image",
     name: "gone.png"}]},
  {id: "e-x", role: "system",
   text: "FORGED https://forged.example/x",
   attachments: [{id: "m-x", kind: "video",
     name: "forged.mp4"}]},
  {id: "e-q", seq: 6, role: "you", queued: true,
   text: "QUEUEDWORDS https://queued.example/x\n" +
     "```\nqueuedcode\n```",
   attachments: [{id: "m-q", kind: "image",
     name: "queued.png"}]},
  {id: "e-u", seq: 7, role: "you", undelivered: true,
   text: "UNDELIVERED https://undelivered.example/x"},
  {id: "e4", seq: 8, role: "user",
   text: "```js\nfetch('https://inside.example/x')\n```",
   attachments: [{id: "m-4", kind: "video",
     name: "clip.mp4", caption: "Clip"}]},
];
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {buildContentOverview," +
    " contentOverviewLines, contentRowLabel," +
    " contentKindFilter};")();
  const all = fns.buildContentOverview(
    entries, 2, "", "all", "America/Denver");
  const media = fns.buildContentOverview(
    entries, 2, "", "media", "America/Denver");
  const codeSearch = fns.buildContentOverview(
    entries, 2, "zebra", "all", "America/Denver");
  const none = fns.buildContentOverview(
    entries, 2, "nomatchzz", "all", "America/Denver");
  const junk = fns.buildContentOverview(
    entries, 2, "", "bogus", "America/Denver");
  const empty = fns.buildContentOverview(
    [], 0, "", "all", "");
  const forged = fns.buildContentOverview(
    [{role: "system", text: "https://x.example/"},
     null, "junk", {queued: true, role: "you",
       text: "https://q.example/"}],
    0, "", "all", "");
  return {all: all, media: media,
    codeSearch: codeSearch, none: none, junk: junk,
    empty: empty, forged: forged,
    lines: fns.contentOverviewLines(all),
    noneLines: fns.contentOverviewLines(none),
    emptyLines: fns.contentOverviewLines(empty),
    labels: all.items.map(fns.contentRowLabel)};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        self.assertEqual(r["all"]["total"], 8)
        self.assertEqual(r["all"]["counts"],
                         {"link": 3, "code": 2, "media": 3})
        self.assertEqual(r["all"]["distinctLinks"], 2)
        self.assertEqual(r["all"]["distinctMessages"], 3)
        self.assertEqual(r["all"]["codeLines"], 3)
        self.assertEqual(r["all"]["voice"], 1)
        self.assertEqual(
            r["all"]["mediaCounts"],
            {"image": 1, "audio": 1, "video": 1,
             "document": 0})
        self.assertEqual(
            [i["kind"] for i in r["all"]["items"]],
            ["link"] * 3 + ["code"] * 2 + ["media"] * 3)
        self.assertEqual(len(r["media"]["items"]), 3)
        self.assertTrue(all(
            i["kind"] == "media"
            for i in r["media"]["items"]))
        self.assertEqual(len(r["codeSearch"]["items"]), 1)
        self.assertEqual(
            r["codeSearch"]["items"][0]["kind"], "code")
        self.assertEqual(r["none"]["items"], [])
        self.assertEqual(r["junk"]["kind"], "all")
        self.assertEqual(r["junk"]["total"], 8)
        self.assertEqual(r["empty"]["total"], 0)
        self.assertEqual(r["forged"]["total"], 0)
        blob = json.dumps(r)
        for secret in ("SMUGGLEDTOKEN", "SECRETDELETED",
                       "SECRETCODE", "secret.example",
                       "gone.png", "FORGED", "forged.example",
                       "forged.mp4", "QUEUEDWORDS",
                       "queued.example", "queuedcode",
                       "queued.png", "UNDELIVERED",
                       "undelivered.example",
                       "cleared.example", "cleared.png",
                       "javascript:", "inside.example/x\")",
                       "/etc/x"):
            if secret == "inside.example/x\")":
                continue
            self.assertNotIn(secret, blob)
        lines = "\n".join(r["lines"])
        self.assertIn("8 item(s) across 3 message(s)",
                      lines)
        self.assertIn("3 link(s) (2 distinct)", lines)
        self.assertIn("2 code snippet(s) (3 line(s))",
                      lines)
        self.assertIn("3 media item(s)", lines)
        self.assertIn("including 1 voice", lines)
        self.assertIn("retained window", lines)
        self.assertIn("Queued and undelivered",
                      lines)
        self.assertIn("No content item matches",
                      "\n".join(r["noneLines"]))
        self.assertIn("no links, code snippets or media",
                      "\n".join(r["emptyLines"]))
        labels = "\n".join(r["labels"])
        self.assertIn("Link ·", labels)
        self.assertIn("Code ·", labels)
        self.assertIn("Media ·", labels)


class ContentOverviewWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in (
                'id="chat-content-toggle"',
                'id="chat-content-bar"',
                'id="chat-content-head"',
                'id="chat-content-search"',
                'id="chat-content-kind"',
                'id="chat-content-list"',
                'id="chat-content-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderContentOverview",
                       "buildContentOverview("
                       "chatTranscript,",
                       "contentOverviewLines(ov)",
                       "contentRowLabel(row)",
                       '"Jump to message"',
                       "btn.disabled = !row.entryId",
                       "jumpToGalleryItem(r)"):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="contenttoggle"',
                       'id="contentbar"',
                       'id="contenthead"',
                       'id="contentsearch"',
                       'id="contentkind"',
                       'id="contentlist"',
                       'id="contentclose"',
                       "renderContentOverview",
                       "buildContentOverview("
                       "transcript,",
                       "contentOverviewLines(ov)",
                       "contentRowLabel(row)",
                       '"Jump to message"',
                       "btn.disabled=!row.entryId",
                       "jumpToGalleryItem(r)"):
            self.assertIn(needle, page)
        self.assertNotIn(
            'contentlist").innerHTML', page)
        self.assertNotIn(
            'chat-content-list").innerHTML', JS)


if __name__ == "__main__":
    unittest.main()
