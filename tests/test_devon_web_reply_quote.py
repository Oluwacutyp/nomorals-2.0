"""Devon web reply-to quoting: quote a specific transcript entry.

Before: neither web UI could reply to a specific message — no
Reply affordance, ``POST /console/message`` ignored any reply
target, and the synced transcript carried no quote, so "that one"
had no anchor even though Telegram/WhatsApp inbound replies stamp
``ChatMessage.reply_to`` + quoted-text meta for the runtime.

After: both UIs offer Reply on synced entries with a cancellable
pending-reply bar; sending carries only ``reply_to: <entry id>``.
The adapter resolves the snapshot (role + capped text) from its
own synced transcript — client-claimed quoted words are ignored —
stamps the runtime message the Telegram/WhatsApp way, and records
the server-built quote on the synced entry so other devices
render it. A forged/cleared/aged-out id refuses the whole message
in words (nothing stored, recorded or delivered). Imported legacy
quotes resolve against the synced transcript or stay labelled
unresolved.
"""
import base64
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.request

from nomorals.api.server import (
    DEFAULT_PRINCIPAL,
    OWNER_PRINCIPAL,
    APIServer,
)
from nomorals.social.chat import web as web_mod
from nomorals.social.chat.base import ChatKind, ChatRef
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
CONSOLE_SECRET = "console-" + "secret"
CHAT = ChatRef(platform="web", chat_id="console", kind=ChatKind.DM)


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


class ReplyQuoteHttpTests(unittest.TestCase):
    def _started(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=CONSOLE_SECRET)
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

    def _post(self, adapter, body):
        return _http(
            "POST",
            f"http://127.0.0.1:{adapter.port}/console/message",
            body, {"X-Console-Token": CONSOLE_SECRET})

    def test_quote_resolved_server_side_and_synced(self):
        adapter, seen = self._started()
        status, _h, raw = self._post(
            adapter, {"text": "first question", "session_id": "tab-1"})
        self.assertEqual(status, 200, raw)
        # Entries: t-1 owner, t-2 Devon reply. Quote Devon's entry;
        # smuggled client-claimed words must be ignored.
        status, _h, raw = self._post(adapter, {
            "text": "about that answer", "session_id": "tab-1",
            "reply_to": "t-2",
            "quoted_text": "FORGED WORDS DEVON NEVER SAID",
            "quote": {"id": "t-2", "role": "devon",
                      "text": "FORGED WORDS DEVON NEVER SAID"},
        })
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertEqual(payload["reply_to"], "t-2")
        self.assertEqual(payload["quote"], {
            "id": "t-2", "role": "devon",
            "text": "reply to first question"})
        self.assertNotIn("FORGED", raw.decode())
        message = seen[-1]
        self.assertEqual(message.reply_to, "t-2")
        self.assertEqual(message.meta["quoted_text"],
                         "reply to first question")
        self.assertEqual(message.meta["reply_to_text"],
                         "reply to first question")
        self.assertEqual(message.meta["reply_to_sender"],
                         {"id": "devon", "name": "Devon"})
        # Synced transcript carries the server-built quote for
        # other devices.
        entries = adapter.transcript()["entries"]
        self.assertEqual(entries[-2]["text"], "about that answer")
        self.assertEqual(entries[-2]["quote"]["id"], "t-2")
        self.assertEqual(entries[-2]["quote"]["text"],
                         "reply to first question")
        self.assertNotIn("FORGED", json.dumps(entries))

    def test_unknown_and_invalid_reply_refuse_atomically(self):
        adapter, seen = self._started()
        status, _h, raw = self._post(
            adapter, {"text": "seed", "session_id": "tab-1"})
        self.assertEqual(status, 200, raw)
        before = len(adapter.transcript()["entries"])
        attachment = {
            "name": "a.png", "mime": "image/png",
            "data_b64": base64.b64encode(b"\x89PNGfake").decode()}
        for body, code in (
                ({"text": "x", "reply_to": "t-999"},
                 "reply_target_unknown"),
                ({"text": "x", "reply_to": "bad id!"},
                 "invalid_reply_to"),
                ({"text": "x", "reply_to": 42},
                 "invalid_reply_to"),
                ({"text": "x", "reply_to": "t-999",
                  "attachments": [attachment]},
                 "reply_target_unknown")):
            status, _h, raw = self._post(adapter, body)
            self.assertEqual(status, 400, raw)
            self.assertEqual(json.loads(raw)["code"], code)
            self.assertIn("nothing was sent",
                          json.loads(raw)["error"])
        # Nothing recorded or delivered for any refusal.
        self.assertEqual(len(adapter.transcript()["entries"]), before)
        self.assertEqual(len(seen), 1)
        # After clear-everywhere the old id no longer resolves.
        adapter.clear_transcript()
        status, _h, raw = self._post(
            adapter, {"text": "x", "reply_to": "t-1"})
        self.assertEqual(status, 400, raw)
        self.assertEqual(json.loads(raw)["code"],
                         "reply_target_unknown")

    def test_quote_own_entry_and_media_entry(self):
        adapter, seen = self._started()
        self._post(adapter, {"text": "my own words",
                             "session_id": "tab-1"})
        status, _h, raw = self._post(adapter, {
            "text": "following up on mine", "reply_to": "t-1"})
        self.assertEqual(status, 200, raw)
        self.assertEqual(json.loads(raw)["quote"]["role"], "you")
        self.assertEqual(seen[-1].meta["reply_to_sender"],
                         {"id": "you", "name": "you"})


