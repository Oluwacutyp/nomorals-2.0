"""Lane 181 (gapfix181) — the /help double-reply REGRESSION repair.

Owner 2026-11-30 00:44 MST, on the a1776071 fix: "Your supposed
fix didn't fix shit but made it even worse." Owner 2026-11-30
05:41 MST, with a screenshot of two Devon help outputs in the
Telegram group "Devon" for one /help@Nomorals_bot: "Not only
help this time around."

The trace (SURVEY.md): mode A, from the LIVE composition, not
the old rig. The a1776071 ground (c) scans EVERY adapter in the
gateway for a _bot_id — but build_adapters builds every enabled
platform into ONE gateway, so the live box gateway holds the
MTProto userbot AND both Bot API bots at once (the documented
telegram,telegram-bot shape; the code default enables all of
them). In that mixed gateway the userbot's copy of a member's
group command takes the bot's 3s window beside the bot copy,
and with Bot API poll lag its failover fires before the bot's
answer lands — every group command doubles, not only /help.
The old rig modelled the runtimes as homogeneous (box = bot
surfaces only, phone = owner surfaces only), so the global scan
looked right there; it never was, for the mixed gateway.

The repair: ground (c) proves a bot surface from the RECEIVING
adapter alone — the platform's own adapter carrying _bot_id
(Telegram Bot API surfaces), or, for WhatsApp (which never
carries _bot_id), the adapter's own JID when the owner registry
proves it is not the owner's (_whatsapp_bot_account_id). An
adapter on another platform proves nothing about this copy.
The same platform-role rule the plain-text path already uses
(BOT_PLATFORMS in group_surface.py).

Rig: ONE runtime with the live mixed gateway (userbot +
telegram-bot + telegram-personal + the bot's WhatsApp adapter),
and one runtime with the userbot-only shape (userbot + the
owner's WhatsApp adapter, no bot adapter anywhere). The
sweeper thread is disabled; tests drive the sweep explicitly
with injected times. The failing-first tests fail on the
a1776071 pristine (both windows 3s / both answers) and pass
on the repaired HEAD.
"""

import contextlib
import json
import os
import tempfile
import time
import types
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
from nomorals.social.chat.gateway import ChatGateway

_TEST_TMPDIR = (os.environ.get("NM_TEST_TMPDIR")
                or os.environ.get("TMPDIR")
                or os.path.expanduser(
                    "~/workspace/help-double-repair-verify/tmp"))

OWNER_WA_JID = "2348164302080@s.whatsapp.net"
OWNER_WA_LID = "277249332879413@lid"
BOT_WA_JID = "8133295902@s.whatsapp.net"
MEMBER_WA_JID = "2348031112222@s.whatsapp.net"
MAIN_BOT_ID = 8133295902
PERSONAL_BOT_ID = 8647356776
OWNER_TG_ID = 5478650254
MEMBER_TG_ID = "111222333"
TG_GROUP_ID = "-1001234567890"
GROUP_JID = "120363025456789012@g.us"
GROUP_KEY = f"whatsapp:{GROUP_JID}"

HELP_ANSWER = "this group — what I do here"


class CaptureAdapter(ChatAdapter):
    """Records every send as (text, reply_to, buttons)."""

    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons=None, reply_keyboard=None,
             parse_mode: str = "") -> SendResult:
        self.sent.append((text, reply_to, buttons))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")

    def reply(self, message, text: str, **kwargs) -> SendResult:
        self.sent.append((text, kwargs.get("reply_to", ""), None))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class WaUserbotAdapter(CaptureAdapter):
    """The split-hosting userbot: its own account identity (the
    OWNER's JID/LID), and NO companion bot ids — the live shape."""

    def __init__(self, name: str = "whatsapp") -> None:
        super().__init__(name)
        self.user_jid = OWNER_WA_JID
        self.user_lid = OWNER_WA_LID


