"""Presence parity gap 5 — /autoread + /autotyping toggles.

Converged into the presence pack (PERSONAL_TOGGLES, personal
organ, /pair toggle buttons), not a parallel surface.  Covered:
default OFF, exactly-once autoread per message (redelivery is a
no-op), autotyping per-chat throttle, owner-stop suppression,
DM-only (group view-once arrivals never fire), honest journal
when no verb is wired, registry/help presence, owner-only.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.chatops import CHATOPS_COMMANDS  # noqa: E402

DM = "whatsapp:2348011111111@s.whatsapp.net"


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


def _dm(personal, mid="m1", ts=100.0, chat_key=DM, incoming=True):
    return personal.observe_message(
        "whatsapp", chat_key=chat_key, sender_id="2348011111111",
        message_id=mid, text="hi", incoming=incoming, ts=ts)


def test_registry_and_toggles_default_off(tmp_path):
    from nomorals.social.pairing import (
        PERSONAL_TOGGLES, TOGGLE_SHORT_CODES, TOGGLE_SHORT_NAMES)
    for name in ("autoread", "autotyping"):
        assert name in PERSONAL_TOGGLES
        assert name in CHATOPS_COMMANDS
        assert name in control.CONTROL_COMMANDS
        assert name in control.COMMAND_DETAILS
        assert name in control.LIST_ONELINERS
        assert name not in control.PUBLIC_COMMANDS  # owner-only
        code = TOGGLE_SHORT_CODES[name]
        assert TOGGLE_SHORT_NAMES[code] == name  # button payload
    _p, _r, _v, rec = _personal(tmp_path)
    assert rec.toggle("autoread") is False
    assert rec.toggle("autotyping") is False


def test_autoread_exactly_once_and_journal(tmp_path):
    reads = []
    personal, registry, vault, rec = _personal(
        tmp_path, read_marker=lambda r, ck: reads.append(ck) or True)
    _dm(personal)
    assert reads == []  # default OFF
    registry.set_toggles(rec.id, autoread=True)
    _dm(personal, mid="m2", ts=101.0)
    _dm(personal, mid="m2", ts=102.0)  # redelivery: no-op
    _dm(personal, mid="m3", ts=103.0)
    assert reads == [DM, DM]
    rows = [r for r in vault.journal(rec.id)
            if r["kind"] == "autoread"]
    assert len(rows) == 2
    assert all("marked read" in r["note"] for r in rows)
    assert personal.toggle_activity(rec.id)["autoread"] == 103.0


def test_autotyping_throttle_per_chat(tmp_path):
    pulses = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        typing_sender=lambda r, ck: pulses.append(ck) or True)
    registry.set_toggles(rec.id, autotyping=True)
    _dm(personal, mid="a", ts=100.0)
    _dm(personal, mid="b", ts=105.0)   # inside 12s window
    _dm(personal, mid="c", ts=111.0)   # still inside
    _dm(personal, mid="d", ts=113.0)   # window passed
    assert pulses == [DM, DM]
    rows = [r for r in vault.journal(rec.id)
            if r["kind"] == "autotyping"]
    assert len(rows) == 1  # first pulse journaled, rest throttled


def test_owner_stop_and_group_and_own_message_suppress(tmp_path):
    reads, pulses = [], []
    personal, registry, vault, rec = _personal(
        tmp_path,
        read_marker=lambda r, ck: reads.append(ck) or True,
        typing_sender=lambda r, ck: pulses.append(ck) or True)
    registry.set_toggles(rec.id, autoread=True, autotyping=True)
    # group arrival (view-once capture shape): never fires
    _dm(personal, mid="g1", chat_key="whatsapp:123@g.us")
    # own outgoing message: never fires
    _dm(personal, mid="o1", incoming=False)
    assert reads == [] and pulses == []
    registry.set_owner_stopped("whatsapp", True)
    _dm(personal, mid="s1", ts=200.0)
    assert reads == [] and pulses == []  # fully suppressed
    assert [r for r in vault.journal(rec.id)
            if r["kind"] in ("autoread", "autotyping")] == []


def test_no_verb_wired_is_journaled_not_faked(tmp_path):
    personal, registry, vault, rec = _personal(tmp_path)
    registry.set_toggles(rec.id, autoread=True, autotyping=True)
    _dm(personal, mid="n1", ts=300.0)
    rows = {r["kind"]: r for r in vault.journal(rec.id)}
    assert "did not land" in rows["autoread"]["note"]
    assert "did not land" in rows["autotyping"]["note"]
    activity = personal.toggle_activity(rec.id)
    assert "autoread" not in activity  # no fake live evidence
    assert "autotyping" not in activity


def test_set_toggle_round_trip(tmp_path):
    personal, _registry, _vault, rec = _personal(tmp_path)
    personal.set_toggle(rec.id, "autoread", True)
    personal.set_toggle(rec.id, "autotyping", True)
    fresh = personal.registry.get(rec.id)
    assert fresh.toggle("autoread") is True
    assert fresh.toggle("autotyping") is True
