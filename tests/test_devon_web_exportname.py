"""Devon web export/import-preview origin-device naming.

Before: every other row named its origin device, but
exported entries/quotes were anonymous, Markdown and
import-preview rows never said where a message was
sent from, preview search could not find one by
device name, and exported pin/saved/reminder
snapshots carried the raw random device tag into the
file. After: export composes the owner-chosen label
already synced with presence ("sent_on": "My Phone")
for delivered owner entries and owner quotes only,
Markdown/preview rows read "sent on My Phone",
preview search matches the name, and mark snapshots
carry pinned_on/saved_on/set_on labels with the raw
tag stripped. Claimed names never ride (only the
random tag already on the entry is read at export;
import re-validates the label grammar), junk
tags/labels name none, Devon/deleted/queued/
undelivered entries name none, legacy exports read
as before. Landed not live.
"""
import json
import pathlib
import re
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class ExportNameTests(unittest.TestCase):
    def test_pure_both_uis(self):
        for marker in ("transcript-export",
                       "import-preview"):
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        names = ("timestamps", "reply-quote", "pins",
                 "saved", "remind", "reactions",
                 "placevisibility",
                 "transcript-export",
                 "import-preview")
        blocks = [
            "\n".join(_extract(JS, m) for m in names),
            "\n".join(_extract(CONSOLE, m)
                      for m in names)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {build: buildTranscriptExport," +
    " md: transcriptExportMarkdown," +
    " parse: parseTranscriptImport," +
    " label: importPreviewLabel," +
    " search: searchImportPreview};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "desk-tag-22", ui: "console",
     last_seen: now - 60, label: "Desk"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const entries = [
    {id: "e1", role: "you", text: "alpha",
     ts: now, seq: 1, sent_device: "phone-tag-1",
     name: "Claimed Name", sent_on: "Claimed Name",
     quote: {id: "e0", role: "you", text: "before",
       device: "desk-tag-22"}},
    {id: "e2", role: "devon", text: "beta",
     ts: now, seq: 2, sent_device: "phone-tag-1"},
    {id: "e3", role: "you", text: "legacy",
     ts: now, seq: 3},
    {id: "e4", role: "you", text: "junk",
     ts: now, seq: 4,
     sent_device: "me@secretplace.example"},
    {id: "e5", role: "you", text: "junklabel",
     ts: now, seq: 5, sent_device: "tablet-tag-3"},
    {id: "e6", role: "you", text: "",
     ts: now, seq: 6, deleted: true,
     sent_device: "phone-tag-1"},
    {id: "e7", role: "you", text: "queued",
     ts: now, seq: 7, queued: true,
     sent_device: "phone-tag-1"},
    {id: "e8", role: "you", text: "failed",
     ts: now, seq: 8, undelivered: true,
     sent_device: "phone-tag-1"}];
  const pins = [{id: "e1", seq: 1, role: "you",
    text: "alpha", device: "phone-tag-1"}];
  const saved = [{id: "e1", seq: 1, role: "you",
    text: "alpha", saved_ts: now,
    device: "desk-tag-22"}];
  const reminders = [{reminder_id: "r1", id: "e1",
    seq: 1, role: "you", text: "alpha",
    remind_at: now + 3600, device: "phone-tag-1"}];
  const exp = p.build(entries, pins, [], 0,
    "2027-01-01T15:00:00.000Z", saved, reminders,
    presence);
  const md = p.md(exp);
  const round = p.parse(JSON.stringify(exp));
  const preview = round.preview;
  const forged = p.parse(JSON.stringify({
    kind: "devon-transcript-export", version: 2,
    entries: [
      {id: "f1", role: "you", text: "one",
       sent_on: "My Phone"},
      {id: "f2", role: "devon", text: "two",
       sent_on: "My Phone"},
      {id: "f3", role: "you", text: "three",
       sent_on: "me@secretplace.example"},
      {id: "f4", role: "you", text: "",
       deleted: true, sent_on: "My Phone"},
      {id: "f5", role: "you", text: "five",
       queued: true, sent_on: "My Phone"}],
    pins: [{id: "f1", seq: 1, role: "you",
      text: "one", device: "phone-tag-1",
      pinned_on: "My Phone"}],
    saved: [], reminders: []}));
  return {
    exp: exp, md: md,
    labels: preview.entries.map(p.label),
    phoneSearch: p.search(preview, "my phone"),
    deskSearch: p.search(preview, "desk"),
    previewPins: preview.pins,
    previewSaved: preview.saved,
    previewReminders: preview.reminders,
    forgedLabels: forged.preview.entries.map(p.label),
    forgedPins: forged.preview.pins,
    forgedSearch: p.search(forged.preview,
      "my phone")};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        by_id = {e["id"]: e for e in r["exp"]["entries"]}
        self.assertEqual(by_id["e1"]["sent_on"], "My Phone")
        self.assertEqual(
            by_id["e1"]["quote"]["sent_on"], "Desk")
        for eid in ("e2", "e3", "e4", "e5", "e6",
                    "e7", "e8"):
            self.assertNotIn("sent_on", by_id[eid], eid)
        blob = json.dumps(r["exp"])
        self.assertNotIn("Claimed Name", blob)
        self.assertNotIn("phone-tag-1", blob)
        self.assertNotIn("desk-tag-22", blob)
        self.assertNotIn("secretplace", blob)
        self.assertEqual(
            r["exp"]["pins"][0]["pinned_on"], "My Phone")
        self.assertEqual(
            r["exp"]["saved"][0]["saved_on"], "Desk")
        self.assertEqual(
            r["exp"]["reminders"][0]["set_on"], "My Phone")
        self.assertIn("sent on My Phone", r["md"])
        self.assertIn("you (sent on Desk)", r["md"])
        self.assertIn("pinned on My Phone", r["md"])
        self.assertIn("saved on Desk", r["md"])
        self.assertIn("set on My Phone", r["md"])
        self.assertIn("sent on My Phone", r["labels"][0])
        self.assertEqual(r["phoneSearch"], [0])
        self.assertEqual(r["deskSearch"], [0])
        self.assertEqual(
            r["previewPins"][0]["pinned_on"], "My Phone")
        self.assertNotIn("device", r["previewPins"][0])
        self.assertEqual(
            r["previewSaved"][0]["saved_on"], "Desk")
        self.assertEqual(
            r["previewReminders"][0]["set_on"],
            "My Phone")
        self.assertIn("sent on My Phone",
                      r["forgedLabels"][0])
        for label in r["forgedLabels"][1:]:
            self.assertNotIn("sent on", label)
        self.assertEqual(r["forgedSearch"], [0])
        self.assertEqual(
            r["forgedPins"][0]["pinned_on"], "My Phone")
        self.assertNotIn("device", r["forgedPins"][0])

    def test_wiring_both_uis(self):
        self.assertIn(
            "buildTranscriptExport(chatTranscript, chatPins,",
            JS)
        self.assertIn("chatReminders, presenceSynced)", JS)
        self.assertIn(
            "buildTranscriptExport(transcript,pins,"
            "reactions,syncFloor,at,savedList,"
            "reminderList,presenceSynced)",
            CONSOLE)


if __name__ == "__main__":
    unittest.main()
