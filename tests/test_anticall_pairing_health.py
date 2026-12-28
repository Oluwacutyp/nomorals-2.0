"""Anticall video upgrade + pairing health (peer-parity lane).

Fake legs only: the streamer seam, the rejector seam, and the
adapter handshake evidence are all fakes shaped like the real
verbs.  The load-bearing truths pinned here:

* a chosen clip is stored per account and arms anticall;
* call routing is exactly once per (account, call_id), across
  redelivery and across a restart (journal-seeded dedupe);
* a stream is claimed ONLY when the streamer verb lands — no
  verb / a refusal names the route limit, rejects, and marks
  deliver for the owner notify, never a fake stream;
* /anticall set (reply video) / video off / anticalloff doors
  and owner-only authority for the hidden alias;
* /pair health plain words: paired verdict, bridge version,
  every toggle with its live verdict, anticall video, buttons.
"""
from __future__ import annotations

import os
import sys
import threading
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from nomorals.social.chat import control  # noqa: E402
from nomorals.social.chat.base import (  # noqa: E402
    ChatKind, ChatMessage, ChatRef)

WA_DM = ChatRef(platform="whatsapp",
                chat_id="2348011111111@s.whatsapp.net",
                kind=ChatKind.DM, title="Ada Lovelace",
                peer="2348011111111@s.whatsapp.net")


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


def _runtime(tmp_path):
    from nomorals.agents.partner.runtime_chatops import (
        RuntimeChatOpsMixin)
    from nomorals.agents.partner.runtime_provision import (
        RuntimeProvisionMixin)

    personal, registry, _vault, rec = _personal(tmp_path)
    rec.port = 19001
    registry.upsert(rec)
    wa = SimpleNamespace(
        name="whatsapp", port=19001,
        user_jid="2348012345678@s.whatsapp.net",
        connected=threading.Event(),
        bridge_program="gobridge/1.0.0",
        bridge_build={"program": "gobridge/1.0.0",
                      "commit": "abc1234",
                      "whatsmeow": "v0.0.0-test"},
        bridge_stale=[])
    wa.connected.set()
    sends = []

    def fake_send(platform, ref, text):
        sends.append((platform, ref, text))
        return SimpleNamespace(ok=True, error="")

    class _RT(RuntimeChatOpsMixin, RuntimeProvisionMixin):
        pass

    rt = object.__new__(_RT)
    rt.context = SimpleNamespace(
        db=None,
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))
    rt.gateway = SimpleNamespace(
        adapters={"whatsapp": wa}, send=fake_send)
    rt._pair_personal_svc = {"registry": registry,
                             "personal": personal}
    sup = SimpleNamespace(
        registry=registry,
        is_running=lambda _id: True,
        counts=lambda: {"registered": 1, "connected": 1,
                        "dropped": 0},
        status_all=lambda: [{
            "id": rec.id, "label": "", "platform": "whatsapp",
            "status": "linked", "process": "running",
            "last_error": ""}])
    rt._pairing_supervisor = lambda: sup
    rt._housekeeping_beat = lambda **kw: None
    return rt, wa, registry, rec, sends


def _msg(*, meta=None, media=None, reply_to=""):
    msg = ChatMessage(chat=WA_DM, incoming=True, text="",
                      sender="Ada", sender_id="111",
                      message_id="m1", reply_to=reply_to,
                      meta=meta or {})
    if media is not None:
        msg.media = media
    return msg


# ── the organ: store, route, exactly once ────────────────────


def test_set_video_stores_per_account_and_arms(tmp_path):
    personal, registry, _vault, rec = _personal(tmp_path)
    assert rec.toggle("anticall") is False
    out = personal.set_anticall_video(
        rec.id, path="/media/clip.mp4", source_id="m9")
    assert out.toggle("anticall") is True
    stored = registry.get(rec.id).anticall_video
    assert stored["path"] == "/media/clip.mp4"
    assert stored["source_id"] == "m9"
    # a second account never inherits the clip (tenant state)
    from nomorals.social.pairing import AccountRecord
    other = registry.upsert(AccountRecord(
        id="whatsapp:2348099999999", platform="whatsapp",
        identity="2348099999999", status="linked",
        created_at=2.0))
    assert other.anticall_video == {}
    cleared = personal.clear_anticall_video(rec.id)
    assert cleared.anticall_video == {}
    assert cleared.toggle("anticall") is True  # toggle untouched


