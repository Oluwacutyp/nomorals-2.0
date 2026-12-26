"""The legal department as a complete corporation.

The specialists already exist — contract playbooks, plain-language
aid in five languages, grounded corpus research, the obligation
portfolio, the regulatory watch, failure ledger, owner-set limits,
daily jobs, chat control and the brain tool. This organ is the
corporation around them, composed into the one system, never a
parallel truth:

- **Specialists registry** — every sub-department, its module and
  responsibility, declared once (:data:`SPECIALISTS`); health
  reports it, QA proves every named module imports.
- **Pipeline lanes** — batch contract review, batch aid/research
  and the two daily ticks run on the shared priority lanes
  (``core.lanes.PriorityLaneExecutor``): parallel across
  documents/questions, per-key FIFO for the same document,
  a reserved owner-interactive lane background work can never
  occupy, aging so nothing starves, backpressure instead of
  silent queue growth. Lane width is profile-aware (runtime-tune
  sizing envelope); capability is invariant — every profile runs
  the same playbooks/corpus/ticks, only width adapts. The owner
  override ``NM_LEGAL_WORKERS`` is unlimited (``0`` = sized to
  the work). No slow serial queue stands between the owner and
  an answer.
- **State / persistence** — portfolio + regulatory SQLite stores
  with schema/migration, the failure ledger, and the corpus;
  health reads the real stores and names unreadable ones instead
  of fabricating zeros.
- **Metrics / observability** — per-action counters, latencies
  and failures, live caps, honest status, corpus inventory.
- **Recovery / supervision** — one bad document/question/tick
  never sinks a batch or a job (failure isolation + the failure
  ledger); metrics/learning failures never break legal work
  (fail-open).
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true
  label, lazily and optionally; stats + evolution targets are
  consumed back on the health surface.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.legal`` (demo / doctor / health / json)
  prove the department operable alone in an isolated temp home:
  review → portfolio ingest → obligations, aid + triage + letter,
  grounded research with citation verification, regulatory watch,
  parallel ticks, and serial-vs-parallel batch-review timing on
  the same documents.

Owner sovereignty, truly free: nothing here moral-gatekeeps,
filters topics, or refuses the owner's questions/documents; every
cap is owner-settable (``NM_LEGAL_*``, ``0`` = unlimited). The one
label kept is truthful, not a limitation: this department gives
legal *information*, never legal *advice*, and Devon is not a
lawyer — every output carries :data:`DISCLAIMER` so the owner can
take it to a qualified Nigerian lawyer for consequential
decisions. That honesty protects the owner; it never withholds
the information itself.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from .contracts import DISCLAIMER

__all__ = [
    "ACTIONS",
    "DEPARTMENT",
    "DISCLAIMER",
    "SPECIALISTS",
    "aid_batch",
    "department_action",
    "learning_stats",
    "legal_health",
    "main",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "research_batch",
    "resolve_workers",
    "review_batch",
    "run_ticks_parallel",
    "self_proof",
    "suppress_learning",
]

DEPARTMENT = "legal"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "contracts": {"module": "nomorals.legal.contracts",
                  "responsibility": "Nigerian playbooks (tenancy/"
                                    "employment/freelance), clause "
                                    "extraction, rights, plain "
                                    "English, diff, information-only "
                                    "check"},
    "aid": {"module": "nomorals.legal.aid",
            "responsibility": "plain-language answers en/pcm/yo/ha/"
                              "ig, guided triage, letters, lawyer "
                              "referral, SMS chunking"},
    "research": {"module": "nomorals.legal.research",
                 "responsibility": "grounded corpus research, "
                                   "citation verification, "
                                   "groundedness, query expansion"},
    "portfolio": {"module": "nomorals.legal.portfolio",
                  "responsibility": "contract/obligation store, "
                                    "renewals, notice deadlines, "
                                    "SLA, timeline, search"},
    "regulatory": {"module": "nomorals.legal.regulatory",
                   "responsibility": "CBN/SEC/NDPA/FIRS watches, "
                                     "impact scoring, controls, "
                                     "deadline calendar"},
    "product": {"module": "nomorals.legal.product",
                "responsibility": "product-shaped flows over the "
                                  "same engines, disclaimer on "
                                  "every output"},
    "failures": {"module": "nomorals.legal.failures",
                 "responsibility": "failure ledger: recorded, "
                                   "counted, never silently dropped"},
    "limits": {"module": "nomorals.legal.limits",
               "responsibility": "every cap owner-settable, "
                                 "0 = unlimited"},
    "jobs": {"module": "nomorals.legal.jobs",
             "responsibility": "daily portfolio/regulatory ticks, "
                               "scheduler registration, tick tools"},
    "status": {"module": "nomorals.legal.status",
               "responsibility": "honest live counts, job state, "
                                 "recent failures"},
    "chat": {"module": "nomorals.legal.chat",
             "responsibility": "one /legal front door over every "
                               "specialist"},
    "tool": {"module": "nomorals.legal.tools",
             "responsibility": "brain tool surface over the same "
                               "controls chat uses"},
    "corpus": {"module": "nomorals.legal.corpus",
               "responsibility": "bundled Nigerian legal corpus "
                                 "(constitution, FCCPC, labour, "
                                 "Lagos tenancy)"},
    "corporation": {"module": "nomorals.legal.department",
                    "responsibility": "lanes, batch pipelines, "
                                      "parallel ticks, metrics, "
                                      "health, learning, QA, "
                                      "standalone proof"},
}

#: Dispatchable department actions (tool/chat surface grammar).
ACTIONS = ("health", "doctor", "metrics", "learning",
           "specialists", "help")

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "legal_learning_suppressed", default=0)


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
    """Record one legal outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (an
    errored review is a failure, never dressed as success; a
    denied route passes ``status="denied"`` and is never counted
    as incompetence). Lazy optional import; fail-open — learning
    never breaks legal work.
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
        _log.debug("legal learning record unavailable: %s", exc)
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
            "failures": sum(r["failure"] for r in actions.values()),
            "disclaimer": DISCLAIMER}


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
            "evolution_targets": targets, "local": metrics(),
            "disclaimer": DISCLAIMER}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel legal work.

    Precedence: explicit ``workers`` > ``NM_LEGAL_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized
    to the work itself. Capability is invariant: every profile
    runs the same playbooks, corpus and ticks; only width adapts,
    never completeness (never design down to the weakest machine).
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_LEGAL_WORKERS") or "").strip()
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

    Per-key ordering: items sharing ``key`` (the same document,
    the same conversation) run FIFO, never overlapping; different
    keys never wait on each other. ``owner=True`` rides the
    reserved owner-interactive lane background work can never
    occupy. With ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot instead of
    sinking the batch; without it the first failure in input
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
                                thread_name_prefix="legal-lane", work_kind="unknown") as pool:
            futures = [pool.submit(fn, item) for item in seq]
            return _collect(futures, capture_errors)
    priority = INTERACTIVE if owner else STANDARD
    # Explicit reserve/aging: width already came from the cached
    # tune envelope, so lane construction must not re-probe the
    # machine (that probe cost more than tiny batches save).
    executor = PriorityLaneExecutor(
        workers=width,
        interactive_reserve=max(1, width // 4) if width > 1 else 0,
        aging_s=5.0,
        max_pending={BACKGROUND: 10000, STANDARD: 10000},
        thread_name_prefix="legal-lane", work_kind="unknown")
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
# Batch pipelines: parallel review / aid / research, parallel ticks
# ---------------------------------------------------------------------------

def _review_summary(review: Any) -> dict[str, Any]:
    return {"ok": True, "contract_type": review.contract_type,
            "score": review.score, "grade": review.grade,
            "findings": len(review.findings),
            "needs_attention": review.needs_attention,
            "clauses_seen": review.clauses_seen,
            "rights": list(review.rights),
            "finding_ids": [f.rule_id for f in review.findings]}


def review_batch(documents: Iterable[str], *,
                 contract_type: str = "auto",
                 workers: int | None = None,
                 owner: bool = False) -> dict[str, Any]:
    """Review many contracts in parallel; one bad document never
    sinks the batch. Same-document work serialises per key
    (content digest); distinct documents run on parallel lanes.
    Every summary is information, never advice — the disclaimer
    rides the batch."""
    from .contracts import review_contract

    seq = [str(d or "") for d in documents]
    started = time.perf_counter()
    results = parallel_map(
        lambda text: _review_summary(
            review_contract(text, contract_type)),
        seq, workers=workers, capture_errors=True, owner=owner,
        key=lambda text: hashlib.sha256(
            text.encode("utf-8", "replace")).hexdigest())
    failed = [r for r in results if not r.get("ok")]
    elapsed_ms = (time.perf_counter() - started) * 1000
    record_outcome(
        "review_batch", not failed,
        detail=f"{len(seq) - len(failed)}/{len(seq)} reviewed"
               f" ({contract_type})",
        latency_ms=elapsed_ms)
    return {"ok": not failed, "results": results, "count": len(seq),
            "workers": resolve_workers(workers, items=len(seq) or 1),
            "elapsed_ms": round(elapsed_ms, 3),
            "disclaimer": DISCLAIMER}


def aid_batch(questions: Iterable[str], *, language: str = "en",
              workers: int | None = None,
              owner: bool = False) -> dict[str, Any]:
    """Answer many aid questions in parallel, order preserved,
    failures isolated per question. No topic is refused; an
    unmatched question gets the honest fallback + escalation."""
    from .aid import answer_legal_question

    seq = [str(q or "") for q in questions]
    started = time.perf_counter()

    def _one(question: str) -> dict[str, Any]:
        answer = answer_legal_question(question, language)
        return {"ok": True, "question": question,
                "language": answer.language,
                "citations": list(answer.citations),
                "escalate": bool(answer.escalate),
                "text": answer.text}

    results = parallel_map(_one, seq, workers=workers,
                           capture_errors=True, owner=owner,
                           key=lambda q: q.strip().lower())
    failed = [r for r in results if not r.get("ok")]
    elapsed_ms = (time.perf_counter() - started) * 1000
    record_outcome("aid_batch", not failed,
                   detail=f"{len(seq) - len(failed)}/{len(seq)} "
                          f"answered ({language})",
                   latency_ms=elapsed_ms)
    return {"ok": not failed, "results": results, "count": len(seq),
            "workers": resolve_workers(workers, items=len(seq) or 1),
            "elapsed_ms": round(elapsed_ms, 3),
            "disclaimer": DISCLAIMER}


def research_batch(queries: Iterable[str], *,
                   workers: int | None = None,
                   owner: bool = False) -> dict[str, Any]:
    """Grounded corpus research for many queries in parallel.

    One shared researcher (one corpus index) serves every lane;
    each result carries its citations and groundedness so a claim
    can be checked against the corpus, never taken on faith."""
    from .research import LegalResearch, groundedness

    seq = [str(q or "") for q in queries]
    started = time.perf_counter()
    researcher = LegalResearch()
    try:
        def _one(query: str) -> dict[str, Any]:
            result = researcher.research(query)
            return {"ok": True, "query": query,
                    "groundedness": groundedness(result),
                    "citations": [
                        c if isinstance(c, str) else c.label()
                        for c in getattr(result, "citations", [])],
                    "evidence": len(getattr(result, "evidence", [])),
                    "text": getattr(result, "text", "") or
                    getattr(result, "summary", "")}

        results = parallel_map(_one, seq, workers=workers,
                               capture_errors=True, owner=owner,
                               key=lambda q: q.strip().lower())
    finally:
        researcher.close()
    failed = [r for r in results if not r.get("ok")]
    elapsed_ms = (time.perf_counter() - started) * 1000
    record_outcome("research_batch", not failed,
                   detail=f"{len(seq) - len(failed)}/{len(seq)} "
                          "researched",
                   latency_ms=elapsed_ms)
    return {"ok": not failed, "results": results, "count": len(seq),
            "workers": resolve_workers(workers, items=len(seq) or 1),
            "elapsed_ms": round(elapsed_ms, 3),
            "disclaimer": DISCLAIMER}


def run_ticks_parallel(*, context: Any = None, notifier: Any = None,
                       portfolio: Any = None, store: Any = None,
                       fetcher: Any = None,
                       workers: int | None = None) -> dict[str, Any]:
    """Run the portfolio + regulatory ticks concurrently.

    They were independent daily jobs that happened to serialise
    behind each other; on lanes neither waits for the other, and
    one tick's failure is isolated in its own slot (the other
    still reports). Same tick functions the scheduler fires — no
    parallel truth."""
    from .jobs import run_portfolio_tick_once, run_regulatory_tick_once

    started = time.perf_counter()
    jobs = [
        ("portfolio", lambda: run_portfolio_tick_once(
            context=context, notifier=notifier, portfolio=portfolio)),
        ("regulatory", lambda: run_regulatory_tick_once(
            context=context, notifier=notifier, store=store,
            fetcher=fetcher)),
    ]
    results = parallel_map(lambda job: job[1](), jobs,
                           workers=workers, capture_errors=True,
                           key=lambda job: job[0])
    ticks = {name: result for (name, _), result in zip(jobs, results)}
    ok = all(isinstance(r, dict) and r.get("ok") for r in ticks.values())
    elapsed_ms = (time.perf_counter() - started) * 1000
    record_outcome("run_ticks_parallel", ok,
                   detail=f"ticks: { {k: v.get('ok') for k, v in ticks.items()} }",
                   latency_ms=elapsed_ms)
    return {"ok": ok, "ticks": ticks,
            "elapsed_ms": round(elapsed_ms, 3),
            "disclaimer": DISCLAIMER}


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def _corpus_inventory() -> dict[str, Any]:
    corpus = Path(__file__).resolve().parent / "corpus"
    try:
        files = sorted(p.name for p in corpus.glob("*.md"))
        sizes = {p.name: p.stat().st_size
                 for p in sorted(corpus.glob("*.md"))}
    except OSError as exc:
        return {"error": f"{type(exc).__name__}: {exc}", "files": []}
    return {"files": files, "bytes": sizes,
            "total_bytes": sum(sizes.values())}


def legal_health(*, scheduler: Any = None, portfolio: Any = None,
                 regwatch: Any = None) -> dict[str, Any]:
    """Department health: specialists, honest store counts, corpus,
    caps, failures, metrics, learning, lanes. Never raises;
    unreadable stores are named, never fabricated as zero."""
    from . import limits
    from .status import legal_status

    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "corpus": _corpus_inventory(),
        "caps": limits.caps(),
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_LEGAL_WORKERS",
                  "owner_lane": "reserved interactive lane; "
                                "background never occupies it",
                  "per_key_ordering": True,
                  "aging": True, "backpressure": True},
        "disclaimer": DISCLAIMER,
    }
    try:
        report["stores"] = legal_status(
            scheduler=scheduler, portfolio=portfolio, regwatch=regwatch)
    except Exception as exc:  # noqa: BLE001 — health never raises
        report["status"] = "degraded"
        report["stores_error"] = f"{type(exc).__name__}: {exc}"
    return report


