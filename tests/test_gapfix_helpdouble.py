"""Lane 179 (gapfix179) — the /help double in WhatsApp groups.

Live defect, owner 2026-11-29 19:49 MST: "/help in a group
sometimes gets TWO answers."

The trace (SURVEY.md): the double is the peer-deferral
failover family (same as 2169ca3f), not a second dispatch in
one runtime. Both runtimes defer a group command and the
failover windows must diverge — bot side fast (3s), owner
side slow (8s) — or both sweepers fail over together. The
windows are assigned by ``_is_owner_surface``; for a MEMBER's
command with the owner registry unseeded, neither of its
grounds can fire on the userbot (the registry does not know
its own JID is the owner's; the sender is a member, not the
runtime), so it fell through to ``False`` — fast — the same
window as the bot. Both sweepers fired at ~3s; with split
stores each claimed the key in its own store and both ran
``/help``.

The fix: the fall-through fails SLOW unless this runtime is
provably a bot surface ON THE RECEIVING PLATFORM — the receiving
adapter carrying a ``_bot_id`` (Bot API adapters set it; MTProto
userbot adapters carry ``_me_id``, not ``_bot_id``), or, on
WhatsApp, the owner registry proving the adapter's JID is the
bot's (``_whatsapp_bot_account_id`` — the registry holds the
owner's WhatsApp identities, so a JID that is not the owner's is
a bot account). The owner-sender and owner-registry grounds are
unchanged; only the unproven case moves from fast to slow.

Lane 181 correction (2026-11-30): the a1776071 ground (c)
scanned EVERY adapter in the gateway for a ``_bot_id``. That
global scan is the live regression — in a mixed gateway (one
runtime holding both the userbot and the Bot API adapters, the
live composition) the userbot's copy found the telegram-bot
adapter's ``_bot_id`` and took the fast window beside the bot,
doubling every group command, not only /help. The proof is now
per-platform: a Telegram adapter's ``_bot_id`` proves a
Telegram command fast, never a WhatsApp one. The bot runtime's
WhatsApp copy is fast only when its own registry proves its
JID (the §15 pairing registry seeds both processes live, so
this rig seeds the bot side's registry the same way); with its
registry unseeded it fails closed to slow — never worse than
the shipped shape, where both sides were fast.

Rig copied from tests/test_gapfix_doublereply_echo.py, extended
to TWO runtimes: the box bot runtime (WhatsApp adapter with
the bot's JID, plus a Telegram Bot API adapter carrying its
``_bot_id``) and the phone userbot runtime (WhatsApp adapter
with the owner's JID/LID, no companion bot ids, owner
registry unseeded). Split claims stores — one file per
runtime, so neither sees the other's claim (the live
box-vs-phone shape). The sweeper thread is disabled; tests
drive the sweep explicitly with injected times.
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
                or os.path.expanduser("~/workspace/gapfix179-verify/tmp"))

OWNER_WA_JID = "2348164302080@s.whatsapp.net"
OWNER_WA_LID = "277249332879413@lid"
BOT_WA_JID = "8133295902@s.whatsapp.net"
MEMBER_WA_JID = "2348031112222@s.whatsapp.net"
MAIN_BOT_ID = 8133295902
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
    WhatsApp adapter never sets one); on WhatsApp the bot's
    identity is proved by the owner registry
    (``_whatsapp_bot_account_id``), not by the Telegram Bot API
    adapter sitting in the same gateway (lane 181: the global
    ``_bot_id`` scan doubled live)."""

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
        self._bot_username = "Nomorals_bot"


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
        ("gapfix179", "2000-01-01", time.time()))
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


@pytest.fixture
def split_homes(monkeypatch):
    clear_failures()
    home_tmp = tempfile.TemporaryDirectory(prefix="nm-g179-home-",
                                           dir=_TEST_TMPDIR)
    monkeypatch.setenv("HOME", home_tmp.name)
    tmp_a = tempfile.TemporaryDirectory(prefix="nm-g179-a-",
                                        dir=_TEST_TMPDIR)
    tmp_b = tempfile.TemporaryDirectory(prefix="nm-g179-b-",
                                        dir=_TEST_TMPDIR)
    yield tmp_a.name, tmp_b.name
    for tmp in (tmp_a, tmp_b, home_tmp):
        tmp.cleanup()


