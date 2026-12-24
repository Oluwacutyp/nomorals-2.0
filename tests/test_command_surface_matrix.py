"""Command x surface matrix — scope truth (owner screenshot 2026-12-22).

Stephanie, in a group on the public bot, tapped Next/Contents on a
document (page 1/4) and got: READ — "that one's yours, but it
doesn't run here — this is my public bot, and personal controls stay
off it." Public commands were failing the same way.

Root causes pinned here so they cannot return:

* identity authorizes personal controls on EVERY surface (Devon is
  Stephanie — owner in a group / on the public bot is still owner);
  the audience only decides where a personal reply lands (private
  ephemeral/DM from a group), never whether it runs;
* public commands, catalog navigation (``list <section>`` menu
  taps) and chat-bound document continuations (``read go/get`` —
  Next/Contents/edition buttons) run for anyone in the chat they
  landed in, in place;
* strangers' personal controls are denied honestly (and learned as
  a denied access-path slice, never a success);
* registry labels match grants (``flyer``/``fedauto`` were labelled
  owner-only but sat in the public grant).

Fakes only: capturing gateway, in-memory DB, tmp reader store.
"""

from __future__ import annotations

import os
import tempfile
import threading
import uuid
import unittest
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.partner.gating import MODE_GROUP, MODE_OWNER, MODE_PRIVATE, gate_decision
from nomorals.pulses.command_truth import audit_command_scopes
from nomorals.social.chat.base import ChatKind, ChatRef, SendResult
from nomorals.social.chat.control import (
    callback_may_run,
    caller_may_run,
    command_scope,
    private_reply_required,
)
from nomorals.storage.db import Database

OWNER = "111"
STRANGER = "999"
GROUP = "-100123"


class _FakeAdapter:
    def __init__(self):
        self.ephemeral = []

    def send_ephemeral(self, chat, user_id, text):
        self.ephemeral.append((chat.key, user_id, text))
        return {"ok": True}


class _FakeGateway:
    def __init__(self):
        self.sent = []          # (platform, chat_key, text)
        self.adapters = {}
        self.dry_run = False

    def send(self, platform, chat, text, **kw):
        self.sent.append((platform, chat.key, str(text)))
        return SendResult(ok=True, platform=platform, message_id="m1")

    def send_file(self, platform, chat, path, **kw):
        self.sent.append((platform, chat.key, f"file:{path}"))
        return SendResult(ok=True, platform=platform, message_id="f1")


def _runtime(tmp):
    rt = PartnerRuntime.__new__(PartnerRuntime)
    db = Database(":memory:")
    db.migrate()
    rt.context = SimpleNamespace(
        db=db, extras={},
        settings=SimpleNamespace(workspace_dir=str(tmp),
                                 typing_in_groups=False))
    rt.settings = SimpleNamespace(
        partner=SimpleNamespace(typing_in_groups=False),
        workspace_dir=str(tmp))
    rt._typing_enabled = lambda chat: False
    rt._owner_chats = {f"telegram-bot:{OWNER}", f"telegram:{OWNER}",
                       f"whatsapp:{OWNER}"}
    rt._owner_sender_ids = {OWNER}
    rt.gateway = _FakeGateway()
    for platform in ("telegram-bot", "telegram", "whatsapp"):
        rt.gateway.adapters[platform] = _FakeAdapter()
    rt._stats_lock = threading.Lock()
    rt.stats = {}
    # Cross-surface dedup arbitration is other tests' property; the
    # matrix asserts scope/dispatch truth on this one runtime.
    rt._command_arbitration = lambda message, command: "handle"
    return rt


def _msg(platform, kind, chat_id, sender_id, text, meta=None):
    chat = ChatRef(platform=platform, chat_id=chat_id, kind=kind)
    return SimpleNamespace(
        chat=chat, text=text, sender_id=sender_id, sender=sender_id,
        sender_username="", message_id=uuid.uuid4().hex,
        incoming=True, media=[],
        meta=dict(meta or {}), reply_to="", ts=0, mentioned=False)


