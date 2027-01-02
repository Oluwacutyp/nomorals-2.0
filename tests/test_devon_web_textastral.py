"""Devon web long-text astral cap.

Before: the 20000-unit text caps in copy,
share, share-in, read-aloud, dictation,
outbox label, links/code extraction kept a
split surrogate pair's high half when an
emoji straddled the cap, while the payload/
caption/text cleaners already stripped it.
Copied/shared/dictated words carried a lone
surrogate no encoder accepts cleanly.

After: every 20000 cap drops the split high
surrogate; a whole emoji inside stands.
Landed not live.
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
SPLIT = "a" * 19999 + EMOJI + "tail"
WHOLE = "b" * 19998 + EMOJI


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class TextAstralTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_copy_share_dictation_caps(self):
        blocks = []
        for source in (JS, CONSOLE):
            blocks.append("\n".join(
                _extract(source, m) for m in (
                    "message-copy", "messageshare",
                    "dictation")))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const split = %s, whole = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {copy: copyEntryText," +
    " share: shareTextPlan," +
    " dict: dictationClean};")();
  const nav = {share: function () {}};
  return {
    copySplit: p.copy({text: split}).text,
    copyWhole: p.copy({text: whole}).text,
    shareSplit: p.share(split, nav).text,
    dictSplit: p.dict(split),
    dictWhole: p.dict(whole)
  };
});
console.log(JSON.stringify(out));
""" % (json.dumps(SPLIT), json.dumps(WHOLE))
        for ui in self._run(script, blocks):
            self.assertEqual(ui["copySplit"],
                             "a" * 19999)
            self.assertEqual(ui["copyWhole"], WHOLE)
            self.assertEqual(ui["shareSplit"],
                             "a" * 19999)
            self.assertEqual(ui["dictSplit"],
                             "a" * 19999)
            self.assertEqual(ui["dictWhole"], WHOLE)

    def test_no_unguarded_20000_cap_remains(self):
        for source in (JS, CONSOLE):
            for line in source.splitlines():
                if "slice(0, 20000)" in line:
                    self.assertIn(
                        "D800", line, line)


if __name__ == "__main__":
    unittest.main()
