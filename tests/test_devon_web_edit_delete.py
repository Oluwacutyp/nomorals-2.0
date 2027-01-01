"""Devon web edit/delete own transcript entries.

Before: synced entries were immutable in both UIs — a typo or a
message sent to the shared record could only be cleared wholesale.
After: your own entries edit (marked edited) or delete
(tombstone) server-side with ownership re-checked by role;
changes ride transcript sync as updates past other devices'
cursors; quote snapshots of edited/deleted targets rewrite
honestly; forged ids, Devon's entries and deleted-entry edits
refuse in words; clear-everywhere wipes entries and updates.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import types
import time
import unittest
import urllib.error
import urllib.request

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
SECRET = "edit-delete-secret"


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class EditDeleteHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, **kw)
        seen = []

        def handler(message):
            seen.append(message)
            adapter.send(message.chat, "reply to " + message.text)

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter, seen

    def _post(self, adapter, path, body, token=SECRET):
        return _http("POST",
                     f"http://127.0.0.1:{adapter.port}{path}",
                     body, {"X-Console-Token": token})

    def _send(self, adapter, text, **extra):
        status, raw = self._post(
            adapter, "/console/message",
            {"text": text, "session_id": "tab-1", **extra})
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def test_edit_own_entry_syncs_past_cursor_and_marks(self):
        adapter, _seen = self._started()
        self._send(adapter, "frist question")
        cursor = adapter.transcript()["latest_seq"]
        status, raw = self._post(
            adapter, "/console/transcript/edit",
            {"id": "t-1", "text": "first question"})
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertEqual(payload["entry"]["text"],
                         "first question")
        self.assertTrue(payload["entry"]["edited"])
        self.assertEqual(payload["entry"]["seq"], 1)
        # A device already past the original seq sees the update.
        delta = adapter.transcript(after=cursor)
        self.assertEqual(delta["entries"], [])
        self.assertEqual(len(delta["updates"]), 1)
        self.assertEqual(delta["updates"][0]["kind"], "edit")
        self.assertEqual(
            delta["updates"][0]["entry"]["text"],
            "first question")
        self.assertGreater(delta["latest_seq"], cursor)

    def test_delete_tombstone_quote_rewrite_and_reply_refusal(self):
        adapter, _seen = self._started()
        self._send(adapter, "secret plan")
        # Quote own entry, then delete the target.
        self._send(adapter, "about that", reply_to="t-1")
        status, raw = self._post(
            adapter, "/console/transcript/delete", {"id": "t-1"})
        self.assertEqual(status, 200, raw)
        entry = json.loads(raw)["entry"]
        self.assertTrue(entry["deleted"])
        self.assertEqual(entry["text"], "")
        self.assertNotIn("media", entry)
        entries = {e["id"]: e
                   for e in adapter.transcript()["entries"]}
        # Devon's own reply echo is Devon's entry, not ours to
        # rewrite; the tombstone + quote carry no words.
        self.assertNotIn("secret plan", json.dumps(
            [entries["t-1"]] +
            [e for e in entries.values() if e.get("quote")]))
        quoting = [e for e in entries.values()
                   if e.get("quote")]
        self.assertEqual(quoting[0]["quote"],
                         {"id": "t-1", "deleted": True})
        # Replying to the tombstone refuses whole.
        status, raw = self._post(
            adapter, "/console/message",
            {"text": "again", "session_id": "tab-1",
             "reply_to": "t-1"})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"],
                         "reply_target_deleted")
        # Edit of deleted refuses; re-delete is idempotent.
        status, raw = self._post(
            adapter, "/console/transcript/edit",
            {"id": "t-1", "text": "back"})
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(raw)["code"],
                         "entry_deleted")
        status, raw = self._post(
            adapter, "/console/transcript/delete", {"id": "t-1"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw)["already_deleted"])

    def test_ownership_forgery_and_validation_refusals(self):
        adapter, _seen = self._started()
        self._send(adapter, "hello")  # t-1 you, t-2 devon
        for path, body, want, code in [
            ("/console/transcript/edit",
             {"id": "t-2", "text": "hacked"}, 403,
             "not_own_entry"),
            ("/console/transcript/delete",
             {"id": "t-2"}, 403, "not_own_entry"),
            ("/console/transcript/edit",
             {"id": "t-999", "text": "x"}, 404,
             "entry_unknown"),
            ("/console/transcript/delete",
             {"id": "forged!!"}, 400, "invalid_entry_id"),
            ("/console/transcript/edit",
             {"id": "t-1", "text": "  "}, 400,
             "text_required"),
        ]:
            status, raw = self._post(adapter, path, body)
            self.assertEqual(status, want, (path, raw))
            self.assertEqual(json.loads(raw)["code"], code)
        status, _raw = self._post(
            adapter, "/console/transcript/delete",
            {"id": "t-1"}, token="wrong")
        self.assertEqual(status, 403)
        # Nothing changed.
        texts = [e["text"]
                 for e in adapter.transcript()["entries"]]
        self.assertEqual(texts, ["hello", "reply to hello"])
        self.assertEqual(adapter.transcript()["updates"], [])

    def test_edited_quote_snapshot_current_and_marked(self):
        adapter, _seen = self._started()
        self._send(adapter, "old words")
        self._send(adapter, "quoting", reply_to="t-1")
        self._post(adapter, "/console/transcript/edit",
                   {"id": "t-1", "text": "new words"})
        quoting = [e for e in adapter.transcript()["entries"]
                   if e.get("quote")][0]
        self.assertEqual(quoting["quote"]["text"], "new words")
        self.assertTrue(quoting["quote"]["edited"])
        self.assertNotIn("old words", json.dumps(quoting))

    def test_persistence_restart_and_clear_epoch(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter, _ = self._started(transcript_dir=tmp)
            self._send(adapter, "keep me")
            self._send(adapter, "remove me")
            self._post(adapter, "/console/transcript/edit",
                       {"id": "t-1", "text": "keep me edited"})
            self._post(adapter, "/console/transcript/delete",
                       {"id": "t-3"})
            adapter.stop()
            again = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET, transcript_dir=tmp)
            snap = again.transcript()
            by_id = {e["id"]: e for e in snap["entries"]}
            self.assertEqual(by_id["t-1"]["text"],
                             "keep me edited")
            self.assertTrue(by_id["t-1"]["edited"])
            self.assertTrue(by_id["t-3"]["deleted"])
            self.assertEqual(len(snap["updates"]), 2)
            cleared = again.clear_transcript()
            self.assertEqual(again.transcript()["entries"], [])
            self.assertEqual(again.transcript()["updates"], [])
            self.assertGreater(cleared["epoch"], snap["epoch"])

    def test_import_cannot_tombstone(self):
        adapter, _ = self._started()
        result = adapter.import_transcript([
            {"id": "c-1", "role": "you", "text": "",
             "deleted": True},
            {"id": "c-2", "role": "you", "text": "real",
             "edited": True},
        ])
        self.assertEqual(result["imported"], 1)
        self.assertEqual(result["skipped"], 1)
        entries = adapter.transcript()["entries"]
        self.assertEqual(entries[0]["id"], "c-2")
        self.assertTrue(entries[0]["edited"])


class BridgeTests(unittest.TestCase):
    def test_bridge_owner_only_and_known_fields(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET)
        self.assertTrue(adapter.start(
            lambda m: adapter.send(m.chat, "ok")))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        api = APIServer(
            types.SimpleNamespace(), token="owner-tok",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=SECRET)
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "seed", "session_id": "tab-1"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        status, payload = api.dispatch(
            "POST", "/console/transcript/edit",
            {"id": "t-1", "text": "fixed",
             "person_id": "forged", "role": "devon"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["entry"]["text"], "fixed")
        self.assertTrue(payload["entry"]["edited"])
        status, payload = api.dispatch(
            "POST", "/console/transcript/delete",
            {"id": "bad id!"}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_entry_id"))
        status, _payload = api.dispatch(
            "POST", "/console/transcript/delete",
            {"id": "t-1"}, {}, principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertFalse(
            adapter.transcript()["entries"][0].get("deleted"))


class UiLogicTests(unittest.TestCase):
    def _extract(self, source, marker):
        m = re.search(
            r"/\* " + marker + r":start.*?/\* " + marker +
            r":end \*/", source, re.S)
        self.assertIsNotNone(m, marker)
        return m.group(0)

    def test_pure_logic_both_uis_identical_and_node(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        console = web_mod._CONSOLE_PAGE
        block_app = self._extract(JS, "edit-delete")
        block_con = self._extract(console, "edit-delete")
        self.assertEqual(block_app, block_con)
        script = block_app + """
