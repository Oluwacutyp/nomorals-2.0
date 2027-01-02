"""Devon web caption coherence on edit (audit6).

Before: editing a captioned attachment changed the entry
text, but the first descriptor kept the old caption - the
edited-out words still showed in the lightbox/inline label,
matched panel/search, and exported as the caption. A caption
over 2000 chars was also cut in the descriptor with no mark.
After: edit rewrites the first caption from the edited text
(other attachments untouched), persisted/imported edited
entries repair the same way, and a cut caption carries
caption_truncated with the bound named in labels/export.
Exact cap unflagged; claimed flag under cap strips.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import (
    WebAdapter, _clean_media_descriptor,
    _clean_transcript_entry)

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE
CAP = 2000


def _desc(caption, **kw):
    d = {"id": "m1", "kind": "image", "name": "cat.png",
         "caption": caption, "mime": "image/png"}
    d.update(kw)
    return d


class CaptionCoherenceServerTests(unittest.TestCase):
    def _adapter(self, tmp):
        return WebAdapter(
            host="127.0.0.1", port=0, token="t",
            transcript_dir=tmp, media_dir=tmp)

    def test_descriptor_cut_flagged_exact_and_claimed(self):
        over = _clean_media_descriptor(_desc("x" * (CAP + 5)))
        self.assertEqual(len(over["caption"]), CAP)
        self.assertIs(over.get("caption_truncated"), True)
        exact = _clean_media_descriptor(_desc("y" * CAP))
        self.assertNotIn("caption_truncated", exact)
        kept = _clean_media_descriptor(over)
        self.assertIs(kept.get("caption_truncated"), True)
        claimed = _clean_media_descriptor(
            _desc("short", caption_truncated=True))
        self.assertNotIn("caption_truncated", claimed)

    def test_edit_rewrites_first_caption_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._adapter(tmp)
            entry = a.record_transcript(
                "you", "old secret caption",
                media=[_desc("old secret caption"),
                       {"id": "m2", "kind": "document",
                        "name": "notes.pdf", "caption": "",
                        "mime": "application/pdf"}])
            status, payload = a.edit_transcript_entry(
                entry["id"], "new public caption")
            self.assertEqual(status, 200, payload)
            edited = payload["entry"]
            self.assertEqual(
                edited["attachments"][0]["caption"],
                "new public caption")
            self.assertEqual(
                edited["media"]["caption"],
                "new public caption")
            self.assertEqual(
                edited["attachments"][1]["caption"], "")
            self.assertNotIn(
                "old secret",
                json.dumps(a.transcript()["entries"]))
            # Persisted reload keeps the new caption.
            b = self._adapter(tmp)
            reloaded = b.transcript()["entries"][0]
            self.assertEqual(
                reloaded["attachments"][0]["caption"],
                "new public caption")
            # Long edit: caption cut is flagged, text whole.
            status, payload = a.edit_transcript_entry(
                entry["id"], "z" * (CAP + 10))
            self.assertEqual(status, 200, payload)
            att = payload["entry"]["attachments"][0]
            self.assertEqual(len(att["caption"]), CAP)
            self.assertIs(
                att.get("caption_truncated"), True)
            self.assertEqual(
                len(payload["entry"]["text"]), CAP + 10)
            # Short re-edit clears the flag.
            status, payload = a.edit_transcript_entry(
                entry["id"], "short again")
            att = payload["entry"]["attachments"][0]
            self.assertEqual(att["caption"], "short again")
            self.assertNotIn("caption_truncated", att)

    def test_clean_entry_repairs_edited_stale_caption(self):
        repaired = _clean_transcript_entry({
            "id": "t-1", "role": "you", "edited": True,
            "text": "edited words",
            "attachments": [_desc("stale words")]})
        self.assertEqual(
            repaired["attachments"][0]["caption"],
            "edited words")
        # Unedited Devon caption is its own, untouched.
        devon = _clean_transcript_entry({
            "id": "t-2", "role": "devon",
            "text": "look [image: cat.png]",
            "attachments": [_desc("a cat")]})
        self.assertEqual(
            devon["attachments"][0]["caption"], "a cat")
        # Synthetic attachment-only text is not a caption.
        synth = _clean_transcript_entry({
            "id": "t-3", "role": "you", "edited": True,
            "text": "[image: cat.png]",
            "attachments": [_desc("stale words")]})
        self.assertEqual(
            synth["attachments"][0]["caption"], "")


@unittest.skipUnless(shutil.which("node"), "node required")
class CaptionCoherenceUiTests(unittest.TestCase):
    def _block(self, source, name):
        m = re.search(
            r"/\* " + name + r":start.*?/\* " +
            name + r":end \*/", source, re.S)
        self.assertIsNotNone(m, name)
        return m.group(0)

    def test_labels_export_and_repair_both_uis(self):
        names = ("message-copy", "transcript-export",
                 "import-preview", "voice-panel",
                 "medialabel", "lightbox")
        for name in names:
            self.assertEqual(
                self._block(JS, name),
                self._block(CONSOLE, name), name)
        deps = ("reply-quote", "pins", "saved", "remind",
                "reactions")
        variants = [
            [self._block(JS, n) for n in deps + names],
            [self._block(CONSOLE, n) for n in deps + names],
        ]
        for blocks in variants:
            self._run_ui(blocks)

    def _run_ui(self, blocks):
        script = """
