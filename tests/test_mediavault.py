"""MediaVault — voice/media timeline index with consent + tombstones.

Peace-xmd proved the shape (.voices/.media timeline resend); Devon
had no equivalent: the media-vault pack only searches the expression
library, /voices is the TTS picker, /media is engine status. These
tests pin the laws: view-once/deleted never resurrect, consent gates
cross-chat resend, expiry tombstones, dedupe by content hash.
"""
from __future__ import annotations

import os

import pytest

from nomorals.social.chat import control
from nomorals.social.chat.mediavault import (
    MediaVaultStore,
    VaultRefused,
    control_mediavault,
)


@pytest.fixture()
def store(tmp_path):
    clock = [1_800_000_000.0]
    s = MediaVaultStore(db_path=str(tmp_path / "mv.db"),
                        vault_dir=str(tmp_path / "vault"),
                        now_fn=lambda: clock[0])
    s.clock = clock
    return s


def _file(tmp_path, name, data=b"voice-bytes"):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def test_record_timeline_and_search(store, tmp_path):
    e = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                     caption="price gist", transcript="the price is fine",
                     file_path=_file(tmp_path, "a.ogg"))
    assert e["id"] and e["consent"] == "pending"
    assert os.path.exists(e["vault_path"])
    store.record(kind="photo", chat_key="tg:1", sender="owner",
                 sender_is_owner=True, caption="receipt",
                 file_path=_file(tmp_path, "b.jpg", b"jpg"))
    rows = store.timeline()
    assert [r["kind"] for r in rows] == ["photo", "voice"]
    assert [r["kind"] for r in store.timeline(kind="voice")] == ["voice"]
    hits = store.search("price")
    assert len(hits) == 1 and hits[0]["id"] == e["id"]


def test_dedupe_by_content_hash(store, tmp_path):
    p = _file(tmp_path, "a.ogg")
    first = store.record(kind="voice", chat_key="tg:1", file_path=p)
    again = store.record(kind="voice", chat_key="tg:2", file_path=p)
    assert again["id"] == first["id"] and again.get("deduped")


def test_view_once_never_stored_never_resurrected(store, tmp_path):
    p = _file(tmp_path, "secret.jpg", b"secret")
    tomb = store.record(kind="photo", chat_key="tg:1", sender="Ada",
                        caption="do not keep", file_path=p,
                        source_ref="msg-9", view_once=True)
    assert tomb["state"] == "tombstone"
    assert tomb["vault_path"] == "" and tomb["caption"] == ""
    plan = store.resend_plan(tomb["id"])
    assert not plan["ok"] and "view-once" in plan["reason"]
    # Same content / same source ref can never come back.
    with pytest.raises(VaultRefused):
        store.record(kind="photo", chat_key="tg:1", file_path=p)
    with pytest.raises(VaultRefused):
        store.record(kind="photo", chat_key="tg:1",
                     file_path=_file(tmp_path, "c.jpg", b"other"),
                     source_ref="msg-9")


def test_sender_delete_is_hard_tombstone_owner_forget_is_soft(
        store, tmp_path):
    p = _file(tmp_path, "a.ogg")
    e = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                     file_path=p)
    store.forget(e["id"], by="sender")
    assert not os.path.exists(e["vault_path"])
    assert not store.resend_plan(e["id"])["ok"]
    with pytest.raises(VaultRefused):
        store.record(kind="voice", chat_key="tg:1", file_path=p)

    q = _file(tmp_path, "b.ogg", b"mine")
    mine = store.record(kind="voice", chat_key="tg:1",
                        sender_is_owner=True, file_path=q)
    store.forget(mine["id"], by="owner")
    back = store.record(kind="voice", chat_key="tg:1",
                        sender_is_owner=True, file_path=q)
    assert back["state"] == "live" and back["id"] != mine["id"]


def test_consent_gates_cross_chat_resend(store, tmp_path):
    e = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                     file_path=_file(tmp_path, "a.ogg"))
    assert store.resend_plan(e["id"], target_chat="tg:1")["ok"]
    blocked = store.resend_plan(e["id"], target_chat="tg:2")
    assert not blocked["ok"] and "consent" in blocked["reason"]
    store.set_consent(e["id"], "granted")
    assert store.resend_plan(e["id"], target_chat="tg:2")["ok"]
    store.set_consent(e["id"], "declined")
    assert not store.resend_plan(e["id"], target_chat="tg:1")["ok"]


