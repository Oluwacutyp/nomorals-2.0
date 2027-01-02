"""Devon web credential format-char grammar.

Before: consol83 taught every credential copy
the full Python whitespace set, but a keyword
separated from ':'/'=' by an invisible format
character (zero-width space/joiner, word
joiner, BOM, soft hyphen), split inside the
keyword by one, or followed by a fullwidth
colon/equals passed both UIs and the server
favourite grammar -- "token<ZWSP>=abc123"
reads as token=abc123, rode the copied deep
link, the breadcrumb and the stored
recent/favourite label, and the hash-history
guard also missed the percent-encoded forms
and a percent-encoded keyword letter.

After: every credential copy tests the label
with format characters stripped and fullwidth
separators read as ':'/'=', the server
favourite grammar mirrors it, and the
hash-history guard strips the encoded format
characters and decodes encoded ASCII before
testing. Honest labels, keyword talk without
a separator, and a soft hyphen in an honest
word still stand. Landed not live.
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

ZWSP = "\u200b"
ZWNJ = "\u200c"
WJ = "\u2060"
BOM = "\ufeff"
SHY = "\u00ad"
BAD_CRED = ["token" + ZWSP + "=abc123",
            "tok" + ZWSP + "en=abc123",
            "password" + BOM + ": abc123",
            "api" + ZWSP + "key=abc123",
            "secret" + WJ + "=abc123",
            "bearer" + SHY + "=abc123",
            "token\uff1dabc123",
            "password\uff1aabc123"]
BAD_PAIR = ["pairing code" + ZWSP + "=abc123",
            "login" + ZWNJ + "code: abc123"]
GOOD_CRED = ["Token Talk", "personal",
             "token talk",
             "half" + SHY + "way talk",
             "note\uff1ahello"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CredFormatTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_server_grammar_refuses_format(self):
        for label in BAD_CRED + BAD_PAIR:
            self.assertEqual(
                web_mod._favourite_label(
                    label, cap=80, extra_bad="~"),
                "", repr(label))
        for label in GOOD_CRED:
            self.assertEqual(
                web_mod._favourite_label(
                    label, cap=80, extra_bad="~"),
                label, repr(label))

    def test_credential_cleaners_both_uis(self):
        markers = ("search-deeplink",
                   "browser-deeplink",
                   "pair-deeplink", "hash-history")
        blocks = ["\n".join(_extract(source, m)
                            for m in markers)
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const bad = %s;
const badPair = %s;
const good = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {search: searchDeepLinkCleanQuery," +
    " browser: browserDeepLinkClean," +
    " pair: pairDeepLinkCleanLabel," +
    " hash: hashHistoryCleanHash};")();
  return {
    bad: bad.map(function (label) {
      return [p.search(label), p.browser(label),
        p.pair(label)];
    }),
    badPair: badPair.map(function (label) {
      return p.pair(label);
    }),
    good: good.map(function (label) {
      return [p.search(label), p.browser(label),
        p.pair(label)];
    }),
    hashBad: [
      p.hash("#/chat/search/token%%E2%%80%%8B%%3Dabc"),
      p.hash("#/chat/search/tok%%E2%%80%%8Ben%%3Dabc"),
      p.hash("#/chat/search/%%74oken%%3Dabc"),
      p.hash("#/chat/search/token%%EF%%BC%%9Dabc"),
      p.hash("#/chat/search/token%%00%%3Dabc"),
      p.hash("#/pair/account/whatsapp~" +
        "token%%E2%%80%%8B%%3Dabc")],
    hashGood: [
      p.hash("#/chat/search/token-talk"),
      p.hash("#/chat/search/%%74oken-talk")]
  };
});
console.log(JSON.stringify(out));
""" % (json.dumps(BAD_CRED), json.dumps(BAD_PAIR),
       json.dumps(GOOD_CRED))
        for ui in self._run(script, blocks):
            for row in ui["bad"]:
                self.assertEqual(row, ["", "", ""])
            self.assertEqual(ui["badPair"],
                             ["", ""])
            for label, row in zip(GOOD_CRED,
                                  ui["good"]):
                self.assertEqual(
                    row, [label, label, label])
            self.assertEqual(ui["hashBad"],
                             [""] * 6)
            self.assertEqual(
                ui["hashGood"],
                ["#/chat/search/token-talk",
                 "#/chat/search/%74oken-talk"])


if __name__ == "__main__":
    unittest.main()
