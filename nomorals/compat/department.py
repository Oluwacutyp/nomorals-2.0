"""The compat department as a complete corporation.

The probing specialists (feature/binary registries, cached
``available``/``which``/``feature_version``, safe loading, feature
report — all in ``nomorals.compat.__init__``, the package surface
that keeps every flat-module name) already cover the domain verbs.
This organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — the full census (:func:`probe_all`: every
  registered feature + binary) runs on parallel lanes sized by the
  profile-aware runtime tune with an unlimited owner override;
  capability never shrinks with the profile, only lane width
  adapts. Results keep registry order (per-key ordering), one bad
  probe never sinks the census, and a single owner probe never
  waits behind a census (cached probes answer immediately).
- **State / persistence** — probe caches are the department's hot
  state (``available``/``which``/version caches, recovered by
  ``refresh_caches``); the durable ledger is the shared
  department-learning journal + snapshot store under ``$NM_HOME``
  (append-only journal, compaction, corrupt-line recovery) — no
  parallel store of its own.
- **Metrics / observability** — per-action counters, latencies,
  present/missing census, plus a health/status surface
  (:func:`compat_health`).
- **Recovery / supervision** — cache refresh after a mid-session
  install, broken-install isolation (``load_optional`` returns
  ``None``, never raises), census error isolation, fail-open
  learning.
- **Learning / evolution** — probe/load/report outcomes record
  into the shared department-learning contract under true labels
  (present = success, missing = ``denied`` access path, broken =
  ``errored``), and :func:`learning_stats` consumes
  ``department_learning_stats`` + ``evolution_targets`` back.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.compat`` (demo / doctor / health / json /
  report) prove the department operable alone, including a
  serial-vs-parallel cold-census speed proof on the same registry.

Owner sovereignty: ``NM_COMPAT_WORKERS`` (or explicit ``workers=``)
overrides lane width without limit; ``0`` means unlimited lanes
sized to the work; ``register_feature``/``register_binary`` let the
owner extend the registry without limit. Nothing here gates the
owner — truly free; the department reports and accelerates, every
consumer keeps a pure-stdlib fallback.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import threading
import time
from typing import Any, Callable, Iterable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "compat_health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "probe_all",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
]

DEPARTMENT = "compat"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "feature_registry": {
        "module": "nomorals.compat",
        "responsibility": "registry of every optional extra "
                          "(pyproject domain) with purpose, install "
                          "hint and stdlib fallback; owner "
                          "register_feature extension"},
    "binary_registry": {
        "module": "nomorals.compat",
        "responsibility": "external-binary registry (ffmpeg, git, "
                          "sandbox, toolchains, OCR…); owner "
                          "register_binary extension"},
    "probe_pipeline": {
        "module": "nomorals.compat",
        "responsibility": "cached probing stage: available / which "
                          "/ feature_version, once per name until "
                          "refresh; true-label learning records"},
    "loader": {
        "module": "nomorals.compat",
        "responsibility": "load_optional / require: safe import, "
                          "broken-install isolation, actionable "
                          "install hints"},
    "report": {
        "module": "nomorals.compat",
        "responsibility": "feature_report / report_as_text / "
                          "native_section census for doctor + brain"},
    "census_lanes": {
        "module": "nomorals.compat.department",
        "responsibility": "parallel probe_all census lanes, "
                          "per-key ordering, owner probe never "
                          "queued, error isolation"},
    "metrics_learning": {
        "module": "nomorals.compat",
        "responsibility": "per-action metrics ledger, health/status, "
                          "department_learning record_outcome wiring, "
                          "evolution targets"},
    "snapshot_history": {
        "module": "nomorals.compat.snapshot",
        "responsibility": "durable census snapshot store: schema "
                          "migration, atomic write, corrupt "
                          "quarantine, history ring, structural "
                          "gained/lost/changed diff, parallel "
                          "diff_many lanes"},
    "environment": {
        "module": "nomorals.compat.environment",
        "responsibility": "interpreter/platform identity, env "
                          "surface (names only), remediation plan "
                          "with stdlib fallbacks, readiness "
                          "verdict, parallel report_many lanes"},
    "corporation": {
        "module": "nomorals.compat.department",
        "responsibility": "specialists registry, lane sizing, QA "
                          "gate, standalone proof, doctor CLI"},
}


# ---------------------------------------------------------------------------
# Metrics + learning (ledger lives on the package surface; one truth)
# ---------------------------------------------------------------------------

def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one compat outcome (delegates to the package ledger,
    which records into ``core.department_learning`` fail-open)."""
    from . import record_outcome as _record

    return _record(action, success, detail=detail,
                   latency_ms=latency_ms, status=status)


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (observability)."""
    from . import metrics as _metrics

    return _metrics()


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    from . import learning_stats as _stats

    return _stats()


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no single-lane queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for the parallel census.

    Precedence: explicit ``workers`` > ``NM_COMPAT_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized to
    the work itself. Capability is invariant: every profile probes
    the same full registry; only width adapts (scheduling adapts,
    capability never shrinks).
    """
    for label, value in (("workers", workers), ("items", items)):
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, int)):
            raise TypeError(f"{label} must be an integer")
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_COMPAT_WORKERS") or "").strip()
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
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the lanes
    finish. With ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot instead of sinking
    the batch (recovery). Lanes are sized to the work and the owner
    override is unlimited, so no probe starves behind a fixed
    narrow pool; a single cached owner probe never enters this
    queue at all.
    """
    if not callable(fn):
        raise TypeError("fn must be callable")
    if isinstance(items, (str, bytes, dict)):
        raise TypeError("items must be a sequence, not a bare "
                        "string or mapping")
    if not isinstance(capture_errors, bool):
        raise TypeError("capture_errors must be a boolean")
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an integer")
    seq = list(items)
    if not seq:
        return []
    width = resolve_workers(workers, items=len(seq))
    if width > 256:
        # Owner width is unlimited in effect, not in OS threads:
        # chunk the work over 256 physical lanes, order preserved,
        # no item starves and no thread explosion crashes the census.
        chunks = [seq[i::256] for i in range(256)]
        def _run_chunk(chunk):
            return parallel_map(fn, chunk, workers=1,
                                capture_errors=capture_errors)
        chunked = parallel_map(_run_chunk, chunks, workers=256)
        out = [None] * len(seq)
        for lane, results in enumerate(chunked):
            for offset, value in enumerate(results):
                out[lane + offset * 256] = value
        return out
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
    # Probes are tiny: pool spin-up per census cost more than the
    # census (measured). Default-width lanes are a persistent pool
    # reused across censuses; an explicit owner width gets a
    # dedicated pool sized exactly as ordered.
    if workers is None:
        pool = _lane_pool(width)
        futures = [pool.submit(fn, item) for item in seq]
        return _collect(futures, capture_errors)
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="compat-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        return _collect(futures, capture_errors)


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


_pools: dict[int, ThreadPoolExecutor] = {}
_pools_lock = threading.Lock()


def _lane_pool(width: int) -> ThreadPoolExecutor:
    """Persistent census lanes for a width (spin-up paid once)."""
    with _pools_lock:
        pool = _pools.get(width)
        if pool is None:
            pool = ThreadPoolExecutor(
                max_workers=width, thread_name_prefix="compat-lane", work_kind="unknown")
            _pools[width] = pool
        return pool


def probe_all(*, workers: int | None = None,
              refresh: bool = False,
              versions: bool = True,
              binary_versions: bool = False,
              record: bool = True) -> dict[str, Any]:
    """Full census: every feature + binary probed on parallel lanes.

    Registry order preserved, errors isolated per slot, aggregate
    outcome recorded once (inner probes suppressed — the census is
    one department action; ``feature_report`` is the per-feature
    teaching census). ``refresh=True`` drops probe caches first
    (recovery after a mid-session install).
    """
    for label, value in (("refresh", refresh),
                         ("versions", versions),
                         ("binary_versions", binary_versions),
                         ("record", record)):
        if not isinstance(value, bool):
            raise TypeError(f"{label} must be a boolean")
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an integer")
    from . import (
        available,
        binaries,
        binary_version,
        feature_version,
        features,
        module_index,
        refresh_caches,
        suppress_learning,
        which,
    )

    started = time.perf_counter()
    if refresh:
        with suppress_learning():
            refresh_caches()
    feat = list(features())
    bins = list(binaries().items())

    index, index_complete = module_index()

    def _probe_feature(feature: Any) -> dict[str, Any]:
        with suppress_learning():
            top = feature.module.split(".")[0]
            if top in index:
                present = True
            elif index_complete:
                present = False
            else:
                # Index cannot see zip/custom-finder modules:
                # authoritative find_spec decides the miss.
                present = available(feature.name)
            return {"name": feature.name, "available": present,
                    "version": feature_version(feature.name)
                    if present and versions else None,
                    "install": feature.install,
                    "fallback": feature.fallback}

    def _probe_binary(item: tuple[str, str]) -> dict[str, Any]:
        name, purpose = item
        with suppress_learning():
            path = which(name)
            return {"name": name, "path": path, "purpose": purpose,
                    "version": binary_version(name)
                    if path and binary_versions else None}

    # One lane pool for the whole census (features + binaries):
    # pool spin-up is real work and must not be paid twice.
    jobs: list[tuple[str, Any]] = [("feature", f) for f in feat] + \
        [("binary", b) for b in bins]

    def _probe(job: tuple[str, Any]) -> dict[str, Any]:
        kind, item = job
        return _probe_feature(item) if kind == "feature" \
            else _probe_binary(item)

    rows = parallel_map(_probe, jobs, workers=workers,
                        capture_errors=True)
    feat_rows = rows[:len(feat)]
    bin_rows = rows[len(feat):]
    present = sum(1 for r in feat_rows if r.get("available"))
    bins_present = sum(1 for r in bin_rows if r.get("path"))
    elapsed = time.perf_counter() - started
    if record:
        record_outcome(
            "probe_all", True,
            detail=f"features {present}/{len(feat_rows)} "
                   f"binaries {bins_present}/{len(bin_rows)}",
            latency_ms=elapsed * 1000)
    return {
        "department": DEPARTMENT,
        "features": feat_rows,
        "binaries": bin_rows,
        "summary": {"features_present": present,
                    "features_total": len(feat_rows),
                    "binaries_present": bins_present,
                    "binaries_total": len(bin_rows)},
        "workers": resolve_workers(workers,
                                   items=len(feat_rows) + len(bin_rows)),
        "seconds": round(elapsed, 4),
    }


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def _environment_summary() -> dict[str, Any]:
    """Readiness summary from the environment specialist (fail-open)."""
    try:
        from .environment import readiness

        return readiness()
    except Exception as exc:  # noqa: BLE001 — health never raises
        return {"verdict": "unknown", "error": str(exc)}


def compat_health() -> dict[str, Any]:
    """Department health: specialists, census, metrics, learning."""
    try:
        census = probe_all(record=False)
        summary = census["summary"]
        status = "ok"
    except Exception as exc:  # noqa: BLE001 — health never raises
        census = {"error": f"{type(exc).__name__}: {exc}"}
        summary = {}
        status = "degraded"
    return {
        "department": DEPARTMENT,
        "status": status,
        "specialists": SPECIALISTS,
        "census": summary,
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_COMPAT_WORKERS",
                  "owner_lane": "single cached probe answers "
                                "immediately, never queued"},
        "state": {
            "probe_caches": "available/which/version caches; "
                            "refresh_caches() recovers after a "
                            "mid-session install",
            "learning_ledger": "$NM_HOME/department_learning "
                               "journal+snapshot store (shared, "
                               "recovery on corrupt lines)",
            "snapshot_store": "$NM_HOME/compat/snapshots.json "
                              "(schema-versioned census history, "
                              "atomic write, migration, quarantine; "
                              "owner override NM_COMPAT_SNAPSHOT)",
        },
        "environment": _environment_summary(),
    }


def qa_self_check() -> dict[str, Any]:
    """QA gate: registry breadth, probing, loading, lanes, learning."""
    from . import (
        Feature,
        available,
        binaries,
        detect_optional_dep,
        feature_version,
        features,
        load_optional,
        require,
        which,
    )

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("registry-breadth", len(features()) >= 40,
          f"{len(features())} features registered")
    check("binary-breadth", len(binaries()) >= 20,
          f"{len(binaries())} binaries registered")
    check("every-feature-has-fallback",
          all(f.fallback and f.install for f in features()))
    check("probe-stdlib", available("json") is True)
    check("probe-missing",
          available("nomorals_no_such_module_xyz") is False)
    check("which-python", which("python3") is not None
          or which("python") is not None)
    check("load-stdlib", load_optional("json") is not None)
    check("load-missing-none",
          load_optional("nomorals_no_such_module_xyz") is None)
    try:
        require("nomorals_no_such_module_xyz")
        check("require-raises", False, "no raise")
    except RuntimeError as exc:
        check("require-raises", "pip install" in str(exc))
    detected = detect_optional_dep("numpy")
    check("detect-shape",
          detected["known"] is True and "available" in detected
          and "version" in detected)
    check("version-absent-none",
          feature_version("nomorals_no_such_module_xyz") is None)
    from . import binary_version, load_optional_detailed, version_status
    check("probe-dotted-missing-parent",
          available("no_such_parent_xyz.sub") is False)
    check("version-status-shape",
          version_status("json")["status"] in ("ok", "unknown")
          and version_status(
              "nomorals_no_such_module_xyz")["status"] == "absent")
    check("binary-version-absent",
          binary_version("nomorals-no-such-binary-xyz") is None)
    check("load-detailed-missing",
          load_optional_detailed(
              "nomorals_no_such_module_xyz")["status"] == "missing")
    check("feature-record", Feature("x", "x", "p").name == "x")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(
        lambda n: 1 // n, [1, 0, 2], workers=3, capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    stats = learning_stats()
    check("learning-stats-consumed",
          "shared" in stats and "evolution_targets" in stats
          and "local" in stats)
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof: census + parallel speed proof
# ---------------------------------------------------------------------------

def self_proof(*, rounds: int = 10) -> dict[str, Any]:
    """Standalone proof: full census, no live system needed.

    Cold-cache serial census vs parallel-lane census on the same
    registry (results identical, order preserved; timing measured,
    not asserted — on a tiny registry the win is latency overlap),
    report rendering, owner registration + cache recovery, QA gate
    and health. Raises on any failed step.
    """
    from . import (
        Feature,
        available,
        binaries,
        feature_report,
        features,
        refresh_caches,
        register_binary,
        register_feature,
        report_as_text,
        suppress_learning,
        unregister_binary,
        unregister_feature,
        which,
    )

    if isinstance(rounds, bool) or not isinstance(rounds, int) \
            or rounds < 1:
        raise ValueError("rounds must be a positive integer")
    started = time.perf_counter()
    resolve_workers(items=len(features()) + len(binaries()))

    def _serial_census() -> list[tuple[str, Any]]:
        with suppress_learning():
            refresh_caches()
            rows: list[tuple[str, Any]] = [
                (f.name, available(f.name)) for f in features()]
            rows += [(name, which(name)) for name in binaries()]
            return rows

    t0 = time.perf_counter()
    serial_rows: list[tuple[str, Any]] = []
    for _ in range(rounds):
        serial_rows = _serial_census()
    serial_s = time.perf_counter() - t0

    t0 = time.perf_counter()
    census: dict[str, Any] = {}
    for _ in range(rounds):
        # Learning suppressed on BOTH timed paths: the comparison
        # is census architecture, not ledger cost (identical either
        # way and recorded once by the full census below).
        with suppress_learning():
            refresh_caches()
            census = probe_all(versions=False)
    parallel_s = time.perf_counter() - t0
    # One full census with versions for the reported summary.
    census = probe_all()
    # Warm census: the common path (index + probe caches hot,
    # persistent lanes) — what every repeat doctor/report pays.
    with suppress_learning():
        t0 = time.perf_counter()
        for _ in range(rounds):
            probe_all(versions=False)
        warm_s = time.perf_counter() - t0

    parallel_rows = [(r["name"], r["available"])
                     for r in census["features"]] + \
        [(r["name"], r["path"]) for r in census["binaries"]]
    assert parallel_rows == serial_rows, "parallel census differs"

    report = feature_report()
    text = report_as_text(report)
    assert "optional python packages:" in text
    assert report["summary"]["features_total"] == len(features())

    # Owner extension + recovery: register, probe, refresh, re-probe.
    register_feature(Feature(
        "qa_probe_json", "json", "QA probe feature (stdlib json).",
        "pip install json", "stdlib json is always present."))
    register_binary("qa-probe-sh", "QA probe binary.")
    try:
        assert available("qa_probe_json") is True
        refresh_caches()
        assert available("qa_probe_json") is True
    finally:
        # The proof leaves the registry exactly as it found it.
        unregister_feature("qa_probe_json")
        unregister_binary("qa-probe-sh")
        refresh_caches()

    qa = qa_self_check()
    assert qa["ok"], f"qa failed: {qa}"
    health = compat_health()
    assert health["status"] == "ok", health
    result = {
        "department": DEPARTMENT, "ok": True,
        "summary": census["summary"],
        "speed": {
            "rounds": rounds,
            "registry_size": len(serial_rows),
            "serial_cold_census_s": round(serial_s, 4),
            "parallel_cold_census_s": round(parallel_s, 4),
            "warm_census_s": round(warm_s, 4),
            "warm_speedup_vs_cold_serial": round(serial_s / warm_s, 2)
            if warm_s else None,
            "speedup": round(serial_s / parallel_s, 2)
            if parallel_s else None,
            "workers": census["workers"],
            "results_equal": parallel_rows == serial_rows,
            "note": "cold probe-only censuses (versions excluded "
                    "from timing; one full census reported). Serial "
                    "path is per-feature find_spec; the lane census "
                    "uses the one-pass module index (single "
                    "sys.path inventory) + parallel binary probes "
                    "— find_spec rescanning is GIL-bound, so the "
                    "index is the real speed architecture and lanes "
                    "overlap the rest. Measured on the same "
                    "registry, results identical; cached probes are "
                    "~free and a single owner probe never queues.",
        },
        "report_summary": report["summary"],
        "qa": qa,
        "health_status": health["status"],
        "metrics": metrics(),
        "elapsed_s": round(time.perf_counter() - started, 3),
    }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.compat [demo|doctor|health|json|report]``."""
    if isinstance(argv, (str, bytes)):
        print("compat: argv must be a list of arguments")
        return 2
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.compat",
        description="Compat department standalone proof / doctor.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health", "json", "report",
                 "snapshot", "history", "environment", "plan"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(compat_health(), indent=2, default=str))
            return 0
        if args.action == "snapshot":
            from .snapshot import capture_snapshot

            print(json.dumps(capture_snapshot(), indent=2,
                             default=str))
            return 0
        if args.action == "history":
            from .snapshot import snapshot_history

            print(json.dumps(snapshot_history(), indent=2,
                             default=str))
            return 0
        if args.action == "environment":
            from .environment import environment_report

            print(json.dumps(environment_report(), indent=2,
                             default=str))
            return 0
        if args.action == "plan":
            from .environment import remediation_plan

            print(json.dumps(remediation_plan(), indent=2,
                             default=str))
            return 0
        if args.action == "report":
            from . import feature_report, report_as_text

            print(report_as_text(feature_report()))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": compat_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            summ = proof["summary"]
            print(f"compat department standalone proof: ok "
                  f"(features {summ['features_present']}/"
                  f"{summ['features_total']} present, binaries "
                  f"{summ['binaries_present']}/"
                  f"{summ['binaries_total']} present, "
                  f"{sp['rounds']} cold censuses of "
                  f"{sp['registry_size']} probes serial "
                  f"{sp['serial_cold_census_s']}s vs parallel "
                  f"{sp['parallel_cold_census_s']}s on "
                  f"{sp['workers']} lanes ({sp['speedup']}x cold, "
                  f"warm census {sp['warm_census_s']}s = "
                  f"{sp['warm_speedup_vs_cold_serial']}x vs cold "
                  f"serial, results equal), owner registration + cache "
                  f"recovery ok, qa ok, health ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        print(f"compat department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