def test_expiry_tombstones_and_sweep(store, tmp_path):
    e = store.record(kind="photo", chat_key="tg:1",
                     sender_is_owner=True, ttl_days=1,
                     file_path=_file(tmp_path, "a.jpg", b"x"))
    store.clock[0] += 2 * 86400
    assert store.timeline() == []          # lazy expiry on read
    assert store.get(e["id"])["state"] == "tombstone"
    assert not os.path.exists(e["vault_path"])
    f = store.record(kind="photo", chat_key="tg:1",
                     sender_is_owner=True, ttl_days=1,
                     file_path=_file(tmp_path, "b.jpg", b"y"))
    store.clock[0] += 2 * 86400
    assert store.sweep() == 1
    assert store.get(f["id"])["state"] == "tombstone"


def test_control_surface_and_buttons(store, tmp_path):
    p = _file(tmp_path, "a.ogg")
    out = control_mediavault(f"add {p} morning gist",
                             chat_key="tg:1", store=store)
    assert "vaulted" in out.lower()
    out = control_mediavault("timeline", chat_key="tg:1", store=store)
    assert "voice" in out and "`/mediavault resend " in out
    out = control_mediavault("search morning", store=store)
    assert "morning" in out
    out = control_mediavault("stats", store=store)
    assert "1" in out
    out = control_mediavault("resend nope", store=store)
    assert "no vault entry" in out.lower()


def test_control_resend_delivers_via_seam(store, tmp_path):
    e = store.record(kind="voice", chat_key="tg:1",
                     sender_is_owner=True,
                     file_path=_file(tmp_path, "a.ogg"))
    sent = []
    out = control_mediavault(
        f"resend {e['id']}", chat_key="tg:1", store=store,
        deliver=lambda path, caption, kind: sent.append(
            (path, caption, kind)) or True)
    assert sent and sent[0][2] == "audio"
    assert "sent" in out.lower()
    # No deliver seam: honest card, never a fake "sent".
    out = control_mediavault(f"resend {e['id']}", chat_key="tg:1",
                             store=store)
    assert "ready to resend" in out.lower()


def test_registered_personal_and_listed():
    assert "mediavault" in control.CONTROL_COMMANDS
    assert control.command_scope("mediavault") == "personal"
    assert not control.caller_may_run("mediavault", is_owner=False)
    assert "mediavault" in control.COMMAND_DETAILS
    assert "mediavault" in control.LIST_ONELINERS
    grouped = [c for _g, cmds in control._HELP_GROUPS for c in cmds]
    listed = [c for _g, cmds in control.LIST_GROUPS for c in cmds]
    assert grouped.count("mediavault") == 1
    assert listed.count("mediavault") == 1
    parsed = control.parse_control("/mediavault timeline")
    assert parsed is not None and parsed.kind == "mediavault"


# ── inbound auto-ingest (bridge arrival wiring) ──────────────────

def _msg(tmp_path, media, text="", meta=None, incoming=True,
         sender="Ada", message_id="m1"):
    from nomorals.social.chat.base import ChatMessage, ChatRef
    return ChatMessage(
        chat=ChatRef(platform="whatsapp", chat_id="123@g.us",
                     kind="group"),
        incoming=incoming, text=text, sender=sender,
        sender_id="234800", media=media, message_id=message_id,
        meta=dict(meta or {}))


def test_ingest_message_vaults_inbound_media(store, tmp_path):
    from nomorals.social.chat.base import MediaRef
    from nomorals.social.chat.mediavault import ingest_message
    p = _file(tmp_path, "vn.ogg", b"voice-bytes")
    msg = _msg(tmp_path, [MediaRef(path=p, kind="voice",
                                   is_voice=True)])
    out = ingest_message(msg, store=store)
    assert len(out) == 1 and out[0]["status"] == "vaulted"
    entry = store.get(out[0]["id"])
    assert entry["kind"] == "voice" and entry["sender"] == "Ada"
    assert entry["chat_key"] == "whatsapp:123@g.us"
    assert entry["consent"] == "pending"
    assert msg.meta["mediavault_ids"] == [entry["id"]]
    # Redelivery of the same message never duplicates the entry.
    again = ingest_message(msg, store=store)
    assert again[0]["status"] == "deduped"
    assert len(store.timeline()) == 1


def test_ingest_kinds_caption_and_owner(store, tmp_path):
    from nomorals.social.chat.base import MediaRef
    from nomorals.social.chat.mediavault import ingest_message
    img = _file(tmp_path, "a.jpg", b"jpg")
    doc = _file(tmp_path, "b.pdf", b"pdf")
    msg = _msg(tmp_path,
               [MediaRef(path=img, kind="image"),
                MediaRef(path=doc, kind="document", name="rent.pdf")],
               text="the receipt")
    out = ingest_message(msg, store=store, sender_is_owner=True)
    kinds = [store.get(o["id"])["kind"] for o in out]
    assert kinds == ["photo", "document"]
    assert store.get(out[0]["id"])["caption"] == "the receipt"
    assert store.get(out[0]["id"])["consent"] == "owner"
    assert "rent.pdf" in store.get(out[1]["id"])["caption"]