def _make_runtime_pair(home_bot, home_ub, monkeypatch, tmp_path,
                       *, seed_owner_ub=False, seed_owner_bot=False):
    """Two runtimes, split claims stores (one file each — neither
    sees the other's claim), owner registry unseeded unless
    asked. The failover would run the real /help machinery —
    record it instead, mirroring the real path's answer-claim
    write, so the test observes the double without rendering.

    Seeding a side's registry with the OWNER's WhatsApp identity
    is what proves that side's role on WhatsApp: the userbot's
    own JID is then known to be the owner's (ground (a) — slow),
    and the bot's JID is then known NOT to be the owner's
    (``_whatsapp_bot_account_id`` — fast). Live, the §15 pairing
    registry seeds both processes this way; the rig seeds each
    side only when the test asks, so the unseeded shape stays
    expressible. (Lane 181: the bot side's fast window used to
    ride the Telegram adapter's ``_bot_id`` through a global
    scan — that proof is gone, so a test that needs the bot
    side fast must seed its registry.)"""
    claims_bot = str(tmp_path / "claims-bot.db")
    claims_ub = str(tmp_path / "claims-ub.db")
    ctx_bot = _context(home_bot)
    ad_bot = {"whatsapp": WaBotAdapter(),
              "telegram-bot": BotApiAdapter()}
    rt_bot = _runtime(ctx_bot, ad_bot)
    ctx_ub = _context(home_ub)
    ad_ub = {"whatsapp": WaUserbotAdapter()}
    rt_ub = _runtime(ctx_ub, ad_ub)
    if seed_owner_ub:
        rt_ub._owner_registry().seed(accounts=[
            types.SimpleNamespace(platform="whatsapp",
                                  identity=OWNER_WA_JID)])
    if seed_owner_bot:
        rt_bot._owner_registry().seed(accounts=[
            types.SimpleNamespace(platform="whatsapp",
                                  identity=OWNER_WA_JID)])
    # One claims file per runtime: force each runtime's shared
    # db open under its own path (the open is lazy and cached,
    # so the env value at first open binds it).
    monkeypatch.setenv("NM_SHARED_CLAIMS", claims_bot)
    assert rt_bot._shared_claims_db() is not None
    monkeypatch.setenv("NM_SHARED_CLAIMS", claims_ub)
    assert rt_ub._shared_claims_db() is not None

    def _stub(rt, ran):
        def _run(message, parsed):
            ran.append((str(getattr(message, "text", "") or ""),
                        str(getattr(parsed, "kind", "") or "")))
            # Mirror the real send path: a handled command
            # records its answer claim on this runtime.
            with contextlib.suppress(Exception):
                rt._record_command_answer(message)
        rt._run_control_command = _run  # type: ignore[method-assign]

    ran_bot: list = []
    ran_ub: list = []
    _stub(rt_bot, ran_bot)
    _stub(rt_ub, ran_ub)
    return (rt_bot, ad_bot, ran_bot), (rt_ub, ad_ub, ran_ub)


# ------------------------------------------------------------ the window


def test_member_help_window_diverges_when_userbot_registry_unseeded(
        split_homes, monkeypatch, tmp_path):
    """A MEMBER's /help in the group, owner registry unseeded on
    the userbot. The bot side must take the fast window (3s) and
    the owner side the slow one (8s), so the sweepers cannot fire
    together. The bot side's fast window rests on its OWN proof
    now (lane 181): its registry holds the owner's WhatsApp
    identity, so its JID is provably the bot's
    (``_whatsapp_bot_account_id``) — NOT on the Telegram
    adapter's ``_bot_id``, whose global scan doubled live. The
    userbot's role decision has no inputs — the registry does
    not know its own JID is the owner's, the sender is a member
    — and it falls through to slow.
    """
    home_bot, home_ub = split_homes
    (rt_bot, _ad_bot, _ran_bot), (rt_ub, _ad_ub, _ran_ub) = \
        _make_runtime_pair(home_bot, home_ub, monkeypatch, tmp_path,
                           seed_owner_bot=True)
    try:
        rt_bot._process_inner(_wa_post(
            "/help", "cmd-1", sender_id=MEMBER_WA_JID))
        rt_ub._process_inner(_wa_post(
            "/help", "cmd-1", sender_id=MEMBER_WA_JID))
        assert _pending(rt_bot) == 1, "the bot must defer /help"
        assert _pending(rt_ub) == 1, "the userbot must defer /help"
        assert _window(rt_bot) == 3.0, (
            "the bot side must fail over fast")
        assert _window(rt_ub) == 8.0, (
            "the owner side must wait slow — it cannot take the "
            "bot's window when its role is unproven")
    finally:
        _stop(rt_bot)
        _stop(rt_ub)


