"""Devon web credential/label whitespace grammar.

Before: the browser credential-shaped regexes
used JS \\s, which does not match U+0085 (NEL)
or U+001C-U+001F, while the server grammar
(Python \\s / str.split) counts them as
whitespace. A pairing/browser/search label
like "token<NEL>=abc" passed both UIs, rode
the copied deep link, the breadcrumb and the
stored recent/favourite label, and was then
terminally refused by the server favourite
grammar. The device-label copies also
collapsed different whitespace sets: presence
and draft kept the NEL character the server
collapses to a space, and place/home/export
collapsed only tab/LF/CR, so an honest
two-word name joined by a no-break space
read as one long token there and vanished
while presence and the server accepted it.

After: every credential copy refuses a
keyword separated from ':'/'=' by the full
Python whitespace set, the hash-history guard
refuses the percent-encoded forms, and every
device-label copy collapses that same set to
one space like the server. Honest labels and
keyword talk without ':'/'=' still stand.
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

NEL = "\u0085"
# Credential-shaped only under Python \s.
BAD_CRED = ["token" + NEL + "=abc123",
            "password" + NEL + ": abc123",
            "api key" + NEL + "=abc123",
            "bearer" + NEL + "=abc123"]
# Pairing/login code is pair-label grammar.
BAD_PAIR = ["pairing code" + NEL + "=abc123",
            "login code" + NEL + ": abc123"]
GOOD_CRED = ["Token Talk", "personal",
             "token talk"]
# Honest two-word device names joined by
# whitespace the copies disagreed on; the
# server collapses each to "Phone Tablet"
# (or the long form) with a plain space.
LABEL_CASES = [
    ("Phone" + NEL + "Tablet", "Phone Tablet"),
    ("Phone\u001cTablet", "Phone Tablet"),
    ("Phone\u00a0Tablet", "Phone Tablet"),
    ("Phone\u000bTablet", "Phone Tablet"),
    ("Phone\u000cTablet", "Phone Tablet"),
    ("Longerphone\u00a0Longertablet",
     "Longerphone Longertablet"),
    ("Longerphone" + NEL + "Longertablet",
     "Longerphone Longertablet"),
    ("My Phone", "My Phone"),
]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class CredWhitespaceTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_server_grammar_is_python_whitespace(self):
        for label in BAD_CRED + BAD_PAIR:
            self.assertEqual(
                web_mod._favourite_label(
                    label, cap=80, extra_bad="~"),
                "", repr(label))
        for raw, want in LABEL_CASES:
            self.assertEqual(
                web_mod._clean_device_label(raw),
                want, repr(raw))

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
      p.hash("#/chat/search/token%%C2%%85%%3Dabc"),
      p.hash("#/chat/search/token%%20%%3Dabc"),
      p.hash("#/pair/account/whatsapp~" +
        "token%%C2%%85%%3Dabc")],
    hashGood: p.hash("#/chat/search/token-talk")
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
                             ["", "", ""])
            self.assertEqual(
                ui["hashGood"],
                "#/chat/search/token-talk")

    def test_label_cleaners_both_uis(self):
        markers = ("draftsync", "placevisibility",
                   "presence", "home-overview",
                   "transcript-export")
        blocks = ["\n".join(_extract(source, m)
                            for m in markers)
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const cases = %s;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {presence: cleanDeviceLabel," +
    " draft: cleanDraftDeviceName," +
    " home: cleanHomeDeviceName," +
    " exp: cleanExportDeviceName," +
    " place: deviceLabelFor};")();
  function viaPlace(label) {
    return p.place("phone-tag-1", [{
      device: "phone-tag-1", ui: "web",
      last_seen: 1700000000, label: label}]);
  }
  return cases.map(function (raw) {
    return [p.presence(raw), p.draft(raw),
      p.home(raw), p.exp(raw), viaPlace(raw)];
  });
});
console.log(JSON.stringify(out));
""" % json.dumps([raw for raw, _ in LABEL_CASES])
        for ui in self._run(script, blocks):
            for (raw, want), row in zip(
                    LABEL_CASES, ui):
                self.assertEqual(
                    row, [want] * 5, repr(raw))


if __name__ == "__main__":
    unittest.main()
