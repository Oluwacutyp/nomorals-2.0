"""Buttons on EVERY surface + no system hash + no control-reply preamble.

Live evidence (owner screenshot 2026-12-07 ~05:51 MST,
~/workspace/user/files/1003666941_1_8q4z.jpg): a /help@Nomorals_bot
reply in the "Devon" group arrives as a 9,535-char reader intro with NO
buttons visible and "&#x27;" leaking four times ("a member&#x27;s card",
"until you fix what&#x27;s missing", "check I&#x27;m alive", "fail and
it&#x27;s jail"). Owner follow-up 05:57 MST: the intro's opening line
("control reply — 9,535 chars · reading copy below, the full text
preserved — nothing is cut") goes too — the message must open with the
content itself.

Part 1 — buttons: the group /help is a GUARD here (the slow shape is
already pinned green by test_help_next; the fast shape goes through the
same long route). The genuine gap is DISCORD: DiscordAdapter.send
accepts `buttons` but never passes a view to channel.send, there is no
on_interaction, and there is no edit seam — buttons are silently
dropped on the one surface the owner just named. The WhatsApp guard
pins the derivation the limits comment claims.

Part 2 — entities: the leak is `to_telegram`'s `_html.escape(out)`
(default quote=True) turning `'` into `&#x27;`, which Telegram's HTML
parser does NOT decode (the screenshot proves it — the message renders
bold/italic, so parse_mode HTML IS in effect, and `&#x27;` still shows
raw). The fix is quote=False for Telegram-HTML *content* (only `<>&`
need escaping there); attribute values keep quote=True.

Part 3 — preamble: the reader intro's head line ("📄 control reply —
N chars · reading copy below …") is display-only — nothing parses it
(the token rides the buttons) — so it goes, and the message opens with
the content's own first page.
"""
from __future__ import annotations

import asyncio
import os
import tempfile
from types import SimpleNamespace

import pytest

