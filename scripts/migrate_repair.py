#!/usr/bin/env python3
"""Explicit operator escape hatch for edited migrations (H-13 / CR-12).

The migration runner refuses to boot when an already-applied migration
was edited — that guard is what keeps a silently diverged schema from
becoming unrecoverable. When an edit is *known and intended* (the CR-12
fix rewrote migration 0011 in place, so every database that applied the
old v11 refuses to migrate), this script blesses the current definitions
explicitly, with a reason and an operator name written to the
``schema_migrations_audit`` table. Nothing here runs on its own: the
runner never calls ``repair()`` except for the one known v11 edit (see
``MigrationRunner._bless_v11_legacy_edit``), and this script is the
manual path for any *other* edited migration.

    # Windows (PowerShell) — database at %USERPROFILE%\\.nomorals\\data\\nomorals.db
    .\\venv\\Scripts\\python.exe scripts\\migrate_repair.py --reason "CR-12 v11 rewrite"

    # Explicit database + operator
    python3 scripts/migrate_repair.py --db /path/to/nomorals.db \\
        --reason "blessing the CR-12 v11 rewrite" --operator alice

``--db`` defaults to ``NM_DB_PATH`` if set, else
``%USERPROFILE%/.nomorals/data/nomorals.db``, else ``data/nomorals.db``
under the repo root. ``--reason`` is required — a blessed edit with no
reason is how a tamper incident becomes invisible, so ``repair()``
refuses an empty one.

What it does, in order:

1. Opens the database *without* migrating (``Database`` alone does not
   run migrations) and lists the runner's checksum problems.
2. Calls ``MigrationRunner.repair(MIGRATIONS, reason=..., operator=...)``,
   which updates the stored checksums to the current definitions and
   records old/new checksums, reason, and operator in
   ``schema_migrations_audit``.
3. Runs the pending migrations (``db.migrate()``) so the database is
   left bootable, and prints the repair audit history.

Stop the bot before running this — it takes the migration lock, but a
concurrent starter mid-migrate is exactly the interleaving the lock
exists to prevent, and a repair against a live writer is not worth it.
A backup first (copy the ``.db`` file, plus ``-wal``/``-shm`` sidecars
if present) is cheap insurance; the script does not make one for you.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


def find_db(explicit: str | None) -> Path:
    """Resolve the database path: --db, NM_DB_PATH, home, repo data dir."""
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("NM_DB_PATH", "").strip()
    if env:
        return Path(env).expanduser()
    candidates = [
        Path.home() / ".nomorals" / "data" / "nomorals.db",
        REPO_ROOT / "data" / "nomorals.db",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit(
        "no database file found; tried:\n  "
        + "\n  ".join(str(c) for c in candidates)
        + "\nPass --db <path> or set NM_DB_PATH."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bless edited migrations explicitly (repair + migrate)."
    )
    parser.add_argument(
        "--db",
        default=None,
        help="database path (default: NM_DB_PATH, ~/.nomorals/data/nomorals.db, "
        "or <repo>/data/nomorals.db)",
    )
    parser.add_argument(
        "--reason",
        required=True,
        help="why the migration was edited — written to the audit log",
    )
    parser.add_argument(
        "--operator",
        default="",
        help="who is blessing the edit (default: current login name)",
    )
    args = parser.parse_args(argv)

    from nomorals.core.errors import MigrationError
    from nomorals.storage.db import Database
    from nomorals.storage.migrations import MIGRATIONS, latest_version
    from nomorals.storage.schema import MigrationRunner

    db_path = find_db(args.db)
    if not db_path.is_file():
        print(f"database file not found: {db_path}", file=sys.stderr)
        return 2
    operator = (args.operator or "").strip() or getpass.getuser()

    db = Database(str(db_path))
    try:
        runner = MigrationRunner(db)
        problems = runner.validate(MIGRATIONS)
        if problems:
            print("checksum problems found:")
            for problem in problems:
                print(f"  - {problem}")
        else:
            print("no checksum problems found; nothing to repair.")
        repaired = runner.repair(
            MIGRATIONS, reason=args.reason, operator=operator
        )
        if repaired:
            print(f"repaired: {', '.join(repaired)}")
        else:
            print("repair: no edited migrations to bless.")
        summary = db.migrate()
        print(
            f"migrated: applied={summary.applied or []} "
            f"version={summary.version}/{latest_version()}"
        )
        for event in runner.audit_history():
            print(
                f"audit: #{event['id']} {event['action']} "
                f"v{event.get('version')} {event.get('label')} "
                f"operator={event.get('operator')!r} "
                f"reason={event.get('reason')!r}"
            )
        return 0
    except MigrationError as exc:
        print(f"repair failed: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
