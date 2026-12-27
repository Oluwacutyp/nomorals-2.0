"""Purge tombstone boot alarm + keyset cursor pagination."""
import json
import os

PHONE = "2348012345678"
PHONE2 = "2348098765432"
PHONE3 = "2348076543210"
JID = PHONE + "@s.whatsapp.net"
JID2 = PHONE2 + "@s.whatsapp.net"
JID3 = PHONE3 + "@s.whatsapp.net"
ENV = "NM_MEMBER_REGISTRY_PHONE_SALT"


def _reg(tmp_path, name="reg.db"):
    from nomorals.community.member_registry import MemberRegistry
    return MemberRegistry(path=str(tmp_path / name))


def _purged(tmp_path):
    """Two members, rotate to cd-salt, purge legacy.
    Returns (ada, bola, original_salt)."""
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID2, name="Bola")
    ada = reg.canonical_for("whatsapp", JID)
    bola = reg.canonical_for("whatsapp", JID2)
    original = (tmp_path / "reg.db.phone-salt"
                ).read_text().strip()
    reg.close()
    os.environ[ENV] = "cd" * 32
    reg = _reg(tmp_path)
    reg.observe_surface("whatsapp", JID)
    reg.observe_surface("whatsapp", JID2)
    assert reg.salt_rotation_status()["status"] == "complete"
    out = reg.purge_legacy_salts(
        attestor="operator", confirm=True)
    assert out["ok"], out
    reg.close()
    return ada, bola, original


def test_tombstone_quiet_boot_and_status(tmp_path):
    ada, bola, original = _purged(tmp_path)
    try:
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["present"]
        assert st["purge_tombstone"]["alarm"] == ""
        assert st["purge_tombstone"][
            "purged_salt_count"] >= 1
        assert st["purge_tombstone"]["primary_fp"]
        assert original not in json.dumps(st)
        assert reg.canonical_for("whatsapp", JID) == ada
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_purged_salt_reintroduced_alarms_and_recovers(
        tmp_path):
    ada, bola, original = _purged(tmp_path)
    try:
        # old replica env: purged salt back as env salt
        os.environ[ENV] = original
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == \
            "purged_salt_reintroduced"
        assert st["purge_tombstone"]["reintroduced_fps"]
        assert st["blocked"] == \
            "purged_salt_reintroduced"
        # acknowledge refuses while salt still present
        out = reg.acknowledge_purge_tombstone(
            attestor="operator", confirm=True)
        assert out["error"] == "purged_salt_still_present"
        reg.close()
        # operator removes it; primary back -> recovery,
        # pending-toward-purged state abandoned, no wedge
        os.environ[ENV] = "cd" * 32
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == ""
        assert st["blocked"] == ""
        assert reg._salt == "cd" * 32
        assert reg.canonical_for("whatsapp", JID) == ada
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"], out
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_fresh_rotation_after_purge_no_alarm(tmp_path):
    ada, bola, original = _purged(tmp_path)
    try:
        os.environ[ENV] = "ef" * 32
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == ""
        assert st["status"] == "pending"
        reg.observe_surface("whatsapp", JID)
        reg.observe_surface("whatsapp", JID2)
        assert reg.salt_rotation_status()[
            "status"] == "complete"
        # tombstone primary followed the rotation
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["primary_fp"] != ""
        reg.close()
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_malformed_tombstone_alarms_then_acknowledge(
        tmp_path):
    ada, bola, original = _purged(tmp_path)
    try:
        reg = _reg(tmp_path)
        reg._db.execute(
            "UPDATE meta SET value='not-json' WHERE"
            " key='legacy_salt_purge'")
        reg._db.commit()
        reg.close()
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == \
            "purge_tombstone_malformed"
        assert st["blocked"] == \
            "purge_tombstone_malformed"
        out = reg.acknowledge_purge_tombstone(
            attestor="member", confirm=True)
        assert out["error"] == "attestor_not_allowlisted"
        out = reg.acknowledge_purge_tombstone(
            attestor="operator")
        assert out["ok"] and out["dry_run"]
        assert out["malformed"]
        out = reg.acknowledge_purge_tombstone(
            attestor="operator", confirm=True)
        assert out["error"] == "tombstone_hash_mismatch"
        out = reg.acknowledge_purge_tombstone(
            attestor="operator", confirm=True,
            expected_tombstone_hash=out["tombstone_hash"])
        assert out["ok"] and out["acknowledged"]
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        assert reg.salt_rotation_status()["blocked"] == ""
        reg.close()
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def _dispositions(tmp_path, n=5):
    reg = _reg(tmp_path)
    for i in range(n):
        reg._db.execute(
            "INSERT INTO identity_dispositions(canonical_id,"
            " disposition, reason, keep_canonical_id,"
            " attestor, detail_json, at)"
            " VALUES(?,?,?,?,?,?,?)",
            (f"m_{i}", "orphaned_retained", "r", "",
             "operator", "{}", float(i)))
    reg._db.commit()
    return reg