def test_call_with_clip_no_streamer_falls_back_honestly(tmp_path):
    rejected = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        call_rejector=lambda r, item: rejected.append(item) or True)
    personal.set_anticall_video(rec.id, path="/media/clip.mp4")
    entry = personal.observe_call(
        "whatsapp", from_id="222", from_name="Bola",
        call_id="call1", ts=10.0)
    assert entry is not None
    assert entry["streamed"] is False  # never a fake stream
    assert entry["rejected"] is True
    assert entry["deliver"] is True  # owner notify fallback
    assert "no bridge route can answer/stream" in entry["note"]
    assert len(rejected) == 1
    # exactly once: redelivery of the same offer acts never twice
    again = personal.observe_call(
        "whatsapp", from_id="222", call_id="call1", ts=11.0)
    assert again is None
    assert len(rejected) == 1
    assert len(vault.journal(kind="call_offer")) == 1


def test_call_stream_lands_only_on_verb_ok(tmp_path):
    streamed, rejected = [], []
    personal, _registry, _vault, rec = _personal(
        tmp_path,
        call_streamer=lambda r, item: (
            streamed.append(item) or {"ok": True}),
        call_rejector=lambda r, item: rejected.append(item) or True)
    personal.set_anticall_video(rec.id, path="/media/clip.mp4")
    entry = personal.observe_call(
        "whatsapp", from_id="222", call_id="call2", ts=10.0)
    assert entry["streamed"] is True
    assert entry["rejected"] is False
    assert entry["deliver"] is False
    assert streamed[0]["clip"]["path"] == "/media/clip.mp4"
    assert rejected == []


def test_call_stream_refusal_rejects_and_notifies(tmp_path):
    personal, _registry, _vault, rec = _personal(
        tmp_path,
        call_streamer=lambda r, item: {
            "ok": False, "error": "bridge stream verb refused"},
        call_rejector=lambda r, item: True)
    personal.set_anticall_video(rec.id, path="/media/clip.mp4")
    entry = personal.observe_call(
        "whatsapp", from_id="222", call_id="call3", ts=10.0)
    assert entry["streamed"] is False
    assert entry["rejected"] is True
    assert entry["deliver"] is True
    assert "bridge stream verb refused" in entry["note"]


def test_call_dedupe_survives_restart_via_journal(tmp_path):
    rejected = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        call_rejector=lambda r, item: rejected.append(item) or True)
    registry.set_toggles(rec.id, anticall=True)
    assert personal.observe_call(
        "whatsapp", from_id="222", call_id="call4",
        ts=10.0) is not None
    # a fresh organ over the same vault (restart) + redelivery
    from nomorals.social.personal import PersonalSurfaces
    personal2 = PersonalSurfaces(
        registry, vault,
        call_rejector=lambda r, item: rejected.append(item) or True)
    assert personal2.observe_call(
        "whatsapp", from_id="222", call_id="call4",
        ts=12.0) is None
    assert len(rejected) == 1


def test_call_off_and_stop_stay_silent(tmp_path):
    rejected = []
    personal, registry, vault, rec = _personal(
        tmp_path,
        call_rejector=lambda r, item: rejected.append(item) or True)
    assert personal.observe_call(
        "whatsapp", from_id="222", call_id="c1", ts=1.0) is None
    personal.set_anticall_video(rec.id, path="/media/clip.mp4")
    registry.set_owner_stopped("whatsapp", True)
    assert personal.observe_call(
        "whatsapp", from_id="222", call_id="c2", ts=2.0) is None
    assert rejected == []
    assert vault.journal(kind="call_offer") == []


# ── the doors ────────────────────────────────────────────────


def test_anticalloff_alias_owner_only():
    cmd = control.parse_control("/anticalloff")
    assert (cmd.kind, cmd.tail) == ("anticall", "off")
    assert control.command_scope("anticalloff") == "personal"
    assert "anticalloff" not in control.CONTROL_COMMANDS
    assert "anticalloff" not in control.PUBLIC_COMMANDS
    assert not control.caller_may_run("anticall", is_owner=False)
    assert control.parse_control("/anticall set").tail == "set"
    assert control.parse_control(
        "/anticall video off").tail == "video off"


