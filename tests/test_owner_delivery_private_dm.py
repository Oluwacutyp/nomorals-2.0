"""Owner delivery: the third-person-DM defects (2026-12-06 owner report).

Two defects, both failing-first on the pristine base 918148c1:

A. An honest-failure line for a command typed in a third person's DM
   was sent to THAT DM (a third person's chat) — owner-directed text
   reaching another person. It must go to the owner's own destinations
   only (Saved Messages, else the bot DM), never to the triggering chat.

B. An operator command typed in a bot-less personal DM deferred forever:
   the echo branch arbitrated "handle" but deferred anyway, waiting on
   a primary that is not in that chat. With the peer positively stamped
   a human (``peer_is_bot=False``, as the live adapter stamps it), the
   echo must execute at once.

Rig copied from tests/test_dupfix5_route1.py (split-homes shape) and
tests/test_cmdsilence_owner_commands.py (context builder).
"""

import json
import os
import random
import tempfile
import time
from pathlib import Path

import pytest

from nomorals.agents.context import build_context
from nomorals.agents.partner.failures import clear_failures
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.partner import chat_modes
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway

# None = tempfile's own default dir. The old fallback named a
# workspace dir that does not exist on a fresh checkout, so
# every test errored at setup whenever TMPDIR was unset
# (env -i campaign legs) instead of running.
_TEST_TMPDIR = (os.environ.get("NM_TEST_TMPDIR")
                or os.environ.get("TMPDIR")
                or None)

OWNER_ID = "4242"
PERSONAL_BOT_ID = 888
THIRD_PERSON_ID = "555000111"


class RecordingAdapter(ChatAdapter):
    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons=None, reply_keyboard=None,
             parse_mode: str = "", fresh: bool = False,
             output_kind=None, output_meta=None,
             origin_command=None, mentions=None,
             buttons_form: str = "") -> SendResult:
        # The gateway's declared-only seam, mirrored: the
        # DestRecording subclasses take **kwargs (so the gateway
        # offers them fresh/output_kind/...), and this parent
        # must accept what they forward — when it didn't, every
        # send raised TypeError AFTER recording, the retry layer
        # re-sent, and one /ping landed three times (wave67).
        self.sent.append((text, buttons))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")

    def reply(self, message, text: str, **kwargs) -> SendResult:
        self.sent.append((text, kwargs.get("buttons")))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class DestRecordingUserbotAdapter(RecordingAdapter):
    """The userbot, recording WHERE each send went — the destination
    is the whole point of defect A. Carries the owner's own id, so
    Saved Messages resolves."""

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
        ("owner-delivery", "2000-01-01", time.time()))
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


def _third_person_echo(text, message_id, *, stamped=True):
    """The owner's own command in a third person's DM, as the live
    MTProto adapter delivers it: an own-echo, incoming=False, with
    the peer_is_bot stamp the adapter always sets (False: she is a
    human). Unstamped when stamped=False."""
    return _msg("telegram", chat_id=THIRD_PERSON_ID, text=text,
                incoming=False, message_id=message_id, own=True,
                peer_is_bot=False if stamped else None)


def _bot_dm_echo(text, message_id):
    """The owner's command in the personal bot's DM, stamped as the
    live adapter stamps it: the peer IS a bot."""
    return _msg("telegram", chat_id=str(PERSONAL_BOT_ID), text=text,
                incoming=False, message_id=message_id, own=True,
                peer_is_bot=True)


@pytest.fixture()
def userbot_home(monkeypatch):
    """One userbot runtime on a temp home; the chat-modes store
    pointed at a temp file so no real store is touched."""
    clear_failures()
    home_tmp = tempfile.TemporaryDirectory(prefix="nm-od-home-",
                                          dir=_TEST_TMPDIR)
    monkeypatch.setenv("HOME", home_tmp.name)
    modes_tmp = tempfile.TemporaryDirectory(prefix="nm-od-modes-",
                                            dir=_TEST_TMPDIR)
    monkeypatch.setenv(
        "NOMORALS_CHAT_MODES_PATH",
        os.path.join(modes_tmp.name, "chat_modes.json"))
    ctx = _context(home_tmp.name)
    ad = {"telegram": DestRecordingUserbotAdapter("telegram")}
    rt = _runtime(ctx, ad)
    yield rt, ad["telegram"], ctx
    try:
        rt.stop()
    except Exception as exc:  # noqa: BLE001 - teardown only
        assert isinstance(exc, Exception)
    ctx.close()
    home_tmp.cleanup()
    modes_tmp.cleanup()


def _honest_lines(by_chat, chat_key):
    return [t for k, t in by_chat
            if k == chat_key and "couldn't tell whether" in t]


# ── Defect A: the honest line's destination ────────────────────────────