def test_ingest_view_once_tombstone_only(store, tmp_path):
    from nomorals.social.chat.base import MediaRef
    from nomorals.social.chat.mediavault import ingest_message
    p = _file(tmp_path, "secret.jpg", b"secret")
    msg = _msg(tmp_path,
               [MediaRef(path=p, kind="image", view_once=True)],
               text="do not keep")
    out = ingest_message(msg, store=store)
    assert out[0]["status"] == "tombstoned"
    entry = store.get(out[0]["id"])
    assert entry["state"] == "tombstone" and entry["caption"] == ""
    assert entry["vault_path"] == ""
    assert store.timeline() == []
    # Replay plants no second tombstone.
    ingest_message(msg, store=store)
    assert store.stats()["tombstones"] == 1


def test_ingest_skips_outbound_bots_and_optout(store, tmp_path,
                                               monkeypatch):
    from nomorals.social.chat.base import MediaRef
    from nomorals.social.chat.mediavault import ingest_message
    p = _file(tmp_path, "a.jpg", b"jpg")
    media = [MediaRef(path=p, kind="image")]
    assert ingest_message(_msg(tmp_path, media, incoming=False),
                          store=store) == []
    assert ingest_message(
        _msg(tmp_path, media, meta={"sender_is_bot": True}),
        store=store) == []
    assert ingest_message(
        _msg(tmp_path, media, meta={"mediavault_ingest": False}),
        store=store) == []
    monkeypatch.setenv("NM_MEDIAVAULT_INGEST", "off")
    assert ingest_message(_msg(tmp_path, media), store=store) == []
    assert store.timeline() == []


def test_ingest_oversize_and_missing_never_raise(store, tmp_path,
                                                 monkeypatch):
    from nomorals.social.chat.base import MediaRef
    from nomorals.social.chat.mediavault import ingest_message
    big = _file(tmp_path, "big.mp4", b"x" * 2048)
    monkeypatch.setenv("NM_MEDIAVAULT_MAX_MB", "0.001")
    out = ingest_message(
        _msg(tmp_path, [MediaRef(path=big, kind="video")]),
        store=store)
    assert out[0]["status"] == "skipped"
    assert "too large" in out[0]["reason"]
    out = ingest_message(
        _msg(tmp_path,
             [MediaRef(path=str(tmp_path / "gone.jpg"),
                       kind="image")], message_id="m2"),
        store=store)
    assert out[0]["status"] == "skipped"
    assert store.timeline() == []


def test_sender_deleted_event_tombstones_and_bans(store, tmp_path):
    from nomorals.social.chat.base import MediaRef
    from nomorals.social.chat.mediavault import ingest_message
    p = _file(tmp_path, "a.ogg", b"voice")
    msg = _msg(tmp_path, [MediaRef(path=p, kind="voice")])
    entry_id = ingest_message(msg, store=store)[0]["id"]
    gone = _msg(tmp_path, [], meta={"sender_deleted": True,
                                    "deleted_message_id": "m1"},
                message_id="del1")
    out = ingest_message(gone, store=store)
    assert out and out[0]["status"] == "tombstoned"
    assert store.get(entry_id)["state"] == "tombstone"
    assert not os.path.exists(store.get(entry_id)["vault_path"]
                              or "x")
    # The same bytes arriving again are refused, never resurrected.
    out = ingest_message(
        _msg(tmp_path, [MediaRef(path=p, kind="voice")],
             message_id="m9"), store=store)
    assert out[0]["status"] == "refused"
    # Delete-before-arrival also bans the later arrival.
    ingest_message(_msg(tmp_path, [],
                        meta={"sender_deleted": True,
                              "deleted_message_id": "m77"},
                        message_id="del2"), store=store)
    late = _file(tmp_path, "late.jpg", b"late")
    out = ingest_message(
        _msg(tmp_path, [MediaRef(path=late, kind="image")],
             message_id="m77"), store=store)
    assert out[0]["status"] == "refused"


def test_ingest_transcript_meta_and_note(store, tmp_path):
    from nomorals.social.chat.base import MediaRef
    from nomorals.social.chat.mediavault import ingest_message, note_transcript_for_message
    p = _file(tmp_path, "a.ogg", b"voice")
    msg = _msg(tmp_path, [MediaRef(path=p, kind="voice")],
               meta={"transcript": "the price is fine"})
    entry_id = ingest_message(msg, store=store)[0]["id"]
    assert store.search("price")[0]["id"] == entry_id
    # STT finishing after ingest attaches to the same entry.
    assert note_transcript_for_message(
        msg, "updated words", store=store) == 1
    assert store.get(entry_id)["transcript"] == "updated words"


