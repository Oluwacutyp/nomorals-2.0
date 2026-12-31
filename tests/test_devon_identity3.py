"""devon-identity3: LID bridging + legacy split-owner merge.

Broken: (1) direct runtime turns bypassing the gateway never
bridged an adapter sender-alt (WhatsApp LID <-> phone JID), so
one human split into LID-person + PN-person; (2) legacy stores
holding split owner duplicates (minted before the owner flag
auto-linked) were never merged — new surfaces joined the
earliest, the duplicates kept their split settings/memory.
Fixed: runtime intake bridges sender-alt through the same
LidMappingCoordinator as the gateway (WhatsApp seat only,
attestor fixed, conflict/quarantine refuse both stores);
IdentityStore reconciles split owners at load into the
earliest record, quarantined records never fold, conflicting
trusted phones refuse by name.
"""
import json
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

from nomorals.agents.partner.runtime import PartnerRuntime
from nomorals.social.identity import IdentityStore

LID = "123456789012345@lid"
PN = "2348012345678@s.whatsapp.net"
PN2 = "2348098765432@s.whatsapp.net"


def _path():
    return str(Path(tempfile.mkdtemp()) / "identities.json")


def _write_store(path, people):
    Path(path).write_text(json.dumps({"people": people}))


def _person(pid, platform, platform_id, *, owner=False,
            created=1.0, notes="", quarantine=None):
    return {
        "person_id": pid, "display_name": "Anu",
        "identities": [{
            "platform": platform, "platform_id": platform_id,
            "display_name": "Anu", "username": "",
            "phone": "", "phone_source": ""}],
        "links": {}, "is_owner": owner, "notes": notes,
        "quarantine": quarantine or {}, "created_at": created,
    }


def _runtime(store):
    rt = PartnerRuntime.__new__(PartnerRuntime)
    rt.gateway = None
    rt._identity_store_handle = store
    rt._identity_store_lock = threading.Lock()
    return rt


def _msg(platform="whatsapp", sender_id=LID, meta=None):
    return SimpleNamespace(
        chat=SimpleNamespace(platform=platform, kind="dm"),
        sender_id=sender_id, sender="Anu",
        sender_username="", incoming=True,
        meta=dict(meta or {}))


def test_legacy_split_owners_merge_at_load():
    path = _path()
    _write_store(path, {
        "pEarly": _person("pEarly", "telegram", "111",
                          owner=True, created=1.0,
                          notes="first"),
        "pLate": _person("pLate", "whatsapp", PN,
                         owner=True, created=2.0,
                         notes="second"),
        "pGuest": _person("pGuest", "discord", "222",
                          created=3.0),
    })
    store = IdentityStore(path)
    people = store.people()
    assert len(people) == 2
    owner = store.owner()
    assert owner.person_id == "pEarly"
    assert owner.has_platform("telegram", "111")
    assert owner.has_platform("whatsapp", PN)
    assert "first" in owner.notes and "second" in owner.notes
    assert store.surface_person("whatsapp", PN) == (
        "pEarly", True, False)
    # Persisted: a fresh load sees one owner, no re-merge.
    assert len(IdentityStore(path).people()) == 2


def test_split_owner_quarantine_and_phone_conflict_refuse():
    # Quarantined owner duplicate never folds or absorbs.
    path = _path()
    _write_store(path, {
        "pEarly": _person("pEarly", "telegram", "111",
                          owner=True, created=1.0),
        "pQuar": _person(
            "pQuar", "whatsapp", PN, owner=True, created=2.0,
            quarantine={
                "reason": "legacy_merged_poison",
                "suspect_surfaces": [f"whatsapp:{PN}"],
                "status": "pending_split_review"}),
    })
    store = IdentityStore(path)
    assert len(store.people()) == 2
    assert store.reconcile_split_owners()["merged"] == 0
    # Two owner records with distinct trusted phones: refuse
    # by name, merge nothing (two humans / poisoned flag).
    path2 = _path()
    _write_store(path2, {
        "pA": _person("pA", "whatsapp", PN, owner=True,
                      created=1.0),
        "pB": _person("pB", "whatsapp", PN2, owner=True,
                      created=2.0),
    })
    store2 = IdentityStore(path2)
    assert len(store2.people()) == 2
    out = store2.reconcile_split_owners()
    assert out["ok"] is False
    assert out["error"] == "split_owner_phone_conflict"
    assert "2348" not in json.dumps(out)


def test_direct_turn_lid_alt_bridges_to_one_person():
    store = IdentityStore(_path())
    rt = _runtime(store)
    msg = _msg(meta={"sender_alt_id": PN})
    rt._stamp_identity(msg)
    pid = msg.meta["person_id"]
    assert "sender_alt_id" not in msg.meta
    assert msg.meta["lid_mapping"]["ok"] is True
    assert store.surface_person("whatsapp", LID)[0] == pid
    assert store.surface_person("whatsapp", PN)[0] == pid
    assert len(store.people()) == 1
    # Later PN-side turn stamps the same person.
    msg2 = _msg(sender_id=PN, meta={"sender_alt_id": LID})
    rt._stamp_identity(msg2)
    assert msg2.meta["person_id"] == pid
    assert len(store.people()) == 1


def test_alt_on_other_platform_never_bridges():
    store = IdentityStore(_path())
    rt = _runtime(store)
    msg = _msg(platform="telegram", sender_id="111",
               meta={"sender_alt_id": PN})
    rt._stamp_identity(msg)
    assert msg.meta["person_id"]
    assert store.surface_person("whatsapp", PN) is None
    assert len(store.people()) == 1


def test_lid_conflict_refuses_and_stamp_stays_sender():
    store = IdentityStore(_path())
    rt = _runtime(store)
    first = _msg(meta={"sender_alt_id": PN})
    rt._stamp_identity(first)
    pid = first.meta["person_id"]
    # Same LID now claimed for a different PN: conflict.
    rt._lid_pair_seen.clear()
    clash = _msg(meta={"sender_alt_id": PN2})
    rt._stamp_identity(clash)
    assert clash.meta["lid_mapping"]["ok"] is False
    assert clash.meta["person_id"] == pid
    # PN2 was not merged into the LID person.
    other = store.surface_person("whatsapp", PN2)
    assert other is None or other[0] != pid


def test_owner_lid_direct_turn_joins_owner():
    store = IdentityStore(_path())
    rt = _runtime(store)
    owner = store.register("telegram", "111", is_owner=True)
    msg = _msg(meta={"sender_alt_id": PN, "is_owner": True})
    rt._stamp_identity(msg)
    assert msg.meta["person_id"] == owner.person_id
    assert store.surface_person("whatsapp", LID)[0] == (
        owner.person_id)
    assert store.surface_person("whatsapp", PN)[0] == (
        owner.person_id)
    assert len(store.people()) == 1
    # Known owner LID + new alt surface links onto owner.
    rt._lid_pair_seen.clear()
    msg2 = _msg(meta={"sender_alt_id": "2348012345678",
                      "is_owner": True})
    rt._stamp_identity(msg2)
    assert msg2.meta["person_id"] == owner.person_id
    assert store.surface_person(
        "whatsapp", "2348012345678")[0] == owner.person_id
