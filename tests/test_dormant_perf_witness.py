"""Dormant enrich-page-only + dispositions index +
external purge witness door."""
import json
import os
import sqlite3
import stat

ENV = "NM_MEMBER_REGISTRY_PHONE_SALT"
WENV = "NM_MEMBER_REGISTRY_PURGE_WITNESS_PATH"


def _reg(tmp_path, name="reg.db"):
    from nomorals.community.member_registry import (
        MemberRegistry)
    return MemberRegistry(path=str(tmp_path / name))


def _jid(i):
    return f"23480123{i:05d}@s.whatsapp.net"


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


def test_dormant_page_only_enrichment(tmp_path):
    try:
        reg, cids = _pending(tmp_path, 30)
        assert reg.salt_rotation_status()[
            "status"] == "pending"
        # First read rebuilds the maintained counter
        # (O(candidates), named); traced read is the
        # clean maintained-counter path.
        warm = reg.dormant_phone_candidates(limit=5)
        assert warm["total_source"] == "rebuilt"
        queries = []
        reg._db.set_trace_callback(queries.append)
        page = reg.dormant_phone_candidates(limit=5)
        reg._db.set_trace_callback(None)
        assert page["ok"] and page["total"] == 30
        assert page["total_source"] == \
            "maintained_counter"
        assert [e["canonical_id"]
                for e in page["items"]] == cids[:5]
        assert page["next_cursor"]
        for e in page["items"]:
            assert e["rows"] >= 1 and e["sources"]
            assert e["present_memberships"] == 1
            assert e["opted_out"] is False
            assert "last_surface_seen_at" in e
        # Enrichment is batched/page-scoped: total query
        # count is O(1) in candidate count, not O(n).
        assert len(queries) <= 12, queries
        # No per-candidate canonical literal fan-out.
        assert not any(
            q.count("m_") > 10 for q in queries), queries
        # Cursor walk covers all, stable order, no dupes.
        seen, cur = [], ""
        while True:
            p = reg.dormant_phone_candidates(
                limit=7, cursor=cur)
            assert p["ok"] and p["total"] == 30
            seen += [e["canonical_id"] for e in p["items"]]
            cur = p["next_cursor"] or ""
            if not cur:
                break
        assert seen == cids
        # Offset page agrees with cursor order.
        p2 = reg.dormant_phone_candidates(
            limit=5, offset=25)
        assert [e["canonical_id"]
                for e in p2["items"]] == cids[25:]
        assert p2["next_offset"] is None
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_dormant_shared_rep_global_from_page(tmp_path):
    try:
        reg, cids = _pending(tmp_path, 10)
        # Force a shared rep between a page canonical and
        # a non-page canonical.
        row = reg._db.execute(
            "SELECT phone_hmac, phone_salt_fp FROM"
            " identities WHERE canonical_id=?",
            (cids[0],)).fetchone()
        reg._db.execute(
            "UPDATE identities SET phone_hmac=?,"
            " phone_salt_fp=? WHERE canonical_id=?",
            (row[0], row[1], cids[9]))
        reg._db.commit()
        page = reg.dormant_phone_candidates(limit=3)
        first = page["items"][0]
        assert first["canonical_id"] == cids[0]
        assert first["shared_rep"] is True
        reg.close()
    finally:
        os.environ.pop(ENV, None)


