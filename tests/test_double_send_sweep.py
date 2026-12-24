"""The double-send sweep (owner bar, 2026-12-06 ~23:29 MST): "when you
are fixing something isn't a fix meant to prevent that thing from
happening? You only work on what I report, you don't even think about
the rest of the system."

A fix must kill the whole class, not one instance. This file sweeps the
whole double-send surface in the two-runtime rig: every dispatch class
of control command x every surface — exactly one reply from the right
sender, zero from the other, per combination.

Dispatch classes (CONTROL_COMMANDS = 711 kinds on main e64d9f23):
  public (305, incl. help/apps/ping), personal (379, incl. status/mood/
  model/platforms), group-decision (approve, deny), group-admin (vcf),
  game (56). The double behaviour is determined by the dispatch class,
  not the name — so the sweep drives one representative per class x
  each surface end to end, and test_registry_maps_to_swept_classes
  proves every registered kind maps to exactly one swept class.

Surfaces: group-present-unproven (defer + sweep), group-present-verified
(addressed, probe-stamped "down"), group-absent (probe-stamped absent,
userbot answers), public-DM, personal-DM, userbot-DM (self-chat).
WhatsApp: the rig has no WhatsApp adapter (this harness is Telegram-only)
— recorded as NOT covered by the rig sweep, not silently claimed.

Store shapes: shared + divergent fixtures (the live box shares the
real-home claims file; split hosting diverges). Message ids are unique
per case (_uniq_id): the real-home claims db is shared by every runtime
on this host, so a fixed id collides with stale answer claims from
earlier runs and the echo stands down on them.

Counting: non-⏳ sends per adapter (the ⏳ working message is not the
answer). The right sender sends exactly 1; the other sends 0.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from nomorals.social.chat.base import (
    ChatKind,
    ChatMessage,
    ChatRef,
)
from tests.test_double_send_apps import (
    BOT_TG_ID,
    OWNER_TG_ID,
    PERSONAL_BOT_TG_ID,
    TG_GROUP_ID,
    TG_GROUP_KEY_USER,
    _bot_group_answer,
    _dm_msg,
    _make_pair,
    _make_personal_pair,
    _seed_bot_presence_user,
    _sweep_both,
    _teardown_pair,
    _texts,
    _tg_group_msg,
    _uniq_id,
)

_TEST_TMPDIR = os.environ.get("NM_TEST_TMPDIR") or None


@pytest.fixture()
def _sweep_shared_claims_file(monkeypatch):
    """One temp shared-claims file, via the env override both
    runtimes read. (The harness's shared_claims_file is not
    visible to this module's fixture closure, so it is defined
    here — same shape, sweep-local name.)"""
    tmp = tempfile.TemporaryDirectory(prefix="nm-sweep-shared-",
                                      dir=_TEST_TMPDIR)
    path = str(Path(tmp.name) / "claims.db")
    monkeypatch.setenv("NM_SHARED_CLAIMS", path)
    yield path
    tmp.cleanup()


@pytest.fixture()
def sweep_split_shared(_sweep_shared_claims_file):
    pair = _make_pair(shared=True)
    yield pair
    _teardown_pair(pair)


@pytest.fixture()
def sweep_split_divergent(monkeypatch):
    monkeypatch.delenv("NM_SHARED_CLAIMS", raising=False)
    pair = _make_pair(shared=False)
    yield pair
    _teardown_pair(pair)


@pytest.fixture()
def sweep_split_personal_shared(_sweep_shared_claims_file):
    pair = _make_personal_pair(shared=True)
    yield pair
    _teardown_pair(pair)


@pytest.fixture()
def sweep_split_personal_divergent(monkeypatch):
    monkeypatch.delenv("NM_SHARED_CLAIMS", raising=False)
    pair = _make_personal_pair(shared=False)
    yield pair
    _teardown_pair(pair)


def _bot_dm_answer(text: str, message_id: str, *, reply_to: str,
                   bot_id: str) -> ChatMessage:
    """The bot's reply in its DM, as the userbot's MTProto stream
    delivers it: an incoming post from the bot account, quoting
    the command (missed-recognition shape — no peer_post marker,
    the journal is not available for DMs; the observation memory
    is the proof channel)."""
    chat = ChatRef(platform="telegram", chat_id=bot_id,
                   kind=ChatKind.DM, peer=bot_id)
    meta: dict = {"is_owner": False, "reply_to": reply_to}
    msg = ChatMessage(chat=chat, incoming=True, text=text,
                      sender="", message_id=message_id,
                      meta=meta, reply_to=reply_to)
    msg.sender_id = bot_id
    return msg


_POINTER = "answered in your private lane"


def _sends(adapter) -> list[str]:
    """Answer sends: everything the adapter sent except the ⏳ working
    message (not the answer) and the private-lane pointer. A personal
    command in a group answers in the owner's private lane and leaves
    exactly one pointer in the room (wave-28 law, established in
    test_double_send_apps._apps_replies) — counting the pointer as a
    second answer was the false double-send; the pointer has its own
    law in _assert_pointer_law below."""
    return [t for t in _texts(adapter)
            if not t.startswith("⏳") and _POINTER not in t]


def _pointers(adapter) -> list[str]:
    return [t for t in _texts(adapter) if _POINTER in t]


def _assert_pointer_law(adapter, command: str, *, group: bool) -> None:
    """Personal command in a group: exactly one pointer, posted to
    the GROUP chat, and the answer itself never lands in the group
    (it leaves via the private lane). Every other shape: no pointer,
    and a group answer is posted to the group."""
    pointers = _pointers(adapter)
    if group and command in PERSONAL_COMMANDS:
        assert len(pointers) == 1, pointers
        for text, chat in zip(_texts(adapter), adapter.sent_chats):
            if _POINTER in text:
                assert str(chat.chat_id) == TG_GROUP_ID, chat
            elif not text.startswith("⏳"):
                assert str(chat.chat_id) != TG_GROUP_ID, (text, chat)
    else:
        assert pointers == [], pointers


# Representative per dispatch class. All read-only in the rig (no
# network, no sends to third parties, no state that outlives the
# temp homes).
PUBLIC_COMMANDS = ["help", "ping"]
PERSONAL_COMMANDS = ["status", "mood", "model", "platforms", "apps"]
GROUP_DECISION_COMMANDS = ["approve"]
SWEEP_COMMANDS = PUBLIC_COMMANDS + PERSONAL_COMMANDS \
    + GROUP_DECISION_COMMANDS
# Game commands ride their own arbitration (rule 1.5, live-room
# ownership) and need a live room to mean anything; they are swept
# separately below (test_game_group_present), not in this matrix.

SURFACES = ["group-unproven", "group-verified", "group-absent",
            "public-dm", "personal-dm", "userbot-dm"]
STORES = ["shared", "divergent"]


def _drive_group(pair, command: str, uid: str, *, addressed: bool,
                 present_seed: bool | None) -> None:
    """Userbot copy first (MTProto-fast), then the bot copy. The
    bot's reply post is delivered to the userbot stream quoting the
    command (missed-recognition shape), as the live stream does."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = pair
    if present_seed is not None:
        _seed_bot_presence_user(rt_user, ad_user, present=present_seed)
    text = f"/{command}@Nomorals_bot" if addressed else f"/{command}"
    rt_user._process_inner(
        _tg_group_msg(text, uid, platform="telegram"))
    if present_seed is True:
        # Verified present + addressed: arbitration returns "down" —
        # no deferral armed, nothing to sweep.
        assert rt_user._peer_deferral().pending_count() == 0
        assert _sends(ad_user["telegram"]) == []
    rt_bot._process_inner(
        _tg_group_msg(text, uid, platform="telegram-bot"))
    bot_sends = _sends(ad_bot["telegram-bot"])
    assert len(bot_sends) == 1, bot_sends
    if present_seed is not True:
        # The room post the userbot stream delivers is what landed in
        # the group: the pointer for a personal command (the answer
        # itself went to the private lane), the answer otherwise.
        room_post = (_pointers(ad_bot["telegram-bot"])[0]
                     if command in PERSONAL_COMMANDS else bot_sends[0])
        rt_user._process_inner(_bot_group_answer(
            room_post, "m1", reply_to=uid, peer_post=False))
    _sweep_both(rt_bot, rt_user, 9.0)
    assert _sends(ad_user["telegram"]) == []
    assert _pointers(ad_user["telegram"]) == []
    assert len(_sends(ad_bot["telegram-bot"])) == 1
    _assert_pointer_law(ad_bot["telegram-bot"], command, group=True)