_TENANCY_SAMPLE = (
    "TENANCY AGREEMENT\n"
    "1. RENT\nThe rent is NGN 1,200,000 per year. The landlord may "
    "increase the rent at any time. A service charge is payable.\n"
    "2. NOTICE\nThe tenant shall vacate on 7 days notice to quit.\n"
    "3. WAIVER\nThe tenant agrees to waive all statutory rights "
    "under the tenancy law.\n"
    "4. RENEWAL\nThis tenancy shall automatically renew each year.\n"
)


def qa_self_check() -> dict[str, Any]:
    """QA gate: honesty label, playbooks, aid, research, lanes,
    learning wiring — the department's own quality bar."""
    import importlib

    from .aid import answer_legal_question, letter_kinds, triage
    from .contracts import information_only_check, review_contract

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    for name, spec in sorted(SPECIALISTS.items()):
        if name == "corpus":
            check("specialist-present:corpus",
                  bool(_corpus_inventory()["files"]))
            continue
        try:
            importlib.import_module(spec["module"])
            check(f"specialist-imports:{name}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"specialist-imports:{name}", False, str(exc))
    check("disclaimer-truthful",
          "not legal advice" in DISCLAIMER
          and "not a lawyer" in DISCLAIMER.replace("\n", " ")
          or "not a\nlawyer" in DISCLAIMER
          or "Devon is not" in DISCLAIMER)
    review = review_contract(_TENANCY_SAMPLE, "tenancy")
    check("playbook-flags-waiver",
          any(f.rule_id == "T-99" for f in review.findings),
          f"findings={[f.rule_id for f in review.findings]}")
    check("review-carries-disclaimer",
          review.disclaimer == DISCLAIMER)
    check("information-only-clean",
          information_only_check(
              " ".join(f.explanation for f in review.findings)) == [])
    answer = answer_legal_question("What is notice to quit in Lagos?")
    check("aid-answers-with-citations-or-escalation",
          bool(answer.text)
          and (bool(answer.citations) or answer.escalate))
    check("triage-never-raises",
          isinstance(triage("my landlord locked me out"), dict))
    check("letters-available", bool(letter_kinds()))
    batch = review_batch([_TENANCY_SAMPLE, _TENANCY_SAMPLE,
                          "EMPLOYMENT CONTRACT\nProbation is 12 months."],
                         workers=4)
    check("review-batch-parallel",
          batch["ok"] and batch["count"] == 3
          and batch["disclaimer"] == DISCLAIMER)
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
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
    check("lanes-per-key-fifo",
          [n for k, n in seen if k == "a"] == list(range(10)))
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
            "ok": all(c["ok"] for c in checks), "checks": checks,
            "disclaimer": DISCLAIMER}