class ReplyQuoteStoreTests(unittest.TestCase):
    def test_import_quote_resolves_or_unresolved(self):
        adapter = WebAdapter(host="127.0.0.1", port=0)
        adapter.record_transcript("devon", "real devon words")
        result = adapter.import_transcript([
            {"id": "c-1", "role": "you", "text": "legacy reply",
             "quote": {"id": "t-1", "role": "devon",
                       "text": "FORGED LEGACY WORDS"}},
            {"id": "c-2", "role": "you", "text": "orphan reply",
             "quote": {"id": "c-gone", "role": "devon",
                       "text": "FORGED ORPHAN WORDS"}},
            {"id": "c-3", "role": "you", "text": "self quote",
             "quote": {"id": "c-3", "role": "you", "text": "loop"}},
        ])
        self.assertEqual(result["imported"], 3)
        entries = {e["id"]: e
                   for e in adapter.transcript()["entries"]}
        self.assertEqual(entries["c-1"]["quote"], {
            "id": "t-1", "role": "devon",
            "text": "real devon words"})
        self.assertEqual(entries["c-2"]["quote"],
                         {"id": "c-gone", "unresolved": True})
        self.assertNotIn("quote", entries["c-3"])
        self.assertNotIn("FORGED",
                         json.dumps(adapter.transcript()))

    def test_quote_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = WebAdapter(host="127.0.0.1", port=0,
                               transcript_dir=tmp)
            first.record_transcript("devon", "kept words")
            quote = first.resolve_quote("t-1")
            first.record_transcript("you", "answering", quote=quote)
            second = WebAdapter(host="127.0.0.1", port=0,
                                transcript_dir=tmp)
            entries = second.transcript()["entries"]
            self.assertEqual(entries[-1]["quote"], {
                "id": "t-1", "role": "devon", "text": "kept words"})
            self.assertEqual(second.resolve_quote("t-1"), quote)
            self.assertIsNone(second.resolve_quote("t-999"))


class ReplyQuoteBridgeTests(unittest.TestCase):
    def _api_with_real_adapter(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=CONSOLE_SECRET)
        seen = []

        def handler(message):
            seen.append(message)
            adapter.send(message.chat, "bridged reply")

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        api = APIServer(
            types.SimpleNamespace(), token="owner-" + "tok",
            console_origin=f"http://127.0.0.1:{adapter.port}",
            console_token=CONSOLE_SECRET)
        return api, adapter, seen

    def test_bridge_forwards_id_only(self):
        api, _adapter, seen = self._api_with_real_adapter()
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "seed", "session_id": "tab-1"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "quoting you", "session_id": "tab-1",
             "reply_to": "t-2",
             "quoted_text": "FORGED BRIDGE WORDS",
             "quote": {"id": "t-2", "text": "FORGED BRIDGE WORDS"}},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["quote"]["text"], "bridged reply")
        self.assertNotIn("FORGED", json.dumps(payload))
        self.assertEqual(seen[-1].reply_to, "t-2")
        self.assertEqual(seen[-1].meta["quoted_text"],
                         "bridged reply")
        # Invalid shape refused at the bridge, unknown relayed.
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "x", "reply_to": "bad id!"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_reply_to"))
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "x", "reply_to": "t-999"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "reply_target_unknown"))
        # Owner-only unchanged.
        status, _payload = api.dispatch(
            "POST", "/console/message",
            {"text": "x", "reply_to": "t-1"}, {},
            principal=DEFAULT_PRINCIPAL)
        self.assertEqual(status, 403)