def test_anticall_set_reply_video_and_off_doors(tmp_path):
    rt, _wa, registry, rec, _sends = _runtime(tmp_path)
    msg = _msg(reply_to="m9", meta={"replied_media_local": {
        "path": "/media/chosen.mp4", "kind": "video"}})
    out = rt._control_chatops("anticall", "set", msg)
    assert "anticall ON" in out
    assert "chosen.mp4" in out
    assert "no bridge route can answer/stream" in out
    assert registry.get(rec.id).toggle("anticall") is True
    # bare status names toggle + clip + limit
    out = rt._control_chatops("anticall", "", _msg())
    assert "/anticall is ON" in out and "chosen.mp4" in out
    # video off forgets the clip, toggle untouched
    out = rt._control_chatops("anticall", "video off", _msg())
    assert "forgotten" in out
    assert registry.get(rec.id).anticall_video == {}
    assert registry.get(rec.id).toggle("anticall") is True
    # set with no video explains the door, changes nothing
    out = rt._control_chatops("anticall", "set", _msg())
    assert "reply to a video" in out
    # anticalloff's resolved form switches the toggle off
    out = rt._control_chatops("anticall", "off", _msg())
    assert "OFF" in out
    assert registry.get(rec.id).toggle("anticall") is False


def test_anticall_set_rejects_non_video(tmp_path):
    rt, _wa, registry, rec, _sends = _runtime(tmp_path)
    msg = _msg(meta={"replied_media_local": {
        "path": "/media/pic.jpg", "kind": "image"}})
    out = rt._control_chatops("anticall", "set", msg)
    assert "not a video" in out
    assert registry.get(rec.id).anticall_video == {}


# ── pairing health ───────────────────────────────────────────


def test_pairing_health_plain_verdicts(tmp_path):
    from nomorals.social.pairing import pairing_health

    _personal_obj, registry, _vault, rec = _personal(tmp_path)
    registry.set_toggles(rec.id, anticall=True, antitag=True)
    rec = registry.get(rec.id)
    health = pairing_health(
        rec, stopped=False, running=True, attached=True,
        connected=True, bridge_program="gobridge/1.0.0",
        bridge_build={"commit": "abc1234",
                      "whatsmeow": "v0.0.0-test"})
    text = "\n".join(health["lines"])
    assert health["paired"] is True
    assert "paired ✓ linked and connected" in text
    assert "bridge: gobridge/1.0.0 · commit abc1234" in text
    assert "whatsmeow v0.0.0-test" in text
    assert "anticall: ON — ✓ live" in text
    assert "status_saving: off" in text
    assert "anticall video: none chosen" in text
    # no handshake evidence reads unknown, never current
    bare = pairing_health(rec, running=False, attached=False,
                          connected=False)
    bare_text = "\n".join(bare["lines"])
    assert "version unknown" in bare_text
    assert "not live" in bare_text


def test_pair_health_surface_with_buttons(tmp_path):
    rt, _wa, registry, rec, _sends = _runtime(tmp_path)
    registry.set_toggles(rec.id, anticall=True)
    out = rt._control_pair("health")
    text = getattr(out, "text", out)
    assert "paired ✓ linked and connected" in text
    assert "bridge: gobridge/1.0.0" in text
    assert "anticall: ON" in text
    assert "anticall video:" in text
    buttons = getattr(out, "buttons", None) or []
    flat = [pair for row in buttons for pair in
            (row if isinstance(row, list) else [row])]
    commands = [str(cmd) for _label, cmd in flat]
    assert "anticall off" in commands
    assert "anticall video off" in commands


def test_adapter_stream_call_names_limit_sends_nothing():
    from nomorals.social.chat.whatsapp import WhatsAppAdapter

    adapter = object.__new__(WhatsAppAdapter)
    sent = []
    adapter._admin_cmd = lambda *a, **kw: sent.append(a) or {
        "ok": True}
    verdict = adapter.stream_call("call1", "222@s.whatsapp.net",
                                  "/media/clip.mp4")
    assert verdict["ok"] is False
    assert "no bridge route can answer/stream" in verdict["error"]
    assert sent == []  # no fake bridge command was sent
