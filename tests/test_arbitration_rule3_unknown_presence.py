"""rule (3): ``admin is False`` without a presence fact is UNKNOWN, not
verified absence.

The flaw: the probe stamps admin standing into the DURABLE store but
presence into the LOCAL store only. A runtime whose local store never
learned the presence fact merges a durable ``bot_admin: False`` with
``bot_present: None`` — and rule (3) read that pair as "verified absent"
and fell through to the claim race, so the userbot (whose MTProto copy
arrives first) answered group commands while a member-but-not-admin bot
was in the room. ``admin is False`` only says "not an admin"; only a
verified ``bot_present is False`` may settle absence. Unknown defers.

Rig copied from tests/test_gapfix_arbitration_stress.py: one userbot
runtime, one shared claims file (so the durable store is wired and
``_claims_are_shared()`` is True — the branch the flaw needs).
"""

import contextlib
import json
import os
import tempfile
import time
from pathlib import Path

import pytest

from nomorals.agents.context import build_context
from nomorals.agents.partner.failures import clear_failures
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.control import parse_control
from nomorals.social.chat.gateway import ChatGateway

_TEST_TMPDIR = (os.environ.get("NM_TEST_TMPDIR")
                or os.environ.get("TMPDIR")
                or os.path.expanduser(
                    "~/workspace/devon-arbitration-rule3-verify"))

OWNER_ID = "4242"
MAIN_BOT_ID = "8133295902"
GROUP_ID = "-1001234567890"
MEMBER_ID = "777"


class RecordingAdapter(ChatAdapter):
    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons=None, reply_keyboard=None,
             parse_mode: str = "") -> SendResult:
        self.sent.append((text, buttons))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")

    def reply(self, message, text: str, **kwargs) -> SendResult:
        self.sent.append((text, kwargs.get("buttons")))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class BareUserbotAdapter(RecordingAdapter):
    """The split-hosting userbot: its own account identity, and
    NO companion bot ids — the documented live shape."""

    _me_username = "peacethefirst"
    _me_id = int(OWNER_ID)


