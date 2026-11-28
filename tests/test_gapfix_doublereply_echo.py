"""Lane 170 (gapfix170) — the double-reply echo, WhatsApp group shape.

Live defect, owner screenshot 2026-11-28 ~12:05 MST: in the WhatsApp
group "Devon" the owner sent ``/play <spotify link>`` and Devon's DRM
refusal appeared TWICE — once from the bot at 11:56, once as the
owner's own green-bubble message, edited 11:57. The gapfix168
report-only finding (``~/workspace/gapfix168-verify/
DOUBLE_REPLY_FINDING.md``) concludes the USERBOT echoed it: the
sibling surface failed to observe the bot's answer in the room, its
peer deferral expired, and it failed over and ran /play itself.

Why the observation missed (traced from the code on origin/main):

* The WhatsApp adapter exposes NO ``_bot_id`` — only the Telegram
  adapters set one — so ``_bot_account_ids()`` on a WhatsApp runtime
  holds Telegram numeric ids only. The bot's WhatsApp JID is never
  in the set, so ``_sender_is_bot_account`` can never fire for a
  WhatsApp group post, and neither can ground (i) of
  ``_is_own_surface_group_post``.
* The ack→edit family bypasses the helpdup proof entirely: a control
  reply quotes the command it answers, but ``_play_download_bg``
  sends its ack as a plain ``gateway.send`` with no ``reply_to`` —
  so the ack floats free in the room and neither the dupfix6 memory
  (keys on reply_to) nor the room journal (keys on the quoting
  sender) can prove it answered anything.
* The edit carries no ``reply_to`` either, so even a recognised edit
  cannot fill the dupfix6 memory — and ``_room_has_peer_answer``
  demands the sender be in the (empty) bot registry, so the sweep's
  second proof channel is dead for WhatsApp too.

Rig copied from tests/test_gapfix_helpdup2.py: one runtime, a
capture adapter, the sweeper thread disabled (tests drive the sweep
explicitly). The runtime here is the USERBOT surface: its WhatsApp
adapter carries the OWNER's JID/LID, no companion bot ids, no
settings tokens — the documented live shape, with a naturally empty
bot registry (no monkeypatching of the recognition predicates).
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
                or os.path.expanduser("~/workspace/gapfix170-verify/tmp"))

OWNER_WA_JID = "2348164302080@s.whatsapp.net"
OWNER_WA_LID = "277249332879413@lid"
BOT_WA_JID = "8133295902@s.whatsapp.net"
MEMBER_WA_JID = "2348031112222@s.whatsapp.net"
GROUP_JID = "120363025456789012@g.us"
GROUP_KEY = f"whatsapp:{GROUP_JID}"

SPOTIFY_URL = "https://open.spotify.com/track/55t0oslolWtghfZX5VAJ9X"
PLAY_CMD = f"/play {SPOTIFY_URL}"
ACK_TEXT = "⏳ Nightmares To Dreams"
DRM_REFUSAL = (
    "couldn't download the audio: Spotify tracks can't be downloaded "
    "(DRM) — they play on your linked Spotify device, not in chat. "
    "Try /play youtube:Nightmares To Dreams instead.")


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
    BOT's JID — the shape the registry fix must recognise."""

    def __init__(self, name: str = "whatsapp") -> None:
        super().__init__(name)
        self.user_jid = BOT_WA_JID
        self.user_lid = ""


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
        ("gapfix170", "2000-01-01", time.time()))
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
         own=False, edited=False):
    chat = ChatRef(platform="whatsapp", chat_id=GROUP_JID,
                   kind=ChatKind.GROUP, peer=GROUP_JID)
    meta: dict = {}
    if own:
        meta["own_message"] = True
        meta["from_owner"] = True
    if reply_to:
        meta["reply_to"] = reply_to
    if edited:
        meta["edited"] = True
    msg = ChatMessage(chat=chat, incoming=incoming, text=text,
                      sender="death", message_id=message_id, meta=meta)
    msg.sender_id = sender_id
    if reply_to:
        msg.reply_to = reply_to
    return msg


def _wa_echo(text, message_id):
    """The owner's own command in the group, as the userbot sees it."""
    return _msg(text, message_id, incoming=False,
                sender_id=OWNER_WA_JID, own=True)


