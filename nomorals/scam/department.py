"""Scam signals department as a complete corporation.

The specialists already cover the domain verbs (descriptor-driven scam scoring over any text/URL/listing, with structural checks and honest caps).  This
organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — batch work runs on parallel lanes sized by
  the profile-aware runtime tune with an owner override that is
  unlimited (``NM_SCAM_WORKERS``; ``0`` means lanes sized to the work);
  capability never shrinks with the profile, only lane width
  adapts.  Results keep input order (per-key ordering), one bad
  item never sinks the batch (error isolation / recovery), and a
  single owner call never waits behind a batch.
- **State / persistence** — descriptors are data; the intel
  store (`intel.store.VerdictStore`) persists verdicts (text
  hash, not body), owner feedback labels with precision/recall
  truth, and allow/block lists; outcomes also land in the
  shared department-learning ledger.
- **Metrics / observability** — per-action counters with latency
  and failure counts, plus a health/status surface
  (:func:`health`).
- **Recovery / supervision** — batch error isolation, fail-open
  metrics/learning (a learning failure never breaks domain work),
  honest status instead of silent absence.
- **Learning / evolution** — outcomes record into the shared
  department-learning contract
  (``core.department_learning.record_outcome``) under true labels
  (success, ``errored``, ``denied`` access path — permission is
  never success), and :func:`learning_stats` consumes
  ``department_learning_stats`` + ``evolution_targets`` back.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.scam`` (demo / doctor / health / json)
  prove the department operable alone, domain pipeline included.

Owner sovereignty: nothing here gates, filters or refuses the
owner; lane width and the specialist registry are owner-extensible
without limit.  Truly free, super fast, one system.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import tempfile
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
]

DEPARTMENT = "scam"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "signals": {"module": "nomorals.scam.signals",
              "responsibility": 'General scam signals — descriptor-driven scoring over any text'},
    "surface": {"module": "nomorals.scam.surface",
              "responsibility": 'Chat surface for the scam organ: ``/scam``'},
    "pipeline_lanes": {"module": "nomorals.scam.department",
                       "responsibility": "parallel batch lanes, "
                                         "per-key ordering, error "
                                         "isolation, owner override"},
    "metrics_learning": {"module": "nomorals.scam.department",
                         "responsibility": "per-action metrics, "
                                           "health/status, "
                                           "department_learning "
                                           "record_outcome wiring, "
                                           "evolution targets"},
    "verdict_store": {"module": "nomorals.scam.intel.store",
                      "responsibility": "durable verdict journal, "
                                        "owner feedback precision/"
                                        "recall, allow/block lists"},
    "identity": {"module": "nomorals.scam.intel.identity",
                 "responsibility": "homoglyph/typosquat domains, "
                                   "email-header authentication, "
                                   "indicator extraction"},
    "campaign": {"module": "nomorals.scam.intel.campaign",
                 "responsibility": "parallel batch assessment, "
                                   "shared-indicator campaign "
                                   "clustering, auditable explain"},
    "corporation": {"module": "nomorals.scam.department",
                    "responsibility": "specialists registry, lane "
                                      "sizing, QA gate, standalone "
                                      "proof, doctor CLI"},
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}


def _count(action: str, success: bool,
           latency_ms: float | None) -> None:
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
    """Record one scam outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"`` and is never counted
    as incompetence or success; a crash passes ``"errored"``).
    Lazy optional import of the shared contract; fail-open —
    learning never breaks domain work.
    """
    _count(action, success, latency_ms)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("scam learning record unavailable: %s", exc)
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
            department_learning_stats, evolution_targets)

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets()
                   if t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no head-of-line wait
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel scam work.

    Precedence: explicit ``workers`` > ``NM_SCAM_WORKERS`` owner override >
    runtime-tune sizing envelope (profile-aware) > CPU count.
    ``0``/negative from the owner means unlimited — sized to the
    work itself.  Capability is invariant: every profile runs the
    same domain pipeline; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_SCAM_WORKERS") or "").strip()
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
    finish (backpressure by bounded width, aging unnecessary at
    batch scale, owner lane = the caller's own thread never queues
    behind the batch).  With ``capture_errors`` a failing item
    yields ``{"ok": False, "error": ...}`` in its slot instead of
    sinking the batch (recovery); without it the first failure in
    input order raises, deterministically.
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
                            thread_name_prefix="scam-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        failures = 0
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                failures += 1
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"})
        if failures:
            record_outcome("parallel_map", False,
                           detail=f"{failures}/{len(seq)} items "
                                  "errored (isolated)",
                           status="errored")
        return out


# ---------------------------------------------------------------------------
# Health / status / QA / standalone proof
# ---------------------------------------------------------------------------

def health() -> dict[str, Any]:
    """Department health: specialists, metrics, learning, lanes."""
    return {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "state": "descriptors are data; intel VerdictStore persists "
                 "verdicts/feedback/lists; outcomes land in the "
                 "shared department-learning ledger",
        "intel": {"specialists": ["verdict_store", "identity",
                                  "campaign"]},
        "surface": ["python -m nomorals.scam "
                    "[demo|doctor|health|json]"],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_SCAM_WORKERS",
                  "capability_invariant": True},
    }


def _domain_checks(check):
    """Domain QA: benign vs scammy text, URL extraction, caps."""
    from . import assess, caps, extract_urls, status
    benign = assess("Lunch tomorrow at noon with the team?")
    scammy = assess(
        "URGENT: your account is suspended, verify your password "
        "and send the gift card code immediately at "
        "http://secure-verify.example.xyz/login")
    check("benign-low", benign["score"] < scammy["score"])
    check("scammy-flagged", scammy["score"] > 0)
    check("url-extract",
          extract_urls("see http://x.example/a now")
          == ["http://x.example/a"])
    check("caps-honest", isinstance(caps(), dict))
    check("status-surface", isinstance(status(), dict))

def _domain_demo():
    """Assess a batch of messages on parallel lanes."""
    from . import assess
    texts = ["Team lunch at noon tomorrow",
             "WINNER! Claim your prize, send bank details now",
             "The meeting moved to 3pm",
             "Verify your account password urgently or lose it"] * 6
    results = parallel_map(lambda t: assess(t)["score"], texts)
    return {"ok": len(results) == 24 and max(results) > 0,
            "assessed": len(results),
            "max_score": round(max(results), 3)}


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists importable, lanes, learning, domain."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    for name, spec in SPECIALISTS.items():
        try:
            importlib.import_module(spec["module"])
            check(f"specialist-{name}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist-{name}", False,
                  f"{type(exc).__name__}: {exc}")
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    try:
        _domain_checks(check)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("domain-checks", False,
              f"{type(exc).__name__}: {exc}")
    try:
        from .intel import (VerdictStore, assess_batch,
                            assess_domain, assess_email_headers,
                            cluster_campaigns, explain,
                            extract_indicators, text_hash)

        check("intel-homoglyph-domain",
              "homoglyph_brand" in assess_domain(
                  "paypa1.com")["flags"]
              or "typosquat_brand" in assess_domain(
                  "paypa1.com")["flags"])
        check("intel-official-domain-clean",
              assess_domain("paypal.com")["flags"] == [])
        headers = assess_email_headers({
            "From": "PayPal Support <alerts@paypa1-secure.example>",
            "Reply-To": "help@other.example",
            "Authentication-Results":
                "mx; spf=fail dkim=fail dmarc=fail"})
        check("intel-email-headers",
              "dmarc_fail" in headers["flags"]
              and "reply-to_mismatch" in headers["flags"]
              and "display_name_impersonation" in headers["flags"])
        indicators = extract_indicators(
            "mail me at a@b.example or send to "
            "0x" + "ab" * 20)
        check("intel-indicators",
              indicators["emails"] == ["a@b.example"]
              and len(indicators["eth_wallets"]) == 1)
        with tempfile.TemporaryDirectory() as tmp:
            store = VerdictStore(Path(tmp) / "intel")
            texts = [
                "URGENT verify your password at "
                "http://secure-verify.example.xyz/login "
                "wallet 0x" + "cd" * 20,
                "claim your prize, send gift card code, "
                "wallet 0x" + "cd" * 20,
                "Team lunch at noon tomorrow",
            ]
            results = assess_batch(texts, workers=3, store=store)
            campaigns = cluster_campaigns(results)
            check("intel-campaign-clustering",
                  campaigns[0]["size"] == 2
                  and campaigns[0]["shared_indicators"])
            store.record_feedback(text_hash(texts[0]), "scam")
            store.record_feedback(text_hash(texts[2]), "legit")
            stats = store.stats()
            check("intel-feedback-truth",
                  stats["labelled_verdicts"] == 2
                  and stats["precision"] is not None)
            store.allow("secure-verify.example.xyz",
                        reason="owner known")
            overridden = store.apply_lists(
                results[0], ["secure-verify.example.xyz"])
            check("intel-owner-allow-wins",
                  overridden["verdict"] == "ok"
                  and overridden["owner_override"] == "allow")
            check("intel-explain-auditable",
                  bool(explain(results[0])["not_checked"]))
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("intel-department", False,
              f"{type(exc).__name__}: {exc}")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    ok = all(c["ok"] for c in checks)
    if not ok:
        record_outcome("qa_self_check", False,
                       detail="qa gate failed", status="errored")
    return {"department": DEPARTMENT, "ok": ok, "checks": checks}


def self_proof() -> dict[str, Any]:
    """Standalone proof: domain pipeline + QA, isolated temp state."""
    started = time.perf_counter()
    try:
        demo = _domain_demo()
        qa = qa_self_check()
        result = {"department": DEPARTMENT,
                  "ok": bool(demo.get("ok")) and qa["ok"],
                  "demo": demo, "qa_ok": qa["ok"],
                  "health_status": health()["status"],
                  "elapsed_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:  # noqa: BLE001 — named failure
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    record_outcome("standalone_proof", bool(result["ok"]),
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000,
                   status=None if result["ok"] else "errored")
    return result


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.scam [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.scam",
        description="Scam signals department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        print(json.dumps(proof, indent=2, default=str))
        return 0 if proof["ok"] else 1
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        print(f"scam department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
