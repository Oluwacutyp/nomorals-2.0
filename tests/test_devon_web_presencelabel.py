"""Devon web presence-label digit grammar.

Before: the browser device-label cleaners
counted only ASCII digits in the long-digit
run refusal, while the server cleaner counts
every Unicode decimal digit. A chosen name
like "Phone" plus seven Arabic-Indic digits
passed both UIs, was stored locally, and then
every presence heartbeat was terminally
refused (400 invalid_presence) forever: the
device never checked in, other devices saw an
ever-older last-seen, and the error named
Devon unreachable. The same ASCII-only digit
loop sat in the draft, place, home and export
label copies, so a claimed label the server
grammar refuses could still be composed and
shown by those surfaces.

After: every label copy refuses a run of
seven Unicode decimal digits like the server,
so such a name is refused at naming time and
a stored one heals to no label on read; and
the heartbeat names a terminal refusal
honestly, clears the refused label so the
next beat checks in without it, and keeps
naming transient failures unreachable.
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

# Seven Arabic-Indic digits, seven Devanagari
# digits, a mixed ASCII/Unicode run of seven,
# and seven astral Osmanya digits.
BAD = ["Phone \u0661\u0662\u0663\u0664"
       "\u0665\u0666\u0667",
       "Desk \u0967\u0968\u0969\u096a"
       "\u096b\u096c\u096d",
       "Phone 123\u0664\u0665\u0666\u0667",
       "Phone \U000104a1\U000104a2\U000104a3"
       "\U000104a4\U000104a5\U000104a6"
       "\U000104a7"]
GOOD = ["My Phone",
        "Phone \u0661\u0662\u0663\u0664"
        "\u0665\u0666",
        "Desk 123456"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class PresenceLabelTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_server_grammar_is_unicode_digits(self):
        for label in BAD:
            self.assertEqual(
                web_mod._clean_device_label(label),
                "", label)
        for label in GOOD:
            self.assertEqual(
                web_mod._clean_device_label(label),
                label, label)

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
const bad = %s;
const good = %s;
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
  return {
    bad: bad.map(function (label) {
      return [p.presence(label), p.draft(label),
        p.home(label), p.exp(label),
        viaPlace(label)];
    }),
    good: good.map(function (label) {
      return [p.presence(label), p.draft(label),
        p.home(label), p.exp(label),
        viaPlace(label)];
    })};
});
console.log(JSON.stringify(out));
""" % (json.dumps(BAD), json.dumps(GOOD))
        for ui in self._run(script, blocks):
            for row in ui["bad"]:
                self.assertEqual(row, [""] * 5, row)
            for label, row in zip(GOOD, ui["good"]):
                self.assertEqual(row, [label] * 5, row)

    def test_presence_terminal_refusal_both_uis(self):
        blocks = [_extract(source, "presence")
                  for source in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return (typeof" +
    " presenceBeatTerminalRefusal ===" +
    " 'function' ?" +
    " presenceBeatTerminalRefusal : null);")();
  if (!fn) return null;
  return {
    invalid: fn(400, "invalid_presence"),
    other400: fn(400, "invalid_draft"),
    server: fn(500, "invalid_presence"),
    offline: fn(0, ""),
    nocode: fn(400, "")};
});
console.log(JSON.stringify(out));
"""
        for ui in self._run(script, blocks):
            self.assertIsNotNone(ui)
            self.assertTrue(ui["invalid"])
            self.assertFalse(ui["other400"])
            self.assertFalse(ui["server"])
            self.assertFalse(ui["offline"])
            self.assertFalse(ui["nocode"])

    def test_beat_names_refusal_and_heals_both_uis(self):
        for source in (JS, CONSOLE):
            self.assertTrue(
                "presenceBeatTerminalRefusal("
                in source)
            beat = source[source.index(
                "function presenceBeat()"):]
            beat = beat[:beat.index(
                "function presenceNoteSync")]
            self.assertTrue(
                'setDeviceLabel("")' in beat)
            self.assertTrue("refused" in beat)
            self.assertTrue(
                "Devon unreachable" in beat)


if __name__ == "__main__":
    unittest.main()
