"""Devon web pinned transcript entries.

Before: no way to keep an important message findable in either
web UI — search or scroll only. After: any synced entry (yours
or Devon's) pins/unpins server-side as an entry id only
(bounded, honest cap refusal, forged ids refuse, deleted
entries cannot be newly pinned); pins ride every transcript
sync as snapshots rebuilt from the current entry, so they sync
across devices, edited pins show current words marked edited,
and deleted/aged-out pins show no words — never stale text.
Clear-everywhere wipes pins; a this-browser clear hides pins
under its local floor.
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
SECRET = "pin-secret"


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


class PinHttpTests(unittest.TestCase):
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

    def _pin(self, adapter, entry_id, pinned=True, **extra):
        return self._post(adapter, "/console/transcript/pin",
                          {"id": entry_id, "pinned": pinned,
                           **extra})

    def test_pin_both_roles_syncs_and_unpins(self):
        adapter = self._started()
        self._send(adapter, "keep this")
        # t-1 is yours, t-2 is Devon's reply — both pinnable.
        for entry_id in ("t-1", "t-2"):
            status, raw = self._pin(adapter, entry_id)
            self.assertEqual(status, 200, raw)
        pins = adapter.transcript()["pins"]
        self.assertEqual([p["id"] for p in pins], ["t-1", "t-2"])
        self.assertEqual(pins[0]["role"], "you")
        self.assertEqual(pins[0]["text"], "keep this")
        self.assertEqual(pins[1]["role"], "devon")
        self.assertEqual(pins[1]["text"], "reply to keep this")
        # A device syncing from any cursor still gets full pins.
        self.assertEqual(
            adapter.transcript(after=99)["pins"], pins)
        # Re-pin is idempotent and keeps order.
        status, raw = self._pin(adapter, "t-1")
        self.assertEqual(status, 200, raw)
        self.assertTrue(json.loads(raw)["already_pinned"])
        self.assertEqual(
            [p["id"] for p in adapter.transcript()["pins"]],
            ["t-1", "t-2"])
        # Unpin one; re-unpin idempotent.
        status, raw = self._pin(adapter, "t-1", pinned=False)
        self.assertEqual(status, 200, raw)
        self.assertEqual(
            [p["id"] for p in json.loads(raw)["pins"]], ["t-2"])
        status, raw = self._pin(adapter, "t-1", pinned=False)
        self.assertEqual(status, 200, raw)
        self.assertTrue(json.loads(raw)["already_unpinned"])

    def test_forged_invalid_deleted_and_cap_refusals(self):
        adapter = self._started()
        self._send(adapter, "one")
        self._send(adapter, "two")
        # Forged id refuses, nothing pinned.
        status, raw = self._pin(adapter, "t-999")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)["code"], "entry_unknown")
        status, raw = self._pin(adapter, "t-999", pinned=False)
        self.assertEqual(status, 404)
        # Bad id shape / non-bool pinned / bad token refuse.
        status, raw = self._pin(adapter, "bad id!")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (400, "invalid_entry_id"))
        status, raw = self._post(
            adapter, "/console/transcript/pin",
            {"id": "t-1", "pinned": "yes"})
        self.assertEqual((status, json.loads(raw)["code"]),
                         (400, "invalid_pinned"))
        status, _raw = self._post(
            adapter, "/console/transcript/pin",
            {"id": "t-1", "pinned": True}, token="wrong")
        self.assertEqual(status, 403)
        self.assertEqual(adapter.transcript()["pins"], [])
        # Client-claimed words never ride along.
        status, raw = self._pin(
            adapter, "t-1", text="forged words", role="devon")
        self.assertEqual(status, 200, raw)
        pin = json.loads(raw)["pins"][0]
        self.assertEqual(pin["text"], "one")
        self.assertEqual(pin["role"], "you")
        # Deleted entry cannot be newly pinned.
        self._post(adapter, "/console/transcript/delete",
                   {"id": "t-3"})
        status, raw = self._pin(adapter, "t-3")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (409, "entry_deleted"))
        # Cap refusal names the bound, evicts nothing.
        with mock.patch.object(web_mod, "_MAX_PINS", 1):
            status, raw = self._pin(adapter, "t-2")
        self.assertEqual((status, json.loads(raw)["code"]),
                         (409, "pin_limit_reached"))
        self.assertIn("at most 1", json.loads(raw)["error"])
        self.assertEqual(
            [p["id"] for p in adapter.transcript()["pins"]],
            ["t-1"])

    def test_edited_deleted_aged_out_pins_never_stale(self):
        adapter = self._started()
        self._send(adapter, "frist draft")
        self._pin(adapter, "t-1")
        # Edit: pin shows current words, marked edited.
        self._post(adapter, "/console/transcript/edit",
                   {"id": "t-1", "text": "first draft"})
        pin = adapter.transcript()["pins"][0]
        self.assertEqual(pin["text"], "first draft")
        self.assertTrue(pin["edited"])
        # Delete: pin goes wordless, no stale text anywhere.
        self._post(adapter, "/console/transcript/delete",
                   {"id": "t-1"})
        pin = adapter.transcript()["pins"][0]
        self.assertEqual(pin["id"], "t-1")
        self.assertTrue(pin["deleted"])
        self.assertNotIn("text", pin)
        self.assertNotIn(
            "first draft",
            json.dumps(adapter.transcript()["pins"]))
        # Aged out: pin target trimmed from the retained window
        # becomes wordless unavailable; unpin still removes it.
        self._send(adapter, "keep me")
        entries = adapter.transcript()["entries"]
        keep_id = entries[-2]["id"]
        self._pin(adapter, keep_id)
        with mock.patch.object(
                web_mod, "_TRANSCRIPT_MAX_ENTRIES", 4):
            for i in range(4):
                self._send(adapter, f"filler {i}")
        pins = {p["id"]: p
                for p in adapter.transcript()["pins"]}
        self.assertTrue(pins[keep_id]["unavailable"])
        self.assertNotIn("text", pins[keep_id])
        status, raw = self._pin(adapter, keep_id, pinned=False)
        self.assertEqual(status, 200, raw)
        self.assertNotIn(
            keep_id,
            [p["id"] for p in json.loads(raw)["pins"]])

    def test_persistence_restart_and_clear_wipes_pins(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            self._send(adapter, "survive restart")
            self._pin(adapter, "t-2")
            adapter.stop()
            again = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET, transcript_dir=tmp)
            pins = again.transcript()["pins"]
            self.assertEqual([p["id"] for p in pins], ["t-2"])
            self.assertEqual(pins[0]["text"],
                             "reply to survive restart")
            # Clear-everywhere wipes pins with the entries.
            again.clear_transcript()
            self.assertEqual(again.transcript()["pins"], [])
            third = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET, transcript_dir=tmp)
            self.assertEqual(third.transcript()["pins"], [])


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
            types.SimpleNamespace(), token="owner-token",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=SECRET)
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "seed", "session_id": "tab-1"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        status, payload = api.dispatch(
            "POST", "/console/transcript/pin",
            {"id": "t-1", "pinned": True,
             "text": "forged", "person_id": "forged"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["pins"][0]["text"], "seed")
        status, payload = api.dispatch(
            "POST", "/console/transcript/pin",
            {"id": "t-1", "pinned": "yes"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_pinned"))
        status, _payload = api.dispatch(
            "POST", "/console/transcript/pin",
            {"id": "t-1", "pinned": False}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(
            [p["id"] for p in adapter.transcript()["pins"]],
            ["t-1"])
        # Pins ride the bridge transcript read too.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {}, {"after": "0"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            [p["id"] for p in payload["pins"]], ["t-1"])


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
        block_app = self._extract(JS, "pins")
        block_con = self._extract(web_mod._CONSOLE_PAGE, "pins")
        self.assertEqual(block_app, block_con)
        script = block_app + """
