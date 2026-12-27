"""Split partition re-attest + group_key migration + lock."""
import fcntl
import json
import sqlite3

from nomorals.community.member_registry import MemberRegistry
from nomorals.social.identity import PersonIdentityStore

PHONE = "2348012345678"


def _conflated_multi():
    return {"p1": {
        "display_name": "Mama", "is_owner": True, "links": {},
        "identities": [
            {"platform": "whatsapp",
             "platform_id": f"{PHONE}@lid",
             "phone": PHONE, "phone_source": ""},
            {"platform": "whatsapp",
             "platform_id": f"{PHONE}@s.whatsapp.net",
             "phone": PHONE, "phone_source": "whatsapp_jid"},
            {"platform": "telegram", "platform_id": "555000111"},
            {"platform": "discord", "platform_id": "42"},
        ]}}


def _store(tmp_path, people):
    path = tmp_path / "ids.json"
    path.write_text(json.dumps({"people": people}))
    return PersonIdentityStore(str(path)), path


def test_split_partition_required_for_multi_residual(tmp_path):
    store, _ = _store(tmp_path, _conflated_multi())
    review = store.split_review()
    assert review[0]["partition_required"] is True
    assert len(review[0]["residual"]) == 3
    assert PHONE not in json.dumps(review)
    out = store.resolve_quarantine(
        "p1", action="split", attestor="operator")
    assert out == {"ok": False, "error": "partition_required",
                   "residual_surfaces": 3}
    # Still quarantined, nothing moved.
    assert len(store.split_review()) == 1


def test_split_partition_validates_and_reattests(tmp_path):
    store, path = _store(tmp_path, _conflated_multi())
    base = {
        f"whatsapp:{PHONE}@lid": "stranger",
        f"whatsapp:{PHONE}@s.whatsapp.net": "residual",
        "telegram:555000111": "residual",
        "discord:42": "other",
    }
    grouped = dict(base, **{"discord:42": "stranger"})
    out = store.resolve_quarantine(
        "p1", action="split", attestor="operator",
        partition=grouped)
    assert out["error"] == "suspect_grouped"
    missing = dict(base)
    del missing["discord:42"]
    out = store.resolve_quarantine(
        "p1", action="split", attestor="operator",
        partition=missing)
    assert out["error"] == "partition_mismatch"
    out = store.resolve_quarantine(
        "p1", action="split", attestor="owner-confirmed",
        partition=base)
    assert out["ok"] and len(out["split_person_ids"]) == 2
    assert store.find(
        "telegram", "555000111").person_id == "p1"
    assert store.find("discord", "42").person_id != "p1"
    assert store.find(
        "whatsapp", f"{PHONE}@lid").person_id != "p1"
    # Owner never survives split unexamined.
    assert store.people()[0].is_owner is False or all(
        not p.is_owner for p in store.people())
    again = PersonIdentityStore(str(path))
    assert again.split_review() == []
    assert again.find("discord", "42").person_id == \
        store.find("discord", "42").person_id


def _seed_legacy_group(db_path):
    reg = MemberRegistry(path=db_path)
    reg._db.execute(
        "INSERT INTO identities(canonical_id, created_at,"
        " updated_at) VALUES('m_a',1,1),('m_b',1,1)")
    reg._db.execute(
        "INSERT INTO groups VALUES('wa:123@g.us','Legacy',"
        "10,'roster','partial','',NULL,NULL,'',1,5)")
    reg._db.execute(
        "INSERT INTO groups VALUES('whatsapp:123:4@g.us',"
        "'',12,'','complete','',9,9,'',2,6)")
    reg._db.execute(
        "INSERT INTO groups VALUES('tg:-100','TG',NULL,'',"
        "'incomplete','',NULL,NULL,'',1,1)")
    reg._db.execute(
        "INSERT INTO memberships(group_key,canonical_id,"
        "status,role,activity_count,updated_at) VALUES"
        "('wa:123@g.us','m_a','left','member',3,5),"
        "('whatsapp:123@g.us','m_a','present','admin',7,6),"
        "('baileys:123@g.us','m_b','present','member',1,6)")
    reg._db.execute(
        "INSERT INTO identity_optouts VALUES"
        "('wa:123@g.us','m_a','all',50),"
        "('whatsapp:123@g.us','m_a','all',40)")
    reg._db.execute(
        "INSERT INTO identity_history(group_key,"
        "canonical_id,field,observed_at) VALUES"
        "('wa:123@g.us','m_a','name',1)")
    reg._db.commit()
    reg.close()