def test_bot_whatsapp_copy_slow_when_registry_unseeded(
        split_homes, monkeypatch, tmp_path):
    """Lane 181, failing-first on a1776071: with NEITHER side's
    registry seeded, the bot runtime's WhatsApp copy also waits
    slow (8s). Its fast window needs its OWN proof — the
    registry holding the owner's WhatsApp identity, so its JID
    is provably the bot's. On a1776071 the Telegram adapter's
    ``_bot_id`` proved the whole runtime fast through the global
    scan, so this was 3.0 — the same window the userbot took,
    which is the live double. Failing slow on an unproven role
    is the design: the bot answers at 8s via failover instead
    of doubling at 3s."""
    home_bot, home_ub = split_homes
    (rt_bot, _ad_bot, _ran_bot), (rt_ub, _ad_ub, _ran_ub) = \
        _make_runtime_pair(home_bot, home_ub, monkeypatch, tmp_path)
    try:
        rt_bot._process_inner(_wa_post(
            "/help", "cmd-1", sender_id=MEMBER_WA_JID))
        rt_ub._process_inner(_wa_post(
            "/help", "cmd-1", sender_id=MEMBER_WA_JID))
        assert _pending(rt_bot) == 1, "the bot must defer /help"
        assert _pending(rt_ub) == 1, "the userbot must defer /help"
        assert _window(rt_bot) == 8.0, (
            "unseeded: the bot side cannot prove its WhatsApp "
            "copy is the bot's — it waits slow, never takes the "
            "fast window on another platform's proof")
        assert _window(rt_ub) == 8.0, (
            "unseeded: the owner side waits slow")
    finally:
        _stop(rt_bot)
        _stop(rt_ub)


# ------------------------------------------------------------ the double


def test_member_help_userbot_unseeded_registry_one_answer(
        split_homes, monkeypatch, tmp_path):
    """End to end: the same shape as the window test, driven
    through both sweepers. The losing interleaving is pinned:
    the userbot's sweep is driven FIRST at +3.5s. The userbot
    waits 8s (its registry is unseeded — no proof of its role);
    the bot fails over at 3s — its window rests on its own
    registry proof (lane 181: the bot side's registry holds the
    owner's WhatsApp identity, so its JID is provably the bot's;
    the Telegram ``_bot_id`` no longer proves a WhatsApp
    command) — and answers, the answer post (quoting the
    command) lands on the userbot's stream, and its +8.5s sweep
    stands down on the room journal — one answer."""
    home_bot, home_ub = split_homes
    (rt_bot, _ad_bot, ran_bot), (rt_ub, _ad_ub, ran_ub) = \
        _make_runtime_pair(home_bot, home_ub, monkeypatch, tmp_path,
                           seed_owner_bot=True)
    try:
        rt_bot._process_inner(_wa_post(
            "/help", "cmd-1", sender_id=MEMBER_WA_JID))
        rt_ub._process_inner(_wa_post(
            "/help", "cmd-1", sender_id=MEMBER_WA_JID))
        assert _pending(rt_bot) == 1 and _pending(rt_ub) == 1
        created_bot = _created(rt_bot)
        created_ub = _created(rt_ub)
        # The losing interleaving first: the userbot's sweep at
        # +3.5s must find nothing due — its window is 8s.
        rt_ub._sweep_peer_deferrals(now=created_ub + 3.5)
        assert ran_ub == [], (
            "the userbot must not fail over at +3.5s — it waits "
            "for the bot's answer")
        assert _pending(rt_ub) == 1
        # The bot fails over at +3.5s and answers.
        rt_bot._sweep_peer_deferrals(now=created_bot + 3.5)
        assert len(ran_bot) == 1 and ran_bot[0][1] == "help", (
            "the bot must fail over and answer /help once")
        # The bot's answer, quoting the command, lands on the
        # userbot's stream.
        rt_ub._process_inner(_wa_post(
            HELP_ANSWER, "ans-1", sender_id=BOT_WA_JID,
            reply_to="cmd-1"))
        rt_ub._sweep_peer_deferrals(now=created_ub + 8.5)
        assert _pending(rt_ub) == 0, (
            "the bot's quoted answer must stand the userbot's "
            "deferral down")
        assert ran_ub == [], (
            "the userbot must never re-run /help after the bot "
            "answered it")
        assert len(ran_bot) + len(ran_ub) == 1, (
            "one /help in the room, one answer — never two")
    finally:
        _stop(rt_bot)
        _stop(rt_ub)