def test_dispositions_indexes_exist_and_used(tmp_path):
    reg = _reg(tmp_path)
    names = {r[0] for r in reg._db.execute(
        "SELECT name FROM sqlite_master WHERE"
        " type='index'")}
    assert "idx_dispositions_at" in names
    assert "idx_dispositions_filter_at" in names
    assert "idx_optouts_canonical" in names
    assert "idx_history_canonical" in names
    assert "idx_memberships_canonical" in names
    for i in range(50):
        reg._db.execute(
            "INSERT INTO identity_dispositions"
            "(canonical_id, disposition, at)"
            " VALUES(?,?,?)",
            (f"m_{i:04d}", "orphaned_retained", float(i)))
    reg._db.commit()
    # EXPLAIN the door's ACTUAL emitted SQL (trace
    # capture), filter+cursor and count variants.
    queries = []
    reg._db.set_trace_callback(queries.append)
    page0 = reg.identity_dispositions_page(
        limit=5, disposition="orphaned_retained")
    cur = page0["next_cursor"]
    reg.identity_dispositions_page(
        limit=5, disposition="orphaned_retained",
        cursor=cur)
    reg.identity_dispositions_page(
        limit=5,
        cursor=reg.identity_dispositions_page(
            limit=5)["next_cursor"])
    reg._db.set_trace_callback(None)
    plans = []
    for q in queries:
        if "identity_dispositions" in q and \
                "SELECT" in q:
            plans.append(" ".join(
                str(r[3]) for r in reg._db.execute(
                    "EXPLAIN QUERY PLAN " + q)))
    assert any("SEARCH" in pl
               and "idx_dispositions_filter_at" in pl
               for pl in plans), plans
    assert any("SEARCH" in pl
               and "idx_dispositions_at" in pl
               for pl in plans), plans
    page = reg.identity_dispositions_page(
        limit=5, disposition="orphaned_retained")
    assert page["ok"] and page["total"] == 50
    assert len(page["items"]) == 5
    reg.close()
    # Index creation is idempotent on reopen (old DBs
    # gain indexes via _SCHEMA executescript).
    reg = _reg(tmp_path)
    assert reg.identity_dispositions_page(
        limit=1)["total"] == 50
    reg.close()


def _purged(tmp_path):
    reg = _reg(tmp_path)
    for i in range(2):
        reg.register_member("g1", platform="whatsapp",
                            user_id=_jid(i), name=f"M{i}")
    original = (tmp_path / "reg.db.phone-salt"
                ).read_text().strip()
    reg.close()
    os.environ[ENV] = "cd" * 32
    reg = _reg(tmp_path)
    for i in range(2):
        reg.observe_surface("whatsapp", _jid(i))
    assert reg.salt_rotation_status()["status"] == "complete"
    return reg, original


