"""Dormant-number retire + legacy-salt purge + disposition
live recompute/pagination."""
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


def _two(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID, name="Ada")
    reg.register_member("g1", platform="whatsapp",
                        user_id=JID2, name="Bola")
    canons = (reg.canonical_for("whatsapp", JID),
              reg.canonical_for("whatsapp", JID2))
    reg.close()
    return canons


def test_retire_dormant_completes_rotation(tmp_path):
    ada, bola = _two(tmp_path)
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        cand = reg.dormant_phone_candidates()
        assert cand["ok"] and cand["total"] == 2
        assert PHONE not in json.dumps(cand)
        assert cand["items"][0]["sources"] == \
            {"whatsapp_jid": 2}
        # dry-run clears nothing
        out = reg.retire_dormant_phone(
            bola, attestor="operator")
        assert out["ok"] and out["dry_run"]
        assert out["rows_to_clear"] == 2
        assert reg.salt_rotation_status()[
            "remaining_distinct_hmacs"] == 2
        # attestor gate
        assert not reg.retire_dormant_phone(
            bola, attestor="member", confirm=True)["ok"]
        # Ada re-attests, Bola retired -> complete
        reg.observe_surface("whatsapp", JID)
        # present membership requires explicit override
        out = reg.retire_dormant_phone(
            bola, attestor="operator", confirm=True,
            expected_rows=2)
        assert out["error"] == \
            "active_canonical_override_owed"
        out = reg.retire_dormant_phone(
            bola, attestor="operator", confirm=True,
            allow_active=True, expected_rows=99)
        assert out["error"] == "preview_stale"
        out = reg.retire_dormant_phone(
            bola, attestor="operator", confirm=True,
            allow_active=True, expected_rows=2)
        # JID-backed reps rekey from surface digits,
        # never clear (clearing would split the person)
        assert out["ok"] and out["rows_rekeyed"] == 2
        assert out["rows_cleared"] == 0
        assert out["rotation_status"] == "complete"
        assert reg._salt == "cd" * 32
        assert reg.canonical_for("whatsapp", JID2) == bola
        assert reg.canonical_for(
            "telegram", "999", phone="+" + PHONE2) == bola
        rows = reg._db.execute(
            "SELECT canonical_id, rows_cleared FROM"
            " phone_retirements").fetchall()
        assert [(r[0], r[1]) for r in rows] == [(bola, 0)]
        # no pending rotation anymore
        assert reg.retire_dormant_phone(
            ada, attestor="operator", confirm=True)[
            "error"] == "no_pending_rotation"
        # later sighting re-mints under target salt
        reg.observe_surface("whatsapp", JID2)
        assert reg.canonical_for(
            "telegram", "999", phone="+" + PHONE2) == bola
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_retire_shared_rep_and_unknown(tmp_path):
    ada, bola = _two(tmp_path)
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        # share Ada's rep onto Bola identity (ambiguity)
        rep = reg._db.execute(
            "SELECT phone_hmac FROM identities WHERE"
            " canonical_id=?", (ada,)).fetchone()[0]
        reg._db.execute(
            "UPDATE identities SET phone_hmac=? WHERE"
            " canonical_id=?", (rep, bola))
        reg._db.commit()
        out = reg.retire_dormant_phone(
            ada, attestor="owner-confirmed", confirm=True,
            allow_active=True)
        assert out["ok"] and out["shared_rep"]
        # Bola still blocks: rotation not complete
        assert reg.salt_rotation_status()["status"] == \
            "pending"
        assert reg.retire_dormant_phone(
            "m_nope", attestor="operator",
            confirm=True)["error"] == "unknown_canonical"
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_purge_refuses_pending_then_purges(tmp_path):
    ada, bola = _two(tmp_path)
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["error"] == "rotation_pending"
        reg.observe_surface("whatsapp", JID)
        reg.retire_dormant_phone(
            bola, attestor="operator", confirm=True,
            allow_active=True)
        assert reg.salt_rotation_status()["status"] == \
            "complete"
        # dry-run first
        out = reg.purge_legacy_salts(attestor="operator")
        assert out["ok"] and out["dry_run"]
        assert out["legacy_salt_fps"]
        assert "cd" * 32 not in json.dumps(out)
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"] and not out["dry_run"]
        # salt file rewritten to env primary, .legacy gone
        salt_file = tmp_path / "reg.db.phone-salt"
        assert salt_file.read_text().strip() == "cd" * 32
        assert not (tmp_path /
                    "reg.db.phone-salt.legacy").exists()
        assert reg._db.execute(
            "SELECT 1 FROM meta WHERE key='phone_salt'"
        ).fetchone() is None
        assert reg._legacy_salts == []
        # idempotent
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"]
        reg.close()
        # restart: no legacy re-added, primary stable
        reg = _reg(tmp_path)
        assert reg._salt == "cd" * 32
        assert reg.salt_rotation_status()[
            "legacy_salts_retained"] == 0
        assert reg.canonical_for("whatsapp", JID) == ada
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_purge_refuses_prev_env_and_untagged(tmp_path):
    ada, bola = _two(tmp_path)
    os.environ[ENV] = "cd" * 32
    try:
        reg = _reg(tmp_path)
        reg.observe_surface("whatsapp", JID)
        reg.observe_surface("whatsapp", JID2)
        assert reg.salt_rotation_status()["status"] == \
            "complete"
        os.environ[ENV + "_PREV"] = "ab" * 32
        try:
            assert reg.purge_legacy_salts(
                attestor="operator", confirm=True)[
                "error"] == "prev_env_still_set"
        finally:
            os.environ.pop(ENV + "_PREV", None)
        # old-writer untagged row blocks purge
        reg._db.execute(
            "UPDATE identities SET phone_salt_fp=''"
            " WHERE canonical_id=?", (ada,))
        reg._db.commit()
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["error"] == "non_primary_rows_present"
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def _dispositions(tmp_path, n=5):
    reg = _reg(tmp_path)
    for i in range(n):
        reg._db.execute(
            "INSERT INTO identity_dispositions(canonical_id,"
            " disposition, reason, keep_canonical_id,"
            " attestor, detail_json, at) VALUES(?,?,?,?,?,?,?)",
            (f"m_loser{i}", "orphaned_retained",
             "surface_spelling_conflict_loser", "m_keep",
             "operator",
             json.dumps({"surfaces": 0, "memberships": 1}),
             100.0 + i))
        reg._db.execute(
            "INSERT OR IGNORE INTO identities(canonical_id,"
            " created_at, updated_at) VALUES(?,?,?)",
            (f"m_loser{i}", 1.0, 1.0))
    reg._db.commit()
    return reg