def test_runtime_intake_helper_wires_ingest(store, tmp_path):
    # The composed seam: PartnerRuntime._ingest_mediavault is what
    # on_message calls at intake; drive it with a fake self so the
    # wiring (store from context, owner proof) is proven without
    # booting the whole runtime.
    from types import SimpleNamespace

    from nomorals.agents.partner.runtime import PartnerRuntime
    from nomorals.social.chat.base import MediaRef
    fake = SimpleNamespace(
        context=SimpleNamespace(mediavault_store=store),
        _is_owner_sender=lambda message: False)
    p = _file(tmp_path, "a.ogg", b"voice")
    msg = _msg(tmp_path, [MediaRef(path=p, kind="voice")])
    PartnerRuntime._ingest_mediavault(fake, msg)
    assert len(store.timeline()) == 1
    PartnerRuntime._mediavault_note_transcript(
        fake, msg, "heard words")
    assert store.timeline()[0]["transcript"] == "heard words"
    # on_message really calls it at intake (source pin).
    import inspect
    src = inspect.getsource(PartnerRuntime.on_message)
    assert "_ingest_mediavault(message)" in src
    assert src.index("_record_inbound(message)") < src.index(
        "_ingest_mediavault(message)")


# ── adapter sender_deleted stamp (revoke/delete feeds) ───────────

def test_whatsapp_adapter_revoke_stamps_sender_deleted():
    from nomorals.social.chat.whatsapp import WhatsAppAdapter
    adapter = WhatsAppAdapter(outbox_enabled=False)
    got = []
    adapter._dispatch(
        {"type": "revoke", "id": "m7",
         "chat": {"id": "123@g.us", "kind": "group"},
         "from": {"id": "234800@s.whatsapp.net"},
         "ts": 1700000000000},
        handler=got.append)
    assert len(got) == 1
    meta = got[0].meta
    assert meta["service"] == "delete"
    assert meta["deleted_ids"] == ["m7"]
    assert meta["sender_deleted"] is True
    assert meta["deleted_for_everyone"] is True
    assert meta["deleted_message_id"] == "m7"


def test_service_delete_event_tombstones_via_ingest(store, tmp_path):
    # The exact shape every adapter emits (service=delete +
    # deleted_ids): the vault must tombstone, not skip it as a
    # service message.
    from nomorals.social.chat.base import MediaRef
    from nomorals.social.chat.mediavault import ingest_message
    p = _file(tmp_path, "a.ogg", b"voice")
    entry_id = ingest_message(
        _msg(tmp_path, [MediaRef(path=p, kind="voice")]),
        store=store)[0]["id"]
    gone = _msg(tmp_path, [], message_id="",
                meta={"service": "delete", "deleted_ids": ["m1"],
                      "sender_deleted": True,
                      "deleted_for_everyone": True,
                      "deleted_message_id": "m1"})
    out = ingest_message(gone, store=store)
    assert out and out[0]["status"] == "tombstoned"
    assert store.get(entry_id)["state"] == "tombstone"
    assert store.timeline() == []


def test_multi_deleted_ids_tombstone_all_and_ban_late(store, tmp_path):
    # Telegram MessageDeleted carries a list of ids in one event.
    from nomorals.social.chat.base import MediaRef
    from nomorals.social.chat.mediavault import ingest_message
    ids = []
    for mid, name in (("m1", "a.ogg"), ("m2", "b.ogg")):
        p = _file(tmp_path, name, name.encode())
        ids.append(ingest_message(
            _msg(tmp_path, [MediaRef(path=p, kind="voice")],
                 message_id=mid), store=store)[0]["id"])
    gone = _msg(tmp_path, [], message_id="",
                meta={"service": "delete",
                      "deleted_ids": ["m1", "m2", "m404"],
                      "sender_deleted": True,
                      "deleted_message_ids": ["m1", "m2", "m404"]})
    out = ingest_message(gone, store=store)
    assert [o["status"] for o in out] == ["tombstoned"] * 3
    assert all(store.get(i)["state"] == "tombstone" for i in ids)
    # m404's ban was planted before arrival: late media refused.
    late = _file(tmp_path, "late.jpg", b"late")
    out = ingest_message(
        _msg(tmp_path, [MediaRef(path=late, kind="image")],
             message_id="m404"), store=store)
    assert out[0]["status"] == "refused"


def test_runtime_intake_tombstones_adapter_delete(store, tmp_path):
    from types import SimpleNamespace

    from nomorals.agents.partner.runtime import PartnerRuntime
    from nomorals.social.chat.base import MediaRef
    fake = SimpleNamespace(
        context=SimpleNamespace(mediavault_store=store),
        _is_owner_sender=lambda message: False)
    p = _file(tmp_path, "a.ogg", b"voice")
    PartnerRuntime._ingest_mediavault(
        fake, _msg(tmp_path, [MediaRef(path=p, kind="voice")]))
    assert len(store.timeline()) == 1
    PartnerRuntime._ingest_mediavault(fake, _msg(
        tmp_path, [], message_id="",
        meta={"service": "delete", "deleted_ids": ["m1"],
              "sender_deleted": True,
              "deleted_message_id": "m1"}))
    assert store.timeline() == []


