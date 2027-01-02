"""Devon web saved transcript entries.

Before: pins were the only keep — capped at 20 and always
shown, so a longer keep-for-later list had nowhere to live.
After: any synced entry (yours or Devon's) saves/unsaves
server-side as an entry id only (bounded at 200, honest cap
refusal, forged ids refuse, deleted entries cannot be newly
saved); saved snapshots ride every transcript sync rebuilt
from the current entry, newest saved first, behind a Saved
toggle panel in both UIs with jump-to-entry — so they sync
across devices, edited saved messages show current words
marked edited, and deleted/aged-out ones show no words,
never stale text. Clear-everywhere wipes saved; a
this-browser clear hides saved under its local floor.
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
from unittest import mock

from nomorals.api.server import (
    DEFAULT_PRINCIPAL, OWNER_PRINCIPAL, APIServer)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
SECRET = "saved-test-token"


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


class SavedHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, **kw)

        def handler(message):
            adapter.send(message.chat, "reply to " + message.text)

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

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

    def _save(self, adapter, entry_id, saved=True, **extra):
        return self._post(adapter, "/console/transcript/save",
                          {"id": entry_id, "saved": saved,
                           **extra})

    def test_save_both_roles_newest_first_syncs_unsaves(self):
        adapter = self._started()
        self._send(adapter, "keep this")
        # t-1 is yours, t-2 is Devon's reply — both savable.
        for entry_id in ("t-1", "t-2"):
            status, raw = self._save(adapter, entry_id)
            self.assertEqual(status, 200, raw)
            self.assertTrue(json.loads(raw)["saved"])
        saved = adapter.transcript()["saved"]
        # Newest saved first.
        self.assertEqual([p["id"] for p in saved], ["t-2", "t-1"])
        self.assertEqual(saved[0]["role"], "devon")
        self.assertEqual(saved[0]["text"], "reply to keep this")
        self.assertEqual(saved[1]["role"], "you")
        self.assertEqual(saved[1]["text"], "keep this")
        self.assertIn("saved_ts", saved[0])
        # A device syncing from any cursor still gets saved.
        self.assertEqual(
            adapter.transcript(after=99)["saved"], saved)
        # Re-save is idempotent and keeps order.
        status, raw = self._save(adapter, "t-1")
        self.assertEqual(status, 200, raw)
        self.assertTrue(json.loads(raw)["already_saved"])
        self.assertEqual(
            [p["id"] for p in adapter.transcript()["saved"]],
            ["t-2", "t-1"])
        # Pins are a separate list: saving pins nothing.
        self.assertEqual(adapter.transcript()["pins"], [])
        # Unsave one; re-unsave idempotent.
        status, raw = self._save(adapter, "t-2", saved=False)
        self.assertEqual(status, 200, raw)
        self.assertFalse(json.loads(raw)["saved"])
        self.assertEqual(
            [p["id"] for p in json.loads(raw)["saved_list"]],
            ["t-1"])
        status, raw = self._save(adapter, "t-2", saved=False)
        self.assertEqual(status, 200, raw)
        self.assertTrue(json.loads(raw)["already_unsaved"])

    def test_forged_invalid_deleted_and_cap_refusals(self):
        adapter = self._started()
        self._send(adapter, "one")
        self._send(adapter, "two")
        # Forged id refuses, nothing saved.
        status, raw = self._save(adapter, "t-999")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)["code"], "entry_unknown")
        status, raw = self._save(adapter, "t-999", saved=False)
        self.assertEqual(status, 404)
        # Bad id shape / non-bool saved / bad token refuse.
        status, raw = self._save(adapter, "bad id!")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (400, "invalid_entry_id"))
        status, raw = self._post(
            adapter, "/console/transcript/save",
            {"id": "t-1", "saved": "yes"})
        self.assertEqual((status, json.loads(raw)["code"]),
                         (400, "invalid_saved"))
        status, _raw = self._post(
            adapter, "/console/transcript/save",
            {"id": "t-1", "saved": True}, token="wrong")
        self.assertEqual(status, 403)
        # Credential in query refused even with a good header.
        status, raw = _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}"
            f"/console/transcript/save?token={SECRET}",
            {"id": "t-1", "saved": True},
            {"X-Console-Token": SECRET})
        self.assertEqual(status, 403)
        self.assertNotIn(SECRET, raw.decode())
        self.assertEqual(adapter.transcript()["saved"], [])
        # Client-claimed words never ride along.
        status, raw = self._save(
            adapter, "t-1", text="forged words", role="devon")
        self.assertEqual(status, 200, raw)
        item = json.loads(raw)["saved_list"][0]
        self.assertEqual(item["text"], "one")
        self.assertEqual(item["role"], "you")
        # Deleted entry cannot be newly saved.
        self._post(adapter, "/console/transcript/delete",
                   {"id": "t-3"})
        status, raw = self._save(adapter, "t-3")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (409, "entry_deleted"))
        # Cap refusal names the bound, evicts nothing.
        with mock.patch.object(web_mod, "_MAX_SAVED", 1):
            status, raw = self._save(adapter, "t-2")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (409, "saved_limit_reached"))
        self.assertIn("at most 1", json.loads(raw)["error"])
        self.assertEqual(
            [p["id"] for p in adapter.transcript()["saved"]],
            ["t-1"])

    def test_edited_deleted_aged_out_saved_never_stale(self):
        adapter = self._started()
        self._send(adapter, "frist draft")
        self._save(adapter, "t-1")
        # Edit: saved shows current words, marked edited.
        self._post(adapter, "/console/transcript/edit",
                   {"id": "t-1", "text": "first draft"})
        item = adapter.transcript()["saved"][0]
        self.assertEqual(item["text"], "first draft")
        self.assertTrue(item["edited"])
        # Delete: saved goes wordless, no stale text anywhere.
        self._post(adapter, "/console/transcript/delete",
                   {"id": "t-1"})
        item = adapter.transcript()["saved"][0]
        self.assertEqual(item["id"], "t-1")
        self.assertTrue(item["deleted"])
        self.assertNotIn("text", item)
        self.assertNotIn(
            "first draft",
            json.dumps(adapter.transcript()["saved"]))
        # Aged out: target trimmed from the retained window
        # becomes wordless unavailable; unsave still removes.
        self._send(adapter, "keep me")
        entries = adapter.transcript()["entries"]
        keep_id = entries[-2]["id"]
        self._save(adapter, keep_id)
        with mock.patch.object(
                web_mod, "_TRANSCRIPT_MAX_ENTRIES", 4):
            for i in range(4):
                self._send(adapter, f"filler {i}")
        saved = {p["id"]: p
                 for p in adapter.transcript()["saved"]}
        self.assertTrue(saved[keep_id]["unavailable"])
        self.assertNotIn("text", saved[keep_id])
        status, raw = self._save(adapter, keep_id, saved=False)
        self.assertEqual(status, 200, raw)
        self.assertNotIn(
            keep_id,
            [p["id"] for p in json.loads(raw)["saved_list"]])

    def test_persistence_restart_ids_only_and_clear_wipes(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            self._send(adapter, "survive restart")
            self._save(adapter, "t-2")
            adapter.stop()
            # On disk the saved store is ids only.
            disk = json.loads(
                (pathlib.Path(tmp) / "transcript.json")
                .read_text())
            self.assertEqual(len(disk["saved"]), 1)
            self.assertEqual(
                set(disk["saved"][0]),
                {"id", "seq", "saved_ts"})
            again = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET, transcript_dir=tmp)
            saved = again.transcript()["saved"]
            self.assertEqual([p["id"] for p in saved], ["t-2"])
            self.assertEqual(saved[0]["text"],
                             "reply to survive restart")
            # Clear-everywhere wipes saved with the entries.
            again.clear_transcript()
            self.assertEqual(again.transcript()["saved"], [])
            third = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET, transcript_dir=tmp)
            self.assertEqual(third.transcript()["saved"], [])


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
            types.SimpleNamespace(), token="api-token",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=SECRET)
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "seed", "session_id": "tab-1"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        status, payload = api.dispatch(
            "POST", "/console/transcript/save",
            {"id": "t-1", "saved": True,
             "text": "forged", "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            payload["saved_list"][0]["text"], "seed")
        status, payload = api.dispatch(
            "POST", "/console/transcript/save",
            {"id": "t-1", "saved": "yes"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_saved"))
        status, _payload = api.dispatch(
            "POST", "/console/transcript/save",
            {"id": "t-1", "saved": False}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(
            [p["id"] for p in adapter.transcript()["saved"]],
            ["t-1"])
        # Saved rides the bridge transcript read too.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {}, {"after": "0"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            [p["id"] for p in payload["saved"]], ["t-1"])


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
        block_app = self._extract(JS, "saved")
        block_con = self._extract(web_mod._CONSOLE_PAGE, "saved")
        self.assertEqual(block_app, block_con)
        script = block_app + """
