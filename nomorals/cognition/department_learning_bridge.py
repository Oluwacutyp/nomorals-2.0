"""Bridge: department learning -> living-learning / failure-digest.

Core is L1 and imports nothing outside ``nomorals.core`` (the
frozen layering ratchet), so the shared department-learning
contract (``nomorals.core.department_learning``) cannot import
cognition.  This bridge is the composition seam that lives with
cognition instead:

- :func:`install` registers the forward hook: every graded/access
  department outcome lands in living-learning's store as the same
  ``cog_trajectories`` row ``living_learning.record_action`` would
  write (``task_kind='action:department:<department>'``,
  ``capability=<department>``, ``tool=<action>``; denied as
  ``action:department_access:<department>``, the ``tool_access``
  shape).  ``grade_slices``, lessons, policy weights and the
  failure-digest studio then see department outcomes with
  everything else — one system, no parallel truth.
- :func:`evolution_targets` merges the ledger's per-department
  targets with ``failure_digest.evolution_targets()`` on
  failure-digest's own priority formula, sources tagged.

Runtime wiring is one line at the composition root::

    from nomorals.cognition.department_learning_bridge import install
    install(context)          # or install(db) / install() for
                              # $NM_HOME/nomorals.db if it exists

Honesty rules, inherited from failure-digest: the main database
is never created unbidden (a missing default DB means forwarding
waits, counted as unwired in the ledger metrics), permission /
pending outcomes never forward as success, and forwarding is
fail-open on the ledger's writer thread — department work never
waits on this bridge.

Standalone: ``python -m nomorals.cognition.department_learning_bridge``
runs an isolated proof (temp home + temp DB) and exits 0 only if
forwarding, grading and the merged targets all verify.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Optional, Sequence

from ..core import department_learning as _dl
from ..core.logging_setup import get_logger
from ..core.paths import nm_path
from .trajectories import TrajectoryStore

__all__ = [
    "evolution_targets",
    "health",
    "install",
    "installed",
    "main",
    "uninstall",
]

_log = get_logger(__name__)


class _Bridge:
    """Forward hook with a cached TrajectoryStore (DDL once, not
    per outcome — record_action's per-call store construction is
    the slow path this bridge exists to avoid)."""

    def __init__(self, context_or_db: Any = None) -> None:
        self._target = context_or_db
        self._store: TrajectoryStore | None = None
        self.forwarded = 0
        self.skipped_no_db = 0
        self.errors = 0
        self.installed_at = time.time()

    def _resolve(self) -> TrajectoryStore | None:
        if self._store is not None:
            return self._store
        target = self._target
        if target is None:
            main_db = nm_path("nomorals.db")
            if not main_db.is_file():
                return None  # never create the main DB unbidden
            target = str(main_db)
        db = getattr(target, "db", None)
        self._store = TrajectoryStore(db if db is not None else target)
        return self._store

    def __call__(self, event: dict[str, Any]) -> None:
        label = event.get("label", "")
        if label in ("permission", "pending"):
            return  # core already filters; belt and braces
        store = self._resolve()
        if store is None:
            self.skipped_no_db += 1
            return
        department = event["department"]
        if label == "denied":
            kind = f"department_access:{department}"
            success = False
        else:
            kind = f"department:{department}"
            success = label == "success"
        # Writer thread: sync so the ledger's flush() means the
        # row landed; department callers never wait on this.
        store.record(
            task_kind=f"action:{kind}",
            capability=department,
            tool=event["action"],
            success=success,
            latency_s=(event.get("latency_ms") or 0.0) / 1000.0,
            error="" if success else
            (event.get("detail") or label)[:500],
            sync=True,
        )
        self.forwarded += 1

    def health(self) -> dict[str, Any]:
        return {
            "installed": True,
            "installed_at": self.installed_at,
            "store_resolved": self._store is not None,
            "forwarded": self.forwarded,
            "skipped_no_db": self.skipped_no_db,
            "errors": self.errors,
        }


_BRIDGE: _Bridge | None = None


def install(context_or_db: Any = None) -> dict[str, Any]:
    """Install the forward hook.  Idempotent; returns health.

    ``context_or_db``: runtime context (``.db``), a Database, or a
    DB path.  ``None`` resolves ``$NM_HOME/nomorals.db`` lazily,
    only if it already exists.
    """
    global _BRIDGE
    _BRIDGE = _Bridge(context_or_db)
    _dl.register_forward_hook(_BRIDGE)
    return health()


def uninstall() -> None:
    """Remove the forward hook (ledger keeps journaling locally)."""
    global _BRIDGE
    _BRIDGE = None
    _dl.register_forward_hook(None)


def installed() -> bool:
    """Whether the bridge hook is currently installed."""
    return _BRIDGE is not None


def health() -> dict[str, Any]:
    """Bridge + ledger health, one surface."""
    return {
        "bridge": _BRIDGE.health() if _BRIDGE else
        {"installed": False},
        "ledger": _dl.health(),
    }


def evolution_targets(limit: int = 10,
                      department: str | None = None,
                      context_or_db: Any = None,
                      ) -> list[dict[str, Any]]:
    """One ranking: department ledger + failure-digest targets.

    Same priority formula both sides; sources tagged.  The digest
    side reads only an existing store (injected context/db, the
    installed bridge's target, or an existing
    ``$NM_HOME/nomorals.db``) and degrades to ledger-only,
    honestly, when there is none.
    """
    targets = _dl.evolution_targets(limit, department)
    if department:
        return targets
    target = context_or_db
    if target is None and _BRIDGE is not None:
        target = _BRIDGE._target
    db = getattr(target, "db", None) if target is not None else None
    if db is None and target is None \
            and not nm_path("nomorals.db").is_file():
        return targets
    try:
        from .failure_digest import evolution_targets as _digest

        raw = _digest(db if db is not None else target, limit=limit)
    except Exception as exc:  # noqa: BLE001 - merge degrades honestly
        _log.debug("department bridge digest merge failed: %s", exc)
        return targets
    merged = list(targets)
    for item in raw or []:
        if isinstance(item, dict):
            merged.append({**item, "source": "failure_digest"})
    merged.sort(key=lambda t: (-float(t.get("priority", 0.0)),
                               str(t.get("name", ""))))
    return [{"rank": i + 1, **t}
            for i, t in enumerate(merged[:max(0, limit)])]


def _demo_proof() -> dict[str, Any]:
    """Isolated proof: temp home + temp DB, forward, grade, merge."""
    import tempfile

    from ..storage.db import Database
    from .living_learning import grade_slices

    proof: dict[str, Any] = {"proof": "bridge-standalone"}
    with tempfile.TemporaryDirectory(
            prefix="nm-department-bridge-") as tmp:
        home = Path(tmp)
        _dl.configure(home=home)
        try:
            db = Database(str(home / "nomorals.db"))
            proof["install"] = install(db)["bridge"]
            for _ in range(9):
                _dl.record_outcome("vision", "describe", True)
            _dl.record_outcome("vision", "describe", False,
                               detail="provider error")
            _dl.record_outcome("vision", "fetch", False,
                               detail="permission denied")
            _dl.record_outcome("vision", "fetch", True,
                               detail="permission granted")
            for _ in range(12):
                _dl.record_outcome("wiki", "search", False,
                                   detail="index error")
            proof["flushed"] = _dl.flush()
            slices = {(g["kind"], g["name"]): g
                      for g in grade_slices(db)}
            proof["department_slice"] = slices.get(
                ("department:vision", "describe"))
            proof["access_slice"] = slices.get(
                ("department_access:vision", "fetch"))
            targets = evolution_targets(20, context_or_db=db)
            proof["target_sources"] = sorted(
                {t["source"] for t in targets})
            proof["bridge_health"] = health()["bridge"]
            proof["ok"] = bool(
                proof["flushed"]
                and proof["department_slice"]
                and proof["department_slice"]["n"] == 10
                and proof["access_slice"]
                and proof["access_slice"]["n"] == 1
                and "department_learning" in proof["target_sources"]
                and "failure_digest" in proof["target_sources"])
        finally:
            uninstall()
            _dl.configure(home="")
    return proof


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``[demo|targets|health]`` (demo = isolated proof)."""
    parser = argparse.ArgumentParser(
        prog="nm department-learning-bridge",
        description="Department learning -> living-learning / "
                    "failure-digest bridge.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "targets", "health"])
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action == "demo":
        proof = _demo_proof()
        print(json.dumps(proof, indent=2, sort_keys=True,
                         default=str))
        return 0 if proof["ok"] else 1
    if args.action == "targets":
        print(json.dumps(evolution_targets(args.limit), indent=2,
                         sort_keys=True, default=str))
        return 0
    print(json.dumps(health(), indent=2, sort_keys=True,
                     default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