# ── timeline filters: who sent what, where ───────────────────────

def test_timeline_filters_by_sender_and_chat(store, tmp_path):
    store.record(kind="voice", chat_key="whatsapp:123@g.us",
                 sender="Ada", caption="one",
                 file_path=_file(tmp_path, "a.ogg", b"a"))
    store.record(kind="photo", chat_key="telegram:-99",
                 sender="Bo", caption="two",
                 file_path=_file(tmp_path, "b.jpg", b"b"))
    store.record(kind="voice", chat_key="telegram:-99",
                 sender="Ada", caption="three",
                 file_path=_file(tmp_path, "c.ogg", b"c"))
    assert [r["caption"] for r in store.timeline(sender="ada")] == \
        ["three", "one"]
    assert [r["caption"] for r in
            store.timeline(chat_key="telegram:-99")] == \
        ["three", "two"]
    assert [r["caption"] for r in store.timeline(
        chat_key="telegram:-99", sender="Ada", kind="voice")] == \
        ["three"]
    out = control_mediavault("from Ada", store=store)
    assert "three" in out and "one" in out and "two" not in out
    out = control_mediavault("chat telegram:-99", store=store)
    assert "three" in out and "two" in out and "one" not in out
    out = control_mediavault("from Nobody", store=store)
    assert "Nobody" in out and "empty" in out.lower()


def test_pin_highlights_and_thread_context(store, tmp_path):
    a = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                     caption="before", file_path=_file(tmp_path, "a.ogg", b"a"))
    store.clock[0] += 60
    b = store.record(kind="photo", chat_key="tg:1", sender="Ada",
                     caption="the one", file_path=_file(tmp_path, "b.jpg", b"b"))
    store.clock[0] += 60
    c = store.record(kind="voice", chat_key="tg:2", sender="Bo",
                     caption="elsewhere", file_path=_file(tmp_path, "c.ogg", b"c"))
    store.clock[0] += 60
    d = store.record(kind="video", chat_key="tg:1", sender="owner",
                     sender_is_owner=True, caption="after",
                     file_path=_file(tmp_path, "d.mp4", b"d"))
    pinned = store.set_pinned(b["id"], True)
    assert pinned["pinned"] == 1
    assert [r["id"] for r in store.highlights()] == [b["id"]]
    out = control_mediavault("highlights", store=store)
    assert "the one" in out and "📌" in out
    assert "pinned" in control_mediavault(f"pin {a['id']}", store=store)
    assert {r["id"] for r in store.highlights()} == {a["id"], b["id"]}
    assert "unpinned" in control_mediavault(f"unpin {a['id']}", store=store)
    thread = store.thread(b["id"])
    assert [r["id"] for r in thread] == [a["id"], b["id"], d["id"]]
    out = control_mediavault(f"thread {b['id']}", store=store)
    assert "before" in out and "after" in out and "elsewhere" not in out
    assert c["id"] not in out
    store.forget(b["id"], by="sender")
    with pytest.raises(VaultRefused):
        store.set_pinned(b["id"], True)
    assert store.highlights() == []
    assert "tombstone" in control_mediavault(f"thread {b['id']}", store=store)


def test_highlights_reel_groups_by_sender(store, tmp_path):
    for i, sender in enumerate(("Ada", "Ada", "Bo")):
        e = store.record(kind="voice", chat_key="tg:1", sender=sender,
                         caption=f"clip{i}",
                         file_path=_file(tmp_path, f"{i}.ogg", bytes([i])))
        store.set_pinned(e["id"], True)
    out = control_mediavault("reel", store=store)
    assert "Ada" in out and "Bo" in out and "clip0" in out
    assert "/mediavault resend" in out


def test_pinned_highlight_never_expires_unpin_grace(store, tmp_path):
    e = store.record(kind="photo", chat_key="tg:1",
                     sender_is_owner=True, ttl_days=1,
                     caption="keep me",
                     file_path=_file(tmp_path, "keep.jpg", b"keep"))
    store.set_pinned(e["id"], True)
    store.clock[0] += 30 * 86400          # long past TTL
    assert store.sweep() == 0              # pin exempts expiry
    assert store.get(e["id"])["state"] == "live"
    assert os.path.exists(e["vault_path"])
    assert [r["id"] for r in store.highlights()] == [e["id"]]
    # Unpinning a past-due entry must not kill it on the spot:
    # a grace window lets the owner re-pin or resend first.
    unpinned = store.set_pinned(e["id"], False)
    assert unpinned["state"] == "live"
    assert unpinned["expires_at"] > store.clock[0]
    store.clock[0] += 8 * 86400           # grace over
    assert store.sweep() == 1
    assert store.get(e["id"])["state"] == "tombstone"


