"""Devon web offline outbox.

Before: a send that could not reach Devon died undelivered in
both web UIs — no queue, no retry, and a retry after a lost
response would deliver twice. After: retryable failures
(network, 408/429, 5xx) queue visibly in the browser with
order preserved, backoff auto-retry on load/online/timer,
cancel, honest bounds (20 messages / 4 MB queued payload,
attachments included), and every send carries a client_id
the adapter dedupes (bounded, persisted with the transcript)
so delivery is exactly once. Final refusals still land
undelivered with the reason; nothing silently drops.
"""
import base64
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
SECRET = "outbox-test-secret"
PNG = b"\x89PNG\r\n\x1a\nfake-png-bytes"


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


class DedupeHttpTests(unittest.TestCase):
    def _started(self, **kw):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET, **kw)
        self.seen = []

        def handler(message):
            self.seen.append(message)
            adapter.send(message.chat, "reply to " + message.text)

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def _post(self, adapter, body):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}/console/message",
            body, {"X-Console-Token": SECRET})

    def test_retry_same_client_id_delivers_exactly_once(self):
        adapter = self._started()
        body = {"text": "hello offline", "session_id": "tab-1",
                "client_id": "c-abc123"}
        status, raw = self._post(adapter, body)
        self.assertEqual(status, 200, raw)
        first = json.loads(raw)
        self.assertNotIn("duplicate", first)
        # Lost response: the outbox retries the identical send.
        status, raw = self._post(adapter, body)
        self.assertEqual(status, 200, raw)
        retry = json.loads(raw)
        self.assertTrue(retry["duplicate"])
        self.assertEqual(retry["entry_id"], first["entry_id"])
        self.assertEqual(retry["seq"], first["seq"])
        # One delivery, one owner entry, one reply.
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(
            self.seen[0].meta.get("web_client_id"), "c-abc123")
        entries = adapter.transcript()["entries"]
        self.assertEqual(
            [e["role"] for e in entries], ["you", "devon"])
        # A different client_id is a new send, even same text.
        status, raw = self._post(
            adapter, {**body, "client_id": "c-def456"})
        self.assertEqual(status, 200, raw)
        self.assertEqual(len(self.seen), 2)
        # No client_id keeps the legacy shape (always delivers).
        status, raw = self._post(
            adapter, {"text": "hello offline",
                      "session_id": "tab-1"})
        self.assertEqual(status, 200, raw)
        self.assertEqual(len(self.seen), 3)

    def test_duplicate_ignores_changed_text_and_dead_quote(self):
        adapter = self._started()
        status, raw = self._post(adapter, {
            "text": "original", "session_id": "tab-1",
            "client_id": "c-orig1"})
        self.assertEqual(status, 200, raw)
        first = json.loads(raw)
        # Retry claiming different words + a forged quote target
        # still answers the original, delivers nothing new.
        status, raw = self._post(adapter, {
            "text": "tampered", "session_id": "tab-1",
            "client_id": "c-orig1", "reply_to": "t-999"})
        self.assertEqual(status, 200, raw)
        retry = json.loads(raw)
        self.assertTrue(retry["duplicate"])
        self.assertEqual(retry["entry_id"], first["entry_id"])
        self.assertEqual(len(self.seen), 1)
        texts = [e["text"]
                 for e in adapter.transcript()["entries"]]
        self.assertNotIn("tampered", texts)

    def test_attachment_retry_does_not_restored_or_redeliver(self):
        adapter = self._started()
        body = {
            "text": "photo caption", "session_id": "tab-1",
            "client_id": "c-photo1",
            "attachments": [{
                "name": "p.png", "mime": "image/png",
                "data_b64": base64.b64encode(PNG).decode()}]}
        status, raw = self._post(adapter, body)
        self.assertEqual(status, 200, raw)
        first = json.loads(raw)
        media_before = len(adapter._media)
        status, raw = self._post(adapter, body)
        self.assertEqual(status, 200, raw)
        retry = json.loads(raw)
        self.assertTrue(retry["duplicate"])
        self.assertEqual(retry["entry_id"], first["entry_id"])
        self.assertEqual(
            retry["attachments"][0]["id"],
            first["attachments"][0]["id"])
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(len(adapter._media), media_before)

    def test_invalid_client_id_refuses_nothing_sent(self):
        adapter = self._started()
        for bad in ("bad id!", 42, "x" * 129, ["c-1"]):
            status, raw = self._post(adapter, {
                "text": "hi", "session_id": "tab-1",
                "client_id": bad})
            self.assertEqual(status, 400, raw)
            self.assertEqual(
                json.loads(raw)["code"], "invalid_client_id")
        self.assertEqual(self.seen, [])
        self.assertEqual(adapter.transcript()["entries"], [])

    def test_dedupe_persists_across_restart_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = self._started(transcript_dir=tmp)
            body = {"text": "survive restart",
                    "session_id": "tab-1",
                    "client_id": "c-keep1"}
            status, raw = self._post(adapter, body)
            self.assertEqual(status, 200, raw)
            first = json.loads(raw)
            adapter.stop()
            again = WebAdapter(host="127.0.0.1", port=0,
                               token=SECRET,
                               transcript_dir=tmp)
            reply = again.delivered_reply("c-keep1")
            self.assertIsNotNone(reply)
            self.assertEqual(reply["entry_id"],
                             first["entry_id"])
            self.assertTrue(reply["duplicate"])
            # Clear-everywhere wipes the transcript but not the
            # exactly-once record: a late retry must not
            # redeliver into the cleared conversation.
            again.clear_transcript()
            self.assertIsNotNone(
                again.delivered_reply("c-keep1"))
            self.assertIsNone(again.delivered_reply("c-nope"))