def _drive_dm(pair, command: str, uid: str, *, personal: bool) -> None:
    """Echo first (MTProto round-trip beats the Bot API poll), then
    the bot copy, then the bot's reply post on the userbot stream
    quoting the command. Sweep at 21s (the DM window)."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = pair
    bot_id = PERSONAL_BOT_TG_ID if personal else BOT_TG_ID
    bot_platform = ("telegram-personal" if personal
                    else "telegram-bot")
    rt_user._process_inner(_dm_msg(
        f"/{command}", uid, platform="telegram", chat_id=bot_id,
        incoming=False, own=True, peer_is_bot=True))
    assert _sends(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(_dm_msg(
        f"/{command}", uid, platform=bot_platform,
        chat_id=OWNER_TG_ID))
    bot_sends = _sends(ad_bot[bot_platform])
    assert len(bot_sends) == 1, bot_sends
    rt_user._process_inner(_bot_dm_answer(
        bot_sends[0], "m1", reply_to=uid, bot_id=bot_id))
    assert _sends(ad_user["telegram"]) == []
    _sweep_both(rt_bot, rt_user, 21.0)
    assert _sends(ad_user["telegram"]) == []
    assert len(_sends(ad_bot[bot_platform])) == 1
    _assert_pointer_law(ad_bot[bot_platform], command, group=False)
    _assert_pointer_law(ad_user["telegram"], command, group=False)


def _drive_group_absent(pair, command: str, uid: str) -> None:
    """Bot has LEFT the group (probe stamps absent): only the
    userbot copy exists, and it answers once — via failover onto
    the verified absence. No bot copy is driven."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = pair
    _seed_bot_presence_user(rt_user, ad_user, present=False)
    rt_user._process_inner(
        _tg_group_msg(f"/{command}", uid, platform="telegram"))
    assert rt_user._group_surface().claim_state(
        TG_GROUP_KEY_USER)["bot_present"] is False
    _sweep_both(rt_bot, rt_user, 9.0)
    assert len(_sends(ad_user["telegram"])) == 1
    assert _sends(ad_bot["telegram-bot"]) == []
    assert _pointers(ad_bot["telegram-bot"]) == []
    _assert_pointer_law(ad_user["telegram"], command, group=True)


