"""Wave 26: wave-25 departments wired into the real command surface.

Registry (control.py) + dispatch (wave26_commands.py) pinned
together; every department exercised end-to-end on fake transport
only — no network, no credentials, isolated NM_HOME per test.
"""
from __future__ import annotations

import struct

import pytest

from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    LIST_GROUPS,
    LIST_ONELINERS,
    PUBLIC_COMMANDS,
    caller_may_run,
    command_audience,
    command_scope,
    detailed_help,
    help_text,
    list_catalog,
    parse_control,
    public_menu_text,
)
from nomorals.social.chat.wave26_commands import (
    DECLARED_ACTIONS,
    FAKE_TRANSPORT_NOTE,
    WAVE26_KINDS,
    CommandContext,
    Wave26Services,
    handle_wave26_command,
    handle_wave26_text,
)

GROUP = "120363000000@g.us"
ALICE = "111@s.whatsapp.net"
BOB = "222@s.whatsapp.net"
KEY = {"remoteJid": GROUP, "fromMe": False, "id": "M1",
       "participant": ALICE}


def webp() -> bytes:
    body = (b"VP8X" + struct.pack("<I", 10) + bytes([0, 0, 0, 0])
            + (511).to_bytes(3, "little") * 2)
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body


@pytest.fixture()
def svc(tmp_path):
    services = Wave26Services(home=tmp_path)
    yield services
    services.close()


def ctx(tmp_path, **kw) -> CommandContext:
    base = dict(chat_id=GROUP, chat_kind="group", sender_id=ALICE,
                is_group_admin=True, home=tmp_path)
    base.update(kw)
    return CommandContext(**base)


def run(svc, tmp_path, kind, tail="", **kw):
    return handle_wave26_command(kind, tail, ctx(tmp_path, **kw), svc)


# ── registry: registration, scope, help, catalog ─────────────────────

def test_every_kind_registered_public_with_help_and_catalog_slot():
    for kind in WAVE26_KINDS:
        assert kind in CONTROL_COMMANDS, kind
        assert kind in PUBLIC_COMMANDS, kind
        # public-first: a non-owner stranger may run every kind;
        # department authority gates decide inside the room.
        assert command_scope(kind) == "public", kind
        assert caller_may_run(kind, is_owner=False), kind
        assert command_audience(kind, in_group=True)["may_run"], kind
        details = COMMAND_DETAILS[kind]
        assert details["what"] and details["usage"] \
            and details["example"], kind
        assert LIST_ONELINERS[kind], kind
        slots = [g for g, kinds in LIST_GROUPS if kind in kinds]
        assert len(slots) == 1, (kind, slots)
        assert f"/{kind}" in help_text(), kind
        assert f"/{kind}" in list_catalog(), kind
        assert detailed_help(kind), kind


def test_public_menu_lists_wave26_kinds():
    menu = public_menu_text()
    for kind in WAVE26_KINDS:
        assert f"/{kind}" in menu, kind


def test_parse_control_accepts_and_arms_pending_on_missing_args():
    assert parse_control("/theme emerald").kind == "theme"
    assert parse_control("/card 250 USD lunch").kind == "card"
    assert parse_control("/saudio").kind == "saudio"
    for text in ("/delsticker", "/bubblecolor", "/reactmsg"):
        cmd = parse_control(text)
        assert cmd.kind == "error", text
        assert cmd.usage_error is not None
        assert cmd.usage_error.pending is not None, text
        assert cmd.usage_error.pending.scope == "public"
        assert cmd.usage_error.actions, text


def test_unknown_kind_is_not_ours_and_never_silent(svc, tmp_path):
    assert handle_wave26_command("nosuchkind", "", ctx(tmp_path),
                                 svc) is None
    assert handle_wave26_text("hello there", ctx(tmp_path), svc) is None
    result = handle_wave26_text(".theme list", ctx(tmp_path), svc)
    assert result is not None and result.ok and result.reply


