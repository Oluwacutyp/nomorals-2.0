"""Devon web dictation.

Before: neither UI had any SpeechRecognition handling, so
speaking a message meant recording a voice note or typing.

After: a Dictate/Stop button in both composers turns mic
speech into composer text via the browser SpeechRecognition
where available. Interim words show live at the caret anchor
and final words replace them in place (never duplicated),
dictation never auto-sends, the draft autosave picks the
words up, and Send / navigation / pagehide stop it.
Unsupported browsers and denied permission say so in words.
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
class DictationLogicTests(unittest.TestCase):
    def _extract(self, source, name):
        match = re.search(
            r"/\* " + name + r":start.*?/\* " + name +
            r":end \*/", source, re.S)
        self.assertIsNotNone(match, name)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        self.assertEqual(
            self._extract(JS, "dictation"),
            self._extract(CONSOLE, "dictation"),
            "pure dictation block must be identical")
        blocks = [self._extract(JS, "dictation"),
                  self._extract(CONSOLE, "dictation")]
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {dictationCtor, dictationSupported," +
    " dictationLabel, dictationResultText," +
    " dictationCompose, dictationErrorNote};")();
  function res(words, isFinal) {
    const r = [{transcript: words}];
    r.isFinal = isFinal;
    return r;
  }
  const mixed = f.dictationResultText([
    res("hello there", true), res("general ken", false),
    res("", false), null]);
  const interim = f.dictationCompose(
    "Say:  please", 5, 5, "", "hello wor");
  const final = f.dictationCompose(
    "Say:  please", 5, 5, "hello world.", "");
  const replaceSel = f.dictationCompose(
    "keep OLD keep", 5, 8, "new words", "");
  const punct = f.dictationCompose("hello", 5, 5, ", friend", "");
  const empty = f.dictationCompose("hello", 5, 5, "", "  ");
  const clamped = f.dictationCompose("hi", 99, -3, "there", "");
  const long = f.dictationCompose("", 0, 0,
    "word ".repeat(6000), "");
  return {
    supported: [
      f.dictationSupported(null),
      f.dictationSupported({}),
      f.dictationSupported({SpeechRecognition: function () {}}),
      f.dictationSupported(
        {webkitSpeechRecognition: function () {}}),
      f.dictationSupported({SpeechRecognition: "nope"}),
    ],
    ctorPrefersStandard: typeof f.dictationCtor({
      SpeechRecognition: function A() {},
      webkitSpeechRecognition: function B() {}}) === "function",
    labels: [f.dictationLabel(false, true),
      f.dictationLabel(true, true),
      f.dictationLabel(false, false),
      f.dictationLabel(true, false)],
    mixed: mixed,
    noResults: f.dictationResultText(null),
    interim: interim, final: final,
    replaceSel: replaceSel, punct: punct,
    empty: empty, clamped: clamped,
    longLen: long.spoken.length,
    errors: ["not-allowed", "service-not-allowed",
      "audio-capture", "no-speech", "network",
      "language-not-supported", "aborted", "weird", ""]
      .map((e) => f.dictationErrorNote(e)),
  };
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        first, second = json.loads(proc.stdout)
        self.assertEqual(first, second)
        self.assertEqual(first["supported"],
                         [False, False, True, True, False])
        self.assertTrue(first["ctorPrefersStandard"])
        self.assertEqual(first["labels"],
                         ["Dictate", "Stop dictating",
                          "Dictate unavailable",
                          "Dictate unavailable"])
        self.assertEqual(first["mixed"],
                         {"finalText": "hello there",
                          "interimText": "general ken"})
        self.assertEqual(first["noResults"],
                         {"finalText": "", "interimText": ""})
        # Interim shows live at the caret anchor...
        self.assertEqual(first["interim"]["text"],
                         "Say: hello wor please")
        # ...and the final result replaces it in place from
        # the same anchor: no duplication.
        self.assertEqual(first["final"]["text"],
                         "Say: hello world. please")
        self.assertEqual(first["final"]["caret"],
                         len("Say: hello world."))
        self.assertEqual(first["replaceSel"]["text"],
                         "keep new words keep")
        self.assertEqual(first["punct"]["text"], "hello, friend")
        self.assertEqual(first["empty"]["text"], "hello")
        self.assertEqual(first["empty"]["spoken"], "")
        self.assertEqual(first["clamped"]["text"], "hi there")
        self.assertLessEqual(first["longLen"], 20000)
        errors = first["errors"]
        self.assertIn("denied", errors[0])
        self.assertIn("denied", errors[1])
        self.assertIn("No microphone", errors[2])
        self.assertIn("no speech", errors[3])
        self.assertIn("network", errors[4])
        self.assertIn("language", errors[5])
        self.assertEqual(errors[6], "")
        self.assertIn("failed", errors[7])
        self.assertIn("failed", errors[8])

    def test_wiring_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertIn("function startDictation()", source)
            self.assertIn("function stopDictation(", source)
            self.assertIn("function toggleDictation()", source)
            self.assertIn("rec.interimResults = true" if
                          source is JS else
                          "rec.interimResults=true", source)
            self.assertIn("dictationCompose(dictationState.base",
                          source)
            self.assertIn("dictationErrorNote(ev", source)
            self.assertIn('"pagehide"', source)
            self.assertIn("Dictation is not supported", source)
            self.assertIn("nothing sends", source)
            # Draft autosave picks dictated words up.
            self.assertIn("saveDraft();", source)
            # Never auto-sends: dictation code submits nothing.
            start = source.index("function startDictation()")
            end = source.index("syncDictateButton();", start)
            self.assertNotIn("requestSubmit",
                             source[start:end])
            self.assertNotIn("sendChat", source[start:end])
        # Web: button + status, route + submit + record stops.
        self.assertIn('id="chat-dictate"', HTML)
        self.assertIn('id="chat-dictate-state"', HTML)
        self.assertIn(
            'if (typeof stopDictation === "function") '
            "stopDictation();", JS)
        self.assertGreaterEqual(
            JS.count('typeof stopDictation === "function"'), 3)
        # Console: button + status, submit + record stops.
        self.assertIn('id="dictate"', CONSOLE)
        self.assertIn('id="dictstate"', CONSOLE)
        self.assertIn("stopDictation();\nvar box=", CONSOLE)
        # Record start stops dictation, but only clears the
        # old recording once the microphone is granted
        # (audit38: a denied mic must not lose it).
        self.assertIn(
            "stopDictation();\n"
            "navigator.mediaDevices.getUserMedia", CONSOLE)

    def test_mic_conflicts_said_in_words(self):
        for source in (JS, CONSOLE):
            self.assertIn("the microphone is busy", source)
            self.assertIn("Stop the voice recording first",
                          source)


if __name__ == "__main__":
    unittest.main()