def _wa_post(text, message_id, *, sender_id, reply_to="",
             edited=False):
    """An incoming group post on the userbot's stream."""
    return _msg(text, message_id, incoming=True, sender_id=sender_id,
                reply_to=reply_to, edited=edited)


def _texts(adapter):
    return [t for t, _r, _b in adapter.sent]


def _pending(runtime):
    return runtime._peer_deferral().pending_count()


@pytest.fixture
def shared_claims_file(monkeypatch, tmp_path):
    path = tmp_path / "claims.db"
    monkeypatch.setenv("NM_SHARED_CLAIMS", str(path))
    return str(path)


@pytest.fixture
def split_homes(monkeypatch):
    clear_failures()
    home_tmp = tempfile.TemporaryDirectory(prefix="nm-g170-home-",
                                           dir=_TEST_TMPDIR)
    monkeypatch.setenv("HOME", home_tmp.name)
    tmp_a = tempfile.TemporaryDirectory(prefix="nm-g170-a-",
                                        dir=_TEST_TMPDIR)
    tmp_b = tempfile.TemporaryDirectory(prefix="nm-g170-b-",
                                        dir=_TEST_TMPDIR)
    yield tmp_a.name, tmp_b.name
    for tmp in (tmp_a, tmp_b, home_tmp):
        tmp.cleanup()


def _make_userbot(home, *, seed_owner=True):
    ctx = _context(home)
    ad = {"whatsapp": WaUserbotAdapter()}
    rt = _runtime(ctx, ad)
    if seed_owner:
        rt._owner_registry().seed(accounts=[
            types.SimpleNamespace(platform="whatsapp",
                                  identity=OWNER_WA_JID)])
    # The failover would run the real /play machinery — record it
    # instead, so the test observes the double without downloading.
    ran: list = []
    rt._run_control_command = (  # type: ignore[method-assign]
        lambda message, parsed: ran.append(
            (str(getattr(message, "text", "") or ""),
             str(getattr(parsed, "kind", "") or ""))))
    return rt, ad["whatsapp"], ran


def _stop(rt):
    with contextlib.suppress(Exception):  # noqa: BLE001 - teardown only
        rt.stop()


# ------------------------------------------------------------ the ack


def test_quoting_ack_from_unregistered_sender_stands_down_sweep(
        split_homes, shared_claims_file):
    """(a) The bot's answer quotes the deferred command, but its
    sender is in NO registry the userbot can read — no companion
    set, no settings tokens, no WhatsApp ``_bot_id``, and the
    shared registry holds nothing for WhatsApp. The deferral must
    still stand down at sweep time on the room's own proof: a post
    quoting the command is the primary's answer, whatever the
    sender registry says. On the pre-fix code the sweep's second
    proof channel demands the sender be in the bot registry, so
    it fails over into a second /play answer."""
    home_a, _home_b = split_homes
    rt, ad, ran = _make_userbot(home_a)
    try:
        assert rt._bot_account_ids() == set(), (
            "the rig must carry an empty bot registry — the "
            "WhatsApp bot id is unknowable here")
        base = time.time()
        rt._process_inner(_wa_echo(PLAY_CMD, "cmd-1"))
        assert _pending(rt) == 1, "the group echo must defer"
        # The bot's ack, quoting the command, from an
        # unregistered sender. Recognition misses it entirely —
        # the journal is the only proof left.
        rt._process_inner(_wa_post(
            ACK_TEXT, "ack-1", sender_id=BOT_WA_JID, reply_to="cmd-1"))
        assert _pending(rt) == 1, (
            "the journal proves at sweep time, not at delivery")
        rt._sweep_peer_deferrals(now=base + 12.0)
        assert _pending(rt) == 0, (
            "the sweep must stand down on the room journal")
        assert ran == [], (
            "the sweep must not fail over into a second /play")
        assert _texts(ad) == [], "nothing may be sent for a peer post"
    finally:
        _stop(rt)