from nomorals.social.chat.base import (
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.platforms import to_telegram
from tests.test_gapfix192_double_reply import (
    MEMBER_TG_ID,
    _context,
    _runtime,
    _stamp_bot_present,
    _tg_msg,
    shared_claims_file,  # noqa: F401
)
from tests.test_help_next import (
    LiveLikeBotAdapter,
    _make_live_pair,
    _teardown,
)
from tests.test_helpdouble_group import (
    OWNER_TG_ID,
    ExtTgUserAdapter,
    _callback_datas,
)

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None


@pytest.fixture()
def live_pair(request):
    request.getfixturevalue("shared_claims_file")
    pair = _make_live_pair()
    yield pair
    _teardown(pair)


def _fast_group_help(live_pair):
    """Drive a FAST group /help (no working message) and return the
    bot adapter's answer sends — the screenshot's shape."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = live_pair
    _stamp_bot_present(rt_bot, rt_user)
    bot = ad_bot["telegram-bot"]
    msg = _tg_msg("/help", "h1", platform="telegram-bot")
    rt_bot._process_inner(msg)
    answers = [s for s in bot.sent if not s[0].startswith("⏳")]
    assert len(answers) == 1, (
        f"fast group /help must be one answer, got {len(answers)}: "
        f"{[t[:80] for t, _b, _r, _p in answers]}")
    return answers[0]


# ── Part 1: buttons ──────────────────────────────────────────────────

def test_fast_group_help_carries_buttons(live_pair):
    """GUARD: the fast group /help already carries its buttons on the
    base — the reader's Next plus the authored Rules/Games/… rows.
    The screenshot shows only the top of a 9,535-char message; the
    buttons ride below the text. If this passes on the base, the code
    was already correct and the live proof is a pull + restart + a
    real group /help scrolled to the bottom."""
    text, buttons, reply_to, parse_mode = _fast_group_help(live_pair)
    assert "reading copy below" in text or "what I do here" in text, text[:300]
    assert reply_to == "h1", "the intro must quote the command"
    datas = _callback_datas(buttons)
    assert any(d.startswith("read go ") for d in datas), datas
    assert "rules" in datas and "glog" in datas, datas


def test_whatsapp_help_derives_buttons(tmp_path):
    """GUARD: the WhatsApp adapter derives the /help keyboard from
    the origin command, like the bot adapter — the limits comment's
    claim, pinned."""
    from nomorals.social.chat.whatsapp import WhatsAppAdapter

    ad = WhatsAppAdapter(
        media_dir=str(tmp_path / "media"),
        outbox_dir=str(tmp_path / "outbox"), outbox_enabled=False)
    chat = ChatRef(platform="whatsapp",
                   chat_id="120363012345678@g.us", kind=ChatKind.GROUP)
    ad._last_command[chat.chat_id] = "/help"
    ad._last_inbound_was_command[chat.chat_id] = True
    rows = ad._derive_buttons(chat, "help text")
    assert rows, "WhatsApp must derive the /help keyboard"


# ── fake discord module (discord.py is not installed in the test venv)

class _FakeButtonStyle:
    primary = 1
    secondary = 2
    success = 3
    danger = 4
    link = 5


class _FakeButton:
    def __init__(self, *, label, custom_id=None, url=None,
                 style=None, disabled=False):
        self.label = label
        self.custom_id = custom_id
        self.url = url
        self.style = style
        self.disabled = disabled


class _FakeView:
    def __init__(self, *, timeout=None):
        self.timeout = timeout
        self.children = []

    def add_item(self, item):
        self.children.append(item)
        return item


class _FakeUI:
    View = _FakeView
    Button = _FakeButton
    ButtonStyle = _FakeButtonStyle


class _FakeDiscordModule:
    ui = _FakeUI


class _FakeDiscordMessage:
    def __init__(self, message_id="m1"):
        self.id = message_id
        self.edits = []  # (content, view)

    async def edit(self, *, content=None, view=None):
        self.edits.append((content, view))
        return self


class _FakeDiscordChannel:
    def __init__(self):
        self.sends = []  # (text, kwargs)
        self._messages = {}

    async def send(self, text, **kwargs):
        self.sends.append((text, kwargs))
        # Real Discord ids are numeric snowflakes; edit_message does
        # int(message_id), so the fake's ids must parse as ints.
        msg = _FakeDiscordMessage(str(1000 + len(self.sends)))
        self._messages[msg.id] = msg
        return msg

    async def fetch_message(self, message_id):
        return self._messages[str(message_id)]


def _discord_adapter(tmp_path):
    """A DiscordAdapter wired to the fake discord module + a fake
    channel — no network, no token, no event loop thread."""
    from nomorals.social.chat.discord import DiscordAdapter

    ad = DiscordAdapter(token="x", media_dir=str(tmp_path / "media"))
    ad._discord_mod = _FakeDiscordModule()
    channel = _FakeDiscordChannel()

    async def _channel(chat):
        return channel

    ad._channel = _channel
    ad._run_on_loop = lambda coro, timeout=20.0: asyncio.run(coro)
    return ad, channel


def _dc_chat():
    return ChatRef(platform="discord", chat_id="c1", kind=ChatKind.GROUP)


def test_discord_send_attaches_view(tmp_path):
    """A Discord send with buttons MUST carry them as a View — the
    base drops them silently (send accepts `buttons` but never
    passes a view to channel.send)."""
    ad, channel = _discord_adapter(tmp_path)
    result = ad.send(_dc_chat(), "help text", buttons=[
        [("Rules", "rules"), ("Games", "game")],
        [("Group settings", "gsettings")],
    ])
    assert getattr(result, "ok", False), result
    assert len(channel.sends) == 1
    _text, kwargs = channel.sends[0]
    assert "view" in kwargs and kwargs["view"] is not None, kwargs
    got = [(b.label, b.custom_id)
           for b in kwargs["view"].children]
    assert ("Rules", "rules") in got, got
    assert ("Games", "game") in got, got
    assert ("Group settings", "gsettings") in got, got


def test_discord_interaction_routes_as_command(tmp_path):
    """A tap on a Discord button MUST re-enter as the command — the
    base has no interaction path at all (no on_interaction, no
    _handle_interaction). Mirrors Telegram's callback convention:
    the tap's data IS the command, the tapper is the sender."""
    ad, _channel = _discord_adapter(tmp_path)
    delivered = []

    def _handler(message):
        delivered.append(message)

    class _FakeResponse:
        def __init__(self):
            self.deferred = False

        async def defer(self):
            self.deferred = True

    interaction = SimpleNamespace(
        data={"custom_id": "rules"},
        user=SimpleNamespace(id="u1", name="tap",
                             global_name="Tapper"),
        channel_id="c1",
        message=SimpleNamespace(id="m1"),
        response=_FakeResponse(),
    )
    asyncio.run(ad._handle_interaction(interaction, _handler))
    assert interaction.response.deferred, "the tap must be acked"
    assert len(delivered) == 1, delivered
    msg = delivered[0]
    assert msg.text == "/rules", msg.text
    assert msg.sender_id == "u1", msg.sender_id
    assert msg.chat.chat_id == "c1", msg.chat
    assert msg.meta.get("callback_query") is True, msg.meta
    assert msg.meta.get("tapped_message_id") == "m1", msg.meta


def test_discord_edit_carries_view(tmp_path):
    """A Discord edit with buttons MUST carry them — the base has no
    edit verb at all (the limits row names it absent), so the
    reader's page-turns could never edit in place on Discord."""
    ad, channel = _discord_adapter(tmp_path)
    sent = ad.send(_dc_chat(), "page 1", buttons=[[("Next ▶", "read go t n")]])
    assert getattr(sent, "ok", False), sent
    mid = str(getattr(sent, "message_id", "") or "")
    assert mid, "the send must carry an id"
    result = ad.edit_message(_dc_chat(), mid, "page 2", buttons=[
        [("◀ Prev", "read go t p"), ("Next ▶", "read go t n")]])
    assert result is not None and getattr(result, "ok", True), result
    edited = channel._messages[mid]
    assert len(edited.edits) == 1, edited.edits
    content, view = edited.edits[0]
    assert content == "page 2", content
    assert view is not None, "the edit must carry the view"
    got = [(b.label, b.custom_id) for b in view.children]
    assert ("Next ▶", "read go t n") in got, got


# ── Part 2: no system hash ───────────────────────────────────────────

def test_to_telegram_keeps_apostrophes():
    """An apostrophe in prose must stay an apostrophe — the base
    escapes it to `&#x27;`, which Telegram's HTML parser does NOT
    decode (owner screenshot: the message renders bold/italic, so
    parse_mode HTML IS in effect, and `&#x27;` still shows raw)."""
    out = to_telegram("a member's card")
    assert "&#x27;" not in out, out
    assert "&#39;" not in out, out
    assert "member's" in out, out


def test_to_telegram_bold_apostrophe():
    """The same leak inside a span: `**it's**` must not become
    `<b>it&#x27;s</b>`."""
    out = to_telegram("**it's** jail")
    assert "&#x27;" not in out, out
    assert "it's" in out, out


def test_to_telegram_still_escapes_angle_ampersand():
    """GUARD: the fix is quote=False, not no escaping — `<`, `>` and
    `&` must still be escaped or a stray `<` breaks the whole send."""
    out = to_telegram("a < b & c > d")
    assert "&lt;" in out and "&amp;" in out and "&gt;" in out, out
    assert "a < b" not in out, out


def test_group_help_card_has_no_entities():
    """The group help's own render (Card → Telegram HTML) must read
    like a person wrote it — no `&#x27;` anywhere, apostrophes
    intact."""
    from nomorals.social.chat.typography import Card, render_card

    card = Card("settings", title="this group — what I do here",
                icon="🛠️")
    card.block_lines([
        "/member [@name] — a member's card: tenure, activity",
        "/recheck — if the door rules let you in restricted "
        "(muted until you fix what's missing), tap this after "
        "fixing it",
        "/ping — check I'm alive, and how fast I answered",
        "fail and it's jail; /bail gets you out",
    ], title="for everyone:")
    rendered = render_card(card, platform="telegram-bot")
    assert "&#x27;" not in rendered.text, rendered.text
    assert "&#39;" not in rendered.text, rendered.text
    assert "&quot;" not in rendered.text, rendered.text
    assert "member's" in rendered.text, rendered.text
    assert "I'm alive" in rendered.text, rendered.text


def test_fast_group_help_intro_has_no_entities(live_pair):
    """End to end: the fast group /help intro carries no raw
    entities — the live shape from the screenshot, fixed."""
    text, _buttons, _reply_to, _parse_mode = _fast_group_help(live_pair)
    assert "&#x27;" not in text, text[:600]
    assert "&#39;" not in text, text[:600]
    assert "&quot;" not in text, text[:600]
    assert "member's" in text, text[:600]


# ── Part 3: no control-reply preamble ────────────────────────────────

def test_fast_group_help_has_no_preamble(live_pair):
    """The long group /help must OPEN with the content itself — no
    "control reply — N chars · reading copy below" system header.
    Next + buttons still ride (see test_fast_group_help_carries_
    buttons)."""
    text, buttons, _reply_to, _parse_mode = _fast_group_help(live_pair)
    assert "reading copy below" not in text, text[:300]
    assert "control reply" not in text, text[:300]
    assert not text.startswith("📄"), text[:200]
    assert "what I do here" in text[:300], text[:300]
    datas = _callback_datas(buttons)
    assert any(d.startswith("read go ") for d in datas), datas


def test_reader_intro_has_no_preamble():
    """Router level (the sweep, not only /help): a medium long
    output's reader intro opens with the text's own first page —
    no system head — and the Next still rides."""
    from nomorals.social.chat.output_router import (
        ROUTE_READER,
        OutputRouter,
    )
    from tests.test_d16p4_output_router import KEY, MEDIUM

    router = OutputRouter(None)
    plan = router.plan(MEDIUM, platform="telegram", reader_key=KEY)
    assert plan.decision.kind == ROUTE_READER
    assert "reading copy below" not in plan.intro_text, plan.intro_text[:300]
    assert "chars · reading" not in plan.intro_text, plan.intro_text[:300]
    assert not plan.intro_text.startswith("📄"), plan.intro_text[:200]
    assert MEDIUM[:200] in plan.intro_text  # page 1 rides the intro
    assert plan.token
    assert f"read go {plan.token} n" in plan.intro_text
    rows = [b for row in (plan.buttons or []) for b in row]
    assert any(payload.startswith("read go ") for _, payload in rows)

# ── Follow-up evidence: userbot menu edit, /game list, stale battle keyboard ──
#
# Owner screenshots 2026-12-07 06:07 + 06:10 MST:
# (a) the userbot's Saved Messages /help menu ("Devon — command
#     menu") shows NO buttons though its text says "tap a category
#     — every page lives in this one message", and leaks BOTH
#     &#x27; and &amp; (plain-text delivery of escaped text);
# (b) the public bot DM /game list (5,665 chars, still wearing the
#     control-reply preamble) sits over a STALE battle persistent
#     keyboard (attack/fury/defend/…/skill…/combo…) — the game list
#     has no tap-a-game-to-start-it buttons of its own, and the
#     battle keyboard does not belong under it.


def _dm_msg(text: str, message_id: str, *, platform: str,
            sender_id: str, sender: str = "member",
            is_owner: bool = False) -> ChatMessage:
    """A DM message — the rig's _tg_msg builds a GROUP chat, and a
    group /game DEFERS by rule (1.5: a group game command belongs
    to the runtime that owns the live room; no live room here, so
    it waits for a sibling). The owner's /game is in a DM, and the
    menu lives in Saved Messages (a DM with self) — both drives
    must be DMs to reach the handler at all."""
    msg = ChatMessage(
        chat=ChatRef(platform=platform, chat_id=str(sender_id),
                     kind=ChatKind.DM),
        incoming=True, text=text, sender=sender,
        message_id=message_id, meta={"is_owner": is_owner})
    msg.sender_id = sender_id
    return msg


class KbBotAdapter(LiveLikeBotAdapter):
    """Recording bot adapter that ALSO records the reply_keyboard
    per send — the stale-keyboard carrier is visible only there."""

    def send(self, chat, text, *, reply_to="", buttons=None,
             reply_keyboard=None, parse_mode="", **kwargs):
        self.sent.append((text, buttons, reply_to, parse_mode,
                          reply_keyboard))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class MenuUserAdapter(ExtTgUserAdapter):
    """Recording userbot adapter WITH the edit verb — the base
    recording adapter has none, so a menu edit always falls back
    to a fresh send there and the edit path is untestable."""

    def __init__(self) -> None:
        super().__init__()
        self.edits: list[tuple[str, str, object, str]] = []

    def edit_message(self, chat, message_id: str, text: str, *,
                     buttons=None, parse_mode="",
                     origin_command="") -> dict:
        self.edits.append((str(message_id), text, buttons,
                           parse_mode))
        return {"ok": True, "result": {"message_id": str(message_id)}}


def _make_kb_pair():
    tmp_bot = tempfile.TemporaryDirectory(prefix="nm-kb-bot-",
                                          dir=_TEST_TMPDIR)
    tmp_user = tempfile.TemporaryDirectory(prefix="nm-kb-user-",
                                           dir=_TEST_TMPDIR)
    ctx_bot = _context(tmp_bot.name)
    ctx_user = _context(tmp_user.name)
    ad_bot = {"telegram-bot": KbBotAdapter()}
    ad_user = {"telegram": ExtTgUserAdapter()}
    rt_bot = _runtime(ctx_bot, ad_bot)
    rt_user = _runtime(ctx_user, ad_user)
    return ((rt_bot, ad_bot, ctx_bot, tmp_bot),
            (rt_user, ad_user, ctx_user, tmp_user))


def _make_menu_pair():
    tmp_bot = tempfile.TemporaryDirectory(prefix="nm-mu-bot-",
                                          dir=_TEST_TMPDIR)
    tmp_user = tempfile.TemporaryDirectory(prefix="nm-mu-user-",
                                           dir=_TEST_TMPDIR)
    ctx_bot = _context(tmp_bot.name)
    ctx_user = _context(tmp_user.name)
    ad_bot = {"telegram-bot": LiveLikeBotAdapter()}
    ad_user = {"telegram": MenuUserAdapter()}
    rt_bot = _runtime(ctx_bot, ad_bot)
    rt_user = _runtime(ctx_user, ad_user)
    return ((rt_bot, ad_bot, ctx_bot, tmp_bot),
            (rt_user, ad_user, ctx_user, tmp_user))


@pytest.fixture()
def kb_pair(request):
    request.getfixturevalue("shared_claims_file")
    pair = _make_kb_pair()
    yield pair
    _teardown(pair)


@pytest.fixture()
def menu_pair(request):
    request.getfixturevalue("shared_claims_file")
    pair = _make_menu_pair()
    yield pair
    _teardown(pair)


def test_menu_home_carries_category_buttons_and_clean_text():
    """The menu home authors its category buttons (one per section
    + All commands) and carries no &#x27; — the base leaks the
    apostrophe in the masthead ("here&#x27;s") and the plain-words
    line ("don&#x27;t"). The &amp; in section titles ("voice &amp;
    vision") is single-escaped HTML: it decodes under the HTML
    parse mode the render's <b> earns, so it stays — what must
    never appear is a raw entity in a plain delivery."""
    from nomorals.social.chat.control import menu_session_render

    rendered = menu_session_render(platform="telegram",
                                   public_only=False, home=True,
                                   continuation=False)
    text = rendered.text
    assert "&#x27;" not in text, text[:400]
    assert "&#39;" not in text, text[:400]
    assert "<b>" in text, text[:400]
    datas = _callback_datas(rendered.buttons)
    for key in ("list voice", "list games", "list search",
                "list tools", "list groups", "list media"):
        assert key in datas, datas


def test_menu_tap_edits_in_place_with_buttons(menu_pair):
    """The menu's edit path specifically (owner screenshot 06:07):
    a category tap on the userbot menu EDITS the live menu message
    in place — the edit carries the section's buttons and parse
    mode HTML (so the &amp; in section titles decodes), never a
    keyboardless plain re-render. The base's edit path drops the
    buttons (the 79dbb839 fix's whole point) — this pins the fixed
    shape on the userbot surface."""
    (rt_bot, _ad_b, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = (
        menu_pair)
    _stamp_bot_present(rt_bot, rt_user)
    user = ad_user["telegram"]
    msg = _dm_msg("/help", "h1", platform="telegram",
                  sender_id=OWNER_TG_ID, sender="Peacethefirst",
                  is_owner=True)
    rt_user._process_inner(msg)
    home = [s for s in user.sent
            if "command menu" in (s[0] or "")]
    assert home, "the userbot /help must post the menu home"
    home_idx = user.sent.index(home[0])
    mid = f"m{home_idx + 1}"
    assert any("list voice" in (d or "")
               for d in _callback_datas(home[0][1])), (
        "the posted menu home must carry its category buttons")
    tap = _dm_msg("/list voice", "h2", platform="telegram",
                  sender_id=OWNER_TG_ID, sender="Peacethefirst",
                  is_owner=True)
    tap.meta = {"is_owner": True, "tapped_message_id": mid,
                "callback_query": True}
    rt_user._process_inner(tap)
    assert user.edits, (
        "the category tap must edit the menu message in place, "
        "not post a fresh one")
    mid_e, text_e, buttons_e, parse_e = user.edits[0]
    assert mid_e == mid, "the tap edits the TAPPED message"
    assert buttons_e, "the edited menu page must carry buttons"
    assert parse_e == "HTML", (
        "the edit must carry HTML parse mode so &amp; decodes")
    assert "&#x27;" not in text_e, text_e[:400]


def _drive_game_list(kb_pair):
    """Drive a bare /game in the bot DM; return the bot adapter's
    answer sends (5-tuples: text, buttons, reply_to, parse_mode,
    reply_keyboard)."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = kb_pair
    _stamp_bot_present(rt_bot, rt_user)
    bot = ad_bot["telegram-bot"]
    rt_bot._process_inner(_dm_msg("/game", "g1",
                                  platform="telegram-bot",
                                  sender_id=MEMBER_TG_ID))
    answers = [s for s in bot.sent if not s[0].startswith("⏳")]
    assert answers, "the /game list must answer"
    return answers


def test_game_list_carries_start_buttons(kb_pair):
    """The /game list's OWN buttons (owner screenshot 06:10): one
    per game on the list's first page — tap a game, start it. The
    base authors only Leaderboard / My stats / PvP lobby / Events
    (no way to start the games the list names)."""
    answers = _drive_game_list(kb_pair)
    datas = []
    for _t, buttons, _r, _p, _k in answers:
        datas += _callback_datas(buttons)
    for slug in ("wordchain", "hangman", "numberguess", "two_truths",
                 "wyrr", "spy", "auction"):
        assert f"game {slug}" in datas, datas


def test_game_reply_has_no_preamble(kb_pair):
    """The /game reply is a long control reply — the same part-3
    removal: no "control reply — N chars · reading copy below"
    head on it either (owner screenshot 06:10 still shows it)."""
    answers = _drive_game_list(kb_pair)
    for text, _b, _r, _p, _k in answers:
        assert "reading copy below" not in text, text[:300]
        assert "control reply" not in text, text[:300]
        assert not text.startswith("📄"), text[:200]


def test_stale_battle_keyboard_clears_on_buttoned_long_reply(kb_pair):
    """The stale-keyboard class (owner screenshot 06:10): a battle
    menu showing in this chat must not sit under a later non-battle
    reply. The /game list is buttoned AND long, so the hide can
    ride neither the reply (one reply_markup per message) nor the
    deferred-hide consumer (it waits for a buttonless reply and the
    long path bypasses it entirely) — the hide rides a short carrier
    sent first (reply_keyboard=[]), and the flags clear. The base
    sends no carrier and the keyboard stays."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, _ad_u, _c_u, _t_u) = kb_pair
    _stamp_bot_present(rt_bot, rt_user)
    bot = ad_bot["telegram-bot"]
    msg = _dm_msg("/game", "g1", platform="telegram-bot",
                  sender_id=MEMBER_TG_ID)
    chat_key = str(msg.chat.key or "")
    assert chat_key, "the rig message must carry a chat key"
    # The screenshot's most likely state: the battle's finish
    # derived buttons, so its hide deferred to the next buttonless
    # reply (the pending set is the record). The /game list is
    # buttoned AND long, so that reply never lands it.
    rt_bot._game_pending_menu_hides().add(chat_key)
    rt_bot._process_inner(msg)
    carriers = [s for s in bot.sent if s[4] == []]
    assert carriers, (
        "a carrier with the remove verb must precede the reply "
        "while a battle menu is showing")
    assert bot.sent.index(carriers[0]) < len(bot.sent) - 1, (
        "the carrier precedes the main reply")
    assert chat_key not in rt_bot._game_pending_menu_hides(), (
        "the pending hide clears once the hide lands")