def test_group_key_spelling_migration_folds(tmp_path):
    db = tmp_path / "reg.sqlite3"
    _seed_legacy_group(db)
    reg = MemberRegistry(path=db)
    groups = [r[0] for r in reg._db.execute(
        "SELECT group_key FROM groups ORDER BY group_key")]
    assert groups == ["telegram:-100", "whatsapp:123@g.us"]
    row = reg._db.execute(
        "SELECT title, roster_total, coverage FROM groups"
        " WHERE group_key='whatsapp:123@g.us'").fetchone()
    assert tuple(row) == ("Legacy", 12, "complete")
    mem = reg._db.execute(
        "SELECT canonical_id, status, role, activity_count"
        " FROM memberships ORDER BY canonical_id").fetchall()
    assert [tuple(r) for r in mem] == [
        ("m_a", "present", "admin", 7),
        ("m_b", "present", "member", 1)]
    opt = reg._db.execute(
        "SELECT group_key, at FROM identity_optouts"
    ).fetchall()
    assert [tuple(r) for r in opt] == [
        ("whatsapp:123@g.us", 40)]
    hist = reg._db.execute(
        "SELECT group_key FROM identity_history").fetchall()
    assert [r[0] for r in hist] == ["whatsapp:123@g.us"]
    # Doors canon legacy spellings onto the folded group.
    assert reg.group_first_seen("wa:123@g.us") is not None
    reg.close()
    # Idempotent reopen.
    reg2 = MemberRegistry(path=db)
    assert reg2._db.execute(
        "SELECT COUNT(*) FROM groups").fetchone()[0] == 2
    reg2.close()


def test_cross_process_lock_blocks_second_holder(tmp_path):
    db = tmp_path / "reg.sqlite3"
    reg = MemberRegistry(path=db)
    assert reg._lock.cross_process is True
    # Simulate another process holding the flock.
    fh = open(str(db) + ".lock", "a+")
    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    reg._lock._timeout_s = 0.2
    try:
        with reg._lock:
            raise AssertionError("lock should time out")
    except TimeoutError:
        pass
    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    fh.close()
    # Reentrant same-thread acquisition works.
    with reg._lock:
        with reg._lock:
            pass
    reg.close()


def test_two_instances_same_store_serialize(tmp_path):
    db = tmp_path / "reg.sqlite3"
    a = MemberRegistry(path=db)
    b = MemberRegistry(path=db)
    out = a.register_member(
        "wa:999@g.us", platform="whatsapp",
        user_id="2348011111111@s.whatsapp.net", name="A")
    assert out
    members = b.members("whatsapp:999@g.us")
    assert members
    a.close()
    b.close()


def test_stale_suspect_and_suspect_residual_refuse(tmp_path):
    people = _conflated_multi()
    people["p1"]["quarantine"] = {
        "reason": "legacy_merged_poison",
        "suspect_surfaces": ["whatsapp:999@lid"],
        "status": "pending_split_review"}
    store, _ = _store(tmp_path, people)
    partition = {
        f"whatsapp:{PHONE}@lid": "residual",
        f"whatsapp:{PHONE}@s.whatsapp.net": "residual",
        "telegram:555000111": "residual",
        "discord:42": "residual"}
    out = store.resolve_quarantine(
        "p1", action="split", attestor="operator",
        partition=partition)
    assert out["ok"] is False
    assert out["error"] == "malformed_quarantine_state"
    # Real suspect alone in residual also refuses.
    store2, _ = _store(tmp_path, _conflated_multi())
    partition2 = dict(partition)
    partition2[f"whatsapp:{PHONE}@lid"] = "residual"
    partition2[f"whatsapp:{PHONE}@s.whatsapp.net"] = "human"
    partition2["telegram:555000111"] = "human"
    partition2["discord:42"] = "human"
    out = store2.resolve_quarantine(
        "p1", action="split", attestor="operator",
        partition=partition2)
    assert out["error"] == "suspect_residual"


def test_runtime_canon_dedupe_and_lease(tmp_path):
    from nomorals.community.member_registry import (
        MemberRegistryRuntime)
    reg = MemberRegistry(path=tmp_path / "reg.sqlite3")
    rt = MemberRegistryRuntime(reg)
    event = {"kind": "message", "event_id": "e1",
             "sender_id": "2348011111111@s.whatsapp.net",
             "group_key": "wa:123@g.us"}
    first = rt.observe_event(event, platform="whatsapp")
    second = rt.observe_event(
        dict(event, group_key="whatsapp:123@g.us"),
        platform="whatsapp")
    assert first["applied"] is True
    assert second["applied"] is False
    assert second["duplicate"] is True
    assert rt._lease("wa:123@g.us", 1000.0) is True
    rt2 = MemberRegistryRuntime(reg)
    assert rt2._lease("whatsapp:123@g.us", 1001.0) is False
    reg.close()