const assert = require("assert");
assert.strictEqual(canEditEntry({id:"t-1",role:"you"}), true);
assert.strictEqual(canEditEntry({id:"t-1",role:"user"}), true);
assert.strictEqual(canEditEntry({id:"t-2",role:"devon"}), false);
assert.strictEqual(canEditEntry(
  {id:"t-1",role:"you",deleted:true}), false);
assert.strictEqual(canDeleteEntry(
  {id:"t-1",role:"you",undelivered:true}), false);
assert.strictEqual(canEditEntry({role:"you"}), false);
let list = [{id:"t-1",seq:1,text:"a"},{id:"t-2",seq:2,text:"b"}];
list = applyTranscriptUpdate(list,
  {id:"t-1",seq:1,text:"",deleted:true});
assert.strictEqual(list.length, 2);
assert.strictEqual(list[0].deleted, true);
list = applyTranscriptUpdate(list,
  {id:"t-9",seq:9,text:"late"});
assert.strictEqual(list[2].id, "t-9");
assert.strictEqual(deletedEntryText(),
  "This message was deleted.");
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("/console/transcript/edit", source)
            self.assertIn("/console/transcript/delete", source)
            self.assertIn("deletedEntryText()", source)
            self.assertIn("(edited)", source)
            self.assertIn("applyTranscriptUpdate", source)


if __name__ == "__main__":
    unittest.main()
