"""Registry salt rotation re-attestation + loser disposition."""
import hashlib
import hmac as _hmac
import json
import os

PHONE = "2348012345678"
PHONE2 = "2348098765432"
JID = PHONE + "@s.whatsapp.net"
JID2 = PHONE2 + "@s.whatsapp.net"
ENV = "NM_MEMBER_REGISTRY_PHONE_SALT"


def _reg(tmp_path, name="reg.db"):
    from nomorals.community.member_registry import MemberRegistry
    return MemberRegistry(path=str(tmp_path / name))


def _hmac_of(salt, digits):
    return _hmac.new(salt.encode(), digits.encode(),
                     hashlib.sha256).hexdigest()


def _stored(reg):
    return {r[0] for r in reg._db.execute(
        "SELECT phone_hmac FROM identities"
        " WHERE phone_hmac<>'' UNION SELECT phone_hmac"
        " FROM identity_surfaces WHERE phone_hmac<>''")}


def test_rotation_reattest_rekeys_and_completes(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    canon = reg.canonical_for("whatsapp", JID)
    old_salt = reg._salt
    reg.close()
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        assert reg._salt == old_salt
        assert reg._salt_source == \
            "legacy_primary_rotation_pending"
        st = reg.salt_rotation_status()
        assert st["pending"] and st["status"] == "pending"
        assert st["remaining_distinct_hmacs"] == 1
        assert "cd" * 32 not in json.dumps(st)
        assert PHONE not in json.dumps(st)
        # dual lookup: unmigrated rep still resolves by phone
        assert reg.canonical_for(
            "telegram", "999", phone="+" + PHONE) == canon
        # whatsapp sighting = tier-2 re-attestation: rekey
        reg.observe_surface("whatsapp", JID, name="Ada")
        assert _stored(reg) == {_hmac_of("cd" * 32, PHONE)}
        st = reg.salt_rotation_status()
        assert st["status"] == "complete"
        assert not st["pending"]
        assert reg._salt == "cd" * 32
        assert reg.canonical_for(
            "telegram", "999", phone="+" + PHONE) == canon
        reg.close()
        # restart under same env: complete, no re-trigger
        reg = _reg(tmp_path)
        assert reg._salt == "cd" * 32
        assert not reg.salt_rotation_status()["pending"]
        assert reg.canonical_for("whatsapp", JID) == canon
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_typed_claim_never_migrates_contact_share_does(
        tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    reg.close()
    os.environ[ENV] = "ef" * 32
    try:
        reg = _reg(tmp_path)
        # member-typed claim on another surface: no migration
        reg.register_member(
            "g1", platform="telegram", user_id="111",
            name="Ada", phone="+" + PHONE,
            phone_provenance="explicit_member_typed")
        assert reg.salt_rotation_status()[
            "remaining_distinct_hmacs"] == 1
        assert _hmac_of("ef" * 32, PHONE) not in _stored(reg)
        # contact-share attestation migrates
        out = reg.attest_contact_share(
            "telegram", "111", "+" + PHONE)
        assert out["ok"], out
        assert _stored(reg) == {_hmac_of("ef" * 32, PHONE)}
        assert reg.salt_rotation_status()["status"] == \
            "complete"
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_partial_rotation_dual_lookup_and_new_writes(
        tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID2, name="Bola")
    canon2 = reg.canonical_for("whatsapp", JID2)
    reg.close()
    os.environ[ENV] = "ab" * 32
    try:
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "remaining_distinct_hmacs"] == 2
        reg.observe_surface("whatsapp", JID, name="Ada")
        assert reg.salt_rotation_status()[
            "remaining_distinct_hmacs"] == 1
        # unmigrated Bola still resolves by phone (dual)
        assert reg.canonical_for(
            "telegram", "999", phone="+" + PHONE2) == canon2
        reg.close()
        # boot scrub must not eat the migrated whatsapp row
        reg = _reg(tmp_path)
        row = reg._db.execute(
            "SELECT phone_source FROM identity_surfaces"
            " WHERE surface_user_id=?", (JID,)).fetchone()
        assert row[0] == "whatsapp_jid"
        assert reg.salt_rotation_status()[
            "remaining_distinct_hmacs"] == 1
        # new phone writes under pending salt, not old
        reg.register_member(
            "g1", platform="whatsapp",
            user_id="2348077777777@s.whatsapp.net",
            name="Chi")
        assert _hmac_of("ab" * 32, "2348077777777") in \
            _stored(reg)
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_second_rotation_after_complete(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    reg.close()
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        reg.observe_surface("whatsapp", JID)
        assert reg._salt == "cd" * 32
        reg.close()
        os.environ[ENV] = "ef" * 32
        os.environ[ENV + "_PREV"] = "cd" * 32
        reg = _reg(tmp_path)
        # primary is the completed salt, not the oldest
        assert reg._salt == "cd" * 32
        assert reg._pending_salt == "ef" * 32
        reg.observe_surface("whatsapp", JID)
        assert _stored(reg) == {_hmac_of("ef" * 32, PHONE)}
        assert reg._salt == "ef" * 32
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(ENV + "_PREV", None)


def _conflict(tmp_path):
    reg = _reg(tmp_path)
    for platform, sid, canon in (
            ("whatsapp", JID, "m_aaa"),
            ("wa", PHONE + "@c.us", "m_bbb")):
        reg._db.execute(
            "INSERT OR IGNORE INTO identities(canonical_id,"
            " created_at, updated_at) VALUES(?,?,?)",
            (canon, 1.0, 1.0))
        reg._db.execute(
            "INSERT INTO identity_surfaces(platform,"
            " surface_user_id, canonical_id, first_seen_at,"
            " last_seen_at) VALUES(?,?,?,?,?)",
            (platform, sid, canon, 1.0, 2.0))
    reg._db.commit()
    reg.close()
    return _reg(tmp_path)


def test_loser_empty_ghost_purged(tmp_path):
    reg = _conflict(tmp_path)
    out = reg.resolve_surface_conflict(
        "wa", PHONE + "@c.us", keep_canonical_id="m_bbb",
        attestor="operator")
    assert out["ok"], out
    assert out["losers"][0]["disposition"] == "purged_empty"
    assert reg._db.execute(
        "SELECT 1 FROM identities WHERE canonical_id='m_aaa'"
    ).fetchone() is None
    assert reg.canonical_live("m_aaa") == ""
    dispo = reg.identity_dispositions()
    assert dispo[0]["disposition"] == "purged_empty"
    assert PHONE not in json.dumps(dispo)
    reg.close()


def test_loser_orphan_retained_optout_and_dup_phone(
        tmp_path):
    reg = _conflict(tmp_path)
    # loser carries opt-out + membership + same phone as keep
    phone_h = reg._phone_hmac("+" + PHONE)
    reg._db.execute(
        "UPDATE identities SET phone_hmac=?,"
        " phone_source='whatsapp_jid'"
        " WHERE canonical_id IN ('m_aaa','m_bbb')",
        (phone_h,))
    reg._db.execute(
        "INSERT INTO identity_optouts(group_key,"
        " canonical_id, scope, at) VALUES('g1','m_aaa',"
        " 'all', 1.0)")
    reg._db.execute(
        "INSERT INTO groups(group_key, created_at,"
        " updated_at) VALUES('g1',1.0,1.0)")
    reg._db.execute(
        "INSERT INTO memberships(group_key, canonical_id,"
        " updated_at) VALUES('g1','m_aaa',1.0)")
    reg._db.commit()
    out = reg.resolve_surface_conflict(
        "wa", PHONE + "@c.us", keep_canonical_id="m_bbb",
        attestor="operator")
    assert out["ok"], out
    loser = out["losers"][0]
    assert loser["disposition"] == "orphaned_retained"
    assert loser["optouts"] == 1
    assert loser["phone_cleared_duplicate_of_keep"]
    # opt-out truth retained, identity not deleted
    assert reg._db.execute(
        "SELECT 1 FROM identity_optouts"
        " WHERE canonical_id='m_aaa'").fetchone()
    # phone owner now unambiguous: keep
    assert reg.canonical_for(
        "telegram", "999", phone="+" + PHONE) == "m_bbb"
    # revival: loser regains a surface, disposition clears
    reg.observe_surface("telegram", "555")
    canon = reg.canonical_for("telegram", "555")
    reg._db.execute(
        "UPDATE identity_surfaces SET canonical_id='m_aaa'"
        " WHERE platform='telegram'"
        " AND surface_user_id='555'")
    reg._db.commit()
    reg.observe_surface("telegram", "555")
    assert reg.identity_dispositions() == []
    assert canon  # minted then superseded by surface move
    reg.close()


def test_loser_with_other_surfaces_retained(tmp_path):
    reg = _conflict(tmp_path)
    reg._db.execute(
        "INSERT INTO identity_surfaces(platform,"
        " surface_user_id, canonical_id, first_seen_at,"
        " last_seen_at) VALUES('telegram','777','m_aaa',"
        "1.0,2.0)")
    reg._db.commit()
    out = reg.resolve_surface_conflict(
        "wa", PHONE + "@c.us", keep_canonical_id="m_bbb",
        attestor="owner-confirmed")
    assert out["ok"], out
    assert out["losers"][0]["disposition"] == \
        "retained_live_surfaces"
    assert reg.canonical_for("telegram", "777") == "m_aaa"
    reg.close()


def test_old_env_process_never_reverse_rekeys(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID2, name="Bola")
    reg.close()
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        reg.observe_surface("whatsapp", JID)  # Ada -> new
        assert _hmac_of("cd" * 32, PHONE) in _stored(reg)
        reg.close()
        # old-env process: primary old, direction pinned
        os.environ.pop(ENV, None)
        reg = _reg(tmp_path)
        reg.observe_surface("whatsapp", JID)
        assert _hmac_of("cd" * 32, PHONE) in _stored(reg)
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_new_typed_claim_writes_target_rep(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    old_salt = reg._salt
    reg.close()
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        reg.register_member(
            "g1", platform="telegram", user_id="222",
            name="Bola", phone="+" + PHONE2,
            phone_provenance="explicit_member_typed")
        assert _hmac_of("cd" * 32, PHONE2) in _stored(reg)
        assert _hmac_of(old_salt, PHONE2) not in _stored(reg)
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_resolve_never_erases_keep_jid_phone(tmp_path):
    reg = _conflict(tmp_path)
    phone_h = reg._phone_hmac("+" + PHONE)
    reg._db.execute(
        "UPDATE identity_surfaces SET phone_hmac=?,"
        " phone_source='whatsapp_jid' WHERE"
        " platform='whatsapp'", (phone_h,))
    reg._db.commit()
    out = reg.resolve_surface_conflict(
        "wa", PHONE + "@c.us", keep_canonical_id="m_aaa",
        attestor="operator")
    assert out["ok"], out
    row = reg._db.execute(
        "SELECT phone_hmac, phone_source FROM"
        " identity_surfaces WHERE platform='whatsapp'"
    ).fetchone()
    assert row[0] == phone_h and row[1] == "whatsapp_jid"
    reg.close()


def test_loser_optouts_union_onto_keep(tmp_path):
    reg = _conflict(tmp_path)
    reg._db.execute(
        "INSERT INTO identity_optouts(group_key,"
        " canonical_id, scope, at) VALUES('g9','m_aaa',"
        " 'all', 1.0)")
    reg._db.execute(
        "INSERT INTO identity_history(group_key,"
        " canonical_id, field, observed_at) VALUES"
        "('g9','m_bbb','name',1.0)")
    reg._db.commit()
    out = reg.resolve_surface_conflict(
        "wa", PHONE + "@c.us", keep_canonical_id="m_bbb",
        attestor="operator")
    assert out["ok"], out
    assert out["losers"][0]["optouts_carried_to_keep"] == 1
    assert reg._db.execute(
        "SELECT 1 FROM identity_optouts WHERE"
        " group_key='g9' AND canonical_id='m_bbb'"
    ).fetchone()
    assert reg._db.execute(
        "SELECT COUNT(*) FROM identity_history WHERE"
        " canonical_id='m_bbb'").fetchone()[0] == 0
    reg.close()


def test_loser_merge_target_retained(tmp_path):
    reg = _conflict(tmp_path)
    reg._db.execute(
        "INSERT INTO identities(canonical_id, merged_into,"
        " created_at, updated_at) VALUES('m_0123456789abcdef','m_aaa',"
        "1.0,1.0)")
    reg._db.commit()
    out = reg.resolve_surface_conflict(
        "wa", PHONE + "@c.us", keep_canonical_id="m_bbb",
        attestor="operator")
    assert out["ok"], out
    assert out["losers"][0]["disposition"] == \
        "orphaned_retained"
    assert out["losers"][0]["merged_into_inbound"] == 1
    assert reg.canonical_live("m_0123456789abcdef") == "m_aaa"
    reg.close()
