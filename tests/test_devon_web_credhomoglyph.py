"""Devon web credential homoglyph grammar.

Before: consol88/89 taught every credential
copy format characters and fullwidth
separators, but not lookalike keyword letters.
A label whose keyword is spelled with
fullwidth, mathematical-bold, circled,
accented, Cyrillic or Greek lookalike letters
reads as the keyword to a person yet passed
every copy -- search, browser, pair, device
name and the server favourite/device grammars
-- and rode the copied deep link, breadcrumb,
stored label and presence heartbeat. The
hash-history guard also missed the
percent-encoded lookalike form.

After: every credential copy tests the label
NFKC-folded, accents stripped and Cyrillic/
Greek lookalikes read as the Latin letters
they mimic; the server mirrors it and the
hash guard decodes the percent-encoded form
before testing. Honest Cyrillic/Greek/
fullwidth/accented words and keyword talk
without a separator still stand, returned
unchanged. Landed not live.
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

BAD = ["\uff54\uff4f\uff4b\uff45\uff4e\uff1dabc123",
       "\U0001d42d\U0001d428\U0001d424"
       "\U0001d41e\U0001d427=abc123",
       "\u24e3oken=abc123",
       "t\u00f3ken=abc123",
       "t\u043eken=abc123",
       "p\u0430ssword: hunter2",
       "s\u0435cret=abc123",
       "t\u03bfken=abc123",
       "\u03c4oken=abc123",
       "\u0441ookie=abc123"]
GOOD = ["\u043f\u0440\u0438\u0432\u0435\u0442",
        "t\u043eken talk",
        "\u03b1\u03bb\u03c6\u03b1",
        "\uff48\uff45\uff4c\uff4c\uff4f",
        "caf\u00e9: open",
        "Token Talk"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CredHomoglyphTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_server_grammar_refuses_lookalike(self):
        for label in BAD:
            self.assertEqual(
                web_mod._favourite_label(
                    label, cap=80, extra_bad="~"),
                "", repr(label))
            self.assertEqual(
                web_mod._clean_device_label(label),
                "", repr(label))
        for label in GOOD:
            self.assertEqual(
                web_mod._favourite_label(
                    label, cap=80, extra_bad="~"),
                label, repr(label))
            self.assertEqual(
                web_mod._clean_device_label(label),
                label, repr(label))

    def test_credential_cleaners_both_uis(self):
        markers = ("search-deeplink",
                   "browser-deeplink",
                   "pair-deeplink", "hash-history",
                   "draftsync", "placevisibility",
                   "presence", "home-overview",
                   "transcript-export")
        blocks = ["\n".join(_extract(source, m)
                            for m in markers)
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const bad = %s;
const good = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {search: searchDeepLinkCleanQuery," +
    " browser: browserDeepLinkClean," +
    " pair: pairDeepLinkCleanLabel," +
    " hash: hashHistoryCleanHash," +
    " presence: cleanDeviceLabel," +
    " draft: cleanDraftDeviceName," +
    " home: cleanHomeDeviceName," +
    " exp: cleanExportDeviceName," +
    " place: deviceLabelFor};")();
  function viaPlace(label) {
    return p.place("phone-tag-1", [{
      device: "phone-tag-1", ui: "web",
      last_seen: 1700000000, label: label}]);
  }
  function row(label) {
    return [p.search(label), p.browser(label),
      p.pair(label), p.presence(label),
      p.draft(label), p.home(label),
      p.exp(label), viaPlace(label)];
  }
  return {
    bad: bad.map(row),
    good: good.map(row),
    hashBad: [
      p.hash("#/chat/search/t%%D0%%BEken%%3Dabc"),
      p.hash("#/chat/search/%%EF%%BD%%94" +
        "%%EF%%BD%%8F%%EF%%BD%%8B%%EF%%BD%%85" +
        "%%EF%%BD%%8E%%EF%%BC%%9Dabc")],
    hashGood: [
      p.hash("#/chat/search/token-talk"),
      p.hash("#/chat/search/t%%D0%%BEken-talk")]
  };
});
console.log(JSON.stringify(out));
""" % (json.dumps(BAD), json.dumps(GOOD))
        for ui in self._run(script, blocks):
            for row in ui["bad"]:
                self.assertEqual(row, [""] * 8)
            for label, row in zip(GOOD, ui["good"]):
                self.assertEqual(row, [label] * 8)
            self.assertEqual(ui["hashBad"], [""] * 2)
            self.assertEqual(
                ui["hashGood"],
                ["#/chat/search/token-talk",
                 "#/chat/search/t%D0%BEken-talk"])


if __name__ == "__main__":
    unittest.main()
