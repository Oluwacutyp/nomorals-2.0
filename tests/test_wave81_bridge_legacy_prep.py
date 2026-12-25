"""Wave 81 — bridge publish prep + legacy-gate scope.

Bridge: fetch skips unpublished pins, publish_plan gates
completeness / source-hash / pins / native handshake / target,
gh command carries --target HEAD + notes hashes, desktop
--version parser.  Legacy: department live_rows is a count,
legacy gate consults the configured storage path.
Fake legs only — no network, no credentials, no real binaries.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from nomorals import bridge_artifacts as ba
from nomorals.scheduler import department as dept
from nomorals.scheduler.migration import (
    LEGACY_GATE_SCANNER_VERSION,
    make_legacy_gate_proof,
    scan_legacy_gate,
)

PAYLOAD = b"FAKE-BRIDGE-BINARY" * 64
HEAD = "b" * 40


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _repo(tmp_path: Path, *, status: str = "unpublished") -> Path:
    root = tmp_path / "repo"
    (root / "bridge" / "bin").mkdir(parents=True)
    for spec in ba.ARTIFACTS.values():
        src = root / spec["source_dir"]
        src.mkdir(parents=True)
        (src / "main.go").write_text("package main\n")
        (src / "go.mod").write_text("module x\n")
    for spec in ba.ARTIFACTS.values():
        for plat in ("linux", "windows"):
            (root / "bridge" / "bin" / spec[plat]).write_bytes(PAYLOAD)
    ba.repin(root, tag="bridge-2027.01.01.1", status=status)
    return root


def _manifest(root: Path) -> dict:
    return json.loads((root / "bridge" / "ARTIFACTS.json").read_text())


def _write_manifest(root: Path, data: dict) -> None:
    (root / "bridge" / "ARTIFACTS.json").write_text(json.dumps(data))


def _runner(root: Path, *, desktop_source: str | None = None,
            whatsapp_caps: str = (
                "unwrap_inbound+buttons_native+buttons_list+"
                "nav_token_filter+biz_node+interactive_verbs")):
    def run(argv):
        name = Path(argv[0]).name
        if "whatsapp" in name:
            return 0, (
                "devon-whatsapp-bridge gobridge/1.0.0 (commit "
                "abc1234, built 2027-01-01T00:00:00Z, source "
                f"{ba._source_hash(root, 'whatsapp')}, caps "
                f"{whatsapp_caps}, whatsmeow unknown)")
        return 0, (
            "devon-desktop-bridge desktopbridge/1.0.0 (commit "
            "abc1234, built 2027-01-01T00:00:00Z, source "
            f"{desktop_source or ba._source_hash(root, 'desktop')}, "
            "protocol 1, platform linux/amd64)")
    return run


# ── fetch skip unpublished ────────────────────────────────────────

def test_fetch_skips_unpublished_without_calling_fetcher(tmp_path):
    root = _repo(tmp_path, status="unpublished")
    (root / "bridge" / "bin" / "whatsapp-bridge-linux").unlink()
    calls = []

    def fetcher(url, dest, timeout, max_bytes, chunk, token):
        calls.append(url)
        dest.write_bytes(PAYLOAD)

    report = ba.ensure_artifact(
        "whatsapp", root, platform="linux", fetcher=fetcher,
        builder=lambda b, r, d: (False, "no Go"), env={})
    assert not report.ok and calls == []
    assert any("fetch skipped" in s and "unpublished" in s
               for s in report.steps)


def test_fetch_override_reenables_unpublished(tmp_path):
    root = _repo(tmp_path, status="unpublished")
    (root / "bridge" / "bin" / "whatsapp-bridge-linux").unlink()
    calls = []

    def fetcher(url, dest, timeout, max_bytes, chunk, token):
        calls.append(url)
        dest.write_bytes(PAYLOAD)

    report = ba.ensure_artifact(
        "whatsapp", root, platform="linux", fetcher=fetcher,
        env={"NM_BRIDGE_ARTIFACT_TAG": "bridge-2027.01.01.1"})
    assert report.ok and report.action == "fetched" and calls


def test_fetch_published_still_fetches(tmp_path):
    root = _repo(tmp_path, status="published")
    (root / "bridge" / "bin" / "desktop-bridge-linux").unlink()
    report = ba.ensure_artifact(
        "desktop", root, platform="linux",
        fetcher=lambda u, d, t, m, c, tok: d.write_bytes(PAYLOAD),
        env={})
    assert report.ok and report.action == "fetched"


# ── publish gates ─────────────────────────────────────────────────

def test_publish_plan_ok_target_and_notes_hashes(tmp_path):
    root = _repo(tmp_path)
    plan = ba.publish_plan(root, runner=_runner(root), head_sha=HEAD)
    assert plan["ok"], plan["problems"]
    assert plan["warnings"] == []
    assert f"--target {HEAD}" in plan["command"]
    assert plan["target"] == HEAD
    # Notes carry every asset sha + source hashes.
    assert _sha(PAYLOAD) in plan["notes"]
    assert ba._source_hash(root, "whatsapp") in plan["notes"]
    assert ba._source_hash(root, "desktop") in plan["notes"]
    assert HEAD in plan["notes"]
    assert _sha(PAYLOAD) in plan["command"]  # via --notes
    assert plan["handshake"]["desktop"]["protocol"] == 1
    assert "cross-platform" in plan["handshake_scope"]


def test_publish_completeness_gates(tmp_path):
    root = _repo(tmp_path)
    data = _manifest(root)
    del data["artifacts"]["desktop-bridge.exe"]
    data["artifacts"]["evil.bin"] = dict(
        data["artifacts"]["desktop-bridge-linux"])
    _write_manifest(root, data)
    plan = ba.publish_plan(root, runner=_runner(root), head_sha=HEAD,
                           allow_stale=True)
    assert not plan["ok"]  # completeness never downgrades
    assert any("desktop-bridge.exe not pinned" in p
               for p in plan["problems"])
    assert any("unknown artifact evil.bin" in p
               for p in plan["problems"])


def test_publish_source_hash_gate_and_continuity(tmp_path):
    root = _repo(tmp_path)
    # Sources move after pin (the wave-81 desktop shape).
    (root / "bridge" / "desktopbridge" / "main.go").write_text(
        "package main // v2\n")
    plan = ba.publish_plan(root, runner=_runner(root), head_sha=HEAD)
    assert not plan["ok"]
    assert any("desktop sources moved since pin" in p
               for p in plan["problems"])
    cont = ba.publish_plan(root, runner=_runner(root), head_sha=HEAD,
                           allow_stale=True)
    assert cont["ok"], cont["problems"]
    assert any("desktop sources moved" in w
               for w in cont["warnings"])
    assert "CONTINUITY" in cont["notes"]


def test_publish_pins_gate(tmp_path):
    root = _repo(tmp_path)
    data = _manifest(root)
    data["bridge_pins"] = {**data["bridge_pins"],
                           "whatsmeow": "v0.0.0-old"}
    _write_manifest(root, data)
    plan = ba.publish_plan(root, runner=_runner(root), head_sha=HEAD)
    assert not plan["ok"]
    assert any("bridge pin whatsmeow moved" in p
               for p in plan["problems"])


def test_publish_native_handshake_gates(tmp_path):
    root = _repo(tmp_path)
    # Desktop handshake proves a different source than current.
    plan = ba.publish_plan(
        root, runner=_runner(root, desktop_source="0" * 64),
        head_sha=HEAD)
    assert not plan["ok"]
    assert any("handshake source" in p for p in plan["problems"])
    # WhatsApp missing a capability.
    plan = ba.publish_plan(
        root, runner=_runner(root, whatsapp_caps="unwrap_inbound"),
        head_sha=HEAD)
    assert not plan["ok"]
    assert any("missing capabilities" in p for p in plan["problems"])
    # No handshake at all (pre-wave-81 desktop shape).
    plan = ba.publish_plan(
        root, runner=lambda argv: (0, ""), head_sha=HEAD)
    assert not plan["ok"]
    assert sum("handshake failed" in p
               for p in plan["problems"]) == 2


def test_publish_target_gate(tmp_path):
    root = _repo(tmp_path)
    plan = ba.publish_plan(root, runner=_runner(root),
                           head_sha="not-a-sha")
    assert not plan["ok"]
    assert any("--target" in p for p in plan["problems"])
    # No injection + no git checkout: refuses, names HEAD.
    plan = ba.publish_plan(root, runner=_runner(root))
    assert not plan["ok"]
    assert any("HEAD" in p for p in plan["problems"])


def test_desktop_version_parser():
    shake = ba.parse_desktop_version_string(
        "devon-desktop-bridge desktopbridge/1.0.0 (commit "
        "f9b8ae06, built 2026-12-25T14:29:43Z, source "
        + "a" * 64 + ", protocol 1, platform windows/amd64)")
    assert shake["commit"] == "f9b8ae06"
    assert shake["source_hash"] == "a" * 64
    assert shake["protocol"] == 1
    assert shake["platform"] == "windows/amd64"
    assert ba.parse_desktop_version_string("") == {}
    assert ba.parse_desktop_version_string("hello") == {}


def test_provision_ldflags_stamp_matches_source_hash(tmp_path):
    from nomorals.computer import provision as pr
    src = pr.bridge_source_dir()
    assert pr._desktop_source_hash(src) == ba._source_hash(
        ba.repo_root_default(), "desktop")
    flags = pr._build_ldflags(src)
    assert "-X main.bridgeCommit=" in flags
    assert "-X main.bridgeBuilt=" in flags
    assert f"-X main.bridgeSourceHash={pr._desktop_source_hash(src)}" \
        in flags


# ── legacy: department live_rows ──────────────────────────────────

def test_department_live_rows_is_count(monkeypatch):
    from nomorals.scheduler import migration
    monkeypatch.setattr(
        migration, "legacy_store_status",
        lambda db: {"tables_present": True, "live_rows": 3,
                    "live_by_kind": {"cron": 3}})
    verdict = dept.deprecated_deletion_verdict(db=object())
    assert verdict["live_rows"] == 3
    assert verdict["legacy_store_status"]["live_rows"] == 3
    assert "still holds 3" in verdict["live_rows_note"]
    monkeypatch.setattr(
        migration, "legacy_store_status",
        lambda db: {"tables_present": True, "live_rows": 0})
    verdict = dept.deprecated_deletion_verdict(db=object())
    assert verdict["live_rows"] == 0
    assert "no live legacy rows" in verdict["live_rows_note"]


# ── legacy gate: configured storage path ──────────────────────────

_LEGACY_DDL = """
CREATE TABLE scheduled_tasks (
    task_id TEXT, task_type TEXT NOT NULL, action TEXT NOT NULL,
    parameters TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL, updated_at REAL NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    fail_count INTEGER NOT NULL DEFAULT 0);
