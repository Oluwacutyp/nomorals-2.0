"""Webhook gateway-edge signature verification.

Signed mode (signing_secret set): raw-body HMAC + replay window,
verified before JSON parsing — forged/tampered/stale POSTs get 403
and never reach the handler, so payload ``sender`` is trustworthy
only there. Legacy token mode and open mode keep working but are
named in message meta/health, never as verified.
"""

from __future__ import annotations

import json
import threading
import time
import unittest
import urllib.error
import urllib.request

from nomorals.social.chat.webhook import (
    WebhookAdapter,
    sign_payload,
    verify_signature,
)

SECRET = "test-signing-secret"


def _post(url: str, body: bytes, headers: dict | None = None):
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


class _Running:
    def __init__(self, **kw):
        self.adapter = WebhookAdapter(port=0, **kw)
        self.messages = []
        self.thread = threading.Thread(
            target=self.adapter.run,
            args=(lambda m: self.messages.append(m),), daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.adapter.port:
                break
            time.sleep(0.02)

    def url(self, key="alerts"):
        return self.adapter.hook_url(key)

    def stop(self):
        self.adapter.stop()


class VerifySignatureTests(unittest.TestCase):
    def test_roundtrip_and_tamper(self):
        body = b'{"text":"hi","sender":"sentinel"}'
        header = sign_payload(SECRET, body)
        self.assertEqual(verify_signature(SECRET, body, header), "")
        self.assertIn("mismatch", verify_signature(
            SECRET, body.replace(b"sentinel", b"owner"), header))
        self.assertIn("mismatch", verify_signature("wrong", body, header))

    def test_malformed_and_stale(self):
        body = b"{}"
        self.assertIn("malformed", verify_signature(SECRET, body, ""))
        self.assertIn("malformed", verify_signature(SECRET, body, "v1=abc"))
        stale = sign_payload(SECRET, body, ts=time.time() - 10_000)
        self.assertIn("replay", verify_signature(SECRET, body, stale))
        future = sign_payload(SECRET, body, ts=time.time() + 10_000)
        self.assertIn("replay", verify_signature(SECRET, body, future))

    def test_no_secret_refuses(self):
        self.assertIn("no signing secret",
                      verify_signature("", b"{}", "t=1,v1=abc"))


class SignedAdapterTests(unittest.TestCase):
    def setUp(self):
        self.run = _Running(signing_secret=SECRET)

    def tearDown(self):
        self.run.stop()

    def test_signed_post_delivers_with_hmac_meta(self):
        body = json.dumps({"text": "BTC wicked", "sender": "sentinel",
                           "event_id": "e1"}).encode()
        code, out = _post(self.run.url(), body,
                          {"X-Webhook-Signature": sign_payload(SECRET, body)})
        self.assertEqual(code, 200)
        self.assertEqual(out["auth"], "hmac")
        self.assertEqual(len(self.run.messages), 1)
        msg = self.run.messages[0]
        self.assertEqual(msg.sender, "sentinel")
        self.assertEqual(msg.meta["webhook_auth"], "hmac")
        self.assertTrue(msg.message_id.startswith("wh-"))

    def test_unsigned_and_forged_sender_refused(self):
        body = json.dumps({"text": "hi", "sender": "owner"}).encode()
        code, _ = _post(self.run.url(), body)
        self.assertEqual(code, 403)
        code, _ = _post(self.run.url(), body,
                        {"X-Webhook-Signature": sign_payload("attacker", body)})
        self.assertEqual(code, 403)
        self.assertEqual(self.run.messages, [])

    def test_tampered_body_refused(self):
        body = json.dumps({"text": "hi", "sender": "sentinel"}).encode()
        header = sign_payload(SECRET, body)
        forged = body.replace(b"sentinel", b"owner   ")
        code, _ = _post(self.run.url(), forged,
                        {"X-Webhook-Signature": header})
        self.assertEqual(code, 403)
        self.assertEqual(self.run.messages, [])

    def test_duplicate_event_id_not_redelivered(self):
        body = json.dumps({"text": "hi", "event_id": "dup-1"}).encode()
        headers = {"X-Webhook-Signature": sign_payload(SECRET, body)}
        self.assertEqual(_post(self.run.url(), body, headers)[0], 200)
        code, out = _post(self.run.url(), body, headers)
        self.assertEqual(code, 200)
        self.assertTrue(out["duplicate"])
        self.assertEqual(len(self.run.messages), 1)

    def test_health_names_auth_mode(self):
        self.assertEqual(self.run.adapter.health()["auth"], "hmac")
        self.assertEqual(self.run.adapter.auth_mode, "hmac")


class LegacyModeTests(unittest.TestCase):
    def test_token_mode_named_and_non_ascii_token_no_crash(self):
        run = _Running(token="tökén")
        try:
            body = json.dumps({"text": "hi"}).encode()
            code, out = _post(run.url(), body,
                              {"X-Webhook-Token": "tökén".encode(
                                  "utf-8").decode("latin-1")})
            # Header transport mangles non-ASCII; either a clean 403
            # or 200 — never a dropped connection / handler crash.
            self.assertIn(code, (200, 403))
            code, _ = _post(run.url() + "?token=wrong", body)
            self.assertEqual(code, 403)
            self.assertEqual(run.adapter.auth_mode, "token")
        finally:
            run.stop()

    def test_open_mode_named_not_verified(self):
        run = _Running()
        try:
            body = json.dumps({"text": "hi", "sender": "anyone"}).encode()
            code, out = _post(run.url(), body)
            self.assertEqual(code, 200)
            self.assertEqual(out["auth"], "open")
            self.assertEqual(run.messages[0].meta["webhook_auth"], "open")
            self.assertEqual(run.adapter.health()["auth"], "open")
        finally:
            run.stop()

    def test_identity_bounds(self):
        run = _Running(signing_secret=SECRET)
        try:
            body = json.dumps({"text": "hi",
                               "sender": "x" * 500}).encode()
            code, _ = _post(run.url(), body,
                            {"X-Webhook-Signature":
                             sign_payload(SECRET, body)})
            self.assertEqual(code, 400)
            body = json.dumps({"text": "hi",
                               "sender": "a\nb"}).encode()
            code, _ = _post(run.url(), body,
                            {"X-Webhook-Signature":
                             sign_payload(SECRET, body)})
            self.assertEqual(code, 400)
            self.assertEqual(run.messages, [])
        finally:
            run.stop()


if __name__ == "__main__":
    unittest.main()


class OwnerForgeTests(unittest.TestCase):
    def test_console_chat_id_rejected_even_signed(self):
        run = _Running(signing_secret=SECRET)
        try:
            for chat_id in ("console", "x:console"):
                body = json.dumps({"text": "hi",
                                   "chat_id": chat_id}).encode()
                code, _ = _post(run.url(), body,
                                {"X-Webhook-Signature":
                                 sign_payload(SECRET, body)})
                self.assertEqual(code, 400, chat_id)
            # key defaults chat_id to key: /hook/console too
            body = json.dumps({"text": "hi"}).encode()
            code, _ = _post(run.url("console"), body,
                            {"X-Webhook-Signature":
                             sign_payload(SECRET, body)})
            self.assertEqual(code, 400)
            self.assertEqual(run.messages, [])
        finally:
            run.stop()

    def test_is_owner_chat_webhook_scoping(self):
        from nomorals.social.chat.base import ChatRef, is_owner_chat
        self.assertFalse(is_owner_chat(
            ChatRef(platform="webhook", chat_id="console")))
        self.assertTrue(is_owner_chat(
            ChatRef(platform="local", chat_id="console")))
        self.assertTrue(is_owner_chat(
            ChatRef(platform="web", chat_id="console")))
        # bare owner id does not transfer to caller-asserted webhook
        self.assertFalse(is_owner_chat(
            ChatRef(platform="webhook", chat_id="5478650254"),
            owner_chats={"5478650254"}))
        self.assertTrue(is_owner_chat(
            ChatRef(platform="telegram", chat_id="5478650254"),
            owner_chats={"5478650254"}))
        # explicit full webhook key is the operator's choice
        self.assertTrue(is_owner_chat(
            ChatRef(platform="webhook", chat_id="alerts"),
            owner_chats={"webhook:alerts"}))
