"""Wave 16: legacy scheduler test retirement proof.

The 16 test files that imported the legacy engine now prove their
semantics on the canonical engine (or, for retired-only semantics,
at the migration boundary below).  This file pins the retirement
itself:

* zero production imports and zero test imports of
  ``nomorals.scheduler.scheduler`` (AST census, not grep);
* no lazy package exports of the legacy engine;
* injected legacy seams speak canonical only (named files carry no
  legacy-shape scheduler calls);
* relocated surfaces (CronParser / conditions / quiet) are the
  canonical homes;
* retired-only semantics (nag, quiet-hours, event hook,
  pause-on-failure, snoozed) are accounted at migration: expanded,
  shifted, caveated, or unmigrated with a named class — never
  silently dropped;
* deletion stays fail-closed without per-owner-machine live-row
  proof (the one remaining gate).
"""
from __future__ import annotations

import ast
import json
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent

LEGACY_MODULE = "nomorals.scheduler.scheduler"

SEAM_FILES = [
    "nomorals/agents/email_triage.py",
    "nomorals/agents/redteam.py",
    "nomorals/agents/shorts_publisher.py",
    "nomorals/autonomy/presence.py",
    "nomorals/community/events.py",
    "nomorals/finance/alerts.py",
    "nomorals/legal/jobs.py",
    "nomorals/legal/portfolio.py",
    "nomorals/legal/regulatory.py",
    "nomorals/marketing/jobs.py",
    "nomorals/social/content_pipeline.py",
    "nomorals/social/drafts.py",
    "nomorals/social/jobs.py",
    "nomorals/social/voice.py",
    "nomorals/travel/watchers.py",
    "nomorals/triggers/engine.py",
    "nomorals/triggers/saved_search.py",
    "nomorals/workspace/inbox.py",
]

LEGACY_CALLS = {"register_action", "schedule_cron", "schedule_once",
                "list_cron_jobs", "create_reminder",
                "create_event_hook"}


def _imports_legacy(path: Path) -> bool:
    try:
        data = path.read_bytes()
    except OSError:
        return False
    # Prefilter: a legacy import must mention the module or one of
    # its names; AST-parsing all ~4k production files cost ~70s
    # (wave-40 timeout bisect) for a census most files cannot join.
    # A legacy import is an import statement naming scheduler;
    # the word alone (comments, strings, canonical scheduler
    # references) cannot join the census.
    import re as _re
    if not _re.search(
            rb"(?m)^\s*(?:from|import)\s+[\w.]*scheduler\b", data):
        return False
    try:
        tree = ast.parse(data.decode("utf-8", errors="ignore"))
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name == LEGACY_MODULE
                   or a.name.startswith(LEGACY_MODULE + ".")
                   for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == LEGACY_MODULE or mod.endswith(
                    ".scheduler.scheduler"):
                return True
            if mod in ("nomorals.scheduler", ".scheduler",
                       "scheduler") and any(
                    a.name in ("Scheduler", "CronJob", "Reminder",
                               "EventHook", "ScheduledTask")
                    for a in node.names):
                # Only the package-level legacy names; relative
                # imports inside nomorals/agents are canonical.
                if "agents" not in path.parts:
                    return True
    return False


def test_zero_production_legacy_imports():
    hits = [str(p.relative_to(ROOT))
            for p in sorted((ROOT / "nomorals").rglob("*.py"))
            if p.name != "scheduler.py"
            or p.parent.name != "scheduler"
            if _imports_legacy(p)]
    # The legacy module itself may import its canonical neighbours;
    # it is excluded above by path check on the file itself.
    hits = [h for h in hits
            if h != "nomorals/scheduler/scheduler.py"]
    assert hits == [], f"production legacy imports remain: {hits}"


def test_zero_test_legacy_imports():
    hits = [str(p.relative_to(ROOT))
            for p in sorted((ROOT / "tests").glob("test_*.py"))
            if _imports_legacy(p)]
    assert hits == [], f"test legacy imports remain: {hits}"