class BridgeTests(unittest.TestCase):
    def test_bridge_forwards_client_id_owner_only(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=SECRET)
        seen = []
        self.assertTrue(adapter.start(
            lambda m: (seen.append(m),
                       adapter.send(m.chat, "ok"))[1]))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        api = APIServer(
            types.SimpleNamespace(), token="owner-token",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=SECRET)
        body = {"text": "via bridge", "session_id": "tab-1",
                "client_id": "c-bridge1",
                "person_id": "forged"}
        status, payload = api.dispatch(
            "POST", "/console/message", body, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        status, payload = api.dispatch(
            "POST", "/console/message", body, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["duplicate"])
        self.assertEqual(len(seen), 1)
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "x", "client_id": "bad id!"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(
            (status, payload["code"]),
            (400, "invalid_client_id"))
        status, _payload = api.dispatch(
            "POST", "/console/message", body, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)
        self.assertEqual(len(seen), 1)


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
        block_app = self._extract(JS, "outbox")
        block_con = self._extract(web_mod._CONSOLE_PAGE,
                                  "outbox")
        self.assertEqual(block_app, block_con)
        quote = self._extract(JS, "reply-quote")
        script = quote + "\n" + block_app + """
const assert = require("assert");
// Backoff doubles, capped at 60s.
assert.strictEqual(outboxBackoffMs(0), 1000);
assert.strictEqual(outboxBackoffMs(1), 2000);
assert.strictEqual(outboxBackoffMs(5), 32000);
assert.strictEqual(outboxBackoffMs(99), 60000);
// Retryable: network, 408, 429, 5xx. Final: other 4xx.
assert.strictEqual(isRetryableSendError(new Error("x")), true);
assert.strictEqual(isRetryableSendError({status: 503}), true);
assert.strictEqual(isRetryableSendError({status: 502}), true);
assert.strictEqual(isRetryableSendError({status: 429}), true);
assert.strictEqual(isRetryableSendError({status: 408}), true);
assert.strictEqual(isRetryableSendError({status: 400}), false);
assert.strictEqual(isRetryableSendError({status: 403}), false);
assert.strictEqual(isRetryableSendError({status: 413}), false);
const item = (id, text, atts) => ({
  client_id: id, label: text, attempts: 1, queued_ts: 5,
  payload: { text: text, attachments: atts } });
let plan = planOutboxAdd([], item("c-1", "hello"));
assert.strictEqual(plan.ok, true);
assert.strictEqual(plan.items.length, 1);
// Order preserved, duplicate client_id is a no-op.
plan = planOutboxAdd(plan.items, item("c-2", "second"));
assert.deepStrictEqual(
  plan.items.map(i => i.client_id), ["c-1", "c-2"]);
plan = planOutboxAdd(plan.items, item("c-1", "again"));
assert.strictEqual(plan.items.length, 2);
// Count bound refuses in words.
let full = [];
for (let i = 0; i < OUTBOX_MAX_ITEMS; i++) {
  full = planOutboxAdd(full, item("c-n" + i, "m" + i)).items;
}
plan = planOutboxAdd(full, item("c-over", "one too many"));
assert.strictEqual(plan.ok, false);
assert.ok(plan.error.includes("20 queued"));
// Oversized attachment payload refuses naming the bound.
const big = item("c-big", "", [{
  name: "big.bin", mime: "application/octet-stream",
  data_b64: "A".repeat(OUTBOX_MAX_BYTES), voice: false }]);
plan = planOutboxAdd([], big);
assert.strictEqual(plan.ok, false);
assert.ok(plan.error.includes("too large to queue"));
// Small attachment queues with voice flag intact.
plan = planOutboxAdd([], item("c-v", "", [{
  name: "v.ogg", mime: "audio/ogg", data_b64: "T2dn",
  voice: true }]));
assert.strictEqual(plan.ok, true);
assert.strictEqual(
  plan.items[0].payload.attachments[0].voice, true);
// Cleaning drops junk, smuggled fields and bad shapes.
const cleaned = cleanOutbox([
  item("c-1", "keep"),
  { client_id: "bad id!", label: "x",
    payload: { text: "x" } },
  { client_id: "c-2", label: "x", payload: { text: "" } },
  { client_id: "c-3", label: "x",
    payload: { text: "x", person_id: "forged",
               session_id: "tab-9" } },
  "junk",
]);
// Earliest queued first (consol67): c-3 has
// no queued_ts, so it heads the queue.
assert.deepStrictEqual(
  cleaned.map(i => i.client_id), ["c-3", "c-1"]);
assert.strictEqual(
  cleaned[0].payload.person_id, undefined);
assert.strictEqual(
  cleaned[0].payload.session_id, undefined);
assert.ok(queuedEntryText("hi").startsWith("Queued — "));
console.log("ok");
"""
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("flushOutbox", source)
            self.assertIn("cancelQueued", source)
            self.assertIn("queueSend", source)
            self.assertIn("isRetryableSendError", source)
            self.assertIn("client_id", source)
            self.assertIn('"online"', source)
            self.assertIn("Cancel queued", source)
            self.assertIn("queuedEntryText", source)
        self.assertIn("devon.web.outbox.v1", JS)
        self.assertIn("devon.console.outbox.v1",
                      web_mod._CONSOLE_PAGE)
        self.assertIn(
            "chat-queued",
            (ROOT / "web/vercel/styles.css").read_text())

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