# (surface name, platform, kind, chat_id, sender, meta)
SURFACES = [
    ("public group (owner)", "telegram-bot", ChatKind.GROUP, GROUP, OWNER, {}),
    ("public group (member)", "telegram-bot", ChatKind.GROUP, GROUP, STRANGER, {}),
    ("owner DM public bot", "telegram-bot", ChatKind.DM, OWNER, OWNER, {}),
    ("stranger DM public bot", "telegram-bot", ChatKind.DM, STRANGER, STRANGER, {}),
    ("owner DM userbot", "telegram", ChatKind.DM, OWNER, OWNER, {}),
    ("whatsapp group (owner)", "whatsapp", ChatKind.GROUP, "g1",
     OWNER, {"owner_command": True}),
    ("whatsapp group (member)", "whatsapp", ChatKind.GROUP, "g1",
     STRANGER, {}),
    ("whatsapp owner self-chat", "whatsapp", ChatKind.DM, OWNER,
     OWNER, {"self_chat": True}),
    ("whatsapp stranger DM", "whatsapp", ChatKind.DM, STRANGER,
     STRANGER, {}),
]
OWNER_SURFACES = {s[0] for s in SURFACES if "owner" in s[0]}


class ScopeRegistryTests(unittest.TestCase):
    def test_scope_audit_clean(self):
        from nomorals.social.chat import control as _control
        audit = audit_command_scopes(_control)
        self.assertTrue(audit["ok"], audit["findings"])

    def test_scope_matrix_labels(self):
        cases = [
            # (kind, tail, scope, stranger_may, private_reply)
            ("help", "", "public", True, False),
            ("ping", "", "public", True, False),
            ("search", "cats", "public", True, False),
            ("list", "games 1", "public", True, False),
            ("menu", "games", "public", True, False),
            ("read", "go tok n", "continuation", True, False),
            ("read", "go tok c", "continuation", True, False),
            ("read", "get tok pdf", "continuation", True, False),
            ("read", "list", "personal", False, True),
            ("read", "open 1", "personal", False, True),
            ("status", "", "personal", False, True),
            ("flyer", "dress | 20% off", "personal", False, True),
            ("fedauto", "off", "personal", False, True),
            ("keys", "set groq", "personal", False, True),
            ("provision", "groq", "personal", False, True),
            ("balance", "", "public", True, True),
            ("vcf", "", "group_admin", False, False),
            ("approve", "", "group_decision", False, False),
        ]
        for kind, tail, scope, stranger_may, private in cases:
            with self.subTest(kind=kind, tail=tail):
                self.assertEqual(command_scope(kind, tail), scope)
                self.assertEqual(caller_may_run(kind, False, tail),
                                 stranger_may)
                self.assertTrue(caller_may_run(kind, True, tail))
                self.assertEqual(private_reply_required(kind, tail),
                                 private)

    def test_callback_payload_scope(self):
        for payload in ("read go tok n", "read go tok c",
                        "read get tok pdf", "list games 1",
                        "help", "approve", "vcf"):
            self.assertTrue(callback_may_run(payload), payload)
        for payload in ("status", "read list", "keys set groq",
                        "draft:discard:abc"):
            self.assertFalse(callback_may_run(payload), payload)
            self.assertTrue(callback_may_run(payload, is_owner=True),
                            payload)


class GatingIdentityTests(unittest.TestCase):
    def test_owner_dm_any_surface_is_owner_mode(self):
        for platform in ("telegram-bot", "telegram-personal",
                         "telegram", "whatsapp"):
            chat = ChatRef(platform=platform, chat_id=OWNER,
                           kind=ChatKind.DM)
            self.assertEqual(
                gate_decision(chat, is_owner=True,
                              restricted_enabled=True),
                MODE_OWNER, platform)

    def test_group_audience_stays_group_mode(self):
        chat = ChatRef(platform="telegram-bot", chat_id=GROUP,
                       kind=ChatKind.GROUP)
        self.assertEqual(gate_decision(chat, is_owner=True,
                                       restricted_enabled=True),
                         MODE_GROUP)
        stranger_dm = ChatRef(platform="telegram-bot",
                              chat_id=STRANGER, kind=ChatKind.DM)
        self.assertEqual(gate_decision(stranger_dm, is_owner=False,
                                       restricted_enabled=True),
                         MODE_PRIVATE)


