"""Devon web voice panel.

Before: voice notes and audio lived only as transcript
players, and inside the media gallery mixed with every
other kind whose audio rows only jump — no voice list,
no in-panel playback, no play state.

After: both UIs gain a Voice (n) panel over the retained
window listing voice notes and other audio with search,
voice/audio/mine/Devon's filter, in-panel Play (bytes
fetched with the owner header, expired answers in words),
shared audio speed, play state, and Jump to message.
Queued/undelivered/deleted/forged and at/under-floor
entries never list; descriptors only, smuggled bytes
never list. Identical pure logic both UIs;
textContent-only; no server change.
"""
import json
import pathlib
import re
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()


def _extract(source, marker):
    match = re.search(
        r"/\* " + marker + r":start.*?"
        r"/\* " + marker + r":end \*/", source, re.S)
    assert match, marker
    return match.group(0)


class VoicePanelLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "transcript-export") + "\n" +
            _extract(JS, "voice-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "transcript-export") + "\n" +
            _extract(web_mod._CONSOLE_PAGE,
                     "voice-panel")]
        self.assertEqual(
            _extract(JS, "voice-panel"),
            _extract(web_mod._CONSOLE_PAGE,
                     "voice-panel"))
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const entries = [
  {role: "devon", id: "e1", seq: 5, ts: 1700000000,
   text: "morning brief",
   attachments: [{id: "v1", kind: "audio", voice: true,
     name: "voice.ogg", caption: "Cat update",
     token: "SECRETTOKEN", data_b64: "SECRETBYTES"}]},
  {role: "user", id: "e2", seq: 6, ts: 1700000060,
   text: "",
   media: {id: "a1", kind: "audio", name: "song.mp3"}},
  {role: "devon", id: "e3", seq: 7,
   attachments: [{id: "i1", kind: "image",
     name: "dog.png"},
    {id: "v1", kind: "audio", voice: true,
     name: "dupe.ogg"}]},
  {role: "user", id: "e4", seq: 8, queued: true,
   attachments: [{id: "v2", kind: "audio",
     voice: true, name: "queued.ogg"}]},
  {role: "user", id: "e5", seq: 9, undelivered: true,
   attachments: [{id: "v3", kind: "audio",
     voice: true, name: "failed.ogg"}]},
  {role: "devon", id: "e6", seq: 10, deleted: true,
   text: "SECRETDELETEDWORDS",
   attachments: [{id: "v4", kind: "audio",
     voice: true, name: "gone.ogg"}]},
  {role: "stranger", id: "e7", seq: 11,
   attachments: [{id: "v5", kind: "audio",
     voice: true, name: "forged.ogg"}]},
  {role: "devon", id: "e8", seq: 3,
   attachments: [{id: "v6", kind: "audio",
     voice: true, name: "cleared.ogg"}]},
  {role: "you", id: "e9", seq: 12,
   attachments: [{id: "bad id!", kind: "audio",
     voice: true, name: "bad.ogg"},
    {id: "a2", kind: "audio", voice: "yes",
     name: "memo.m4a", caption: "zebra memo"}]}];
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildVoicePanel, voicePanelHeader," +
    " voiceItemLabel, voicePlayStateLabel};");
  const api = f();
  const all = api.buildVoicePanel(entries, 3, "", "all");
  const voice = api.buildVoicePanel(
    entries, 3, "", "voice");
  const audio = api.buildVoicePanel(
    entries, 3, "", "audio");
  const mine = api.buildVoicePanel(entries, 3, "", "you");
  const devon = api.buildVoicePanel(
    entries, 3, "", "devon");
  const cat = api.buildVoicePanel(entries, 3, "CAT", "all");
  const zebra = api.buildVoicePanel(
    entries, 3, "zebra", "all");
  const none = api.buildVoicePanel(
    entries, 3, "giraffe", "all");
  const junk = api.buildVoicePanel(
    entries, 3, "", "junk-filter");
  const empty = api.buildVoicePanel([], 0, "", "all");
  return {all, voice, audio, mine, devon, cat, zebra,
    none, junk, empty,
    header: api.voicePanelHeader(all),
    noneHeader: api.voicePanelHeader(none),
    emptyHeader: api.voicePanelHeader(empty),
    labels: all.items.map(api.voiceItemLabel),
    states: ["idle", "loading", "playing", "paused",
      "ended", "unavailable", "junk"]
      .map(api.voicePlayStateLabel)};
});
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = json.loads(proc.stdout)
        self.assertEqual(results[0], results[1])
        r = results[0]
        # Only real retained audio lists, once per media
        # id: image, duplicate, queued, undelivered,
        # deleted, forged, at-floor and bad-id never list;
        # voice:"yes" is other audio, not a voice note.
        self.assertEqual(r["all"]["total"], 3)
        self.assertEqual(r["all"]["voice"], 1)
        self.assertEqual(r["all"]["audio"], 2)
        self.assertEqual(
            [i["mediaId"] for i in r["all"]["items"]],
            ["v1", "a1", "a2"])
        self.assertEqual(
            [i["mediaId"] for i in r["voice"]["items"]],
            ["v1"])
        self.assertEqual(
            [i["mediaId"] for i in r["audio"]["items"]],
            ["a1", "a2"])
        self.assertEqual(
            [i["mediaId"] for i in r["mine"]["items"]],
            ["a1", "a2"])
        self.assertEqual(
            [i["mediaId"] for i in r["devon"]["items"]],
            ["v1"])
        self.assertEqual(r["junk"]["filter"], "all")
        self.assertEqual(len(r["junk"]["items"]), 3)
        blob = json.dumps(r["all"])
        self.assertNotIn("SECRETTOKEN", blob)
        self.assertNotIn("SECRETBYTES", blob)
        self.assertNotIn("SECRETDELETEDWORDS", blob)
        self.assertNotIn("data_b64", blob)
        # Search covers caption and entry words.
        self.assertEqual(
            [i["mediaId"] for i in r["cat"]["items"]],
            ["v1"])
        self.assertEqual(
            [i["mediaId"] for i in r["zebra"]["items"]],
            ["a2"])
        self.assertEqual(r["none"]["items"], [])
        self.assertIn("matches that search or filter",
                      r["noneHeader"])
        self.assertIn("retained window", r["header"])
        self.assertIn("owner header", r["header"])
        self.assertIn("expired", r["header"])
        self.assertIn("none in this window",
                      r["emptyHeader"])
        self.assertIn("voice · from Devon", r["labels"][0])
        self.assertIn("Cat update", r["labels"][0])
        self.assertIn("audio · from you", r["labels"][1])
        self.assertIn("send time not recorded",
                      r["labels"][2])
        self.assertEqual(r["states"], [
            "Not played yet", "Loading audio…", "Playing",
            "Paused", "Finished — play again",
            "Audio unavailable", "Not played yet"])


