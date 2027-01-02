"""Devon web read aloud.

Before: Devon's replies in both UIs could only be read on
screen — no speechSynthesis anywhere, so a long reply meant
staring at the transcript.

After: a Listen/Stop button on Devon's text entries in both
UIs speaks the entry's raw words via the browser
speechSynthesis, markdown stripped for the ear, fenced code
announced and skipped, long replies chunked at sentence
bounds as one chain. One entry at a time: a new Listen,
Stop, navigation, or the entry leaving the transcript
cancels. Deleted and attachment-only entries say so in
words; unsupported browsers label the button honestly.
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
CSS = (ROOT / "web/vercel/styles.css").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


@unittest.skipUnless(shutil.which("node"), "node required")
class ReadAloudLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?/\* " + name +
            r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(
            self._extract(JS, "read-aloud"),
            self._extract(CONSOLE, "read-aloud"),
            "pure read-aloud block must be identical")
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append(self._extract(source, "message-copy") +
                          "\n" +
                          self._extract(source, "read-aloud"))
        long_text = " ".join(
            "Sentence number %d is here." % i
            for i in range(40))
        script = """
const payload = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const blocks = payload.blocks;
const longText = payload.longText;
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {readAloudSpeechText, readAloudChunks," +
    " readAloudPlan, readAloudSupported," +
    " readAloudButtonLabel};")();
  const md = "# Title\\n\\nHello **bold** and `code` " +
    "and [a link](https://example.com/x) and " +
    "https://example.com/y.\\n\\n- one\\n- two\\n\\n" +
    "```python\\nsecret_code()\\n```\\n\\n" +
    "![a cat](cat.png) done...";
  const plan = f.readAloudPlan({role: "devon", text: md});
  const longPlan = f.readAloudPlan(
    {role: "devon", text: longText});
  return {
    speech: f.readAloudSpeechText(md),
    planOk: plan.ok,
    planText: plan.text,
    chunks: f.readAloudChunks(
      "One. Two? Three! " + "word ".repeat(80) + "end."),
    longChunks: longPlan.chunks.length,
    longMax: Math.max.apply(null,
      longPlan.chunks.map((c) => c.length)),
    longJoined: longPlan.chunks.join(" ") === longText,
    user: f.readAloudPlan({role: "you", text: "hi"}),
    deleted: f.readAloudPlan(
      {role: "devon", text: "gone", deleted: true}),
    attachmentOnly: f.readAloudPlan({role: "devon",
      text: "[image: cat.png]",
      attachments: [{kind: "image", name: "cat.png",
        caption: ""}]}),
    caption: f.readAloudPlan({role: "devon", text: "",
      attachments: [{kind: "image", name: "cat.png",
        caption: "A **cat**"}]}),
    codeOnly: f.readAloudPlan({role: "devon",
      text: "```\\nonly_code()\\n```"}),
    empty: f.readAloudChunks(""),
    supported: [
      f.readAloudSupported(null),
      f.readAloudSupported({}),
      f.readAloudSupported({speechSynthesis: {
        speak: function () {}, cancel: function () {}},
        SpeechSynthesisUtterance: function () {}}),
      f.readAloudSupported({speechSynthesis: {
        speak: function () {}},
        SpeechSynthesisUtterance: function () {}}),
    ],
    labels: [f.readAloudButtonLabel(false, true),
      f.readAloudButtonLabel(true, true),
      f.readAloudButtonLabel(false, false),
      f.readAloudButtonLabel(true, false)],
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(
                {"blocks": blocks,
                 "longText": long_text}),
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        first, second = json.loads(proc.stdout)
        self.assertEqual(first, second)
        self.assertTrue(first["planOk"])
        speech = first["speech"]
        self.assertIn("Title", speech)
        self.assertIn("Hello bold and code and a link and link.",
                      speech)
        self.assertIn("Code block skipped.", speech)
        self.assertNotIn("secret_code", speech)
        self.assertNotIn("example.com", speech)
        self.assertNotIn("**", speech)
        self.assertNotIn("#", speech)
        self.assertIn("Image: a cat.", speech)
        self.assertTrue(speech.endswith("done."))
        self.assertTrue(all(len(c) <= 240
                            for c in first["chunks"]))
        self.assertGreater(first["longChunks"], 1)
        self.assertLessEqual(first["longMax"], 240)
        self.assertTrue(first["longJoined"])
        self.assertFalse(first["user"]["ok"])
        self.assertIn("only for Devon's messages",
                      first["user"]["note"])
        self.assertFalse(first["deleted"]["ok"])
        self.assertIn("deleted", first["deleted"]["note"])
        self.assertFalse(first["attachmentOnly"]["ok"])
        self.assertIn("attachment-only",
                      first["attachmentOnly"]["note"])
        self.assertNotIn("cat.png",
                         first["attachmentOnly"]["note"])
        self.assertTrue(first["caption"]["ok"])
        self.assertEqual(first["caption"]["text"], "A cat")
        self.assertTrue(first["codeOnly"]["ok"])
        self.assertEqual(first["codeOnly"]["text"],
                         "Code block skipped.")
        self.assertEqual(first["empty"], [])
        self.assertEqual(first["supported"],
                         [False, False, True, False])
        self.assertEqual(first["labels"],
                         ["Listen", "Stop",
                          "Listen unavailable",
                          "Listen unavailable"])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("function listenButton(", source)
            self.assertIn("function stopReadAloud()", source)
            self.assertIn("speechSynthesis.cancel()", source)
            self.assertIn("SpeechSynthesisUtterance", source)
            self.assertIn('"pagehide"', source)
            self.assertIn("Nothing to listen to", source)
            self.assertIn(
                "Read aloud is not supported", source)
            self.assertIn("readAloudState.adopted", source)
            # One at a time: starting cancels the previous.
            self.assertIn("stopReadAloud();", source)
        # Web: chat + media call sites, navigation stops.
        self.assertIn("var listenBtn = listenButton(actionEntry);",
                      JS)
        self.assertIn("listenButton(opts.entry)", JS)
        self.assertIn("listenButton(copyOnly)", JS)
        self.assertIn(
            'if (typeof stopReadAloud === "function") '
            "stopReadAloud();", JS)
        # Console: text + media call sites.
        self.assertIn("var lb=listenButton(e);", CONSOLE)
        self.assertIn("var lb2=listenButton(entry);", CONSOLE)

    def test_button_styling_both_uis(self):
        self.assertIn(".chat-listen-btn", CSS)
        self.assertIn("button.listenbtn", CONSOLE)


if __name__ == "__main__":
    unittest.main()