def test_honest_line_never_lands_in_third_person_chat(userbot_home):
    """Defect A, end to end: the owner's /ping in a third-person DM
    defers (unstamped echo — the pre-stamp shape), the shared store
    is down, the blind sweep ends it in an honest failure. The line
    must land in Saved Messages (telegram:4242) and NEVER in her
    chat (telegram:777).

    Failing-first: on the pristine base the line is sent to
    message.chat — her DM — so the Saved-Messages assert fails and
    the her-chat assert fails.
    """
    rt, ad, _ctx = userbot_home
    rt._shared_claims_db = lambda: None
    rt._process_inner(_third_person_echo("/ping", "a1", stamped=False))
    assert ad.by_chat == []
    assert rt._peer_deferral().pending_count() == 1
    rt._sweep_peer_deferrals(now=time.time() + 700)
    assert _honest_lines(ad.by_chat, f"telegram:{THIRD_PERSON_ID}") == [], (
        "the honest line must never reach a third person.s chat: "
        f"{ad.by_chat}")
    saved = _honest_lines(ad.by_chat, f"telegram:{OWNER_ID}")
    assert len(saved) == 1, (
        "the honest line must reach Saved Messages exactly once: "
        f"{ad.by_chat}")
    assert "/ping" in saved[0]


def test_honest_line_falls_back_to_bot_dm(userbot_home):
    """Defect A, fallback: no userbot adapter on this gateway, so
    Saved Messages cannot resolve — the line must fall back to the
    owner's DM with the bot (telegram-bot:4242), still never to the
    triggering chat."""
    rt, _ad, ctx = userbot_home
    bot_ad = DestRecordingBotAdapter("telegram-bot", PERSONAL_BOT_ID,
                                     "De_von_bot")
    rt.gateway.adapters = {"telegram-bot": bot_ad}
    rt._owner_registry().seed(telegram_ids=(OWNER_ID,))
    assert rt._owner_registry().identities("telegram") == [OWNER_ID]
    msg = _third_person_echo("/ping", "a2", stamped=False)
    record = {"kind": "ping", "chat_key": f"telegram:{THIRD_PERSON_ID}",
              "platform": "telegram", "claim_key": "",
              "turn_kind": "command", "message": msg}
    rt._honest_failover_failure(record, msg, reason="store_down")
    bot_lines = [t for k, t in bot_ad.by_chat
                 if k == "telegram-bot:4242"
                 and "couldn't tell whether" in t]
    assert len(bot_lines) == 1, (
        f"the honest line must reach the bot DM exactly once: "
        f"{bot_ad.by_chat}")
    assert "/ping" in bot_lines[0]
    assert [t for k, t in bot_ad.by_chat
            if "couldn't tell whether" in t
            and k != "telegram-bot:4242"] == []


# ── Defect B: the command itself ──────────────────────────────────────

def test_third_person_dm_command_executes_games_only_off(userbot_home):
    """Defect B: the owner's /ping in a third-person DM, peer
    positively stamped human, executes at once — "pong" in her chat
    (the answer belongs in the room), no deferral left pending.

    Failing-first: on the pristine base the echo defers and nothing
    is ever sent.
    """
    rt, ad, _ctx = userbot_home
    rt._process_inner(_third_person_echo("/ping", "b1"))
    assert rt._peer_deferral().pending_count() == 0
    replies = [t for k, t in ad.by_chat
               if k == f"telegram:{THIRD_PERSON_ID}"]
    assert len(replies) == 1, f"the command must answer once: {replies}"
    assert "pong" in replies[0]


def test_third_person_dm_command_executes_games_only_on(userbot_home):
    """Defect B with games-only ON in that DM: the mode silences
    normal chat, it never swallows the operator's commands — the
    same /ping still executes at once."""
    rt, ad, _ctx = userbot_home
    chat_modes.set_chat_mode(f"telegram:{THIRD_PERSON_ID}", "games_only")
    assert chat_modes.is_games_only(f"telegram:{THIRD_PERSON_ID}")
    rt._process_inner(_third_person_echo("/ping", "b2"))
    assert rt._peer_deferral().pending_count() == 0
    replies = [t for k, t in ad.by_chat
               if k == f"telegram:{THIRD_PERSON_ID}"]
    assert len(replies) == 1, f"the command must answer once: {replies}"
    assert "pong" in replies[0]


def test_bot_dm_echo_still_defers(userbot_home):
    """Constraint (c): the same command in a chat WITH a bot copy —
    the personal bot's DM, peer stamped a bot — still defers. No
    reply at once, one pending deferral. No double-answer."""
    rt, ad, _ctx = userbot_home
    rt._process_inner(_bot_dm_echo("/ping", "c1"))
    assert ad.by_chat == []
    assert rt._peer_deferral().pending_count() == 1