class VoicePanelWiringTests(unittest.TestCase):
    def test_both_uis_wired(self):
        for needle in ('id="chat-voice-toggle"',
                       'id="chat-voice-bar"',
                       'id="chat-voice-search"',
                       'id="chat-voice-filter"',
                       'id="chat-voice-list"',
                       'id="chat-voice-close"'):
            self.assertIn(needle, HTML)
        for needle in ("renderVoicePanel",
                       "buildVoicePanel(chatTranscript,",
                       "voicePanelHeader(panel)",
                       "voiceItemLabel(row)",
                       "voicePlayStateLabel(",
                       "jumpToVoiceRow(r)",
                       '"Jump to message"',
                       '"Play"',
                       "d.id === row.mediaId",
                       "chatVoiceSignature",
                       "wireAudioPlayer(player)",
                       'apiBlob("/console/media?id="'):
            self.assertIn(needle, JS)
        page = web_mod._CONSOLE_PAGE
        for needle in ('id="voicetoggle"',
                       'id="voicebar"',
                       'id="voicesearch"',
                       'id="voicefilter"',
                       'id="voicelist"',
                       'id="voiceclose"',
                       "renderVoicePanel",
                       "buildVoicePanel(transcript,",
                       "voicePanelHeader(panel)",
                       "voiceItemLabel(row)",
                       "voicePlayStateLabel(",
                       "jumpToVoiceRow(r)",
                       '"Jump to message"',
                       '"Play"',
                       "d.id===row.mediaId",
                       "voiceSignature",
                       "wireAudioPlayer(player)",
                       '"/console/media?id="'):
            self.assertIn(needle, page)
        self.assertNotIn('voicelist").innerHTML', page)
        self.assertNotIn('chat-voice-list").innerHTML', JS)
