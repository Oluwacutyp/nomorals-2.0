"""Peer-gaps batch 3: audsticker/prvset/readreceipt/setpp/
setwelcome/setgoodbye alias doors.

Audit on fcfa0296 (after antimedia/autodl/joinreq/nextgaps/
peergaps2 sibling batches): these peer words had no door, while
the departments already existed (audio-sticker maker, privacy
organ + its readreceipts category, myprofile photo, group
welcome/goodbye switches). Fake doors stay absent: getpp/
fullpp (no profile-pic fetch; /pp is couplepp), chatbot
(chatmode is per-chat reply mode, not an AI on/off),
warnreset/resetwarn (unwarn removes the latest warning only),
tagadmins/listadmins (no such department), setprefix (no
prefix config), tovn/remini/toimg (no such conversion).
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402

DOORS = ("audsticker", "prvset", "readreceipt", "setpp",
         "setwelcome", "setgoodbye")


def test_peer_doors_resolve_onto_departments():
    cases = {
        "/audsticker": ("audiosticker", ""),
        "/audsticker pack Mine": ("audiosticker", "pack Mine"),
        "/prvset": ("privacy", ""),
        "/prvset lastseen contacts": ("privacy",
                                      "lastseen contacts"),
        "/readreceipt none": ("privacy", "readreceipts none"),
        "/setpp": ("myprofile", "photo"),
        "/setpp remove": ("myprofile", "photo remove"),
        "/setwelcome on": ("gsettings", "welcome on"),
        "/setwelcome off": ("gsettings", "welcome off"),
        "/setgoodbye on": ("gsettings", "goodbye on"),
        "/setgoodbye off": ("gsettings", "goodbye off"),
    }
    for text, (kind, tail) in cases.items():
        cmd = control.parse_control(text)
        assert cmd is not None and cmd.kind == kind, text
        assert cmd.tail == tail, text
    for name in DOORS:
        assert name in control.PEER_ALIAS_COMMANDS
        assert name not in control.CONTROL_COMMANDS  # hidden
        assert name not in control.PUBLIC_COMMANDS


def test_readreceipt_bare_shows_privacy_truth():
    cmd = control.parse_control("/readreceipt")
    assert (cmd.kind, cmd.tail) == ("privacy", "")


def test_setwelcome_never_fakes_custom_text():
    # No custom-text setter grammar exists; text tails show the
    # group-settings truth instead of pretending text was set.
    for text in ("/setwelcome", "/setwelcome hello everyone",
                 "/setgoodbye bye all", "/setwelcome on please"):
        cmd = control.parse_control(text)
        assert (cmd.kind, cmd.tail) == ("gsettings", ""), text


def test_peer_door_scope_is_resolved_kind_scope():
    for text in ("/audsticker", "/prvset", "/readreceipt none",
                 "/setpp", "/setwelcome on", "/setgoodbye off"):
        cmd = control.parse_control(text)
        assert control.command_scope(
            text.split()[0][1:], cmd.tail) == \
            control.command_scope(cmd.kind, cmd.tail), text


def test_owner_departments_stay_personal():
    # prvset/readreceipt/setpp resolve onto owner-only kinds;
    # the alias can never widen who may run them.
    for text in ("/prvset", "/readreceipt none", "/setpp"):
        cmd = control.parse_control(text)
        assert control.command_scope(cmd.kind, cmd.tail) == \
            "personal", text


def test_fake_doors_stay_absent():
    for name in ("getpp", "fullpp", "chatbot", "warnreset",
                 "resetwarn", "tagadmins", "listadmins",
                 "setprefix", "tovn", "remini", "toimg"):
        assert name not in control.PEER_ALIAS_COMMANDS, name
        assert control.resolve_peer_alias(name, "x") is None, name


def test_addressee_and_case_resolve_too():
    # Telegram menu form /cmd@BotName and shouting both ride
    # the same door; plain/dot forms are normalized upstream
    # for every command alike (parse_control is slash-only).
    cmd = control.parse_control("/setwelcome@Devon_bot on")
    assert (cmd.kind, cmd.tail) == ("gsettings", "welcome on")
    cmd = control.parse_control("/PRVSET lastseen contacts")
    assert (cmd.kind, cmd.tail) == ("privacy",
                                    "lastseen contacts")