def test_declared_actions_are_closed(svc, tmp_path):
    for kind in WAVE26_KINDS:
        result = run(svc, tmp_path, kind, "")
        assert result is not None and result.reply.strip(), kind
        assert result.action in DECLARED_ACTIONS[kind], kind


# ── stickers ─────────────────────────────────────────────────────────

def test_sticker_save_list_react_delete_group_tenant(svc, tmp_path):
    saved = run(svc, tmp_path, "setsticker", "gato #fofo pack:animais",
                quoted_key=KEY, quoted_media=webp())
    assert saved.ok and "saved: gato" in saved.reply
    # Another member of the same group sees the shared collection.
    listed = run(svc, tmp_path, "liststickers", "pack:animais",
                 sender_id=BOB, is_group_admin=False)
    assert listed.ok and "gato" in listed.reply
    reacted = run(svc, tmp_path, "stickreact", "3",
                  sender_id=BOB, is_group_admin=False, quoted_key=KEY)
    assert reacted.ok and "reacted 3/3" in reacted.reply
    assert FAKE_TRANSPORT_NOTE in reacted.reply
    assert len(svc.stickers.transport.sent) == 3
    emoji = run(svc, tmp_path, "reactmsg", "2 🔥",
                sender_id=BOB, is_group_admin=False, quoted_key=KEY)
    assert emoji.ok and len(svc.stickers.transport.sent) == 5


def test_sticker_delete_authority_and_missing_media(svc, tmp_path):
    run(svc, tmp_path, "setsticker", "gato",
        quoted_key=KEY, quoted_media=webp())
    # Non-saver member cannot delete; refusal is spoken, not silent.
    denied = run(svc, tmp_path, "delsticker", "gato",
                 sender_id=BOB, is_group_admin=False, quoted_key=KEY)
    assert not denied.ok and "may not delete" in denied.reply
    # The saver can.
    gone = run(svc, tmp_path, "delsticker", "gato", quoted_key=KEY)
    assert gone.ok and "deleted gato" in gone.reply
    # No quoted sticker: instruction, nothing saved.
    bare = run(svc, tmp_path, "setsticker", "gato")
    assert not bare.ok and "Quote" in bare.reply and bare.actions
    # No quoted target for a reaction.
    no_target = run(svc, tmp_path, "stickreact", "3")
    assert not no_target.ok and "Quote" in no_target.reply
    # Missing args arm the pending-input capture.
    pending = run(svc, tmp_path, "delsticker", "")
    assert pending.pending is not None
    assert pending.pending.complete("gato") == "/delsticker gato"
    assert pending.pending.complete("/theme") is None


def test_sticker_dm_collection_is_the_senders(svc, tmp_path):
    dm = dict(chat_id=ALICE, chat_kind="dm", is_group_admin=False)
    saved = run(svc, tmp_path, "salvarfig", "gato",
                quoted_media=webp(), **dm)
    assert saved.ok
    listed = run(svc, tmp_path, "listarfig", "", **dm)
    assert "gato" in listed.reply
    # A different DM tenant does not see it.
    other = run(svc, tmp_path, "liststickers", "",
                chat_id=BOB, chat_kind="dm", sender_id=BOB,
                is_group_admin=False)
    assert "gato" not in other.reply


# ── themes ───────────────────────────────────────────────────────────

def test_theme_group_admin_gate_and_honest_state(svc, tmp_path):
    member = run(svc, tmp_path, "theme", "emerald",
                 sender_id=BOB, is_group_admin=False)
    assert not member.ok and "not an admin" in member.reply
    assert svc.themes.transport.sent == []
    admin = run(svc, tmp_path, "theme", "emerald")
    assert admin.ok and "sent-unverified" in admin.reply
    assert FAKE_TRANSPORT_NOTE in admin.reply
    assert admin.actions  # undo / themecheck declared next steps
    check = run(svc, tmp_path, "themecheck", "",
                sender_id=BOB, is_group_admin=False)
    assert check.ok and "Emerald" in check.reply
    assert "no theme query verb" in check.reply
    undo = run(svc, tmp_path, "theme", "undo")
    assert undo.ok


