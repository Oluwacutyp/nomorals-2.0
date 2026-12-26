"""Compat snapshot department: durable environment census history.

The probe pipeline answers "is X installed *now*"; this specialist
answers "what changed since last time, and can we prove it".  A
snapshot is the full feature/binary census (presence + version +
version verdict) captured as schema-versioned JSON with an atomic
write, v0 -> v1 migration, corrupt-file quarantine + rebuild, a
bounded history ring, and a structural diff (gained / lost /
version-changed / verdict-changed) between any two snapshots or a
snapshot and the live census.  Diffing many snapshot pairs fans out
on parallel lanes with per-pair ordering and error isolation; a
single owner diff never queues behind a batch.

State lives at ``$NM_COMPAT_SNAPSHOT`` (owner override, unlimited)
or ``$NM_HOME/compat/snapshots.json``.  Outcomes record into the
shared department-learning contract under true labels (a lost
feature is a failure slice, never dressed as success), fail-open:
learning never breaks a snapshot.  Truly free: snapshots report and
remember; they never gate, install, or remove anything.

Standalone: ``python -m nomorals.compat.snapshot
[demo|doctor|health|capture|history|diff]`` (temp state for demo).
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT", "SCHEMA", "SNAPSHOT_SCHEMA", "capture_snapshot",
    "diff_snapshots", "diff_many", "snapshot_history", "prune_history",
    "load_store", "save_store", "inspect_store", "store_path",
    "health", "metrics", "learning_stats",
    "qa_self_check", "self_proof", "main",
]

DEPARTMENT = "compat"
SCHEMA = "nomorals.compat.snapshot/v1"
SNAPSHOT_SCHEMA = 1
_DEFAULT_KEEP = 50

_METRICS: dict[str, Any] = {
    "captures": 0, "diffs": 0, "failures": 0, "quarantines": 0,
    "migrations": 0, "last_capture_at": None, "last_diff_at": None,
}


def _record(action: str, success: bool, *, detail: str = "",
            status: str | None = None) -> None:
    """Record one snapshot outcome, true labels, fail-open."""
    try:
        from . import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks state
        pass


def metrics() -> dict[str, Any]:
    """Snapshot counters: captures, diffs, failures, recovery."""
    return {**_METRICS, "department": DEPARTMENT, "schema": SCHEMA}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats for compat (fail-open)."""
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        return {"department": DEPARTMENT,
                "shared": department_learning_stats(DEPARTMENT),
                "evolution_targets": evolution_targets(5)}
    except Exception as exc:  # noqa: BLE001 — honest absence
        return {"department": DEPARTMENT, "known": False,
                "error": str(exc)}


def store_path(path: str | Path | None = None) -> Path:
    """Snapshot store path: explicit > owner env > NM_HOME default.

    A blank explicit path is refused by name and a blank env seam
    (``NM_COMPAT_SNAPSHOT``/``NM_HOME``) is unset — neither ever
    resolves to the cwd.
    """
    if path is not None:
        if not isinstance(path, (str, os.PathLike)):
            raise TypeError("snapshot path must be a path string")
        if not str(path).strip():
            raise ValueError("snapshot path must not be blank")
        return Path(str(path).strip()).expanduser()
    override = os.environ.get("NM_COMPAT_SNAPSHOT", "").strip()
    if override:
        return Path(override)
    home = os.environ.get("NM_HOME", "").strip() or str(
        Path.home() / ".nomorals")
    return Path(home) / "compat" / "snapshots.json"


def _empty_store() -> dict[str, Any]:
    """A fresh schema-v1 store."""
    return {"schema": SNAPSHOT_SCHEMA, "snapshots": []}