def test_no_lazy_legacy_exports():
    import nomorals.scheduler as pkg

    for name in ("Scheduler", "CronJob", "Reminder", "EventHook",
                 "ScheduledTask"):
        try:
            getattr(pkg, name)
        except AttributeError:
            continue
        raise AssertionError(f"legacy export {name} still present")
    # Canonical relocated exports resolve.
    assert pkg.CronParser is not None
    assert pkg.evaluate_conditions({"a": 1}, {"a": 1})
    assert pkg.quiet_shift is not None


def test_injected_seams_canonical_only():
    offenders = {}
    for rel in SEAM_FILES:
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        calls = {node.attr for node in ast.walk(tree)
                 if isinstance(node, ast.Attribute)
                 and node.attr in LEGACY_CALLS}
        # Attribute *definitions* of unrelated own methods are not
        # calls; seam files must not even reference the legacy
        # scheduler API surface.
        if calls:
            offenders[rel] = sorted(calls)
    assert offenders == {}, f"legacy seam calls remain: {offenders}"


def test_relocated_surfaces_are_canonical_homes():
    from nomorals.scheduler import conditions, quiet, recurrence

    parsed = recurrence.CronParser.parse("0 9 * JAN MON-FRI")
    assert parsed["month"] == {1}
    assert parsed["day_of_week"] == {1, 2, 3, 4, 5}
    assert conditions.evaluate_conditions(
        {"$or": [{"a": 1}, {"b": 2}]}, {"b": 2})
    assert not conditions.evaluate_conditions(
        {"missing": {"gt": 1}}, {})
    assert quiet.parse_quiet_hours("23:00-07:00") == ("23:00", "07:00")
    assert quiet.fmt_next(time.time()).startswith("today")


# ── migration boundary: retired-only semantics accounted ────────────

LEGACY_DDL = """
CREATE TABLE IF NOT EXISTS scheduled_tasks (
    task_id TEXT PRIMARY KEY, task_type TEXT NOT NULL,
    action TEXT NOT NULL, parameters TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL, updated_at REAL NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    fail_count INTEGER NOT NULL DEFAULT 0,
    claim_token TEXT NOT NULL DEFAULT '', claimed_at REAL,
    last_error TEXT NOT NULL DEFAULT '', paused_at REAL);
CREATE TABLE IF NOT EXISTS cron_jobs (
    task_id TEXT PRIMARY KEY, cron_expr TEXT NOT NULL,
    next_run REAL NOT NULL, last_run REAL,
    run_count INTEGER NOT NULL DEFAULT 0,
    max_runs INTEGER, goal_id TEXT);
CREATE TABLE IF NOT EXISTS reminders (
    task_id TEXT PRIMARY KEY, text TEXT NOT NULL,
    due_at REAL NOT NULL, user_id TEXT NOT NULL,
    snooze_count INTEGER NOT NULL DEFAULT 0, completed_at REAL);
CREATE TABLE IF NOT EXISTS event_hooks (
    task_id TEXT PRIMARY KEY, event_type TEXT NOT NULL,
    conditions TEXT NOT NULL DEFAULT '{}',
    trigger_count INTEGER NOT NULL DEFAULT 0, max_triggers INTEGER);
"""


def _seed(db, task_id, kind, action, *, params=None, meta=None,
          status="pending", cron=None, reminder=None, hook=None):
    now = time.time()
    db.execute(
        "INSERT INTO scheduled_tasks (task_id, task_type, action, "
        "parameters, status, created_at, updated_at, metadata) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (task_id, kind, action, json.dumps(params or {}), status,
         now, now, json.dumps(meta or {})))
    if cron:
        db.execute(
            "INSERT INTO cron_jobs (task_id, cron_expr, next_run) "
            "VALUES (?, ?, ?)", (task_id, cron, now + 86400))
    if reminder:
        db.execute(
            "INSERT INTO reminders (task_id, text, due_at, user_id, "
            "snooze_count) VALUES (?, ?, ?, ?, ?)",
            (task_id, reminder["text"], reminder["due_at"], "owner",
             reminder.get("snooze_count", 0)))
    if hook:
        db.execute(
            "INSERT INTO event_hooks (task_id, event_type, conditions) "
            "VALUES (?, ?, ?)",
            (task_id, hook["event_type"],
             json.dumps(hook.get("conditions", {}))))