def test_theme_dm_party_and_wallpaper_shapes(svc, tmp_path):
    dm = dict(chat_id=BOB, chat_kind="dm", sender_id=ALICE,
              is_group_admin=False)
    assert run(svc, tmp_path, "theme", "list", **dm).ok
    assert run(svc, tmp_path, "bubblecolor", "#1F7A5C", **dm).ok
    bare = run(svc, tmp_path, "wallpaper", "", **dm)
    assert not bare.ok and "Attach or quote" in bare.reply
    assert FAKE_TRANSPORT_NOTE not in bare.reply
    with_image = run(svc, tmp_path, "wallpaper", "",
                     quoted_media=webp(), **dm)
    assert with_image.ok, with_image.reply
    assert run(svc, tmp_path, "wallpaper", "dim 30%", **dm).ok
    bad = run(svc, tmp_path, "theme", "nosuchpreset", **dm)
    assert not bad.ok and bad.reply
    pending = run(svc, tmp_path, "bubblecolor", "", **dm)
    assert pending.pending is not None


# ── audiosticker ─────────────────────────────────────────────────────

def test_audiosticker_session_pack_and_alias(svc, tmp_path):
    armed = run(svc, tmp_path, "audiosticker", "",
                sender_id=BOB, is_group_admin=False)
    assert armed.ok and armed.action == "arm"
    assert "photo" in armed.reply and armed.actions
    status = run(svc, tmp_path, "saudio", "status",
                 sender_id=BOB, is_group_admin=False)
    assert "armed" in status.reply
    pack = run(svc, tmp_path, "saudio", 'pack "Devon Sounds" "Steph"',
               sender_id=BOB, is_group_admin=False)
    assert pack.ok and "Pack set" in pack.reply
    half = run(svc, tmp_path, "audiosticker", 'pack "OnlyName"',
               sender_id=BOB, is_group_admin=False)
    assert not half.ok and half.pending is not None
    assert half.pending.complete("Steph") == \
        '/audiosticker pack "OnlyName" Steph'
    cancelled = run(svc, tmp_path, "audiosticker", "cancel",
                    sender_id=BOB, is_group_admin=False)
    assert cancelled.ok and "cancelled" in cancelled.reply
    unknown = run(svc, tmp_path, "audiosticker", "bogus",
                  sender_id=BOB, is_group_admin=False)
    assert not unknown.ok and unknown.reply


# ── birthdays ────────────────────────────────────────────────────────

def test_birthday_self_add_consent_and_listing(svc, tmp_path):
    member = dict(sender_id=BOB, is_group_admin=False)
    added = run(svc, tmp_path, "birthday",
                "add me 1990-05-17 Bob --groups --wishes", **member)
    assert added.ok and "opted in" in added.reply
    shown = run(svc, tmp_path, "bday", "show me", **member)
    assert shown.ok and "1990-05-17" in shown.reply
    listed = run(svc, tmp_path, "birthdays", "upcoming 366", **member)
    assert listed.ok and "Bob" in listed.reply
    wish = run(svc, tmp_path, "birthday",
               f"wish {BOB} happy birthday!", sender_id=ALICE)
    assert wish.ok and "scheduled" in wish.reply
    out = run(svc, tmp_path, "birthday", "opt-out me", **member)
    assert out.ok
    listed_after = run(svc, tmp_path, "bdays", "upcoming 366",
                       **member)
    assert "Bob" not in listed_after.reply


