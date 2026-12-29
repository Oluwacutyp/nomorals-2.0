"""Autodl parity gap — /autodl toggle.

Converged into the presence pack (PERSONAL_TOGGLES, personal
organ, /pair toggle buttons), not a parallel surface.  Covered:
default OFF, supported-link extraction (hosts, punctuation,
cap, dupes), exactly-once per link (redelivery is a no-op),
DM + group shapes, media captions never retrigger, owner-stop
suppression, honest journal when no downloader is wired,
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
TT = "https://vm.tiktok.com/ZMhAbCdEf/"
YT = "https://www.youtube.com/watch?v=abc123"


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


def _msg(personal, text, mid="m1", ts=100.0, chat_key=DM,
         incoming=True, media=None):
    return personal.observe_message(
        "whatsapp", chat_key=chat_key, sender_id="2348011111111",
        message_id=mid, text=text, media=media or [],
        incoming=incoming, ts=ts)


def test_registry_and_toggle_default_off(tmp_path):
    from nomorals.social.pairing import (
        PERSONAL_TOGGLES, TOGGLE_SHORT_CODES, TOGGLE_SHORT_NAMES)
    assert "autodl" in PERSONAL_TOGGLES
    assert "autodl" in CHATOPS_COMMANDS
    assert "autodl" in control.CONTROL_COMMANDS
    assert "autodl" in control.COMMAND_DETAILS
    assert "autodl" in control.LIST_ONELINERS
    assert "autodl" not in control.PUBLIC_COMMANDS  # owner-only
    assert TOGGLE_SHORT_NAMES[TOGGLE_SHORT_CODES["autodl"]] == "autodl"
    _p, _r, _v, rec = _personal(tmp_path)
    assert rec.toggle("autodl") is False


def test_link_extraction_hosts_punctuation_cap_dupes(tmp_path):
    from nomorals.social.personal import PersonalSurfaces
    links = PersonalSurfaces.autodl_links
    assert links(f"watch ({TT}).") == [TT]
    assert links(f"{YT} and {YT}") == [YT]  # dupe dropped
    assert links("see https://example.com/video.mp4") == []
    assert links("no links here") == []
    many = " ".join(
        f"https://youtu.be/v{i}" for i in range(6))
    assert len(links(many)) == 3  # per-message cap
    assert links("https://open.spotify.com/track/abc") == [
        "https://open.spotify.com/track/abc"]
    assert links("https://notyoutube.com/watch?v=x") == []


def test_default_off_dispatches_nothing(tmp_path):
    sent = []
    personal, _r, vault, rec = _personal(
        tmp_path,
        autodl_dispatcher=lambda r, ck, u: sent.append(u) or True)
    _msg(personal, f"check {TT}")
    assert sent == []
    assert [r for r in vault.journal(rec.id)
            if r["kind"] == "autodl"] == []


def test_exactly_once_per_link_and_journal(tmp_path):
    sent = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        autodl_dispatcher=lambda r, ck, u: sent.append((ck, u))
        or True)
    registry.set_toggles(rec.id, autodl=True)
    _msg(personal, f"check {TT}", mid="m2", ts=101.0)
    _msg(personal, f"check {TT}", mid="m2", ts=102.0)  # redelivery
    _msg(personal, f"again {TT}", mid="m3", ts=103.0)  # new message
    assert sent == [(DM, TT), (DM, TT)]
    rows = [r for r in vault.journal(rec.id)
            if r["kind"] == "autodl"]
    assert len(rows) == 2
    assert all("dispatched" in r["note"] for r in rows)
    assert personal.toggle_activity(rec.id)["autodl"] == 103.0


def test_group_shape_dispatches(tmp_path):
    sent = []
    personal, registry, _v, rec = _personal(
        tmp_path,
        autodl_dispatcher=lambda r, ck, u: sent.append((ck, u))
        or True)
    registry.set_toggles(rec.id, autodl=True)
    out = personal.observe_autodl(
        "whatsapp", chat_key=GROUP, message_id="g1",
        text=f"lol {YT}", ts=100.0)
    assert out == [YT]
    assert sent == [(GROUP, YT)]


def test_media_caption_never_retriggers(tmp_path):
    sent = []
    personal, registry, _v, rec = _personal(
        tmp_path,
        autodl_dispatcher=lambda r, ck, u: sent.append(u) or True)
    registry.set_toggles(rec.id, autodl=True)
    _msg(personal, f"🎬 title\n/download {TT} 720p", mid="c1",
         media=[{"path": "/tmp/x.mp4", "kind": "video"}])
    assert sent == []


def test_owner_stop_suppresses_completely(tmp_path):
    sent = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        autodl_dispatcher=lambda r, ck, u: sent.append(u) or True)
    registry.set_toggles(rec.id, autodl=True)
    registry.set_owner_stopped("whatsapp", True)
    _msg(personal, f"check {TT}", mid="s1", ts=200.0)
    assert sent == []
    assert [r for r in vault.journal(rec.id)
            if r["kind"] == "autodl"] == []


def test_no_downloader_wired_is_journaled_not_faked(tmp_path):
    personal, registry, vault, rec = _personal(tmp_path)
    registry.set_toggles(rec.id, autodl=True)
    _msg(personal, f"check {TT}", mid="n1", ts=300.0)
    rows = [r for r in vault.journal(rec.id)
            if r["kind"] == "autodl"]
    assert len(rows) == 1
    assert "did not land" in rows[0]["note"]
    assert "autodl" not in personal.toggle_activity(rec.id)


def test_unsupported_link_left_alone(tmp_path):
    sent = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        autodl_dispatcher=lambda r, ck, u: sent.append(u) or True)
    registry.set_toggles(rec.id, autodl=True)
    _msg(personal, "read https://example.com/article", mid="u1")
    assert sent == []
    assert [r for r in vault.journal(rec.id)
            if r["kind"] == "autodl"] == []
