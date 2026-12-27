"""Witness store-binding/rotation refresh + dormant
maintained counter."""
import hashlib
import json
import os
import sqlite3

ENV = "NM_MEMBER_REGISTRY_PHONE_SALT"
WENV = "NM_MEMBER_REGISTRY_PURGE_WITNESS_PATH"


def _reg(tmp_path, name="reg.db"):
    from nomorals.community.member_registry import (
        MemberRegistry)
    return MemberRegistry(path=str(tmp_path / name))


def _jid(i):
    return f"23480123{i:05d}@s.whatsapp.net"


def _purged(tmp_path, name="reg.db", n=2):
    reg = _reg(tmp_path, name)
    for i in range(n):
        reg.register_member("g1", platform="whatsapp",
                            user_id=_jid(i), name=f"M{i}")
    reg.close()
    os.environ[ENV] = "cd" * 32
    reg = _reg(tmp_path, name)
    for i in range(n):
        reg.observe_surface("whatsapp", _jid(i))
    assert reg.salt_rotation_status()["status"] == "complete"
    out = reg.purge_legacy_salts(
        attestor="operator", confirm=True)
    assert out["ok"], out
    return reg


def test_witness_v2_bound_and_foreign_refused(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        rec = reg.purge_witness_record()["witness"]
        assert rec["schema"] == "nomorals-purge-witness/4"
        assert rec["store_id"].startswith("mrs_")
        assert reg.write_purge_witness(
            str(ext / "w.json"), attestor="operator")["ok"]
        reg.close()
        # Same store: quiet, bound.
        os.environ[WENV] = str(ext / "w.json")
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == "", st
        wit = st["purge_tombstone"]["witness"]
        assert wit["store_bound"] is True
        reg.close()
        # Foreign store: alarm, nothing merged.
        other_dir = tmp_path / "other"
        other_dir.mkdir()
        reg2 = _reg(other_dir)
        assert reg2.purge_witness_record()["error"] == \
            "no_purge_tombstone"
        reg2.close()
        reg2 = _reg(other_dir)
        st2 = reg2.salt_rotation_status()
        # Foreign witness: named witness alarm, merges
        # nothing, and does NOT block this store.
        assert st2["purge_tombstone"]["witness"][
            "alarm"] == "purge_witness_store_mismatch", st2
        assert st2["purge_tombstone"]["alarm"] == ""
        assert st2["blocked"] == ""
        assert st2["purge_tombstone"][
            "purged_salt_count"] == 0
        imp = reg2.import_purge_witness(
            path=str(ext / "w.json"),
            attestor="operator", confirm=True)
        assert imp["error"] == \
            "purge_witness_store_mismatch"
        # Attested override (pre-store-id rollback door).
        _whash = json.loads(
            (ext / "w.json").read_text())["witness_hash"]
        imp2 = reg2.import_purge_witness(
            path=str(ext / "w.json"),
            attestor="operator", confirm=True,
            allow_store_mismatch=True,
            expected_witness_hash=_whash)
        assert imp2["ok"] and imp2[
            "store_mismatch_attested"] is True, imp2
        reg2.close()
        # Tampered store_id: hash refuses.
        bad = dict(rec)
        bad["store_id"] = "mrs_" + "0" * 32
        reg = _reg(tmp_path)
        imp3 = reg.import_purge_witness(
            record=bad, attestor="operator", confirm=True,
            allow_store_mismatch=True)
        assert imp3["error"] == "purge_witness_malformed"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_witness_legacy_v1_honoured_owed(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        rec = reg.purge_witness_record()["witness"]
        reg.close()
        # Re-mint as legacy /1 (pre-binding record).
        body = {"schema": "nomorals-purge-witness/1",
                "purged_fps": rec["purged_fps"],
                "primary_fp": rec["primary_fp"],
                "at": rec["at"]}
        legacy = dict(body)
        legacy["witness_hash"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        ext.mkdir(parents=True, exist_ok=True)
        (ext / "w.json").write_text(json.dumps(legacy))
        os.environ[WENV] = str(ext / "w.json")
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        # Consistent legacy: no blocking alarm, owed named.
        assert st["purge_tombstone"]["alarm"] == "", st
        wit = st["purge_tombstone"]["witness"]
        assert wit["store_bound"] is False
        assert wit["owed"] == \
            "purge_witness_unbound_legacy"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_witness_refresh_on_rotation_completion(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        assert reg.write_purge_witness(
            str(ext / "w.json"), attestor="operator")["ok"]
        first = json.loads((ext / "w.json").read_text())
        reg.close()
        # Rotate again with witness configured: completion
        # refreshes witness primary to the new salt.
        os.environ[ENV] = "ef" * 32
        os.environ[WENV] = str(ext / "w.json")
        reg = _reg(tmp_path)
        for i in range(2):
            reg.observe_surface("whatsapp", _jid(i))
        st = reg.salt_rotation_status()
        assert st["status"] == "complete", st
        refreshed = json.loads((ext / "w.json").read_text())
        assert refreshed["primary_fp"] == st["primary_fp"]
        assert refreshed["primary_fp"] != \
            first["primary_fp"]
        assert refreshed["purged_fps"] == \
            first["purged_fps"]
        assert refreshed["store_id"] == first["store_id"]
        assert st["purge_tombstone"]["witness"][
            "owed"] == ""
        reg.close()
        # Quiet boot after refresh.
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def _pending(tmp_path, n=30):
    reg = _reg(tmp_path)
    cids = []
    for i in range(n):
        reg.register_member("g1", platform="whatsapp",
                            user_id=_jid(i), name=f"M{i}")
        cids.append(reg.canonical_for("whatsapp", _jid(i)))
    reg.close()
    os.environ[ENV] = "cd" * 32
    return _reg(tmp_path), sorted(cids)


def test_dormant_counter_clean_dirty_rebuild(tmp_path):
    try:
        reg, cids = _pending(tmp_path, 30)
        page = reg.dormant_phone_candidates(limit=5)
        assert page["total"] == 30
        assert page["total_source"] == "rebuilt"
        # Clean read: maintained counter, no enumeration
        # UNION over identities/surfaces in trace.
        queries = []
        reg._db.set_trace_callback(queries.append)
        page = reg.dormant_phone_candidates(limit=5)
        reg._db.set_trace_callback(None)
        assert page["total"] == 30
        assert page["total_source"] == \
            "maintained_counter"
        assert [e["canonical_id"]
                for e in page["items"]] == cids[:5]
        assert not any(
            "UNION SELECT canonical_id FROM"
            " identity_surfaces WHERE phone_hmac" in q
            and "dormant_candidate_cache" not in q
            for q in queries), queries
        assert len(queries) <= 11, queries  # +1 counter/cache validation count
        # Raw-writer phone change invalidates via trigger.
        db = sqlite3.connect(str(tmp_path / "reg.db"))
        db.execute(
            "UPDATE identities SET phone_hmac='',"
            " phone_salt_fp='' WHERE canonical_id=?",
            (cids[0],))
        db.execute(
            "UPDATE identity_surfaces SET phone_hmac='',"
            " phone_salt_fp='' WHERE canonical_id=?",
            (cids[0],))
        db.commit()
        db.close()
        page = reg.dormant_phone_candidates(limit=5)
        assert page["total"] == 29, page
        assert page["total_source"] == "rebuilt"
        assert page["items"][0]["canonical_id"] == cids[1]
        # REPLACE with empty phone also invalidates.
        row = reg._db.execute(
            "SELECT * FROM identities WHERE canonical_id=?",
            (cids[1],)).fetchone()
        cols = [d[0] for d in reg._db.execute(
            "SELECT * FROM identities LIMIT 0").description]
        vals = dict(zip(cols, row))
        vals["phone_hmac"] = ""
        vals["phone_salt_fp"] = ""
        db = sqlite3.connect(str(tmp_path / "reg.db"))
        db.execute(
            "REPLACE INTO identities (%s) VALUES (%s)" % (
                ",".join(cols),
                ",".join("?" * len(cols))),
            [vals[c] for c in cols])
        db.execute(
            "DELETE FROM identity_surfaces"
            " WHERE canonical_id=?", (cids[1],))
        db.commit()
        db.close()
        page = reg.dormant_phone_candidates(limit=5)
        assert page["total"] == 28, page
        # Cursor walk over cache covers exactly total.
        seen, cur = [], ""
        while True:
            p = reg.dormant_phone_candidates(
                limit=7, cursor=cur)
            assert p["total"] == 28
            seen += [e["canonical_id"] for e in p["items"]]
            cur = p["next_cursor"] or ""
            if not cur:
                break
        assert seen == cids[2:]
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_witness_downgrade_after_floor_refused(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        assert reg.write_purge_witness(
            str(ext / "w.json"), attestor="operator")["ok"]
        rec = json.loads((ext / "w.json").read_text())
        reg.close()
        # Strip store_id, recompute unkeyed hash as /1.
        body = {"schema": "nomorals-purge-witness/1",
                "purged_fps": rec["purged_fps"],
                "primary_fp": rec["primary_fp"],
                "at": rec["at"]}
        legacy = dict(body)
        legacy["witness_hash"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        (ext / "w.json").write_text(json.dumps(legacy))
        os.environ[WENV] = str(ext / "w.json")
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["witness"][
            "alarm"] == "purge_witness_downgrade", st
        assert st["blocked"] == ""
        imp = reg.import_purge_witness(
            path=str(ext / "w.json"),
            attestor="operator", confirm=True)
        assert imp["error"] == "purge_witness_downgrade"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)
