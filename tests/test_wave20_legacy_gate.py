"""Wave 20 E: legacy scheduler deletion-gate tooling proof.

The gate is per-owner-machine live-row proof: before
``nomorals/scheduler/scheduler.py`` may be deleted, every machine
must produce a proof that its ``$NM_HOME/data`` databases hold no
live legacy rows.  This file proves, on synthetic legacy DBs:

* live rows block (migratable ones included — migrate first), with
  the migration dry-run showing exactly what would move;
* migrated-only (+ ledger provenance) and terminal history are ready;
* unmigratable rows block by name and taxonomy class;
* unknown blocks: corrupt DB, missing data dir, orphan companions,
  migrated-without-ledger, duplicate task ids;
* scan is read-only — database bytes and directory listing unchanged;
* proof records carry machine label / timestamp / counts /
  fingerprint / scanner version / verdict, are digest-sealed
  (tamper detected), and verify detects staleness (age bound,
  fingerprint/count drift after a legacy row appears);
* owner force is unlimited but labelled: reason required, blockers
  preserved, effective verdict ``ready_owner_forced``;
* the ``nm schedule legacy-gate scan|proof|verify`` CLI surface and
  its exit codes.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import tempfile
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.cmdline.commands.schedule import _cmd_schedule
from nomorals.scheduler.migration import (
    LEGACY_GATE_SCANNER_VERSION,
    make_legacy_gate_proof,
    scan_legacy_gate,
    verify_legacy_gate_proof,
)

LEGACY_DDL = """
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
CREATE TABLE reminders (
    task_id TEXT PRIMARY KEY, text TEXT NOT NULL,
    due_at REAL NOT NULL, user_id TEXT NOT NULL,
    snooze_count INTEGER NOT NULL DEFAULT 0, completed_at REAL);
CREATE TABLE event_hooks (
    task_id TEXT PRIMARY KEY, event_type TEXT NOT NULL,
    conditions TEXT NOT NULL DEFAULT '{}',
    trigger_count INTEGER NOT NULL DEFAULT 0, max_triggers INTEGER);
CREATE TABLE scheduler_migrations (
    task_id TEXT PRIMARY KEY, kind TEXT NOT NULL,
    canonical_name TEXT NOT NULL, canonical_id TEXT,
    migrated_at REAL NOT NULL, note TEXT NOT NULL DEFAULT '');
