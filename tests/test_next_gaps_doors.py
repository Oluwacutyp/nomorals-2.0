"""Next parity gaps: alive/ssweb/tldr/emojimix/open-close doors
+ autoreact/pmblocker/autobio personal toggles.

Peer words resolve onto existing departments (ping/webshot/
floor docai/floor emojimix/lock-all); the three toggles join
PERSONAL_TOGGLES with real adapter seams, default OFF,
exactly-once, owner-stop held, DM-only, honest journal.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.chatops import CHATOPS_COMMANDS  # noqa: E402

DM = "whatsapp:2348011111111@s.whatsapp.net"
GROUP = "whatsapp:120363000000000000@g.us"


def _personal(tmp_path, **seams):
    from nomorals.social.pairing import AccountRecord, PairingRegistry
    from nomorals.social.personal import PersonalSurfaces, PersonalVault

    registry = PairingRegistry(tmp_path / "paired.json")
    vault = PersonalVault(tmp_path / "personal")
    personal = PersonalSurfaces(registry, vault, **seams)
    rec = registry.upsert(AccountRecord(
        id="whatsapp:2348012345678", platform="whatsapp",
        identity="2348012345678", status="linked", created_at=1.0))
    return personal, registry, vault, rec


def _dm(personal, mid="m1", ts=100.0, chat_key=DM, sender="2348011111111"):
    return personal.observe_message(
        "whatsapp", chat_key=chat_key, sender_id=sender,
        message_id=mid, text="hi", incoming=True, ts=ts)


def test_peer_doors_resolve_onto_departments():
    cases = {
        "/alive": ("ping", ""),
        "/ssweb https://example.com": ("webshot", "https://example.com"),
        "/tldr some long text here": ("arena_floor_docai",
                                      "some long text here"),
        "/emojimix 😀 🔥": ("arena_floor_emojimix", "😀 🔥"),
        "/close": ("lock", "all"),
        "/open": ("unlock", "all"),
    }
    for text, (kind, tail) in cases.items():
        cmd = control.parse_control(text)
        assert cmd is not None and cmd.kind == kind, text
        assert cmd.tail == tail, text
    for name in ("alive", "ssweb", "tldr", "emojimix", "open", "close"):
        assert name in control.PEER_ALIAS_COMMANDS
        assert name not in control.CONTROL_COMMANDS  # hidden doors


def test_peer_door_scope_is_resolved_kind_scope():
    assert control.command_scope("alive") == "public"
    assert control.command_scope("ssweb", "https://x") == "public"
    assert control.command_scope("close") == \
        control.command_scope("lock", "all")
    assert control.command_scope("open") == \
        control.command_scope("unlock", "all")


def test_toggle_registry_default_off_owner_only(tmp_path):
    from nomorals.social.pairing import (
        PERSONAL_TOGGLES, TOGGLE_SHORT_CODES, TOGGLE_SHORT_NAMES)
    for name in ("autoreact", "pmblocker", "autobio"):
        assert name in PERSONAL_TOGGLES
        assert name in CHATOPS_COMMANDS
        assert name in control.CONTROL_COMMANDS
        assert name in control.COMMAND_DETAILS
        assert name in control.LIST_ONELINERS
        assert name not in control.PUBLIC_COMMANDS
        assert control.command_scope(name, "on") == "personal"
        code = TOGGLE_SHORT_CODES[name]
        assert TOGGLE_SHORT_NAMES[code] == name
        cmd = control.parse_control(f"/{name} on")
        assert (cmd.kind, cmd.tail) == (name, "on")
    _p, _r, _v, rec = _personal(tmp_path)
    for name in ("autoreact", "pmblocker", "autobio"):
        assert rec.toggle(name) is False


def test_autoreact_exactly_once_and_journal(tmp_path):
    reacts = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        message_reactor=lambda r, ck, mid, e:
        reacts.append((ck, mid, e)) or True)
    _dm(personal)
    assert reacts == []  # default OFF
    registry.set_toggles(rec.id, autoreact=True)
    _dm(personal, mid="m2", ts=101.0)
    _dm(personal, mid="m2", ts=102.0)  # redelivery: no-op
    _dm(personal, mid="m3", ts=103.0)
    assert reacts == [(DM, "m2", "❤️"), (DM, "m3", "❤️")]
    rows = [r for r in vault.journal(rec.id)
            if r["kind"] == "autoreact"]
    assert len(rows) == 2
    assert personal.toggle_activity(rec.id)["autoreact"] == 103.0


def test_pmblocker_once_per_sender_never_self(tmp_path):
    blocks = []
    personal, registry, vault, rec = _personal(
        tmp_path, pm_blocker=lambda r, s: blocks.append(s) or True)
    registry.set_toggles(rec.id, pmblocker=True)
    _dm(personal, mid="a", ts=100.0)
    _dm(personal, mid="b", ts=101.0)  # same sender: once
    _dm(personal, mid="c", ts=102.0, sender="2348022222222")
    _dm(personal, mid="d", ts=103.0, sender="2348012345678")  # self
    assert blocks == ["2348011111111", "2348022222222"]
    rows = [r for r in vault.journal(rec.id)
            if r["kind"] == "pmblocker"]
    assert len(rows) == 2


def test_group_arrivals_never_fire(tmp_path):
    hits = []
    personal, registry, _v, rec = _personal(
        tmp_path,
        message_reactor=lambda *a: hits.append(a) or True,
        pm_blocker=lambda *a: hits.append(a) or True)
    registry.set_toggles(rec.id, autoreact=True, pmblocker=True)
    _dm(personal, chat_key=GROUP)
    assert hits == []


def test_owner_stop_suppresses(tmp_path):
    hits = []
    personal, registry, _v, rec = _personal(
        tmp_path,
        message_reactor=lambda *a: hits.append(a) or True,
        pm_blocker=lambda *a: hits.append(a) or True,
        bio_setter=lambda *a: hits.append(a) or True)
    registry.set_toggles(rec.id, autoreact=True, pmblocker=True,
                         autobio=True)
    registry.set_owner_stopped("whatsapp", True)
    _dm(personal)
    assert personal.cycle_autobio(ts=1000.0)[rec.id].startswith("held")
    assert hits == []


def test_no_verb_journals_not_landed(tmp_path):
    personal, registry, vault, rec = _personal(tmp_path)
    registry.set_toggles(rec.id, autoreact=True, pmblocker=True,
                         autobio=True)
    _dm(personal, ts=100.0)
    assert personal.cycle_autobio(ts=1000.0)[rec.id] == "not landed"
    for kind in ("autoreact", "pmblocker", "autobio"):
        rows = [r for r in vault.journal(rec.id) if r["kind"] == kind]
        assert len(rows) == 1 and "did not land" in rows[0]["note"]
        assert kind not in personal.toggle_activity(rec.id)


def test_autobio_minute_change_only(tmp_path):
    bios = []
    personal, registry, vault, rec = _personal(
        tmp_path, bio_setter=lambda r, t: bios.append(t) or True)
    assert personal.cycle_autobio(ts=1000.0) == {}  # default OFF
    registry.set_toggles(rec.id, autobio=True)
    out = personal.cycle_autobio(ts=1000.0)
    assert out[rec.id].startswith("🕐 ") and "Devon" in out[rec.id]
    personal.cycle_autobio(ts=1010.0)   # same minute: no re-set
    personal.cycle_autobio(ts=1120.0)   # minute moved: re-set
    assert len(bios) == 2 and bios[0] != bios[1]
    rows = [r for r in vault.journal(rec.id) if r["kind"] == "autobio"]
    assert len(rows) == 2
    assert personal.toggle_activity(rec.id)["autobio"] == 1120.0