CREATE TABLE cron_jobs (
    task_id TEXT PRIMARY KEY, cron_expr TEXT NOT NULL,
    next_run REAL NOT NULL, last_run REAL,
    run_count INTEGER NOT NULL DEFAULT 0,
    max_runs INTEGER, goal_id TEXT);
"""


def _seed_legacy(path: Path, *, live: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(_LEGACY_DDL)
    if live:
        conn.execute(
            "INSERT INTO scheduled_tasks VALUES "
            "('job-1','cron','__trigger_fire__','{}','pending',"
            "0,0,'{}',0)")
        conn.execute(
            "INSERT INTO cron_jobs VALUES "
            "('job-1','0 9 * * *',9999999999,NULL,0,NULL,NULL)")
    conn.commit()
    conn.close()


def _home(tmp_path: Path) -> Path:
    home = tmp_path / "nm-home"
    (home / "data").mkdir(parents=True)
    return home


def test_gate_scans_custom_config_toml_path(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_DB_PATH", raising=False)
    home = _home(tmp_path)
    custom = tmp_path / "elsewhere" / "store.custom"
    _seed_legacy(custom)
    (home / "config.toml").write_text(
        f'[storage]\npath = "{custom}"\n')
    scan = scan_legacy_gate(home)
    assert scan["verdict"] == "blocked"
    assert scan["totals"]["live"] == 1
    assert scan["configured_db_path"] == str(custom)
    assert scan["configured_db_source"] == "config.toml storage.path"
    assert scan["scanner_version"] == LEGACY_GATE_SCANNER_VERSION
    proof = make_legacy_gate_proof(scan, machine_label="t")
    assert proof["configured_db_path"] == str(custom)


def test_gate_scans_env_db_path_relative(tmp_path, monkeypatch):
    home = _home(tmp_path)
    _seed_legacy(home / "vault" / "main.db")
    monkeypatch.setenv("NM_DB_PATH", "vault/main.db")
    scan = scan_legacy_gate(home)
    assert scan["totals"]["live"] == 1
    assert scan["configured_db_source"] == "env NM_DB_PATH"


def test_gate_missing_custom_path_blocks(tmp_path, monkeypatch):
    home = _home(tmp_path)
    monkeypatch.setenv("NM_DB_PATH", str(tmp_path / "gone.db"))
    scan = scan_legacy_gate(home)
    assert scan["verdict"] == "blocked"
    assert any("configured storage path" in b["reason"]
               for b in scan["blockers"])


def test_gate_unreadable_config_blocks(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_DB_PATH", raising=False)
    home = _home(tmp_path)
    (home / "config.toml").write_text("[storage\npath = [\n")
    scan = scan_legacy_gate(home)
    assert scan["verdict"] == "blocked"
    assert any("config.toml unreadable" in b["reason"]
               for b in scan["blockers"])


def test_gate_default_path_not_double_scanned(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_DB_PATH", raising=False)
    home = _home(tmp_path)
    _seed_legacy(home / "data" / "nomorals.db")
    (home / "config.toml").write_text(
        '[storage]\npath = "data/nomorals.db"\n')
    scan = scan_legacy_gate(home)
    assert scan["totals"]["dbs_scanned"] == 1
    assert scan["totals"]["live"] == 1


def test_gate_no_custom_config_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_DB_PATH", raising=False)
    home = _home(tmp_path)
    scan = scan_legacy_gate(home)
    assert scan["verdict"] == "ready"
    assert scan["configured_db_path"] is None