def test_birthday_other_add_pending_and_consent_is_personal(
        svc, tmp_path):
    added = run(svc, tmp_path, "birthday",
                f"add {BOB} 1992-01-01 Bob",
                sender_id=ALICE, is_group_admin=False)
    assert added.ok and "pending" in added.reply
    # Pending = invisible to the group listing.
    listed = run(svc, tmp_path, "birthdays", "upcoming 366",
                 sender_id=ALICE, is_group_admin=False)
    assert "Bob" not in listed.reply
    # A third party cannot opt Bob in.
    forged = run(svc, tmp_path, "birthday", f"opt-in {BOB} --groups",
                 sender_id="333@s.whatsapp.net",
                 is_group_admin=False)
    assert not forged.ok and "Consent is personal" in forged.reply
    # Bob himself can.
    own = run(svc, tmp_path, "birthday", "opt-in me --groups",
              sender_id=BOB, is_group_admin=False)
    assert own.ok
    listed_after = run(svc, tmp_path, "birthdays", "upcoming 366",
                           sender_id=ALICE, is_group_admin=False)
    assert "Bob" in listed_after.reply
    # Tenant isolation: another group sees nothing.
    elsewhere = run(svc, tmp_path, "birthdays", "upcoming 366",
                    chat_id="999@g.us", sender_id=ALICE,
                    is_group_admin=False)
    assert "Bob" not in elsewhere.reply
    # Erasure is personal too.
    denied = run(svc, tmp_path, "birthday", f"forget {BOB}",
                 sender_id="333@s.whatsapp.net",
                 is_group_admin=False)
    assert not denied.ok
    gone = run(svc, tmp_path, "birthday", "forget me",
               sender_id=BOB, is_group_admin=False)
    assert gone.ok and "erased" in gone.reply


def test_birthday_usage_and_pending(svc, tmp_path):
    bare = run(svc, tmp_path, "birthday", "",
               sender_id=BOB, is_group_admin=False)
    assert bare.ok and "consent-first" in bare.reply
    bad = run(svc, tmp_path, "birthday", "add me notadate",
              sender_id=BOB, is_group_admin=False)
    assert not bad.ok and "usage" in bad.reply
    banner = run(svc, tmp_path, "birthdays", "banner",
                 sender_id=BOB, is_group_admin=False,
                 member_ids=(ALICE, BOB))
    assert banner.ok and banner.reply


# ── richmsg ──────────────────────────────────────────────────────────

def test_richmsg_catalog_buttons_poll_location_template(svc, tmp_path):
    catalog = run(svc, tmp_path, "richmsg", "")
    assert catalog.ok and "catalogued kinds" in catalog.reply
    assert "unverified" in catalog.reply
    buttons = run(svc, tmp_path, "richmsg",
                  "buttons Pick one | Yes | No")
    assert buttons.ok and buttons.data["spec"]["kind"] == "interactive"
    assert FAKE_TRANSPORT_NOTE in buttons.reply
    poll = run(svc, tmp_path, "richmsg", "poll Lunch? | Sushi | Pizza")
    assert poll.ok and poll.data["spec"]["kind"] == "poll"
    loc = run(svc, tmp_path, "richmsg", "location 6.5 3.3 Lagos")
    assert loc.ok and loc.data["spec"]["kind"] == "location"
    tpl = run(svc, tmp_path, "richmsg", "template hello_world en Bob")
    assert tpl.ok and tpl.data["spec"]["kind"] == "template"
    assert len(svc.richmsg.transport.sent) == 4
    bogus = run(svc, tmp_path, "richmsg", "bogusverb")
    assert not bogus.ok and "usage" in bogus.reply
    half = run(svc, tmp_path, "richmsg", "poll OnlyQuestion")
    assert not half.ok and half.pending is not None


def test_card_is_labelled_preview_only(svc, tmp_path):
    card = run(svc, tmp_path, "card", "250.00 USD thanks for lunch",
               sender_name="Stephanie")
    assert card.ok
    assert "NOT A REAL PAYMENT REQUEST" in card.reply
    assert "preview only" in card.reply
    assert card.data["spec"]["fields"]["amount_minor"] == 25000
    # Nothing was sent anywhere.
    assert svc.richmsg.transport.sent == []
    via_rich = run(svc, tmp_path, "richmsg", "card 10 EUR hi")
    assert via_rich.ok and "NOT A REAL" in via_rich.reply
    bare = run(svc, tmp_path, "card", "")
    assert not bare.ok and bare.pending is not None
    assert bare.pending.complete("5 USD hi") == "/card 5 USD hi"
    bad = run(svc, tmp_path, "card", "lots USD")
    assert not bad.ok and bad.reply
