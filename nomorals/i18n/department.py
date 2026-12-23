"""The i18n department as a complete corporation.

The specialists already cover the domain — catalogs as pinned data
(``catalog.py``), chain-lookup runtime with honest fallback records
(``runtime.py``), CLDR plurals (``plural.py``), locale/scripts/bidi/
fold, the formatting rung (``format.py``), the checker gate
(``check.py``), upstream parity (``upstream.py``/``parity.py``),
the family/MT bridge (``bridge.py``), and one control for chat /
console / brain (``control.py``). This organ is the corporation
around them:

- **Specialists registry** — every sub-department declared once.
- **Parallel lanes** — catalog loading, checker runs and batch
  translation run concurrently (per-locale / per-item lanes,
  deterministic merge order, one bad locale/item never sinks the
  batch). No serial queue: a 16-locale check or a 500-string batch
  never waits behind one slow lane. Lane width is profile-aware
  with an unlimited owner override; capability is invariant —
  every profile loads/checks/translates everything.
- **State** — catalogs are pinned data, and the durable store
  (``store.py``) holds per-scope locale preferences + owner
  translation overrides (schema/migration, atomic save, backup
  recovery, audit); the loaded catalog set is cached
  with mtime-fingerprint invalidation, so repeat status/translate
  calls never re-parse the tree, and a changed catalog file is
  picked up without a restart (recovery from stale state).
- **Metrics / health** — translation hits/fallbacks/source-string
  misses, check outcomes, load timings, coverage.
- **Recovery** — an unreadable/corrupt catalog file degrades to a
  recorded issue for that locale; every other locale keeps
  serving. Missing translations serve the source string and say
  so — never invented, never blocking.
- **Learning / evolution** — translate/check/batch/control
  outcomes, success AND failure (missing-parameter failures,
  checker-gate failures, source-string misses as their own slice),
  record into the shared department-learning contract under true
  labels, lazily and fail-open.
- **QA + standalone proof** — ``python -m nomorals.i18n`` proves
  the department alone: parallel catalog load + checker gate,
  batch translation across locales vs serial timing, plurals,
  formatting, bidi, fold, health.

Owner sovereignty: ``NM_I18N_WORKERS`` overrides lane width
without limit (``0`` = unlimited, sized to the work). Nothing here
gates a locale, a key, or the owner.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import json
import logging
import os
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "i18n_health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
    "suppress_learning",
]

DEPARTMENT = "i18n"
_log = logging.getLogger(__name__)

SPECIALISTS: dict[str, dict[str, str]] = {
    "catalogs": {"module": "nomorals.i18n.catalog",
                 "responsibility": "pinned TSV catalogs, parallel "
                                   "load lanes, mtime cache, "
                                   "per-file fail-open"},
    "runtime": {"module": "nomorals.i18n.runtime",
                "responsibility": "chain lookup, honest fallback "
                                  "record, batch translation lanes, "
                                  "lookup cache + metrics"},
    "plurals": {"module": "nomorals.i18n.plural",
                "responsibility": "CLDR cardinal rules per locale"},
    "locale": {"module": "nomorals.i18n.locale",
               "responsibility": "normalisation + fallback chains"},
    "scripts_bidi": {"module": "nomorals.i18n.scripts/bidi/fold",
                     "responsibility": "script/direction, bidi "
                                       "isolation, search folding"},
    "formatting": {"module": "nomorals.i18n.format",
                   "responsibility": "number/date/currency/percent "
                                     "per locale, stdlib-only"},
    "checker": {"module": "nomorals.i18n.check",
                "responsibility": "checker gate: row validity, "
                                  "source parity, chain resolution; "
                                  "parallel per-locale lanes"},
    "upstream": {"module": "nomorals.i18n.upstream/parity",
                 "responsibility": "craft-i18n upstream sets + parity"},
    "bridge": {"module": "nomorals.i18n.bridge",
               "responsibility": "family region packs + MT ladder seam"},
    "store": {"module": "nomorals.i18n.store",
                "responsibility": "durable state: per-scope locale "
                                  "preferences + owner translation "
                                  "overrides, schema/migration, "
                                  "atomic save, backup recovery, audit"},
    "control": {"module": "nomorals.i18n.control",
                "responsibility": "one control: /i18n, nm i18n, tool"},
    "corporation": {"module": "nomorals.i18n.department",
                    "responsibility": "lanes, metrics, health, "
                                      "learning, QA, standalone proof"},
}

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "i18n_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one outcome: local metrics + shared learning, fail-open."""
    _count(action, success, latency_ms)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("i18n learning unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency."""
    with _lock:
        actions = {k: dict(v) for k, v in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + the local ledger."""
    try:
        from ..core.department_learning import department_learning_stats

        shared = department_learning_stats(DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "local": metrics()}


# ---------------------------------------------------------------------------
# Parallel lanes
# ---------------------------------------------------------------------------

_tune_cache: dict[str, Any] = {"at": 0.0, "workers": None}
_tune_lock = threading.Lock()


def _tune_workers() -> int | None:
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
    except Exception:  # noqa: BLE001 — sizing advisory
        return None
    with _tune_lock:
        _tune_cache.update(at=now, workers=width)
    return width


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > ``NM_I18N_WORKERS`` (owner, unlimited;
    ``0`` = sized to the work) > runtime tune > CPU."""
    chosen = workers
    if chosen is None:
        raw = (os.environ.get("NM_I18N_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        chosen = _tune_workers()
    if chosen is None or chosen <= 0:
        chosen = max(max(8, (os.cpu_count() or 4) * 4), items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def parallel_map(fn: Callable[[Any], Any], items: Iterable[Any], *,
                 workers: int | None = None,
                 capture_errors: bool = False) -> list[Any]:
    """Run ``fn`` on parallel lanes, input order preserved.

    One failing item yields an error slot (``capture_errors``)
    instead of sinking the batch; otherwise the first failure in
    input order raises deterministically.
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
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="i18n-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        for fut in futures:
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        return out


# ---------------------------------------------------------------------------
# Health / QA / standalone proof
# ---------------------------------------------------------------------------

def i18n_health() -> dict[str, Any]:
    """Department health: catalogs, coverage, checker, metrics.

    Uses the cached catalog set (no re-parse) and the parallel
    checker; never raises.
    """
    report: dict[str, Any] = {
        "department": DEPARTMENT, "status": "ok",
        "specialists": SPECIALISTS,
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_I18N_WORKERS"},
    }
    try:
        from .catalog import catalog_cache_info, load_catalogs_cached
        from .check import check_catalogs
        from .format import supported_format_locales
        from .runtime import default_translator

        catalogs = load_catalogs_cached()
        report["locales"] = catalogs.locales()
        report["completeness"] = catalogs.completeness()
        report["catalog_cache"] = catalog_cache_info()
        report["format_locales"] = supported_format_locales()
        check = check_catalogs(catalogs)
        report["checker"] = {"ok": check.ok,
                             "issues": len(check.issues)}
        report["translator"] = default_translator().stats()
        from .store import default_store

        report["store"] = default_store().stats()
        if not check.ok:
            report["status"] = "degraded"
    except Exception as exc:  # noqa: BLE001 — health never raises
        report["status"] = "degraded"
        report["error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: plurals, formatting, bidi, fold, lanes, checker."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    from .bidi import has_rtl, isolate, strip_isolates
    from .catalog import load_catalogs_cached
    from .check import check_catalogs
    from .fold import Folder
    from .format import format_currency, format_number
    from .plural import plural_category
    from .runtime import default_translator

    check("plural-en", plural_category("en", 1) == "one"
          and plural_category("en", 5) == "other")
    check("plural-ru", plural_category("ru", 5) == "many")
    check("format-number", bool(format_number(1234567.89, "de")))
    check("format-currency", bool(format_currency(1000, "NGN", "en")))
    check("bidi-isolate", strip_isolates(isolate("abc")) == "abc")
    check("bidi-rtl", has_rtl("مرحبا"))
    folded = Folder().fold("Café")
    check("fold", bool(getattr(folded, "text", folded)))
    catalogs = load_catalogs_cached()
    check("catalogs-loaded", len(catalogs.locales()) >= 10,
          f"{len(catalogs.locales())} locales")
    gate = check_catalogs(catalogs)
    check("checker-gate", gate.ok, f"{len(gate.issues)} issues")
    tr = default_translator().translate_detailed(
        "Welcome to **{group}**!", "yo", group="Lagos")
    check("translate-served", bool(tr.text) and tr.served_locale == "yo")
    import tempfile
    from pathlib import Path

    from .store import LocaleStore

    with tempfile.TemporaryDirectory() as tmp:
        store_path = Path(tmp) / "i18n-store.json"
        store = LocaleStore(store_path)
        store.set_preference("chat:qa", "yo")
        store.set_override("yo", "Welcome", "Kaabo")
        reloaded = LocaleStore(store_path)
        check("store-durable",
              reloaded.preference("chat:qa") == "yo"
              and reloaded.override("yo", "Welcome") == "Kaabo")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: parallel load/check/batch + specialists."""
    from .catalog import load_catalogs, load_catalogs_cached
    from .check import check_catalogs
    from .runtime import Translator, default_translator

    started = time.perf_counter()
    resolve_workers(items=16)  # warm sizing, not timed

    t0 = time.perf_counter()
    catalogs = load_catalogs()
    load_s = time.perf_counter() - t0
    assert len(catalogs.locales()) >= 10
    t0 = time.perf_counter()
    cached = load_catalogs_cached()
    cached_s = time.perf_counter() - t0
    assert cached.locales() == catalogs.locales()

    t0 = time.perf_counter()
    gate = check_catalogs(catalogs)
    check_s = time.perf_counter() - t0
    assert gate.ok, f"checker gate failed: {gate.issues[:5]}"

    # Batch translation across every locale, parallel vs serial.
    translator = default_translator()
    source = catalogs.source_catalog()
    keys = sorted(source.entries)[:40] if source else []
    jobs = [{"key": key, "locale": locale,
             "params": {"group": "Lagos", "name": "Ada",
                        "count": 3}}
            for locale in catalogs.locales() for key in keys] * 10
    # Warm lanes + learning store so first-call init is not timed.
    translator.translate_batch(jobs[:8])
    t0 = time.perf_counter()
    serial = []
    for job in jobs:
        try:
            serial.append(translator.translate(
                job["key"], job["locale"], count=3,
                **{k: v for k, v in job["params"].items()
                   if k != "count"}))
        except Exception:  # noqa: BLE001 — missing-param rows
            serial.append(None)
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    batch = translator.translate_batch(jobs)
    batch_s = time.perf_counter() - t0
    assert batch["count"] == len(jobs)
    assert batch["ok"] + batch["failed"] == len(jobs)

    qa = qa_self_check()
    assert qa["ok"], qa
    result = {
        "department": DEPARTMENT, "ok": True,
        "locales": catalogs.locales(),
        "completeness": catalogs.completeness(),
        "load_s": round(load_s, 4),
        "cached_load_s": round(cached_s, 4),
        "check_s": round(check_s, 4),
        "checker_ok": gate.ok,
        "batch": {"jobs": len(jobs), "ok": batch["ok"],
                  "failed": batch["failed"],
                  "serial_s": round(serial_s, 4),
                  "parallel_s": round(batch_s, 4),
                  "workers": batch["workers"]},
        "translator_stats": translator.stats(),
        "qa": qa,
        "health_status": i18n_health()["status"],
        "elapsed_s": round(time.perf_counter() - started, 3),
    }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.i18n [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.i18n",
        description="i18n department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(i18n_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": i18n_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            b = proof["batch"]
            print(f"i18n department standalone proof: ok "
                  f"({len(proof['locales'])} locales loaded in "
                  f"{proof['load_s']}s, cached {proof['cached_load_s']}s; "
                  f"checker gate ok in {proof['check_s']}s; "
                  f"batch {b['jobs']} translations on {b['workers']} "
                  f"lanes {b['parallel_s']}s vs serial "
                  f"{b['serial_s']}s; qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"i18n department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
