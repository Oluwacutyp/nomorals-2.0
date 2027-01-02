"""Devon web read-aloud sentence bounds.

Before: readAloudChunks split sentences with
/[^.!?]+[.!?]+.../ so every period was a
sentence end. A decimal, a version number, a
bare domain, an abbreviation or an initial
became its own "sentence" -- "Dr." / "Smith
paid 3." / "50 dollars" -- and whenever a
chunk bound fell between the fragments the
voice stopped mid-number or mid-name and
resumed with the orphan half.

After: a period only ends a sentence when it
is not between word characters (decimal,
version, domain, e.g.) and does not close a
known abbreviation or a single-letter
initial; ! and ? still end sentences, and
closing quotes/brackets ride with their
sentence. Chunk text still rejoins to the
original. Landed not live.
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

DECIMAL = ("Dr. Smith paid 3.50 dollars for "
           "the version 1.2.3 build today.")
DOMAIN = ("Open example.com now and read "
          "the notes, e.g. the first page.")
INITIAL = ("J. R. R. Tolkien wrote books. "
           "Many people still read them today.")
PLAIN = "One here. Two there? Three now! Four."


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class ReadAloudSentenceTests(unittest.TestCase):
    def _chunks(self, vals, max_len):
        blocks = [
            _extract(source, "message-copy") + "\n"
            + _extract(source, "read-aloud")
            for source in (JS, CONSOLE)]
        script = """
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const vals = %s;
const out = blocks.map(function (block) {
  const f = new Function(block +
    ";return {chunks: readAloudChunks};")();
  return vals.map(function (v) {
    return f.chunks(v, %d);
  });
});
console.log(JSON.stringify(out));
""" % (json.dumps(vals), max_len)
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_decimal_version_abbrev(self):
        for ui in self._chunks([DECIMAL], 48):
            chunks = ui[0]
            self.assertEqual(" ".join(chunks),
                             DECIMAL)
            for chunk in chunks:
                self.assertFalse(
                    chunk.endswith("Dr."), chunks)
                self.assertFalse(
                    re.search(r"\d\.$", chunk),
                    chunks)
                self.assertFalse(
                    re.match(r"^\d", chunk)
                    and chunks.index(chunk) > 0
                    and re.search(
                        r"\d\.$",
                        chunks[chunks.index(chunk)
                               - 1]),
                    chunks)
            self.assertTrue(any(
                "3.50" in c for c in chunks),
                chunks)
            self.assertTrue(any(
                "1.2.3" in c for c in chunks),
                chunks)
            self.assertTrue(any(
                "Dr. Smith" in c for c in chunks),
                chunks)

    def test_domain_eg_initial_plain(self):
        vals = [DOMAIN, INITIAL, PLAIN]
        for ui in self._chunks(vals, 48):
            for chunks, text in zip(ui, vals):
                self.assertEqual(
                    " ".join(chunks), text)
                for chunk in chunks:
                    self.assertFalse(
                        re.search(
                            r"(^| )[A-Z]\.$", chunk),
                        chunks)
            self.assertTrue(any(
                "example.com" in c
                for c in ui[0]), ui[0])
            self.assertTrue(any(
                "J. R. R. Tolkien" in c
                for c in ui[1]), ui[1])

    def test_blocks_identical(self):
        self.assertEqual(
            _extract(JS, "read-aloud"),
            _extract(CONSOLE, "read-aloud"))


if __name__ == "__main__":
    unittest.main()
