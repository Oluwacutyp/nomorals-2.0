"""Devon web saved/pinned origin naming.

Before: scheduled/reminder/outbox rows named
their origin device, but saved and pinned
marks were anonymous - the marking device was
stripped on save/pin, so two same-kind devices
stayed indistinguishable in the saved, pinned
and marks lists. After: only the random
per-browser tag rides save/pin, rows compose
the owner-chosen label already synced with
presence; claimed names never ride, junk tags
strip, legacy rows read as before. Landed not
live.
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
DEPS = ["placevisibility", "pins", "saved",
        "reactions", "reactions-panel",
        "marks-overview"]


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class SavedNameTests(unittest.TestCase):
    def test_pure_composition_both_uis(self):
        blocks = [
            "\n".join(_extract(JS, m) for m in DEPS),
            "\n".join(_extract(CONSOLE, m)
                      for m in DEPS)]
        # Console escapes quotes inside the page
        # string; normalise that one difference.
        self.assertEqual(
            _extract(JS, "marks-overview"),
            _extract(CONSOLE, "marks-overview"))
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {plabel: pinLabel," +
    " pfilter: filterPins, pclean: cleanPins," +
    " slabel: savedLabel, sfilter: filterSaved," +
    " sclean: cleanSaved," +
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
  const pins = [
    {id: "entry-1", role: "you", text: "keep this",
     seq: 1, device: "phone-tag-1",
     label: "Forged Name"},
    {id: "entry-2", role: "devon", text: "old pin",
     seq: 2},
    {id: "entry-3", deleted: true, seq: 3,
     device: "phone-tag-1"},
    {id: "entry-4", role: "you", text: "junk tag",
     seq: 4, device: "me@secretplace.example"}];
  const saved = [
    {id: "entry-1", role: "you", text: "keep this",
     seq: 1, saved_ts: now,
     device: "phone-tag-1", label: "Forged Name"},
    {id: "entry-5", role: "devon",
     text: "old saved", seq: 5, saved_ts: now - 60},
    {id: "entry-6", unavailable: true, seq: 6,
     saved_ts: now - 120, device: "tablet-tag-3"}];
  const entries = [
    {id: "entry-1", role: "you", text: "keep this",
     seq: 1}];
  const marks = p.marks(entries, saved, pins, [],
    0, "", "all", "", presence);
  const marksSearch = p.marks(entries, saved, pins,
    [], 0, "phone", "all", "", presence);
  return {
    plabels: p.pclean(pins).map(function (i) {
      return p.plabel(i, presence); }),
    pclean: p.pclean(pins),
    psearched: p.pfilter(pins, 0, "phone", "all",
      "all", ["entry-1"], presence).items.map(
        function (i) { return i.id; }),
    slabels: p.sclean(saved).map(function (i) {
      return p.slabel(i, presence); }),
    sclean: p.sclean(saved),
    ssearched: p.sfilter(saved, 0, "phone", "all",
      "all", ["entry-1"], presence).items.map(
        function (i) { return i.id; }),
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
        self.assertIn("pinned on My Phone",
                      web["plabels"][0])
        self.assertNotIn("pinned on", web["plabels"][1])
        self.assertIn("was deleted", web["plabels"][2])
        self.assertIn("pinned on My Phone",
                      web["plabels"][2])
        self.assertNotIn("pinned on", web["plabels"][3])
        self.assertEqual(sorted(web["psearched"]),
                         ["entry-1", "entry-3"])
        self.assertEqual(
            web["pclean"][0]["device"], "phone-tag-1")
        self.assertNotIn("label", web["pclean"][0])
        self.assertNotIn("device", web["pclean"][3])
        self.assertIn("saved on My Phone",
                      web["slabels"][0])
        self.assertNotIn("saved on", web["slabels"][1])
        self.assertIn("no longer", web["slabels"][2])
        self.assertNotIn("saved on", web["slabels"][2])
        self.assertEqual(web["ssearched"], ["entry-1"])
        self.assertEqual(
            web["sclean"][0]["device"], "phone-tag-1")
        self.assertNotIn("label", web["sclean"][0])
        self.assertTrue(any(
            "saved on My Phone" in label
            for label in web["marksLabels"]),
            web["marksLabels"])
        self.assertTrue(any(
            "pinned on My Phone" in label
            for label in web["marksLabels"]),
            web["marksLabels"])
        self.assertEqual(
            sorted(web["marksSearched"]),
            ["pinned:entry-1", "pinned:entry-3",
             "saved:entry-1"])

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
                "you", "keep this")
            status, payload = adapter.set_pin(
                entry["id"], True,
                device="phone-tag-1")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["pins"][0]["device"],
                "phone-tag-1")
            status, payload = adapter.set_saved(
                entry["id"], True,
                device="phone-tag-1")
            self.assertEqual(status, 200)
            self.assertEqual(
                payload["saved_list"][0]["device"],
                "phone-tag-1")
            entry2 = adapter.record_transcript(
                "devon", "junk tag")
            status, payload = adapter.set_pin(
                entry2["id"], True,
                device="me@secretplace.example")
            self.assertEqual(status, 200)
            self.assertNotIn(
                "secretplace", json.dumps(payload))
            junk_pin = [p for p in payload["pins"]
                        if p["id"] == entry2["id"]][0]
            self.assertNotIn("device", junk_pin)
            status, payload = adapter.set_saved(
                entry2["id"], True,
                device="me@secretplace.example")
            self.assertEqual(status, 200)
            self.assertNotIn(
                "secretplace", json.dumps(payload))
            junk_saved = [
                p for p in payload["saved_list"]
                if p["id"] == entry2["id"]][0]
            self.assertNotIn("device", junk_saved)
            # Re-pin/re-save keep the origin device.
            status, payload = adapter.set_pin(
                entry["id"], True,
                device="tablet-tag-3")
            self.assertEqual(status, 200)
            kept = [p for p in payload["pins"]
                    if p["id"] == entry["id"]][0]
            self.assertEqual(kept["device"],
                             "phone-tag-1")
            adapter.stop()
            again = WebAdapter(
                host="127.0.0.1", port=0, token=TOKEN,
                transcript_dir=tmp)
            snap = again.transcript()
            pin = [p for p in snap["pins"]
                   if p["id"] == entry["id"]][0]
            self.assertEqual(pin["device"],
                             "phone-tag-1")
            saved = [p for p in snap["saved"]
                     if p["id"] == entry["id"]][0]
            self.assertEqual(saved["device"],
                             "phone-tag-1")

    def test_wiring_both_uis(self):
        for source, name in ((JS, "web"),
                             (CONSOLE, "console")):
            self.assertIn("savedNameRender", source,
                          name)
            self.assertIn("pinNameRender", source,
                          name)
            self.assertIn("device:placeDevice()",
                          source.replace(" ", ""), name)
        server = (ROOT / "nomorals/social/chat/"
                  "web.py").read_text()
        self.assertIn(
            'device=payload.get("device")', server)


if __name__ == "__main__":
    unittest.main()