def test_dispositions_pagination_and_live(tmp_path):
    reg = _dispositions(tmp_path)
    page = reg.identity_dispositions_page(limit=2, offset=0)
    assert page["ok"] and page["total"] == 5
    assert [i["canonical_id"] for i in page["items"]] == \
        ["m_loser0", "m_loser1"]
    assert page["next_offset"] == 2
    page = reg.identity_dispositions_page(
        limit=2, offset=page["next_offset"])
    assert [i["canonical_id"] for i in page["items"]] == \
        ["m_loser2", "m_loser3"]
    page = reg.identity_dispositions_page(limit=2, offset=4)
    assert len(page["items"]) == 1
    assert page["next_offset"] is None
    # invalid paging named, not silent-all
    assert not reg.identity_dispositions_page(
        limit=0)["ok"]
    assert not reg.identity_dispositions_page(
        limit=501)["ok"]
    assert not reg.identity_dispositions_page(
        offset=-1)["ok"]
    try:
        reg.identity_dispositions(limit=0)
        raise AssertionError("should raise")
    except ValueError:
        pass
    # live recompute: stored memberships=1, live 0 -> stale
    items = reg.identity_dispositions(limit=1)
    assert items[0]["detail"]["memberships"] == 1
    assert items[0]["detail_live"]["memberships"] == 0
    assert items[0]["stale"]
    # revival surface makes orphaned stale by disposition
    reg._db.execute(
        "INSERT INTO identity_surfaces(platform,"
        " surface_user_id, canonical_id, first_seen_at,"
        " last_seen_at) VALUES('telegram','42','m_loser0',"
        "1.0,2.0)")
    reg._db.commit()
    items = reg.identity_dispositions(limit=1)
    assert items[0]["detail_live"]["surfaces"] == 1
    assert items[0]["stale"]
    # disposition filter
    assert reg.identity_dispositions_page(
        disposition="purged_empty")["total"] == 0
    reg.close()


def test_candidates_pagination(tmp_path):
    _two(tmp_path)
    os.environ[ENV] = "ef" * 32
    try:
        reg = _reg(tmp_path)
        page = reg.dormant_phone_candidates(limit=1)
        assert page["total"] == 2 and len(page["items"]) == 1
        assert page["next_offset"] == 1
        page2 = reg.dormant_phone_candidates(
            limit=1, offset=1)
        assert page2["next_offset"] is None
        assert page["items"][0]["canonical_id"] != \
            page2["items"][0]["canonical_id"]
        assert not reg.dormant_phone_candidates(
            limit=0)["ok"]
        reg.close()
    finally:
        os.environ.pop(ENV, None)