def test_retired_semantics_accounted_at_migration(tmp_path):
    from nomorals.agents.scheduler import Scheduler
    from nomorals.scheduler.migration import migrate_legacy_jobs
    from nomorals.storage.db import Database

    db = Database(str(tmp_path / "w16.db"))
    db.migrate()
    for stmt in LEGACY_DDL.split(";"):
        if stmt.strip():
            db.execute(stmt)
    now = time.time()
    _seed(db, "rem-nag", "reminder", "send_reminder",
          meta={"nag_every_s": 600, "max_nags": 2, "nag_count": 0},
          reminder={"text": "water plants", "due_at": now + 3600})
    _seed(db, "rem-snoozed", "reminder", "send_reminder",
          status="snoozed",
          reminder={"text": "snoozed thing", "due_at": now + 7200,
                    "snooze_count": 1})
    _seed(db, "cron-pausefail", "cron", "__trigger_fire__",
          params={"trigger_id": "pf"},
          meta={"pause_on_failure": True}, cron="0 9 * * *")
    _seed(db, "hook-1", "event_hook", "ok", params={"text": "dip"},
          meta={"cooldown_s": 300},
          hook={"event_type": "price",
                "conditions": {"price": {"lt": 100}}})

    ctx = SimpleNamespace(
        db=db, settings=SimpleNamespace(), extras={},
        tools=SimpleNamespace(
            call=lambda *a, **k: SimpleNamespace(
                ok=True, value="ok", error=None)))
    canon = Scheduler(ctx)
    result = migrate_legacy_jobs(db, canon)

    migrated = {m["task_id"]: m for m in result["migrated"]}
    unmigrated = {u["task_id"]: u for u in result["unmigrated"]}
    # Nag expands to deterministic one-shots, caveated.
    assert "rem-nag" in migrated
    names = {j["name"] for j in canon.list_jobs()}
    assert any("nag" in n for n in names)
    # Snoozed reminder migrates as a live one-shot.
    assert "rem-snoozed" in migrated
    # Pause-on-failure: migrated with the loss named, never silent.
    assert "cron-pausefail" in migrated
    caveats = " ".join(
        str(c) for m in result["migrated"]
        for c in (m.get("caveats") or []))
    assert "pause_on_failure" in caveats
    # Event hook: unmigrated with named class, row preserved.
    assert "hook-1" in unmigrated
    assert unmigrated["hook-1"].get("class") == \
        "event_hook_no_timed_twin" or \
        "event_hook" in str(unmigrated["hook-1"])


def test_deletion_fail_closed_without_live_row_proof(tmp_path):
    from nomorals.scheduler import department as dept
    from nomorals.scheduler.migration import deletion_readiness
    from nomorals.storage.db import Database

    # Zero imports proven by census above is not enough: without a
    # store, owner-machine live rows are unproven.
    verdict = deletion_readiness(None, production_imports=0,
                                 test_imports=0)
    assert verdict["deletable_now"] is False
    assert any("live" in b for b in verdict["blockers"])
    # An empty local store clears only the local gate.
    db = Database(str(tmp_path / "empty.db"))
    db.migrate()
    local = deletion_readiness(db, production_imports=0,
                               test_imports=0)
    assert local["deletable_now"] is True
    # Department verdict: exactly one blocker (live-row proof).
    dept_verdict = dept.deprecated_deletion_verdict()
    assert dept_verdict["deletable_now"] is False
    assert len(dept_verdict["blockers"]) == 1
    assert "live" in dept_verdict["blockers"][0]
    # Legacy module still exists — deletion has not happened.
    assert (ROOT / "nomorals/scheduler/scheduler.py").exists()
