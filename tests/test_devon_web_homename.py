"""Devon web home/overview origin-device naming.

Before: every overview row named its origin device,
but the Home cards that tie the overviews together
were anonymous — counts and details never said which
of your devices the pending, marked, activity,
attachment, conversation or content items came
from, and searching Home by device name matched
nothing. Conversation and content overview rows
also carried the name only inside preview/search
text, with no deviceName field for Home to read.

After: each Home card appends a bounded origin
breakdown ("named origins in this overview:
My Phone x2, Desk x1") composed only from the
validated deviceName already on that overview's
rows, and Home search matches the device name.
Conversation rows (thread root/latest, quoted
reply, edited/deleted) and content rows (link,
code, media) now carry deviceName explicitly.
Claimed names never ride (only the label already
composed from the random tag via presence is read,
re-validated against the label grammar), junk
labels name none, raw tags never enter a card,
legacy rows read as before. Landed not live.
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


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class HomeNameTests(unittest.TestCase):
    def test_pure_both_uis(self):
        for marker in ("home-overview",
                       "conversation-overview",
                       "content-overview"):
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        names = ("reply-quote", "timestamps",
                 "pins", "saved", "remind",
                 "reactions", "transcript-export",
                 "thread", "threads-panel",
                 "edited-panel", "quoted-panel",
                 "rich-render", "links-panel",
                 "code-render", "code-panel",
                 "media-gallery", "placevisibility",
                 "conversation-overview",
                 "content-overview", "home-overview")
        blocks = [
            "\n".join(_extract(JS, m) for m in names),
            "\n".join(_extract(CONSOLE, m)
                      for m in names)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const p = new Function(block +
    "; return {home: buildHomeOverview," +
    " label: homeCardLabel," +
    " conv: buildConversationOverview," +
    " content: buildContentOverview};")();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "desk-tag-22", ui: "console",
     last_seen: now - 60, label: "Desk"}];
  const entries = [
    {id: "e1", role: "you", seq: 1, ts: now,
     text: "see https://example.com/a and `x`",
     sent_device: "phone-tag-1"},
    {id: "e2", role: "you", seq: 2, ts: now,
     text: "reply words", sent_device: "desk-tag-22",
     quote: {id: "e1", role: "you",
       text: "see link", device: "phone-tag-1"}},
    {id: "e3", role: "devon", seq: 3, ts: now,
     text: "devon words https://example.com/b",
     sent_device: "phone-tag-1"},
    {id: "e4", role: "you", seq: 4, ts: now,
     text: "edited words", edited: true,
     edited_device: "phone-tag-1",
     sent_device: "desk-tag-22"}];
  const conv = p.conv(entries, 0, "", "all",
    "UTC", presence);
  const content = p.content(entries, 0, "", "all",
    "UTC", presence);
  const parts = {
    pending: {counts: {scheduled: 1, reminder: 0,
        queued: 1, undelivered: 0}, overdue: 0,
      items: [{deviceName: "My Phone"},
        {deviceName: "My Phone"},
        {deviceName: "me@secretplace.example"},
        {deviceName: "<b>Desk</b>"},
        {device: "raw-tag-secret"}]},
    marks: {counts: {saved: 1, pinned: 1,
        reaction: 0}, distinct: 2, retained: 2,
      outside: 0,
      items: [{deviceName: "Desk"},
        {deviceName: "My Phone"}]},
    activity: {queued: 0, undelivered: 0,
      buckets: {today: {total: 1, you: 1, devon: 0}},
      items: [{deviceName: "My Phone"}]},
    attachments: {counts: {image: 1, audio: 0,
        video: 0, document: 0}, voice: 0,
      messages: 1, queued: 0, undelivered: 0,
      items: [{deviceName: "Desk"}]},
    conversation: conv,
    content: content};
  const all = p.home(parts, "", "all");
  const byPhone = p.home(parts, "my phone", "all");
  const byDesk = p.home(parts, "desk", "all");
  const legacy = p.home({pending: {counts: {},
    items: [{}, {deviceName: ""}]}}, "", "all");
  return {conv: conv, content: content, all: all,
    byPhone: byPhone.items.map(function (c) {
      return c.key; }),
    byDesk: byDesk.items.map(function (c) {
      return c.key; }),
    legacy: legacy,
    labels: all.items.map(p.label)};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(blocks),
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        blob = json.dumps(r["all"])
        self.assertNotIn("secretplace", blob)
        self.assertNotIn("raw-tag-secret", blob)
        self.assertNotIn("<b>Desk</b>", blob)
        cards = {c["key"]: c for c in r["all"]["items"]}
        self.assertIn(
            "named origins in this overview: "
            "My Phone ×2", cards["pending"]["detail"])
        self.assertIn("My Phone ×1",
                      cards["marks"]["detail"])
        self.assertIn("Desk ×1",
                      cards["marks"]["detail"])
        self.assertIn("My Phone ×1",
                      cards["activity"]["detail"])
        self.assertIn("Desk ×1",
                      cards["attachments"]["detail"])
        # Conversation/content rows carry deviceName
        # explicitly, composed from the tag only.
        conv_names = [row.get("deviceName", "")
                      for row in r["conv"]["items"]]
        self.assertIn("My Phone", conv_names)
        self.assertIn("Desk", conv_names)
        content_names = [row.get("deviceName", "")
                         for row in r["content"]["items"]]
        self.assertIn("My Phone", content_names)
        self.assertIn("My Phone",
                      cards["conversation"]["detail"])
        self.assertIn("My Phone",
                      cards["content"]["detail"])
        # Home search finds cards by device name.
        self.assertIn("pending", r["byPhone"])
        self.assertIn("marks", r["byPhone"])
        self.assertIn("attachments", r["byDesk"])
        self.assertNotIn("activity", r["byDesk"])
        # Legacy/unnamed rows read as before.
        legacy = {c["key"]: c
                  for c in r["legacy"]["items"]}
        self.assertNotIn("named origins",
                         legacy["pending"]["detail"])
        labels = "\n".join(r["labels"])
        self.assertIn("My Phone", labels)


if __name__ == "__main__":
    unittest.main()
