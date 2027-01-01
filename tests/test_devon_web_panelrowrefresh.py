"""Devon web voice/video panel row refresh (audit67).

Before: the voice and video panels guard their list rebuild
with a signature of query|filter|mediaId:deviceName so a
transcript rebuild never kills a playing player. But the
signature ignores everything else the row shows and uses:
the entry index behind "Jump to message", the caption /
name / preview / time in the label, and the header total.
Deleting or trimming a message before a voice note, or an
edit sync changing its caption or words, left the open
panel with the same signature -- Jump then read the stale
index and claimed the note was "no longer in this
browser's retained window" while it sat in the transcript,
the label kept the old words, and a filtered-out new item
never moved the header total.

After: a signature-equal render refreshes the kept rows in
place (index and label fields via a pure identical
panelRowRefreshPlan, header re-set) without rebuilding the
list, so playback survives and Jump/labels/header stay
true. A row set that does not line up by mediaId never
refreshes in place; the normal rebuild handles it.
"""
import json
import pathlib
import subprocess
import unittest

from nomorals.social.chat import web as web_mod

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
CONSOLE = web_mod._CONSOLE_PAGE


def _slice(source, start, end):
    i = source.index(start)
    j = source.index(end, i)
    return source[i:j]


def _block(source):
    return _slice(source, "/* panelrow:start",
                  "/* panelrow:end */")


class PanelRowRefreshTests(unittest.TestCase):
    def test_pure_plan_identical_and_true(self):
        block = _block(JS)
        self.assertEqual(block, _block(CONSOLE))
        script = block + """
var oldRows=[{mediaId:"a1",index:5,caption:"old",
  preview:"before",name:"n.ogg",sender:"you",
  deviceName:"phone",ts:100,voice:true,mime:""},
 {mediaId:"b2",index:9,caption:"",preview:"",
  name:"v.mp4",sender:"Devon",deviceName:"",ts:200,
  voice:false,mime:"video/mp4"}];
var shifted=[{mediaId:"a1",index:3,caption:"new",
  preview:"after",name:"n.ogg",sender:"you",
  deviceName:"phone",ts:100,voice:true,mime:""},
 {mediaId:"b2",index:7,caption:"cap",preview:"words",
  name:"v.mp4",sender:"Devon",deviceName:"",ts:200,
  voice:false,mime:"video/mp4"}];
console.log(JSON.stringify({
  plan: panelRowRefreshPlan(oldRows, shifted),
  mismatch: panelRowRefreshPlan(oldRows,
    [shifted[1], shifted[0]]),
  shorter: panelRowRefreshPlan(oldRows, [shifted[0]]),
  junk: panelRowRefreshPlan(null, shifted),
  junkRow: panelRowRefreshPlan([null], [shifted[0]]),
  empty: panelRowRefreshPlan([], [])
}));"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        self.assertEqual(got["plan"][0]["at"], 0)
        self.assertEqual(got["plan"][0]["index"], 3)
        self.assertEqual(got["plan"][0]["caption"], "new")
        self.assertEqual(got["plan"][0]["preview"], "after")
        self.assertEqual(got["plan"][1]["index"], 7)
        self.assertEqual(got["plan"][1]["mime"],
                         "video/mp4")
        self.assertIsNone(got["mismatch"])
        self.assertIsNone(got["shorter"])
        self.assertIsNone(got["junk"])
        self.assertIsNone(got["junkRow"])
        self.assertEqual(got["empty"], [])

    def test_signature_equal_refreshes_in_place_both_uis(self):
        cases = (
            (JS, "web", "function renderVoicePanel()",
             "function renderDocumentsPanel()",
             "chatVoiceSignature", "chatVoiceRows",
             "chat-voice-head", "voicePanelHeader(panel)",
             "data-voice-label", "voiceItemLabel"),
            (JS, "web", "function renderVideoPanel()",
             "chatVideoToggle",
             "chatVideoSignature", "chatVideoRows",
             "chat-video-head", "videoPanelHeader(panel)",
             "data-video-label", "videoItemLabel"),
            (CONSOLE, "console", "function renderVoicePanel(){",
             "function renderDocumentsPanel(){",
             "voiceSignature", "voiceRows",
             "voicehead", "voicePanelHeader(panel)",
             "data-voice-label", "voiceItemLabel"),
            (CONSOLE, "console", "function renderVideoPanel(){",
             "videoToggle",
             "videoSignature", "videoRows",
             "videohead", "videoPanelHeader(panel)",
             "data-video-label", "videoItemLabel"),
        )
        for (source, name, start, end, sig, rows, head,
             header, label_attr, label_fn) in cases:
            body = _slice(source, start, end)
            self.assertIn("panelRowRefreshPlan", body, name)
            self.assertIn(rows, body, name)
            self.assertIn(label_attr, body, name)
            # Header is re-set on the signature-equal path,
            # before the early return that keeps the player.
            eq = body.index("panelRowRefreshPlan")
            window = body[max(0, eq - 500):eq + 1400]
            self.assertIn(sig, window, name)
            self.assertIn(head, window, name)
            self.assertIn(header, window, name)
            self.assertIn(label_fn, window, name)


if __name__ == "__main__":
    unittest.main()