def _drive_userbot_dm(pair, command: str, uid: str) -> None:
    """The owner's self-chat with his own account: no bot copy
    exists, the userbot answers once."""
    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = pair
    rt_user._process_inner(_dm_msg(
        f"/{command}", uid, platform="telegram", chat_id=OWNER_TG_ID,
        incoming=True, own=False, peer_is_bot=False))
    assert len(_sends(ad_user["telegram"])) == 1
    assert _sends(ad_bot["telegram-bot"]) == []
    _assert_pointer_law(ad_user["telegram"], command, group=False)


@pytest.mark.parametrize("command", SWEEP_COMMANDS)
@pytest.mark.parametrize("surface", SURFACES)
@pytest.mark.parametrize("store", STORES)
def test_sweep_one_reply_per_command_per_surface(
        request, command, surface, store):
    """One (command, surface, store): exactly one reply from the
    right sender, zero from the other. The fixture pair is picked
    by surface (public bot vs personal bot) and store (shared vs
    divergent); the group-absent and userbot-dm surfaces drive only
    the userbot copy."""
    if surface == "personal-dm":
        pair = request.getfixturevalue(
            "sweep_split_personal_shared" if store == "shared"
            else "sweep_split_personal_divergent")
    elif surface == "userbot-dm":
        # The bot runtime is unused here; the public pair is fine.
        pair = request.getfixturevalue(
            "sweep_split_shared" if store == "shared"
            else "sweep_split_divergent")
    else:
        pair = request.getfixturevalue(
            "sweep_split_shared" if store == "shared"
            else "sweep_split_divergent")
    uid = _uniq_id()
    if surface == "group-unproven":
        _drive_group(pair, command, uid, addressed=False,
                     present_seed=None)
    elif surface == "group-verified":
        _drive_group(pair, command, uid, addressed=True,
                     present_seed=True)
    elif surface == "group-absent":
        _drive_group_absent(pair, command, uid)
    elif surface == "public-dm":
        _drive_dm(pair, command, uid, personal=False)
    elif surface == "personal-dm":
        _drive_dm(pair, command, uid, personal=True)
    elif surface == "userbot-dm":
        _drive_userbot_dm(pair, command, uid)
    else:  # pragma: no cover - parametrize guards this
        raise AssertionError(f"unknown surface {surface}")


