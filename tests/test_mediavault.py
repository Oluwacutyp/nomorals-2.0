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
