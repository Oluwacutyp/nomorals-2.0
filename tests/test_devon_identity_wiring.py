"""devon-identity2: IdentityStore -> meta person_id wiring.

Broken: only a ChatGateway constructed WITH a store stamped
meta["person_id"]; injected gateways and direct
runtime.on_message surfaces reached /settings with
platform+name only (owner record split per surface), a
caller-asserted person_id on the direct path was trusted
unstripped, sender_alt_id stayed in meta, and a second
owner surface minted a second owner person (owner-flag
auto-link was promised, never coded).
Fixed: runtime intake recomputes the stamp from the sender
surface with gateway skip shapes, one store shared
gateway<->runtime, owner flag joins the existing owner.
"""
import os
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents.partner.runtime import PartnerRuntime
from nomorals.social.identity import IdentityStore


def _store():
    return IdentityStore(
        str(Path(tempfile.mkdtemp()) / "identities.json"))


def _runtime(store=None, gateway=None):
    rt = PartnerRuntime.__new__(PartnerRuntime)
    rt.gateway = gateway
    rt._identity_store_handle = store
    rt._identity_store_lock = threading.Lock()
    return rt


def _msg(platform="telegram", sender_id="111", sender="Anu",
         meta=None, incoming=True):
    return SimpleNamespace(
        chat=SimpleNamespace(platform=platform, kind="dm"),
        sender_id=sender_id, sender=sender,
        sender_username="", incoming=incoming,
        meta=dict(meta or {}))


def test_owner_flag_joins_existing_owner():
    store = _store()
    tg = store.register("telegram", "111", display_name="Anu",
                        is_owner=True)
    wa = store.register("whatsapp", "2348012345678@s.whatsapp.net",
                        display_name="Anu", is_owner=True)
    assert wa.person_id == tg.person_id
    assert len(store.people()) == 1
    assert store.surface_person("whatsapp",
                                "2348012345678@s.whatsapp.net") == (
        tg.person_id, True, False)


def test_owner_verdict_merges_known_surface():
    store = _store()
    owner = store.register("telegram", "111", is_owner=True)
    stranger = store.register("discord", "222",
                              display_name="Anu")
    assert stranger.person_id != owner.person_id
    merged = store.register("discord", "222", is_owner=True)
    assert merged.person_id == owner.person_id
    assert len(store.people()) == 1


def test_stamp_recomputes_and_strips_forged():
    store = _store()
    rt = _runtime(store)
    msg = _msg(meta={"person_id": "pFORGED",
                     "sender_alt_id": "2348012345678@s.whatsapp.net"})
    rt._stamp_identity(msg)
    pid = msg.meta["person_id"]
    assert pid != "pFORGED"
    assert store.surface_person("telegram", "111")[0] == pid
    # Alt id never rides meta downstream (privacy parity).
    assert "sender_alt_id" not in msg.meta
    assert msg._sender_alt_pending.endswith("@s.whatsapp.net")
    # Same surface, same stamp; rename keeps the person.
    msg2 = _msg(sender="Renamed", meta={"person_id": "pFORGED"})
    rt._stamp_identity(msg2)
    assert msg2.meta["person_id"] == pid


def test_stamp_skip_shapes_never_stamp():
    store = _store()
    rt = _runtime(store)
    cases = [
        _msg(meta={"service": True, "person_id": "pX"}),
        _msg(meta={"sender_is_bot": True, "person_id": "pX"}),
        _msg(sender_id="1087968824", meta={"person_id": "pX"}),
        _msg(platform="whatsapp", sender_id="123@g.us",
             meta={"person_id": "pX"}),
        _msg(platform="webhook", sender_id="999",
             meta={"person_id": "pX"}),
        _msg(incoming=False, meta={"person_id": "pX"}),
    ]
    for msg in cases:
        rt._stamp_identity(msg)
        assert "person_id" not in msg.meta
    assert store.people() == []
    # HMAC-signed webhook is a real surface.
    signed = _msg(platform="webhook", sender_id="999",
                  meta={"webhook_auth": "hmac"})
    rt._stamp_identity(signed)
    assert signed.meta["person_id"]


def test_stamp_operator_seat_existing_owner_only():
    store = _store()
    rt = _runtime(store)
    voice = _msg(platform="voice", sender_id="",
                 meta={"is_owner": True})
    rt._stamp_identity(voice)
    assert "person_id" not in voice.meta  # never mints owner
    owner = store.register("telegram", "111", is_owner=True)
    voice2 = _msg(platform="voice", sender_id="",
                  meta={"is_owner": True})
    rt._stamp_identity(voice2)
    assert voice2.meta["person_id"] == owner.person_id
    # Non-operator platform + no sender: no stamp.
    web = _msg(platform="web", sender_id="",
               meta={"is_owner": True})
    rt._stamp_identity(web)
    assert "person_id" not in web.meta


def test_identity_store_resolution_shares_one_instance():
    from nomorals.social.chat.gateway import ChatGateway

    tmp = str(Path(tempfile.mkdtemp()) / "identities.json")
    old = os.environ.get("NM_IDENTITY_STORE_PATH")
    os.environ["NM_IDENTITY_STORE_PATH"] = tmp
    try:
        gateway = ChatGateway({"local": object()},
                              member_registry=False)
        assert gateway.identity_store is None
        rt = _runtime(None, gateway=gateway)
        store = rt._identity_store()
        assert store is not None
        # Bound back: gateway doors share the instance.
        assert gateway.identity_store is store
        assert rt._identity_store() is store
        # Explicit-unbound sentinel on the gateway wins.
        gateway2 = ChatGateway({"local": object()},
                               member_registry=False)
        gateway2.identity_store = False
        rt2 = _runtime(None, gateway=gateway2)
        assert rt2._identity_store() is None
        # Env off: no store, forged stamp still stripped.
        os.environ["NM_IDENTITY_STORE_PATH"] = "off"
        rt3 = _runtime(None, gateway=None)
        assert rt3._identity_store() is None
        msg = _msg(meta={"person_id": "pFORGED"})
        rt3._stamp_identity(msg)
        assert "person_id" not in msg.meta
    finally:
        if old is None:
            os.environ.pop("NM_IDENTITY_STORE_PATH", None)
        else:
            os.environ["NM_IDENTITY_STORE_PATH"] = old
