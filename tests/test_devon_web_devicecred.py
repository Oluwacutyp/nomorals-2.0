"""Devon web device-label credential grammar.

Before: every credential copy (search,
browser, pair, server favourite) refused a
credential-shaped label, but the device-name
grammar never did. A device named
"token=abc123" or "password: hunter2" passed
both UIs and the server, was stored locally,
rode every presence heartbeat to the other
devices, and was composed into draft
attribution, Elsewhere, the home overview and
the transcript export -- a credential-shaped
name synced and exported as an identity.
Invisible format characters and fullwidth
separators read the same way.

After: every device-label copy (presence,
draft, place, home, export -- both UIs) and
the server cleaner refuse a credential-shaped
label with format characters stripped and
fullwidth separators read as ':'/'=', like
every other credential copy. Honest names,
keyword talk without a separator, and an
honest colon still stand. Landed not live.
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
BAD = ["token=abc123",
       "password: hunter2",
       "api key=abc123",
       "secret" + ZWSP + "=abc123",
       "tok" + ZWSP + "en=abc123",
       "token\uff1dabc123",
       "session=abc123",
       "pairing code=abc123"]
GOOD = ["My Phone", "Token Talk",
        "token talk", "note: hello",
        "half\u00adway"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class DeviceCredTests(unittest.TestCase):
    def _run(self, script, blocks):
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        return json.loads(result.stdout)

    def test_server_grammar_refuses_cred(self):
        for label in BAD:
            self.assertEqual(
                web_mod._clean_device_label(label),
                "", repr(label))
        for label in GOOD:
            self.assertEqual(
                web_mod._clean_device_label(label),
                label, repr(label))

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
    })
  };
});
console.log(JSON.stringify(out));
""" % (json.dumps(BAD), json.dumps(GOOD))
        for ui in self._run(script, blocks):
            for row in ui["bad"]:
                self.assertEqual(row, [""] * 5)
            for label, row in zip(GOOD, ui["good"]):
                self.assertEqual(row, [label] * 5)


if __name__ == "__main__":
    unittest.main()