@unittest.skipUnless(shutil.which("node"), "node required")
class ReplyQuoteUiLogicTests(unittest.TestCase):
    def _extract(self, source):
        match = re.search(
            r"/\* reply-quote:start.*?/\* reply-quote:end \*/",
            source, re.S)
        self.assertIsNotNone(match)
        return match.group(0)

    def test_pure_logic_both_uis(self):
        script = """
const blocks = JSON.parse(process.argv[1]);
const out = blocks.map((block) => {
  const fns = new Function(block +
    "; return {cleanQuote, quoteLabel, canReply};")();
  const cleanQuote = fns.cleanQuote;
  const quoteLabel = fns.quoteLabel;
  const canReply = fns.canReply;
  return {
    good: cleanQuote({id: "t-2", role: "devon", text: "hi"}),
    user: cleanQuote({id: "c-1", role: "user", text: "mine"}),
    unresolved: cleanQuote({id: "t-9", unresolved: true,
                            text: "claimed"}),
    badId: cleanQuote({id: "../etc", role: "devon", text: "x"}),
    badRole: cleanQuote({id: "t-1", role: "evil", text: "x"}),
    badText: cleanQuote({id: "t-1", role: "devon", text: 42}),
    label: quoteLabel({id: "t-2", role: "devon", text: "hi there"}),
    ownLabel: quoteLabel({id: "t-1", role: "you", text: "mine"}),
    goneLabel: quoteLabel({id: "t-9", unresolved: true}),
    canSynced: canReply({id: "t-2"}),
    canUndelivered: canReply({id: "t-2", undelivered: true}),
    canLocal: canReply({text: "no id yet"}),
  };
});
console.log(JSON.stringify(out));
"""
        blocks = [self._extract(JS),
                  self._extract(web_mod._CONSOLE_PAGE)]
        proc = subprocess.run(
            ["node", "-e", script, json.dumps(blocks)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for result in json.loads(proc.stdout):
            self.assertEqual(result["good"], {
                "id": "t-2", "role": "devon", "text": "hi"})
            self.assertEqual(result["user"]["role"], "you")
            self.assertEqual(result["unresolved"],
                             {"id": "t-9", "unresolved": True})
            self.assertIsNone(result["badId"])
            self.assertIsNone(result["badRole"])
            self.assertIsNone(result["badText"])
            self.assertEqual(result["label"],
                             "Replying to Devon: hi there")
            self.assertEqual(result["ownLabel"],
                             "Replying to you: mine")
            self.assertIn("no longer in the synced transcript",
                          result["goneLabel"])
            self.assertTrue(result["canSynced"])
            self.assertFalse(result["canUndelivered"])
            self.assertFalse(result["canLocal"])

    def test_ui_wiring(self):
        for source in (JS, web_mod._CONSOLE_PAGE):
            self.assertIn("reply_to", source)
            self.assertIn("pendingReply", source)
            self.assertNotIn(CONSOLE_SECRET, source)
        self.assertIn("Cancel reply", HTML)
        self.assertIn("Cancel reply", web_mod._CONSOLE_PAGE)
        self.assertIn("chat-reply-bar", HTML)
        self.assertIn("chat-reply-cancel", HTML)
        self.assertIn("payload.reply_to = replyTarget.id", JS)
        self.assertIn("payload.reply_to=replyTarget.id",
                      web_mod._CONSOLE_PAGE)


if __name__ == "__main__":
    unittest.main()