class MatrixDispatchTests(unittest.TestCase):
    """Representative commands x surfaces through _process_inner."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        os.environ["NM_SHARED_CLAIMS"] = str(
            Path(self._tmp.name) / "shared-claims.db")
        self.rt = _runtime(Path(self._tmp.name))

    def _run(self, surface, text):
        name, platform, kind, chat_id, sender, meta = surface
        self.rt.gateway.sent.clear()
        for adapter in self.rt.gateway.adapters.values():
            adapter.ephemeral.clear()
        msg = _msg(platform, kind, chat_id, sender, text, meta)
        self.rt._process_inner(msg)
        return msg

    def _all_text(self):
        parts = [t for _p, _k, t in self.rt.gateway.sent]
        for adapter in self.rt.gateway.adapters.values():
            parts += [t for _k, _u, t in adapter.ephemeral]
        return "\n".join(parts)

    def test_public_command_runs_on_every_surface(self):
        for surface in SURFACES:
            with self.subTest(surface=surface[0]):
                self._run(surface, "/ping")
                text = self._all_text()
                self.assertTrue(text.strip(), "no reply")
                self.assertNotIn("just for the owner", text)
                self.assertNotIn("doesn't run here", text)

    def test_catalog_navigation_runs_on_every_surface(self):
        for surface in SURFACES:
            with self.subTest(surface=surface[0]):
                self._run(surface, "/list games")
                text = self._all_text()
                self.assertTrue(text.strip(), "no reply")
                self.assertNotIn("just for the owner", text)
                self.assertNotIn("doesn't run here", text)

    def test_personal_command_owner_runs_stranger_denied(self):
        for surface in SURFACES:
            with self.subTest(surface=surface[0]):
                msg = self._run(surface, "/platforms")
                text = self._all_text()
                self.assertNotIn("doesn't run here", text)
                self.assertNotIn("personal controls stay off", text)
                if surface[0] in OWNER_SURFACES:
                    self.assertNotIn("just for the owner", text)
                    self.assertTrue(text.strip(), "owner got no reply")
                    if surface[2] == ChatKind.GROUP:
                        # Privacy without refusal: the answer was
                        # delivered privately (parity private lane:
                        # DM/self-chat + a pointer in the room, or
                        # an ephemeral stamp), not posted as a
                        # plain group reply.
                        private = (
                            "ephemeral_reply" in msg.meta
                            or any(k.endswith(f":{OWNER}")
                                   for _p, k, _t
                                   in self.rt.gateway.sent)
                            or any(a.ephemeral for a in
                                   self.rt.gateway.adapters.values()))
                        self.assertTrue(private, self.rt.gateway.sent)
                else:
                    self.assertIn("just for the owner", text)

    def test_owner_catalog_full_in_dm_public_in_group(self):
        owner_dm = SURFACES[2]
        self._run(owner_dm, "/list")
        self.assertIn("mode: owner-gated", self._all_text())
        owner_group = SURFACES[0]
        self._run(owner_group, "/list")
        self.assertIn("mode: public", self._all_text())
        self.assertNotIn("mode: owner-gated", self._all_text())


class DocumentPagingTests(unittest.TestCase):
    """The screenshot: document page 1/4, Next/Contents taps."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        os.environ["NM_SHARED_CLAIMS"] = str(
            Path(self._tmp.name) / "shared-claims.db")
        self.tmp = Path(self._tmp.name)
        self.rt = _runtime(self.tmp)
        # Seed a routed document in the public group chat, as the
        # output router does for a long public reply.
        live = self.rt._live_reader()
        body = "\n\n".join(
            f"Section {i}. " + ("word " * 220) for i in range(1, 7))
        plan = live.open_text(
            body, platform="telegram-bot",
            reader_key=f"chat:telegram-bot:{GROUP}",
            title="group document")
        self.assertTrue(plan.token, plan)
        self.token = plan.token

    def _tap(self, sender, verb, platform="telegram-bot",
             kind=ChatKind.GROUP, chat_id=GROUP, token=None):
        self.rt.gateway.sent.clear()
        msg = _msg(platform, kind, chat_id, sender,
                   f"/read go {token or self.token} {verb}",
                   {"callback_query": True, "tapped_message_id": "42"})
        self.rt._process_inner(msg)
        return "\n".join(t for _p, _k, t in self.rt.gateway.sent)

    def test_owner_next_and_contents_page_in_place(self):
        text = self._tap(OWNER, "n")
        self.assertNotIn("doesn't run here", text)
        self.assertNotIn("just for the owner", text)
        self.assertIn("page", text.lower())
        # Contents with the rotated token from the page render.
        import re
        m = re.search(r"read go ([0-9a-f]{12}) c", text)
        self.assertTrue(m, text[-400:])
        contents = self._tap(OWNER, "c", token=m.group(1))
        self.assertIn("contents", contents.lower())
        self.assertNotIn("just for the owner", contents)

    def test_member_next_pages_the_room_document(self):
        text = self._tap(STRANGER, "n")
        self.assertNotIn("just for the owner", text)
        self.assertIn("page", text.lower())

    def test_token_does_not_carry_document_to_another_chat(self):
        text = self._tap(STRANGER, "n", kind=ChatKind.DM,
                         chat_id=STRANGER)
        self.assertIn("different chat", text)

    def test_owner_pages_from_dm_by_identity(self):
        text = self._tap(OWNER, "n", kind=ChatKind.DM, chat_id=OWNER)
        self.assertIn("page", text.lower())
        self.assertNotIn("different chat", text)

    def test_read_desk_stays_personal_for_strangers(self):
        self.rt.gateway.sent.clear()
        msg = _msg("telegram-bot", ChatKind.GROUP, GROUP, STRANGER,
                   "/read list")
        self.rt._process_inner(msg)
        text = "\n".join(t for _p, _k, t in self.rt.gateway.sent)
        self.assertIn("just for the owner", text)