def test_witness_record_write_external_only(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext")
    try:
        reg, original = _purged(tmp_path)
        assert reg.purge_witness_record()["error"] == \
            "no_purge_tombstone"
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"], out
        rec = reg.purge_witness_record()
        assert rec["ok"] and rec["witness"]["purged_fps"]
        assert original not in json.dumps(rec)
        # Same-dir witness dies in the rollback: refused.
        bad = reg.write_purge_witness(
            str(tmp_path / "witness.json"),
            attestor="operator")
        assert bad["error"] == "witness_must_be_external"
        sub = reg.write_purge_witness(
            str(tmp_path / "sub" / "witness.json"),
            attestor="operator")
        assert sub["error"] == "witness_must_be_external"
        assert reg.write_purge_witness(
            str(ext / "w.json"),
            attestor="member")["error"] == \
            "attestor_not_allowlisted"
        ok = reg.write_purge_witness(
            str(ext / "w.json"), attestor="operator")
        assert ok["ok"] and ok["written"], ok
        mode = stat.S_IMODE(os.stat(ext / "w.json").st_mode)
        assert mode == 0o600
        again = reg.write_purge_witness(
            str(ext / "w.json"), attestor="operator")
        assert again["ok"] and again["already_present"]
        # Differing existing record is evidence: refused.
        (ext / "w2.json").write_text('{"x":1}\n')
        diff = reg.write_purge_witness(
            str(ext / "w2.json"), attestor="operator")
        assert diff["error"] == "purge_witness_malformed"
        assert diff["supersede_door"] == \
            "supersede_malformed_purge_witness"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_witness_survives_full_rollback(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext2")
    try:
        reg, original = _purged(tmp_path)
        assert reg.purge_legacy_salts(
            attestor="operator", confirm=True)["ok"]
        assert reg.write_purge_witness(
            str(ext / "w.json"),
            attestor="operator")["ok"]
        reg.close()
        # Full-directory rollback of tombstone copies:
        # meta row + sidecar gone.
        db = sqlite3.connect(str(tmp_path / "reg.db"))
        db.execute("DELETE FROM meta WHERE"
                   " key='legacy_salt_purge'")
        db.commit()
        db.close()
        os.unlink(tmp_path
                  / "reg.db.phone-salt.purge-tombstone")
        os.environ[WENV] = str(ext / "w.json")
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == \
            "purge_witness_tombstone_missing", st
        assert st["purge_tombstone"]["witness"][
            "present"]
        assert st["blocked"] == \
            "purge_witness_tombstone_missing"
        # Dry-run import previews; confirm restores.
        prev = reg.import_purge_witness(
            path=str(ext / "w.json"),
            attestor="operator")
        assert prev["ok"] and prev["dry_run"]
        assert prev["added_fps"]
        imp = reg.import_purge_witness(
            path=str(ext / "w.json"),
            attestor="operator", confirm=True,
            expected_witness_hash=prev["witness_hash"])
        assert imp["ok"] and imp["imported"], imp
        assert imp["alarm"] == ""
        reg.close()
        # Quiet boot with witness + restored tombstone.
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == "", st
        assert st["purge_tombstone"]["witness"][
            "present"]
        reg.close()
        # Purged salt reintroduced: witness fps alarm even
        # if local tombstone is rolled back again.
        db = sqlite3.connect(str(tmp_path / "reg.db"))
        db.execute("DELETE FROM meta WHERE"
                   " key='legacy_salt_purge'")
        db.commit()
        db.close()
        os.unlink(tmp_path
                  / "reg.db.phone-salt.purge-tombstone")
        os.environ[ENV] = original
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == \
            "purged_salt_reintroduced", st
        assert st["blocked"] == "purged_salt_reintroduced"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_witness_tamper_missing_and_auto_write(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext3")
    try:
        reg, original = _purged(tmp_path)
        # Auto-write on purge when env configured.
        os.environ[WENV] = str(ext / "auto.json")
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"] and out["witness"]["ok"], out
        assert (ext / "auto.json").exists()
        rec = json.loads((ext / "auto.json").read_text())
        reg.close()
        # Tampered fps: hash refuses, malformed alarm.
        rec["purged_fps"] = rec["purged_fps"] + [
            "0123456789abcdef"]
        (ext / "auto.json").write_text(json.dumps(rec))
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == \
            "purge_witness_malformed", st
        imp = reg.import_purge_witness(
            record=rec, attestor="operator",
            confirm=True)
        assert imp["error"] == "purge_witness_malformed"
        reg.close()
        # Missing configured witness alarms by name.
        os.environ[WENV] = str(ext / "gone.json")
        reg = _reg(tmp_path)
        st = reg.salt_rotation_status()
        assert st["purge_tombstone"]["alarm"] == \
            "purge_witness_missing", st
        assert st["blocked"] == "purge_witness_missing"
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)


def test_witness_parser_fuzz_and_lifecycle(tmp_path):
    ext = tmp_path.parent / (tmp_path.name + "-ext4")
    try:
        reg, original = _purged(tmp_path)
        # Pre-configured missing witness: purge recovers
        # (auto-writes), no deadlock.
        os.environ[WENV] = str(ext / "w.json")
        reg.close()
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == \
            "purge_witness_missing"
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"] and out["witness"]["ok"], out
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        first_hash = out["witness"]["witness_hash"]
        reg.close()
        # Parser fuzz: unhashable fps refuse, never crash.
        (ext / "w.json").write_text(json.dumps({
            "schema": "nomorals-purge-witness/1",
            "purged_fps": [{}], "primary_fp": "",
            "at": 1, "witness_hash": "x"}))
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == \
            "purge_witness_malformed"
        imp = reg.import_purge_witness(
            record={"schema": "nomorals-purge-witness/1",
                    "purged_fps": [[]], "primary_fp": 3,
                    "at": float("nan"),
                    "witness_hash": "x"},
            attestor="operator", confirm=True)
        assert imp["error"] == "purge_witness_malformed"
        reg.close()
        os.environ.pop(WENV, None)
        # Second purge cycle supersedes witness bound to
        # the loaded record hash.
        os.environ[ENV] = "ef" * 32
        reg = _reg(tmp_path)
        for i in range(2):
            reg.observe_surface("whatsapp", _jid(i))
        assert reg.salt_rotation_status()[
            "status"] == "complete"
        os.environ[WENV] = str(ext / "w.json")
        # malformed existing witness: preflight refuses
        # BEFORE salts are destroyed.
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["error"] == \
            "witness_preflight_failed", out
        os.unlink(ext / "w.json")
        out = reg.purge_legacy_salts(
            attestor="operator", confirm=True)
        assert out["ok"] and out["witness"]["ok"], out
        assert out["witness"]["witness_hash"] != first_hash
        reg.close()
        # Quiet boot with superseded witness.
        reg = _reg(tmp_path)
        assert reg.salt_rotation_status()[
            "purge_tombstone"]["alarm"] == ""
        reg.close()
    finally:
        os.environ.pop(ENV, None)
        os.environ.pop(WENV, None)
