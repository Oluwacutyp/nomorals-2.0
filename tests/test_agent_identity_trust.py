"""Signed agent identity + peer reputation (AgentStamp shape).

Covers the Ed25519 primitive against the RFC 8032 test vectors, the
IdentityStore keypair + reputation rows, signed-card sign/verify
(including tamper cases), and the A2A card-exchange seam: a signed
peer card verifies at discovery, an unsigned card stays usable but
unverified, and real discovery/send outcomes land in reputation.
Offline by design (fake in-process A2A server, tmp DBs only).
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.agents import ed25519  # noqa: E402
from nomorals.agents.identities import IdentityStore  # noqa: E402
from nomorals.agents.identity_trust import (  # noqa: E402
    reputation_summary,
    sign_card,
    verify_signed_card,
)
from nomorals.core.config import A2AAgentEntry, Settings  # noqa: E402
from nomorals.core.policy import CapabilitySet  # noqa: E402
from nomorals.tools import a2a_client as ac  # noqa: E402
from nomorals.tools.registry import ToolRegistry  # noqa: E402


def temp_db() -> str:
    return tempfile.mktemp(prefix="nm-agentstamp-", suffix=".db")


# RFC 8032 section 7.1 test vectors 1 and 2.
RFC1_SEED = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
RFC1_PUB = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
RFC1_SIG = ("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
            "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
RFC2_SEED = "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb"
RFC2_PUB = "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c"
RFC2_SIG = ("92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
            "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")


class Ed25519VectorTests(unittest.TestCase):
    def test_rfc8032_test1_empty_message(self):
        seed = bytes.fromhex(RFC1_SEED)
        self.assertEqual(
            ed25519.public_key_from_seed(seed).hex(), RFC1_PUB)
        self.assertEqual(ed25519.sign(seed, b"").hex(), RFC1_SIG)
        self.assertTrue(ed25519.verify(
            bytes.fromhex(RFC1_PUB), b"", bytes.fromhex(RFC1_SIG)))

    def test_rfc8032_test2_one_byte_message(self):
        seed = bytes.fromhex(RFC2_SEED)
        self.assertEqual(
            ed25519.public_key_from_seed(seed).hex(), RFC2_PUB)
        self.assertEqual(ed25519.sign(seed, b"\x72").hex(), RFC2_SIG)
        self.assertTrue(ed25519.verify(
            bytes.fromhex(RFC2_PUB), b"\x72", bytes.fromhex(RFC2_SIG)))

    def test_verify_rejects_tamper_and_wrong_key(self):
        pub = bytes.fromhex(RFC1_PUB)
        sig = bytes.fromhex(RFC1_SIG)
        self.assertFalse(ed25519.verify(pub, b"x", sig))
        bad = bytearray(sig)
        bad[0] ^= 1
        self.assertFalse(ed25519.verify(pub, b"", bytes(bad)))
        other = ed25519.public_key_from_seed(bytes.fromhex(RFC2_SEED))
        self.assertFalse(ed25519.verify(other, b"", sig))
        self.assertFalse(ed25519.verify(pub, b"", b"\x00" * 64))
        self.assertFalse(ed25519.verify(b"\x00" * 32, b"", sig))

    def test_keygen_roundtrip(self):
        seed = ed25519.generate_seed()
        self.assertEqual(len(seed), 32)
        pub = ed25519.public_key_from_seed(seed)
        msg = b"devon signs her own card"
        self.assertTrue(ed25519.verify(pub, msg, ed25519.sign(seed, msg)))
        other_seed = ed25519.generate_seed()
        self.assertNotEqual(seed, other_seed)


class IdentityKeyTests(unittest.TestCase):
    def setUp(self):
        self.db = temp_db()
        self.store = IdentityStore(db_path=self.db)

    def test_keypair_is_stable_per_identity(self):
        ident = self.store.create("Devon Research")
        pub1 = self.store.ensure_key(ident.id)
        pub2 = self.store.ensure_key(ident.id)
        self.assertIsNotNone(pub1)
        self.assertEqual(pub1, pub2)
        self.assertEqual(len(pub1), 64)  # hex of 32 bytes

    def test_sign_verifies_under_the_public_key(self):
        ident = self.store.create("Devon Research")
        pub = self.store.ensure_key(ident.id)
        sig = self.store.sign(ident.id, b"hello peer")
        self.assertIsNotNone(sig)
        self.assertEqual(len(sig), 128)  # hex of 64 bytes
        self.assertTrue(ed25519.verify(
            bytes.fromhex(pub), b"hello peer", bytes.fromhex(sig)))
        self.assertFalse(ed25519.verify(
            bytes.fromhex(pub), b"hello pear", bytes.fromhex(sig)))

    def test_keys_are_per_identity_and_removed_with_the_identity(self):
        a = self.store.create("Devon Research")
        b = self.store.create("Devon Scheduler")
        pub_a = self.store.ensure_key(a.id)
        pub_b = self.store.ensure_key(b.id)
        self.assertNotEqual(pub_a, pub_b)
        self.assertTrue(self.store.remove(a.id))
        self.assertIsNone(self.store.public_key(a.id))
        self.assertIsNone(self.store.sign(a.id, b"x"))
        self.assertEqual(self.store.public_key(b.id), pub_b)

    def test_unknown_identity_has_no_key(self):
        self.assertIsNone(self.store.ensure_key("ident_nope"))
        self.assertIsNone(self.store.public_key("ident_nope"))
        self.assertIsNone(self.store.sign("ident_nope", b"x"))

    def test_rotate_key_invalidates_old_signatures(self):
        ident = self.store.create("Devon Research")
        old_pub = self.store.ensure_key(ident.id)
        old_sig = self.store.sign(ident.id, b"before")
        new_pub = self.store.rotate_key(ident.id)
        self.assertIsNotNone(new_pub)
        self.assertNotEqual(new_pub, old_pub)
        self.assertEqual(self.store.public_key(ident.id), new_pub)
        self.assertFalse(ed25519.verify(
            bytes.fromhex(new_pub), b"before", bytes.fromhex(old_sig)))
        new_sig = self.store.sign(ident.id, b"after")
        self.assertTrue(ed25519.verify(
            bytes.fromhex(new_pub), b"after", bytes.fromhex(new_sig)))

    def test_get_full_carries_the_public_key(self):
        ident = self.store.create("Devon Research")
        self.assertEqual(self.store.get_full(ident.id).public_key, "")
        pub = self.store.ensure_key(ident.id)
        self.assertEqual(self.store.get_full(ident.id).public_key, pub)


class SignedCardTests(unittest.TestCase):
    def setUp(self):
        self.db = temp_db()
        self.store = IdentityStore(db_path=self.db)
        self.ident = self.store.create(
            "Devon Research", handle="@devon_research",
            purpose="research tasks")

    def test_sign_then_verify_roundtrip(self):
        card = sign_card(self.store, self.ident.id)
        self.assertIsNotNone(card)
        ok, reason = verify_signed_card(card)
        self.assertTrue(ok, reason)
        self.assertEqual(card["identity"]["algorithm"], "ed25519")
        self.assertEqual(
            card["identity"]["claims"]["identity_id"], self.ident.id)
        self.assertEqual(card["identity"]["claims"]["name"], "Devon Research")

    def test_tampered_claims_fail_verification(self):
        card = sign_card(self.store, self.ident.id)
        card["identity"]["claims"]["name"] = "Mallory"
        ok, reason = verify_signed_card(card)
        self.assertFalse(ok)
        self.assertIn("signature", reason)

    def test_tampered_signature_fails_verification(self):
        card = sign_card(self.store, self.ident.id)
        sig = card["identity"]["signature"]
        card["identity"]["signature"] = ("00" if sig[:2] != "00" else "ff") + sig[2:]
        ok, reason = verify_signed_card(card)
        self.assertFalse(ok)
        self.assertIn("signature", reason)

    def test_unsigned_card_is_unverified_not_an_error(self):
        ok, reason = verify_signed_card({"name": "plain peer"})
        self.assertFalse(ok)
        self.assertEqual(reason, "unsigned")

    def test_key_mismatch_is_named(self):
        card = sign_card(self.store, self.ident.id)
        other = self.store.create("Devon Scheduler")
        other_pub = self.store.ensure_key(other.id)
        ok, reason = verify_signed_card(card, expected_public_key=other_pub)
        self.assertFalse(ok)
        self.assertIn("key mismatch", reason)

    def test_sign_unknown_identity_returns_none(self):
        self.assertIsNone(sign_card(self.store, "ident_nope"))


class ReputationTests(unittest.TestCase):
    def setUp(self):
        self.db = temp_db()
        self.store = IdentityStore(db_path=self.db)

    def test_fresh_peer_is_unseen_with_no_score(self):
        rec = self.store.peer_reputation("peer-key-1")
        self.assertEqual(rec["interactions"], 0)
        summary = reputation_summary(rec)
        self.assertIsNone(summary["score"])
        self.assertEqual(summary["label"], "unseen")

    def test_successes_and_failures_count_honestly(self):
        self.store.observe_peer("peer-key-1", name="fake-a2a",
                                outcome="success", identity_verified=True)
        self.store.observe_peer("peer-key-1", outcome="success")
        self.store.observe_peer("peer-key-1", outcome="failure",
                                error="timeout")
        rec = self.store.peer_reputation("peer-key-1")
        self.assertEqual(rec["interactions"], 3)
        self.assertEqual(rec["successes"], 2)
        self.assertEqual(rec["failures"], 1)
        self.assertEqual(rec["last_error"], "timeout")
        summary = reputation_summary(rec)
        self.assertAlmostEqual(summary["score"], 2 / 3)
        self.assertEqual(summary["label"], "mixed")

    def test_labels_follow_observed_counts_only(self):
        key = "peer-key-2"
        self.store.observe_peer(key, outcome="success")
        self.assertEqual(
            reputation_summary(self.store.peer_reputation(key))["label"],
            "new")
        for _ in range(4):
            self.store.observe_peer(key, outcome="success")
        self.assertEqual(
            reputation_summary(self.store.peer_reputation(key))["label"],
            "reliable")
        for _ in range(6):
            self.store.observe_peer(key, outcome="failure")
        self.assertEqual(
            reputation_summary(self.store.peer_reputation(key))["label"],
            "unreliable")

    def test_identity_flag_tracks_the_last_observation(self):
        key = "peer-key-3"
        self.store.observe_peer(key, outcome="success", identity_verified=True)
        self.assertTrue(self.store.peer_reputation(key)["identity_verified"])
        self.store.observe_peer(key, outcome="success", identity_verified=False)
        self.assertFalse(self.store.peer_reputation(key)["identity_verified"])

    def test_all_peers_lists_every_observed_peer(self):
        self.store.observe_peer("peer-a", name="a", outcome="success")
        self.store.observe_peer("peer-b", name="b", outcome="failure")
        peers = self.store.all_peer_reputation()
        self.assertEqual({p["peer_key"] for p in peers}, {"peer-a", "peer-b"})


# ── fake A2A server serving a SIGNED card ───────────────────────────────

def _signed_card_v10(base: str, seed: bytes) -> dict[str, Any]:
    claims = {
        "identity_id": "ident_peer",
        "name": "fake-a2a",
        "handle": "@fake_a2a",
        "purpose": "peer work",
    }
    pub = ed25519.public_key_from_seed(seed).hex()
    message = json.dumps(
        claims, sort_keys=True, separators=(",", ":")).encode("utf-8")
    card = {
        "name": "fake-a2a",
        "description": "A fake A2A agent for tests.",
        "version": "0.1",
        "supportedInterfaces": [{
            "url": base + "/rpc",
            "protocolBinding": "JSONRPC",
            "protocolVersion": "1.0",
        }],
        "capabilities": {"streaming": True, "pushNotifications": False},
        "skills": [{
            "id": "echo-skill", "name": "Echo",
            "description": "Echoes text back.", "tags": ["echo"],
            "inputModes": ["text/plain"], "outputModes": ["text/plain"],
            "examples": ["Echo hello"],
        }],
        "identity": {
            "algorithm": "ed25519",
            "publicKey": pub,
            "claims": claims,
            "signature": ed25519.sign(seed, message).hex(),
        },
    }
    return card


def _serve_signed(seed: bytes):
    state: dict[str, Any] = {"card_seed": seed}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def _base(self) -> str:
            port = self.server.server_address[1]
            return f"http://127.0.0.1:{port}"

        def _send_json(self, payload: Any, code: int = 200) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):  # noqa: N802 - stdlib name
            if self.path == "/.well-known/agent-card.json":
                self._send_json(
                    _signed_card_v10(self._base(), state["card_seed"]))
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):  # noqa: N802 - stdlib name
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            msg = json.loads(body.decode("utf-8"))
            method = msg.get("method", "")
            if method in ("SendMessage", "message/send"):
                params = msg.get("params") or {}
                text = ""
                message = params.get("message") or {}
                for part in message.get("parts") or []:
                    text += str(part.get("text") or "")
                state["last_text"] = text
                task = {
                    "id": "task-1", "contextId": "ctx-1",
                    "status": {"state": "TASK_STATE_COMPLETED"},
                    "artifacts": [{"artifactId": "a1", "parts": [
                        {"text": "echo: " + text,
                         "mediaType": "text/plain"}]}],
                }
                self._send_json({"jsonrpc": "2.0", "id": msg.get("id"),
                                 "result": task})
                return
            if method in ("GetTask", "tasks/get"):
                task = {
                    "id": "task-1", "contextId": "ctx-1",
                    "status": {"state": "TASK_STATE_COMPLETED"},
                    "artifacts": [{"artifactId": "a1", "parts": [
                        {"text": "echo: " + state.get("last_text", ""),
                         "mediaType": "text/plain"}]}],
                }
                self._send_json({"jsonrpc": "2.0", "id": msg.get("id"),
                                 "result": task})
                return
            self._send_json({"jsonrpc": "2.0", "id": msg.get("id"),
                             "error": {"code": -32601,
                                       "message": "unknown method"}})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _settings_with_fake(url: str, name: str = "fake") -> Settings:
    settings = Settings()
    settings.a2a.enabled = True
    settings.a2a.agents[name] = A2AAgentEntry(
        url=url, enabled=True, timeout_s=30.0)
    return settings


class A2AIdentitySeamTests(unittest.TestCase):
    def setUp(self):
        self.seed = ed25519.generate_seed()
        self.server = _serve_signed(self.seed)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.db = temp_db()
        self.trust_store = IdentityStore(db_path=self.db)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def _manager(self) -> ac.A2AClientManager:
        settings = _settings_with_fake(self.base)
        return ac.A2AClientManager(
            settings, trust_store=self.trust_store)

    def test_signed_card_verifies_at_fetch(self):
        card = ac.fetch_agent_card(self.base)
        self.assertTrue(card.identity_verified)
        self.assertEqual(card.identity_error, "")

    def test_tampered_card_still_parses_but_fails_verification(self):
        # The signature covers the identity CLAIMS, not the card's
        # descriptive fields: tamper with a signed claim and the
        # signature must fail, while the card itself still parses.
        raw = _signed_card_v10(self.base, self.seed)
        raw["identity"]["claims"]["name"] = "Mallory"
        card = ac.AgentCard.from_dict(raw, self.base)
        self.assertEqual(card.name, "fake-a2a")  # still usable
        self.assertFalse(card.identity_verified)
        self.assertIn("signature", card.identity_error)

    def test_unsigned_card_is_unverified_not_rejected(self):
        raw = _signed_card_v10(self.base, self.seed)
        del raw["identity"]
        card = ac.AgentCard.from_dict(raw, self.base)
        self.assertEqual(card.name, "fake-a2a")
        self.assertFalse(card.identity_verified)
        self.assertEqual(card.identity_error, "unsigned")

    def test_discover_records_reputation_with_verified_identity(self):
        manager = self._manager()
        out = manager.discover("fake")
        self.assertTrue(out["identity_verified"])
        self.assertEqual(out["reputation"]["label"], "new")
        self.assertEqual(out["reputation"]["interactions"], 1)
        pub = ed25519.public_key_from_seed(self.seed).hex()
        rec = self.trust_store.peer_reputation(pub)
        self.assertEqual(rec["successes"], 1)
        self.assertTrue(rec["identity_verified"])

    def test_send_records_a_success_observation(self):
        manager = self._manager()
        out = manager.send_and_wait("fake", "hello", wait_s=10.0)
        self.assertEqual(out["state"], "completed")
        pub = ed25519.public_key_from_seed(self.seed).hex()
        rec = self.trust_store.peer_reputation(pub)
        self.assertGreaterEqual(rec["successes"], 1)

    def test_no_store_means_no_recording_and_no_crash(self):
        settings = _settings_with_fake(self.base)
        manager = ac.A2AClientManager(settings)
        out = manager.discover("fake")
        self.assertTrue(out["identity_verified"])
        self.assertIsNone(out["reputation"])

    def test_card_command_shows_identity_verification(self):
        manager = self._manager()
        manager.discover("fake")
        out = ac.control_a2a("card fake", _settings_with_fake(self.base),
                             trust_store=self.trust_store)
        self.assertIn("identity: verified", out)

    def test_identity_command_signs_and_self_verifies(self):
        ident = self.trust_store.create("Devon Research")
        out = ac.control_a2a("identity", _settings_with_fake(self.base),
                             trust_store=self.trust_store)
        self.assertIn("signed", out)
        self.assertIn("verified", out)
        self.assertIn(ident.id, out)

    def test_trust_command_lists_observed_peers(self):
        manager = self._manager()
        manager.discover("fake")
        out = ac.control_a2a("trust", _settings_with_fake(self.base),
                             trust_store=self.trust_store)
        self.assertIn("fake-a2a", out)
        self.assertIn("new", out)

    def test_identity_tool_returns_signed_card(self):
        ident = self.trust_store.create("Devon Research")
        context = SimpleNamespace(
            settings=_settings_with_fake(self.base),
            agent_identity_store=self.trust_store)
        registry = ToolRegistry(context=context)
        registry.register_builtins()
        outcome = registry.call(
            "a2a_identity", actor="test", capabilities=CapabilitySet.all(),
            identity_id=ident.id)
        self.assertTrue(outcome.ok, outcome)
        value = outcome.unwrap()
        self.assertTrue(value["ok"], value)
        self.assertTrue(value["verified"], value)
        self.assertEqual(
            value["card"]["identity"]["claims"]["identity_id"], ident.id)

    def test_trust_tool_reads_reputation(self):
        manager = self._manager()
        manager.discover("fake")
        context = SimpleNamespace(
            settings=_settings_with_fake(self.base),
            agent_identity_store=self.trust_store)
        registry = ToolRegistry(context=context)
        registry.register_builtins()
        outcome = registry.call(
            "a2a_trust", actor="test", capabilities=CapabilitySet.all())
        self.assertTrue(outcome.ok, outcome)
        value = outcome.unwrap()
        self.assertTrue(value["ok"], value)
        self.assertEqual(len(value["peers"]), 1)
        self.assertEqual(value["peers"][0]["label"], "new")


if __name__ == "__main__":
    unittest.main()