"""


class _Home:
    """Synthetic NM_HOME with one data/nomorals.db legacy store."""

    def __init__(self, tmp: str) -> None:
        self.home = Path(tmp) / "nm-home"
        self.data = self.home / "data"
        self.data.mkdir(parents=True)
        self.db_path = self.data / "nomorals.db"
        self.now = time.time()
        self.conn = sqlite3.connect(self.db_path)
        self.conn.executescript(LEGACY_DDL)
        self.conn.commit()

    def seed(self, task_id, kind="cron", action="__trigger_fire__",
             *, status="pending", params=None, meta=None,
             cron_expr="0 9 * * *", hook=False, reminder=False):
        self.conn.execute(
            "INSERT INTO scheduled_tasks VALUES (?,?,?,?,?,?,?,?,0)",
            (task_id, kind, action,
             json.dumps(params if params is not None
                        else {"trigger_id": task_id}),
             status, self.now, self.now, json.dumps(meta or {})))
        if kind == "cron":
            self.conn.execute(
                "INSERT INTO cron_jobs VALUES (?,?,?,NULL,0,NULL,NULL)",
                (task_id, cron_expr, self.now + 86400))
        if hook:
            self.conn.execute(
                "INSERT INTO event_hooks VALUES (?,?,?,0,NULL)",
                (task_id, "price", "{}"))
        if reminder:
            self.conn.execute(
                "INSERT INTO reminders VALUES (?,?,?,?,0,NULL)",
                (task_id, "hi", self.now + 3600, "owner"))
        self.conn.commit()

    def ledger(self, task_id):
        self.conn.execute(
            "INSERT INTO scheduler_migrations VALUES (?,?,?,?,?,?)",
            (task_id, "cron", task_id, "1", self.now, ""))
        self.conn.commit()

    def close(self):
        self.conn.close()


@pytest.fixture()
def env(tmp_path):
    h = _Home(str(tmp_path))
    yield h
    h.close()


def _blocker_classes(scan):
    return [b["class"] for b in scan["blockers"]]


# ── verdict logic ────────────────────────────────────────────────────

def test_live_migratable_row_blocks_and_dry_run_shows_move(env):
    env.seed("job-1")
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "blocked"
    assert "live_rows_remain" in _blocker_classes(scan)
    assert scan["totals"]["live"] == 1
    assert scan["totals"]["would_migrate"] == 1
    assert scan["totals"]["unmigratable"] == 0
    would = scan["dbs"][0]["would_migrate"]
    assert would[0]["task_id"] == "job-1"
    assert would[0]["canonical_name"] == "trigger:job-1"
    assert scan["dbs"][0]["reconciled"] is True


def test_migrated_only_with_ledger_and_terminal_is_ready(env):
    env.seed("done-1", status="migrated")
    env.ledger("done-1")
    env.seed("hist-1", status="completed")
    env.seed("hist-2", status="cancelled")
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "ready", scan["blockers"]
    assert scan["totals"]["migrated"] == 1
    assert scan["totals"]["terminal"] == 2
    assert scan["totals"]["live"] == 0


def test_no_legacy_tables_and_empty_data_dir_are_ready(env, tmp_path):
    plain = env.data / "other.sqlite"
    conn = sqlite3.connect(plain)
    conn.execute("CREATE TABLE unrelated (x INTEGER)")
    conn.commit()
    conn.close()
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "ready", scan["blockers"]
    assert scan["totals"]["dbs_scanned"] == 2
    empty = Path(tmp_path) / "empty-home"
    (empty / "data").mkdir(parents=True)
    assert scan_legacy_gate(empty)["verdict"] == "ready"


def test_unmigratable_rows_named_by_class(env):
    env.seed("hook-1", kind="event_hook", action="whatever", hook=True)
    env.seed("closure-1", action="my_closure_handler")
    env.seed("weird-1", status="frobnicate")
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "blocked"
    classes = _blocker_classes(scan)
    assert "event_hook_no_timed_twin" in classes
    assert "closure_action_no_tool_twin" in classes
    assert "unknown_status" in classes
    named = {b.get("task_id") for b in scan["blockers"]}
    assert {"hook-1", "closure-1", "weird-1"} <= named
    assert scan["totals"]["unmigratable"] == 3
    assert scan["totals"]["live"] == 3  # unknown status counts live


def test_already_canonical_still_blocks_until_marked(env):
    env.seed("job-1")
    env.conn.execute(
        "CREATE TABLE schedule_jobs (id TEXT, name TEXT, spec TEXT, "
        "kind TEXT, payload_kind TEXT, payload TEXT, enabled INTEGER, "
        "timezone TEXT, blackout_dates TEXT)")
    env.conn.execute(
        "INSERT INTO schedule_jobs VALUES (?,?,?,?,?,?,?,?,?)",
        ("7", "trigger:job-1", "cron 0 9 * * *", "cron", "tool",
         json.dumps({"tool": "__trigger_fire__",
                     "args": {"trigger_id": "job-1"}}),
         1, "", "[]"))
    env.conn.commit()
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "blocked"  # live until migration marks it
    assert scan["totals"]["already_canonical"] == 1
    assert scan["totals"]["would_migrate"] == 0


# ── fail-closed on unknown ───────────────────────────────────────────

def test_missing_data_dir_blocks(env, tmp_path):
    scan = scan_legacy_gate(Path(tmp_path) / "nope")
    assert scan["verdict"] == "blocked"
    assert "data_dir_unknown" in _blocker_classes(scan)


def test_corrupt_db_blocks_and_others_still_scanned(env):
    (env.data / "broken.db").write_bytes(b"not sqlite at all" * 64)
    env.seed("done-1", status="migrated")
    env.ledger("done-1")
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "blocked"
    assert "db_unreadable" in _blocker_classes(scan)
    assert scan["totals"]["dbs_scanned"] == 2
    assert scan["totals"]["migrated"] == 1


def test_orphan_companion_and_unproven_migrated_block(env):
    env.conn.execute(
        "INSERT INTO cron_jobs VALUES ('ghost','0 9 * * *',?,NULL,0,"
        "NULL,NULL)", (env.now + 60,))
    env.conn.commit()
    env.seed("fake-migrated", status="migrated")  # no ledger entry
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "blocked"
    classes = _blocker_classes(scan)
    assert "orphan_companion_rows" in classes
    assert "migrated_without_ledger" in classes


def test_duplicate_task_id_blocks(env):
    env.seed("dup", status="completed")
    env.conn.execute(
        "INSERT INTO scheduled_tasks VALUES ('dup','cron',"
        "'__trigger_fire__','{}','completed',?,?, '{}',0)",
        (env.now, env.now))
    env.conn.commit()
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "blocked"
    assert "duplicate_task_id" in _blocker_classes(scan)


# ── read-only guarantee ──────────────────────────────────────────────

def test_scan_is_read_only_bytes_and_listing_unchanged(env):
    env.seed("job-1")
    env.seed("hook-1", kind="event_hook", action="x", hook=True)
    env.close()
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in env.data.iterdir()}
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "blocked"
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
             for p in env.data.iterdir()}
    assert before == after  # no writes, no -wal/-shm/-journal sidecars
    assert not (env.home / "legacy-gate-proof.json").exists()
    env.conn = sqlite3.connect(env.db_path)  # for fixture teardown


# ── proof record + verification ──────────────────────────────────────

def _ready_proof(env, **kw):
    env.seed("done-1", status="migrated")
    env.ledger("done-1")
    scan = scan_legacy_gate(env.home)
    assert scan["verdict"] == "ready"
    return make_legacy_gate_proof(scan, machine_label="rdp-1", **kw)


def test_proof_record_shape_and_verify_ok(env):
    proof = _ready_proof(env)
    assert proof["schema"] == "nomorals.legacy_gate_proof/1"
    assert proof["machine_label"] == "rdp-1"
    assert proof["scanner_version"] == LEGACY_GATE_SCANNER_VERSION
    assert proof["verdict"] == "ready"
    assert proof["effective_verdict"] == "ready"
    assert proof["totals"]["migrated"] == 1
    assert proof["fingerprint"]
    assert proof["dbs"][0]["fingerprint"]
    assert proof["created_at_iso"]
    result = verify_legacy_gate_proof(proof)
    assert result["ok"] is True, result
    assert result["fingerprint_match"] is True
    assert result["forced"] is False


def test_proof_tamper_detected(env):
    proof = _ready_proof(env)
    proof["totals"] = dict(proof["totals"], live=99)
    result = verify_legacy_gate_proof(proof)
    assert result["ok"] is False
    assert any("digest mismatch" in p for p in result["problems"])


def test_proof_stale_when_legacy_row_appears(env):
    proof = _ready_proof(env)
    env.seed("late-job")  # live row lands after the proof
    result = verify_legacy_gate_proof(proof)
    assert result["ok"] is False
    assert result["fingerprint_match"] is False
    assert result["current_verdict"] == "blocked"
    assert any("fingerprint changed" in p for p in result["problems"])


def test_proof_age_bound_and_unlimited_override(env):
    proof = _ready_proof(env)
    later = proof["created_at"] + 8 * 86400
    stale = verify_legacy_gate_proof(proof, now=later)
    assert stale["ok"] is False
    assert any("stale" in p for p in stale["problems"])
    unlimited = verify_legacy_gate_proof(proof, now=later, max_age_s=0)
    assert unlimited["ok"] is True
    assert any("unlimited" in w for w in unlimited["warnings"])
    future = verify_legacy_gate_proof(
        proof, now=proof["created_at"] - 3600)
    assert future["ok"] is False


def test_blocked_proof_never_verifies_ready(env):
    env.seed("job-1")
    proof = make_legacy_gate_proof(scan_legacy_gate(env.home),
                                   machine_label="laptop")
    assert proof["verdict"] == "blocked"
    result = verify_legacy_gate_proof(proof)
    assert result["ok"] is False
    assert result["problems"] == []  # honest record, still blocked


def test_owner_force_labelled_reason_required_blockers_kept(env):
    env.seed("hook-1", kind="event_hook", action="x", hook=True)
    scan = scan_legacy_gate(env.home)
    with pytest.raises(ValueError):
        make_legacy_gate_proof(scan, owner_force_reason="  ")
    proof = make_legacy_gate_proof(
        scan, machine_label="rdp-1",
        owner_force_reason="hook reimplemented as canonical trigger; "
                           "accepting the legacy row loss")
    assert proof["verdict"] == "blocked"          # truth preserved
    assert proof["effective_verdict"] == "ready_owner_forced"
    assert proof["owner_force"]["forced"] is True
    assert proof["owner_force"]["blockers_overridden"] >= 1
    assert proof["blockers"]                       # never erased
    result = verify_legacy_gate_proof(proof)
    assert result["ok"] is True
    assert result["forced"] is True
    assert any("OWNER FORCED" in w for w in result["warnings"])


# ── CLI surface ──────────────────────────────────────────────────────

def _cli(env, *words):
    args = SimpleNamespace(task=list(words), json=False, dry_run=False)
    ctx = SimpleNamespace(
        db=None, settings=SimpleNamespace(home=str(env.home)))
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = _cmd_schedule(args, ctx)
    return code, out.getvalue(), err.getvalue()


def test_cli_scan_proof_verify_roundtrip(env):
    env.seed("done-1", status="migrated")
    env.ledger("done-1")
    code, out, _ = _cli(env, "legacy-gate", "scan")
    assert code == 0 and "READY" in out
    assert not (env.home / "legacy-gate-proof.json").exists()
    code, out, _ = _cli(env, "legacy-gate", "proof",
                        "--machine-label", "rdp-1")
    assert code == 0 and "proof written" in out
    proof = json.loads(
        (env.home / "legacy-gate-proof.json").read_text())
    assert proof["machine_label"] == "rdp-1"
    code, out, _ = _cli(env, "legacy-gate", "verify")
    assert code == 0 and "OK" in out
    # A live row appearing afterwards breaks verification (exit 1).
    env.seed("late-job")
    code, out, _ = _cli(env, "legacy-gate", "verify", "--json")
    assert code == 1
    assert json.loads(out)["ok"] is False


def test_cli_blocked_scan_and_force_proof(env):
    env.seed("job-1")
    code, out, _ = _cli(env, "legacy-gate", "scan", "--json")
    assert code == 1
    assert json.loads(out)["verdict"] == "blocked"
    code, _, err = _cli(env, "legacy-gate", "proof",
                        "--force-owner-override")
    assert code == 2 and "written reason" in err
    code, out, _ = _cli(env, "legacy-gate", "proof",
                        "--force-owner-override", "owner accepts loss")
    assert code == 0 and "OWNER FORCED" in out
    code, _, _ = _cli(env, "legacy-gate", "bogus")
    assert code == 2
