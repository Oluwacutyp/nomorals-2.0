"""Autovv — view-once auto-forward to owner self-chat.

Converged into the presence pack (PERSONAL_TOGGLES short code
``av``, personal organ view_once capture, /pair toggle buttons),
not a parallel surface.  Covered: default OFF, capture+forward
exactly once per message (redelivery + restart no-op), sender
name only in caption (no phone/JID/group), owner-stop
suppression, honest journal when no self-chat verb wired,
registry/help presence, owner-only.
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


def _vo(personal, tmp_path, mid="m1", ts=100.0, chat_key=DM,
        sender_name="Ada Lovelace", incoming=True):
    src = tmp_path / f"vo-{mid}-{ts}.jpg"
    src.write_bytes(b"\xff\xd8fake-jpeg")
    return personal.observe_message(
        "whatsapp", chat_key=chat_key,
        sender_id="2348011111111", sender_name=sender_name,
        message_id=mid, media=[{"path": str(src), "kind": "image"}],
        view_once=True, incoming=incoming, ts=ts)


def test_registry_and_toggle_default_off(tmp_path):
    from nomorals.social.pairing import (
        PERSONAL_TOGGLES, TOGGLE_SHORT_CODES, TOGGLE_SHORT_NAMES)
    assert "autovv" in PERSONAL_TOGGLES
    assert TOGGLE_SHORT_CODES["autovv"] == "av"
    assert TOGGLE_SHORT_NAMES["av"] == "autovv"
    assert "autovv" in CHATOPS_COMMANDS
    assert "autovv" in control.CONTROL_COMMANDS
    assert "autovv" in control.COMMAND_DETAILS
    assert "autovv" in control.LIST_ONELINERS
    assert "autovv" not in control.PUBLIC_COMMANDS  # owner-only
    _p, _r, _v, rec = _personal(tmp_path)
    assert rec.toggle("autovv") is False


def test_default_off_no_capture_no_forward(tmp_path):
    sent = []
    personal, _r, vault, rec = _personal(
        tmp_path,
        view_once_forwarder=lambda *a: sent.append(a) or True)
    _vo(personal, tmp_path)
    assert sent == []
    assert [r for r in vault.journal(rec.id)
            if r["kind"] in ("autovv", "view_once")] == []


def test_forward_exactly_once_redelivery_and_restart(tmp_path):
    sent = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        view_once_forwarder=lambda r, p, k, c: sent.append(
            (p, k, c)) or True)
    registry.set_toggles(rec.id, autovv=True)
    out = _vo(personal, tmp_path, mid="m2", ts=101.0)
    assert len(out) == 1 and out[0]["kind"] == "view_once"
    _vo(personal, tmp_path, mid="m2", ts=102.0)  # redelivery
    assert len(sent) == 1
    assert sent[0][1] == "image"
    assert sent[0][2] == "👁️ view-once from Ada Lovelace"
    rows = [r for r in vault.journal(rec.id)
            if r["kind"] == "autovv"]
    assert len(rows) == 1
    assert "forwarded to your self-chat" in rows[0]["note"]
    assert personal.toggle_activity(rec.id)["autovv"] == 101.0
    # Restart: journal-seeded dedupe, same message never re-forwards
    # (fresh organ, trace set empty — autovv ledger must hold).
    from nomorals.social.personal import PersonalSurfaces
    sent2 = []
    personal2 = PersonalSurfaces(
        registry, vault,
        view_once_forwarder=lambda *a: sent2.append(a) or True)
    _vo(personal2, tmp_path, mid="m2", ts=103.0)
    assert sent2 == []


def test_caption_name_only_no_phone_jid_group(tmp_path):
    from nomorals.social.personal import PersonalSurfaces
    cap = PersonalSurfaces.autovv_caption(
        "Ada +234 801 111 1111 2348011111111@s.whatsapp.net")
    assert "234" not in cap and "@" not in cap
    assert "Ada" in cap
    assert PersonalSurfaces.autovv_caption("") == \
        "👁️ view-once from someone"
    sent = []
    personal, registry, _v, rec = _personal(
        tmp_path,
        view_once_forwarder=lambda r, p, k, c: sent.append(c) or True)
    registry.set_toggles(rec.id, autovv=True)
    _vo(personal, tmp_path, mid="g1", chat_key=GROUP,
        sender_name="Grace Hopper")
    assert sent == ["👁️ view-once from Grace Hopper"]
    assert "120363" not in sent[0]


def test_owner_stop_suppresses_forward(tmp_path):
    sent = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        view_once_forwarder=lambda *a: sent.append(a) or True)
    registry.set_toggles(rec.id, autovv=True)
    registry.set_owner_stopped("whatsapp", True)
    _vo(personal, tmp_path, mid="s1")
    assert sent == []
    assert [r for r in vault.journal(rec.id)
            if r["kind"] == "autovv"] == []


def test_no_seam_journals_honest_absence_capture_kept(tmp_path):
    personal, registry, vault, rec = _personal(tmp_path)
    registry.set_toggles(rec.id, autovv=True)
    out = _vo(personal, tmp_path, mid="n1")
    assert len(out) == 1  # vault capture still lands
    rows = [r for r in vault.journal(rec.id)
            if r["kind"] == "autovv"]
    assert len(rows) == 1
    assert "did not land" in rows[0]["note"]
    assert "autovv" not in personal.toggle_activity(rec.id)


def test_outgoing_view_once_never_forwarded(tmp_path):
    sent = []
    personal, registry, _v, rec = _personal(
        tmp_path,
        view_once_forwarder=lambda *a: sent.append(a) or True)
    registry.set_toggles(rec.id, autovv=True)
    _vo(personal, tmp_path, mid="o1", incoming=False)
    assert sent == []
