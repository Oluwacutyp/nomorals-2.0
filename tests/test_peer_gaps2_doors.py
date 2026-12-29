"""Peer-gaps batch 2: attp/take/lyrics/badword-trio/antiflood
alias doors + alwaysonline/autoviewstatus toggle doors.

Audit on fcfa0296 (after antimedia/autodl/joinreq/nextgaps
sibling batches): these peer words had no door, while the
departments already existed (sticker maker, steal library,
player lyrics, floor banned-word organ, group flood limit,
presence-pack always_online/status_viewing toggles reachable
only via /pair toggle). tovn/remini stay absent — no
audio-to-voice-note or enhance conversion exists, and a door
onto nothing would be a fake.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.chatops import CHATOPS_COMMANDS  # noqa: E402


def test_peer_doors_resolve_onto_departments():
    cases = {
        "/attp hello world": ("sticker", "hello world"),
        "/take mypack": ("steal", "mypack"),
        "/lyrics some song": ("play", "lyrics some song"),
        "/antibadword on": ("gsettings", "filter on"),
        "/addbadword xyz": ("gsettings", "filter add xyz"),
        "/delbadword xyz": ("gsettings", "filter remove xyz"),
        "/antiflood 5": ("gsettings", "flood 5"),
        "/antiflood mode kick": ("gsettings", "flood mode kick"),
        "/antiflood duration 30m": ("gsettings",
                                    "flood duration 30m"),
    }
    for text, (kind, tail) in cases.items():
        cmd = control.parse_control(text)
        assert cmd is not None and cmd.kind == kind, text
        assert cmd.tail == tail, text
    for name in ("attp", "take", "lyrics", "antibadword",
                 "addbadword", "delbadword", "antiflood"):
        assert name in control.PEER_ALIAS_COMMANDS
        assert name not in control.CONTROL_COMMANDS  # hidden


def test_antiflood_never_fakes_an_off_switch():
    # The flood department has a limit/mode/duration, no off.
    # Bare/on/off show the group-settings truth instead of
    # pretending a switch flipped.
    for text in ("/antiflood", "/antiflood on", "/antiflood off"):
        cmd = control.parse_control(text)
        assert (cmd.kind, cmd.tail) == ("gsettings", ""), text


def test_peer_door_scope_is_resolved_kind_scope():
    for text in ("/attp hi", "/take x", "/lyrics y",
                 "/antibadword on", "/antiflood 5"):
        cmd = control.parse_control(text)
        assert control.command_scope(
            text.split()[0][1:], cmd.tail) == \
            control.command_scope(cmd.kind, cmd.tail), text


def test_conversion_doors_landed_separately():
    for name in ("tovn", "remini", "toimg"):
        assert name in control.PEER_ALIAS_COMMANDS


def test_toggle_doors_registry_personal_scope():
    for name in ("alwaysonline", "autoviewstatus"):
        assert name in control.CONTROL_COMMANDS
        assert name in control.COMMAND_DETAILS
        assert name in control.LIST_ONELINERS
        assert name in CHATOPS_COMMANDS
        assert name not in control.PUBLIC_COMMANDS
        assert control.command_scope(name, "on") == "personal"
        cmd = control.parse_control(f"/{name} on")
        assert (cmd.kind, cmd.tail) == (name, "on")
        listed = [n for _g, names in control.LIST_GROUPS
                  for n in names]
        assert listed.count(name) == 1


def test_toggle_doors_flip_the_pair_store(tmp_path):
    from nomorals.social.pairing import (
        AccountRecord, PairingRegistry)
    from nomorals.social.personal import (
        PersonalSurfaces, PersonalVault)

    registry = PairingRegistry(tmp_path / "paired.json")
    personal = PersonalSurfaces(
        registry, PersonalVault(tmp_path / "personal"))
    rec = registry.upsert(AccountRecord(
        id="whatsapp:2348012345678", platform="whatsapp",
        identity="2348012345678", status="linked",
        created_at=1.0))
    # Default OFF, same store /pair toggle flips.
    assert rec.toggle("always_online") is False
    assert rec.toggle("status_viewing") is False
    personal.set_toggle(rec.id, "always_online", True)
    personal.set_toggle(rec.id, "status_viewing", True)
    rec = registry.get(rec.id)
    assert rec.toggle("always_online") is True
    assert rec.toggle("status_viewing") is True