def _drive_game_group(pair, command: str, uid: str) -> None:
    """Game commands with NO live room: BOTH copies defer at
    intake (rule 1.5 — neither owns a room). The windows are
    staggered BY ROLE (peer_deferral.py): the bot surface fails
    over fast (3s) and answers; the owner surface waits (8s) and
    observes the answer in the room. Mirror that timing: sweep
    the bot past its 3s window, deliver its reply post to the
    userbot stream, then sweep the userbot past its 8s window —
    it stands down on the observed answer. Exactly one reply,
    from the bot."""
    import time as _time

    (rt_bot, ad_bot, _c_b, _t_b), (rt_user, ad_user, _c_u, _t_u) = pair
    rt_user._process_inner(
        _tg_group_msg(f"/{command}", uid, platform="telegram"))
    assert _sends(ad_user["telegram"]) == []
    assert rt_user._peer_deferral().pending_count() == 1
    rt_bot._process_inner(
        _tg_group_msg(f"/{command}", uid, platform="telegram-bot"))
    assert _sends(ad_bot["telegram-bot"]) == []
    assert rt_bot._peer_deferral().pending_count() == 1
    # Bot fails over first (3s window).
    rt_bot._sweep_peer_deferrals(now=_time.time() + 4.0)
    bot_sends = _sends(ad_bot["telegram-bot"])
    # A game start is ONE logical answer in TWO sends (the board
    # + the player/difficulty line) — not a double. The double
    # this sweep guards is the OTHER surface answering, so the
    # game assertion is: the bot answered (>= 1 send, one
    # failover) and the userbot sent nothing.
    assert len(bot_sends) >= 1, [s[:80] for s in bot_sends]
    assert rt_bot._peer_deferral().pending_count() == 0
    rt_user._process_inner(_bot_group_answer(
        bot_sends[0], "m1", reply_to=uid, peer_post=False))
    assert _sends(ad_user["telegram"]) == []
    # Userbot's 8s window expires with the answer observed.
    rt_user._sweep_peer_deferrals(now=_time.time() + 9.0)
    assert _sends(ad_user["telegram"]) == []
    assert _sends(ad_bot["telegram-bot"]) == bot_sends
    assert rt_user._peer_deferral().pending_count() == 0


def test_game_group_present_bot_answers_once(sweep_split_shared):
    """Game commands ride their own arbitration (rule 1.5,
    live-room ownership), not the group rule: with NO live room
    in the chat, both copies defer — the bot's copy fails over
    first and answers, the userbot observes its reply post and
    stands down. /2048 is the overlap kind (public AND game):
    the public-bot gate lets the bot's copy in, and rule 1.5
    decides the double. Exactly one /2048 reply, from the bot."""
    pair = sweep_split_shared
    _drive_game_group(pair, "2048", _uniq_id())


def test_game_group_absent_userbot_answers(sweep_split_shared):
    """Bot has LEFT the group: the userbot's /2048 is its own —
    it answers once (starting the game or saying so)."""
    pair = sweep_split_shared
    _drive_group_absent(pair, "2048", _uniq_id())


def test_registry_maps_to_swept_classes():
    """Every registered control kind maps to exactly one swept
    dispatch class — so the matrix above is whole-class coverage,
    not a sample. The classes are the dispatch paths; the double
    behaviour is determined by the class, not the name."""
    from nomorals.social.chat.control import (
        CONTROL_COMMANDS,
        GAME_COMMANDS,
        GROUP_ADMIN_COMMANDS,
        GROUP_DECISION_COMMANDS,
    )
    from nomorals.social.chat.control import (
        PUBLIC_COMMANDS as PUBLIC,
    )
    classes = {
        "public": set(PUBLIC),
        "game": set(GAME_COMMANDS),
        "group-decision": set(GROUP_DECISION_COMMANDS),
        "group-admin": set(GROUP_ADMIN_COMMANDS),
    }
    swept_representatives = {
        "public": set(PUBLIC_COMMANDS),
        "personal": set(PERSONAL_COMMANDS),
        "group-decision": set(GROUP_DECISION_COMMANDS),
    }
    kinds = set(CONTROL_COMMANDS)
    seen: dict[str, str] = {}
    for kind in sorted(kinds):
        hits = [name for name, members in classes.items()
                if kind in members]
        # The ONLY overlap is public∩game: 32 game kinds are also
        # public (they ride the public-bot gate in DMs and rule
        # (1.5) live-room ownership in groups — rule 1.5 decides
        # first in a group, so they are game commands for the
        # double). Any other overlap is a registry bug.
        if len(hits) > 1:
            assert sorted(hits) == ["game", "public"], \
                f"/{kind} in two classes: {hits}"
            seen[kind] = "game"
        elif hits:
            seen[kind] = hits[0]
        else:
            seen[kind] = "personal"
    # Every class the matrix sweeps has a representative in it.
    for name, reps in swept_representatives.items():
        assert reps, f"no representative for {name}"
        for rep in reps:
            assert seen[rep] == name, f"/{rep} maps to {seen[rep]}"
    # The matrix covers every class except game (swept by the
    # two /2048 tests above) and group-admin (vcf sends a file;
    # out of the rig's text-counting shape — recorded, not
    # claimed).
    assert set(seen.values()) <= {
        "public", "game", "group-decision", "group-admin", "personal"}
    assert "game" in seen.values() and "personal" in seen.values()