class WaBotAdapter(CaptureAdapter):
    """The bot surface's WhatsApp adapter: its own account is the
    BOT's JID. It carries no ``_bot_id`` — the live shape (the
    WhatsApp adapter never sets one)."""

    def __init__(self, name: str = "whatsapp") -> None:
        super().__init__(name)
        self.user_jid = BOT_WA_JID
        self.user_lid = ""


class BotApiAdapter(CaptureAdapter):
    """A Telegram Bot API adapter: carries ``_bot_id`` — the
    positive proof this runtime is a bot surface."""

    def __init__(self, name: str = "telegram-bot",
                 bot_id: int = MAIN_BOT_ID) -> None:
        super().__init__(name)
        self._bot_id = bot_id
        self._bot_username = ("Nomorals_bot" if name == "telegram-bot"
                              else "De_von_bot")


class TgUserbotAdapter(CaptureAdapter):
    """The live MTProto userbot: its own account is the OWNER's
    Telegram id, companion bot ids set, and NO ``_bot_id`` — the
    live shape. In a mixed gateway it sits beside the bot
    adapters; that is exactly what the a1776071 ground (c) got
    wrong."""

    def __init__(self, name: str = "telegram") -> None:
        super().__init__(name)
        self._me_id = OWNER_TG_ID
        self._me_username = "peacethefirst"
        self._companion_bot_ids = frozenset(
            {MAIN_BOT_ID, PERSONAL_BOT_ID})
        self._companion_bot_id = MAIN_BOT_ID


def _context(home: str):
    overrides = {
        "home": home,
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.enabled": "false",
        "web.bot_username": "Nomorals_bot",
    }
    settings = load_settings(overrides=overrides)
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
        ("gapfix181", "2000-01-01", time.time()))
    return context


