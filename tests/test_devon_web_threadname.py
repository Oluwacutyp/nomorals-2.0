"""Devon web thread-row origin-device naming.

Before: sent/edited/deleted/saved/pinned/scheduled/
reaction/draft/quoted rows named their origin device,
but reply-thread rows were anonymous - the thread view
and Threads panel never composed the entry's sending
tag, and Threads search could not find a thread by
device name. After: both UIs compose the owner-chosen
label already synced with presence for owner entries
only; claimed names never ride (only the random tag
already on the entry is read), junk tags/labels name
none, Devon/deleted/missing rows name none, legacy
rows read as before, Conversation inherits it.
Landed not live.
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


class ThreadNameTests(unittest.TestCase):
    def test_pure_thread_both_uis(self):
        for marker in ("thread", "threads-panel",
                       "conversation-overview"):
            self.assertEqual(_extract(JS, marker),
                             _extract(CONSOLE, marker),
                             marker)
        names = ("reply-quote", "placevisibility",
                 "timestamps", "thread", "threads-panel",
                 "quoted-panel", "edited-panel",
                 "conversation-overview")
        blocks = [
            "\n".join(_extract(JS, m) for m in names),
            "\n".join(_extract(CONSOLE, m) for m in names)]
        script = r"""
const blocks = JSON.parse(require("fs")
  .readFileSync(0, "utf8"));
const out = blocks.map(function (block) {
  const fn = new Function(block +
    "; return {buildThread: buildThread," +
    " threadLabel: threadLabel," +
    " panel: buildThreadsPanel," +
    " item: threadItemLabel," +
    " convo: buildConversationOverview};");
  const p = fn();
  const now = 1700000000;
  const presence = [
    {device: "phone-tag-1", ui: "web",
     last_seen: now - 30, label: "My Phone"},
    {device: "tablet-tag-3", ui: "console",
     last_seen: now - 90,
     label: "me@secretplace.example"}];
  const quote = {id: "t-1", role: "you",
    text: "ship it", device: "phone-tag-1"};
  const entries = [
    {id: "t-1", role: "you", text: "ship it",
     ts: now, seq: 1, sent_device: "phone-tag-1",
     name: "Claimed Name"},
    {id: "t-2", role: "you", text: "on it",
     ts: now, seq: 2, sent_device: "phone-tag-1",
     quote: quote},
    {id: "t-3", role: "devon", text: "ok",
     ts: now, seq: 3, sent_device: "phone-tag-1",
     quote: {id: "t-2", role: "you", text: "on it",
       device: "phone-tag-1"}},
    {id: "t-4", role: "you", text: "legacy",
     ts: now, seq: 4,
     quote: {id: "t-3", role: "devon", text: "ok"}},
    {id: "t-5", role: "you", text: "junk",
     ts: now, seq: 5,
     sent_device: "me@secretplace.example",
     quote: {id: "t-4", role: "you", text: "legacy"}},
    {id: "t-6", role: "you", text: "gone",
     ts: now, seq: 6, deleted: true,
     sent_device: "phone-tag-1",
     quote: {id: "t-5", role: "you", text: "junk"}}];
  const thread = p.buildThread(entries, "t-3",
    presence);
  const labels = thread.items.map(p.threadLabel);
  const panel = p.panel(entries, 0, "my phone",
    "UTC", presence);
  const all = p.panel(entries, 0, "", "UTC",
    presence);
  const convo = p.convo(entries, 0, "my phone",
    "thread", "UTC", presence);
  return {
    labels: labels,
    legacyLabel: p.threadLabel(
      p.buildThread(entries, "t-4", presence)
        .items.filter(function (i) {
          return i.relation === "focus";
        })[0]),
    junkLabel: p.threadLabel(
      p.buildThread(entries, "t-5", presence)
        .items.filter(function (i) {
          return i.relation === "focus";
        })[0]),
    deletedLabel: p.threadLabel(
      p.buildThread(entries, "t-6", presence)
        .items.filter(function (i) {
          return i.relation === "focus";
        })[0]),
    searchMatching: panel.matching,
    panelLabel: all.threads.length
      ? p.item(all.threads[0]) : "",
    missingLabel: p.threadLabel(p.buildThread(
      [{id: "x-1", role: "you", text: "reply",
        ts: now, seq: 1, sent_device: "phone-tag-1",
        quote: {id: "x-0", role: "you",
          text: "hidden words",
          device: "phone-tag-1"}}],
      "x-1", presence).items[0]),
    junkNameLabel: p.threadLabel(p.buildThread(
      [{id: "y-1", role: "you", text: "hi",
        ts: now, seq: 1,
        sent_device: "tablet-tag-3"}],
      "y-1", presence).items[0]),
    convoPreviews: convo.items.map(function (r) {
      return r.preview;
    })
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
        self.assertNotIn("secretplace", json.dumps(web))
        self.assertNotIn("Claimed", json.dumps(web))
        self.assertIn("you (sent on My Phone): ship it",
                      web["labels"][0])
        self.assertIn("you (sent on My Phone): on it",
                      web["labels"][1])
        self.assertIn("Devon: ok", web["labels"][2])
        self.assertNotIn("sent on", web["labels"][2])
        self.assertNotIn("sent on", web["legacyLabel"])
        self.assertNotIn("sent on", web["junkLabel"])
        self.assertEqual(web["deletedLabel"].strip(
            "↳ ● "), "This message was deleted.")
        self.assertNotIn("sent on", web["missingLabel"])
        self.assertNotIn("hidden", web["missingLabel"])
        self.assertNotIn("sent on", web["junkNameLabel"])
        self.assertEqual(web["searchMatching"], 1)
        self.assertIn("You (sent on My Phone)",
                      web["panelLabel"])
        self.assertTrue(any(
            "sent on My Phone" in preview
            for preview in web["convoPreviews"]))

    def test_wiring_both_uis(self):
        self.assertIn(
            "buildThread(transcript,entry.id,"
            "presenceSynced)", CONSOLE)
        self.assertIn(
            'search?search.value:"",tzName,'
            "presenceSynced)", CONSOLE)
        self.assertIn(
            "openThread(te||{id:threadDeepLinkId},true)",
            CONSOLE)
        self.assertIn(
            "buildThread(chatTranscript, entry.id,",
            JS)
        self.assertIn("chatTimezone, presenceSynced)",
                      JS)
        self.assertIn(
            "openThread(te || { id: threadDeepLinkId },"
            " true)", JS)


if __name__ == "__main__":
    unittest.main()
