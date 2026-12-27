"""Witness temp-rename supersede + malformed store_id
repair + clone lineage."""
import hashlib
import json
import os
import shutil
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


def _meta(tmp_path, name, key):
    db = sqlite3.connect(str(tmp_path / name))
    row = db.execute(
        "SELECT value FROM meta WHERE key=?",
        (key,)).fetchone()
    db.close()
    return row[0] if row else None


def _set_meta(tmp_path, name, key, value):
    db = sqlite3.connect(str(tmp_path / name))
    db.execute(
        "INSERT INTO meta(key,value) VALUES(?,?)"
        " ON CONFLICT(key) DO UPDATE SET"
        " value=excluded.value", (key, value))
    db.commit()
    db.close()


def test_temp_rename_supersede_and_no_clobber(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        wpath = ext / "w.json"
        out = reg.write_purge_witness(
            str(wpath), attestor="operator")
        assert out["ok"] and out["written"], out
        assert oct(wpath.stat().st_mode)[-3:] == "600"
        # No temp litter.
        assert [p.name for p in ext.iterdir()] == ["w.json"]
        first = json.loads(wpath.read_text())
        # Racing different record: no-clobber link path
        # refuses and leaves it byte-identical.
        reg2_dir = tmp_path / "other"
        reg2_dir.mkdir()
        reg2 = _purged(reg2_dir)
        before = wpath.read_bytes()
        out2 = reg2.write_purge_witness(
            str(wpath), attestor="operator")
        assert not out2["ok"], out2
        assert wpath.read_bytes() == before
        assert [p.name for p in ext.iterdir()] == ["w.json"]
        reg2.close()
        # Supersede own loaded record after a second
        # purge cycle changes primary: rotate again.
        reg.close()
        os.environ[WENV] = str(wpath)
        os.environ[ENV] = "ef" * 32
        os.environ["NM_MEMBER_REGISTRY_PHONE_SALT_PREV"] = \
            "cd" * 32
        reg = _reg(tmp_path)
        for i in range(2):
            reg.observe_surface("whatsapp", _jid(i))
        assert reg.salt_rotation_status()[
            "status"] == "complete"
        os.environ.pop(
            "NM_MEMBER_REGISTRY_PHONE_SALT_PREV", None)
        out3 = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out3["ok"], out3
        # Purge auto-superseded via temp+replace.
        second = json.loads(wpath.read_text())
        assert second["witness_hash"] != \
            first["witness_hash"]
        assert second["store_id"] == first["store_id"]
        assert [p.name for p in ext.iterdir()] == ["w.json"]
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(
            "NM_MEMBER_REGISTRY_PHONE_SALT_PREV", None)
        os.environ.pop(WENV, None)


def test_malformed_store_id_repair_mint_and_adopt(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        orig_id = json.loads(
            wpath.read_text())["store_id"]
        whash = json.loads(
            wpath.read_text())["witness_hash"]
        reg.close()
        # Corrupt the stored id (secret-shaped garbage).
        _set_meta(tmp_path, "reg.db",
                  "registry_store_id", "garbage!!secret")
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        wit = st["purge_tombstone"]["witness"]
        assert wit["store_id_malformed"] is True
        assert reg.purge_witness_record()["error"] == \
            "store_id_invalid"
        # Dry-run: hash only, no raw value echoed.
        prev = reg.repair_store_id(attestor="operator")
        assert prev["ok"] and prev["dry_run"], prev
        assert "garbage" not in json.dumps(prev)
        assert prev["malformed_hash"] == hashlib.sha256(
            b"garbage!!secret").hexdigest()
        # Confirm unbound refuses.
        bad = reg.repair_store_id(
            attestor="operator", confirm=True)
        assert bad["error"] == "preview_hash_mismatch"
        # Adopt: fps equal local tombstone, hash-bound.
        aprev = reg.repair_store_id(
            attestor="operator",
            adopt_witness_path=str(wpath))
        assert aprev["ok"] and aprev["mode"] == "adopt"
        out = reg.repair_store_id(
            attestor="operator", confirm=True,
            expected_malformed_hash=prev["malformed_hash"],
            adopt_witness_path=str(wpath),
            expected_witness_hash=whash,
            expected_preview_hash=aprev["preview_hash"])
        assert out["ok"] and out["mode"] == "adopt", out
        assert out["new_store_id"] == orig_id
        assert reg.purge_witness_record()["ok"]
        reg.close()
        # Survives reboot, lineage tail = restored id.
        reg = _reg(tmp_path)
        wit = reg.salt_rotation_status()[
            "purge_tombstone"]["witness"]
        assert "store_id" not in wit and wit["store_id_fp"]
        assert wit["store_id_malformed"] is False
        assert wit["lineage_owed"] == ""
        reg.close()
        # Mint-fresh path + foreign adopt refused.
        _set_meta(tmp_path, "reg.db",
                  "registry_store_id", "broken-again")
        other_dir = tmp_path / "other"
        other_dir.mkdir()
        reg2 = _purged(other_dir)
        w2 = ext / "w2.json"
        assert reg2.write_purge_witness(
            str(w2), attestor="operator")["ok"]
        reg2.close()
        reg = _reg(tmp_path)
        prev = reg.repair_store_id(attestor="operator")
        foreign = reg.repair_store_id(
            attestor="operator", confirm=True,
            expected_malformed_hash=prev["malformed_hash"],
            adopt_witness_path=str(w2),
            expected_witness_hash=json.loads(
                w2.read_text())["witness_hash"])
        # Identical salt history, different purge
        # instant: fps collide, at-binding refuses.
        assert foreign["error"] == "witness_fps_mismatch", foreign
        out = reg.repair_store_id(
            attestor="operator", confirm=True,
            expected_malformed_hash=prev["malformed_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert out["ok"] and out["mode"] == "mint_fresh"
        assert out["new_store_id"].startswith("mrs_")
        assert reg.purge_witness_record()["ok"]
        rec = json.loads(_meta(
            tmp_path, "reg.db",
            "registry_store_id_repair"))
        assert rec["mode"] == "mint_fresh"
        assert "broken" not in json.dumps(rec)
        reg.close()
        # Valid id: repair refuses, names fork door.
        reg = _reg(tmp_path)
        out = reg.repair_store_id(attestor="operator")
        assert out["error"] == "store_id_not_malformed"
        assert out["fork_door"] == "fork_store_identity"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_clone_fork_lineage(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        orig_id = json.loads(
            wpath.read_text())["store_id"]
        reg.close()
        # Clone the DB directory copy (same store_id).
        clone_dir = tmp_path / "clone"
        clone_dir.mkdir()
        for f in tmp_path.iterdir():
            if f.is_file() and f.name.startswith("reg.db"):
                shutil.copy(f, clone_dir / f.name)
        os.environ[WENV] = str(wpath)
        reg = _reg(clone_dir)
        wit = reg.salt_rotation_status()[
            "purge_tombstone"]["witness"]
        # Clone is indistinguishable until it forks:
        # witness still bound.  Fork names it.
        assert "store_id" not in wit and wit["store_id_fp"]
        prev = reg.fork_store_identity(
            attestor="operator")
        assert prev["ok"] and prev["dry_run"], prev
        assert prev["witness_remint_owed_after"] is True
        bad = reg.fork_store_identity(
            attestor="operator", confirm=True)
        assert bad["error"] == "store_id_mismatch"
        out = reg.fork_store_identity(
            attestor="operator", confirm=True,
            expected_store_id=orig_id)
        assert out["ok"] and out["forked"], out
        assert out["parent_store_id"] == orig_id
        assert out["new_store_id"] != orig_id
        wit = reg.salt_rotation_status()[
            "purge_tombstone"]["witness"]
        assert wit["store_id_fp"]
        assert wit["parent_store_id_fp"]
        assert wit["lineage_kind"] == "fork"
        assert wit["alarm"] == \
            "purge_witness_store_mismatch"
        assert wit["owed"] == "purge_witness_remint_owed"
        assert wit["store_bound"] is False
        # Re-mint under forked id supersedes bound by
        # exact existing hash.
        out2 = reg.write_purge_witness(
            str(wpath), attestor="operator",
            expected_existing_witness_hash=json.loads(
                wpath.read_text())["witness_hash"],
            expected_current_checkpoint_hash=wit[
                "lineage_checkpoint_hash"],
            expected_current_lineage_tail_hash=wit[
                "lineage_tail_hash"])
        assert out2["ok"] and out2["superseded"], out2
        assert json.loads(wpath.read_text())[
            "store_id"] == out["new_store_id"]
        reg.close()
        # Lineage survives reboot.
        reg = _reg(clone_dir)
        wit = reg.salt_rotation_status()[
            "purge_tombstone"]["witness"]
        assert wit["parent_store_id_fp"]
        assert wit["lineage_depth"] >= 2
        assert wit["store_bound"] is True
        reg.close()
        # Origin untouched.
        os.environ.pop(WENV, None)
        reg = _reg(tmp_path)
        wit = reg.salt_rotation_status()[
            "purge_tombstone"]["witness"]
        assert "store_id" not in wit and wit["store_id_fp"]
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_lineage_malformed_named(tmp_path):
    try:
        reg = _reg(tmp_path)
        wit = reg.salt_rotation_status()[
            "purge_tombstone"]["witness"]
        assert wit["lineage_kind"] == "mint"
        assert wit["lineage_depth"] == 1
        sid = _meta(tmp_path, "reg.db", "registry_store_id")
        reg.close()
        _set_meta(tmp_path, "reg.db",
                  "registry_store_lineage", "[{\"bad\":1}]")
        reg = _reg(tmp_path)
        wit = reg.salt_rotation_status()[
            "purge_tombstone"]["witness"]
        assert wit["lineage_malformed"] is True
        assert wit["lineage_owed"] == \
            "store_lineage_malformed"
        out = reg.fork_store_identity(
            attestor="operator", confirm=True,
            expected_store_id=sid)
        assert out["error"] == "store_lineage_malformed"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_stale_process_and_lineage_repair(tmp_path):
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "reg.db",
                    "registry_store_id")
        # Simulate another process forking: meta id
        # changes under this process.
        _set_meta(tmp_path, "reg.db",
                  "registry_store_id",
                  "mrs_" + "a" * 32)
        out = reg.fork_store_identity(
            attestor="operator", confirm=True,
            expected_store_id=sid)
        assert out["error"] == \
            "store_identity_stale_restart_required", out
        reg.close()
        # Valid id + malformed lineage: repair door.
        _set_meta(tmp_path, "reg.db",
                  "registry_store_id", sid)
        _set_meta(tmp_path, "reg.db",
                  "registry_store_lineage", "junk")
        reg = _reg(tmp_path)
        prev = reg.repair_store_lineage(
            attestor="operator")
        assert prev["ok"] and prev["malformed"], prev
        out = reg.repair_store_lineage(
            attestor="operator", confirm=True,
            expected_lineage_hash=prev["lineage_hash"])
        assert out["ok"] and out["repaired"], out
        wit = reg.salt_rotation_status()[
            "purge_tombstone"]["witness"]
        assert wit["lineage_kind"] == "origin_unknown"
        assert wit["lineage_malformed"] is False
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)