const assert = require("assert");
assert.strictEqual(canSaveEntry({id:"t-1",role:"devon"}), true);
assert.strictEqual(canSaveEntry({id:"t-1",deleted:true}), false);
assert.strictEqual(canSaveEntry(
  {id:"t-1",undelivered:true}), false);
assert.strictEqual(canSaveEntry({id:"t-1",queued:true}), false);
assert.strictEqual(canSaveEntry({role:"you"}), false);
let saved = cleanSaved([
  {id:"t-2",role:"devon",text:"newer",seq:2,saved_ts:20},
  {id:"t-1",role:"you",text:"hello",seq:1,saved_ts:10},
  {id:"t-1",role:"you",text:"dupe",seq:1},
  {id:"t-3",deleted:true,seq:3},
  {id:"t-4",unavailable:true,seq:4},
  {id:"bad id!",role:"you",text:"x"},
  {id:"t-5",role:"mallory",text:"x"},
  {id:"t-6",role:"user",text:"",attachment_name:"a.png",seq:6},
  {id:"t-7",role:"you",text:"line one\\nline two",seq:7,
   edited:true,path:"/secret",token:"nope"},
]);
// Newest saved first (consol66: saved_ts,
// then seq descending, like the server).
assert.deepStrictEqual(saved.map(p => p.id),
  ["t-2","t-1","t-7","t-6","t-4","t-3"]);