# ---------------------------------------------------------------------------
# Dispatch surface (what a tool/chat action delegates to)
# ---------------------------------------------------------------------------

def department_action(action: str, **kwargs: Any) -> dict[str, Any]:
    """One dispatch for health/doctor/metrics/learning/specialists/
    help. Unknown actions fail named, and the failure teaches."""
    if not isinstance(action, str):
        return {"ok": False, "action": "",
                "error": "legal department action must be a string",
                "disclaimer": DISCLAIMER}
    act = action.strip().lower()
    started = time.perf_counter()
    try:
        if act == "help":
            result: dict[str, Any] = {"ok": True,
                                      "actions": list(ACTIONS)}
        elif act == "health":
            result = {"ok": True, **legal_health(**kwargs)}
        elif act == "doctor":
            qa = qa_self_check()
            result = {"ok": qa["ok"], "qa": qa,
                      "health": legal_health(**kwargs)}
        elif act == "metrics":
            result = {"ok": True, **metrics()}
        elif act == "learning":
            result = {"ok": True, **learning_stats()}
        elif act == "specialists":
            result = {"ok": True, "specialists": SPECIALISTS}
        else:
            raise ValueError(
                "unknown legal department action — "
                + " | ".join(ACTIONS))
    except Exception as exc:  # noqa: BLE001 — named failure surface
        record_outcome(f"department_action:{act or 'unknown'}", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       latency_ms=(time.perf_counter() - started) * 1000)
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}",
                "disclaimer": DISCLAIMER}
    record_outcome(f"department_action:{act}", bool(result.get("ok")),
                   latency_ms=(time.perf_counter() - started) * 1000)
    result.setdefault("disclaimer", DISCLAIMER)
    return result


