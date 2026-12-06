"""Owner error dumps must never land in a third person's DM (2026-12-06).

Phase 1 (485cd766) fixed only the honest-failure LINE. The dumps persist,
so they come from other paths — all failing-first here on the pristine base
381ba6aa:

(a) Notifier pushes: `_deliver` sends to EVERY target resolved from
    `owner_chats`. A third-person DM id in that list fans every error
    dump out to that DM (and a bare id fans out to every running
    platform). The dump must land in the owner's own destinations only.
(b) `_notify_owner` sends to the FIRST identity in `owner.json`
    without checking it IS the owner.
(c) A command that blows up in a third person's DM gets its error reply
    IN THAT DM (`_run_control_command`'s "blew up" reply).
(d) A legitimate owner target still receives the dump (no silent
    swallowing); with no valid destination the dump is journal-only
    with a loud log, never a third person's DM.

"Third person" throughout means any DM peer who is not the owner and
not one of Devon's bots. OWNER_ID ("4242") is the owner; THIRD_ID
("555000111") is a third person's DM. Rig for part 2 copied from
tests/test_owner_delivery_private_dm.py.
"""

import json
import os
import random
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.agents.context import build_context
from nomorals.agents.notifier import Notifier
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway

_TEST_TMPDIR = (os.environ.get("NM_TEST_TMPDIR")
                or os.environ.get("TMPDIR")
                or os.path.expanduser("~/workspace/devon-owner-dumps-verify"))

OWNER_ID = "4242"
PERSONAL_BOT_ID = 888
THIRD_ID = "555000111"


# ── part 1: Notifier._deliver ─────────────────────────────────────────────

class _RecordingGateway:
    """Minimal gateway double: status + registry + send, all recorded."""

    def __init__(self, *, running=("telegram-bot", "telegram"),
                 registry=None, saved_ref=None):
        self._running = set(running)
        self._registry = registry or {}
        self._saved_ref = saved_ref
        self.sent: list = []
        self.adapters = {}
        if saved_ref is not None:
            self.adapters["telegram"] = SimpleNamespace(
                saved_messages_ref=lambda: saved_ref)

    def status(self):
        return {p: {"running_in_session": True}
                for p in self._running}

    def platforms_for_chat_id(self, chat_id):
        return list(self._registry.get(str(chat_id), []))

    def send(self, platform, chat, text, **kwargs):
        self.sent.append((str(platform), chat.key, str(text)))
        return SendResult(ok=True, platform=str(platform),
                          message_id=f"m{len(self.sent)}")


def _notifier_ctx(owner_chats, owner_sender_ids="4242"):
    partner = SimpleNamespace(owner_chats=owner_chats,
                              owner_sender_ids=owner_sender_ids)
    return SimpleNamespace(db=None,
                           settings=SimpleNamespace(partner=partner))


@pytest.fixture()
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))


def _sends_to(sent, chat_key):
    return [s for s in sent if s[1] == chat_key]


def test_notifier_drops_third_person_dm_target(_isolated_home):
    """(a1) owner_chats holds a third-person DM id next to the owner's:
    the dump reaches the owner only, never that DM."""
    gw = _RecordingGateway()
    n = Notifier(_notifier_ctx(f"telegram-bot:{THIRD_ID}, telegram-bot:4242"), gw)
    outcome = n._deliver("update", "self-update failed", "boom detail")
    assert _sends_to(gw.sent, f"telegram-bot:{THIRD_ID}") == []
    assert _sends_to(gw.sent, "telegram-bot:4242") != []
    assert any(a.get("chat_id") == THIRD_ID
               and a.get("state") in ("skipped", "failed")
               for a in outcome.attempts)


def test_notifier_all_targets_third_person_sends_nothing(_isolated_home):
    """(a2) owner_chats holds ONLY a third-person DM id: nothing is
    sent anywhere; the dump is journal-only, never a third person's DM."""
    gw = _RecordingGateway()
    n = Notifier(_notifier_ctx(f"telegram-bot:{THIRD_ID}"), gw)
    outcome = n._deliver("update", "self-update failed", "boom detail")
    assert gw.sent == []
    assert outcome.attempts != []


