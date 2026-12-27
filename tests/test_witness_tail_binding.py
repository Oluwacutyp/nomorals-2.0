"""Witness binding of full lineage tail hash (schema /4)."""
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
    os.environ.pop(ENV, None)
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


def _meta(tmp_path, key, name="reg.db"):
    db = sqlite3.connect(str(tmp_path / name))
    row = db.execute(
        "SELECT value FROM meta WHERE key=?",
        (key,)).fetchone()
    db.close()
    return row[0] if row else None


def _set_meta(tmp_path, key, value, name="reg.db"):
    db = sqlite3.connect(str(tmp_path / name))
    if value is None:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
    else:
        db.execute(
            "INSERT INTO meta(key,value) VALUES(?,?)"
            " ON CONFLICT(key) DO UPDATE SET"
            " value=excluded.value", (key, value))
    db.commit()
    db.close()


def _wit(reg):
    return reg.salt_rotation_status()[
        "purge_tombstone"]["witness"]


def _rebind(reg, wpath):
    existing = json.loads(wpath.read_text())
    wit = _wit(reg)
    return reg.write_purge_witness(
        str(wpath), attestor="operator",
        expected_existing_witness_hash=existing[
            "witness_hash"],
        expected_current_checkpoint_hash=wit[
            "lineage_checkpoint_hash"],
        expected_current_lineage_tail_hash=wit[
            "lineage_tail_hash"])