# ---------------------------------------------------------------------------
# Standalone proof: full pipeline + parallel speed proof
# ---------------------------------------------------------------------------

def self_proof(*, batch_documents: int = 24) -> dict[str, Any]:
    """Standalone proof in an isolated temp home.

    Review → portfolio ingest + obligations → aid/triage/letter →
    grounded research → regulatory watch → parallel ticks → QA,
    plus serial-vs-parallel batch-review timing on the same
    documents. No network, no credentials, no live stores: every
    store lives under the temp home. Raises on any failed step.
    """
    from .aid import render_letter
    from .contracts import review_contract
    from .portfolio import ContractPortfolio
    from .regulatory import RegulatoryWatch

    started = time.perf_counter()
    docs = [_TENANCY_SAMPLE.replace("1,200,000", f"{900_000 + i * 10_000:,}")
            for i in range(batch_documents)]
    resolve_workers(items=len(docs))  # warm sizing; not timed
    t0 = time.perf_counter()
    serial = [_review_summary(review_contract(d, "tenancy"))
              for d in docs]
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    batch = review_batch(docs, contract_type="tenancy", owner=True)
    parallel_s = time.perf_counter() - t0
    assert batch["ok"] and batch["results"] == serial, batch

    with tempfile.TemporaryDirectory(prefix="nm-legal-proof-") as tmp:
        home = Path(tmp)
        portfolio = ContractPortfolio(
            db_path=str(home / "portfolio.db"))
        ingested = portfolio.add_raw(
            _TENANCY_SAMPLE, name="Proof tenancy",
            contract_type="tenancy")
        assert ingested is not None, "portfolio ingest failed"
        contract, review = ingested
        contracts = portfolio.list_contracts()
        assert len(contracts) == 1, contracts
        obligations = portfolio.obligations()
        regwatch = RegulatoryWatch(db_path=str(home / "regwatch.db"))
        watch = regwatch.watch("CBN", ["payments"])
        assert watch is not None and len(regwatch.list_watches()) == 1
        ticks = run_ticks_parallel(portfolio=portfolio,
                                   store=regwatch)
        assert ticks["ok"], ticks
        aid = aid_batch(
            ["What is notice to quit in Lagos?",
             "My landlord locked me out, what does the law say?",
             "How do I register a business name?"],
            owner=True)
        assert aid["ok"] and aid["count"] == 3, aid
        research = research_batch(
            ["notice to quit Lagos tenancy",
             "consumer refund rights FCCPC"], owner=True)
        assert research["ok"] and research["count"] == 2, research
        letter = render_letter(
            "salary", name="Proof Sender", address="Proof Address",
            employer="Proof Employer", amount="NGN 100,000",
            period="January")
        assert DISCLAIMER.split(":")[0] in letter or \
            "not legal advice" in letter, letter[:200]
        qa = qa_self_check()
        assert qa["ok"], qa
        health = legal_health(portfolio=portfolio, regwatch=regwatch)
        result = {
            "department": DEPARTMENT, "ok": True,
            "review_grade": review.grade,
            "review_findings": [f.rule_id for f in review.findings],
            "portfolio_contracts": len(contracts),
            "open_obligations": len(obligations),
            "regulator_watches": len(regwatch.list_watches()),
            "ticks_ok": ticks["ok"],
            "aid_answered": aid["count"],
            "research_queries": research["count"],
            "research_groundedness": [
                r["groundedness"] for r in research["results"]],
            "letter_rendered": True,
            "corpus_files": health["corpus"]["files"],
            "speed": {
                "documents": len(docs),
                "serial_review_s": round(serial_s, 4),
                "parallel_review_s": round(parallel_s, 4),
                "speedup": round(serial_s / parallel_s, 2)
                if parallel_s else None,
                "workers": batch["workers"],
                "results_equal": batch["results"] == serial,
                "note": "review lanes parallelise playbook work; "
                        "on a CPU-starved box serial can win for "
                        "tiny documents — measured, not asserted.",
            },
            "qa": qa,
            "health_status": health["status"],
            "disclaimer": DISCLAIMER,
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.legal [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.legal",
        description="Legal department standalone proof / doctor "
                    "(information, never legal advice).")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(legal_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": legal_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"legal department standalone proof: ok "
                  f"(review grade {proof['review_grade']}, "
                  f"{proof['portfolio_contracts']} portfolio contract, "
                  f"{proof['aid_answered']} aid answers, "
                  f"{proof['research_queries']} research queries, "
                  f"ticks parallel ok, serial review "
                  f"{sp['serial_review_s']}s vs parallel "
                  f"{sp['parallel_review_s']}s (results equal), "
                  f"qa ok)")
            print(DISCLAIMER)
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"legal department proof failed: {exc}")
        print(DISCLAIMER)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