def _migrate(raw: Any) -> tuple[dict[str, Any], bool]:
    """Migrate a v0 store (bare snapshot list) to v1; report if done."""
    if isinstance(raw, list):  # v0: snapshots with no envelope
        if not all(isinstance(s, dict) for s in raw):
            raise ValueError("snapshot store rows must be objects")
        return {"schema": SNAPSHOT_SCHEMA, "snapshots": raw}, True
    if isinstance(raw, dict) and isinstance(raw.get("snapshots"), list):
        if not all(isinstance(s, dict) for s in raw["snapshots"]):
            raise ValueError("snapshot store rows must be objects")
        migrated = raw.get("schema") != SNAPSHOT_SCHEMA
        return {"schema": SNAPSHOT_SCHEMA,
                "snapshots": raw["snapshots"]}, migrated
    raise ValueError("snapshot store has no snapshots list")


def _symlinked(target: Path) -> bool:
    """Store, its directory or its home is a symlink (refused)."""
    return any(part.is_symlink() for part in
               (target, target.parent, target.parent.parent))


def inspect_store(path: str | Path | None = None) -> dict[str, Any]:
    """Read-only store verdict; creates, moves and empties nothing.

    ``state``: ``absent`` | ``ok`` | ``corrupt`` | ``unreadable`` |
    ``symlink``.  Reads and write preflights name a damaged store
    unavailable instead of quarantining it away or silently
    emptying the owner's census history.
    """
    target = store_path(path)
    if _symlinked(target):
        return {"state": "symlink", "count": 0,
                "store": _empty_store()}
    if not target.is_file():
        return {"state": "absent", "count": 0,
                "store": _empty_store()}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        store, _migrated = _migrate(raw)
    except OSError:
        return {"state": "unreadable", "count": 0,
                "store": _empty_store()}
    except ValueError:
        return {"state": "corrupt", "count": 0,
                "store": _empty_store()}
    return {"state": "ok", "count": len(store["snapshots"]),
            "store": store}


def _require_usable_store(path: str | Path | None) -> dict[str, Any]:
    """Inspected store, or a named refusal before any file touch."""
    verdict = inspect_store(path)
    if verdict["state"] == "symlink":
        raise ValueError("snapshot store must not be a symlink")
    if verdict["state"] in ("corrupt", "unreadable"):
        raise ValueError("snapshot store is damaged; quarantined "
                         "by name, refusing to empty it")
    return verdict["store"]


def load_store(path: str | Path | None = None) -> dict[str, Any]:
    """Load the store, migrating v0 and quarantining corruption.

    A corrupt store is moved aside (``.corrupt-<ts>``) and rebuilt
    empty — recovery is reported in metrics, never a silent loss
    and never a crash on the owner's census history.
    """
    target = store_path(path)
    if _symlinked(target):
        raise ValueError("snapshot store must not be a symlink")
    if not target.is_file():
        return _empty_store()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        store, migrated = _migrate(raw)
    except (OSError, ValueError) as exc:
        quarantine = target.with_suffix(
            f".corrupt-{int(time.time())}.json")
        try:
            target.replace(quarantine)
        except OSError:
            pass
        _METRICS["quarantines"] += 1
        _METRICS["failures"] += 1
        _record("snapshot_load", False,
                detail=f"corrupt store quarantined: {exc}",
                status="errored")
        return _empty_store()
    if migrated:
        _METRICS["migrations"] += 1
    return store


