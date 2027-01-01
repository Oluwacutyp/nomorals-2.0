"""Devon web transcript sync: same conversation on every device.

Before: the web/console transcript was per-browser local history —
open Devon on another device or browser and the conversation was
gone, even though the runtime, memory and session were shared.

After: the console adapter records every owner message and reply
part server-side (bounded, persisted across bot restarts, media as
opaque descriptors only) and both UIs merge it by stable entry id.
Pre-sync local history imports once, deduped; undelivered sends
never import (they never reached Devon) and stay local, labelled;
clear-this-browser sets a local floor sync respects, clear-
everywhere bumps an epoch synced devices honour. Reply parts still
drain per session — sync never steals a part.
"""
import json
import pathlib
import tempfile
import threading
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
from nomorals.social.chat.base import ChatKind, ChatRef, MediaRef
from nomorals.social.chat.web import WebAdapter

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web/vercel/app.js").read_text()
HTML = (ROOT / "web/vercel/index.html").read_text()
CONSOLE_SECRET = "console-" + "secret-xyz"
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


class TranscriptStoreTests(unittest.TestCase):
    def test_record_cursor_and_bounds(self):
        adapter = WebAdapter(host="127.0.0.1", port=0)
        adapter.record_transcript("you", "hi")
        adapter.send(CHAT, "hello owner")
        page = adapter.transcript(after=0)
        self.assertEqual([e["role"] for e in page["entries"]],
                         ["you", "devon"])
        self.assertEqual([e["seq"] for e in page["entries"]], [1, 2])
        self.assertEqual(page["latest_seq"], 2)
        self.assertFalse(page["truncated"])
        page = adapter.transcript(after=1)
        self.assertEqual([e["text"] for e in page["entries"]],
                         ["hello owner"])
        page = adapter.transcript(after=0, limit=1)
        self.assertEqual(len(page["entries"]), 1)

    def test_media_part_records_descriptor_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "secret-photo.jpg"
            src.write_bytes(b"\xff\xd8fake")
            adapter = WebAdapter(host="127.0.0.1", port=0)
            adapter.send_media(
                CHAT, MediaRef(path=str(src), kind="image",
                               mime="image/jpeg"),
                caption="here")
            entry = adapter.transcript()["entries"][-1]
            self.assertEqual(entry["media"]["kind"], "image")
            self.assertEqual(entry["media"]["caption"], "here")
            self.assertNotIn(tmp, json.dumps(entry))
            self.assertNotIn("secret-photo", entry["media"]["id"])

    def test_import_dedupes_sanitizes_and_refuses_undelivered(self):
        adapter = WebAdapter(host="127.0.0.1", port=0)
        batch = [
            {"id": "c-1", "role": "user", "text": "old q"},
            {"id": "c-2", "role": "devon", "text": "[image: a.png]",
             "media": {"id": "goodmedia1", "kind": "image",
                       "name": "a.png", "caption": "cap",
                       "mime": "image/png",
                       "path": "/secret/server/a.png",
                       "token": "leak-me"}},
            {"id": "c-3", "role": "you", "text": "never sent",
             "undelivered": True},
            {"id": "bad id!", "role": "you", "text": "forged"},
            {"role": "evil", "text": "forged"},
            {"id": "c-4", "role": "devon", "text": 123},
        ]
        result = adapter.import_transcript(batch)
        self.assertEqual(result["imported"], 2)
        self.assertEqual(result["skipped"], 4)
        again = adapter.import_transcript(batch)
        self.assertEqual(again["imported"], 0)
        self.assertEqual(again["duplicates"], 2)
        entries = adapter.transcript()["entries"]
        self.assertEqual([e["role"] for e in entries],
                         ["you", "devon"])
        blob = json.dumps(entries)
        self.assertNotIn("/secret/server", blob)
        self.assertNotIn("leak-me", blob)
        self.assertNotIn("never sent", blob)

    def test_clear_epoch_and_seq_never_aliases(self):
        adapter = WebAdapter(host="127.0.0.1", port=0)
        adapter.record_transcript("you", "before clear")
        cleared = adapter.clear_transcript()
        self.assertEqual(cleared["epoch"], 1)
        self.assertEqual(adapter.transcript()["entries"], [])
        entry = adapter.record_transcript("you", "after clear")
        self.assertGreater(entry["seq"], cleared["latest_seq"])
        page = adapter.transcript(after=cleared["latest_seq"])
        self.assertEqual([e["text"] for e in page["entries"]],
                         ["after clear"])
        self.assertEqual(page["epoch"], 1)

    def test_persistence_across_restart_and_corrupt_quarantine(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = WebAdapter(host="127.0.0.1", port=0,
                               transcript_dir=tmp)
            first.record_transcript("you", "remember this")
            first.send(CHAT, "kept across restart")
            second = WebAdapter(host="127.0.0.1", port=0,
                                transcript_dir=tmp)
            texts = [e["text"]
                     for e in second.transcript()["entries"]]
            self.assertEqual(texts, ["remember this",
                                     "kept across restart"])
            self.assertEqual(second.health()["transcript_store"],
                             "persisted")
            stored = pathlib.Path(tmp) / "transcript.json"
            self.assertNotIn(CONSOLE_SECRET, stored.read_text())
            stored.write_text("{corrupt")
            third = WebAdapter(host="127.0.0.1", port=0,
                               transcript_dir=tmp)
            self.assertEqual(third.transcript()["entries"], [])
            self.assertEqual(third.health()["transcript_store"],
                             "degraded")
            self.assertTrue(list(pathlib.Path(tmp).glob(
                "transcript.json.corrupt-*")))

    def test_parts_carry_entry_tags_and_sessions_do_not_steal(self):
        adapter = WebAdapter(host="127.0.0.1", port=0)
        adapter.note_session("web:console", "tab-a")
        adapter.note_session("web:console", "tab-b")
        adapter.send(CHAT, "for both tabs")
        for tab in ("tab-a", "tab-b"):
            parts, dropped, ids, seqs, tss = \
                adapter.drain_parts_tagged("web:console", tab)
            self.assertEqual(parts, ["for both tabs"])
            self.assertEqual(dropped, 0)
            self.assertEqual(ids, ["t-1"])
            self.assertEqual(seqs, [1])
            self.assertEqual(len(tss), 1)
            self.assertGreater(tss[0], 0)
        # Legacy drain shape unchanged.
        adapter.send(CHAT, "second")
        parts, dropped = adapter.drain_parts("web:console", "tab-a")
        self.assertEqual(parts, ["second"])


class TranscriptHttpTests(unittest.TestCase):
    def _started(self, token=""):
        adapter = WebAdapter(host="127.0.0.1", port=0, token=token)

        def handler(message):
            adapter.send(message.chat, "reply to " + message.text)

        self.assertTrue(adapter.start(handler))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not adapter.port:
            time.sleep(0.05)
        self.addCleanup(adapter.stop)
        return adapter

    def test_message_records_and_transcript_reads_back(self):
        adapter = self._started(token=CONSOLE_SECRET)
        base = f"http://127.0.0.1:{adapter.port}"
        auth = {"X-Console-Token": CONSOLE_SECRET}
        status, _h, raw = _http(
            "POST", base + "/console/message",
            {"text": "hi devon", "session_id": "tab-1"}, auth)
        self.assertEqual(status, 200, raw)
        payload = json.loads(raw)
        self.assertEqual(payload["entry_id"], "t-1")
        self.assertEqual(payload["seq"], 1)
        # A second device: no session, just the synced transcript.
        status, _h, raw = _http(
            "GET", base + "/console/transcript?after=0", None, auth)
        self.assertEqual(status, 200, raw)
        entries = json.loads(raw)["entries"]
        self.assertEqual(
            [(e["role"], e["text"]) for e in entries],
            [("you", "hi devon"), ("devon", "reply to hi devon")])
        # Parts carry the tags a live tab dedupes against.
        status, _h, raw = _http(
            "GET", base + "/console/parts?session_id=tab-1",
            None, auth)
        payload = json.loads(raw)
        self.assertEqual(payload["entry_ids"], ["t-2"])
        self.assertEqual(payload["entry_seqs"], [2])

    def test_transcript_auth_and_query_token_refusal(self):
        adapter = self._started(token=CONSOLE_SECRET)
        base = f"http://127.0.0.1:{adapter.port}"
        status, _h, raw = _http("GET", base + "/console/transcript")
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw)["code"], "bad_token")
        status, _h, raw = _http(
            "GET", base + "/console/transcript?token=" + CONSOLE_SECRET,
            None, {"X-Console-Token": CONSOLE_SECRET})
        self.assertEqual(status, 403)
        payload = json.loads(raw)
        self.assertEqual(payload["code"], "token_in_query")
        self.assertNotIn(CONSOLE_SECRET, raw.decode())
        status, _h, raw = _http(
            "GET", base + "/console/transcript?after=banana", None,
            {"X-Console-Token": CONSOLE_SECRET})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["code"], "invalid_cursor")

    def test_import_and_clear_over_http(self):
        adapter = self._started(token=CONSOLE_SECRET)
        base = f"http://127.0.0.1:{adapter.port}"
        auth = {"X-Console-Token": CONSOLE_SECRET}
        batch = {"entries": [{"id": "c-9", "role": "user",
                              "text": "from my phone"}]}
        for expected in (1, 0):
            status, _h, raw = _http(
                "POST", base + "/console/transcript/import",
                batch, auth)
            self.assertEqual(status, 200, raw)
            self.assertEqual(json.loads(raw)["imported"], expected)
        status, _h, raw = _http(
            "POST", base + "/console/transcript/import",
            {"entries": "nope"}, auth)
        self.assertEqual(status, 400)
        status, _h, raw = _http(
            "POST", base + "/console/transcript/clear", {}, auth)
        self.assertEqual(status, 200, raw)
        self.assertEqual(json.loads(raw)["epoch"], 1)
        status, _h, raw = _http(
            "GET", base + "/console/transcript", None, auth)
        self.assertEqual(json.loads(raw)["entries"], [])


