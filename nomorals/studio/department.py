"""The studio department as a complete corporation.

The specialists already exist — identity/version/text/path
validation, the manifest contract, the WCAG palette, declarative
panels, trust tiers, owner-set limits, the atomic store + reader,
and the extensions board. This organ is the corporation around
them, composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  responsibility, declared once (:data:`SPECIALISTS`); the health
  surface reports it, QA proves every named module imports.
- **Pipeline lanes** — batch install, package audit and integrity
  verification run on the shared priority lanes
  (``core.lanes.PriorityLaneExecutor``): parallel across packages,
  per-key FIFO for the same package, a reserved owner-interactive
  lane background work can never occupy, aging so nothing starves,
  backpressure instead of silent queue growth. Lane width is
  profile-aware (runtime-tune sizing envelope); capability is
  invariant — every profile installs/audits/verifies the same
  packages, only width adapts. The owner override
  ``NM_STUDIO_WORKERS`` is unlimited (``0`` = sized to the work).
- **State / persistence** — the store's atomic, generation-bumped
  ``state.json`` + hash-verified ``packages/<id>/<version>/`` tree;
  this organ audits that state against the bytes on disk
  (:func:`verify_store`) and recovers explicitly
  (:func:`recover_store`: quarantine, never delete).
- **Metrics / observability** — per-action counters, latencies and
  failures, plus a health/status surface with live caps.
- **Recovery / supervision** — corrupt state, dangling
  enable/theme references, orphan packages and staging debris are
  named by the audit; recovery is an explicit owner action that
  backs up before it touches anything. Metrics/learning failures
  never break store work (fail-open).
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true
  label, lazily and optionally; stats + evolution targets are
  consumed back on the health surface.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.studio`` (demo / doctor / health / json)
  prove the department operable alone: build theme + plug-in +
  resource packages, install them in parallel, enable, theme,
  render the board, audit hashes, corrupt-and-detect, recover,
  and measure parallel-vs-serial audit on the same bytes.

Owner sovereignty: nothing here gates, filters or refuses the
owner's extensions beyond the store's own integrity contract
(hash-verified, path-safe unpacking — protection against hostile
archives, not moral gatekeeping), and every protective cap is
owner-settable to ``0`` = unlimited (``NM_STUDIO_*``).
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import hashlib
import io
import json
import logging
import os
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "ACTIONS",
    "DEPARTMENT",
    "SPECIALISTS",
    "audit_batch",
    "audit_package",
    "department_action",
    "install_batch",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "recover_store",
    "resolve_workers",
    "self_proof",
    "studio_health",
    "suppress_learning",
    "verify_store",
]

DEPARTMENT = "studio"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "identity": {"module": "nomorals.studio.ids",
                 "responsibility": "extension/app id validation, "
                                   "first-party namespaces"},
    "versioning": {"module": "nomorals.studio.version",
                   "responsibility": "strict semver parse + ordering"},
    "text_safety": {"module": "nomorals.studio.text",
                    "responsibility": "display-text validation "
                                      "(invisible/control chars)"},
    "path_safety": {"module": "nomorals.studio.paths",
                    "responsibility": "archive path validation, "
                                      "reserved names, depth bounds"},
    "manifest": {"module": "nomorals.studio.manifest",
                 "responsibility": "craft-extension.json contract, "
                                   "kinds, extension points, "
                                   "provenance"},
    "palette": {"module": "nomorals.studio.palette",
                "responsibility": "theme palettes, WCAG contrast "
                                  "check, per-app overrides"},
    "panels": {"module": "nomorals.studio.panel",
               "responsibility": "declarative plug-in panels, "
                                 "known pages/slots, escaped render"},
    "trust": {"module": "nomorals.studio.tier",
              "responsibility": "host-assigned trust tiers; a "
                                "package never states its own"},
    "limits": {"module": "nomorals.studio.limits",
               "responsibility": "every protective cap owner-"
                                 "settable, 0 = unlimited"},
    "store": {"module": "nomorals.studio.store",
              "responsibility": "atomic state, hash-verified "
                                "bounded unpack, install/remove/"
                                "enable/theme, never-writing reader"},
    "board": {"module": "nomorals.studio.page",
              "responsibility": "extensions board HTML view"},
    "corporation": {"module": "nomorals.studio.department",
                    "responsibility": "lanes, batch pipeline, "
                                      "integrity audit, recovery, "
                                      "metrics, health, learning, "
                                      "QA, standalone proof"},
}

#: Dispatchable department actions (tool/chat surface grammar).
ACTIONS = ("health", "doctor", "metrics", "learning", "verify",
           "recover", "specialists", "help")

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "studio_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           error: str = "") -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))
        if error:
            row["last_error"] = error[:200]


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one studio outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    refused package is a failure of that install attempt, never
    dressed as success; a denied route passes ``status="denied"``).
    Lazy optional import of the shared contract; fail-open —
    learning never breaks store work.
    """
    _count(action, success, latency_ms,
           error="" if success else detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("studio learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    with _lock:
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: list[dict[str, Any]] = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats(DEPARTMENT)
        targets = evolution_targets(department=DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel studio work.

    Precedence: explicit ``workers`` > ``NM_STUDIO_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized to
    the work itself. Capability is invariant: every profile runs
    the same install/audit/verify; only width adapts, never the
    department's completeness (never design down).
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_STUDIO_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
    """Profile-aware lane width from the runtime tune, cached 30 s."""
    now = time.monotonic()
    with _tune_lock:
        if _tune_cache["workers"] is not None \
                and now - _tune_cache["at"] < 30.0:
            return _tune_cache["workers"]
    try:
        from ..core.runtune import build_tune

        sizing = build_tune().sizing
        width = max(int(sizing.tool_batch_width),
                    int(sizing.background_width))
    except Exception:  # noqa: BLE001 — sizing is advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False,
                 key: Callable[[Any], str | None] | None = None,
                 owner: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: items sharing ``key`` run FIFO, never
    overlapping; different keys never wait on each other.
    ``owner=True`` rides the reserved owner-interactive lane that
    background work can never occupy, so the owner never waits
    behind a batch. With ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot instead of sinking
    the batch (recovery); without it the first failure in input
    order raises, deterministically.
    """
    seq = list(items)
    if not seq:
        return []
    width = resolve_workers(workers, items=len(seq))
    if width == 1 or len(seq) == 1:
        out = []
        for item in seq:
            try:
                out.append(fn(item))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out
    try:
        from ..core.lanes import (
            BACKGROUND,
            INTERACTIVE,
            STANDARD,
            PriorityLaneExecutor,
        )
    except Exception:  # noqa: BLE001 — lanes are an accelerator
        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=width,
                                thread_name_prefix="studio-lane", work_kind="unknown") as pool:
            futures = [pool.submit(fn, item) for item in seq]
            return _collect(futures, capture_errors)
    priority = INTERACTIVE if owner else STANDARD
    # Backpressure: bounded standard/background lanes, owner lane
    # unbounded — no artificial limit on the owner, no silent
    # unbounded queue growth for background batches either.
    # Explicit reserve/aging: width already came from the cached
    # tune envelope, so lane construction must not re-probe the
    # machine (that probe cost more than tiny batches save).
    executor = PriorityLaneExecutor(
        workers=width,
        interactive_reserve=max(1, width // 4) if width > 1 else 0,
        aging_s=5.0,
        max_pending={BACKGROUND: 10000, STANDARD: 10000},
        thread_name_prefix="studio-lane", work_kind="unknown")
    try:
        futures = [
            executor.submit(fn, item, priority=priority,
                            key=key(item) if key else None)
            for item in seq]
        return _collect(futures, capture_errors)
    finally:
        executor.shutdown()


def _collect(futures: list[Any], capture_errors: bool) -> list[Any]:
    out = []
    for fut in futures:  # input order, never completion order
        try:
            out.append(fut.result())
        except Exception as exc:  # noqa: BLE001
            if not capture_errors:
                raise
            out.append({"ok": False,
                        "error": f"{type(exc).__name__}: {exc}"})
    return out


# ---------------------------------------------------------------------------
# Batch pipeline: parallel install with per-package failure isolation
# ---------------------------------------------------------------------------

def install_batch(store: Any, packages: Iterable[bytes], *,
                  tier: str = "from-file",
                  workers: int | None = None,
                  owner: bool = False) -> dict[str, Any]:
    """Install many packages in parallel; one bad package never
    sinks the batch and never leaves debris (the store's staged,
    all-or-nothing install is the per-item contract).

    Same-package installs serialise per key (content digest);
    distinct packages run on parallel lanes. Each outcome records
    into department learning under its true label via the store's
    own wiring; the batch summary records once more as a pipeline.
    """
    seq = [bytes(p) for p in packages]
    started = time.perf_counter()

    def _one(data: bytes) -> dict[str, Any]:
        installed = store.install_zip(data, tier=tier)
        return {"ok": True, "id": str(installed.id),
                "version": str(installed.version),
                "kind": str(installed.kind), "name": installed.name}

    results = parallel_map(
        _one, seq, workers=workers, capture_errors=True, owner=owner,
        key=lambda data: hashlib.sha256(data).hexdigest())
    installed = [r for r in results if r.get("ok")]
    failed = [r for r in results if not r.get("ok")]
    elapsed_ms = (time.perf_counter() - started) * 1000
    record_outcome(
        "install_batch", not failed,
        detail=f"{len(installed)}/{len(seq)} installed"
               + (f"; failures: {[f['error'] for f in failed][:3]}"
                  if failed else ""),
        latency_ms=elapsed_ms)
    return {"ok": not failed, "installed": installed,
            "failed": failed, "count": len(seq),
            "workers": resolve_workers(workers, items=len(seq) or 1),
            "elapsed_ms": round(elapsed_ms, 3)}


def audit_package(data: bytes) -> dict[str, Any]:
    """Audit one package archive without installing it.

    Manifest contract, every listed file present with matching
    size + SHA-256, no unlisted payload, theme/panel payloads parse
    under their own contracts. Pure and parallel-safe: this is the
    pre-flight specialist a batch runs before anything lands.
    """
    from .manifest import MANIFEST_NAME, PLUGIN_FILE, THEME_FILE, Manifest
    from .palette import ThemeFile
    from .panel import PanelFile

    problems: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            if MANIFEST_NAME not in names:
                return {"ok": False, "problems": ["manifest missing"]}
            manifest = Manifest.parse(zf.read(MANIFEST_NAME))
            listed = {e.path: e for e in manifest.files}
            for name in names:
                if name != MANIFEST_NAME and name not in listed:
                    problems.append(f"unlisted file: {name}")
            for entry in manifest.files:
                if entry.path not in names:
                    problems.append(f"listed file missing: {entry.path}")
                    continue
                payload = zf.read(entry.path)
                if len(payload) != entry.size:
                    problems.append(f"size mismatch: {entry.path}")
                if hashlib.sha256(payload).hexdigest() != entry.sha256:
                    problems.append(f"sha256 mismatch: {entry.path}")
                if entry.path == THEME_FILE:
                    ThemeFile.parse(payload)
                elif entry.path == PLUGIN_FILE:
                    PanelFile.parse(payload)
    except Exception as exc:  # noqa: BLE001 — audit reports, never raises
        problems.append(f"{type(exc).__name__}: {exc}")
        return {"ok": False, "problems": problems}
    return {"ok": not problems, "id": str(manifest.id),
            "version": str(manifest.version),
            "kind": str(manifest.kind),
            "files": len(manifest.files), "problems": problems}


def audit_batch(packages: Iterable[bytes], *,
                workers: int | None = None) -> dict[str, Any]:
    """Parallel pre-flight audit of many packages, order preserved."""
    seq = [bytes(p) for p in packages]
    started = time.perf_counter()
    results = parallel_map(audit_package, seq, workers=workers,
                           capture_errors=True)
    bad = [r for r in results if not r.get("ok")]
    elapsed_ms = (time.perf_counter() - started) * 1000
    record_outcome("audit_batch", not bad,
                   detail=f"{len(seq) - len(bad)}/{len(seq)} clean",
                   latency_ms=elapsed_ms)
    return {"ok": not bad, "results": results, "count": len(seq),
            "workers": resolve_workers(workers, items=len(seq) or 1),
            "elapsed_ms": round(elapsed_ms, 3)}


# ---------------------------------------------------------------------------
# Integrity audit + recovery over the durable state
# ---------------------------------------------------------------------------

def _root_of(store_or_root: Any) -> Path:
    # Path itself has a ``.root`` attribute ("/"), so the path/str
    # case must be checked before the store case.
    if isinstance(store_or_root, (str, Path)):
        return Path(store_or_root)
    return Path(getattr(store_or_root, "root", store_or_root))


def _verify_one(root: Path, item: Any) -> dict[str, Any]:
    """Verify one installed package's bytes against its manifest."""
    from .manifest import MANIFEST_NAME, PLUGIN_FILE, THEME_FILE, Manifest
    from .palette import ThemeFile
    from .panel import PanelFile

    problems: list[str] = []
    pkg_dir = root / "packages" / str(item.id) / str(item.version)
    if not pkg_dir.is_dir():
        return {"id": str(item.id), "ok": False,
                "problems": ["package directory missing"]}
    manifest_path = pkg_dir / MANIFEST_NAME
    try:
        manifest = Manifest.parse(manifest_path.read_bytes())
    except FileNotFoundError:
        return {"id": str(item.id), "ok": False,
                "problems": ["manifest not persisted (installed "
                             "before manifest persistence); payload "
                             "hashes unverifiable — reinstall to "
                             "restore auditability"]}
    except Exception as exc:  # noqa: BLE001
        return {"id": str(item.id), "ok": False,
                "problems": [f"manifest unreadable: {exc}"]}
    if str(manifest.id) != str(item.id) \
            or str(manifest.version) != str(item.version) \
            or str(manifest.kind) != str(item.kind):
        problems.append("manifest disagrees with state record")
    for entry in manifest.files:
        path = pkg_dir / entry.path
        try:
            payload = path.read_bytes()
        except OSError:
            problems.append(f"file missing: {entry.path}")
            continue
        if len(payload) != entry.size:
            problems.append(f"size mismatch: {entry.path}")
        if hashlib.sha256(payload).hexdigest() != entry.sha256:
            problems.append(f"sha256 mismatch: {entry.path}")
        try:
            if entry.path == THEME_FILE:
                ThemeFile.parse(payload)
            elif entry.path == PLUGIN_FILE:
                PanelFile.parse(payload)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"payload invalid: {entry.path}: {exc}")
    return {"id": str(item.id), "version": str(item.version),
            "kind": str(item.kind), "ok": not problems,
            "problems": problems}


def verify_store(store_or_root: Any, *,
                 workers: int | None = None) -> dict[str, Any]:
    """Integrity audit: state vs bytes, references, orphans, debris.

    Parallel per-package hash verification on lanes; the state
    file, enable/theme references, orphan package folders and
    staging debris are checked against the same truth. Reports —
    never mutates. A damaged state file is named, not hidden
    behind a fabricated empty store.
    """
    from .store import STATE_FILE, State, StateError

    root = _root_of(store_or_root)
    started = time.perf_counter()
    problems: list[str] = []
    try:
        state = State.read(root / STATE_FILE)
    except StateError as exc:
        result = {"ok": False, "root": str(root),
                  "state_error": str(exc), "installed": [],
                  "problems": [f"state unreadable: {exc}"]}
        record_outcome("verify_store", False, detail=str(exc),
                       latency_ms=(time.perf_counter() - started) * 1000)
        return result
    audits = parallel_map(
        lambda item: _verify_one(root, item), state.installed,
        workers=workers, capture_errors=True,
        key=lambda item: str(item.id))
    known = {str(i.id) for i in state.installed}
    for app, ids in sorted(state.enabled.items()):
        for ext_id in sorted(ids):
            if ext_id not in known:
                problems.append(
                    f"enabled reference dangles: {app} -> {ext_id}")
    for app, ext_id in sorted(state.active_theme.items()):
        if ext_id not in known:
            problems.append(
                f"active-theme reference dangles: {app} -> {ext_id}")
        elif not state.is_enabled(app, ext_id):
            problems.append(
                f"active theme not enabled: {app} -> {ext_id}")
    orphans: list[str] = []
    packages_dir = root / "packages"
    if packages_dir.is_dir():
        for child in sorted(packages_dir.iterdir()):
            if child.is_dir() and child.name not in known:
                orphans.append(child.name)
    staging = root / "staging"
    debris = (sorted(p.name for p in staging.iterdir())
              if staging.is_dir() else [])
    bad = [a for a in audits if not a.get("ok")]
    ok = not bad and not problems
    elapsed_ms = (time.perf_counter() - started) * 1000
    record_outcome(
        "verify_store", ok,
        detail=f"{len(audits) - len(bad)}/{len(audits)} packages "
               f"verified; {len(problems)} reference problems; "
               f"{len(orphans)} orphans; {len(debris)} staging debris",
        latency_ms=elapsed_ms)
    return {"ok": ok, "root": str(root),
            "generation": state.generation,
            "installed": audits, "problems": problems,
            "orphan_packages": orphans, "staging_debris": debris,
            "workers": resolve_workers(
                workers, items=len(state.installed) or 1),
            "elapsed_ms": round(elapsed_ms, 3)}


def recover_store(store_or_root: Any, *,
                  quarantine_state: bool = False,
                  clear_staging: bool = False,
                  prune_dangling: bool = False) -> dict[str, Any]:
    """Explicit recovery. Dry by default; never deletes owner data.

    - ``quarantine_state``: a damaged ``state.json`` is renamed to
      ``state.json.quarantine-<ts>`` (kept, inspectable) so the
      store can start clean — only when the audit says it is
      actually damaged.
    - ``clear_staging``: leftover staging folders (interrupted
      installs; by contract they never counted) are removed.
    - ``prune_dangling``: enable/theme references to extensions
      that are not installed are dropped via one atomic,
      generation-bumped state write.
    """
    import shutil

    from .store import STATE_FILE, State, StateError, StudioStore

    root = _root_of(store_or_root)
    started = time.perf_counter()
    actions: list[str] = []
    audit = verify_store(root)
    state_path = root / STATE_FILE
    damaged = "state_error" in audit
    if damaged and quarantine_state and state_path.exists():
        quarantine = root / (
            f"{STATE_FILE}.quarantine-{int(time.time())}")
        os.replace(state_path, quarantine)
        actions.append(f"quarantined damaged state -> {quarantine.name}")
        damaged = False
    if clear_staging:
        staging = root / "staging"
        if staging.is_dir():
            for child in sorted(staging.iterdir()):
                shutil.rmtree(child, ignore_errors=True)
                actions.append(f"cleared staging debris {child.name}")
    if prune_dangling and not damaged:
        try:
            state = State.read(state_path)
        except StateError:
            state = None
        if state is not None:
            known = {str(i.id) for i in state.installed}
            dropped = 0
            for ids in state.enabled.values():
                before = len(ids)
                ids.intersection_update(known)
                dropped += before - len(ids)
            for app in list(state.active_theme):
                if state.active_theme[app] not in known:
                    del state.active_theme[app]
                    dropped += 1
            if dropped:
                store = StudioStore(root=str(root))

                def _prune(fresh: Any) -> int:
                    known_now = {str(i.id) for i in fresh.installed}
                    n = 0
                    for ids in fresh.enabled.values():
                        before = len(ids)
                        ids.intersection_update(known_now)
                        n += before - len(ids)
                    for app in list(fresh.active_theme):
                        if fresh.active_theme[app] not in known_now:
                            del fresh.active_theme[app]
                            n += 1
                    return n

                # Atomic, generation-bumped, under the store lock.
                pruned = store._update(_prune)
                actions.append(
                    f"pruned {pruned} dangling references")
    after = verify_store(root)
    ok = bool(after.get("ok")) and not after.get("staging_debris")
    record_outcome("recover_store", ok,
                   detail="; ".join(actions) or "no recovery needed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": ok, "actions": actions, "before": audit,
            "after": after}


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def _caps() -> dict[str, Any]:
    from . import limits

    out: dict[str, Any] = {}
    for name in limits.__all__:
        try:
            value = getattr(limits, name)()
        except Exception as exc:  # noqa: BLE001 — honest, per-cap
            value = f"unreadable ({exc})"
        out[name] = "unlimited" if value is None else value
    return out


def studio_health(store: Any = None) -> dict[str, Any]:
    """Department health: specialists, store truth, caps, metrics,
    learning, lanes. Never raises; unreadable state is named."""
    from .manifest import EXTENSION_POINTS
    from .store import STUDIO_APP, STUDIO_INTERFACE, STUDIO_VERSION

    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "app": str(STUDIO_APP),
        "app_version": str(STUDIO_VERSION),
        "interface": STUDIO_INTERFACE,
        "kinds": ["theme", "plugin", "resource"],
        "extension_points": dict(EXTENSION_POINTS),
        "specialists": SPECIALISTS,
        "caps": _caps(),
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_STUDIO_WORKERS",
                  "owner_lane": "reserved interactive lane; "
                                "background never occupies it",
                  "per_key_ordering": True,
                  "aging": True, "backpressure": True},
    }
    if store is not None:
        try:
            state = store.state()
            report["store"] = {
                "root": str(_root_of(store)),
                "generation": state.generation,
                "installed": [i.to_json() for i in state.installed],
                "enabled": {app: sorted(ids) for app, ids
                            in state.enabled.items()},
                "active_theme": dict(state.active_theme),
            }
            audit = verify_store(store)
            report["integrity"] = {
                "ok": audit["ok"], "problems": audit["problems"],
                "orphan_packages": audit["orphan_packages"],
                "staging_debris": audit["staging_debris"]}
            if not audit["ok"]:
                report["status"] = "degraded"
        except Exception as exc:  # noqa: BLE001 — health never raises
            report["status"] = "degraded"
            report["store_error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: contracts, refusal paths, lanes, learning wiring."""
    import importlib

    from .ids import ExtensionId
    from .manifest import Manifest, ManifestError
    from .palette import Rgb, contrast_ratio
    from .paths import validate_path
    from .tier import Policy, Tier
    from .version import Version

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    for name, spec in sorted(SPECIALISTS.items()):
        try:
            importlib.import_module(spec["module"])
            check(f"specialist-imports:{name}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist-imports:{name}", False, str(exc))
    check("version-ordering",
          Version.parse("1.10.0") > Version.parse("1.9.9"))
    check("id-validation",
          str(ExtensionId.new("org.example.tone")) == "org.example.tone")
    try:
        ExtensionId.new("Not Valid")
        check("id-refusal", False, "no refusal raised")
    except ValueError:
        check("id-refusal", True)
    check("contrast-wcag",
          contrast_ratio(Rgb.parse("#ffffff"), Rgb.parse("#111111")) > 4.5)
    check("path-safety", validate_path("../escape") is not None
          and validate_path("assets/grain.png") is None)
    policy = Policy.standard()
    check("tier-host-assigned",
          policy.admit(Tier.FROM_FILE) is None
          and policy.check_id(Tier.FROM_FILE,
                              "ai.devon.midnight") is not None)
    try:
        Manifest.parse(b"{}")
        check("manifest-refusal", False, "no refusal raised")
    except ManifestError:
        check("manifest-refusal", True)
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    # Per-key FIFO: same key never overlaps itself.
    seen: list[tuple[str, int]] = []
    guard = threading.Lock()

    def _keyed(item: tuple[str, int]) -> int:
        with guard:
            seen.append(item)
        time.sleep(0.001)
        return item[1]

    parallel_map(_keyed, [("a", i) for i in range(10)]
                 + [("b", i) for i in range(10)],
                 workers=8, key=lambda item: item[0])
    a_order = [n for k, n in seen if k == "a"]
    check("lanes-per-key-fifo", a_order == list(range(10)))
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    failed = record_outcome("qa_self_check_probe", False,
                            detail="deliberate failure-label probe",
                            status="errored")
    check("learning-failure-label",
          failed.get("label") in ("failure", "errored")
          or failed.get("recorded") is False)
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Dispatch surface (what a tool/chat action delegates to)
# ---------------------------------------------------------------------------

def department_action(action: str, *, store: Any = None,
                      **kwargs: Any) -> dict[str, Any]:
    """One dispatch for health/doctor/metrics/learning/verify/
    recover/specialists/help. Unknown actions fail named, and the
    failure teaches (recorded under its true label)."""
    act = (action or "").strip().lower()
    started = time.perf_counter()
    try:
        if act == "help":
            result: dict[str, Any] = {"ok": True, "actions": list(ACTIONS)}
        elif act == "health":
            result = {"ok": True, **studio_health(store)}
        elif act == "doctor":
            qa = qa_self_check()
            result = {"ok": qa["ok"], "qa": qa,
                      "health": studio_health(store)}
        elif act == "metrics":
            result = {"ok": True, **metrics()}
        elif act == "learning":
            result = {"ok": True, **learning_stats()}
        elif act == "specialists":
            result = {"ok": True, "specialists": SPECIALISTS}
        elif act == "verify":
            if store is None:
                raise ValueError("verify needs a store/root")
            result = verify_store(store, **kwargs)
        elif act == "recover":
            if store is None:
                raise ValueError("recover needs a store/root")
            result = recover_store(store, **kwargs)
        else:
            raise ValueError(
                f"unknown studio action {action!r} — "
                + " | ".join(ACTIONS))
    except Exception as exc:  # noqa: BLE001 — named failure surface
        record_outcome(f"department_action:{act or 'unknown'}", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}
    record_outcome(f"department_action:{act}", bool(result.get("ok")),
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


# ---------------------------------------------------------------------------
# Standalone proof: full pipeline + parallel speed proof
# ---------------------------------------------------------------------------

_DARK_THEME = {
    "schema": 1,
    "palette": {
        "dark": True, "background": "#111111", "surface": "#1a1a1a",
        "text": "#f2f2f2", "muted_text": "#c8c8c8", "line": "#333333",
        "accent": "#7fb3ff", "good": "#5fd35f", "warn": "#ffcf5c",
        "bad": "#ff7a7a",
    },
}

_PANEL = {
    "schema": 1, "page": "photo", "slot": "below",
    "title": "Proof notes",
    "blocks": [{"kind": "text", "text": "A panel from the proof."},
               {"kind": "kv", "label": "Source",
                "value": "org.example.proof-notes"}],
}


def _package(ext_id: str, kind: str, files: dict[str, bytes],
             point: str) -> bytes:
    manifest = {
        "schema": 1, "id": ext_id, "name": "Proof " + kind,
        "version": "1.0.0", "kind": kind,
        "publisher": {"name": "Nomorals proof"},
        "description": "Standalone-proof package.",
        "compat": {"studio": ({"interface": 1}
                              if kind == "plugin" else {})},
        "files": [{"path": name,
                   "sha256": hashlib.sha256(data).hexdigest(),
                   "size": len(data)}
                  for name, data in sorted(files.items())],
        "permissions": [], "extension_points": [point],
    }
    files = dict(files)
    files["craft-extension.json"] = json.dumps(manifest).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(files.items()):
            zf.writestr(name, data)
    return buf.getvalue()


def self_proof(*, audit_packages: int = 24) -> dict[str, Any]:
    """Standalone proof in an isolated temp store.

    Build theme + plug-in + resource packages → parallel pre-flight
    audit → parallel batch install (one deliberately broken package
    isolated) → enable → choose theme → reader + board → integrity
    verify → corrupt a payload byte and watch the audit catch it →
    restore, staging-debris recovery → QA. Plus serial-vs-parallel
    audit timing on the same bytes. Raises on any failed step.
    """
    from .page import extensions_board_html
    from .store import StudioStore

    started = time.perf_counter()
    theme_pkg = _package(
        "org.example.proof-midnight", "theme",
        {"theme.json": json.dumps(_DARK_THEME).encode()},
        "studio.theme")
    panel_pkg = _package(
        "org.example.proof-notes", "plugin",
        {"panel.json": json.dumps(_PANEL).encode()}, "photo.panel")
    resource_pkg = _package(
        "org.example.proof-textures", "resource",
        {"assets/grain.bin": b"nomorals-studio-proof" * 512},
        "studio.resource")
    broken_pkg = theme_pkg[: len(theme_pkg) // 2]  # truncated archive

    # Speed proof: same bytes, serial audit vs parallel lanes.
    # Warm lane sizing first so tune probing is not timed.
    resolve_workers(items=audit_packages)
    heavy_pkg = _package(
        "org.example.proof-heavy", "resource",
        {"assets/blob.bin": b"nomorals-studio-proof" * 16384},
        "studio.resource")
    fleet = [heavy_pkg, theme_pkg, panel_pkg, resource_pkg] * (
        audit_packages // 4 + 1)
    fleet = fleet[:audit_packages]
    t0 = time.perf_counter()
    serial = [audit_package(p) for p in fleet]
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel = parallel_map(audit_package, fleet)
    parallel_s = time.perf_counter() - t0
    assert serial == parallel, "parallel audit differs from serial"
    assert all(r["ok"] for r in serial), f"audit failed: {serial}"

    with tempfile.TemporaryDirectory(prefix="nm-studio-proof-") as tmp:
        store = StudioStore(root=str(Path(tmp) / "extensions"))
        batch = install_batch(
            store, [theme_pkg, panel_pkg, resource_pkg, broken_pkg],
            owner=True)
        assert len(batch["installed"]) == 3, batch
        assert len(batch["failed"]) == 1, batch
        store.set_enabled("studio", "org.example.proof-midnight", True)
        store.set_enabled("studio", "org.example.proof-notes", True)
        store.set_active_theme("studio", "org.example.proof-midnight")
        reader = store.reader()
        active = reader.active_theme("studio")
        assert active is not None and active.id.endswith("proof-midnight")
        panels = reader.installed_for("studio", "plugin")
        assert len(panels) == 1, panels
        board = extensions_board_html(store)
        assert "proof-midnight" in board and "Proof theme" in board
        audit = verify_store(store)
        assert audit["ok"], audit
        # Corrupt one payload byte: the audit must catch it by hash.
        payload = (store.package_dir("org.example.proof-textures",
                                     "1.0.0") / "assets" / "grain.bin")
        original = payload.read_bytes()
        payload.write_bytes(b"X" + original[1:])
        caught = verify_store(store)
        assert not caught["ok"], "corruption not detected"
        payload.write_bytes(original)
        assert verify_store(store)["ok"]
        # Staging debris from an interrupted install: recovery clears
        # it explicitly and touches nothing installed.
        debris = Path(tmp) / "extensions" / "staging" / "interrupted"
        debris.mkdir(parents=True)
        (debris / "partial.bin").write_bytes(b"partial")
        recovered = recover_store(store, clear_staging=True)
        assert recovered["ok"] and recovered["actions"], recovered
        qa = qa_self_check()
        assert qa["ok"], qa
        result = {
            "department": DEPARTMENT, "ok": True,
            "installed": [i["id"] for i in batch["installed"]],
            "batch_failed_isolated": len(batch["failed"]),
            "active_theme": active.id,
            "panels_enabled": len(panels),
            "board_rendered": True,
            "integrity_ok": audit["ok"],
            "corruption_detected": True,
            "recovery_actions": recovered["actions"],
            "generation": store.state().generation,
            "speed": {
                "packages": len(fleet),
                "serial_audit_s": round(serial_s, 4),
                "parallel_audit_s": round(parallel_s, 4),
                "speedup": round(serial_s / parallel_s, 2)
                if parallel_s else None,
                "workers": resolve_workers(items=len(fleet)),
                "results_equal": serial == parallel,
                "note": "audit lanes parallelise hash/parse work; "
                        "on a CPU-starved box serial can win for "
                        "tiny packages — measured, not asserted.",
            },
            "qa": qa,
            "health_status": studio_health(store)["status"],
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.studio [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.studio",
        description="Studio department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(studio_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": studio_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"studio department standalone proof: ok "
                  f"({len(proof['installed'])} installed in parallel, "
                  f"{proof['batch_failed_isolated']} broken isolated, "
                  f"theme {proof['active_theme']}, integrity ok, "
                  f"corruption detected, recovery ok, "
                  f"serial audit {sp['serial_audit_s']}s vs parallel "
                  f"{sp['parallel_audit_s']}s (results equal), qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"studio department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
