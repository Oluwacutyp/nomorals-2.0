"""Wave 149: backup parity composition."""
import json
from types import SimpleNamespace

from nomorals.core.config import Settings
from nomorals.storage.db import Database
from nomorals.storage.health import local_backup_manager
from nomorals.tools.backup import (
    BACKUP_QUERY_ACTIONS, backup_query, format_backup_query)


def _ctx(tmp_path):
    settings = Settings(home=str(tmp_path))
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    db = Database(settings.db_path)
    db.migrate()
    return SimpleNamespace(db=db, settings=settings), settings, db


def _seed_generations(settings):
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    entries = [{"name": f"local-{i}", "size": 100 + i,
                "created_at": 1000.0 + i, "label": "seed"}
               for i in range(3)]
    (settings.backup_dir / "manifest.json").write_text(
        json.dumps(entries), encoding="utf-8")
    for i in range(2):
        gen = settings.backup_dir / f"backup-2026010{i}"
        gen.mkdir()
        (gen / "manifest.json").write_text(json.dumps(
            {"created_at": 2000.0 + i,
             "total_encrypted_bytes": 500 + i}), encoding="utf-8")


def test_home_catalogue_paged_no_repeat():
    a = backup_query("home", limit=4)
    b = backup_query("home", limit=4, offset=4)
    assert a["ok"] and a["has_more"] and a["total"] == 9
    assert not {r["name"] for r in a["catalogue"]} & \
        {r["name"] for r in b["catalogue"]}
    assert "now" in a["writes"]
    assert set(a["systems"]) == {"coordinator", "local"}
    assert "coordinator" in format_backup_query(a)
    assert "verify" in BACKUP_QUERY_ACTIONS


def test_status_list_paged_both_systems_labelled(tmp_path):
    ctx, settings, db = _ctx(tmp_path)
    _seed_generations(settings)
    st = backup_query("status", limit=2, context=ctx)
    assert st["ok"] and st["total"] == 5 and st["has_more"]
    assert st["systems"]["local"]["count"] == 3
    assert st["systems"]["coordinator"]["count"] == 2
    assert st["db_present"] is True
    assert st["generations"][0]["system"] == "coordinator"
    page2 = backup_query("list", limit=2, offset=2, context=ctx)
    assert not {(g["system"], g["name"])
                for g in st["generations"]} & \
        {(g["system"], g["name"]) for g in page2["generations"]}
    local = backup_query("list", system="local", context=ctx)
    assert local["total"] == 3
    assert all(g["system"] == "local" for g in local["generations"])
    assert "local: 3 generation(s)" in format_backup_query(st)
    db.close()


def test_now_local_verify_drill_real_snapshot(tmp_path):
    ctx, settings, db = _ctx(tmp_path)
    manager = local_backup_manager(db, settings)
    made = backup_query("now", system="local", label="wave149",
                        context=ctx, manager=manager)
    assert made["ok"] and made["write"] is True
    assert made["systems"]["local"]["ok"]
    assert "Backed up [local]" in format_backup_query(made)
    verified = backup_query("verify", system="local", context=ctx,
                            manager=manager)
    assert verified["ok"] and verified["verified"]
    assert verified["problems"] == []
    assert "Verified [local]" in format_backup_query(verified)
    drill = backup_query("drill", system="local", context=ctx,
                         manager=manager)
    assert drill["ok"] and drill["drill_ok"]
    missing = backup_query("verify", system="local",
                           backup_id="nope", context=ctx,
                           manager=manager)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    db.close()


def test_coordinator_now_drill_and_partial_both(tmp_path):
    ctx, settings, db = _ctx(tmp_path)
    fake = SimpleNamespace(
        run_backup=lambda label="manual": {
            "backup_id": "backup-x", "shipped": False,
            "queued": True, "manifest_pushed": False,
            "total_encrypted_bytes": 42, "reason": "offline"},
        run_drill=lambda backup_id="": SimpleNamespace(
            ok=True, backup_id=backup_id or "backup-x",
            summary=lambda: "restore clean"))
    made = backup_query("now", system="coordinator", context=ctx,
                        coordinator=fake)
    assert made["ok"]
    assert made["systems"]["coordinator"]["queued"] is True
    drill = backup_query("drill", context=ctx, coordinator=fake)
    assert drill["ok"] and drill["drill_ok"]
    assert "restore clean" in format_backup_query(drill)
    broken = SimpleNamespace(
        run_backup=lambda label="manual": (_ for _ in ()).throw(
            RuntimeError("vault locked")),
        run_drill=lambda backup_id="": None)
    both = backup_query("now", system="both", context=ctx,
                        coordinator=broken)
    assert not both["ok"]
    assert both["systems"]["local"]["ok"]
    assert "vault locked" in both["systems"]["coordinator"]["error"]
    assert both["error_kind"] == "upstream"
    db.close()


def test_storage_check_vacuum_prune_dry(tmp_path):
    ctx, settings, db = _ctx(tmp_path)
    _seed_generations(settings)
    storage = backup_query("storage", limit=2, context=ctx)
    assert storage["ok"] and storage["total"] == 5
    assert storage["database"]["integrity"] == "ok"
    check = backup_query("check", full=True, context=ctx)
    assert check["ok"] and check["mode"] == "full"
    vacuum = backup_query("vacuum", context=ctx)
    assert vacuum["ok"] and "reclaimed_bytes" in vacuum
    assert "Vacuumed" in format_backup_query(vacuum)
    prune = backup_query("prune", context=ctx)
    assert prune["ok"] and prune["dry_run"] is True
    assert "dry run" in format_backup_query(prune)
    db.close()


def test_validation_before_touch(tmp_path):
    ctx, settings, db = _ctx(tmp_path)
    for kwargs in ({"action": "nope"},
                   {"action": "list", "limit": True},
                   {"action": "list", "limit": 0},
                   {"action": "list", "offset": -1},
                   {"action": "verify", "system": "both"},
                   {"action": "now", "system": "offsite"},
                   {"action": "check", "full": "yes"},
                   {"action": "prune", "dry_run": 1},
                   {"action": "list", "manager": object()}):
        out = backup_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs
    db.close()


def test_no_database_reads_never_create(tmp_path):
    settings = Settings(home=str(tmp_path / "fresh"))
    ctx = SimpleNamespace(settings=settings)
    st = backup_query("status", context=ctx)
    assert st["ok"] and st["db_present"] is False
    assert st["total"] == 0 and st["problems"]
    storage = backup_query("storage", context=ctx)
    assert not storage["ok"]
    assert storage["error_kind"] == "unavailable"
    verify = backup_query("verify", system="coordinator",
                          context=ctx)
    assert not verify["ok"]
    assert verify["error_kind"] == "not_found"
    assert not settings.db_path.exists()