def test_disposition_cursor_stable_under_mutation(tmp_path):
    reg = _dispositions(tmp_path)
    page1 = reg.identity_dispositions_page(limit=2)
    assert [i["canonical_id"] for i in
            page1["items"]] == ["m_0", "m_1"]
    assert page1["next_cursor"]
    # insert BEFORE cursor + delete a seen row: offset
    # would skip/duplicate; keyset must not
    reg._db.execute(
        "INSERT INTO identity_dispositions(canonical_id,"
        " disposition, reason, keep_canonical_id,"
        " attestor, detail_json, at) VALUES(?,?,?,?,?,?,?)",
        ("m_early", "orphaned_retained", "r", "",
         "operator", "{}", 0.5))
    reg._db.execute(
        "DELETE FROM identity_dispositions WHERE"
        " canonical_id='m_0'")
    reg._db.commit()
    page2 = reg.identity_dispositions_page(
        limit=2, cursor=page1["next_cursor"])
    assert [i["canonical_id"] for i in
            page2["items"]] == ["m_2", "m_3"]
    page3 = reg.identity_dispositions_page(
        limit=2, cursor=page2["next_cursor"])
    assert [i["canonical_id"] for i in
            page3["items"]] == ["m_4"]
    assert page3["next_cursor"] is None
    # list door accepts cursor too
    items = reg.identity_dispositions(
        limit=2, cursor=page1["next_cursor"])
    assert [i["canonical_id"] for i in items] == \
        ["m_2", "m_3"]
    reg.close()


def test_cursor_forgery_and_misuse_refuse(tmp_path):
    reg = _dispositions(tmp_path)
    page1 = reg.identity_dispositions_page(
        limit=2, disposition="orphaned_retained")
    cur = page1["next_cursor"]
    # filter swap
    out = reg.identity_dispositions_page(
        limit=2, cursor=cur, disposition="purged_empty")
    assert out["error"] == "invalid_cursor"
    # cursor + offset
    out = reg.identity_dispositions_page(
        limit=2, cursor=cur, offset=2)
    assert out["error"] == "cursor_offset_exclusive"
    # garbage / forged kind / tampered
    for bad in ("!!!", "aGVsbG8", cur[:-2] + "AA",
                cur + "x" * 600):
        out = reg.identity_dispositions_page(
            limit=2, cursor=bad)
        assert out["error"] == "invalid_cursor", bad
    try:
        reg.identity_dispositions(limit=2, cursor="!!!")
        raise AssertionError("should raise")
    except ValueError:
        pass
    # dormant cursor in disposition door (kind mismatch)
    from nomorals.community.member_registry import (
        MemberRegistry)
    dormant_cur = MemberRegistry._encode_cursor(
        {"v": 1, "kind": "dormant", "to_fp": "0" * 16,
         "canonical_id": "m_1"})
    out = reg.identity_dispositions_page(
        limit=2, cursor=dormant_cur)
    assert out["error"] == "invalid_cursor"
    reg.close()


