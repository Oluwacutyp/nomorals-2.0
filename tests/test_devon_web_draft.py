"""Devon web draft autosave: composer survives a reload.

Before: typed composer text (and a pending reply quote) lived
only in the page in both web UIs -- a reload, crash or stray
navigation lost the half-written message silently.

After: text + pending quote autosave per browser on every
change and restore on reload with a status line saying the
draft has not been sent. Attachments/recordings are counted
only, never stored, and both the saved note and the restore
notice say they must be attached again. The draft clears when
a send is captured (delivered or queued), never sends itself,
and storage refusal is said in words.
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
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class DraftLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?"
            r"/\* " + name + r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        # cleanDraft depends on cleanQuote, so extract both
        # blocks; each must be byte-identical across UIs.
        pairs = []
        for source in (JS, CONSOLE):
            pairs.append(self._extract(source, "reply-quote") +
                         "\n" + self._extract(source, "draft"))
        self.assertEqual(
            self._extract(JS, "draft"),
            self._extract(CONSOLE, "draft"),
            "pure draft block must be identical")
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {cleanDraft, buildDraft, parseDraft," +
    " draftNotice, draftSavedNote};")();
  const quote = {id: "e1", role: "devon", text: "quoted words"};
  return {
    plain: f.buildDraft("half-written  ", null, 0, 123),
    withQuote: f.buildDraft("reply text", quote, 2, 124),
    quoteOnly: f.buildDraft("", quote, 0, 125),
    attachOnly: f.buildDraft("", null, 3, 126),
    empty: f.buildDraft("", null, 0, 127),
    blank: f.buildDraft(null, null, null, null),
    badQuote: f.buildDraft("x",
      {id: "bad id!", role: "devon", text: "y"}, 0, 128),
    attachCap: f.buildDraft("x", null, 99, 129),
    attachNeg: f.buildDraft("x", null, -4, 130),
    smuggled: f.cleanDraft({text: "keep", attach: 1,
      attachments: [{data_b64: "AAAA"}],
      token: "secret", path: "/etc/passwd"}),
    long: (function () {
      const d = f.buildDraft("a".repeat(20005), null, 0, 131);
      return {len: d.text.length, truncated: d.truncated};
    })(),
    parsed: f.parseDraft(JSON.stringify(
      {text: "back", quote: quote, attach: 1, ts: 132})),
    parseGarbage: f.parseDraft("{not json"),
    parseEmpty: f.parseDraft(""),
    parseNull: f.parseDraft(null),
    noticePlain: f.draftNotice(
      f.buildDraft("hi", null, 0, 133)),
    noticeFull: f.draftNotice(
      f.buildDraft("hi", quote, 2, 134)),
    noticeNone: f.draftNotice(null),
    savedPlain: f.draftSavedNote(
      f.buildDraft("hi", null, 0, 135)),
    savedAttach: f.draftSavedNote(
      f.buildDraft("hi", null, 1, 136)),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(pairs)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        # Text preserved exactly, whitespace included.
        self.assertEqual(r["plain"]["text"], "half-written  ")
        self.assertEqual(r["withQuote"]["quote"]["id"], "e1")
        self.assertEqual(r["withQuote"]["attach"], 2)
        self.assertIsNotNone(r["quoteOnly"])
        self.assertIsNotNone(r["attachOnly"])
        self.assertIsNone(r["empty"])
        self.assertIsNone(r["blank"])
        # A forged quote id drops the quote, keeps the text.
        self.assertNotIn("quote", r["badQuote"])
        self.assertEqual(r["attachCap"]["attach"], 10)
        self.assertEqual(r["attachNeg"]["attach"], 0)
        # Smuggled bytes/credentials/paths never survive.
        self.assertEqual(sorted(r["smuggled"].keys()),
                         ["attach", "text"])
        self.assertEqual(r["long"],
                         {"len": 20000, "truncated": True})
        self.assertEqual(r["parsed"]["text"], "back")
        self.assertEqual(r["parsed"]["quote"]["id"], "e1")
        self.assertIsNone(r["parseGarbage"])
        self.assertIsNone(r["parseEmpty"])
        self.assertIsNone(r["parseNull"])
        self.assertIn("not been sent", r["noticePlain"])
        self.assertIn("reply quote came back",
                      r["noticeFull"])
        self.assertIn("attach them again", r["noticeFull"])
        self.assertEqual(r["noticeNone"], "")
        self.assertEqual(r["savedPlain"],
                         "Draft saved in this browser.")
        self.assertIn("Attachments are not saved",
                      r["savedAttach"])

    def test_wiring_both_uis(self):
        # Vercel UI: autosave on typing/quote/picks/recording,
        # restore at boot, clear on captured send/queue,
        # honest storage refusal, status element present.
        for needle in (
                'var CHAT_DRAFT_KEY = "devon.web.draft.v1";',
                # Slash autocomplete shares the input listener:
                # autosave still runs on every keystroke.
                '$("chat-input").addEventListener("input", '
                'function () {\n    growComposer();\n'
                '    refreshCharCount();\n'
                '    refreshTextDir();\n'
                '    saveDraft();\n    slashUpdate();',
                "restoreDraft();",
                "clearDraft();",
                "localStorage.setItem(CHAT_DRAFT_KEY,",
                "localStorage.removeItem(CHAT_DRAFT_KEY);",
                "draftNotice(draft)",
                "storage refused",
                "pendingReply = draft.quote;"):
            self.assertIn(needle, JS)
        self.assertIn('id="chat-draft-status"', HTML)
        # Console UI: same contract, console key/ids.
        for needle in (
                'var DKEY="devon.console.draft.v1";',
                'document.getElementById("text")'
                '.addEventListener("input",function(){\n'
                'growComposer();refreshCharCount();refreshTextDir();\n'
                'saveDraft();slashUpdate();});',
                "restoreDraft();",
                "clearDraft();",
                "localStorage.setItem(DKEY,",
                "localStorage.removeItem(DKEY);",
                "draftNotice(draft)",
                "storage refused",
                "pendingReply=draft.quote;",
                'id="draftstatus"'):
            self.assertIn(needle, CONSOLE)
        # A draft never sends itself: restore touches no
        # network call in either UI.
        for source, marker in ((JS, "function restoreDraft()"),
                               (CONSOLE,
                                "function restoreDraft(){")):
            body = source.split(marker, 1)[1][:900]
            self.assertNotIn("/console/message", body)
            self.assertNotIn("sendChat", body)
            self.assertNotIn("requestSubmit", body)

    def test_console_script_parses(self):
        match = re.search(r"<script>(.*)</script>", CONSOLE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0,'utf8'))"],
            input=match.group(1), capture_output=True, text=True,
            timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