class SecretIntakeGroupTests(unittest.TestCase):
    def test_key_intake_arms_in_owner_dm_not_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = _runtime(Path(tmp))
            msg = _msg("telegram-bot", ChatKind.GROUP, GROUP, OWNER,
                       "/keys set groq")
            reply = rt.handle_control("/keys set groq",
                                      f"telegram-bot:{GROUP}",
                                      message=msg)
            self.assertIn("our DM", str(reply))
            state = rt._provision_state()
            self.assertIn(f"telegram-bot:{OWNER}", state["intakes"])
            self.assertNotIn(f"telegram-bot:{GROUP}", state["intakes"])


class ConfirmGroupTests(unittest.TestCase):
    def test_confirm_prompt_private_and_tap_in_dm_resolves(self):
        # /forget asked in the group: prompt is privatized, and
        # the Confirm tap in the owner's DM resolves the pending
        # (aliased DM key) instead of "nothing to confirm".
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["NM_SHARED_CLAIMS"] = str(
                Path(tmp) / "shared-claims.db")
            rt = _runtime(Path(tmp))
            msg = _msg("telegram-bot", ChatKind.GROUP, GROUP, OWNER,
                       "/forget matrix-probe")
            rt._process_inner(msg)
            # Privatized via the parity private lane: the confirm
            # prompt lands in the owner's DM (ephemeral stamp is
            # the other private form), the room gets only the
            # pointer.
            eph = [t for a in rt.gateway.adapters.values()
                   for _c, _u, t in a.ephemeral]
            dm_texts = [t for _p, k, t in rt.gateway.sent
                        if k.endswith(f":{OWNER}")]
            self.assertTrue(
                any("confirm" in t.lower() for t in eph + dm_texts),
                (eph, rt.gateway.sent))
            dm = _msg("telegram-bot", ChatKind.DM, OWNER, OWNER,
                      "/forget confirm")
            rt._process_inner(dm)
            text = "\n".join(t for _p, _k, t in rt.gateway.sent)
            self.assertNotIn("nothing to confirm", text)


if __name__ == "__main__":
    unittest.main()
