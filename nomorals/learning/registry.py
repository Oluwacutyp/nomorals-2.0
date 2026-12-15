"""The unified learned-X registry — one durable store for new learning.

Learned state used to be scattered across ~6 stores (error KB JSON,
distillation JSONL, continual store, training runs, ``cog_*`` tables,
research tables, skill tables, mode learning, router ledger, KG).
This registry does not migrate any of them — it is the one store
*new* learning lands in, with, per skill:

* ``source`` — where the technique came from (named URLs, not vibes);
* ``verification`` — the evidence that it actually ran, and when;
* ``verify_path`` — the re-verification path: the dotted path of the
  module's verify function, so the skill can be re-run later and
  demoted to ``stale`` if it stops working.

A skill whose verification failed is recorded as ``rejected``, never
as ``learned`` — the registry is the audit trail for refused claims
too.

Module plug-ins live here as well (``learn_modules``): a module's
interests + verify/implement paths, persisted so the hourly tick can
pick the next capability area without the module being imported in
that process.  :func:`register_module` is the one registration call;
:func:`sync_modules` persists in-memory registrations (made at
import time, before any DB exists) into the table.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from typing import Any

from ..core.ids import new_short_id
from ..core.logging_setup import get_logger
from .config import default_registry_path

__all__ = [
    "LearnedRegistry",
    "ModuleRegistration",
    "register_module",
    "list_modules",
    "sync_modules",
    "resolve_callable",
]

_log = get_logger(__name__)

_REGISTRY_DDL = """
CREATE TABLE IF NOT EXISTS learned_skills (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    module        TEXT NOT NULL,
    capability_area TEXT NOT NULL DEFAULT '',
    technique     TEXT NOT NULL DEFAULT '',
    implementation TEXT NOT NULL DEFAULT '{}',
    sources       TEXT NOT NULL DEFAULT '[]',
    status        TEXT NOT NULL DEFAULT 'learned',
    verification  TEXT NOT NULL DEFAULT '{}',
    verify_path   TEXT NOT NULL DEFAULT '',
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL,
    UNIQUE(module, name)
);
CREATE INDEX IF NOT EXISTS idx_learned_skills_status
    ON learned_skills(status, updated_at);