def test_tail_bound_pre_compaction_rollback_alarms(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "registry_store_id")
        from nomorals.community.member_registry import (
            _lineage_tail_hash)
        _e = {"store_id": "mrs_" + "a" * 32,
              "parent_store_id": "", "kind": "mint",
              "at": -0.0, "by": "system"}
        assert _lineage_tail_hash([_e]) == \
            _lineage_tail_hash([dict(_e, at=0.0)])
        rec = reg.purge_witness_record()["witness"]
        assert rec["schema"] == "nomorals-purge-witness/4"
        assert len(rec["lineage_tail_hash"]) == 64
        assert rec["lineage_checkpoint_hash"] == ""
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        assert _meta(tmp_path, "witness_min_schema") == "4"
        wit = _wit(reg)
        assert wit["witness_tail_bound"] is True
        assert wit["lineage_tail_unbound"] is False
        orig_lineage = _meta(
            tmp_path, "registry_store_lineage")
        reg.close()
        # Quiet reboot.
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        assert _wit(reg)["alarm"] == ""
        reg.close()
        # Tail edit pre-compaction: append a forged fork
        # entry naming the same store via repair kind.
        chain = json.loads(orig_lineage)
        chain.append({
            "store_id": "mrs_" + "a" * 32,
            "parent_store_id": sid, "kind": "fork",
            "at": 9999.0, "by": "operator"})
        # Tail must name current store to parse as ours;
        # instead rewrite last entry kind/at (edit).
        chain = json.loads(orig_lineage)
        chain[-1]["at"] = float(chain[-1]["at"]) + 5000
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(chain))
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["alarm"] == \
            "purge_witness_lineage_tail_mismatch", wit
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        # Ack does not launder; purge preflight refuses.
        ack = reg.acknowledge_purge_tombstone(
            attestor="operator", confirm=True)
        assert ack["ok"], ack
        assert _wit(reg)["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"] is False, out
        # Blind rebind refuses; bound rebind exits.
        blind = reg.write_purge_witness(
            str(wpath), attestor="operator")
        assert blind["error"] in (
            "checkpoint_rebind_binding_required",
            "witness_evidence_would_drop"), blind
        out = _rebind(reg, wpath)
        assert out["ok"] and out["lineage_tail_rebound"], out
        assert _wit(reg)["alarm"] == ""
        assert _wit(reg)["witness_tail_bound"] is True
        reg.close()
        # Rollback to the ORIGINAL chain now alarms
        # against the rebound witness.
        _set_meta(tmp_path, "registry_store_lineage",
                  orig_lineage)
        reg = _reg(tmp_path)
        assert _wit(reg)["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        assert _rebind(reg, wpath)["ok"]
        assert _wit(reg)["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_v3_tail_unbound_then_downgrade_after_floor4(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        from nomorals.community.member_registry import (
            _witness_hash)
        reg = _purged(tmp_path)
        rec = reg.purge_witness_record()["witness"]
        v3 = {k: rec[k] for k in (
            "purged_fps", "primary_fp", "at", "store_id",
            "lineage_checkpoint_hash")}
        v3["schema"] = "nomorals-purge-witness/3"
        v3["witness_hash"] = _witness_hash(
            v3["purged_fps"], v3["primary_fp"], v3["at"],
            v3["store_id"], v3["schema"],
            v3["lineage_checkpoint_hash"])
        ext.mkdir(parents=True, exist_ok=True)
        wpath = ext / "w.json"
        wpath.write_text(json.dumps(v3))
        # Drop floor to 3 as if only /3 seen.
        _set_meta(tmp_path, "witness_min_schema", "3")
        reg.close()
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["alarm"] == "", wit
        assert wit["owed"] == \
            "purge_witness_lineage_tail_unbound", wit
        assert wit["lineage_tail_unbound"] is True
        # Attested refresh upgrades to /4, floor 4.
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        landed = json.loads(wpath.read_text())
        assert landed["schema"] == \
            "nomorals-purge-witness/4"
        assert landed["lineage_tail_hash"]
        reg.close()
        # Strip tail + recompute as /3: downgrade,
        # merges nothing, non-blocking.
        wpath.write_text(json.dumps(v3))
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["alarm"] == "purge_witness_downgrade", wit
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        imp = reg.import_purge_witness(
            path=str(wpath), attestor="operator",
            confirm=True)
        assert imp["error"] == "purge_witness_downgrade"
        assert _rebind(reg, wpath)["ok"]
        assert _wit(reg)["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_import_tail_mismatch_and_malformed_salvage(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        landed = json.loads(wpath.read_text())
        orig_lineage = _meta(
            tmp_path, "registry_store_lineage")
        reg.close()
        chain = json.loads(orig_lineage)
        chain[-1]["at"] = float(chain[-1]["at"]) + 7000
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(chain))
        reg = _reg(tmp_path)
        prev = reg.import_purge_witness(
            path=str(wpath), attestor="operator")
        assert prev["tail_state"] == "mismatch", prev
        out = reg.import_purge_witness(
            path=str(wpath), attestor="operator",
            confirm=True,
            expected_witness_hash=prev["witness_hash"])
        assert out["ok"], out
        assert _wit(reg)["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        reg.close()
        # Torn /4 naming a foreign tail: salvage names
        # it, supersede needs the foreign ack.
        torn = dict(landed)
        torn["lineage_tail_hash"] = "ab" * 32
        wpath.write_text(json.dumps(torn))
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        assert _wit(reg)["alarm"] == \
            "purge_witness_malformed"
        prev = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator")
        assert prev["salvaged_tail_hash"] == "ab" * 32
        assert prev["tail_would_drop"] is True
        bad = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator", confirm=True,
            expected_malformed_hash=prev["malformed_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert bad["error"] == \
            "malformed_foreign_or_future_ack_required", bad
        out = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator", confirm=True,
            expected_malformed_hash=prev["malformed_hash"],
            expected_preview_hash=prev["preview_hash"],
            acknowledge_foreign_or_future=True)
        assert out["ok"], out
        assert json.loads(wpath.read_text())[
            "lineage_tail_hash"] == \
            _wit(reg)["lineage_tail_hash"]
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_cleanup_refuses_tail_residue(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        import hashlib
        import time
        from nomorals.community.member_registry import (
            _witness_hash)
        reg = _purged(tmp_path)
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        rec = json.loads(wpath.read_text())
        temp_rec = dict(rec)
        temp_rec["lineage_tail_hash"] = "cd" * 32
        temp_rec["witness_hash"] = _witness_hash(
            temp_rec["purged_fps"],
            temp_rec["primary_fp"], temp_rec["at"],
            temp_rec["store_id"], temp_rec["schema"],
            temp_rec["lineage_checkpoint_hash"],
            temp_rec["lineage_tail_hash"])
        tfp = hashlib.sha256(str(
            (ext.resolve() / "w.json")).encode()
            ).hexdigest()[:16]
        residue = ext / (
            ".witness-" + tfp + "-" + "a" * 16 + ".tmp")
        residue.write_text(json.dumps(temp_rec))
        old = time.time() - 7200
        os.utime(residue, (old, old))
        prev = reg.cleanup_witness_temp_residue(
            str(wpath), attestor="operator")
        assert prev["ok"], prev
        assert prev["candidates"] == [], prev
        assert prev["refused"][0]["error"] == \
            "witness_evidence_would_drop"
        assert residue.exists()
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)