def test_ack_then_edit_resolves_before_sweep(
        split_homes, shared_claims_file):
    """(b) The ack→edit sequence: the bot's ack quotes the command
    and its edit (same message id, no reply_to) carries the
    outcome. The edit must resolve the deferral on arrival —
    before any sweep — by inheriting the ack's proof from the
    room journal. On the pre-fix code the edit is another
    unrecognised post and the deferral stands until the sweep
    fails over."""
    home_a, _home_b = split_homes
    rt, ad, ran = _make_userbot(home_a)
    try:
        base = time.time()
        rt._process_inner(_wa_echo(PLAY_CMD, "cmd-1"))
        assert _pending(rt) == 1, "the group echo must defer"
        rt._process_inner(_wa_post(
            ACK_TEXT, "ack-1", sender_id=BOT_WA_JID, reply_to="cmd-1"))
        assert _pending(rt) == 1, (
            "the unrecognised ack alone must not resolve yet")
        # The edit of the ack: same id, outcome text, no quote.
        rt._process_inner(_wa_post(
            DRM_REFUSAL, "ack-1", sender_id=BOT_WA_JID, edited=True))
        assert _pending(rt) == 0, (
            "the edit of a quoting ack must resolve the deferral")
        assert ran == []
        assert _texts(ad) == []
        rt._sweep_peer_deferrals(now=base + 12.0)
        assert ran == [], "the sweep must stay silent afterwards"
        assert _pending(rt) == 0
    finally:
        _stop(rt)


def test_edit_without_journal_entry_does_not_resolve(
        split_homes, shared_claims_file):
    """Guard (not failing-first): an edit whose message was never
    observed in the room proves nothing — there is no ack to
    inherit from, so the deferral must stand and the sweep must
    fail over. This test passes before and after the fix; it pins
    the no-false-proof side of the edit inheritance."""
    home_a, _home_b = split_homes
    rt, ad, ran = _make_userbot(home_a)
    try:
        base = time.time()
        rt._process_inner(_wa_echo(PLAY_CMD, "cmd-1"))
        assert _pending(rt) == 1, "the group echo must defer"
        rt._process_inner(_wa_post(
            DRM_REFUSAL, "ghost-ack", sender_id=BOT_WA_JID,
            edited=True))
        assert _pending(rt) == 1, (
            "an edit of a never-seen message must not resolve")
        rt._sweep_peer_deferrals(now=base + 12.0)
        assert len(ran) == 1, (
            "with no proof of an answer, the sweep must fail over")
        assert ran[0][1] == "play"
    finally:
        _stop(rt)


def test_1156_1157_shape_no_failover(split_homes, shared_claims_file):
    """(d) The exact 11:56/11:57 shape from the owner's screenshot:
    the owner sends /play with a Spotify link; the bot's ack
    (quoting — the post-fix sender shape, see
    test_play_ack_quotes_command) lands at 11:56; the bot edits
    it to the DRM refusal at 11:57; the userbot's deferral must
    never fail over into a second /play. On the pre-fix code the
    sweep re-runs /play as the owner's own message — the echo."""
    home_a, _home_b = split_homes
    rt, ad, ran = _make_userbot(home_a)
    try:
        base = time.time()
        rt._process_inner(_wa_echo(PLAY_CMD, "cmd-1"))
        assert _pending(rt) == 1, "the group echo must defer"
        rt._process_inner(_wa_post(
            ACK_TEXT, "ack-1", sender_id=BOT_WA_JID, reply_to="cmd-1"))
        rt._process_inner(_wa_post(
            DRM_REFUSAL, "ack-1", sender_id=BOT_WA_JID, edited=True))
        assert _pending(rt) == 0, (
            "the bot's edited answer must stand the deferral down")
        rt._sweep_peer_deferrals(now=base + 12.0)
        assert ran == [], (
            "the sibling must never re-run /play after the bot "
            "answered it")
        assert _texts(ad) == [], "the userbot must stay silent"
    finally:
        _stop(rt)


# ------------------------------------------------------------ no over-suppression


def test_member_plain_text_does_not_resolve(
        split_homes, shared_claims_file):
    """(c) A genuine second voice in the room must not silence the
    command: another member's plain text leaves the /play deferral
    standing — the sweep then fails over, because nobody answered
    it. This test passes before and after the fix; it pins the
    no-over-suppression side."""
    home_a, _home_b = split_homes
    rt, ad, ran = _make_userbot(home_a)
    try:
        base = time.time()
        rt._process_inner(_wa_echo(PLAY_CMD, "cmd-1"))
        assert _pending(rt) == 1, "the group echo must defer"
        rt._process_inner(_wa_post(
            "nice track", "m-1", sender_id=MEMBER_WA_JID))
        assert _pending(rt) == 1, (
            "a member chatting must not resolve the deferral")
        rt._sweep_peer_deferrals(now=base + 12.0)
        assert len(ran) == 1 and ran[0][1] == "play", (
            "unanswered, the sweep must fail over once")
    finally:
        _stop(rt)