CREATE TABLE IF NOT EXISTS learn_modules (
    name          TEXT PRIMARY KEY,
    interests     TEXT NOT NULL DEFAULT '[]',
    verify_path   TEXT NOT NULL DEFAULT '',
    implement_path TEXT NOT NULL DEFAULT '',
    registered_at REAL NOT NULL,
    last_attempted_at REAL NOT NULL DEFAULT 0,
    attempts      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS learn_attempts (
    module        TEXT NOT NULL,
    interest      TEXT NOT NULL,
    last_attempted_at REAL NOT NULL DEFAULT 0,
    attempts      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (module, interest)
);
CREATE TABLE IF NOT EXISTS learn_frontier (
    area          TEXT PRIMARY KEY,
    source_url    TEXT NOT NULL DEFAULT '',
    discovered_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS learn_runs (
    id            TEXT PRIMARY KEY,
    area          TEXT NOT NULL,
    started_at    REAL NOT NULL,
    finished_at   REAL NOT NULL DEFAULT 0,
    researched    INTEGER NOT NULL DEFAULT 0,
    extracted     INTEGER NOT NULL DEFAULT 0,
    learned       INTEGER NOT NULL DEFAULT 0,
    rejected      INTEGER NOT NULL DEFAULT 0,
    report        TEXT NOT NULL DEFAULT '{}'
);
"""

#: Statuses a skill can hold.  Only ``learned`` means "this runs and
#: is usable".  ``rejected`` is the honest record of a skill the
#: learner refused to claim; ``stale`` is a learned skill whose
#: re-verification has since failed.
SKILL_STATUSES = ("learned", "rejected", "stale")


def _db_of(context_or_db: Any) -> Any:
    """Accept a Database, a path, or a context carrying ``.db``.

    Same guard as living-learning: a context with no ``.db`` is
    None, never the context itself.
    """
    if context_or_db is None:
        return None
    db = getattr(context_or_db, "db", None)
    if db is not None:
        return db
    if isinstance(context_or_db, (str, os.PathLike)):
        return context_or_db
    if hasattr(context_or_db, "query"):
        return context_or_db  # a Database (or a duck-typed one)
    return None


def _open_db(db_or_path: Any) -> Any:
    """Resolve to a Database; a path string opens the standalone file."""
    db = _db_of(db_or_path)
    if db is None:
        db = default_registry_path()
    if isinstance(db, (str, os.PathLike)):
        from ..storage.db import Database

        path = str(db)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        return Database(path)
    return db


def _dotted_path(fn: Any) -> str:
    """``module:qualname`` for a callable, or the string as given."""
    if isinstance(fn, str):
        return fn.strip()
    if callable(fn):
        return f"{fn.__module__}:{fn.__qualname__}"
    return ""


def resolve_callable(dotted: str) -> Callable | None:
    """Import ``module:qualname``; None when it cannot be resolved."""
    if not dotted or ":" not in str(dotted):
        return None
    module_name, _, qualname = str(dotted).partition(":")
    try:
        import importlib

        obj: Any = importlib.import_module(module_name)
        for part in qualname.split("."):
            obj = getattr(obj, part)
    except Exception as exc:  # noqa: BLE001 - unresolvable is a refusal
        _log.debug("learn resolve %r failed: %s", dotted, exc)
        return None
    return obj if callable(obj) else None


class ModuleRegistration:
    """One plugged-in module: its interests + how to verify it."""

    def __init__(self, name: str, *, interests: Any = (),
                 verify: Any = None, implement: Any = None,
                 registered_at: float | None = None,
                 last_attempted_at: float = 0.0,
                 attempts: int = 0) -> None:
        self.name = str(name or "").strip()
        self.interests = [str(i or "").strip() for i in (interests or ())
                          if str(i or "").strip()]
        self.verify_path = _dotted_path(verify)
        self.implement_path = _dotted_path(implement)
        self.registered_at = (registered_at if registered_at is not None
                              else time.time())
        self.last_attempted_at = float(last_attempted_at or 0.0)
        self.attempts = int(attempts or 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "interests": list(self.interests),
            "verify_path": self.verify_path,
            "implement_path": self.implement_path,
            "registered_at": self.registered_at,
            "last_attempted_at": self.last_attempted_at,
            "attempts": self.attempts,
        }


#: In-process module registrations (made at import time, before any
#: DB exists).  :func:`sync_modules` persists them; the tick reads
#: the table, not this dict, so a module survives a restart.
_MODULES: dict[str, ModuleRegistration] = {}


def register_module(name: str, *, interests: Any = (),
                    verify: Any = None, implement: Any = None,
                    db: Any = None) -> ModuleRegistration:
    """Plug a module into the universal learner — the one call.

    ``name`` is the owning module (``"video"``, ``"music"``, ...).
    ``interests`` are the capability areas the module wants to keep
    learning (the tick picks from these, open-ended — no fixed topic
    list anywhere).  ``verify`` is the module's verify function: it
    takes one skill record (dict) and returns ``{"ok": bool,
    "evidence": str}`` — it must actually RUN the skill; a skill
    whose verify fails (or is missing) is never claimed as learned.
    ``implement`` is optional: a function turning an extracted
    technique (dict) into a concrete implementation recipe; without
    it the learner records a generic recipe the verify function
    interprets.

    Both functions may be passed as callables or as
    ``"module:qualname"`` strings; strings are what gets persisted,
    so a callable is stored by its dotted path.  Pass ``db`` to
    persist immediately; otherwise the registration lives in memory
    until :func:`sync_modules` runs (the tick does this).
    """
    if not str(name or "").strip():
        raise ValueError("register_module needs a module name")
    reg = ModuleRegistration(name, interests=interests,
                             verify=verify, implement=implement)
    _MODULES[reg.name] = reg
    if db is not None:
        try:
            LearnedRegistry(db).upsert_module(reg)
        except Exception as exc:  # noqa: BLE001 - persist is best-effort
            _log.debug("learn register_module persist failed: %s", exc)
    return reg


def list_modules(db: Any = None) -> list[ModuleRegistration]:
    """Registered modules: persisted rows first, then in-memory-only."""
    out: dict[str, ModuleRegistration] = {}
    if db is not None:
        try:
            for reg in LearnedRegistry(db).modules():
                out[reg.name] = reg
        except Exception as exc:  # noqa: BLE001 - read is best-effort
            _log.debug("learn list_modules failed: %s", exc)
    for name, reg in _MODULES.items():
        out.setdefault(name, reg)
    return sorted(out.values(), key=lambda r: r.name)


def sync_modules(db: Any) -> int:
    """Persist every in-memory registration; returns how many synced."""
    if db is None:
        return 0
    registry = LearnedRegistry(db)
    synced = 0
    for reg in list(_MODULES.values()):
        try:
            registry.upsert_module(reg)
            synced += 1
        except Exception as exc:  # noqa: BLE001 - one bad row never fatal
            _log.debug("learn sync_modules %r failed: %s", reg.name, exc)
    return synced


class LearnedRegistry:
    """The unified learned-X registry over one SQLite database."""

    def __init__(self, db_or_path: Any = None) -> None:
        self.db = _open_db(db_or_path)
        self._ensure()

    def _ensure(self) -> None:
        self.db.executescript(_REGISTRY_DDL)

    # ── skills ───────────────────────────────────────────────────────

    def record_skill(self, skill: dict[str, Any]) -> dict[str, Any]:
        """Upsert one skill record (by ``module`` + ``name``).

        ``skill`` carries: name, module, capability_area, technique,
        implementation (dict), sources (list), status, verification
        (dict), verify_path.  Returns the stored record.
        """
        now = time.time()
        name = str(skill.get("name") or "").strip()
        module = str(skill.get("module") or "").strip()
        if not name or not module:
            raise ValueError("record_skill needs a name and a module")
        status = str(skill.get("status") or "learned")
        if status not in SKILL_STATUSES:
            raise ValueError(f"unknown skill status {status!r}")
        row = {
            "id": str(skill.get("id") or new_short_id()),
            "name": name,
            "module": module,
            "capability_area": str(skill.get("capability_area") or ""),
            "technique": str(skill.get("technique") or ""),
            "implementation": skill.get("implementation") or {},
            "sources": skill.get("sources") or [],
            "status": status,
            "verification": skill.get("verification") or {},
            "verify_path": str(skill.get("verify_path") or ""),
            "created_at": float(skill.get("created_at") or now),
            "updated_at": now,
        }
        existing = self.get_skill(module, name)
        if existing is None:
            self.db.execute(
                "INSERT INTO learned_skills (id, name, module,"
                " capability_area, technique, implementation, sources,"
                " status, verification, verify_path, created_at,"
                " updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["id"], row["name"], row["module"],
                 row["capability_area"], row["technique"],
                 json.dumps(row["implementation"]),
                 json.dumps(row["sources"]), row["status"],
                 json.dumps(row["verification"]), row["verify_path"],
                 row["created_at"], row["updated_at"]))
        else:
            row["id"] = existing["id"]
            row["created_at"] = existing["created_at"]
            self.db.execute(
                "UPDATE learned_skills SET technique = ?,"
                " implementation = ?, sources = ?, status = ?,"
                " verification = ?, verify_path = ?,"
                " capability_area = ?, updated_at = ?"
                " WHERE module = ? AND name = ?",
                (row["technique"], json.dumps(row["implementation"]),
                 json.dumps(row["sources"]), row["status"],
                 json.dumps(row["verification"]), row["verify_path"],
                 row["capability_area"], row["updated_at"],
                 module, name))
        return self.get_skill(module, name) or row

    def get_skill(self, module: str, name: str) -> dict[str, Any] | None:
        try:
            rows = self.db.query(
                "SELECT * FROM learned_skills WHERE module = ?"
                " AND name = ?", (str(module), str(name)))
        except Exception:  # noqa: BLE001 - read is best-effort
            return None
        return _skill_row(rows[0]) if rows else None

    def skills(self, *, module: str = "", status: str = "",
               limit: int = 100) -> list[dict[str, Any]]:
        """Skills, most recently updated first (0 = unlimited)."""
        sql = "SELECT * FROM learned_skills"
        params: list[Any] = []
        clauses = []
        if module:
            clauses.append("module = ?")
            params.append(module)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY updated_at DESC"
        if limit and int(limit) > 0:
            sql += " LIMIT ?"
            params.append(int(limit))
        try:
            rows = self.db.query(sql, tuple(params))
        except Exception:  # noqa: BLE001 - read is best-effort
            return []
        return [_skill_row(r) for r in rows]

    def reverify(self, module: str, name: str) -> dict[str, Any]:
        """Re-run a skill's verification path; demote on failure.

        Returns ``{"ok": bool, "status": str, "evidence": str}``.
        A learned skill whose verify now fails becomes ``stale`` —
        the registry never keeps claiming a skill that stopped
        running.  A skill with no resolvable verify path cannot be
        re-verified and is reported as such, not silently kept.
        """
        skill = self.get_skill(module, name)
        if skill is None:
            return {"ok": False, "status": "missing",
                    "evidence": f"no skill {module}:{name} in registry"}
        verify = resolve_callable(skill.get("verify_path") or "")
        if verify is None:
            return {"ok": False, "status": skill["status"],
                    "evidence": "no resolvable verify function — "
                                "re-verification impossible"}
        try:
            result = verify(dict(skill)) or {}
        except Exception as exc:  # noqa: BLE001 - a raising verify fails
            result = {"ok": False, "evidence": f"verify raised: {exc}"}
        ok = bool(result.get("ok")) if isinstance(result, dict) else False
        evidence = str((result or {}).get("evidence") or "")
        verification = {
            "ok": ok, "evidence": evidence,
            "verified_at": time.time(),
            "verifier": skill.get("verify_path") or "",
            "reverify": True,
        }
        new_status = "learned" if ok else "stale"
        self.record_skill({**skill, "status": new_status,
                           "verification": verification})
        return {"ok": ok, "status": new_status, "evidence": evidence}

    # ── modules ──────────────────────────────────────────────────────

    def upsert_module(self, reg: ModuleRegistration) -> None:
        # On conflict only the registration itself (interests,
        # verify/implement paths) updates — attempt telemetry
        # (last_attempted_at, attempts) is owned by the tick and is
        # never reset by a re-registration/sync.
        self.db.execute(
            "INSERT INTO learn_modules (name, interests, verify_path,"
            " implement_path, registered_at, last_attempted_at,"
            " attempts) VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(name) DO UPDATE SET interests = excluded.interests,"
            " verify_path = excluded.verify_path,"
            " implement_path = excluded.implement_path",
            (reg.name, json.dumps(reg.interests), reg.verify_path,
             reg.implement_path, reg.registered_at,
             reg.last_attempted_at, reg.attempts))

    def modules(self) -> list[ModuleRegistration]:
        try:
            rows = self.db.query(
                "SELECT * FROM learn_modules ORDER BY name")
        except Exception:  # noqa: BLE001 - read is best-effort
            return []
        out = []
        for r in rows:
            d = r if isinstance(r, dict) else dict(zip(
                ("name", "interests", "verify_path", "implement_path",
                 "registered_at", "last_attempted_at", "attempts"), r,
                strict=False))
            out.append(ModuleRegistration(
                d["name"],
                interests=json.loads(d.get("interests") or "[]"),
                verify=d.get("verify_path") or "",
                implement=d.get("implement_path") or "",
                registered_at=float(d.get("registered_at") or 0.0),
                last_attempted_at=float(d.get("last_attempted_at") or 0.0),
                attempts=int(d.get("attempts") or 0)))
        return out

    def note_attempt(self, module_name: str, area: str) -> None:
        """Mark one (module, interest) attempted (drives the picker).

        Attempt state is per interest, not per module — otherwise a
        module with five interests would re-pick its alphabetically
        first interest on every tick.
        """
        now = time.time()
        try:
            self.db.execute(
                "INSERT INTO learn_attempts (module, interest,"
                " last_attempted_at, attempts) VALUES (?,?,?,1)"
                " ON CONFLICT(module, interest) DO UPDATE SET"
                " last_attempted_at = excluded.last_attempted_at,"
                " attempts = learn_attempts.attempts + 1",
                (str(module_name), str(area), now))
            self.db.execute(
                "UPDATE learn_modules SET last_attempted_at = ?,"
                " attempts = attempts + 1 WHERE name = ?",
                (now, str(module_name)))
        except Exception as exc:  # noqa: BLE001 - telemetry never fatal
            _log.debug("learn note_attempt failed: %s", exc)

    def last_attempted(self, module_name: str, interest: str) -> float:
        """When (module, interest) was last attempted (0 = never)."""
        try:
            rows = self.db.query(
                "SELECT last_attempted_at FROM learn_attempts"
                " WHERE module = ? AND interest = ?",
                (str(module_name), str(interest)))
        except Exception:  # noqa: BLE001 - read is best-effort
            return 0.0
        if not rows:
            return 0.0
        row = rows[0]
        value = row["last_attempted_at"] if isinstance(row, dict) else row[0]
        return float(value or 0.0)

    # ── frontier + runs ──────────────────────────────────────────────

    def add_frontier(self, area: str, source_url: str = "") -> bool:
        """Record a discovered capability area; False when already known."""
        area = str(area or "").strip()
        if not area:
            return False
        try:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO learn_frontier"
                " (area, source_url, discovered_at) VALUES (?,?,?)",
                (area, str(source_url or ""), time.time()))
            return bool(cur.rowcount)
        except Exception as exc:  # noqa: BLE001 - frontier is best-effort
            _log.debug("learn add_frontier failed: %s", exc)
            return False

    def frontier(self, *, limit: int = 50) -> list[dict[str, Any]]:
        try:
            rows = self.db.query(
                "SELECT area, source_url, discovered_at FROM"
                " learn_frontier ORDER BY discovered_at DESC LIMIT ?",
                (int(limit),))
        except Exception:  # noqa: BLE001 - read is best-effort
            return []
        return [{"area": r[0], "source_url": r[1],
                 "discovered_at": r[2]}
                if not isinstance(r, dict) else
                {"area": r["area"], "source_url": r["source_url"],
                 "discovered_at": r["discovered_at"]} for r in rows]

    def record_run(self, report: dict[str, Any]) -> str:
        run_id = str(report.get("id") or new_short_id())
        try:
            self.db.execute(
                "INSERT OR REPLACE INTO learn_runs (id, area,"
                " started_at, finished_at, researched, extracted,"
                " learned, rejected, report) VALUES (?,?,?,?,?,?,?,?,?)",
                (run_id, str(report.get("area") or ""),
                 float(report.get("started_at") or time.time()),
                 float(report.get("finished_at") or time.time()),
                 int(report.get("researched") or 0),
                 int(report.get("extracted") or 0),
                 int(report.get("learned") or 0),
                 int(report.get("rejected") or 0),
                 json.dumps(report)))
        except Exception as exc:  # noqa: BLE001 - run log never fatal
            _log.debug("learn record_run failed: %s", exc)
        return run_id

    def runs(self, *, limit: int = 20) -> list[dict[str, Any]]:
        try:
            rows = self.db.query(
                "SELECT report FROM learn_runs ORDER BY finished_at"
                " DESC LIMIT ?", (int(limit),))
        except Exception:  # noqa: BLE001 - read is best-effort
            return []
        out = []
        for r in rows:
            raw = r["report"] if isinstance(r, dict) else r[0]
            try:
                out.append(json.loads(raw))
            except (ValueError, TypeError):
                continue
        return out


def _skill_row(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        get = row.get
    else:
        keys = ("id", "name", "module", "capability_area", "technique",
                "implementation", "sources", "status", "verification",
                "verify_path", "created_at", "updated_at")
        get = dict(zip(keys, row, strict=False)).get
    try:
        implementation = json.loads(get("implementation") or "{}")
    except ValueError:
        implementation = {}
    try:
        sources = json.loads(get("sources") or "[]")
    except ValueError:
        sources = []
    try:
        verification = json.loads(get("verification") or "{}")
    except ValueError:
        verification = {}
    return {
        "id": get("id"), "name": get("name"), "module": get("module"),
        "capability_area": get("capability_area") or "",
        "technique": get("technique") or "",
        "implementation": implementation, "sources": sources,
        "status": get("status") or "learned",
        "verification": verification,
        "verify_path": get("verify_path") or "",
        "created_at": float(get("created_at") or 0.0),
        "updated_at": float(get("updated_at") or 0.0),
    }