assert.strictEqual(savedLabel(saved[1]), "Saved · you: hello");
assert.strictEqual(savedLabel(saved[5]),
  "Saved message was deleted.");
assert.strictEqual(savedLabel(saved[4]),
  "Saved message is no longer in the synced transcript.");
assert.strictEqual(savedLabel(saved[3]),
  "Saved · you: [a.png]");
assert.strictEqual(savedLabel(saved[2]),
  "Saved · you: line one line two (edited)");
assert.strictEqual("path" in saved[2], false);
assert.strictEqual("token" in saved[2], false);
assert.strictEqual(isSaved(saved, "t-3"), true);
assert.strictEqual(isSaved(saved, "t-9"), false);
assert.deepStrictEqual(
  visibleSaved(saved, 2).map(p => p.id),
  ["t-7","t-6","t-4","t-3"]);
assert.deepStrictEqual(
  visibleSaved(saved, 0).map(p => p.id),
  ["t-2","t-1","t-7","t-6","t-4","t-3"]);
assert.strictEqual(savedToggleLabel(3, false),
  "Saved (3) — show");
assert.strictEqual(savedToggleLabel(0, true),
  "Saved (0) — hide");
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("/console/transcript/save", source)
            self.assertIn("savedLabel(item", source)
            self.assertIn("visibleSaved(", source)
            self.assertIn("canSaveEntry", source)
            self.assertIn("renderSaved()", source)
            self.assertIn("savedToggleLabel(", source)
        self.assertIn("chat-saved-bar", JS)
        self.assertIn("chat-saved-toggle", JS)
        index = (ROOT / "web/vercel/index.html").read_text()
        self.assertIn("chat-saved-bar", index)
        self.assertIn("chat-saved-toggle", index)
        self.assertIn('id="savedbar"', web_mod._CONSOLE_PAGE)
        self.assertIn('id="savedtoggle"', web_mod._CONSOLE_PAGE)

    def test_console_page_script_parses(self):
        if not shutil.which("node"):
            self.skipTest("node unavailable")
        match = re.search(r"<script>(.*)</script>",
                          web_mod._CONSOLE_PAGE, re.S)
        self.assertIsNotNone(match)
        proc = subprocess.run(
            ["node", "-e",
             "new Function(require('fs').readFileSync(0, 'utf8'))"],
            input=match.group(1), capture_output=True, text=True,
            timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
