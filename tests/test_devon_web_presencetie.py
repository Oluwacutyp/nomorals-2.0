"""Devon web presence/activity tie parity.

Before: duplicate presence, typing,
recording and dictating rows for one device
kept the first copy when timestamps tied at
the same second, so a stale UI kind (or old
device label) first in the payload blocked
the honest later row in both UIs; the server
loaders tied the same way.

After: a present-timestamp tie lets the
later row win in every copy; an older later
row still loses, and a label-less tie row
keeps the known label. Landed not live.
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
NOW = 1700000000
DEPS = ["panel-nav", "panel-deeplink",
        "msg-deeplink", "thread-deeplink",
        "search-deeplink", "view-deeplink",
        "settings-deeplink", "browser-deeplink",
        "pair-deeplink", "status-deeplink",
        "breadcrumbs", "recents",
        "placevisibility", "presence",
        "ownertyping", "ownerrecording",
        "ownerdictating"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"),
                     "node required")
class PresenceTieTests(unittest.TestCase):
    def test_ui_tie_later_row_wins(self):
        blocks = [
            "\n".join(_extract(s, m) for m in DEPS)
            for s in (JS, CONSOLE)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const NOW = 1700000000;
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {presence: cleanPresence," +
    " typing: cleanOwnerTyping," +
    " recording: cleanOwnerRecording," +
    " dictating: cleanOwnerDictating};")();
  const tie = p.presence([
    {device: "phone-tag-1", ui: "web",
     last_seen: NOW - 30, label: "Old phone"},
    {device: "phone-tag-1", ui: "console",
     last_seen: NOW - 30, label: "New phone"}],
    NOW)[0];
  const noLabel = p.presence([
    {device: "phone-tag-1", ui: "web",
     last_seen: NOW - 30, label: "My phone"},
    {device: "phone-tag-1", ui: "console",
     last_seen: NOW - 30}], NOW)[0];
  const older = p.presence([
    {device: "phone-tag-1", ui: "console",
     last_seen: NOW - 30, label: "New phone"},
    {device: "phone-tag-1", ui: "web",
     last_seen: NOW - 600, label: "Old phone"}],
    NOW)[0];
  const act = ["typing", "recording",
    "dictating"].map(function (k) {
    return p[k]([
      {device: "phone-tag-1", ui: "web",
       until: NOW + 10},
      {device: "phone-tag-1", ui: "console",
       until: NOW + 10}], NOW)[0].ui;
  });
  return [tie.ui, tie.label, noLabel.ui,
          noLabel.label, older.ui, older.label]
    .concat(act);
});
console.log(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        for ui in json.loads(result.stdout):
            self.assertEqual(
                ui, ["console", "New phone",
                     "console", "My phone",
                     "console", "New phone",
                     "console", "console",
                     "console"])

    def test_server_tie_later_row_wins(self):
        rows = web_mod._clean_presence([
            {"device": "phone-tag-1", "ui": "web",
             "last_seen": NOW - 30,
             "label": "Old phone"},
            {"device": "phone-tag-1",
             "ui": "console",
             "last_seen": NOW - 30,
             "label": "New phone"}], now=NOW)
        self.assertEqual(rows[0]["ui"], "console")
        self.assertEqual(rows[0]["label"],
                         "New phone")
        rows = web_mod._clean_presence([
            {"device": "phone-tag-1", "ui": "web",
             "last_seen": NOW - 30,
             "label": "My phone"},
            {"device": "phone-tag-1",
             "ui": "console",
             "last_seen": NOW - 30}], now=NOW)
        self.assertEqual(rows[0]["ui"], "console")
        self.assertEqual(rows[0]["label"],
                         "My phone")
        for clean in (web_mod._clean_owner_typing,
                      web_mod._clean_owner_recording,
                      web_mod._clean_owner_dictating):
            rows = clean([
                {"device": "phone-tag-1",
                 "ui": "web", "until": NOW + 10},
                {"device": "phone-tag-1",
                 "ui": "console",
                 "until": NOW + 10}], now=NOW)
            self.assertEqual(rows[0]["ui"],
                             "console")


if __name__ == "__main__":
    unittest.main()