def save_store(store: dict[str, Any],
               path: str | Path | None = None) -> Path:
    """Persist the store atomically (tmp + replace, same directory)."""
    if not isinstance(store, dict) or not isinstance(
            store.get("snapshots"), list) or not all(
            isinstance(s, dict) for s in store["snapshots"]):
        raise TypeError("store must hold a snapshots list of objects")
    target = store_path(path)
    if _symlinked(target):
        raise ValueError("snapshot store must not be a symlink")
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema": SNAPSHOT_SCHEMA,
               "snapshots": list(store.get("snapshots") or [])}
    fd, tmp = tempfile.mkstemp(dir=str(target.parent),
                               prefix=".snapshots-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def _census_rows(census: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Normalise a probe_all census into name -> row for diffing."""
    if not isinstance(census, dict):
        raise TypeError("census must be a dict")
    if census.get("summary") is not None and not isinstance(
            census["summary"], dict):
        raise TypeError("census summary must be a dict")
    rows: dict[str, dict[str, Any]] = {}
    for kind in ("features", "binaries"):
        entries = census.get(kind)
        if entries is None:
            entries = []
        if isinstance(entries, (str, bytes, dict)) or not isinstance(
                entries, (list, tuple)):
            raise TypeError(f"census {kind} must be a list of rows")
        for row in entries:
            if not isinstance(row, dict) or not isinstance(
                    row.get("name"), str) or not row["name"].strip():
                raise ValueError(f"census {kind} rows need a name")
            present = row.get("present", row.get("available"))
            if present is None and "path" in row:
                if row["path"] is not None and not isinstance(
                        row["path"], str):
                    raise TypeError("census path must be a string")
                present = row["path"] is not None
            if not isinstance(present, bool):
                raise TypeError("census present must be a boolean")
            for field in ("version", "version_status"):
                if row.get(field) is not None and not isinstance(
                        row[field], str):
                    raise TypeError(f"census {field} must be a string")
            rows[f"{kind[:-1]}:{row['name']}"] = {
                "kind": kind[:-1], "name": row["name"],
                "present": present,
                "version": row.get("version"),
                "version_status": row.get("version_status"),
            }
    return rows


def capture_snapshot(path: str | Path | None = None, *,
                     census: dict[str, Any] | None = None,
                     label: str = "", keep: int = _DEFAULT_KEEP,
                     record: bool = True) -> dict[str, Any]:
    """Capture the live census (or an injected one) into history.

    ``keep`` bounds the history ring (owner override; ``0`` or
    negative means unlimited).  Returns the snapshot plus the diff
    against the previous snapshot, so a capture immediately answers
    "what changed".
    """
    if not isinstance(label, str):
        raise TypeError("label must be a string")
    if isinstance(keep, bool) or not isinstance(keep, int):
        raise TypeError("keep must be an integer")
    if not isinstance(record, bool):
        raise TypeError("record must be a boolean")
    if census is not None:
        _census_rows(census)  # validate before touching the store
    _require_usable_store(path)
    started = time.perf_counter()
    try:
        if census is None:
            from .department import probe_all

            census = probe_all(record=False)
        snapshot = {
            "captured_at": time.time(), "label": label,
            "schema": SNAPSHOT_SCHEMA,
            "summary": dict(census.get("summary") or {}),
            "rows": _census_rows(census),
        }
        store = load_store(path)
        previous = store["snapshots"][-1] if store["snapshots"] else None
        store["snapshots"].append(snapshot)
        if keep and keep > 0:
            store["snapshots"] = store["snapshots"][-keep:]
        save_store(store, path)
    except Exception as exc:
        _METRICS["failures"] += 1
        if record:
            _record("snapshot_capture", False,
                    detail=f"errored: {type(exc).__name__}: {exc}",
                    status="errored",
                    )
        raise
    _METRICS["captures"] += 1
    _METRICS["last_capture_at"] = snapshot["captured_at"]
    diff = diff_snapshots(previous, snapshot) if previous else None
    lost = len(diff["lost"]) if diff else 0
    if record:
        _record("snapshot_capture", lost == 0,
                detail=f"rows={len(snapshot['rows'])} lost={lost}",
                status=None if lost == 0 else "failure")
    return {"ok": True, "snapshot": snapshot, "diff": diff,
            "history": len(store["snapshots"]),
            "elapsed_ms": round(
                (time.perf_counter() - started) * 1000.0, 3)}


def diff_snapshots(old: dict[str, Any] | None,
                   new: dict[str, Any] | None) -> dict[str, Any]:
    """Structural diff: gained / lost / version- / verdict-changed."""
    def _rows(snap: Any) -> dict[str, Any]:
        if snap is None:
            return {}
        if not isinstance(snap, dict) or not isinstance(
                snap.get("rows"), dict):
            raise TypeError("snapshot must hold a rows dict")
        for row in snap["rows"].values():
            if not isinstance(row, dict) or not isinstance(
                    row.get("name"), str) or not isinstance(
                    row.get("kind"), str) or not isinstance(
                    row.get("present"), bool):
                raise TypeError("snapshot rows need name/kind and a "
                                "boolean present")
        return dict(snap["rows"])

    old_rows = _rows(old)
    new_rows = _rows(new)
    gained, lost, changed = [], [], []
    for key in sorted(new_rows):
        row = new_rows[key]
        before = old_rows.get(key)
        if row["present"] and not (before and before.get("present")):
            gained.append(row)
        elif before and before.get("present") and row["present"] and (
                before.get("version") != row.get("version")
                or before.get("version_status")
                != row.get("version_status")):
            changed.append({"name": row["name"], "kind": row["kind"],
                            "from_version": before.get("version"),
                            "to_version": row.get("version"),
                            "from_status": before.get("version_status"),
                            "to_status": row.get("version_status")})
    for key in sorted(old_rows):
        row = old_rows[key]
        after = new_rows.get(key)
        if row.get("present") and not (after and after.get("present")):
            lost.append(row)
    _METRICS["diffs"] += 1
    _METRICS["last_diff_at"] = time.time()
    return {"gained": gained, "lost": lost, "changed": changed,
            "unchanged": len(set(old_rows) & set(new_rows))
            - len(changed),
            "ok": not lost}


def diff_many(pairs: Sequence[tuple[dict[str, Any] | None,
                                    dict[str, Any] | None]], *,
              workers: int | None = None) -> list[dict[str, Any]]:
    """Diff many snapshot pairs on parallel lanes, order preserved.

    Lane width: explicit ``workers`` (owner override, ``0`` =
    sized to the work) else machine width capped by the batch; one
    bad pair is isolated as an error row, never sinks the batch.
    """
    if isinstance(pairs, (str, bytes, dict)):
        raise TypeError("pairs must be a sequence of snapshot pairs")
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an integer")
    items = list(pairs)
    if not items:
        return []
    width = len(items) if workers == 0 else max(
        1, min(workers or (os.cpu_count() or 1), len(items)))

    def _one(pair: tuple[Any, Any]) -> dict[str, Any]:
        try:
            return diff_snapshots(pair[0], pair[1])
        except Exception as exc:  # noqa: BLE001 — error isolation
            return {"ok": False, "gained": [], "lost": [],
                    "changed": [], "error": f"{type(exc).__name__}: {exc}"}

    if width == 1:
        return [_one(pair) for pair in items]
    with ThreadPoolExecutor(max_workers=width, work_kind="unknown") as pool:
        return list(pool.map(_one, items))


def snapshot_history(path: str | Path | None = None, *,
                     limit: int = 0) -> dict[str, Any]:
    """History census: count, labels, timestamps, latest summary.

    Read-only: a corrupt store is named, never quarantined away or
    silently emptied by a history read.
    """
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    store = _require_usable_store(path)
    snaps = store["snapshots"]
    shown = snaps[-limit:] if limit and limit > 0 else snaps
    return {"ok": True, "schema": SCHEMA, "count": len(snaps),
            "snapshots": [{"captured_at": s.get("captured_at"),
                           "label": s.get("label", ""),
                           "rows": len(s.get("rows") or {}),
                           "summary": s.get("summary") or {}}
                          for s in shown]}


def prune_history(path: str | Path | None = None, *,
                  keep: int = _DEFAULT_KEEP) -> dict[str, Any]:
    """Prune history to the newest ``keep`` snapshots (0 = all kept)."""
    if isinstance(keep, bool) or not isinstance(keep, int):
        raise TypeError("keep must be an integer")
    store = _require_usable_store(path)
    before = len(store["snapshots"])
    if keep and keep > 0:
        store["snapshots"] = store["snapshots"][-keep:]
        save_store(store, path)
    return {"ok": True, "before": before,
            "after": len(store["snapshots"])}


def health(path: str | Path | None = None) -> dict[str, Any]:
    """Snapshot department health: store, history, metrics, learning."""
    verdict = inspect_store(path)
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "ok": verdict["state"] in ("absent", "ok"),
            "store": str(store_path(path)),
            "store_state": verdict["state"],
            "history": verdict["count"],
            "metrics": metrics(),
            "learning": learning_stats().get("shared", {})}