class TranscriptBridgeTests(unittest.TestCase):
    def _api_with_real_adapter(self):
        adapter = WebAdapter(host="127.0.0.1", port=0,
                             token=CONSOLE_SECRET)

        def handler(message):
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
        return api, adapter

    def test_end_to_end_sync_through_bridge(self):
        api, _adapter = self._api_with_real_adapter()
        status, payload = api.dispatch(
            "POST", "/console/message",
            {"text": "from laptop", "session_id": "tab-laptop"}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["entry_id"], "t-1")
        # Phone: transcript only, sees laptop turn + reply.
        status, payload = api.dispatch(
            "GET", "/console/transcript", {}, {"after": "0"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(status, 200, payload)
        self.assertEqual(
            [(e["role"], e["text"]) for e in payload["entries"]],
            [("you", "from laptop"), ("devon", "bridged reply")])
        self.assertNotIn(CONSOLE_SECRET, json.dumps(payload))
        # Import + clear through the bridge.
        status, payload = api.dispatch(
            "POST", "/console/transcript/import",
            {"entries": [{"id": "c-1", "role": "user",
                          "text": "legacy phone note",
                          "person_id": "forged"}]},
            {}, principal=OWNER_PRINCIPAL)
        self.assertEqual(payload["imported"], 1)
        status, payload = api.dispatch(
            "POST", "/console/transcript/clear", {}, {},
            principal=OWNER_PRINCIPAL)
        self.assertEqual(payload["epoch"], 1)

    def test_bridge_owner_only_and_bad_cursor(self):
        api, _adapter = self._api_with_real_adapter()
        for method, path, body in (
                ("GET", "/console/transcript", {}),
                ("POST", "/console/transcript/import",
                 {"entries": []}),
                ("POST", "/console/transcript/clear", {})):
            status, _payload = api.dispatch(
                method, path, body, {},
                principal=DEFAULT_PRINCIPAL)
            self.assertEqual(status, 403, path)
        status, payload = api.dispatch(
            "GET", "/console/transcript", {}, {"after": "-3"},
            principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_cursor"))
        status, payload = api.dispatch(
            "POST", "/console/transcript/import",
            {"entries": [{}] * 101}, {}, principal=OWNER_PRINCIPAL)
        self.assertEqual((status, payload["code"]),
                         (400, "invalid_entries"))


class TranscriptUiWiringTests(unittest.TestCase):
    def test_vercel_ui_syncs_merges_and_clears_explicitly(self):
        self.assertIn('api("/console/transcript?after="', JS)
        self.assertIn('api("/console/transcript/import"', JS)
        self.assertIn('api("/console/transcript/clear"', JS)
        self.assertIn("mergeServerTranscript", JS)
        self.assertIn("chatSyncFloor", JS)
        self.assertIn("chat-clear-all", JS)
        # Clear-this-browser must not rotate the session
        # its done note calls untouched (audit33).
        self.assertNotIn("function newChatSession()", JS)
        self.assertIn("Clear this browser", HTML)
        self.assertIn("Clear everywhere", HTML)
        self.assertIn("syncs across your devices", HTML)

    def test_console_page_syncs_and_clears_explicitly(self):
        from nomorals.social.chat.web import _CONSOLE_PAGE
        self.assertIn("/console/transcript/import", _CONSOLE_PAGE)
        self.assertIn("/console/transcript/clear", _CONSOLE_PAGE)
        self.assertIn("mergeServer", _CONSOLE_PAGE)
        self.assertIn("Clear this browser", _CONSOLE_PAGE)
        self.assertIn("Clear everywhere", _CONSOLE_PAGE)
        self.assertNotIn(CONSOLE_SECRET, _CONSOLE_PAGE)
        self.assertNotIn("?token=", _CONSOLE_PAGE)


if __name__ == "__main__":
    unittest.main()
