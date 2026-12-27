"""Witness binding of lineage checkpoint hash (schema /4)."""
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


def _chain(current, depth=32):
    ids = ["mrs_" + f"{i:032x}" for i in range(depth)]
    ids[-1] = current
    return [{
        "store_id": sid,
        "parent_store_id": ids[i - 1] if i else "",
        "kind": "mint" if i == 0 else "fork",
        "at": 1000.0 + i,
        "by": "system" if i == 0 else "operator"}
        for i, sid in enumerate(ids)]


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


def _compact(reg):
    prev = reg.compact_store_lineage(
        attestor="operator", keep_tail=8)
    assert prev["ok"], prev
    out = reg.compact_store_lineage(
        attestor="operator", confirm=True, keep_tail=8,
        expected_lineage_hash=prev["lineage_hash"],
        expected_preview_hash=prev["preview_hash"])
    assert out["ok"] and out["compacted"], out
    return out


def test_compact_binds_checkpoint_rollback_alarms(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "registry_store_id")
        rec = reg.purge_witness_record()["witness"]
        assert rec["schema"] == "nomorals-purge-witness/4"
        assert rec["lineage_checkpoint_hash"] == ""
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        assert _meta(tmp_path, "witness_min_schema") == "4"
        reg.close()
        chain = _chain(sid)
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(chain))
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        # Seeded chain differs from bound tail: alarm
        # until attested rebind (tail binding).
        assert _wit(reg)["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        assert _rebind(reg, wpath)["ok"]
        assert _wit(reg)["witness_checkpoint_bound"] is True
        assert _wit(reg)["witness_tail_bound"] is True
        out = _compact(reg)
        # Compact auto-refreshed the configured witness.
        assert out["witness_binding_owed_after"] is False, out
        landed = json.loads(wpath.read_text())
        assert landed["lineage_checkpoint_hash"] == \
            out["checkpoint_hash"] != ""
        wit = _wit(reg)
        assert wit["witness_checkpoint_bound"] is True
        assert wit["lineage_checkpoint_witness_owed"] is False
        assert wit["alarm"] == ""
        reg.close()
        # Quiet reboot.
        reg = _reg(tmp_path)
        assert _wit(reg)["alarm"] == ""
        reg.close()
        # Full rollback to pre-compaction lineage: the
        # external witness still binds the checkpoint.
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(chain))
        _set_meta(tmp_path,
                  "registry_store_lineage_compaction", None)
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["alarm"] == \
            "purge_witness_lineage_tail_mismatch", wit
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        # fps still merged (same-store purge evidence).
        assert st["purge_tombstone"][
            "purged_salt_count"] >= 1
        # Ack must not launder lineage evidence.
        ack = reg.acknowledge_purge_tombstone(
            attestor="operator", confirm=True)
        assert ack["ok"], ack
        assert _wit(reg)["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        # Purge auto-write refuses via preflight.
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"] is False, out
        # Blind rebind refuses; bound rebind is the exit.
        blind = reg.write_purge_witness(
            str(wpath), attestor="operator")
        assert blind["error"] in (
            "checkpoint_rebind_binding_required",
            "witness_evidence_would_drop"), blind
        out = _rebind(reg, wpath)
        assert out["ok"] and out["checkpoint_rebound"], out
        assert _wit(reg)["alarm"] == ""
        landed = json.loads(wpath.read_text())
        assert landed["lineage_checkpoint_hash"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_v2_unbound_then_downgrade_after_floor3(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        from nomorals.community.member_registry import (
            _witness_hash)
        reg = _purged(tmp_path)
        rec = reg.purge_witness_record()["witness"]
        v2 = {k: rec[k] for k in (
            "purged_fps", "primary_fp", "at", "store_id")}
        v2["schema"] = "nomorals-purge-witness/2"
        v2["witness_hash"] = _witness_hash(
            v2["purged_fps"], v2["primary_fp"], v2["at"],
            v2["store_id"], v2["schema"])
        ext.mkdir(parents=True, exist_ok=True)
        wpath = ext / "w.json"
        wpath.write_text(json.dumps(v2))
        reg.close()
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["alarm"] == "", wit
        assert wit["owed"] == \
            "purge_witness_checkpoint_unbound", wit
        # Refresh mints /4 and raises the floor.
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        assert json.loads(wpath.read_text())["schema"] == \
            "nomorals-purge-witness/4"
        reg.close()
        # Strip checkpoint + recompute as /2: downgrade,
        # merges nothing, non-blocking.
        wpath.write_text(json.dumps(v2))
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["alarm"] == "purge_witness_downgrade", wit
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        # Import of the downgrade refuses un-attested.
        imp = reg.import_purge_witness(
            path=str(wpath), attestor="operator",
            confirm=True)
        assert imp["error"] == "purge_witness_downgrade"
        # Attested bound write rebinds /4.
        assert _rebind(reg, wpath)["ok"]
        assert _wit(reg)["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_checkpoint_stale_owed_then_refresh(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "registry_store_id")
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        reg.close()
        # Compact with no witness configured/loaded.
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(_chain(sid)))
        reg = _reg(tmp_path)
        out = _compact(reg)
        assert out["witness_owed"] == \
            "lineage_checkpoint_witness_owed", out
        assert _wit(reg)[
            "lineage_checkpoint_witness_owed"] is True
        reg.close()
        # Witness minted pre-compaction binds the old
        # tail: mismatch alarm (stronger than stale),
        # attested rebind is the exit.
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["alarm"] == \
            "purge_witness_lineage_tail_mismatch", wit
        assert _rebind(reg, wpath)["ok"]
        assert _wit(reg)["witness_checkpoint_bound"] is True
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_inconsistent_pair_refuses_mint_repair_exit(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "registry_store_id")
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        reg.close()
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(_chain(sid)))
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        assert _rebind(reg, wpath)["ok"]
        _compact(reg)
        reg.close()
        # Orphan the compaction record (lineage reseeded
        # by hand): mint refuses, witness alarms.
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps([{
                      "store_id": sid,
                      "parent_store_id": "",
                      "kind": "origin_unknown",
                      "at": 3000.0, "by": "operator"}]))
        reg = _reg(tmp_path)
        assert _wit(reg)["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        assert _wit(reg)[
            "lineage_checkpoint_consistent"] is False
        out = reg.purge_witness_record()
        assert out["error"] == \
            "lineage_checkpoint_inconsistent", out
        # Repair lineage clears the orphan (hash
        # quarantined); mismatch remains until rebind.
        prev = reg.repair_store_lineage(
            attestor="operator")
        assert prev["ok"], prev
        out = reg.repair_store_lineage(
            attestor="operator", confirm=True,
            expected_lineage_hash=prev["lineage_hash"],
            expected_compaction_hash=prev[
                "compaction_hash"])
        assert out["ok"], out
        assert _meta(tmp_path,
                     "registry_store_lineage_compaction") \
            is None
        assert _wit(reg)["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        assert _rebind(reg, wpath)["ok"]
        assert _wit(reg)["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_import_mismatch_and_compact_refusal(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "registry_store_id")
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        reg.close()
        chain = _chain(sid)
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(chain))
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        assert _rebind(reg, wpath)["ok"]
        _compact(reg)
        bound = wpath.read_text()
        reg.close()
        # Roll back DB, import the bound witness:
        # preview names mismatch, alarm arms on confirm.
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(chain))
        _set_meta(tmp_path,
                  "registry_store_lineage_compaction", None)
        os.environ.pop(WENV, None)
        reg = _reg(tmp_path)
        prev = reg.import_purge_witness(
            path=str(wpath), attestor="operator")
        assert prev["checkpoint_state"] == "mismatch", prev
        out = reg.import_purge_witness(
            path=str(wpath), attestor="operator",
            confirm=True,
            expected_witness_hash=prev["witness_hash"])
        assert out["ok"], out
        assert _wit(reg)["alarm"] == \
            "purge_witness_lineage_tail_mismatch"
        # Compacting over disputed checkpoint refuses.
        prev = reg.compact_store_lineage(
            attestor="operator", keep_tail=8)
        assert prev["witness_checkpoint_mismatch"] is True
        out = reg.compact_store_lineage(
            attestor="operator", confirm=True, keep_tail=8,
            expected_lineage_hash=prev["lineage_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert out["error"] == \
            "purge_witness_lineage_tail_mismatch", out
        assert bound == wpath.read_text()
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_malformed_salvage_checkpoint_ack(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "registry_store_id")
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        reg.close()
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(_chain(sid)))
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        assert _rebind(reg, wpath)["ok"]
        _compact(reg)
        landed = json.loads(wpath.read_text())
        ckpt = landed["lineage_checkpoint_hash"]
        reg.close()
        # Torn /3 naming a foreign checkpoint: salvage
        # names it, supersede needs the foreign ack.
        torn = dict(landed)
        torn["lineage_checkpoint_hash"] = "ab" * 32
        wpath.write_text(json.dumps(torn))
        reg = _reg(tmp_path)
        assert _wit(reg)["alarm"] == \
            "purge_witness_malformed"
        prev = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator")
        assert prev["salvaged_checkpoint_hash"] == "ab" * 32
        assert prev["checkpoint_would_drop"] is True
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
            "lineage_checkpoint_hash"] == ckpt
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_fork_keeps_floor_and_checkpoint(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "registry_store_id")
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        reg.close()
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(_chain(sid)))
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        assert _rebind(reg, wpath)["ok"]
        out = _compact(reg)
        ckpt = out["checkpoint_hash"]
        parent_hash = json.loads(
            wpath.read_text())["witness_hash"]
        fork = reg.fork_store_identity(
            attestor="operator", confirm=True,
            expected_store_id=sid)
        assert fork["ok"] and fork["forked"], fork
        # Floor never lowers across fork persist.
        assert _meta(tmp_path, "witness_min_schema") == "4"
        wit = _wit(reg)
        assert wit["alarm"] == \
            "purge_witness_store_mismatch", wit
        assert wit["lineage_checkpoint_hash"] == ckpt
        # Re-mint under the fork binds the same checkpoint.
        out = reg.write_purge_witness(
            str(wpath), attestor="operator",
            expected_existing_witness_hash=parent_hash,
            expected_current_checkpoint_hash=ckpt,
            expected_current_lineage_tail_hash=_wit(
                reg)["lineage_tail_hash"])
        assert out["ok"], out
        landed = json.loads(wpath.read_text())
        assert landed["store_id"] == fork["new_store_id"]
        assert landed["lineage_checkpoint_hash"] == ckpt
        assert _wit(reg)["witness_checkpoint_bound"] is True
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_empty_checkpoint_replay_after_bound_alarms(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "registry_store_id")
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        pre_compact = wpath.read_text()
        reg.close()
        _set_meta(tmp_path, "registry_store_lineage",
                  json.dumps(_chain(sid)))
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        assert _rebind(reg, wpath)["ok"]
        _compact(reg)
        assert _wit(reg)[
            "witness_bound_checkpoint_hash"]
        reg.close()
        # Replay the saved pre-compaction '' witness:
        # bound-ever persisted, so this is mismatch,
        # not stale.
        wpath.write_text(pre_compact)
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["alarm"] == \
            "purge_witness_lineage_tail_mismatch", wit
        assert wit["witness_floor"] == 4
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_foreign_import_does_not_raise_floor(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        from nomorals.community.member_registry import (
            _witness_hash)
        reg = _purged(tmp_path)
        rec = reg.purge_witness_record()["witness"]
        foreign = dict(rec)
        foreign["store_id"] = "mrs_" + "f" * 32
        foreign["witness_hash"] = _witness_hash(
            foreign["purged_fps"], foreign["primary_fp"],
            foreign["at"], foreign["store_id"],
            foreign["schema"],
            foreign["lineage_checkpoint_hash"],
            foreign["lineage_tail_hash"])
        ext.mkdir(parents=True, exist_ok=True)
        wpath = ext / "foreign.json"
        wpath.write_text(json.dumps(foreign))
        # Drop local floor to 2 as if only /2 seen.
        _set_meta(tmp_path, "witness_min_schema", "2")
        reg.close()
        reg = _reg(tmp_path)
        prev = reg.import_purge_witness(
            path=str(wpath), attestor="operator",
            allow_store_mismatch=True)
        assert prev["ok"], prev
        out = reg.import_purge_witness(
            path=str(wpath), attestor="operator",
            confirm=True, allow_store_mismatch=True,
            expected_witness_hash=foreign["witness_hash"])
        assert out["ok"], out
        assert _meta(tmp_path, "witness_min_schema") == "2"
        tomb = json.loads(_meta(
            tmp_path, "legacy_salt_purge"))
        assert tomb["witness_imported_checkpoint_hash"] \
            == foreign["lineage_checkpoint_hash"]
        assert tomb[
            "witness_imported_lineage_tail_hash"] \
            == foreign["lineage_tail_hash"]
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_ack_does_not_union_downgrade_fps(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        from nomorals.community.member_registry import (
            _witness_hash)
        reg = _purged(tmp_path)
        rec = reg.purge_witness_record()["witness"]
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        local_fps = set(rec["purged_fps"])
        reg.close()
        # Downgrade /2 carrying an extra attacker fp.
        v2 = {k: rec[k] for k in (
            "primary_fp", "at", "store_id")}
        v2["schema"] = "nomorals-purge-witness/2"
        v2["purged_fps"] = sorted(
            local_fps | {"e" * 16})
        v2["witness_hash"] = _witness_hash(
            v2["purged_fps"], v2["primary_fp"], v2["at"],
            v2["store_id"], v2["schema"])
        wpath.write_text(json.dumps(v2))
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        assert _wit(reg)["alarm"] == \
            "purge_witness_downgrade"
        ack = reg.acknowledge_purge_tombstone(
            attestor="operator", confirm=True)
        assert ack["ok"], ack
        tomb = json.loads(_meta(
            tmp_path, "legacy_salt_purge"))
        assert "e" * 16 not in tomb["purged_fps"]
        assert tomb["witness_min_schema"] == 4
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_cleanup_refuses_checkpoint_residue(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        import hashlib
        import time
        reg = _purged(tmp_path)
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        rec = json.loads(wpath.read_text())
        # Stale temp carrying a foreign checkpoint.
        temp_rec = dict(rec)
        temp_rec["lineage_checkpoint_hash"] = "cd" * 32
        from nomorals.community.member_registry import (
            _witness_hash)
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