const assert = require("assert");
assert.strictEqual(canPinEntry({id:"t-1",role:"devon"}), true);
assert.strictEqual(canPinEntry({id:"t-1",deleted:true}), false);
assert.strictEqual(canPinEntry(
  {id:"t-1",undelivered:true}), false);
assert.strictEqual(canPinEntry({role:"you"}), false);
let pins = cleanPins([
  {id:"t-1",role:"you",text:"hello",seq:1},
  {id:"t-1",role:"you",text:"dupe",seq:1},
  {id:"t-2",deleted:true,seq:2},
  {id:"t-3",unavailable:true,seq:3},
  {id:"bad id!",role:"you",text:"x"},
  {id:"t-4",role:"mallory",text:"x"},
  {id:"t-5",role:"user",text:"",attachment_name:"a.png",seq:5},
]);
assert.deepStrictEqual(pins.map(p => p.id),
  ["t-1","t-2","t-3","t-5"]);
assert.strictEqual(pinLabel(pins[0]), "Pinned · you: hello");
assert.strictEqual(pinLabel(pins[1]),
  "Pinned message was deleted.");
assert.strictEqual(pinLabel(pins[2]),
  "Pinned message is no longer in the synced transcript.");
assert.strictEqual(pinLabel(pins[3]),
  "Pinned · you: [a.png]");
assert.strictEqual(isPinned(pins, "t-2"), true);
assert.strictEqual(isPinned(pins, "t-9"), false);
assert.deepStrictEqual(
  visiblePins(pins, 2).map(p => p.id), ["t-3","t-5"]);
assert.deepStrictEqual(
  visiblePins(pins, 0).map(p => p.id),
  ["t-1","t-2","t-3","t-5"]);
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("/console/transcript/pin", source)
            self.assertIn("pinLabel(pin)", source)
            self.assertIn("visiblePins(", source)
            self.assertIn("canPinEntry", source)
            self.assertIn("renderPins()", source)
        self.assertIn("chat-pin-bar", JS)
        self.assertIn("chat-pin-bar",
                      (ROOT / "web/vercel/index.html").read_text())
        self.assertIn('id="pinbar"', web_mod._CONSOLE_PAGE)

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