def _context(home: str):
    settings = load_settings(overrides={
        "home": home,
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.enabled": "false",
        "web.bot_username": "Nomorals_bot",
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)
    ws = Path(context.settings.workspace_dir)
    for marker in ("pulse_last_run.json",
                   "pulse_last_run_afternoon.json",
                   "pulse_last_run_evening.json",
                   "pulse_last_run_midnight.json"):
        (ws / marker).write_text(
            json.dumps({"ts": time.time(), "delivered_text": True}),
            encoding="utf-8")
    context.db.execute(
        "INSERT OR REPLACE INTO briefings (id, date, sections_json,"
        " generated_at) VALUES (?, ?, '[]', ?)",
        ("rule3", "2000-01-01", time.time()))
    return context


def _runtime(context, adapters):
    import random

    gateway = ChatGateway(adapters, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    runtime.brain.presence_rng = random.Random(34)
    runtime._typing_enabled = lambda chat: False
    runtime._start_peer_deferral_sweeper = lambda: None
    return runtime


def _msg(platform, *, chat_id, text, incoming, message_id,
         sender_id=OWNER_ID, kind=ChatKind.DM):
    chat = ChatRef(platform=platform, chat_id=chat_id, kind=kind,
                   peer=chat_id)
    msg = ChatMessage(chat=chat, incoming=incoming, text=text,
                      sender="death", message_id=message_id,
                      meta={"is_owner": True})
    msg.sender_id = sender_id
    return msg


def _group_msg(platform, text, message_id, *, sender_id=MEMBER_ID):
    return _msg(platform, chat_id=GROUP_ID, text=text, incoming=True,
                message_id=message_id, sender_id=sender_id,
                kind=ChatKind.GROUP)


def _texts(adapter):
    return [t for t, _b in adapter.sent]


def _pending(runtime):
    return runtime._peer_deferral().pending_count()


def _arbitrate(runtime, message) -> str:
    command = parse_control(message.text)
    assert command is not None, message.text
    return runtime._command_arbitration(message, command)


def _stamp_presence(runtime, group_key, present, admin=None):
    """Write the probe's standing straight into the group
    surface's system_claim record — the same record the probe
    writes."""
    surface = runtime._group_surface()
    claim = dict(surface.store.settings(group_key).get(
        "system_claim") or {})
    claim["bot_present"] = bool(present)
    if admin is not None:
        claim["bot_admin"] = bool(admin)
    surface.update_settings(group_key, system_claim=claim)
    surface.store.save()


def _stamp_durable_admin_only(runtime, group_key, *, admin=False):
    """The live shape: a probe stamped the admin standing into
    the SHARED durable store long ago (the bot a plain member, or
    demoted); this runtime's local store never learned the
    presence fact. Returns the merged claim state."""
    surface = runtime._group_surface()
    assert surface.durable_claims is not None, (
        "the shared claims file must wire the durable store")
    surface.durable_claims.note_bot_admin(
        group_key, bool(admin), bot_jid=MAIN_BOT_ID)
    return surface.claim_state(group_key)


@pytest.fixture
def shared_claims_file(monkeypatch, tmp_path):
    path = tmp_path / "claims.db"
    monkeypatch.setenv("NM_SHARED_CLAIMS", str(path))
    return str(path)


@pytest.fixture
def split_homes(monkeypatch):
    clear_failures()
    home_tmp = tempfile.TemporaryDirectory(prefix="nm-r3-home-",
                                           dir=_TEST_TMPDIR)
    monkeypatch.setenv("HOME", home_tmp.name)
    tmp_a = tempfile.TemporaryDirectory(prefix="nm-r3-a-",
                                        dir=_TEST_TMPDIR)
    yield tmp_a.name
    for tmp in (tmp_a, home_tmp):
        tmp.cleanup()


def _make_runtime(home, adapters):
    ctx = _context(home)
    return _runtime(ctx, adapters), ctx


def _stop(rt):
    with contextlib.suppress(Exception):  # noqa: BLE001 - teardown only
        rt.stop()


# ------------------------------------------------- rule (3): the flaw

def test_rule3_durable_admin_false_without_presence_defers(
        split_homes, shared_claims_file):
    """The flaw: durable ``bot_admin: False`` with NO presence fact
    (``bot_present`` None) — the pair the lossy merge produces —
    is UNKNOWN presence, not verified absence. The userbot must
    defer, never race the claim. On the base it returns "handle"
    and answers while the member bot is in the room."""
    home = split_homes
    ad = {"telegram": BareUserbotAdapter("telegram")}
    rt, _ctx = _make_runtime(home, ad)
    try:
        msg = _group_msg("telegram", "/ping", "r3-1")
        state = _stamp_durable_admin_only(rt, msg.chat.key,
                                          admin=False)
        assert state["bot_present"] is None, state
        assert state["bot_admin"] is False, state
        assert _arbitrate(rt, msg) == "defer"
    finally:
        _stop(rt)


def test_rule3_durable_admin_false_without_presence_intake_defers(
        split_homes, shared_claims_file):
    """Same state through intake: the userbot sends nothing and
    registers a deferral. On the base it answers at once."""
    home = split_homes
    ad = {"telegram": BareUserbotAdapter("telegram")}
    rt, _ctx = _make_runtime(home, ad)
    try:
        msg = _group_msg("telegram", "/ping", "r3-2")
        _stamp_durable_admin_only(rt, msg.chat.key, admin=False)
        rt._process_inner(msg)
        assert _texts(ad["telegram"]) == [], (
            "the userbot must not answer a group command on "
            "unknown presence")
        assert _pending(rt) == 1, "the userbot must defer"
    finally:
        _stop(rt)


def test_rule3_bare_admin_stamp_without_presence_defers(
        split_homes, shared_claims_file):
    """The old gapfix192 setup — a bare ``note_bot_admin(key,
    False)`` with no presence stamp — is UNKNOWN presence, not
    verified absence: the probe stamps exactly that admin=False
    for a plain member bot too. The userbot must defer. (The
    gapfix192 pin of this setup as "verified absent" was the
    flaw itself; it now stamps the departure — presence False —
    to mean absent.)"""
    home = split_homes
    ad = {"telegram": BareUserbotAdapter("telegram")}
    rt, _ctx = _make_runtime(home, ad)
    try:
        msg = _group_msg("telegram", "/ping", "r3-6")
        surface = rt._group_surface()
        surface.note_bot_admin(msg.chat.key, False,
                               bot_jid=MAIN_BOT_ID)
        state = surface.claim_state(msg.chat.key)
        assert state["bot_present"] is None, state
        assert state["bot_admin"] is False, state
        assert _arbitrate(rt, msg) == "defer"
    finally:
        _stop(rt)


# ------------------------------------------------- rule (3): the guards

def test_rule3_member_bot_present_not_admin_stands_down(
        split_homes, shared_claims_file):
    """Guard: a VERIFIED present member bot (present True, admin
    False) still stands the userbot down. The fix must not turn a
    known member into an unknown."""
    home = split_homes
    ad = {"telegram": BareUserbotAdapter("telegram")}
    rt, _ctx = _make_runtime(home, ad)
    try:
        msg = _group_msg("telegram", "/ping", "r3-3")
        _stamp_presence(rt, msg.chat.key, True, admin=False)
        state = rt._group_surface().claim_state(msg.chat.key)
        assert state["bot_present"] is True, state
        assert state["bot_admin"] is False, state
        assert _arbitrate(rt, msg) == "down"
    finally:
        _stop(rt)


def test_rule3_verified_absent_still_races(
        split_homes, shared_claims_file):
    """Guard: a VERIFIED absent bot (present False — the probe
    stamped not-a-member) still falls through to the claim race.
    Only the presence fact settles absence."""
    home = split_homes
    ad = {"telegram": BareUserbotAdapter("telegram")}
    rt, _ctx = _make_runtime(home, ad)
    try:
        msg = _group_msg("telegram", "/ping", "r3-4")
        _stamp_presence(rt, msg.chat.key, False, admin=False)
        state = rt._group_surface().claim_state(msg.chat.key)
        assert state["bot_present"] is False, state
        assert _arbitrate(rt, msg) == "handle"
    finally:
        _stop(rt)


def test_rule3_fully_unknown_still_defers(
        split_homes, shared_claims_file):
    """Guard: no stamps at all (present None, admin None) still
    defers, as before."""
    home = split_homes
    ad = {"telegram": BareUserbotAdapter("telegram")}
    rt, _ctx = _make_runtime(home, ad)
    try:
        msg = _group_msg("telegram", "/ping", "r3-5")
        state = rt._group_surface().claim_state(msg.chat.key)
        assert state["bot_present"] is None, state
        assert state["bot_admin"] is None, state
        assert _arbitrate(rt, msg) == "defer"
    finally:
        _stop(rt)


# --------------------------------------- send side: the same shape

def test_send_prefers_bot_admin_false_without_presence_yields(
        split_homes, shared_claims_file):
    """Same flaw on the send side: with presence unknown and
    admin False, the owner surface must still yield a system send
    to the bot (it may be a member, and the bot is the
    deterministic sender). On the base it returns False and the
    owner sends as the userbot."""
    home = split_homes
    ad = {"telegram": BareUserbotAdapter("telegram")}
    rt, _ctx = _make_runtime(home, ad)
    try:
        key = f"telegram:{GROUP_ID}"
        _stamp_durable_admin_only(rt, key, admin=False)
        assert rt._system_send_prefers_bot(
            rt._group_surface(), key, "telegram") is True
    finally:
        _stop(rt)


def test_send_prefers_bot_member_bot_yields(
        split_homes, shared_claims_file):
    """Guard: a verified present member bot is yielded to. On the
    base the admin=False read defeats the yield too."""
    home = split_homes
    ad = {"telegram": BareUserbotAdapter("telegram")}
    rt, _ctx = _make_runtime(home, ad)
    try:
        key = f"telegram:{GROUP_ID}"
        _stamp_presence(rt, key, True, admin=False)
        assert rt._system_send_prefers_bot(
            rt._group_surface(), key, "telegram") is True
    finally:
        _stop(rt)


def test_send_prefers_bot_verified_absent_does_not_yield(
        split_homes, shared_claims_file):
    """Guard: a verified absent bot is not yielded to — the owner
    surface sends."""
    home = split_homes
    ad = {"telegram": BareUserbotAdapter("telegram")}
    rt, _ctx = _make_runtime(home, ad)
    try:
        key = f"telegram:{GROUP_ID}"
        _stamp_presence(rt, key, False, admin=False)
        assert rt._system_send_prefers_bot(
            rt._group_surface(), key, "telegram") is False
    finally:
        _stop(rt)