def test_member_new_command_supersedes_instead_of_resolving(
        split_homes, shared_claims_file):
    """(c, continued) A member's own command in the same chat is a
    NEWER command, not an answer: it supersedes the /play
    deferral (existing law — a newer command drops the older
    pending without emitting), and the sweep fails over the
    member's /help only. /play never runs. This test passes
    before and after the fix; it pins that supersede is not
    resolution."""
    home_a, _home_b = split_homes
    rt, ad, ran = _make_userbot(home_a)
    try:
        base = time.time()
        rt._process_inner(_wa_echo(PLAY_CMD, "cmd-1"))
        assert _pending(rt) == 1, "the group echo must defer"
        rt._process_inner(_wa_post(
            "/help", "m-2", sender_id=MEMBER_WA_JID))
        assert _pending(rt) == 1, (
            "the newer command supersedes; one pending remains")
        rt._sweep_peer_deferrals(now=base + 12.0)
        assert len(ran) == 1 and ran[0][1] == "help", (
            "the sweep must fail over the newer command only")
        assert all(kind != "play" for _t, kind in ran), (
            "the superseded /play must never run")
    finally:
        _stop(rt)


def test_member_quote_of_command_resolves_documented_trade(
        split_homes, shared_claims_file):
    """Documented trade, same class as the existing owner-quote
    ground (Q2-4b): a post QUOTING the deferred command is the
    proof, whoever sent it — the quote names the command, the
    sender registry does not. A member quoting the owner's /play
    to comment on it therefore resolves the deferral and the
    command goes unanswered until retyped. The cost is one missed
    answer in a 3–8s window; the alternative is the live double.
    A slash-led quote is still a new command, never an answer."""
    home_a, _home_b = split_homes
    rt, ad, ran = _make_userbot(home_a)
    try:
        base = time.time()
        rt._process_inner(_wa_echo(PLAY_CMD, "cmd-1"))
        assert _pending(rt) == 1, "the group echo must defer"
        rt._process_inner(_wa_post(
            "this one slaps", "m-1", sender_id=MEMBER_WA_JID,
            reply_to="cmd-1"))
        rt._sweep_peer_deferrals(now=base + 12.0)
        assert _pending(rt) == 0, (
            "a quote of the command is the proof, whoever sent it")
        assert ran == [], "no failover onto a quoted command"
        # And a slash-led quote never resolves: a fresh echo for
        # a second command, quoted by a member with a command.
        rt._process_inner(_wa_echo(PLAY_CMD, "cmd-2"))
        assert _pending(rt) == 1
        rt._process_inner(_wa_post(
            "/help", "m-2", sender_id=MEMBER_WA_JID, reply_to="cmd-2"))
        assert _pending(rt) == 1, (
            "a slash-led post quoting the command is a new "
            "command, never an answer")
        rt._sweep_peer_deferrals(now=base + 12.0)
        assert all(kind != "play" for _t, kind in ran), (
            "the slash-led quote must never produce a /play "
            "failover")
    finally:
        _stop(rt)


def test_owner_quote_of_own_command_resolves_documented_trade(
        split_homes, shared_claims_file):
    """Documented trade, same class as the member quote: an owner
    post while a deferral is pending reads as a peer post (ground
    (b) of ``_is_peer_surface_group_post`` — the userbot surface
    IS the owner's account, so its posts are the sibling's
    answers). The owner quoting his own command therefore
    resolves the deferral at delivery, and the command goes
    unanswered until retyped. The existing ground already makes
    this trade; the room proof below must not contradict it."""
    home_a, _home_b = split_homes
    rt, ad, ran = _make_userbot(home_a)
    try:
        base = time.time()
        rt._process_inner(_wa_echo(PLAY_CMD, "cmd-1"))
        assert _pending(rt) == 1, "the group echo must defer"
        rt._process_inner(_wa_post(
            "listen to this", "o-1", sender_id=OWNER_WA_JID,
            reply_to="cmd-1"))
        assert _pending(rt) == 0, (
            "the owner's post while a deferral is pending reads "
            "as the sibling's answer (ground (b))")
        rt._sweep_peer_deferrals(now=base + 12.0)
        assert ran == [], "no failover onto an owner-answered command"
    finally:
        _stop(rt)