def qa_self_check() -> dict[str, Any]:
    """QA gate: capture/diff/migration/quarantine/prune on temp state."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    with tempfile.TemporaryDirectory(prefix="compat-snapshot-") as tmp:
        target = Path(tmp) / "snapshots.json"
        census_a = {"summary": {"features_present": 1},
                    "features": [{"name": "alpha", "present": True,
                                  "version": "1.0",
                                  "version_status": "ok"}],
                    "binaries": []}
        census_b = {"summary": {"features_present": 1},
                    "features": [{"name": "alpha", "present": True,
                                  "version": "2.0",
                                  "version_status": "ok"},
                                 {"name": "beta", "present": True,
                                  "version": "0.1",
                                  "version_status": "ok"}],
                    "binaries": []}
        first = capture_snapshot(target, census=census_a, record=False)
        second = capture_snapshot(target, census=census_b, record=False)
        check("capture-history", second["history"] == 2
              and first["diff"] is None)
        check("diff-gained-changed",
              [r["name"] for r in second["diff"]["gained"]] == ["beta"]
              and second["diff"]["changed"][0]["to_version"] == "2.0")
        lost = diff_snapshots(second["snapshot"], first["snapshot"])
        check("diff-lost-is-failure", not lost["ok"]
              and [r["name"] for r in lost["lost"]] == ["beta"])
        check("diff-many-parallel",
              len(diff_many([(first["snapshot"], second["snapshot"])] * 4,
                            workers=0)) == 4)
        target.write_text(json.dumps([first["snapshot"]]),
                          encoding="utf-8")
        check("v0-migration", len(load_store(target)["snapshots"]) == 1)
        target.write_text("{corrupt", encoding="utf-8")
        check("corrupt-quarantine",
              load_store(target)["snapshots"] == []
              and list(Path(tmp).glob("*.corrupt-*.json")))
        capture_snapshot(target, census=census_a, record=False)
        capture_snapshot(target, census=census_b, record=False)
        check("prune", prune_history(target, keep=1)["after"] == 1)
    ok = all(c["ok"] for c in checks)
    _record("snapshot_qa", ok, detail=f"{sum(c['ok'] for c in checks)}"
            f"/{len(checks)} checks",
            status=None if ok else "failure")
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": ok,
            "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: QA green on isolated temp state."""
    qa = qa_self_check()
    proof = {"ok": qa["ok"], "qa": qa, "health": health(
        Path(tempfile.mkdtemp(prefix="compat-snapshot-")) / "s.json")}
    _record("snapshot_self_proof", proof["ok"],
            status=None if proof["ok"] else "failure")
    return proof


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.compat.snapshot [action]``."""
    if isinstance(argv, (str, bytes)):
        print("compat snapshot: argv must be a list of arguments")
        return 2
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.compat.snapshot",
        description="Compat snapshot department standalone proof.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health", "capture", "history",
                 "diff"])
    parser.add_argument("--path", default=None,
                        help="snapshot store path (owner override)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(args.path), indent=2, default=str))
        elif args.action == "capture":
            print(json.dumps(capture_snapshot(args.path),
                             indent=2, default=str))
        elif args.action == "history":
            print(json.dumps(snapshot_history(args.path),
                             indent=2, default=str))
        elif args.action == "diff":
            store = _require_usable_store(args.path)
            snaps = store["snapshots"]
            result = diff_snapshots(snaps[-2] if len(snaps) > 1 else None,
                                    snaps[-1] if snaps else None)
            print(json.dumps(result, indent=2, default=str))
            return 0 if result["ok"] else 1
        elif args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health(args.path)},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        else:
            proof = self_proof()
            print(json.dumps(proof, indent=2, default=str))
            return 0 if proof["ok"] else 1
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        _record("snapshot_main", False,
                detail=f"errored: {type(exc).__name__}: {exc}",
                status="errored")
        print(f"compat snapshot failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
