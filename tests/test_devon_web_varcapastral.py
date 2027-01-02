"""Devon web variable/constant-cap astral split.

Before: consol84-86 guarded the fixed string
caps, but the undelivered-sync text cap is a
named constant (4000), read-aloud chunking
cuts at a variable bound, and the import
preview caps version/exported_at at 20/40 --
none stripped or avoided a split surrogate
pair. A failed send of 3999 letters plus an
emoji synced a lone high surrogate to other
devices; a long reply whose emoji straddled
the 240 chunk bound was spoken as a lone
high surrogate ending one chunk and a lone
low surrogate starting the next.

After: the undelivered and import caps drop
the split high surrogate like every other
cap, and read-aloud moves the whole emoji
into the next chunk. Whole emoji inside a
cap stands. Landed not live.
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
EMOJI = "\U0001F600"


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class VarCapAstralTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_undelivered_and_readaloud(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join(
                _extract(source, m) for m in (
                    "message-copy", "read-aloud",
                    "undelivered-panel")))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const emoji = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {meta: undeliveredMetadata," +
    " chunks: readAloudChunks};")();
  const entry = function (text) {
    return {role: "you", undelivered: true,
      client_id: "c-1", ts: 1700000000,
      text: text};
  };
  return {
    split: p.meta(entry(
      "a".repeat(3999) + emoji + "tail")),
    whole: p.meta(entry(
      "b".repeat(3998) + emoji)),
    chunks: p.chunks(
      "c".repeat(239) + emoji + "d".repeat(100))
  };
});
console.log(JSON.stringify(out));
""" % json.dumps(EMOJI)
        for ui in self._run(script, blocks):
            self.assertEqual(ui["split"]["text"],
                             "a" * 3999)
            self.assertTrue(ui["split"]["truncated"])
            self.assertEqual(ui["whole"]["text"],
                             "b" * 3998 + EMOJI)
            self.assertFalse(ui["whole"]["truncated"])
            self.assertEqual(
                ui["chunks"],
                ["c" * 239, EMOJI + "d" * 100])

    def test_import_version_and_exported_at(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join(
                _extract(source, m) for m in (
                    "reply-quote", "pins", "saved",
                    "remind", "reactions",
                    "transcript-export",
                    "import-preview")))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const emoji = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {parse: parseTranscriptImport};")();
  const bad = p.parse(JSON.stringify({
    kind: "devon-transcript-export",
    version: "v".repeat(19) + emoji + "tail",
    entries: []}));
  const good = p.parse(JSON.stringify({
    kind: "devon-transcript-export", version: 2,
    exported_at: "2027-01-01T" +
      "e".repeat(28) + emoji + "tail",
    entries: []}));
  return {error: bad.error,
    exportedAt: good.preview.exported_at};
});
console.log(JSON.stringify(out));
""" % json.dumps(EMOJI)
        for ui in self._run(script, blocks):
            self.assertEqual(
                ui["error"],
                "Unsupported export version " +
                "v" * 19 +
                " — this preview reads version 1 "
                "and 2 exports.")
            self.assertEqual(ui["exportedAt"],
                             "2027-01-01T" + "e" * 28)


if __name__ == "__main__":
    unittest.main()