def test_expiring_discovery_and_stats(store, tmp_path):
    soon = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                        ttl_days=3, caption="soon gone",
                        file_path=_file(tmp_path, "soon.ogg", b"s"))
    far = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                       ttl_days=90, caption="far future",
                       file_path=_file(tmp_path, "far.ogg", b"f"))
    kept = store.record(kind="photo", chat_key="tg:1", sender="Bo",
                        ttl_days=2, caption="pinned safe",
                        file_path=_file(tmp_path, "safe.jpg", b"k"))
    store.set_pinned(kept["id"], True)
    rows = store.expiring(days=7)
    assert [r["id"] for r in rows] == [soon["id"]]
    assert far["id"] not in [r["id"] for r in rows]
    out = control_mediavault("expiring", store=store)
    assert "soon gone" in out and "pinned safe" not in out
    assert f"/mediavault pin {soon['id']}" in out
    st = store.stats()
    assert st["pinned"] == 1 and st["expiring_7d"] == 1
    assert "expiring" in control_mediavault("stats", store=store)
    assert "kept" in control_mediavault(f"pin {soon['id']}",
                                         store=store)
    assert store.expiring(days=7) == []


def _quota_store(tmp_path, quota_bytes):
    clock = [1_800_000_000.0]
    s = MediaVaultStore(db_path=str(tmp_path / "q.db"),
                        vault_dir=str(tmp_path / "qvault"),
                        now_fn=lambda: clock[0],
                        quota_bytes=quota_bytes)
    s.clock = clock
    return s


def test_quota_evicts_oldest_unpinned_soft(tmp_path):
    s = _quota_store(tmp_path, 100)
    a = s.record(kind="photo", chat_key="tg:1", sender="Ada",
                 caption="oldest",
                 file_path=_file(tmp_path, "a.jpg", b"a" * 60))
    s.clock[0] += 10
    b = s.record(kind="photo", chat_key="tg:1", sender="Ada",
                 caption="newer",
                 file_path=_file(tmp_path, "b.jpg", b"b" * 60))
    assert b.get("quota_evicted") == 1
    gone = s.get(a["id"])
    assert gone["state"] == "tombstone"
    assert gone["tombstone_reason"] == "quota-evicted"
    assert not os.path.exists(a["vault_path"])
    assert s.get(b["id"])["state"] == "live"
    # Soft eviction is not a ban: same bytes vault again
    # (evicting b in turn), unlike view-once/sender-deleted.
    again = s.record(kind="photo", chat_key="tg:1", sender="Ada",
                     file_path=_file(tmp_path, "a2.jpg", b"a" * 60))
    assert again["state"] == "live" and again["id"] != a["id"]


def test_quota_pinned_never_evicted_and_refusals_honest(tmp_path):
    s = _quota_store(tmp_path, 100)
    kept = s.record(kind="photo", chat_key="tg:1",
                    sender_is_owner=True, caption="highlight",
                    file_path=_file(tmp_path, "k.jpg", b"k" * 60))
    s.set_pinned(kept["id"], True)
    with pytest.raises(VaultRefused, match="pinned"):
        s.record(kind="photo", chat_key="tg:1", sender="Ada",
                 file_path=_file(tmp_path, "x.jpg", b"x" * 60))
    assert s.get(kept["id"])["state"] == "live"
    assert os.path.exists(kept["vault_path"])
    # An item bigger than the whole quota refuses without
    # evicting anything to chase a fit that can never happen.
    with pytest.raises(VaultRefused, match="quota"):
        s.record(kind="video", chat_key="tg:1", sender="Ada",
                 file_path=_file(tmp_path, "big.mp4", b"z" * 150))
    assert s.get(kept["id"])["state"] == "live"
    # Dedupe is free: same bytes under a full quota charge
    # nothing and evict nothing.
    dupe = s.record(kind="photo", chat_key="tg:2",
                    file_path=_file(tmp_path, "k2.jpg", b"k" * 60))
    assert dupe["id"] == kept["id"] and dupe.get("deduped")