const blocks = JSON.parse(require("fs").readFileSync(0, "utf8"));
const src = blocks.join("\\n");
const f = new Function(src +
  ";return {copyAttachments, exportAttachment," +
  " entryAttachmentList, buildTranscriptExport," +
  " transcriptExportMarkdown, parseTranscriptImport," +
  " buildVoicePanel, mediaNodeLabel, lightboxImages," +
  " lightboxCaption};")();
const stale = {role: "you", id: "t-1", seq: 1,
  edited: true, text: "new public caption",
  attachments: [{id: "m1", kind: "image",
    name: "cat.png", caption: "old secret caption",
    mime: "image/png"}]};
const longCap = "x".repeat(2005);
const longEntry = {role: "devon", id: "t-2", seq: 2,
  text: longCap,
  attachments: [{id: "m2", kind: "image",
    name: "dog.png", caption: longCap,
    mime: "image/png"}]};
const exp = f.buildTranscriptExport(
  [stale, longEntry], [], [], 0, "", [], [], null);
const imp = f.parseTranscriptImport(JSON.stringify({
  kind: "devon-transcript-export", version: 2,
  entries: [stale]}));
const voice = f.buildVoicePanel([{
  role: "you", id: "t-3", seq: 3, edited: true,
  text: "fresh voice words",
  attachments: [{id: "v1", kind: "audio", voice: true,
    name: "voice.ogg", caption: "stale voice words",
    mime: "audio/ogg"}]}], 0, "stale", "all", null);
const box = f.lightboxImages([stale, longEntry], null);
console.log(JSON.stringify({
  copy: f.copyAttachments(stale),
  list: f.entryAttachmentList(stale),
  expStale: exp.entries[0].attachments[0],
  expLong: exp.entries[1].attachments[0],
  md: f.transcriptExportMarkdown(exp),
  impAtt: imp.preview.entries[0].attachments[0],
  voiceTotal: voice.total,
  voiceItems: voice.items.length,
  mediaLabel: f.mediaNodeLabel(
    longEntry.attachments[0], longEntry, null),
  boxStale: box[0], boxLong: box[1],
  boxCaption: f.lightboxCaption(box[1]),
  claimed: f.exportAttachment({id: "m9", kind: "image",
    name: "a.png", caption: "short",
    caption_truncated: true}),
}));
"""
        proc = subprocess.run(
            ["node", "-e", script], input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertEqual(
            r["copy"][0]["caption"], "new public caption")
        self.assertEqual(
            r["list"][0]["caption"], "new public caption")
        self.assertEqual(
            r["expStale"]["caption"], "new public caption")
        self.assertNotIn("old secret", r["md"])
        self.assertIs(
            r["expLong"].get("caption_truncated"), True)
        self.assertIn("first 2000", r["md"])
        self.assertEqual(
            r["impAtt"]["caption"], "new public caption")
        self.assertEqual(r["voiceTotal"], 1)
        self.assertEqual(r["voiceItems"], 0)
        self.assertIn("first 2000", r["mediaLabel"])
        self.assertEqual(
            r["boxStale"]["caption"], "new public caption")
        self.assertIs(
            r["boxLong"].get("caption_truncated"), True)
        self.assertIn("first 2000", r["boxCaption"])
        self.assertNotIn("caption_truncated", r["claimed"])