def test_notifier_bare_third_person_id_fans_out_nowhere(_isolated_home):
    """(a3) a BARE third-person id in owner_chats: the old resolver
    fanned it out to telegram-bot + telegram + discord. Zero sends."""
    gw = _RecordingGateway()
    n = Notifier(_notifier_ctx(THIRD_ID), gw)
    n._deliver("update", "self-update failed", "boom detail")
    assert [s for s in gw.sent if s[1].endswith(f":{THIRD_ID}")] == []
    assert gw.sent == []


def test_notifier_legit_owner_target_still_delivers(_isolated_home):
    """(d) a legitimate owner target still receives the dump — the fix
    must not swallow owner traffic."""
    gw = _RecordingGateway()
    n = Notifier(_notifier_ctx("telegram-bot:4242"), gw)
    outcome = n._deliver("update", "self-update failed", "boom detail")
    assert _sends_to(gw.sent, "telegram-bot:4242") != []
    assert any(a.get("state") == "sent" for a in outcome.attempts)


# ── part 2: runtime rig (copied from test_owner_delivery_private_dm) ─────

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


class DestRecordingUserbotAdapter(RecordingAdapter):
    """The userbot, recording WHERE each send went. Carries the
    owner's own id, so Saved Messages resolves."""

    _me_username = "peacethefirst"
    _me_id = int(OWNER_ID)

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.by_chat: list = []

    def send(self, chat: ChatRef, text: str, **kwargs) -> SendResult:
        self.by_chat.append((chat.key, text))
        return super().send(chat, text, **kwargs)

    def saved_messages_ref(self) -> ChatRef:
        return ChatRef(platform=self.name, chat_id=str(self._me_id),
                       kind=ChatKind.DM, title="Saved Messages")


class DestRecordingBotAdapter(RecordingAdapter):
    """A Bot API adapter, recording destinations like the userbot."""

    def __init__(self, name: str, bot_id: int, username: str) -> None:
        super().__init__(name)
        self._bot_id = bot_id
        self._bot_username = username
        self.by_chat: list = []

    def send(self, chat: ChatRef, text: str, **kwargs) -> SendResult:
        self.by_chat.append((chat.key, text))
        return super().send(chat, text, **kwargs)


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
        ("owner-dumps", "2000-01-01", time.time()))
    return context