def test_quota_consent_tiers_and_expired_swept_first(tmp_path):
    s = _quota_store(tmp_path, 180)
    owner = s.record(kind="photo", chat_key="tg:1",
                     sender_is_owner=True, caption="mine",
                     file_path=_file(tmp_path, "o.jpg", b"o" * 60))
    s.clock[0] += 10
    pending = s.record(kind="photo", chat_key="tg:1", sender="Ada",
                       caption="pending",
                       file_path=_file(tmp_path, "p.jpg", b"p" * 60))
    s.clock[0] += 10
    declined = s.record(kind="photo", chat_key="tg:1", sender="Bo",
                        caption="declined",
                        file_path=_file(tmp_path, "d.jpg", b"d" * 60))
    s.set_consent(declined["id"], "declined")
    s.clock[0] += 10
    s.record(kind="photo", chat_key="tg:1", sender="Cy",
             caption="incoming",
             file_path=_file(tmp_path, "i.jpg", b"i" * 60))
    # Newest but declined goes first; owner + pending stay.
    assert s.get(declined["id"])["tombstone_reason"] == \
        "quota-evicted"
    assert s.get(owner["id"])["state"] == "live"
    assert s.get(pending["id"])["state"] == "live"
    # Expired entries are swept before any live eviction.
    s2 = _quota_store(tmp_path / "two", 120)
    dying = s2.record(kind="voice", chat_key="tg:1", sender="Ada",
                      ttl_days=1, caption="dying",
                      file_path=_file(tmp_path, "v.ogg", b"v" * 60))
    alive = s2.record(kind="voice", chat_key="tg:1", sender="Ada",
                      caption="alive",
                      file_path=_file(tmp_path, "w.ogg", b"w" * 60))
    s2.clock[0] += 2 * 86400
    s2.record(kind="voice", chat_key="tg:1", sender="Ada",
              caption="fresh",
              file_path=_file(tmp_path, "f.ogg", b"f" * 60))
    assert s2.get(dying["id"])["tombstone_reason"] == "expired"
    assert s2.get(alive["id"])["state"] == "live"


def test_quota_report_stats_env_and_surface(store, tmp_path,
                                            monkeypatch):
    # Default: unlimited, honestly named with its knob.
    st = store.stats()
    assert st["quota_bytes"] == 0 and st["quota_headroom"] is None
    out = control_mediavault("quota", store=store)
    assert "unlimited" in out and "NM_MEDIAVAULT_QUOTA_MB" in out
    # Env knob arms enforcement + reporting.
    monkeypatch.setenv("NM_MEDIAVAULT_QUOTA_MB", "0.001")
    e = store.record(kind="photo", chat_key="tg:1", sender="Ada",
                     caption="biggest thing",
                     file_path=_file(tmp_path, "m.jpg", b"m" * 500))
    st = store.stats()
    assert st["quota_bytes"] == int(0.001 * 1024 * 1024)
    assert st["quota_headroom"] == st["quota_bytes"] - 500
    assert st["evictable_bytes"] == 500
    out = control_mediavault("quota", store=store)
    assert "biggest thing" in out
    assert f"/mediavault pin {e['id']}" in out
    assert "quota" in control_mediavault("stats", store=store)


def test_quota_refusal_evicts_nothing(tmp_path):
    # Pinned 60 + pending 30, quota 100, incoming 60: even
    # evicting the pending entry cannot make it fit, so the
    # refusal must happen BEFORE any eviction — a refused
    # arrival never destroys vaulted media on its way out.
    s = _quota_store(tmp_path, 100)
    kept = s.record(kind="photo", chat_key="tg:1",
                    sender_is_owner=True,
                    file_path=_file(tmp_path, "k.jpg", b"k" * 60))
    s.set_pinned(kept["id"], True)
    pending = s.record(kind="photo", chat_key="tg:1", sender="Ada",
                       file_path=_file(tmp_path, "p.jpg", b"p" * 30))
    with pytest.raises(VaultRefused, match="pinned"):
        s.record(kind="photo", chat_key="tg:1", sender="Bo",
                 file_path=_file(tmp_path, "x.jpg", b"x" * 60))
    assert s.get(pending["id"])["state"] == "live"
    assert os.path.exists(pending["vault_path"])
    assert s.get(kept["id"])["state"] == "live"


