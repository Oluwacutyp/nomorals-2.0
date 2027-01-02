"""Devon web interrupted-send recovery (audit13).

Before: a send in flight persisted its local entry with no
id, no client_id and no queued/undelivered mark. Reloading
or closing the tab before the answer left that entry
indistinguishable from pre-sync legacy history, so the next
sync imported it into the synced transcript as if delivered
— Devon may never have received it (false delivery on every
device), or had received it and the import duplicated it
under a fresh id. The exactly-once client_id was minted
only after the entry was already persisted.

After: the entry persists as ``sending`` with its
client_id (and lost-file descriptors when attachments ride)
before anything is prepared or posted. Legacy import never
touches a sending/client_id entry. On boot an interrupted
send recovers honestly: plain text re-queues under the
same client_id (the server dedupes, so Devon gets it
exactly once whether or not the first attempt landed);
an attachment send lands undelivered naming its lost
files, never resent as label words. Resending an
undelivered entry reuses its client_id for the same
exactly-once reason.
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


class SendingRecoveryLogicTests(unittest.TestCase):
    def test_pure_logic_both_uis(self):
        blocks = [
            _extract(JS, "sending-recovery"),
            _extract(CONSOLE, "sending-recovery")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {cleanSendingFiles, isSendingOwn," +
    " sendingRecoveryPlan, isLegacyImportable};");
  const api = f();
  return {
    text: api.sendingRecoveryPlan(
      {role: "user", text: "ship it", sending: true,
       client_id: "c-abc123",
       quote: {id: "e-1", role: "devon", text: "hi"}}),
    attach: api.sendingRecoveryPlan(
      {role: "you", text: "caption words", sending: true,
       client_id: "c-def456",
       lost_files: [{name: "cat.png", mime: "image/png",
                     voice: false, data_b64: "SECRET"}]}),
    delivered: api.sendingRecoveryPlan(
      {role: "you", text: "done", sending: true,
       client_id: "c-abc123", id: "t-9", seq: 9}),
    queued: api.sendingRecoveryPlan(
      {role: "you", text: "q", sending: true, queued: true,
       client_id: "c-abc123"}),
    devon: api.sendingRecoveryPlan(
      {role: "devon", text: "reply", sending: true,
       client_id: "c-abc123"}),
    forged: api.sendingRecoveryPlan(
      {role: "you", text: "x", sending: true,
       client_id: "bad id!"}),
    legacy: [
      api.isLegacyImportable({role: "you", text: "old"}),
      api.isLegacyImportable({role: "you", text: "s",
        sending: true, client_id: "c-abc123"}),
      api.isLegacyImportable({role: "you", text: "u",
        undelivered: true, client_id: "c-abc123"}),
      api.isLegacyImportable({role: "you", text: "q",
        queued: true, client_id: "c-abc123"}),
      api.isLegacyImportable({role: "you", text: "d",
        id: "t-1", seq: 1})],
    files: api.cleanSendingFiles(
      [{name: "a.png", mime: "image/png", voice: true,
        data_b64: "SECRET"}, "junk", null,
       {name: "b".repeat(300), mime: "m".repeat(200)}]),
  };
});
console.log(JSON.stringify(out));
"""
        raw = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)
        for got in json.loads(raw.stdout):
            self.assertEqual(got["text"]["action"], "queue")
            self.assertEqual(got["text"]["client_id"],
                             "c-abc123")
            self.assertEqual(got["text"]["text"], "ship it")
            self.assertEqual(got["text"]["reply_to"], "e-1")
            self.assertEqual(got["attach"]["action"],
                             "undelivered")
            self.assertEqual(
                got["attach"]["lost_files"],
                [{"name": "cat.png", "mime": "image/png",
                  "voice": False}])
            self.assertEqual(got["delivered"]["action"],
                             "none")
            self.assertEqual(got["queued"]["action"], "none")
            self.assertEqual(got["devon"]["action"], "none")
            self.assertEqual(got["forged"]["action"], "none")
            self.assertEqual(got["legacy"],
                             [True, False, False, False,
                              False])
            self.assertEqual(len(got["files"]), 2)
            self.assertEqual(got["files"][0],
                             {"name": "a.png",
                              "mime": "image/png",
                              "voice": True})
            self.assertEqual(len(got["files"][1]["name"]),
                             200)
            self.assertEqual(len(got["files"][1]["mime"]),
                             100)
            self.assertNotIn("SECRET", json.dumps(got))

    def test_undelivered_panel_names_lost_files(self):
        blocks = [
            _extract(JS, "sending-recovery") + "\n" +
            _extract(JS, "undelivered-panel"),
            _extract(CONSOLE, "sending-recovery") + "\n" +
            _extract(CONSOLE, "undelivered-panel")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {buildUndeliveredPanel," +
    " undeliveredMetadata};");
  const api = f();
  const entry = {role: "you", text: "caption words",
    undelivered: true, client_id: "c-def456",
    lost_files: [{name: "cat.png", mime: "image/png",
                  voice: false}]};
  return {panel: api.buildUndeliveredPanel([entry], ""),
          meta: api.undeliveredMetadata(entry, "")};
});
console.log(JSON.stringify(out));
"""
        raw = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)
        for got in json.loads(raw.stdout):
            row = got["panel"]["items"][0]
            self.assertEqual(row["attachments"], ["cat.png"])
            self.assertFalse(row["resendable"])
            self.assertEqual(
                got["meta"]["attachments"],
                [{"name": "cat.png", "mime": "image/png",
                  "voice": False}])

    def test_stamp_names_sending(self):
        blocks = [
            _extract(JS, "timestamps"),
            _extract(CONSOLE, "timestamps")]
        self.assertEqual(blocks[0], blocks[1])
        script = r"""
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map((block) => {
  const f = new Function(block +
    "; return {entryStamp};");
  return f().entryStamp(
    {ts: 1700000000, sending: true}, "UTC", "Desk");
});
console.log(JSON.stringify(out));
"""
        raw = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(raw.returncode, 0, raw.stderr)
        for got in json.loads(raw.stdout):
            self.assertTrue(
                got["text"].startswith("Sending"),
                got)
            self.assertNotIn("sent on", got["text"])

    def test_both_uis_wire_recovery(self):
        # Web UI: client_id minted and the sending entry
        # persisted before prepare/POST; recovery runs at
        # boot; legacy import and resend honour the id.
        send = JS.split("function sendChat", 1)[1][:4000]
        self.assertLess(send.index("mintClientId()"),
                        send.index("chatAdd("))
        self.assertIn("sending: true", send)
        self.assertIn("client_id: clientId", send)
        self.assertIn("recoverSending()", JS)
        legacy = JS.split(
            "function importLegacyTranscript", 1)[1][:600]
        self.assertIn("isLegacyImportable", legacy)
        resend = JS.split(
            "function resendUndelivered", 1)[1][:1200]
        self.assertIn("entry.client_id", resend)
        clean = JS.split(
            "function cleanChatEntry", 1)[1][:30000]
        self.assertIn("sending", clean)
        self.assertIn("lost_files", clean)
        # Console UI: same wiring in its own shapes.
        submit = CONSOLE.split(
            'document.getElementById("f").onsubmit',
            1)[1][:6000]
        self.assertLess(submit.index("mintClientId()"),
                        submit.index('add("you"'))
        self.assertIn("sending:true", submit)
        self.assertIn("client_id:clientId", submit)
        self.assertIn("recoverSending()", CONSOLE)
        legacy_c = CONSOLE.split(
            "function importLegacy()", 1)[1][:600]
        self.assertIn("isLegacyImportable", legacy_c)
        resend_c = CONSOLE.split(
            "function resendUndelivered", 1)[1][:1200]
        self.assertIn("entry.client_id", resend_c)
        clean_c = CONSOLE.split(
            "function cleanEntry(r)", 1)[1][:30000]
        self.assertIn("sending", clean_c)
        self.assertIn("lost_files", clean_c)


if __name__ == "__main__":
    unittest.main()