def _runtime(context, adapters):
    gateway = ChatGateway(adapters, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    import random
    runtime.brain.presence_rng = random.Random(34)
    runtime._typing_enabled = lambda chat: False
    # Deterministic failover clock: the tests drive the sweep
    # explicitly with injected times; the sweeper thread must not
    # fire on real time behind them.
    runtime._start_peer_deferral_sweeper = lambda: None
    return runtime


def _msg(text, message_id, *, incoming, sender_id, reply_to="",
         own=False):
    chat = ChatRef(platform="whatsapp", chat_id=GROUP_JID,
                   kind=ChatKind.GROUP, peer=GROUP_JID)
    meta: dict = {}
    if own:
        meta["own_message"] = True
        meta["from_owner"] = True
    if reply_to:
        meta["reply_to"] = reply_to
    msg = ChatMessage(chat=chat, incoming=incoming, text=text,
                      sender="death", message_id=message_id, meta=meta)
    msg.sender_id = sender_id
    if reply_to:
        msg.reply_to = reply_to
    return msg


def _wa_post(text, message_id, *, sender_id, reply_to=""):
    """An incoming group post on a runtime's stream."""
    return _msg(text, message_id, incoming=True, sender_id=sender_id,
                reply_to=reply_to)


def _wa_echo(text, message_id):
    """The owner's own command in the group, as the userbot sees it."""
    return _msg(text, message_id, incoming=False,
                sender_id=OWNER_WA_JID, own=True)


def _tg_msg(text, message_id, *, platform, incoming, sender_id,
            reply_to="", own=False):
    """A Telegram group post on the named platform's stream —
    ``telegram`` is the userbot's copy, ``telegram-bot`` /
    ``telegram-personal`` the Bot API copy of the same message."""
    chat = ChatRef(platform=platform, chat_id=TG_GROUP_ID,
                   kind=ChatKind.GROUP, peer=TG_GROUP_ID)
    meta: dict = {}
    if own:
        meta["own_message"] = True
        meta["from_owner"] = True
    if reply_to:
        meta["reply_to"] = reply_to
    msg = ChatMessage(chat=chat, incoming=incoming, text=text,
                      sender="member", message_id=message_id, meta=meta)
    msg.sender_id = sender_id
    if reply_to:
        msg.reply_to = reply_to
    return msg


def _tg_post(text, message_id, *, platform, sender_id, reply_to=""):
    """An incoming Telegram group post on a platform's stream."""
    return _tg_msg(text, message_id, platform=platform,
                   incoming=True, sender_id=sender_id,
                   reply_to=reply_to)


def _tg_echo(text, message_id):
    """The owner's own command in the group, as the userbot sees it."""
    return _tg_msg(text, message_id, platform="telegram",
                   incoming=False, sender_id=str(OWNER_TG_ID),
                   own=True)


def _pending(runtime):
    return runtime._peer_deferral().pending_count()


def _window(runtime):
    """The window_s of this runtime's single pending deferral."""
    pending = runtime._peer_deferral()._pending
    assert len(pending) == 1, (
        f"expected exactly one pending deferral, got {len(pending)}")
    (record,) = list(pending.values())
    return float(record.get("window_s") or 0.0)


def _created(runtime):
    """The created_at of this runtime's single pending deferral.

    Sweep times anchor to it, not to a wall-clock captured
    before delivery: under load a delivery can take longer
    than the 0.5s margin between a 3s window and a +3.5s
    sweep, and the test would flake on timing instead of
    testing the window. Anchored, the sweep is exact."""
    pending = runtime._peer_deferral()._pending
    assert len(pending) == 1, (
        f"expected exactly one pending deferral, got {len(pending)}")
    (record,) = list(pending.values())
    return float(record.get("created_at") or 0.0)


def _stop(rt):
    with contextlib.suppress(Exception):  # noqa: BLE001 - teardown only
        rt.stop()


def _stub(rt, ran):
    def _run(message, parsed):
        ran.append((str(getattr(message, "text", "") or ""),
                    str(getattr(parsed, "kind", "") or "")))
        # Mirror the real send path: a handled command
        # records its answer claim on this runtime.
        with contextlib.suppress(Exception):
            rt._record_command_answer(message)
    rt._run_control_command = _run  # type: ignore[method-assign]
    # The bot copy's DIRECT handle path does not go through
    # _run_control_command: a public command on telegram-bot
    # is dispatched inline (runtime.py:2541) via handle_control,
    # whose reply the caller sends. Stub that seam too, so a
    # direct handle records exactly like a sweep failover —
    # the count of /help handlings is the same either way.
    def _handle_control(text, chat_key, **kw):
        kind = ("help" if str(text).strip().startswith("/help")
                else "?")
        ran.append((str(text), kind))
        return HELP_ANSWER
    rt.handle_control = _handle_control  # type: ignore[method-assign]


@pytest.fixture
def one_home(monkeypatch):
    clear_failures()
    Path(_TEST_TMPDIR).mkdir(parents=True, exist_ok=True)
    home_tmp = tempfile.TemporaryDirectory(prefix="nm-g181-home-",
                                           dir=_TEST_TMPDIR)
    monkeypatch.setenv("HOME", home_tmp.name)
    yield home_tmp.name
    home_tmp.cleanup()


def _make_mixed_runtime(home, monkeypatch, tmp_path, *,
                        seed_owner_wa=False):
    """One runtime, the live box shape: the gateway holds the
    MTProto userbot AND both Bot API bots AND the bot's WhatsApp
    adapter — every enabled platform in one gateway. Shared
    claims file (the box shape). The failover would run the real
    /help machinery — record it instead, mirroring the real
    path's answer-claim write, so the test observes the double
    without rendering."""
    claims = str(tmp_path / "claims-mixed.db")
    monkeypatch.setenv("NM_SHARED_CLAIMS", claims)
    ctx = _context(home)
    adapters = {
        "telegram": TgUserbotAdapter(),
        "telegram-bot": BotApiAdapter(),
        "telegram-personal": BotApiAdapter(
            name="telegram-personal", bot_id=PERSONAL_BOT_ID),
        "whatsapp": WaBotAdapter(),
    }
    rt = _runtime(ctx, adapters)
    assert rt._shared_claims_db() is not None
    if seed_owner_wa:
        rt._owner_registry().seed(accounts=[
            types.SimpleNamespace(platform="whatsapp",
                                  identity=OWNER_WA_JID)])
    ran: list = []
    _stub(rt, ran)
    return rt, adapters, ran


def _make_userbot_only_runtime(home, monkeypatch, tmp_path):
    """One runtime, the userbot-only shape: the MTProto userbot
    plus the owner's WhatsApp adapter, NO bot adapter anywhere.
    No shared claims file (the phone shape — it cannot reach
    the box's shared file)."""
    monkeypatch.delenv("NM_SHARED_CLAIMS", raising=False)
    ctx = _context(home)
    adapters = {
        "telegram": TgUserbotAdapter(),
        "whatsapp": WaUserbotAdapter(),
    }
    rt = _runtime(ctx, adapters)
    ran: list = []
    _stub(rt, ran)
    return rt, adapters, ran

# ------------------------------------------------------------ the window


def test_member_help_userbot_copy_waits_slow_in_mixed_gateway(
        one_home, monkeypatch, tmp_path):
    """Failing-first (mode A): a MEMBER's /help in a Telegram
    group, delivered to the mixed gateway's userbot copy. The
    bot copy answers; this copy must wait 8s. On a1776071
    ground (c) scans every adapter, finds the telegram-bot
    adapter's _bot_id, and takes the 3s window beside the bot
    — the failover then fires before the bot's answer lands."""
    rt, _ad, _ran = _make_mixed_runtime(one_home, monkeypatch,
                                         tmp_path)
    try:
        rt._process_inner(_tg_post(
            "/help", "cmd-1", platform="telegram",
            sender_id=MEMBER_TG_ID))
        assert _pending(rt) == 1, "the userbot copy must defer /help"
        assert _window(rt) == 8.0, (
            "the userbot copy must wait slow in a mixed gateway — "
            "a bot adapter on another platform is not its proof")
    finally:
        _stop(rt)


def test_member_help_bot_copy_handles_at_once_in_mixed_gateway(
        one_home, monkeypatch, tmp_path):
    """Guard (passes before and after the fix): the bot's own
    copy of the same /help claims and handles it at once — it
    never defers, so it never takes a window at all."""
    rt, _ad, ran = _make_mixed_runtime(one_home, monkeypatch,
                                        tmp_path)
    try:
        rt._process_inner(_tg_post(
            "/help", "cmd-1", platform="telegram-bot",
            sender_id=MEMBER_TG_ID))
        assert _pending(rt) == 0, (
            "the bot copy handles /help at once, never defers")
        assert len(ran) == 1 and ran[0][1] == "help", (
            "the bot copy must answer /help once")
    finally:
        _stop(rt)


def test_userbot_copy_predicate_slow_in_mixed_gateway(
        one_home, monkeypatch, tmp_path):
    """Failing-first, direct: _is_owner_surface on the userbot's
    copy in a mixed gateway is True (slow). On a1776071 it is
    False — the global _bot_id scan."""
    rt, _ad, _ran = _make_mixed_runtime(one_home, monkeypatch,
                                         tmp_path)
    try:
        msg = _tg_post("/help", "cmd-1", platform="telegram",
                       sender_id=MEMBER_TG_ID)
        assert rt._is_owner_surface("telegram", msg) is True, (
            "the userbot's copy is the owner surface even when "
            "a bot adapter sits in the same gateway")
    finally:
        _stop(rt)


def test_bot_copy_predicates_fast_in_mixed_gateway(
        one_home, monkeypatch, tmp_path):
    """Guard (passes before and after the fix): the Bot API
    copies stay fast — the repair scopes the proof, it does
    not remove it."""
    rt, _ad, _ran = _make_mixed_runtime(one_home, monkeypatch,
                                         tmp_path)
    try:
        msg_bot = _tg_post("/help", "cmd-1",
                           platform="telegram-bot",
                           sender_id=MEMBER_TG_ID)
        assert rt._is_owner_surface("telegram-bot", msg_bot) is False, (
            "the gated bot's copy is the bot surface")
        msg_personal = _tg_post("/help", "cmd-1",
                                platform="telegram-personal",
                                sender_id=MEMBER_TG_ID)
        assert rt._is_owner_surface(
            "telegram-personal", msg_personal) is False, (
            "the personal bot's copy is the bot surface")
    finally:
        _stop(rt)


def test_whatsapp_owner_copy_slow_in_mixed_gateway(
        one_home, monkeypatch, tmp_path):
    """Failing-first: the OWNER's WhatsApp copy in a mixed
    gateway is slow. On a1776071 the global scan finds the
    telegram-bot adapter's _bot_id and takes the fast window
    for a WhatsApp command the bot adapter never saw."""
    rt, _ad, _ran = _make_mixed_runtime(one_home, monkeypatch,
                                         tmp_path)
    try:
        msg = _wa_post("/help", "cmd-1", sender_id=MEMBER_WA_JID)
        assert rt._is_owner_surface("whatsapp", msg) is True, (
            "the owner's WhatsApp copy is the owner surface "
            "even when a bot adapter sits in the same gateway")
    finally:
        _stop(rt)


def test_whatsapp_bot_copy_fast_when_registry_proves_it(
        one_home, monkeypatch, tmp_path):
    """Guard (passes before and after the fix): the BOT's
    WhatsApp copy stays fast when the owner registry proves
    its JID is not the owner's — the WhatsApp leg of the
    repair keeps the box side of the pair fast."""
    rt, _ad, _ran = _make_mixed_runtime(
        one_home, monkeypatch, tmp_path, seed_owner_wa=True)
    try:
        msg = _wa_post("/help", "cmd-1", sender_id=MEMBER_WA_JID)
        assert rt._is_owner_surface("whatsapp", msg) is False, (
            "the bot's WhatsApp copy is the bot surface when "
            "the registry proves its JID is not the owner's")
    finally:
        _stop(rt)


# ------------------------------------------------------------ the double


def test_mixed_gateway_end_to_end_one_answer(
        one_home, monkeypatch, tmp_path):
    """Failing-first, end to end: one mixed-gateway runtime, a
    member's /help arriving first on the userbot copy (MTProto
    is quicker than the Bot API poll) and then on the bot copy.
    The losing interleaving is pinned: the userbot's sweep is
    driven FIRST at +3.5s. On a1776071 both windows are 3s, so
    the userbot fails over into a second /help before the bot's
    answer can resolve it — two answers for one /help. On the
    fixed code the userbot waits 8s; the bot handles at once,
    the answer post (quoting the command) lands on the userbot's
    stream, and its +8.5s sweep stands down on the room journal
    — one answer."""
    rt, _ad, ran = _make_mixed_runtime(one_home, monkeypatch,
                                        tmp_path)
    try:
        rt._process_inner(_tg_post(
            "/help", "cmd-1", platform="telegram",
            sender_id=MEMBER_TG_ID))
        assert _pending(rt) == 1, "the userbot copy must defer /help"
        created = _created(rt)
        # The losing interleaving first: the userbot's sweep at
        # +3.5s must find nothing due — its window is 8s.
        rt._sweep_peer_deferrals(now=created + 3.5)
        assert ran == [], (
            "the userbot copy must not fail over at +3.5s — it "
            "waits for the bot's answer")
        assert _pending(rt) == 1
        # The bot copy arrives and handles /help at once.
        rt._process_inner(_tg_post(
            "/help", "cmd-1", platform="telegram-bot",
            sender_id=MEMBER_TG_ID))
        assert len(ran) == 1 and ran[0][1] == "help", (
            "the bot copy must answer /help once")
        assert _pending(rt) == 1
        # The bot's answer, quoting the command, lands on the
        # userbot's stream.
        rt._process_inner(_tg_post(
            HELP_ANSWER, "ans-1", platform="telegram",
            sender_id=str(MAIN_BOT_ID), reply_to="cmd-1"))
        rt._sweep_peer_deferrals(now=created + 8.5)
        assert _pending(rt) == 0, (
            "the bot's quoted answer must stand the userbot's "
            "deferral down")
        assert len(ran) == 1, (
            "one /help in the room, one answer — never two")
    finally:
        _stop(rt)


def test_system_send_yields_on_userbot_platform(
        one_home, monkeypatch, tmp_path):
    """Failing-first: a system send on the userbot's platform in
    a mixed gateway yields to the bot (True). On a1776071 the
    global scan says the runtime is a bot surface on every
    platform, so it does not yield — a system send could double
    too. The bot's own platform still does not yield."""
    rt, _ad, _ran = _make_mixed_runtime(one_home, monkeypatch,
                                         tmp_path)
    try:
        assert rt._system_send_prefers_bot(
            None, "", "telegram") is True, (
            "the userbot platform yields system sends to the bot")
        assert rt._system_send_prefers_bot(
            None, "", "telegram-bot") is False, (
            "the bot platform never yields to itself")
    finally:
        _stop(rt)


# ------------------------------------------------------------ guards


def test_userbot_only_gateway_still_staggers(
        one_home, monkeypatch, tmp_path):
    """Guard (passes before and after the fix): the userbot-only
    shape — no bot adapter anywhere — still waits slow on both
    its platforms. The repair must not change the shape that
    already worked."""
    rt, _ad, _ran = _make_userbot_only_runtime(
        one_home, monkeypatch, tmp_path)
    try:
        msg_tg = _tg_post("/help", "cmd-1", platform="telegram",
                          sender_id=MEMBER_TG_ID)
        assert rt._is_owner_surface("telegram", msg_tg) is True, (
            "userbot-only: the Telegram copy waits slow")
        msg_wa = _wa_post("/help", "cmd-1", sender_id=MEMBER_WA_JID)
        assert rt._is_owner_surface("whatsapp", msg_wa) is True, (
            "userbot-only: the WhatsApp copy waits slow")
    finally:
        _stop(rt)


def test_no_adapter_fails_slow(one_home, monkeypatch, tmp_path):
    """Guard (passes before and after the fix): a platform with
    no adapter attached at all fails slow — on any doubt the
    side waits, never double-handles."""
    rt, _ad, _ran = _make_userbot_only_runtime(
        one_home, monkeypatch, tmp_path)
    try:
        msg = _tg_post("/help", "cmd-1", platform="telegram-bot",
                       sender_id=MEMBER_TG_ID)
        assert rt._is_owner_surface("telegram-bot", msg) is True, (
            "no telegram-bot adapter attached: slow, never fast "
            "on a name alone")
    finally:
        _stop(rt)


def test_owner_help_one_answer_telegram(
        one_home, monkeypatch, tmp_path):
    """Guard (passes before and after the fix): the OWNER's own
    /help — the userbot sees it as its own echo, and ground (b)
    (this runtime IS the sender) already waits it 8s. The bot
    answers at once; the userbot stands down. One answer. This
    is the screenshot's command shape, minus the @Nomorals_bot
    addressee (rule (1) addressing is unchanged by the repair)."""
    rt, _ad, ran = _make_mixed_runtime(one_home, monkeypatch,
                                        tmp_path)
    try:
        rt._process_inner(_tg_echo("/help", "cmd-1"))
        assert _pending(rt) == 1, "the owner echo must defer /help"
        assert _window(rt) == 8.0, (
            "the owner side waits slow on its own command")
        created = _created(rt)
        rt._sweep_peer_deferrals(now=created + 3.5)
        assert ran == []
        rt._process_inner(_tg_post(
            "/help", "cmd-1", platform="telegram-bot",
            sender_id=str(OWNER_TG_ID)))
        assert len(ran) == 1 and ran[0][1] == "help"
        rt._process_inner(_tg_post(
            HELP_ANSWER, "ans-1", platform="telegram",
            sender_id=str(MAIN_BOT_ID), reply_to="cmd-1"))
        rt._sweep_peer_deferrals(now=created + 8.5)
        assert _pending(rt) == 0, (
            "the bot's quoted answer must stand the owner echo's "
            "deferral down")
        assert len(ran) == 1, (
            "one /help in the room, one answer — never two")
    finally:
        _stop(rt)
