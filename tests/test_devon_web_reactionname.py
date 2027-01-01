"""Devon web reaction origin naming.

Before: saved/pinned/scheduled rows named their
origin device, but reactions were anonymous - the
reacting device was stripped on react, so two
same-kind devices stayed indistinguishable in the
reactions and marks lists. After: only the random
per-browser tag rides react, rows compose the
owner-chosen label already synced with presence;
claimed names never ride, junk tags strip, a
replace re-origins to the replacing device,
legacy rows read as before. Landed not live.
"""
import json
import pathlib
import re
import subprocess
import tempfile
import time
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
TOKEN = "test-token-123"
DEPS = ["timestamps", "placevisibility", "pins",
        "saved", "reactions", "reactions-panel",
        "marks-overview"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class ReactionNameTests(unittest.TestCase):
    def test_pure_composition_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        self.assertEqual(
            _extract(JS, "reactions"),
            _extract(CONSOLE, "reactions"))
        self.assertEqual(
            _extract(JS, "reactions-panel"),
            _extract(CONSOLE, "reactions-panel"))
        self.assertEqual(
            _extract(JS, "marks-overview"),
            _extract(CONSOLE, "marks-overview"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {clean: cleanReactions," +
    " panel: buildReactionsPanel," +
    " label: reactionItemLabel," +
    " marks: buildMarksOverview," +
    " mrow: marksRowLabel};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const entries = [
    {id: "entry-1", role: "you", text: "ship it",
     seq: 1},
    {id: "entry-2", role: "devon", text: "old one",
     seq: 2},
    {id: "entry-3", role: "devon", text: "junk tag",
     seq: 3},
    {id: "entry-4", role: "you", text: "bad label",
     seq: 4}];
  const reactions = [
    {id: "entry-1", seq: 1, emoji: "🔥",
     device: "phone-tag-1", label: "Forged Name"},
    {id: "entry-2", seq: 2, emoji: "👍"},
    {id: "entry-3", seq: 3, emoji: "🎉",
     device: "me@secretplace.example"},
    {id: "entry-4", seq: 4, emoji: "❤️",
     device: "tablet-tag-3"}];
  const panel = p.panel(entries, reactions, 0, "",
    "", presence);
  const searched = p.panel(entries, reactions, 0,
    "phone", "", presence);
  const marks = p.marks(entries, [], [], reactions,
    0, "", "all", "", presence);
  const marksSearch = p.marks(entries, [], [],
    reactions, 0, "phone", "all", "", presence);
  return {
    clean: p.clean(reactions),
    labels: panel.groups.flatMap(function (g) {
      return g.items.map(p.label); }),
    searched: searched.groups.flatMap(function (g) {
      return g.items.map(function (i) {
        return i.entryId; }); }),
    marksLabels: marks.items.map(p.mrow),
    marksSearched: marksSearch.items.map(
      function (r) { return r.kind + ":" + r.entryId; })
  };
});
process.stdout.write(JSON.stringify(out));
"""
        result = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0,
                         result.stderr)
        web, console = json.loads(result.stdout)
        self.assertEqual(web, console)
        self.assertNotIn("secretplace",
                         json.dumps(web))
        self.assertNotIn("Forged", json.dumps(web))
        self.assertEqual(
            web["clean"][0]["device"], "phone-tag-1")
        self.assertNotIn("label", web["clean"][0])
        self.assertNotIn("device", web["clean"][1])
        self.assertNotIn("device", web["clean"][2])
        self.assertTrue(any(
            "reacted on My Phone" in label
            for label in web["labels"]), web["labels"])
        self.assertEqual(
            sum("reacted on" in label
                for label in web["labels"]), 1)
        self.assertEqual(web["searched"], ["entry-1"])
        self.assertTrue(any(
            "reacted on My Phone" in label
            for label in web["marksLabels"]),
            web["marksLabels"])
        self.assertEqual(web["marksSearched"],
                         ["reaction:entry-1"])

    def _started(self, **kw):
        adapter = WebAdapter(
            host="127.0.0.1", port=0, token=TOKEN, **kw)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline \
                and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def test_server_tag_kept_junk_stripped(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(
                transcript_dir=tmp)
            entry = adapter.record_transcript(
                "you", "ship it")
            status, payload = adapter.set_reaction(
                entry["id"], "🔥",
                device="phone-tag-1")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["reactions"][0]["device"],
                "phone-tag-1")
            # Replace re-origins to the replacing
            # device; junk leaves it unnamed, never
            # claiming the old device.
            status, payload = adapter.set_reaction(
                entry["id"], "🎉",
                device="tablet-tag-3")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["reactions"][0]["device"],
                "tablet-tag-3")
            status, payload = adapter.set_reaction(
                entry["id"], "👍",
                device="me@secretplace.example")
            self.assertEqual(status, 200)
            self.assertNotIn(
                "secretplace", json.dumps(payload))
            self.assertNotIn(
                "device", payload["reactions"][0])
            status, payload = adapter.set_reaction(
                entry["id"], "🔥",
                device="phone-tag-1")
            self.assertEqual(status, 200)
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            snap = again.transcript()
            self.assertEqual(
                snap["reactions"][0]["device"],
                "phone-tag-1")

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            self.assertIn("reactionNameRender", source,
                          name)
            self.assertIn("device:placeDevice()",
                          source.replace(" ", ""), name)
        server = (ROOT / "nomorals/social/chat/"
                  "web.py").read_text()
        self.assertIn(
            'device=payload.get("device")', server)


if __name__ == "__main__":
    unittest.main()
