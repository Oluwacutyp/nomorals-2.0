"""Lineage cap compaction + witness temp residue naming
+ malformed-witness supersede door."""
import hashlib
import json
import os
import sqlite3
import time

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


def _chain(current, depth=32):
    ids = ["mrs_" + f"{i:032x}" for i in range(depth)]
    ids[-1] = current
    out = []
    for i, sid in enumerate(ids):
        out.append({
            "store_id": sid,
            "parent_store_id": ids[i - 1] if i else "",
            "kind": "mint" if i == 0 else "fork",
            "at": 1000.0 + i,
            "by": "system" if i == 0 else "operator"})
    return out


def _wit(reg):
    return reg.salt_rotation_status()[
        "purge_tombstone"]["witness"]


def test_compaction_unblocks_cap_fork(tmp_path):
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "reg.db",
                    "registry_store_id")
        reg.close()
        _set_meta(tmp_path, "reg.db",
                  "registry_store_lineage",
                  json.dumps(_chain(sid)))
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["lineage_depth"] == 32
        assert wit["lineage_at_cap"] is True
        out = reg.fork_store_identity(
            attestor="operator", confirm=True,
            expected_store_id=sid)
        assert out["error"] == "lineage_over_cap", out
        assert out["compaction_door"] == \
            "compact_store_lineage"
        prev = reg.compact_store_lineage(
            attestor="operator", keep_tail=8)
        assert prev["ok"] and prev["dry_run"], prev
        assert prev["folded_count"] == 24
        assert prev["new_depth"] == 9
        bad = reg.compact_store_lineage(
            attestor="operator", confirm=True,
            keep_tail=8)
        assert bad["error"] == "lineage_hash_mismatch"
        out = reg.compact_store_lineage(
            attestor="operator", confirm=True,
            keep_tail=8,
            expected_lineage_hash=prev["lineage_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert out["ok"] and out["compacted"], out
        wit = _wit(reg)
        assert wit["lineage_depth"] == 9
        assert wit["lineage_compacted_count"] == 24
        assert wit["lineage_compactions"] == 1
        assert wit["lineage_at_cap"] is False
        lineage = json.loads(_meta(
            tmp_path, "reg.db",
            "registry_store_lineage"))
        assert lineage[0]["kind"] == "checkpoint"
        assert lineage[0]["parent_store_id"] == ""
        assert lineage[-1]["store_id"] == sid
        # Fork now works; lineage survives reboot.
        out = reg.fork_store_identity(
            attestor="operator", confirm=True,
            expected_store_id=sid)
        assert out["ok"] and out["forked"], out
        reg.close()
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["lineage_depth"] == 10
        assert wit["lineage_malformed"] is False
        assert wit["lineage_compacted_count"] == 24
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_compaction_guards_and_folded_adopt(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        sid = _meta(tmp_path, "reg.db",
                    "registry_store_id")
        # Small lineage: not needed; bad keep_tail.
        out = reg.compact_store_lineage(
            attestor="operator")
        assert out["error"] == \
            "lineage_compaction_not_needed", out
        out = reg.compact_store_lineage(
            attestor="operator", keep_tail=0)
        assert out["error"] == "keep_tail_invalid"
        out = reg.compact_store_lineage(
            attestor="nobody", keep_tail=8)
        assert out["error"] == "attestor_not_allowlisted"
        reg.close()
        chain = _chain(sid)
        folded_id = chain[3]["store_id"]
        _set_meta(tmp_path, "reg.db",
                  "registry_store_lineage",
                  json.dumps(chain))
        reg = _reg(tmp_path)
        prev = reg.compact_store_lineage(
            attestor="operator", keep_tail=8)
        # Lineage moves after preview: confirm refuses.
        _set_meta(tmp_path, "reg.db",
                  "registry_store_lineage",
                  json.dumps(_chain(sid, 31)))
        bad = reg.compact_store_lineage(
            attestor="operator", confirm=True,
            keep_tail=8,
            expected_lineage_hash=prev["lineage_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert bad["error"] == "lineage_hash_mismatch"
        reg.close()
        _set_meta(tmp_path, "reg.db",
                  "registry_store_lineage",
                  json.dumps(chain))
        reg = _reg(tmp_path)
        prev = reg.compact_store_lineage(
            attestor="operator", keep_tail=8)
        out = reg.compact_store_lineage(
            attestor="operator", confirm=True,
            keep_tail=8,
            expected_lineage_hash=prev["lineage_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert out["ok"], out
        # Below threshold now: refused.
        out_small = reg.compact_store_lineage(
            attestor="operator", keep_tail=2)
        assert out_small["error"] == \
            "lineage_compaction_not_needed"
        # Regrow to cap (checkpoint head + forks) and
        # compact again: cumulative + chained.
        reg.close()
        lineage_now = json.loads(_meta(
            tmp_path, "reg.db",
            "registry_store_lineage"))
        head = lineage_now[0]
        ids = [head["store_id"]] + [
            "mrs_" + f"{100+i:032x}" for i in range(30)]
        ids.append(sid)
        chain2 = [head]
        for i, x in enumerate(ids[1:], 1):
            chain2.append({
                "store_id": x,
                "parent_store_id": ids[i-1],
                "kind": "fork", "at": 2000.0 + i,
                "by": "operator"})
        _set_meta(tmp_path, "reg.db",
                  "registry_store_lineage",
                  json.dumps(chain2))
        reg = _reg(tmp_path)
        prev2 = reg.compact_store_lineage(
            attestor="operator", keep_tail=2)
        assert prev2["ok"], prev2
        out2 = reg.compact_store_lineage(
            attestor="operator", confirm=True,
            keep_tail=2,
            expected_lineage_hash=prev2["lineage_hash"],
            expected_preview_hash=prev2["preview_hash"])
        assert out2["ok"], out2
        wit = _wit(reg)
        assert wit["lineage_depth"] == 3
        assert wit["lineage_compactions"] == 2
        assert wit["lineage_total_depth"] >= 32
        assert wit["lineage_origin_kind"] == "mint"
        assert wit["lineage_compacted_count"] >= 24
        rec = reg.purge_witness_record()["witness"]
        reg.close()
        # Folded id cannot re-enter via adopt even with
        # lineage malformed (compaction fps retained).
        from nomorals.community.member_registry import (
            _witness_hash)
        forged = dict(rec)
        forged["store_id"] = folded_id
        forged["witness_hash"] = _witness_hash(
            forged["purged_fps"], forged["primary_fp"],
            forged["at"], folded_id, forged["schema"],
            forged.get("lineage_checkpoint_hash", ""),
            forged.get("lineage_tail_hash", ""))
        ext.mkdir(parents=True, exist_ok=True)
        wpath = ext / "folded.json"
        wpath.write_text(json.dumps(forged))
        _set_meta(tmp_path, "reg.db",
                  "registry_store_id", "broken!!")
        _set_meta(tmp_path, "reg.db",
                  "registry_store_lineage", "junk")
        reg = _reg(tmp_path)
        aprev = reg.repair_store_id(
            attestor="operator",
            adopt_witness_path=str(wpath))
        assert aprev["ok"], aprev
        out = reg.repair_store_id(
            attestor="operator", confirm=True,
            expected_malformed_hash=aprev[
                "malformed_hash"],
            adopt_witness_path=str(wpath),
            expected_witness_hash=forged["witness_hash"],
            expected_preview_hash=aprev["preview_hash"])
        assert out["error"] == \
            "store_id_already_in_lineage", out
        reg.close()
        # Mid-chain checkpoint is malformed.
        bad_chain = _chain(sid, 4)
        bad_chain[2]["kind"] = "checkpoint"
        bad_chain[2]["parent_store_id"] = ""
        _set_meta(tmp_path, "reg.db",
                  "registry_store_id", sid)
        _set_meta(tmp_path, "reg.db",
                  "registry_store_lineage",
                  json.dumps(bad_chain))
        reg = _reg(tmp_path)
        assert _wit(reg)["lineage_malformed"] is True
        out = reg.compact_store_lineage(
            attestor="operator")
        assert out["error"] == "store_lineage_malformed"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_temp_residue_named_not_deleted(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        wpath = ext / "w.json"
        out = reg.write_purge_witness(
            str(wpath), attestor="operator")
        assert out["ok"], out
        assert out["temp_residue"]["count"] == 0
        reg.close()
        # Crash residue: legacy + target-bound + symlink.
        old = time.time() - 7200
        legacy = ext / (".witness-" + "a" * 16 + ".tmp")
        legacy.write_text("partial")
        os.utime(legacy, (old, old))
        import hashlib as _h
        tfp = _h.sha256(str(
            (ext.resolve() / "w.json")).encode()
            ).hexdigest()[:16]
        bound = ext / (".witness-" + tfp
                       + "-" + "c" * 16 + ".tmp")
        bound.write_text("partial2")
        os.utime(bound, (old, old))
        link = ext / (".witness-" + "d" * 16 + ".tmp")
        link.symlink_to(wpath)
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        residue = _wit(reg)["temp_residue"]
        assert residue["count"] == 1, residue
        assert residue["legacy_unattributed_count"] == 2
        assert residue["stale_count"] == 1, residue
        assert residue["owed"] == \
            "witness_temp_residue_stale"
        assert residue["oldest_age_s"] >= 7000
        # Named, never auto-deleted.
        assert legacy.exists() and bound.exists()
        assert link.is_symlink()
        # Attested cleanup: only target-bound stale.
        prev = reg.cleanup_witness_temp_residue(
            str(wpath), attestor="operator")
        assert prev["ok"] and len(
            prev["candidates"]) == 1, prev
        bad = reg.cleanup_witness_temp_residue(
            str(wpath), attestor="operator",
            confirm=True)
        assert bad["error"] == "list_hash_mismatch"
        out = reg.cleanup_witness_temp_residue(
            str(wpath), attestor="operator",
            confirm=True,
            expected_list_hash=prev["list_hash"])
        assert out["ok"] and out["deleted"] == [
            bound.name], out
        assert not bound.exists()
        assert legacy.exists() and link.is_symlink()
        assert wpath.exists()
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_malformed_witness_supersede(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        orig = json.loads(wpath.read_text())
        reg.close()
        torn = b'{"schema": "nomorals-purge-witness/2", "pur'
        wpath.write_bytes(torn)
        os.environ[WENV] = str(wpath)
        reg = _reg(tmp_path)
        wit = _wit(reg)
        assert wit["alarm"] == "purge_witness_malformed"
        # Plain write names hash + door, refuses.
        out = reg.write_purge_witness(
            str(wpath), attestor="operator")
        assert out["error"] == "purge_witness_malformed"
        assert out["malformed_hash"] == hashlib.sha256(
            torn).hexdigest()
        assert out["supersede_door"] == \
            "supersede_malformed_purge_witness"
        assert wpath.read_bytes() == torn
        prev = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator")
        assert prev["ok"] and prev["dry_run"], prev
        assert prev["evidence_loss_possible"] is True
        bad = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator",
            confirm=True)
        assert bad["error"] == "malformed_hash_mismatch"
        out = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator",
            confirm=True,
            expected_malformed_hash=prev[
                "malformed_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert out["ok"] and out["superseded"], out
        landed = json.loads(wpath.read_text())
        assert landed["store_id"] == orig["store_id"]
        assert landed["purged_fps"] == orig["purged_fps"]
        quarantine = ext / prev["quarantine_name"]
        assert quarantine.read_bytes() == torn
        assert oct(quarantine.stat().st_mode)[-3:] == "600"
        wit = _wit(reg)
        assert wit["alarm"] == "", wit
        assert wit["store_bound"] is True
        rec = json.loads(_meta(
            tmp_path, "reg.db",
            "registry_witness_malformed_supersede"))
        assert rec["malformed_hash"] == prev[
            "malformed_hash"]
        # Valid witness refuses this door.
        out = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator")
        assert out["error"] == "witness_not_malformed"
        reg.close()
        # Swap after preview refuses.
        wpath.write_bytes(b"torn-again")
        reg = _reg(tmp_path)
        prev = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator")
        wpath.write_bytes(b"swapped-bytes")
        out = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator",
            confirm=True,
            expected_malformed_hash=prev[
                "malformed_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert out["error"] == "malformed_hash_mismatch"
        assert wpath.read_bytes() == b"swapped-bytes"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_malformed_supersede_guards(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        ext.mkdir(parents=True, exist_ok=True)
        out = reg.supersede_malformed_purge_witness(
            str(ext / "absent.json"), attestor="operator")
        assert out["error"] == "purge_witness_missing"
        inside = tmp_path / "inside.json"
        inside.write_bytes(b"torn")
        out = reg.supersede_malformed_purge_witness(
            str(inside), attestor="operator")
        assert out["error"] == "witness_must_be_external"
        target = ext / "real.json"
        target.write_bytes(b"torn")
        link = ext / "link.json"
        link.symlink_to(target)
        out = reg.supersede_malformed_purge_witness(
            str(link), attestor="operator")
        assert out["error"] == "witness_path_symlink"
        big = ext / "big.json"
        big.write_bytes(b"x" * 1048577)
        out = reg.supersede_malformed_purge_witness(
            str(big), attestor="operator")
        assert out["error"] == \
            "witness_malformed_too_large", out
        # Quarantine collision with different bytes.
        prev = reg.supersede_malformed_purge_witness(
            str(target), attestor="operator")
        assert prev["ok"], prev
        (ext / prev["quarantine_name"]).write_bytes(
            b"different")
        out = reg.supersede_malformed_purge_witness(
            str(target), attestor="operator",
            confirm=True,
            expected_malformed_hash=prev[
                "malformed_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert out["error"] == \
            "quarantine_exists_different", out
        assert target.read_bytes() == b"torn"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_malformed_salvage_and_quarantine_clear(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        ext.mkdir(parents=True, exist_ok=True)
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        orig = json.loads(wpath.read_text())
        # Hash-mismatch shape salvaging an extra fp.
        forged = dict(orig)
        forged["purged_fps"] = sorted(
            orig["purged_fps"] + ["f" * 16])
        wpath.write_text(json.dumps(forged))
        prev = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator")
        assert prev["ok"], prev
        assert prev["classification"] == \
            "hash_mismatch_or_invalid_shape"
        assert prev["fps_would_drop"] == ["f" * 16]
        out = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator",
            confirm=True,
            expected_malformed_hash=prev[
                "malformed_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert out["error"] == "witness_fps_would_drop"
        out = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator",
            confirm=True,
            expected_malformed_hash=prev[
                "malformed_hash"],
            expected_preview_hash=prev["preview_hash"],
            acknowledge_fps_drop=True)
        assert out["error"] == \
            "malformed_foreign_or_future_ack_required"
        out = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator",
            confirm=True,
            expected_malformed_hash=prev[
                "malformed_hash"],
            expected_preview_hash=prev["preview_hash"],
            acknowledge_fps_drop=True,
            acknowledge_foreign_or_future=True)
        assert out["ok"], out
        assert (ext / prev["quarantine_name"]).exists()
        # Unknown schema needs ack; quarantine-clear
        # leaves path absent with bytes preserved.
        wpath.write_text(json.dumps(
            {"schema": "future/9", "x": 1}))
        prev = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator",
            quarantine_clear=True)
        assert prev["classification"] == "unknown_schema"
        out = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator",
            confirm=True, quarantine_clear=True,
            expected_malformed_hash=prev[
                "malformed_hash"],
            expected_preview_hash=prev["preview_hash"])
        assert out["error"] == \
            "malformed_foreign_or_future_ack_required"
        out = reg.supersede_malformed_purge_witness(
            str(wpath), attestor="operator",
            confirm=True, quarantine_clear=True,
            expected_malformed_hash=prev[
                "malformed_hash"],
            expected_preview_hash=prev["preview_hash"],
            acknowledge_foreign_or_future=True)
        assert out["ok"] and out["cleared"], out
        assert not wpath.exists()
        assert (ext / prev["quarantine_name"]).exists()
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_cleanup_skips_live_and_foreign_residue(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg = _purged(tmp_path)
        wpath = ext / "w.json"
        assert reg.write_purge_witness(
            str(wpath), attestor="operator")["ok"]
        tfp = hashlib.sha256(str(
            ext.resolve() / "w.json").encode()
            ).hexdigest()[:16]
        old = time.time() - 7200
        live = ext / (".witness-" + tfp + "-"
                      + "a" * 16 + ".tmp")
        live.write_text("partial")
        os.utime(live, (old, old))
        foreign = ext / (".witness-" + tfp + "-"
                         + "b" * 16 + ".tmp")
        rec = json.loads(wpath.read_text())
        rec["purged_fps"] = sorted(
            rec["purged_fps"] + ["e" * 16])
        from nomorals.community.member_registry import (
            _witness_hash)
        rec["witness_hash"] = _witness_hash(
            rec["purged_fps"], rec["primary_fp"],
            rec["at"], rec["store_id"], rec["schema"],
            rec.get("lineage_checkpoint_hash", ""),
            rec.get("lineage_tail_hash", ""))
        foreign.write_text(json.dumps(rec))
        os.utime(foreign, (old, old))
        import fcntl
        fd = os.open(str(live), os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            prev = reg.cleanup_witness_temp_residue(
                str(wpath), attestor="operator")
            assert prev["ok"], prev
            assert [c["name"] for c in
                    prev["candidates"]] == [live.name]
            assert prev["refused"][0]["error"] == \
                "witness_evidence_would_drop"
            out = reg.cleanup_witness_temp_residue(
                str(wpath), attestor="operator",
                confirm=True,
                expected_list_hash=prev["list_hash"])
            assert out["ok"] and out["deleted"] == []
            assert out["skipped"] == [live.name]
            assert live.exists() and foreign.exists()
        finally:
            os.close(fd)
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)