def test_dormant_cursor_walk_and_retire_between_pages(
        tmp_path):
    reg = _reg(tmp_path)
    canons = []
    for jid, name in ((JID, "Ada"), (JID2, "Bola"),
                      (JID3, "Chidi")):
        reg.register_member("g1", platform="whatsapp",
                            user_id=jid, name=name)
        canons.append(reg.canonical_for("whatsapp", jid))
    reg.close()
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        page1 = reg.dormant_phone_candidates(limit=1)
        assert page1["total"] == 3
        assert len(page1["items"]) == 1
        assert page1["next_cursor"]
        first = page1["items"][0]["canonical_id"]
        # retire page-1 candidate between pages
        out = reg.retire_dormant_phone(
            first, attestor="operator", confirm=True,
            allow_active=True)
        assert out["ok"], out
        seen = [first]
        cur = page1["next_cursor"]
        while cur:
            page = reg.dormant_phone_candidates(
                limit=1, cursor=cur)
            assert page["ok"]
            seen += [i["canonical_id"]
                     for i in page["items"]]
            cur = page["next_cursor"]
        assert sorted(seen) == sorted(canons)
        assert len(seen) == len(set(seen))
        # misuse
        out = reg.dormant_phone_candidates(
            limit=1, cursor="!!!")
        assert out["error"] == "invalid_cursor"
        out = reg.dormant_phone_candidates(
            limit=1, cursor=page1["next_cursor"],
            offset=1)
        assert out["error"] == "cursor_offset_exclusive"
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_salt_file_restore_alarms_without_resurrecting(
        tmp_path):
    ada, bola, original = _purged(tmp_path)
    try:
        # restored old salt FILE, env still primary
        (tmp_path / "reg.db.phone-salt").write_text(
            original + "\n")
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == \
            "purged_salt_reintroduced"
        # resolver never ran: no .legacy resurrection
        assert not (tmp_path /
                    "reg.db.phone-salt.legacy").exists()
        assert reg._salt == "cd" * 32
        # purge again is the in-process remedy
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"], out
        assert (tmp_path / "reg.db.phone-salt"
                ).read_text().strip() == "cd" * 32
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        reg.close()
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_primary_in_purged_is_malformed_alarm(tmp_path):
    ada, bola, original = _purged(tmp_path)
    try:
        reg = _reg(tmp_path)
        tomb = json.loads(reg._db.execute(
            "SELECT value FROM meta WHERE"
            " key='legacy_salt_purge'").fetchone()[0])
        tomb["primary_fp"] = tomb["purged_fps"][0]
        reg._db.execute(
            "UPDATE meta SET value=? WHERE"
            " key='legacy_salt_purge'",
            (json.dumps(tomb),))
        reg._db.commit()
        reg.close()
        # sidecar still valid: union keeps purged fps,
        # malformed meta alarms instead of silencing
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == \
            "purge_tombstone_malformed"
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_supersede_rotate_back(tmp_path):
    ada, bola, original = _purged(tmp_path)
    try:
        os.environ[ENV] = original
        reg = _reg(tmp_path)
        fps = reg.salt_rotation_status()[
            "purge_tombstone"]["reintroduced_fps"]
        assert fps
        out = reg.supersede_purge_tombstone(
            attestor="operator", confirm=True,
            expected_reintroduced_fps=["0" * 16])
        assert out["error"] == \
            "reintroduced_set_mismatch"
        out = reg.supersede_purge_tombstone(
            attestor="operator", confirm=True,
            expected_reintroduced_fps=fps)
        assert out["ok"] and out["superseded"]
        assert out["restart_required"]
        reg.close()
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_cursor_type_confusion_refuses(tmp_path):
    reg = _dispositions(tmp_path)
    for bad in (None, 0, False, [], 123):
        out = reg.identity_dispositions_page(
            limit=2, cursor=bad)
        assert out["error"] == "invalid_cursor", bad
    import base64 as b64

    def enc(payload):
        return b64.urlsafe_b64encode(json.dumps(
            payload).encode()).decode().rstrip("=")
    for payload in (
            {"v": True, "kind": "dispositions",
             "at": 1, "canonical_id": "m_1",
             "filter": ""},
            {"v": 1, "kind": "dispositions",
             "at": 10 ** 300, "canonical_id": "m_1",
             "filter": ""},
            {"v": 1, "kind": "dispositions",
             "at": -1, "canonical_id": "m_1",
             "filter": ""},
            {"v": 1, "kind": "dispositions",
             "at": 1, "canonical_id": "\ud800",
             "filter": ""}):
        out = reg.identity_dispositions_page(
            limit=2, cursor=enc(payload))
        assert out["error"] == "invalid_cursor", payload
    reg.close()


def test_opted_out_retire_clear_only(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID2, name="Bola")
    ada = reg.canonical_for("whatsapp", JID)
    bola = reg.canonical_for("whatsapp", JID2)
    reg._db.execute(
        "INSERT INTO identity_optouts(group_key,"
        " canonical_id, scope, at) VALUES('g1',?,"
        " 'all', 1.0)", (bola,))
    reg._db.commit()
    reg.close()
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        reg.observe_surface("whatsapp", JID)
        out = reg.retire_dormant_phone(
            bola, attestor="operator", confirm=True,
            allow_active=True)
        assert out["ok"] and out["opted_out"]
        # clear-only: no rekey preserving joinability
        assert out["rows_rekeyed"] == 0
        assert out["rows_cleared"] == 2
        assert reg.canonical_for(
            "telegram", "999",
            phone="+" + PHONE2) != bola
        reg.close()
    finally:
        os.environ.pop(ENV, None)
