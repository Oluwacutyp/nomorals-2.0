"""Registry merge history/opt-out carry + phone provenance.

History and opt-outs belong to the person, not the dropped
canonical id: a merge must carry both (opt-outs union, opted
scopes purge — never resurrect), and every phone HMAC must
carry where the number came from, labelled, digits/HMAC never
rendered.
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.community.member_registry import (
    MemberRegistry, phone_provenance_label)

NOW = 1_800_000_000.0
G = "telegram:-100123"
G2 = "telegram:-100999"


def _two(reg):
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", at=NOW)
    reg.observe_join(G, platform="whatsapp",
                     user_id="15550102030@s.whatsapp.net",
                     name="Ada W", at=NOW)
    keep = reg.canonical_for("telegram", "11")
    drop = reg.canonical_for(
        "whatsapp", "15550102030@s.whatsapp.net")
    assert keep and drop and keep != drop
    return keep, drop


def test_merge_carries_history_to_keep(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    reg.register_member(G, platform="whatsapp",
                        user_id="15550102030@s.whatsapp.net",
                        name="Ada Lovelace", at=NOW + 10)
    before = reg.identity_history(G, drop)
    assert before["ok"] and before["history"]
    out = reg.merge_identities(keep, drop, reason="claim")
    assert out["ok"] and out["history_carried"] >= 1
    after = reg.identity_history(G, keep)
    assert after["ok"]
    assert {h["new"] for h in after["history"]} >= {"Ada Lovelace"}
    # querying the dead id follows to the live person
    via_drop = reg.identity_history(G, drop)
    assert via_drop["canonical_id"] == keep
    assert via_drop["history"] == after["history"]


def test_merge_carries_optout_and_purges(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    reg.register_member(G, platform="telegram", user_id="11",
                        name="Ada New", at=NOW + 10)
    assert reg.identity_history(G, keep)["history"]
    # opt-out recorded against DROP purges drop scope and,
    # after merge, must bind KEEP: history gone, recording off
    reg.set_identity_optout(G, canonical_id=drop, at=NOW + 20)
    out = reg.merge_identities(keep, drop)
    assert out["ok"] and out["optouts_carried"] >= 1
    assert out["history_purged_optout"] >= 1
    hist = reg.identity_history(G, keep)
    assert hist["ok"] is False and hist["coverage"] == "opted-out"
    reg.register_member(G, platform="telegram", user_id="11",
                        name="Ada Again", at=NOW + 30)
    rows = reg._db.execute(
        "SELECT COUNT(*) c FROM identity_history"
        " WHERE canonical_id=?", (keep,)).fetchone()["c"]
    assert rows == 0  # recording stayed off after merge


def test_merge_global_optout_purges_all_groups(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    reg.observe_join(G2, platform="telegram", user_id="11",
                     name="Ada", at=NOW)
    reg.register_member(G2, platform="telegram", user_id="11",
                        name="Ada Two", at=NOW + 5)
    reg.set_identity_optout("*", canonical_id=drop, at=NOW + 6)
    out = reg.merge_identities(keep, drop)
    assert out["ok"]
    rows = reg._db.execute(
        "SELECT COUNT(*) c FROM identity_history"
        " WHERE canonical_id=?", (keep,)).fetchone()["c"]
    assert rows == 0


def test_optout_named_on_merged_away_binds_live(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    reg.merge_identities(keep, drop)
    out = reg.set_identity_optout(G, canonical_id=drop, at=NOW)
    assert out["ok"] and out["canonical_id"] == keep
    assert reg.identity_history(G, keep)["coverage"] == "opted-out"


def test_merge_refuses_merged_away(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    reg.observe_join(G, platform="telegram", user_id="22",
                     name="Bob", at=NOW)
    third = reg.canonical_for("telegram", "22")
    assert reg.merge_identities(keep, drop)["ok"]
    out = reg.merge_identities(third, drop)
    assert out["ok"] is False
    assert "merged_away" in out["error"]
    out2 = reg.merge_identities(drop, third)
    assert out2["ok"] is False


def test_phone_provenance_labels(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="telegram", user_id="11",
                     name="Ada", phone="+1 555 010 2030", at=NOW)
    join = reg.identity_join("telegram", "11")
    assert join["phone"] == {
        "present": True,
        "provenance": "caller-supplied phone (HMAC only)"}
    assert join["surfaces"][0]["phone_provenance"] == \
        "caller-supplied phone (HMAC only)"
    assert "15550102030" not in json.dumps(join)
    reg.observe_join(G, platform="whatsapp",
                     user_id="15550109999@s.whatsapp.net",
                     name="Bea", at=NOW)
    join2 = reg.identity_join(
        "whatsapp", "15550109999@s.whatsapp.net")
    assert join2["phone"]["provenance"] == \
        "derived from WhatsApp phone JID"
    # bare digit id (could be a LID) is never a phone key
    reg.observe_join(G, platform="whatsapp", user_id="15550108888",
                     name="Cid", at=NOW)
    join3 = reg.identity_join("whatsapp", "15550108888")
    assert join3["phone"] == {"present": False,
                              "provenance": "none"}
    reg.observe_join(G, platform="telegram", user_id="33",
                     name="Dee", at=NOW)
    join4 = reg.identity_join("telegram", "33")
    assert join4["phone"] == {"present": False,
                              "provenance": "none"}
    assert phone_provenance_label("bogus", present=True) == \
        "legacy_unlabelled"


def test_merge_carries_phone_with_provenance(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    assert reg.identity_join("telegram", "11")["phone"] == {
        "present": False, "provenance": "none"}
    out = reg.merge_identities(keep, drop)
    assert out["phone_provenance"] == \
        "derived from WhatsApp phone JID"
    join = reg.identity_join("telegram", "11")
    assert join["phone"]["provenance"] == \
        "derived from WhatsApp phone JID"
    # phone strong key still joins after merge
    assert reg.canonical_for("telegram", "99",
                             phone="15550102030") == keep


def test_legacy_store_migrates_labelled(tmp_path):
    # Pre-provenance store: no phone_source columns at all.
    path = tmp_path / "member-registry.sqlite3"
    db = sqlite3.connect(str(path))
    db.executescript(
        "CREATE TABLE meta (key TEXT PRIMARY KEY,"
        " value TEXT NOT NULL);"
        "CREATE TABLE identities (canonical_id TEXT PRIMARY KEY,"
        " display_name TEXT NOT NULL DEFAULT '',"
        " username TEXT NOT NULL DEFAULT '',"
        " is_bot INTEGER NOT NULL DEFAULT 0,"
        " account_deleted INTEGER NOT NULL DEFAULT 0,"
        " phone_hmac TEXT NOT NULL DEFAULT '',"
        " aliases_json TEXT NOT NULL DEFAULT '[]',"
        " first_seen_at REAL, merged_into TEXT NOT NULL"
        " DEFAULT '', created_at REAL NOT NULL,"
        " updated_at REAL NOT NULL);"
        "CREATE TABLE identity_surfaces (platform TEXT NOT NULL,"
        " surface_user_id TEXT NOT NULL,"
        " canonical_id TEXT NOT NULL,"
        " username TEXT NOT NULL DEFAULT '',"
        " phone_hmac TEXT NOT NULL DEFAULT '',"
        " first_seen_at REAL, last_seen_at REAL,"
        " PRIMARY KEY (platform, surface_user_id));")
    db.execute(
        "INSERT INTO identities(canonical_id, phone_hmac,"
        " created_at, updated_at) VALUES('m_legacy','abc',1,1)")
    db.execute(
        "INSERT INTO identity_surfaces VALUES"
        "('telegram','11','m_legacy','','abc',1,1)")
    db.commit()
    db.close()
    reg = MemberRegistry(data_dir=tmp_path)
    join = reg.identity_join("telegram", "11")
    assert join["phone"] == {"present": True,
                             "provenance": "legacy_unlabelled"}
    assert join["surfaces"][0]["phone_provenance"] == \
        "legacy_unlabelled"


def test_explicit_phone_cannot_preclaim_or_duplicate(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    reg.observe_join(G, platform="whatsapp",
                     user_id="15550102030@s.whatsapp.net",
                     name="Victim", at=NOW)
    victim = reg.canonical_for(
        "whatsapp", "15550102030@s.whatsapp.net")
    # attacker surface claiming victim's number explicitly
    reg.observe_join(G, platform="telegram", user_id="666",
                     name="Attacker", phone="15550102030", at=NOW)
    attacker = reg.canonical_for("telegram", "666")
    assert attacker and attacker != victim
    assert reg.identity_join("telegram", "666")["phone"] == {
        "present": False, "provenance": "none"}
    # phone still resolves to victim only
    assert reg.canonical_for(
        "whatsapp", "15550102030@s.whatsapp.net") == victim


def test_checker_optout_purged_on_merge_and_aliases(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    reg.register_member(G, platform="whatsapp",
                        user_id="15550102030@s.whatsapp.net",
                        name="Ada Secretname", at=NOW + 10)
    reg.identity_optout_checker = (
        lambda grp, sid: sid.endswith("@s.whatsapp.net"))
    member = reg.member(G, drop)
    assert "Ada Secretname" not in member["aliases"] or \
        member["name"] == "Ada Secretname"
    out = reg.merge_identities(keep, drop)
    assert out["ok"] and out["history_purged_optout"] >= 1
    reg.identity_optout_checker = None  # unwire: no resurrection
    rows = reg._db.execute(
        "SELECT COUNT(*) c FROM identity_history"
        " WHERE canonical_id=?", (keep,)).fetchone()["c"]
    assert rows == 0


def test_jid_digits_never_rendered(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    reg.merge_identities(keep, drop)
    join = reg.identity_join("telegram", "11")
    assert "15550102030" not in json.dumps(join)
    member = reg.member(G, keep)
    assert "15550102030" not in json.dumps(member)


def test_optout_scope_and_unknown_refused(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, _drop = _two(reg)
    out = reg.set_identity_optout(G, canonical_id=keep,
                                  scope="username")
    assert out["ok"] is False
    out2 = reg.set_identity_optout(G, canonical_id="m_nope123")
    assert out2["ok"] is False


def test_merge_chain_over_16_optout_binds_live(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    ids = []
    for i in range(20):
        reg.observe_join(G, platform="telegram",
                         user_id=str(100 + i), name=f"P{i}", at=NOW)
        ids.append(reg.canonical_for("telegram", str(100 + i)))
    for i in range(19):
        assert reg.merge_identities(ids[i + 1], ids[i])["ok"]
    out = reg.set_identity_optout(G, canonical_id=ids[0], at=NOW)
    assert out["ok"] and out["canonical_id"] == ids[-1]
    assert reg.identity_history(
        G, ids[-1])["coverage"] == "opted-out"


def test_merge_failure_rolls_back(tmp_path):
    reg = MemberRegistry(data_dir=tmp_path)
    keep, drop = _two(reg)
    reg._db.execute(
        "UPDATE identities SET aliases_json='not json'"
        " WHERE canonical_id=?", (drop,))
    reg._db.commit()
    try:
        reg.merge_identities(keep, drop)
        raise AssertionError("merge should have raised")
    except Exception:
        pass
    # surfaces/optouts/history unchanged, drop still live
    assert reg.canonical_for(
        "whatsapp", "15550102030@s.whatsapp.net") == drop
    row = reg._db.execute(
        "SELECT merged_into FROM identities"
        " WHERE canonical_id=?", (drop,)).fetchone()
    assert row["merged_into"] == ""
