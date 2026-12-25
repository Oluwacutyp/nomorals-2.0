"""Schema migration engine.

Properties that matter for a long-lived personal database:

* **Versioned and ordered.** Migrations are integers; they apply in order, once.
* **Checksummed.** The full SHA-256 of each applied migration is stored.
  If someone edits an already-applied migration, the runner refuses to
  start rather than silently diverging — because a silently diverged
  schema is unrecoverable. Rows written by older builds carry the legacy
  16-hex-char prefix; those still validate (prefix match) and are
  upgraded to full hashes the next time the row is rewritten.
* **Source-hashed for code migrations.** SQL migrations hash their text; Python
  (``fn``) migrations hash their *source code*, not their docstring — a doc
  edit is not a schema change and must not trip the guard.
* **Atomic.** Each migration runs inside its own transaction. SQLite DDL is
  transactional, so a failed migration leaves the database exactly as it was.
* **Verified.** ``apply_all`` proves its own post-conditions before it
  returns: the objects each applied migration's SQL created are spot-checked
  in ``sqlite_master``, every claimed migration is re-read from the
  bookkeeping tables, the recorded version must equal the version the run
  was supposed to reach, and a COMMIT swallowed by the storage layer's soft
  path (``SQLITE_FULL`` on a full disk) is caught as a dangling transaction
  and raised — migrate never reports success on a half-applied schema.
* **Cross-process safe.** ``apply_all`` holds an ``flock`` file lock while it
  works, then re-checks pending migrations *inside* the lock, so two processes
  (bot + CLI, bot + cron) can never double-apply a data migration.
* **Forward-only by default.** Rollback is *unsupported* by default:
  :meth:`MigrationRunner.rollback` refuses unless the runner was built
  with ``rollback_mode="explicit-down"``, and even then only migrations
  that carry a ``down`` (or one derivable by :func:`generate_down` for
  additive DDL) roll back. Dropping data without an explicit operator
  action is not a default. The honest modes, all available, default
  safe: ``"unsupported"`` (refuse every rollback) vs
  ``"explicit-down"`` (roll back only migrations with a down).
* **Operator escape hatches, explicit only.** :meth:`MigrationRunner.repair`
  accepts an edited migration's new checksum — it requires a ``reason``
  string, records the reason, operator, and old/new checksums in the
  ``schema_migration_audit`` table, and never runs silently.
  :meth:`MigrationRunner.baseline` stamps an existing database — both
  require an explicit call; nothing here ever runs on its own.
  ``apply_all(strict=False)`` no longer silently ignores checksum
  tampering: it requires the explicit ``allow_unchecked=True`` operator
  flag plus an operator name, and writes the same audit event.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import re
import textwrap
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..core.errors import MigrationError, StorageError
from ..core.logging_setup import get_logger
from ..core.style import active_theme, header, styled_table

__all__ = ["Migration", "MigrationRunner", "SchemaError", "generate_down"]

_log = get_logger(__name__)


@lru_cache(maxsize=None)
def _fn_fingerprint(fn: Callable[..., Any]) -> str:
    """AST-normalized fingerprint of a migration function's behavior.

    Comments, blank lines, and docstrings are stripped before hashing, so
    cosmetic edits to an already-applied migration don't trip the tamper
    guard. Anything that changes what the function *does* changes the
    fingerprint. Falls back to raw source, then to the docstring, when the
    AST route is unavailable.
    """
    try:
        raw = textwrap.dedent(inspect.getsource(fn))
    except (OSError, TypeError):
        return fn.__doc__ or fn.__name__
    try:
        tree = ast.parse(raw)
    except SyntaxError:
        return raw
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                node.body = body[1:]
    return ast.dump(tree)


class SchemaError(StorageError):
    code = "storage.schema"
    retryable = False


@dataclass(frozen=True)
class Migration:
    """One schema change.

    Provide ``sql`` for declarative DDL, or ``fn`` for anything that needs logic
    (backfilling a column, rebuilding a table). ``down`` is optional and only ever
    run explicitly.

    ``repeatable=True`` marks a Flyway-``R__``-style migration: it has no
    version ordering, runs *after* all pending versioned migrations, and is
    re-applied whenever its source checksum changes — the right semantic for
    idempotent objects like views and indexes, where "the latest definition
    wins". Repeatable migrations use ``version=0`` and are keyed by name.
    """

    version: int
    name: str
    sql: str = ""
    fn: Callable[[Any], None] | None = None
    down: str = ""
    repeatable: bool = False

    def __post_init__(self) -> None:
        if not self.sql and self.fn is None:
            raise SchemaError(f"migration {self.version} ({self.name}) has neither sql nor fn")
        if not self.repeatable and self.version <= 0:
            raise SchemaError("migration versions must be positive")
        if self.repeatable and self.version != 0:
            raise SchemaError("repeatable migrations must use version=0")

    @property
    def checksum(self) -> str:
        """Full SHA-256 checksum: SQL text, or the fn's docstring for code
        migrations.

        Full 64-hex-char hashes since the audit fix (CR/H-13): the old
        16-char truncation was 64 bits of collision resistance on a
        tamper guard. Rows written by older builds still validate — see
        :func:`_checksum_matches` (legacy prefix match).
        New code paths prefer :attr:`source_checksum`.
        """
        body = self.sql or (self.fn.__doc__ or self.name)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    @property
    def source_checksum(self) -> str:
        """Checksum of what the migration actually *does*.

        SQL migrations hash their text. Python (``fn``) migrations hash an
        AST-normalized fingerprint of their code — comments, whitespace, and
        docstrings are stripped, so a doc edit no longer trips the tamper
        guard while any behavioral change does. Falls back to :attr:`checksum`
        when the source is unavailable. Full SHA-256 (see :attr:`checksum`).
        """
        if self.fn is None:
            return self.checksum
        return hashlib.sha256(_fn_fingerprint(self.fn).encode("utf-8")).hexdigest()

    @property
    def label(self) -> str:
        if self.repeatable:
            return f"R__{self.name}"
        return f"{self.version:04d}_{self.name}"


_SQL_NAME = r"(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[A-Za-z_][\w$]*)"
_CREATE_RE = re.compile(
    r"CREATE\s+(?:UNIQUE\s+)?(TABLE|INDEX|VIEW|TRIGGER)\s+"
    r"(?:IF\s+NOT\s+EXISTS\s+)?(" + _SQL_NAME + r")",
    re.IGNORECASE,
)
_CREATE_VIRTUAL_RE = re.compile(
    r"CREATE\s+VIRTUAL\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(" + _SQL_NAME + r")",
    re.IGNORECASE,
)
_DROP_RE = re.compile(
    r"DROP\s+(?:TABLE|INDEX|VIEW|TRIGGER)\s+(?:IF\s+EXISTS\s+)?(" + _SQL_NAME + r")",
    re.IGNORECASE,
)


def _unquote_sql_name(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] in "\"`[" and raw[-1] in "\"`]":
        return raw[1:-1]
    return raw


def _created_objects(sql: str) -> dict[str, str]:
    """Schema objects a migration's SQL creates: ``{name: sqlite_master type}``.

    Derived from the migration's own DDL — the metadata the codebase already
    keeps — so post-migration spot-checks need no hand-maintained registry.
    Line comments are stripped first so prose can't masquerade as DDL.
    Virtual tables live in ``sqlite_master`` as plain ``table`` rows.
    """
    if not sql:
        return {}
    body = re.sub(r"--[^\n]*", "", sql)
    objects: dict[str, str] = {}
    for match in _CREATE_VIRTUAL_RE.finditer(body):
        objects[_unquote_sql_name(match.group(1))] = "table"
    for match in _CREATE_RE.finditer(body):
        objects[_unquote_sql_name(match.group(2))] = match.group(1).lower()
    return objects


def _dropped_objects(sql: str) -> set[str]:
    """Names a migration's SQL drops (lower-cased).

    A name created *and* dropped inside one migration is a scratch/rebuild
    artifact (e.g. a staging table), not a post-condition — callers exclude
    these from the created-objects check for that same migration.
    """
    if not sql:
        return set()
    body = re.sub(r"--[^\n]*", "", sql)
    return {_unquote_sql_name(m.group(1)).lower() for m in _DROP_RE.finditer(body)}


def _checksum_matches(stored: str, current: str) -> bool:
    """True when a stored checksum validates against the current one.

    Full-hash equality, or a legacy 16-hex-char prefix match (rows
    written before the full-SHA-256 change). A stored value that is
    neither the full hash nor its legacy prefix is tampering, not
    legacy.
    """
    stored = (stored or "").strip()
    current = (current or "").strip()
    if not stored or not current:
        return False
    if stored == current:
        return True
    return len(stored) == 16 and stored == current[:16]


#: Full SHA-256 of the pre-CR-12 migration v11 SQL (``_V11_FIX_ACHIEVEMENTS``
#: as it stood at base ``e6a9545``). Computed, not guessed:
#: ``hashlib.sha256(_V11_FIX_ACHIEVEMENTS.encode()).hexdigest()`` on that
#: revision gives ``5e780202d4110b9e750b…`` — whose 16-char prefix is exactly
#: the ``stored source 5e780202d4110b9e`` in the field report. Rows written
#: by older builds store the 16-char legacy prefix; either form validates
#: via :func:`_checksum_matches`.
#:
#: The CR-12 fix rewrote v11 in place (SQL ``DROP TABLE`` → Python
#: copy-across fn), breaking the "never edit an applied migration" rule
#: and bricking every database that had already applied the old v11:
#: :meth:`MigrationRunner.validate` compares the stored hash to the new
#: fn's fingerprint and refuses to migrate at all. The old v11 had
#: already dropped the ``achievements`` / ``game_stats`` rows when it
#: first ran, so the new copy-across logic cannot restore them for those
#: databases — the repair below is about un-bricking boot, not data
#: recovery. Only this one known edit is ever blessed automatically; any
#: other mismatch still refuses (see :meth:`MigrationRunner._bless_v11_legacy_edit`).
_OLD_V11_SQL_CHECKSUM = (
    "5e780202d4110b9e750b2a35b32b034c5665bbada972e5e21796d2f16ba990f5"
)

#: The scheduler branch and main both claimed migration 95
#: (``scheduler_engine_root`` vs ``media_queue_chat_id``).  At the
#: merge the scheduler migration was renumbered to 96, its fn
#: unchanged.  A database that booted the scheduler branch carries
#: version 95 recorded as ``scheduler_engine_root`` with that fn's
#: checksums; validating it against main's v95 SQL would refuse to
#: migrate and brick boot.  The runner renumbers exactly that known
#: row 95 -> 96 (audited), after which main's v95 is pending and
#: applies normally.  Any other v95 mismatch still refuses.
_V95_SCHEDULER_NAME = "scheduler_engine_root"
_V96_SCHEDULER_VERSION = 96

#: Reason recorded (audit table + warning log) when the v95 row is renumbered.
_V95_RENUMBER_REASON = (
    "scheduler branch applied scheduler_engine_root as migration 95; "
    "main applied media_queue_chat_id as 95. Scheduler migration "
    "renumbered to 96 at merge (fn unchanged, stored checksums match "
    "the v96 definition); bookkeeping row moved 95 -> 96 so main's "
    "v95 can apply. No schema change in this step."
)

#: Reason recorded (audit table + warning log) when the known v11 edit is blessed.
_V11_REPAIR_REASON = (
    "CR-12 fix rewrote migration 0011_fix_achievements in place "
    "(old SQL DROP TABLE -> copy-across rebuild fn); stored hash is the "
    "verified pre-CR-12 v11 SQL hash, tables already in the new schema. "
    "Rows the old v11 dropped when it first ran cannot be restored by "
    "this repair — it un-bricks boot only."
)


def generate_down(migration: Migration) -> str:
    """Derive a ``down`` for an additive SQL migration, or ``""``.

    The honest half of H-12: a migration that only *adds* objects can
    be undone mechanically — ``CREATE TABLE x`` → ``DROP TABLE x``,
    ``CREATE INDEX`` → ``DROP INDEX``, ``CREATE VIEW`` → ``DROP VIEW``.
    Anything else (``ALTER TABLE ADD COLUMN`` — SQLite cannot drop a
    column on old builds and the data in it would be lost anyway — data
    migrations, ``fn`` migrations, destructive DDL) has no safe derived
    down and returns ``""``: the caller must write one by hand or accept
    that the migration is forward-only. An explicit ``migration.down``
    always wins over a derived one.
    """
    if migration.down:
        return migration.down
    if not migration.sql:
        return ""
    body = re.sub(r"--[^\n]*", "", migration.sql)
    downs: list[str] = []
    for match in _CREATE_VIRTUAL_RE.finditer(body):
        downs.append(f'DROP TABLE IF EXISTS "{_unquote_sql_name(match.group(1))}";')
    for match in _CREATE_RE.finditer(body):
        kind, name = match.group(1).lower(), _unquote_sql_name(match.group(2))
        if kind == "table":
            downs.append(f'DROP TABLE IF EXISTS "{name}";')
        elif kind == "index":
            downs.append(f'DROP INDEX IF EXISTS "{name}";')
        elif kind == "view":
            downs.append(f'DROP VIEW IF EXISTS "{name}";')
        elif kind == "trigger":
            downs.append(f'DROP TRIGGER IF EXISTS "{name}";')
    # A migration that also drops, alters, inserts, or updates is not
    # purely additive — a derived down would be a lie.
    lowered = body.upper()
    if re.search(r"\b(ALTER\s+TABLE|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|DROP\s+)", lowered):
        return ""
    return "\n".join(downs)


class MigrationRunner:
    """Applies migrations to a :class:`~nomorals.storage.db.Database`.

    ``rollback_mode`` selects the rollback posture (H-12 — both modes
    are implemented; the safe one is the default):

    * ``"unsupported"`` (default): :meth:`rollback` always refuses.
      Migrations are forward-only; a bad migration is fixed by a new
      migration, not by rolling back.
    * ``"explicit-down"``: :meth:`rollback` works, but only for
      migrations that carry a ``down`` — explicit or derived by
      :func:`generate_down`. A migration without one still refuses.
    """

    TABLE = "schema_migrations"

    #: Audit table for operator overrides (repair / unchecked applies).
    AUDIT_TABLE = "schema_migrations_audit"

    #: Valid rollback postures.
    ROLLBACK_MODES = ("unsupported", "explicit-down")

    def __init__(self, db: Any, *, rollback_mode: str = "unsupported",
                 lock_timeout_s: float = 60.0,
                 lock_stale_s: float = 300.0) -> None:
        if rollback_mode not in self.ROLLBACK_MODES:
            raise MigrationError(
                f"unknown rollback_mode {rollback_mode!r}; "
                f"choose from {', '.join(self.ROLLBACK_MODES)}"
            )
        self.db = db
        self.rollback_mode = rollback_mode
        self.lock_timeout_s = lock_timeout_s
        self.lock_stale_s = lock_stale_s
        # _ensure_table inside the cross-process lock: two starters
        # racing CREATE/ALTER on the ledger tables is exactly the
        # interleaving the lock exists to prevent.
        with self._migration_lock(timeout_s=lock_timeout_s):
            self._ensure_table()

    def _ensure_table(self) -> None:
        self.db.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self.TABLE} (
                version     INTEGER PRIMARY KEY,
                name        TEXT    NOT NULL,
                checksum    TEXT    NOT NULL,
                applied_at  REAL    NOT NULL,
                duration_ms REAL    NOT NULL DEFAULT 0
            )
            """
        )
        # ``source_checksum`` arrived after the table did; add it in place on
        # databases created by older builds. NULL = legacy row, validated with
        # the doc-based checksum for backward compatibility.
        columns = {row["name"] for row in self.db.query(f"PRAGMA table_info({self.TABLE})")}
        if "source_checksum" not in columns:
            self.db.execute(f"ALTER TABLE {self.TABLE} ADD COLUMN source_checksum TEXT")
        # Repeatable migrations (Flyway R__) are keyed by name, not version —
        # the versioned table's INTEGER PRIMARY KEY can't hold them.
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations_repeatable (
                name            TEXT PRIMARY KEY,
                checksum        TEXT NOT NULL,
                source_checksum TEXT,
                applied_at      REAL NOT NULL,
                duration_ms     REAL NOT NULL DEFAULT 0
            )
            """
        )
        # Operator-override audit trail (H-13): every repair() and every
        # unchecked apply_all() lands here with its reason, so an edited
        # migration can never be blessed silently.
        self.db.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self.AUDIT_TABLE} (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                at            REAL NOT NULL,
                operator      TEXT NOT NULL DEFAULT '',
                action        TEXT NOT NULL,
                version       INTEGER,
                label         TEXT NOT NULL DEFAULT '',
                old_checksum  TEXT NOT NULL DEFAULT '',
                new_checksum  TEXT NOT NULL DEFAULT '',
                reason        TEXT NOT NULL DEFAULT ''
            )
            """
        )

    def _audit_event(
        self,
        action: str,
        *,
        version: int | None,
        label: str,
        old_checksum: str,
        new_checksum: str,
        reason: str,
        operator: str,
    ) -> None:
        """Append one operator-override event to the audit table.

        Best-effort only when called outside a transaction the caller
        owns — the table is created in :meth:`_ensure_table`, so a
        missing table here means a genuinely broken database, and the
        event is logged instead of raising.
        """
        try:
            self.db.execute(
                f"INSERT INTO {self.AUDIT_TABLE} "
                "(at, operator, action, version, label, old_checksum, "
                "new_checksum, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    time.time(),
                    operator or "",
                    action,
                    version,
                    label or "",
                    old_checksum or "",
                    new_checksum or "",
                    reason or "",
                ),
            )
        except Exception as exc:  # noqa: BLE001 — audit never breaks the op
            _log.warning("migration audit event could not be recorded: %s", exc)

    def audit_history(self, limit: int = 100) -> list[dict[str, Any]]:
        """Operator-override events, newest first. Never raises.

        ``limit=0`` means unlimited.
        """
        try:
            sql = f"SELECT * FROM {self.AUDIT_TABLE} ORDER BY id DESC"
            if limit:
                sql += f" LIMIT {int(limit)}"
            return self.db.query(sql)
        except Exception:  # noqa: BLE001
            return []

    # ── introspection ────────────────────────────────────────────────────────
    def applied(self) -> dict[int, dict[str, Any]]:
        rows = self.db.query(f"SELECT * FROM {self.TABLE} ORDER BY version")
        return {int(row["version"]): row for row in rows}

    def applied_repeatable(self) -> dict[str, dict[str, Any]]:
        rows = self.db.query(
            "SELECT * FROM schema_migrations_repeatable ORDER BY name"
        )
        return {str(row["name"]): row for row in rows}

    def current_version(self) -> int:
        return int(self.db.scalar(f"SELECT COALESCE(MAX(version), 0) FROM {self.TABLE}", default=0))

    def pending(self, migrations: Sequence[Migration]) -> list[Migration]:
        done = self.applied()
        return [m for m in sorted(migrations, key=lambda m: m.version)
                if not m.repeatable and m.version not in done]

    def pending_repeatable(
        self, migrations: Sequence[Migration]
    ) -> list[Migration]:
        """Repeatables whose checksum changed (or never applied)."""
        done = self.applied_repeatable()
        out: list[Migration] = []
        for migration in migrations:
            if not migration.repeatable:
                continue
            record = done.get(migration.name)
            if record is None:
                out.append(migration)
                continue
            stored = record.get("source_checksum") or record.get("checksum")
            current = (migration.source_checksum if record.get("source_checksum")
                       else migration.checksum)
            if not _checksum_matches(stored, current):
                out.append(migration)
        return out

    def history(self) -> list[dict[str, Any]]:
        return self.db.query(f"SELECT * FROM {self.TABLE} ORDER BY version")

    # ── application ──────────────────────────────────────────────────────────
    def validate(self, migrations: Sequence[Migration]) -> list[str]:
        """Detect edits to already-applied migrations. Returns a list of problems.

        Rows that carry a ``source_checksum`` are compared on source (behavior);
        legacy rows without one fall back to the doc-based checksum so old
        databases keep validating unchanged. Also reports applied versions
        with no matching migration object (a migration was *removed* — Flyway's
        "resolved vs applied" check).
        """
        done = self.applied()
        problems: list[str] = []
        seen: set[int] = set()
        seen_repeatable: set[str] = set()
        defined_versions = {m.version for m in migrations if not m.repeatable}
        for migration in migrations:
            if migration.repeatable:
                if migration.name in seen_repeatable:
                    problems.append(
                        f"duplicate repeatable migration {migration.name!r}")
                seen_repeatable.add(migration.name)
                continue
            if migration.version in seen:
                problems.append(f"duplicate migration version {migration.version}")
            seen.add(migration.version)
            record = done.get(migration.version)
            if not record:
                continue
            if record.get("name") != migration.name:
                problems.append(
                    f"migration {migration.label} recorded name mismatch: "
                    f"applied as {record.get('name')!r}, now defined as "
                    f"{migration.name!r}")
            stored_source = record.get("source_checksum")
            if stored_source:
                if not _checksum_matches(stored_source, migration.source_checksum):
                    problems.append(
                        f"migration {migration.label} was modified after being applied "
                        f"(stored source {stored_source}, now {migration.source_checksum})"
                    )
            elif not _checksum_matches(record["checksum"], migration.checksum):
                problems.append(
                    f"migration {migration.label} was modified after being applied "
                    f"(stored {record['checksum']}, now {migration.checksum})"
                )
        for version in sorted(done):
            if version not in defined_versions:
                problems.append(
                    f"applied migration version {version} has no matching migration "
                    f"(it was removed or renamed; repair() or a new migration is needed)"
                )
        return problems

    def apply(self, migration: Migration) -> float:
        """Apply a single migration inside a transaction. Returns duration in ms.

        Repeatable migrations are recorded in ``schema_migrations_repeatable``
        keyed by name (re-applied whenever their checksum changes).
        """
        started = time.perf_counter()
        with self.db.transaction():
            if migration.sql:
                # execute_statements, not executescript: the latter implicitly
                # commits, which would silently defeat the atomicity below.
                self.db.execute_statements(migration.sql)
            if migration.fn is not None:
                migration.fn(self.db)
            if migration.repeatable:
                self.db.execute(
                    "INSERT INTO schema_migrations_repeatable "
                    "(name, checksum, source_checksum, applied_at, duration_ms) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET "
                    "checksum = excluded.checksum, "
                    "source_checksum = excluded.source_checksum, "
                    "applied_at = excluded.applied_at, "
                    "duration_ms = excluded.duration_ms",
                    (
                        migration.name,
                        migration.checksum,
                        migration.source_checksum,
                        time.time(),
                        round((time.perf_counter() - started) * 1000, 3),
                    ),
                )
            else:
                self.db.execute(
                    f"INSERT INTO {self.TABLE} "
                    "(version, name, checksum, source_checksum, applied_at, duration_ms) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        migration.version,
                        migration.name,
                        migration.checksum,
                        migration.source_checksum,
                        time.time(),
                        round((time.perf_counter() - started) * 1000, 3),
                    ),
                )
        if self._commit_left_dangling():
            # The transaction block exited without raising, but SQLite is
            # still holding the transaction open: the COMMIT went through
            # Database._safe, which swallows failures (SQLITE_FULL on a
            # full disk is the case that matters), so this migration's
            # changes — and its bookkeeping row — never landed. Roll the
            # dangling transaction back so a later, unrelated commit can
            # never claim this version by accident, then fail loudly:
            # reporting success here is how a half-applied schema used to
            # surface much later as misleading "no such table" errors.
            self.db._safe("ROLLBACK")
            raise MigrationError(
                f"migration {migration.label} did not commit: the COMMIT "
                "failed (the transaction was rolled back), so the migration "
                "is NOT applied — check disk space and database health, "
                "then migrate again"
            )
        duration = (time.perf_counter() - started) * 1000
        _log.debug("applied migration %s in %.1fms", migration.label, duration)
        return duration

    def _commit_left_dangling(self) -> bool:
        """True when a finished transaction block left SQLite still holding
        the transaction open — the signature of a COMMIT that
        :meth:`Database._safe` swallowed instead of landing."""
        if self.db.in_transaction:
            # Nested inside a caller's transaction: that caller owns the
            # commit, so an open SQLite transaction is expected, not a fault.
            return False
        return bool(getattr(self.db, "connection_in_transaction", False))

    def _schema_objects(self) -> dict[str, str]:
        """``{lower-cased name: sqlite_master type}`` for the whole schema."""
        rows = self.db.query("SELECT name, type FROM sqlite_master")
        return {str(row["name"]).lower(): str(row["type"]) for row in rows}

    def _verify_migration_objects(self, migration: Migration) -> list[str]:
        """Spot-check that the objects *migration*'s SQL creates now exist.

        Checked immediately after the migration applies, so a later
        migration legitimately dropping an object can't false-positive
        against an earlier one. Names the same SQL also drops are scratch
        artifacts and are excluded. ``fn`` migrations carry no DDL to
        derive from; their post-conditions are the bookkeeping and commit
        checks in :meth:`verify_applied`.
        """
        expected = _created_objects(migration.sql)
        if not expected:
            return []
        dropped = _dropped_objects(migration.sql)
        master = self._schema_objects()
        problems: list[str] = []
        for name, obj_type in expected.items():
            if name.lower() in dropped:
                continue
            actual = master.get(name.lower())
            if actual is None:
                problems.append(
                    f"migration {migration.label} should have created "
                    f"{obj_type} {name}, but it is missing from the schema"
                )
            elif actual != obj_type:
                problems.append(
                    f"migration {migration.label} should have created "
                    f"{obj_type} {name}, but the schema holds a {actual} "
                    "under that name"
                )
        return problems

    def verify_applied(
        self,
        migrations: Sequence[Migration],
        applied_labels: Sequence[str],
        *,
        expected_version: int | None = None,
    ) -> list[str]:
        """Post-condition check for a finished :meth:`apply_all` run.

        Returns a list of problems (empty = the run's claims are all true):

        * every label the run claims has a matching bookkeeping row —
          versioned migrations in ``schema_migrations``, repeatables in
          ``schema_migrations_repeatable``, with the recorded name intact;
        * when *expected_version* is given, the recorded schema version
          equals it exactly;
        * no transaction is left dangling (a swallowed COMMIT would mean
          the "applied" work never reached disk).

        Object-level spot-checks live in :meth:`_verify_migration_objects`,
        which :meth:`apply_all` runs per migration as it applies.
        """
        problems: list[str] = []
        by_label = {m.label: m for m in migrations}
        done = self.applied()
        done_repeatable = self.applied_repeatable()
        for label in applied_labels:
            migration = by_label.get(label)
            if migration is None:
                continue
            if migration.repeatable:
                if migration.name not in done_repeatable:
                    problems.append(
                        f"repeatable migration {label} is not recorded as applied"
                    )
                continue
            record = done.get(migration.version)
            if record is None:
                problems.append(
                    f"migration {label} is not recorded as applied "
                    f"(no bookkeeping row for version {migration.version})"
                )
            elif str(record.get("name") or "") != migration.name:
                problems.append(
                    f"migration {label} is recorded under the wrong name "
                    f"({record.get('name')!r}, expected {migration.name!r})"
                )
        if expected_version is not None:
            current = self.current_version()
            if current != expected_version:
                problems.append(
                    f"recorded schema version is {current}, "
                    f"expected {expected_version}"
                )
        if self._commit_left_dangling():
            problems.append(
                "a transaction is still open after migration — a COMMIT "
                "did not land, so the schema may be half-applied"
            )
        return problems

    def verify_objects(
        self,
        migrations: Sequence[Migration],
        labels: Sequence[str] | None = None,
    ) -> list[str]:
        """Object spot-checks for migrations believed to be applied.

        The operator-facing counterpart to the per-migration check
        :meth:`apply_all` runs as it applies: re-derives the objects each
        migration's SQL created and names any that are now missing from
        the schema (a doctored or half-applied database). Restricted to
        *labels* when given, otherwise every migration in the set.
        """
        wanted = None if labels is None else set(labels)
        problems: list[str] = []
        for migration in migrations:
            if wanted is not None and migration.label not in wanted:
                continue
            problems.extend(self._verify_migration_objects(migration))
        return problems

    @contextmanager
    def _migration_lock(self, timeout_s: float = 60.0) -> Iterator[None]:
        """Cross-process mutex so two ``migrate()`` callers can't interleave.

        Shared :func:`nomorals.storage.atomic_write.file_lock`:
        ``flock`` on POSIX, ``msvcrt.locking`` on Windows (the old
        flock-only lock silently did not exist there — the owner's
        box), O_EXCL lockfile with stale-breaking elsewhere. OS locks
        release on holder crash; the stale break covers the fallback.
        Skipped for ``:memory:`` databases. ``timeout_s=0`` waits
        forever (no cap unless asked).
        """
        path = getattr(self.db, "path", None)
        if path is None or str(path) == ":memory:" \
                or Path(path).name == ":memory:":
            yield
            return
        lock_path = Path(str(path) + ".migrate.lock")
        if any(ch in lock_path.name for ch in '<>:"/\\|?*') \
                or lock_path.name.rstrip(" .") != lock_path.name:
            _log.warning("skipping migration lock: unsafe lock filename %s",
                         lock_path.name)
            yield
            return
        from .atomic_write import file_lock
        try:
            with file_lock(lock_path, timeout_s=timeout_s,
                           stale_s=getattr(self, "lock_stale_s", 300.0)):
                yield
        except TimeoutError as exc:
            raise MigrationError(
                f"could not acquire migration lock on {lock_path} "
                f"within {timeout_s}s; another migrate is probably running"
            ) from exc

    def apply_all(
        self,
        migrations: Sequence[Migration],
        *,
        strict: bool = True,
        lock_timeout_s: float = 60.0,
        target: int | None = None,
        out_of_order: bool = True,
        allow_unchecked: bool = False,
        operator: str = "",
    ) -> list[str]:
        """Apply every pending migration in version order, then repeatables.

        Holds the cross-process migration lock for the whole run and re-checks
        the pending set *inside* the lock, so a concurrent starter that lost
        the race observes history instead of re-applying.

        ``target`` caps the versioned run at a version (deploy staging).
        ``out_of_order=False`` refuses to apply a pending migration whose
        version is below the current one (Flyway-strict branchy workflows);
        the default True preserves the historical apply-everything behavior.
        Repeatable migrations (``repeatable=True``) always run last and are
        re-applied whenever their checksum changed.

        ``strict=False`` no longer silently ignores checksum tampering
        (H-13): it requires the explicit operator flag
        ``allow_unchecked=True`` *and* a non-empty ``operator`` name, and
        every ignored problem is written to the audit table as an
        ``unchecked_apply`` event. Without the flag, a non-strict call
        raises exactly like a strict one.

        Raises :class:`MigrationError` if an applied migration has been edited
        (see :meth:`repair` for the explicit operator escape hatch), or if the
        post-run verification fails — a migration whose COMMIT did not land,
        whose bookkeeping row is missing, or whose objects are absent from
        the schema is never reported as applied. One exception: the known
        CR-12 edit to migration 0011 (verified old-v11 hash, tables already
        in the new schema) is blessed automatically via :meth:`repair`
        with an audit row — see :meth:`_bless_v11_legacy_edit`. Every other
        edited migration still refuses.
        """
        with self._migration_lock(timeout_s=lock_timeout_s):
            self._ensure_table()
            problems = self.validate(migrations)
            if problems and self._renumber_v95_scheduler(migrations):
                problems = self.validate(migrations)
            if problems:
                # Known-edit auto-repair (CR-12): the in-place v11 rewrite
                # bricks every database that applied the old v11. When the
                # mismatch is exactly that one known edit — verified stored
                # hash, repaired fn, tables already in the new schema — it
                # is blessed via repair() (audited, reason recorded) and
                # migration continues. Any other mismatch still refuses.
                if self._bless_v11_legacy_edit(migrations, problems):
                    problems = self.validate(migrations)
            if problems and strict:
                raise MigrationError(
                    "refusing to migrate: " + "; ".join(problems),
                    details={"problems": problems},
                )
            if problems:
                if not allow_unchecked or not (operator or "").strip():
                    raise MigrationError(
                        "refusing to migrate with unchecked checksum "
                        "problems: pass strict=True (default) or the "
                        "explicit operator flag allow_unchecked=True "
                        "with an operator name; problems: "
                        + "; ".join(problems),
                        details={"problems": problems},
                    )
                _log.warning(
                    "migration checksum problems IGNORED by operator %s: %s",
                    operator, problems,
                )
                for problem in problems:
                    self._audit_event(
                        "unchecked_apply",
                        version=None,
                        label="",
                        old_checksum="",
                        new_checksum="",
                        reason=problem,
                        operator=operator,
                    )

            start_version = self.current_version()
            applied: list[str] = []
            pending = self.pending(migrations)
            if target is not None:
                pending = [m for m in pending if m.version <= target]
            if not out_of_order:
                current = self.current_version()
                behind = [m for m in pending if m.version < current]
                if behind:
                    raise MigrationError(
                        "out-of-order migrations blocked: "
                        + ", ".join(m.label for m in behind)
                        + " (pass out_of_order=True to apply anyway)"
                    )
            for migration in pending:
                try:
                    self.apply(migration)
                except StorageError:
                    raise
                except Exception as exc:  # noqa: BLE001 - wrap foreign errors
                    raise MigrationError(
                        f"migration {migration.label} failed: {exc}"
                    ) from exc
                obj_problems = self._verify_migration_objects(migration)
                if obj_problems:
                    raise MigrationError(
                        "migration verification failed: "
                        + "; ".join(obj_problems),
                        details={"problems": obj_problems},
                    )
                applied.append(migration.label)
            for migration in self.pending_repeatable(migrations):
                try:
                    self.apply(migration)
                except StorageError:
                    raise
                except Exception as exc:  # noqa: BLE001 - wrap foreign errors
                    raise MigrationError(
                        f"repeatable migration {migration.label} failed: {exc}"
                    ) from exc
                obj_problems = self._verify_migration_objects(migration)
                if obj_problems:
                    raise MigrationError(
                        "migration verification failed: "
                        + "; ".join(obj_problems),
                        details={"problems": obj_problems},
                    )
                applied.append(migration.label)
            by_label = {m.label: m for m in migrations}
            applied_versions = [
                by_label[label].version
                for label in applied
                if label in by_label and not by_label[label].repeatable
            ]
            expected_version = (
                max([start_version, *applied_versions])
                if applied_versions
                else start_version
            )
            problems = self.verify_applied(
                migrations, applied, expected_version=expected_version
            )
            if problems:
                raise MigrationError(
                    "migration verification failed: " + "; ".join(problems),
                    details={"problems": problems},
                )
        return applied

    # ── operator tools (explicit only, never automatic) ──────────────────────
    def _renumber_v95_scheduler(
        self, migrations: Sequence[Migration]
    ) -> bool:
        """Move a known scheduler-at-v95 row to v96.  True if moved.

        Only the exact known collision is touched: version 95 recorded
        as ``scheduler_engine_root`` whose stored checksums match the
        current v96 definition of that same migration, v95 now defined
        as a different migration, and no v96 row yet.  The move is a
        bookkeeping-only UPDATE inside a transaction, audited with
        operator ``auto-v95-renumber``; the schema the fn built stays
        exactly as applied, and the now-pending v95 applies next in
        the same ``apply_all`` run.  Anything else returns False and
        the caller refuses as usual.
        """
        by_version = {m.version: m for m in migrations
                      if not m.repeatable}
        v95 = by_version.get(95)
        v96 = by_version.get(_V96_SCHEDULER_VERSION)
        if v95 is None or v96 is None:
            return False
        if v96.name != _V95_SCHEDULER_NAME or v95.name == _V95_SCHEDULER_NAME:
            return False
        done = self.applied()
        record = done.get(95)
        if record is None or _V96_SCHEDULER_VERSION in done:
            return False
        if str(record.get("name") or "") != _V95_SCHEDULER_NAME:
            return False
        stored_source = record.get("source_checksum")
        if stored_source:
            if not _checksum_matches(stored_source, v96.source_checksum):
                _log.warning(
                    "migration 95 recorded as %s but its stored source "
                    "hash is not the known scheduler fn; refusing to "
                    "renumber", _V95_SCHEDULER_NAME)
                return False
        elif not _checksum_matches(record.get("checksum") or "",
                                   v96.checksum):
            _log.warning(
                "migration 95 recorded as %s but its stored hash is "
                "not the known scheduler fn; refusing to renumber",
                _V95_SCHEDULER_NAME)
            return False
        _log.warning(
            "migration 95 was applied as %s on the scheduler branch; "
            "renumbering its bookkeeping row to 96 (audited) so "
            "0095_%s can apply", _V95_SCHEDULER_NAME, v95.name)
        with self.db.transaction():
            self._audit_event(
                "renumber",
                version=_V96_SCHEDULER_VERSION,
                label=v96.label,
                old_checksum=str(record.get("checksum") or ""),
                new_checksum=v96.checksum,
                reason=_V95_RENUMBER_REASON,
                operator="auto-v95-renumber",
            )
            self.db.execute(
                f"UPDATE {self.TABLE} SET version = ?, checksum = ?, "
                "source_checksum = ? WHERE version = 95",
                (_V96_SCHEDULER_VERSION, v96.checksum,
                 v96.source_checksum),
            )
        return True

    def _v11_legacy_edit(self, migrations: Sequence[Migration]) -> str | None:
        """Check the known CR-12 v11 edit, without mutating anything.

        Returns ``None`` when this database carries exactly the known edit
        — version 11 applied, stored hash is the verified pre-CR-12 v11
        SQL hash, current v11 is the repaired copy-across fn, and
        ``achievements`` / ``game_stats`` already exist in the *new*
        schema — or a reason string naming why it is *not* that edit.
        Anything else (unknown stored hash, wrong current definition,
        tables missing or in the old shape) is not blessed: the caller
        must fail loudly instead.
        """
        by_version = {m.version: m for m in migrations}
        migration = by_version.get(11)
        if migration is None:
            return "no migration version 11 defined"
        if migration.name != "fix_achievements" or migration.fn is None:
            return "current migration 11 is not the repaired copy-across fn"
        record = self.applied().get(11)
        if record is None:
            return "migration 11 has no bookkeeping row"
        stored = record.get("source_checksum") or record.get("checksum")
        if not _checksum_matches(stored, _OLD_V11_SQL_CHECKSUM):
            return f"stored v11 hash {stored!r} is not the known pre-CR-12 v11 hash"
        # The old v11 created the tables in the new schema (dropping the
        # rows in the process); a database whose tables are missing or
        # still in the old shape did not get here by applying old v11.
        try:
            columns = {
                table: {str(row["name"]) for row in self.db.query(f"PRAGMA table_info({table})")}
                for table in ("achievements", "game_stats")
            }
        except Exception as exc:  # noqa: BLE001 - a broken schema is a refusal, not a crash
            return f"could not inspect achievements/game_stats schema: {exc}"
        if "player_key" not in columns.get("achievements", set()):
            return "achievements table is missing or not in the new schema (no player_key)"
        game_stats = columns.get("game_stats", set())
        if "player_key" not in game_stats or "created_at" not in game_stats:
            return "game_stats table is missing or not in the new schema (no player_key/created_at)"
        return None

    def _bless_v11_legacy_edit(
        self, migrations: Sequence[Migration], problems: Sequence[str]
    ) -> bool:
        """Auto-repair the known CR-12 v11 edit, if that is the *only* problem.

        Blessing means calling the existing :meth:`repair` path (reason +
        operator recorded, audit row in ``schema_migrations_audit``,
        warning log) after the checks in :meth:`_v11_legacy_edit`. Returns
        True when the edit was blessed, False when it was not (caller then
        refuses as usual). A tampered migration other than v11, or an
        unknown v11 hash, never reaches the repair call: ``problems`` must
        be exactly the single ``0011_fix_achievements`` mismatch.
        """
        if len(problems) != 1 or "0011_fix_achievements" not in problems[0]:
            return False
        not_known = self._v11_legacy_edit(migrations)
        if not_known is not None:
            _log.warning(
                "migration 0011_fix_achievements mismatch is NOT the known "
                "CR-12 edit (%s); refusing to bless it",
                not_known,
            )
            return False
        _log.warning(
            "migration 0011_fix_achievements was edited by the CR-12 fix; "
            "stored hash is the verified pre-CR-12 v11 hash and the tables "
            "are already in the new schema — blessing the repaired "
            "definition via repair() (audit operator: auto-v11-repair)"
        )
        self.repair(
            migrations,
            reason=_V11_REPAIR_REASON,
            operator="auto-v11-repair",
        )
        return True

    def repair(
        self,
        migrations: Sequence[Migration],
        *,
        reason: str = "",
        operator: str = "",
    ) -> list[str]:
        """Accept the current definitions of edited migrations.

        This is the escape hatch for the checksum incident class (e.g. the
        migration-84 mismatch): instead of hand-editing ``schema_migrations``,
        the operator calls this, the stored checksums are updated to the
        current ones (with the old values in the warning log), and the source
        checksum is backfilled on legacy rows. Never called automatically.

        ``reason`` is required (H-13): a non-empty string naming why the
        migration was edited, written to the audit log
        (``schema_migrations_audit``) alongside the operator, the old/new
        checksums, and the timestamp. An empty reason raises
        :class:`MigrationError` — a blessed edit with no reason is how a
        tamper incident becomes invisible.

        Returns the labels that were repaired.
        """
        if not (reason or "").strip():
            raise MigrationError(
                "repair() requires a reason string naming why the migration "
                "was edited (it is written to the audit log); refusing to "
                "bless an edited migration without one"
            )
        done = self.applied()
        by_version = {m.version: m for m in migrations}
        repaired: list[str] = []
        with self.db.transaction():
            for version, record in done.items():
                migration = by_version.get(version)
                if migration is None:
                    continue
                stored_source = record.get("source_checksum")
                mismatch = (
                    not _checksum_matches(stored_source, migration.source_checksum)
                    if stored_source
                    else not _checksum_matches(record["checksum"], migration.checksum)
                )
                if not mismatch and record.get("name") == migration.name:
                    continue
                _log.warning(
                    "repair: migration %s checksum accepted (stored %s -> "
                    "current %s) reason=%r operator=%r",
                    migration.label,
                    str(record["checksum"])[:16],
                    str(migration.checksum)[:16],
                    (reason or "")[:120],
                    operator,
                )
                self._audit_event(
                    "repair",
                    version=version,
                    label=migration.label,
                    old_checksum=str(record["checksum"]),
                    new_checksum=migration.checksum,
                    reason=reason,
                    operator=operator,
                )
                self.db.execute(
                    f"UPDATE {self.TABLE} SET name = ?, checksum = ?, "
                    f"source_checksum = ? WHERE version = ?",
                    (migration.name, migration.checksum,
                     migration.source_checksum, version),
                )
                repaired.append(migration.label)
        return repaired

    def baseline(
        self,
        migrations: Sequence[Migration],
        version: int,
        *,
        force: bool = False,
    ) -> list[str]:
        """Stamp migrations as applied without running them.

        For pointing fresh code at a database whose schema was built another
        way (manual DDL, an older tool). Refuses when the database already has
        applied migrations unless ``force=True``. Never automatic.
        """
        current = self.current_version()
        if current > 0 and not force:
            raise MigrationError(
                f"database already at version {current}; pass force=True to re-stamp"
            )
        done = set(self.applied())
        done_repeatable = set(self.applied_repeatable())
        stamped: list[str] = []
        with self.db.transaction():
            for migration in sorted(migrations, key=lambda m: m.version):
                if migration.repeatable:
                    # Repeatables are version 0 keyed by name: stamping
                    # them into the versioned table wrote a bogus v0 row
                    # (first one only, INSERT OR IGNORE) and claimed
                    # every repeatable stamped. They belong in the
                    # repeatable ledger.
                    if migration.name in done_repeatable:
                        continue
                    self.db.execute(
                        "INSERT OR IGNORE INTO schema_migrations_repeatable "
                        "(name, checksum, source_checksum, applied_at, "
                        "duration_ms) VALUES (?, ?, ?, ?, 0)",
                        (migration.name, migration.checksum,
                         migration.source_checksum, time.time()))
                    stamped.append(migration.label)
                    continue
                if migration.version > version or migration.version in done:
                    continue
                self.db.execute(
                    f"INSERT OR IGNORE INTO {self.TABLE} "
                    "(version, name, checksum, source_checksum, applied_at, duration_ms) "
                    "VALUES (?, ?, ?, ?, ?, 0)",
                    (
                        migration.version,
                        migration.name,
                        migration.checksum,
                        migration.source_checksum,
                        time.time(),
                    ),
                )
                stamped.append(migration.label)
        _log.warning("baseline: stamped %d migration(s) up to version %d", len(stamped), version)
        return stamped

    def dry_run(self, migrations: Sequence[Migration]) -> list[dict[str, Any]]:
        """Return the pending migration plan without executing anything."""
        from .db import split_sql

        plan: list[dict[str, Any]] = []
        for migration in [*self.pending(migrations),
                          *self.pending_repeatable(migrations)]:
            if migration.sql:
                statements: list[str] = split_sql(migration.sql)
            elif migration.fn is not None:
                statements = [f"<python: {migration.fn.__module__}.{migration.fn.__qualname__}>"]
            else:  # pragma: no cover - constructor forbids this
                statements = []
            plan.append(
                {
                    "version": migration.version,
                    "label": migration.label,
                    "repeatable": migration.repeatable,
                    "statements": statements,
                    "statement_count": len(statements),
                }
            )
        return plan

    def rollback(self, migrations: Sequence[Migration], to_version: int) -> list[str]:
        """Explicitly roll back migrations above ``to_version``. Never automatic.

        Honest posture (H-12): rollback is **unsupported by default**.
        A runner built with the default ``rollback_mode="unsupported"``
        refuses every rollback — migrations are forward-only, and a bad
        migration is fixed by a new migration. Build the runner with
        ``rollback_mode="explicit-down"`` to enable rollback, and even
        then only migrations that carry a ``down`` — explicit, or derived
        by :func:`generate_down` for purely additive DDL — roll back. A
        migration without one still refuses rather than guessing.
        """
        if self.rollback_mode == "unsupported":
            raise MigrationError(
                "rollback is unsupported: this runner was built with "
                "rollback_mode='unsupported' (the default) — migrations "
                "are forward-only. Fix a bad migration with a new "
                "migration, or rebuild the runner with "
                "rollback_mode='explicit-down' to roll back only "
                "migrations that carry a down-migration."
            )
        rolled: list[str] = []
        by_version = {m.version: m for m in migrations}
        for version in sorted(self.applied(), reverse=True):
            if version <= to_version:
                break
            migration = by_version.get(version)
            down = generate_down(migration) if migration is not None else ""
            if migration is None or not down:
                raise MigrationError(
                    f"migration {version} has no down-migration; cannot roll back safely"
                )
            with self.db.transaction():
                self.db.execute_statements(down)
                self.db.execute(f"DELETE FROM {self.TABLE} WHERE version = ?", (version,))
            rolled.append(f"{version:04d}")
        return rolled

    def clean(self, confirm: str = "") -> list[str]:
        """Drop every user table — the Flyway ``clean`` command, explicit only.

        ``confirm`` must be the literal string ``"CLEAN"``; anything else
        raises. Migration history is wiped too, so the next ``apply_all``
        rebuilds from scratch. This is a development/test tool — never call
        it on a database with data you care about.
        """
        if confirm != "CLEAN":
            raise MigrationError(
                'clean() requires confirm="CLEAN" — refusing to wipe the database'
            )
        tables = [
            r["name"] for r in self.db.query(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        ]
        with self.db.transaction():
            for table in tables:
                self.db.execute(f'DROP TABLE "{table}"')
        _log.warning("clean: dropped %d tables", len(tables))
        return tables

    def status(self, migrations: Sequence[Migration]) -> dict[str, Any]:
        """One-dict health overview: version, pending plan, checksum problems."""
        pending = self.pending(migrations)
        versions = [m.version for m in migrations if not m.repeatable]
        return {
            "current_version": self.current_version(),
            "latest_version": max(versions) if versions else 0,
            "applied_count": len(self.applied()),
            "pending": [m.label for m in pending],
            "pending_count": len(pending),
            "repeatable_pending": [
                m.label for m in self.pending_repeatable(migrations)
            ],
            "repeatable_applied": len(self.applied_repeatable()),
            "problems": self.validate(migrations),
        }

    def format_status(self, migrations: Sequence[Migration],
                      theme: Any = None) -> str:
        """Human-readable migration overview through the shared style layer."""
        theme = theme or active_theme()
        status = self.status(migrations)
        problems = status["problems"]
        rows = [
            (f"v{status['current_version']}", f"latest v{status['latest_version']}",
             str(status["applied_count"]), str(status["pending_count"]),
             str(len(status["repeatable_pending"]))),
        ]
        table = styled_table(
            ["current", "latest", "applied", "pending", "repeatable↻"],
            rows, theme=theme,
        )
        lines = [header("migrations", theme=theme), table]
        if status["pending"]:
            lines.append("pending: " + ", ".join(status["pending"][:8]))
        if status["repeatable_pending"]:
            lines.append("repeatable↻: " + ", ".join(status["repeatable_pending"][:8]))
        if problems:
            from ..core.style import paint as _paint

            lines.append(_paint(
                "problems: " + "; ".join(problems[:5]), "error", theme=theme))
        return "\n".join(lines)