# ------------------------------------------------------------ guards


def test_member_help_seeded_registry_one_answer(
        split_homes, monkeypatch, tmp_path):
    """Guard (passes before and after the fix): with the owner
    registry seeded, the userbot already waits 8s via ground
    (a) — the fix must not change the seeded shape. Both sides
    are seeded here (lane 181): the bot side's fast window now
    rests on its own registry proof, so it must be seeded too —
    the Telegram ``_bot_id`` no longer proves a WhatsApp
    command."""
    home_bot, home_ub = split_homes
    (rt_bot, _ad_bot, ran_bot), (rt_ub, _ad_ub, ran_ub) = \
        _make_runtime_pair(home_bot, home_ub, monkeypatch, tmp_path,
                           seed_owner_ub=True, seed_owner_bot=True)
    try:
        rt_bot._process_inner(_wa_post(
            "/help", "cmd-1", sender_id=MEMBER_WA_JID))
        rt_ub._process_inner(_wa_post(
            "/help", "cmd-1", sender_id=MEMBER_WA_JID))
        assert _window(rt_ub) == 8.0, (
            "seeded: the owner side waits slow")
        created_bot = _created(rt_bot)
        created_ub = _created(rt_ub)
        rt_ub._sweep_peer_deferrals(now=created_ub + 3.5)
        assert ran_ub == []
        rt_bot._sweep_peer_deferrals(now=created_bot + 3.5)
        assert len(ran_bot) == 1 and ran_bot[0][1] == "help"
        rt_ub._process_inner(_wa_post(
            HELP_ANSWER, "ans-1", sender_id=BOT_WA_JID,
            reply_to="cmd-1"))
        rt_ub._sweep_peer_deferrals(now=created_ub + 8.5)
        assert ran_ub == []
        assert len(ran_bot) + len(ran_ub) == 1
    finally:
        _stop(rt_bot)
        _stop(rt_ub)


def test_owner_help_one_answer(split_homes, monkeypatch, tmp_path):
    """Guard (passes before and after the fix): the OWNER's own
    /help — the userbot sees it as its own echo, and ground (b)
    (this runtime IS the sender) already waits it 8s. The bot
    answers at 3s — its fast window rests on its own registry
    proof (lane 181: seeded here, as live); the userbot stands
    down. One answer."""
    home_bot, home_ub = split_homes
    (rt_bot, _ad_bot, ran_bot), (rt_ub, _ad_ub, ran_ub) = \
        _make_runtime_pair(home_bot, home_ub, monkeypatch, tmp_path,
                           seed_owner_bot=True)
    try:
        rt_bot._process_inner(_wa_post(
            "/help", "cmd-1", sender_id=OWNER_WA_JID))
        rt_ub._process_inner(_wa_echo("/help", "cmd-1"))
        assert _pending(rt_bot) == 1 and _pending(rt_ub) == 1
        assert _window(rt_ub) == 8.0, (
            "the owner side waits slow on its own command")
        created_bot = _created(rt_bot)
        created_ub = _created(rt_ub)
        rt_ub._sweep_peer_deferrals(now=created_ub + 3.5)
        assert ran_ub == []
        rt_bot._sweep_peer_deferrals(now=created_bot + 3.5)
        assert len(ran_bot) == 1 and ran_bot[0][1] == "help"
        rt_ub._process_inner(_wa_post(
            HELP_ANSWER, "ans-1", sender_id=BOT_WA_JID,
            reply_to="cmd-1"))
        rt_ub._sweep_peer_deferrals(now=created_ub + 8.5)
        assert ran_ub == []
        assert len(ran_bot) + len(ran_ub) == 1
    finally:
        _stop(rt_bot)
        _stop(rt_ub)