# ------------------------------------------------------------ the ack quotes


def test_play_ack_quotes_command(split_homes, shared_claims_file):
    """The sender side: ``_play_download_bg`` sends its ack quoting
    the command it answers, so the ack is provable from the room
    alone. The command's message id rides the existing
    ``claim_key`` (``family:chat_id:message_id``) — the ack quotes
    its last segment. On the pre-fix code the ack goes out with
    no reply_to, floating free. Without a claim key the ack stays
    unquoted (CLI / no-command paths), never crashing."""
    home_a, _home_b = split_homes
    ctx = _context(home_a)
    ad = {"whatsapp": WaUserbotAdapter()}
    rt = _runtime(ctx, ad)
    try:
        chat = rt._ref_from_key(GROUP_KEY)
        assert chat.key == GROUP_KEY
        rt._play_download_bg(
            chat, GROUP_KEY, ACK_TEXT,
            lambda: ("", False), title="Nightmares To Dreams",
            claim_key=f"whatsapp:{GROUP_JID}:cmd-1")
        assert len(ad["whatsapp"].sent) == 1, "the ack must post once"
        text, reply_to, _b = ad["whatsapp"].sent[0]
        assert text == ACK_TEXT
        assert reply_to == "cmd-1", (
            "the ack must quote the command it answers")
        # No claim key, no quote — and no crash. (A different
        # title: the same title in the same chat while the first
        # job is still running returns the "already on its way"
        # line instead of posting a second ack.)
        ad["whatsapp"].sent.clear()
        rt._play_download_bg(
            chat, GROUP_KEY, "⏳ Other Song",
            lambda: ("", False), title="Other Song")
        assert len(ad["whatsapp"].sent) == 1
        assert ad["whatsapp"].sent[0][1] == "", (
            "without a claim key the ack stays unquoted")
        time.sleep(0.3)  # let the background bodies settle
    finally:
        _stop(rt)


# ------------------------------------------------------------ the registry


def test_whatsapp_bot_jid_registers_in_shared_registry(
        split_homes, shared_claims_file):
    """Supporting fix: the bot runtime's WhatsApp adapter knows its
    own account JID (``user_jid``), and the owner registry knows
    the owner's — so the JID is provably the BOT's account, and it
    belongs in the shared bot registry where every runtime reads
    it. On the pre-fix code the WhatsApp adapter has no
    ``_bot_id`` at all, nothing registers, and
    ``_sender_is_bot_account`` can never fire for WhatsApp. Fails
    closed when the owner registry is unseeded (an unprovable JID
    is never registered)."""
    home_a, _home_b = split_homes
    ctx = _context(home_a)
    ad = {"whatsapp": WaBotAdapter()}
    rt = _runtime(ctx, ad)
    try:
        rt._owner_registry().seed(accounts=[
            types.SimpleNamespace(platform="whatsapp",
                                  identity=OWNER_WA_JID)])
        ids = rt._bot_account_ids()
        assert BOT_WA_JID in ids, (
            "the bot's WhatsApp JID must land in the bot registry")
        bot_post = _wa_post("hello", "b-1", sender_id=BOT_WA_JID)
        assert rt._sender_is_bot_account(bot_post) is True, (
            "a post from the registered bot JID must read as a bot")
        owner_post = _wa_post("hello", "o-1", sender_id=OWNER_WA_JID)
        assert rt._sender_is_bot_account(owner_post) is False, (
            "the owner's JID must never read as a bot account")
    finally:
        _stop(rt)


def test_whatsapp_bot_jid_not_registered_when_owner_unseeded(
        split_homes, shared_claims_file):
    """Guard: with the owner registry unseeded, the adapter's JID
    cannot be proven to be the bot's (it might be the owner's) —
    nothing registers, and recognition falls back to the room
    proof. This test passes before and after the fix."""
    home_a, _home_b = split_homes
    ctx = _context(home_a)
    ad = {"whatsapp": WaBotAdapter()}
    rt = _runtime(ctx, ad)
    try:
        assert rt._bot_account_ids() == set(), (
            "with no owner seed, no WhatsApp JID may register")
    finally:
        _stop(rt)