def test_bulk_consent_by_sender_standing_rule(store, tmp_path):
    a1 = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                      file_path=_file(tmp_path, "a1.ogg", b"a1"))
    a2 = store.record(kind="photo", chat_key="tg:2", sender="ada",
                      file_path=_file(tmp_path, "a2.jpg", b"a2"))
    bo = store.record(kind="photo", chat_key="tg:1", sender="Bo",
                      file_path=_file(tmp_path, "b.jpg", b"bo"))
    own = store.record(kind="photo", chat_key="tg:1", sender="Ada",
                       sender_is_owner=True,
                       file_path=_file(tmp_path, "o.jpg", b"own"))
    gone = store.record(kind="photo", chat_key="tg:1", sender="Ada",
                        file_path=_file(tmp_path, "g.jpg", b"gone"))
    store.forget(gone["id"])
    out = control_mediavault("grant-all Ada", store=store)
    assert "2" in out and "Ada" in out
    assert store.get(a1["id"])["consent"] == "granted"
    assert store.get(a2["id"])["consent"] == "granted"
    assert store.get(bo["id"])["consent"] == "pending"
    assert store.get(own["id"])["consent"] == "owner"
    assert store.get(gone["id"])["state"] == "tombstone"
    # Standing rule: future Ada arrivals inherit, Bo still pending.
    a3 = store.record(kind="video", chat_key="tg:3", sender="ADA",
                      file_path=_file(tmp_path, "a3.mp4", b"a3"))
    assert a3["consent"] == "granted"
    # Decline-all flips live + future; resend blocked everywhere.
    out = control_mediavault("decline-all ada", store=store)
    assert "3" in out
    assert not store.resend_plan(a1["id"])["ok"]
    a4 = store.record(kind="gif", chat_key="tg:1", sender="Ada",
                      file_path=_file(tmp_path, "a4.gif", b"a4"))
    assert a4["consent"] == "declined"
    # Clearing the rule stops inheritance, entries unchanged.
    out = control_mediavault("consent-clear Ada", store=store)
    assert "cleared" in out
    a5 = store.record(kind="gif", chat_key="tg:1", sender="Ada",
                      file_path=_file(tmp_path, "a5.gif", b"a5"))
    assert a5["consent"] == "pending"
    assert store.get(a4["id"])["consent"] == "declined"
    # Consent list groups pending by sender with bulk doors.
    out = control_mediavault("consent", store=store)
    assert "/mediavault grant-all Bo" in out
    assert "/mediavault decline-all Ada" in out


def test_per_kind_ttl_env(store, tmp_path, monkeypatch):
    monkeypatch.setenv("NM_MEDIAVAULT_TTL_DAYS", "30")
    monkeypatch.setenv("NM_MEDIAVAULT_TTL_VOICE_DAYS", "7")
    monkeypatch.setenv("NM_MEDIAVAULT_TTL_PHOTO_DAYS", "0")
    monkeypatch.setenv("NM_MEDIAVAULT_TTL_VIDEO_DAYS", "junk")
    now = store.clock[0]
    v = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                     file_path=_file(tmp_path, "v.ogg", b"v"))
    assert v["expires_at"] == now + 7 * 86400
    p = store.record(kind="photo", chat_key="tg:1", sender="Ada",
                     file_path=_file(tmp_path, "p.jpg", b"p"))
    assert p["expires_at"] == 0.0  # per-kind 0 = keep forever
    d = store.record(kind="document", chat_key="tg:1", sender="Ada",
                     file_path=_file(tmp_path, "d.pdf", b"d"))
    assert d["expires_at"] == now + 30 * 86400  # global fallback
    vid = store.record(kind="video", chat_key="tg:1", sender="Ada",
                       file_path=_file(tmp_path, "x.mp4", b"x"))
    assert vid["expires_at"] == now + 30 * 86400  # junk -> global
    # Explicit ttl wins; explicit 0 means never, env notwithstanding.
    e = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                     ttl_days=2,
                     file_path=_file(tmp_path, "e.ogg", b"e"))
    assert e["expires_at"] == now + 2 * 86400
    n = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                     ttl_days=0,
                     file_path=_file(tmp_path, "n.ogg", b"n"))
    assert n["expires_at"] == 0.0
    # Surface names armed TTLs; stats carries them.
    out = control_mediavault("ttl", store=store)
    assert "voice" in out and "7" in out and "photo" in out
    assert "NM_MEDIAVAULT_TTL_VOICE_DAYS" in out
    assert store.stats()["ttl_days"]["voice"] == 7
    # Expiry still tombstones on schedule; pinned still kept.
    store.clock[0] += 8 * 86400
    assert store.get(v["id"])["state"] == "tombstone"
    assert store.get(p["id"])["state"] == "live"


def test_ttl_unset_is_no_expiry_and_not_retroactive(store, tmp_path,
                                                     monkeypatch):
    for k in ("NM_MEDIAVAULT_TTL_DAYS", "NM_MEDIAVAULT_TTL_VOICE_DAYS"):
        monkeypatch.delenv(k, raising=False)
    old = store.record(kind="voice", chat_key="tg:1", sender="Ada",
                       file_path=_file(tmp_path, "o.ogg", b"o"))
    assert old["expires_at"] == 0.0
    monkeypatch.setenv("NM_MEDIAVAULT_TTL_VOICE_DAYS", "1")
    store.clock[0] += 2 * 86400
    # Arming TTL never retroactively kills what already vaulted.
    assert store.get(old["id"])["state"] == "live"
    out = control_mediavault("ttl", store=store)
    assert "voice" in out