def _runtime(context, adapters):
    gateway = ChatGateway(adapters, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    runtime.brain.presence_rng = random.Random(34)
    runtime._typing_enabled = lambda chat: False
    return runtime


def _msg(platform, *, chat_id, text, incoming, message_id,
         sender_id=OWNER_ID, own=False, peer_is_bot=None,
         kind=ChatKind.DM):
    chat = ChatRef(platform=platform, chat_id=chat_id, kind=kind,
                   peer=chat_id)
    meta: dict = {"is_owner": True}
    if own:
        meta["own_message"] = True
        meta["from_owner"] = True
    if peer_is_bot is not None:
        meta["peer_is_bot"] = peer_is_bot
    msg = ChatMessage(chat=chat, incoming=incoming, text=text,
                      sender="death", message_id=message_id, meta=meta)
    msg.sender_id = sender_id
    return msg


def _third_person_echo(text, message_id):
    """The owner's own command in a third person's DM, as the live
    MTProto adapter delivers it: an own-echo, incoming=False, with
    the peer_is_bot stamp the adapter always sets (False: a human)."""
    return _msg("telegram", chat_id=THIRD_ID, text=text,
                incoming=False, message_id=message_id, own=True,
                peer_is_bot=False)


@pytest.fixture()
def userbot_home(monkeypatch):
    """One userbot runtime on a temp home."""
    home = tempfile.mkdtemp(prefix="nm-owner-dumps-", dir=_TEST_TMPDIR)
    monkeypatch.setenv("NM_HOME", home)
    context = _context(home)
    ub = DestRecordingUserbotAdapter("telegram")
    bot = DestRecordingBotAdapter("telegram-bot", PERSONAL_BOT_ID,
                                  "Nomorals_bot")
    runtime = _runtime(context, {"telegram": ub, "telegram-bot": bot})
    yield {"runtime": runtime, "ub": ub, "bot": bot,
           "context": context}
    context.db.close()


def _owner_json(context, identities, runtime=None):
    """Pre-seed owner.json before the runtime first reads it."""
    root = Path(context.settings.workspace_dir) / "data" / "social"
    root.mkdir(parents=True, exist_ok=True)
    (root / "owner.json").write_text(json.dumps({
        "identities": identities, "handles": [], "sudo": {},
        "deputies": {}, "mark_text": "", "audit": []}),
        encoding="utf-8")
    if runtime is not None:
        # Force a fresh load of the seeded file (the registry is
        # cached on first use).
        runtime._owner_registry_obj = None


def test_notify_owner_wrong_first_identity_skipped(userbot_home):
    """(b) owner.json's first telegram identity is a third person:
    _notify_owner must NOT send there — it skips to the first VALID
    identity (the owner) instead. Nothing ever reaches the third
    person's DM."""
    rt = userbot_home["runtime"]
    bot = userbot_home["bot"]
    _owner_json(userbot_home["context"],
                {"telegram": [THIRD_ID, OWNER_ID]}, runtime=rt)
    assert rt._notify_owner("owner line", platform="telegram") is True
    assert [c for c, _ in bot.by_chat
            if c == f"telegram-bot:{THIRD_ID}"] == []
    assert [c for c, _ in bot.by_chat
            if c == f"telegram-bot:{OWNER_ID}"] != []


def test_notify_owner_no_valid_identity_sends_nothing(userbot_home):
    """(b2) every identity in owner.json is a third person: nothing
    is sent anywhere; _notify_owner returns False (journal-only)."""
    rt = userbot_home["runtime"]
    bot = userbot_home["bot"]
    _owner_json(userbot_home["context"], {"telegram": [THIRD_ID, "999"]},
                runtime=rt)
    assert rt._notify_owner("owner line", platform="telegram") is False
    assert bot.by_chat == []


def test_notify_owner_valid_first_identity_delivers(userbot_home):
    """(b, positive control) the first identity IS the owner: the
    line goes to the bot DM as before."""
    rt = userbot_home["runtime"]
    bot = userbot_home["bot"]
    _owner_json(userbot_home["context"], {"telegram": [OWNER_ID]},
                runtime=rt)
    assert rt._notify_owner("owner line", platform="telegram") is True
    assert [c for c, _ in bot.by_chat
            if c == f"telegram-bot:{OWNER_ID}"] != []


def test_blew_up_reply_never_in_third_person_dm(userbot_home,
                                                monkeypatch):
    """(c) a command that blows up in a third person's DM: the error
    (type, message, diagnosis) must never reach that room. The owner
    gets the full error in Saved Messages; the room gets at most a
    neutral line with no system internals."""
    from nomorals.social.chat.control import parse_control

    rt = userbot_home["runtime"]
    ub = userbot_home["ub"]

    def _raising(*args, **kwargs):
        raise RuntimeError("boom-diagnosis-SECRET")

    monkeypatch.setattr(rt, "handle_control", _raising)
    msg = _third_person_echo("/ping", "m1")
    rt._run_control_command(msg, parse_control("/ping"))

    room = [t for _, t in ub.by_chat
            if _.endswith(f":{THIRD_ID}")]
    assert not any("blew up" in t or "boom-diagnosis-SECRET" in t
                   for t in room), f"error internals leaked in-room: {room!r}"
    saved = [t for c, t in ub.by_chat
             if c == f"telegram:{OWNER_ID}"]
    assert any("blew up" in t for t in saved), (
        "the blown-up error never reached the owner's Saved Messages")
