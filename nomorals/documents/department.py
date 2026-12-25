"""The documents department as a complete corporation.

The specialists already cover the domain verbs — parsers for every
format, one document model, conversion/writers, comparison,
summarising, citations, contract review, the BM25 index, version
histories, OCR, pagewise PDF surgery, requirements, the parity
corpus, and the format studios (decks, sheets, word, pdfcraft,
indd).  This organ is the corporation around them, the departments
a Hollywood/Google/Apple-grade operation has around its
specialists, composed into the one system, never a parallel truth:

- **Specialists registry + pipeline** — every sub-department, its
  module and responsibility (:data:`SPECIALISTS`), and the stages
  a document travels (:data:`PIPELINE`): intake/detect, parallel
  parse batch, model, enrichment (summarize/citations/contracts/
  requirements), index, conversion, version state, recovery,
  learning, QA.
- **Parallel lanes, owner reserve, no starvation** — batches of
  documents parse/convert/summarize concurrently on
  ``core.lanes.PriorityLaneExecutor`` lanes: per-source FIFO
  ordering (one document's stages never overlap themselves),
  different documents never wait on each other, the
  owner-interactive lane has reserved workers so the owner's
  document never queues behind a background corpus batch, aging
  prevents starvation and backpressure is explicit with an
  unlimited owner override (``NM_DOCUMENTS_WORKERS=0`` /
  ``NM_DOCUMENTS_MAX_PENDING=0``).  Lane width is profile-aware
  (runtime tune sizing); capability is invariant — every profile
  parses every format, only width adapts.  Fast never means
  design down: no format, studio or stage is cut for speed.
- **State / persistence** — content-addressed version store
  (snapshot/list/diff/restore/prune, keep-all by default), BM25
  index with save/load + legacy migration, requirements store,
  document manifest/revision refs.
- **Metrics / observability** — per-action counters, latencies,
  failure counts, lane depths, health/status/doctor, format and
  capability cards.
- **Recovery / supervision** — one poison document in a batch is
  isolated and reported, never wedging the batch; corrupt version
  manifests are quarantined with the error named; index legacy
  formats migrate by rebuild; parse failures are honest
  ``DocumentError`` kinds, never silently-empty documents.
  Metrics/learning failures are fail-open.
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared ``core.department_learning`` contract
  under its true label: errored = failure, a blocked/unavailable
  route = denied (access path, never incompetence, never
  success), stale = failure, permission alone is never success.
  Stats and evolution targets are consumed back.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.documents`` prove the department operable
  alone in an isolated home: parse every sample format, convert,
  summarize, compare, citations, index search + save/load,
  version snapshot/restore/prune, parallel batch with poison
  isolation, owner lane under saturation, backpressure, and a
  serial-vs-parallel speed proof on identical work.

Owner sovereignty: limits are owner-overridable env caps with
unlimited defaults where the domain allows; nothing here gates,
filters or refuses the owner's documents.  Truly free, local and
offline.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import importlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..core.department_learning import (
    department_learning_stats,
    record_outcome,
)
from ..core.department_learning import (
    evolution_targets as _shared_evolution_targets,
)
from ..core.lanes import (
    BACKGROUND,
    INTERACTIVE,
    STANDARD,
    LaneFull,
    PriorityLaneExecutor,
    default_reserve,
    default_workers,
)

__all__ = [
    "DEPARTMENT",
    "PIPELINE",
    "SPECIALISTS",
    "TOOL_SPEC",
    "capability_matrix",
    "convert_batch",
    "department_status",
    "doctor",
    "evolution_targets",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "parse_batch",
    "qa_self_check",
    "record_documents_outcome",
    "register_tool",
    "resolve_workers",
    "run_document_batch",
    "run_documents_department",
    "self_proof",
    "sizing",
    "specialist_registry",
    "speed_proof",
    "suppress_learning",
]

DEPARTMENT = "documents"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "parsers": {
        "module": "nomorals.documents.parsers",
        "responsibility": "detect + parse every supported format "
                          "into the one model; honest DocumentError "
                          "kinds, never silently-empty"},
    "model": {
        "module": "nomorals.documents.model",
        "responsibility": "the one Document/Section/Table model, "
                          "full_text, serialisation round-trip"},
    "convert_writers": {
        "module": "nomorals.documents.convert",
        "responsibility": "convert to markdown/text/html/pdf/csv/"
                          "json/epub/docx/xlsx/pptx; stdlib writers"},
    "compare": {
        "module": "nomorals.documents.compare",
        "responsibility": "diff, similarity, word diff, html/"
                          "markdown/terminal renderers"},
    "summarize": {
        "module": "nomorals.documents.summarize",
        "responsibility": "extractive summary methods, tldr, "
                          "keywords/keyphrases, query summary"},
    "citations": {
        "module": "nomorals.documents.citations",
        "responsibility": "citation vs bibliography verification, "
                          "orphan report, DOI/URL shape"},
    "contracts": {
        "module": "nomorals.documents.contracts",
        "responsibility": "contract review against the legal "
                          "playbook, contract diff"},
    "index_search": {
        "module": "nomorals.documents.index",
        "responsibility": "BM25 full-text index, field/prefix/"
                          "phrase queries, save/load + migration"},
    "versions_state": {
        "module": "nomorals.documents.versions",
        "responsibility": "content-addressed version histories: "
                          "snapshot/list/diff/restore/prune, atomic "
                          "writes, corrupt-manifest quarantine"},
    "ocr": {
        "module": "nomorals.documents.ocr",
        "responsibility": "OCR for scanned PDFs/images, languages, "
                          "hocr/word boxes, honest availability"},
    "pagewise_pdf": {
        "module": "nomorals.documents.pagewise",
        "responsibility": "PDF page surgery: merge/split/rotate/"
                          "crop/protect/repair/archive/scan jobs"},
    "pdf_tables": {
        "module": "nomorals.documents.pdf_tables",
        "responsibility": "whitespace table recovery from PDF text"},
    "requirements": {
        "module": "nomorals.documents.requirements",
        "responsibility": "requirement extraction, graph, store, "
                          "span verification, reports"},
    "manifest": {
        "module": "nomorals.documents.manifest",
        "responsibility": "document revision refs + manifest "
                          "content addressing"},
    "limits_errors": {
        "module": "nomorals.documents.limits",
        "responsibility": "owner-overridable caps (0 = unlimited) "
                          "and the DocumentError kind system"},
    "corpus_parity": {
        "module": "nomorals.documents.corpus",
        "responsibility": "measured fidelity corpus + parity "
                          "reports for every format studio"},
    "decks_studio": {
        "module": "nomorals.documents.decks",
        "responsibility": "presentation deck model/editor/render, "
                          "parity + attribution"},
    "sheets_studio": {
        "module": "nomorals.documents.sheets",
        "responsibility": "workbook/cell/formula/calc engine, "
                          "editor, parity + attribution"},
    "word_studio": {
        "module": "nomorals.documents.word",
        "responsibility": "word document model/editor/ooxml, "
                          "parity + attribution"},
    "pdfcraft_studio": {
        "module": "nomorals.documents.pdfcraft",
        "responsibility": "PDF object model + incremental editor, "
                          "parity + attribution"},
    "indd_studio": {
        "module": "nomorals.documents.indd",
        "responsibility": "InDesign container/database/model, IDML "
                          "export family, fidelity measurement"},
    "expose_facade": {
        "module": "nomorals.documents.expose",
        "responsibility": "one facade surface: formats, read, "
                          "convert, summarize, compare, citations, "
                          "contract, versions, capabilities"},
    "lanes": {
        "module": "nomorals.documents.department",
        "responsibility": "parallel per-source FIFO batch lanes, "
                          "owner-interactive reserve, aging, "
                          "backpressure, batch pipeline"},
    "learning": {
        "module": "nomorals.documents.department",
        "responsibility": "department_learning record_outcome "
                          "success AND failure true labels, stats "
                          "and evolution-target consumption"},
    "qa": {
        "module": "nomorals.documents.department",
        "responsibility": "qa_self_check, doctor, standalone "
                          "self_proof, speed/fairness proofs"},
    "corporation": {
        "module": "nomorals.documents.department",
        "responsibility": "specialists registry, pipeline, "
                          "metrics, health, capability matrix, "
                          "tool dispatcher"},
}

#: Pipeline stages a document travels, intake to evolution.
PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "department": "intake",
     "responsibility": "source intake, format detection "
                       "(extension/magic/mime/text), owner vs "
                       "background lane choice"},
    {"stage": 2, "department": "parse_lanes",
     "responsibility": "parallel parse batch on per-source FIFO "
                       "lanes; poison documents isolated"},
    {"stage": 3, "department": "model",
     "responsibility": "one Document model: sections, tables, "
                       "metadata, full text"},
    {"stage": 4, "department": "enrichment",
     "responsibility": "summarize, citations, contract review, "
                       "requirements, pdf tables, OCR"},
    {"stage": 5, "department": "index",
     "responsibility": "BM25 index add/search, save/load, legacy "
                       "migration"},
    {"stage": 6, "department": "conversion",
     "responsibility": "convert batch to any target format; "
                       "studio editors for decks/sheets/word/pdf/"
                       "indd"},
    {"stage": 7, "department": "versions_state",
     "responsibility": "snapshot/list/diff/restore/prune version "
                       "histories, manifest revision refs"},
    {"stage": 8, "department": "recovery",
     "responsibility": "corrupt-manifest quarantine, index "
                       "rebuild migration, honest error kinds"},
    {"stage": 9, "department": "learning",
     "responsibility": "success AND failure outcomes into the "
                       "shared department-learning contract"},
    {"stage": 10, "department": "qa",
     "responsibility": "self-check, doctor, standalone proof, "
                       "serial-vs-parallel speed proof"},
)

TOOL_SPEC = {
    "name": "documents",
    "description": "Documents department: health, metrics, "
                   "learning, QA, parallel parse/convert batch "
                   "lanes, owner reserve, standalone proof. "
                   "Complete corporation, learns success and failure.",
    "actions": ("health", "metrics", "learning", "targets", "qa",
                "status", "capabilities", "specialists", "doctor",
                "demo", "speed-proof", "fairness"),
}

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "documents_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once.

    Local metrics still count; only the shared-contract forward is
    suppressed (QA failure-path probes use this so a synthetic
    failure never pollutes the evolution ledger)."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool,
           latency_ms: float | None, error: str = "") -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if error:
            row["last_error"] = error[:300]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_documents_outcome(action: str, success: bool, *,
                             detail: str = "",
                             latency_ms: float | None = None,
                             status: str | None = None) -> dict[str, Any]:
    """Record one documents outcome: local metrics + shared learning.

    Success AND failure both teach under their true label (a
    blocked/unavailable route passes ``status="denied"`` and is
    learned as an access-path slice, never as incompetence or
    success; stale is failure; permission is never success).
    Fail-open — learning never breaks document work."""
    _count(action, success, latency_ms,
           error="" if success else detail)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True, "local": True}
    try:
        if success:
            return record_outcome("documents", action, True,
                                  detail=detail,
                                  latency_ms=latency_ms,
                                  status=status)
        return record_outcome("documents", action, False,
                              detail=detail,
                              latency_ms=latency_ms,
                              status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        _log.debug("documents learning record unavailable: %s", exc)
        try:
            return record_outcome("documents", "learning_record", False,
                                  detail=f"errored: {exc}",
                                  status="errored")
        except Exception:  # noqa: BLE001 - never break the caller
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
    """Shared department-learning stats + local ledger (consumption
    side of the contract: what this department has learned)."""
    try:
        shared = department_learning_stats("documents")
    except Exception as exc:  # noqa: BLE001 - honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "local": metrics()}


def evolution_targets(limit: int = 10) -> list[dict[str, Any]]:
    """Ranked evolution targets for this department from the shared
    contract, falling back to the local ledger's failing actions
    (never invented evidence)."""
    try:
        targets = list(_shared_evolution_targets(limit, "documents"))
        if targets:
            return targets
    except Exception as exc:  # noqa: BLE001 - fall to local ledger
        _log.debug("documents evolution targets unavailable: %s", exc)
    local = []
    for name, row in metrics()["actions"].items():
        if row["failure"]:
            local.append({
                "source": "documents_local_ledger",
                "department": DEPARTMENT, "action": name,
                "failures": row["failure"], "calls": row["calls"],
                "last_error": row["last_error"],
                "lever": "code evolution"})
    local.sort(key=lambda t: -t["failures"])
    return local[:max(0, limit)]


# ---------------------------------------------------------------------------
# Lane sizing: profile-aware, owner override unlimited, capability invariant
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel document batches.

    Explicit > owner env ``NM_DOCUMENTS_WORKERS`` (``0`` =
    unlimited, sized to the work) > profile-aware runtime tune
    sizing > CPU count.  Capability never shrinks with the
    profile; only the scheduling width adapts."""
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_DOCUMENTS_WORKERS") or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None:
        try:
            chosen = default_workers()
        except Exception:  # noqa: BLE001 - sizing is advisory
            chosen = None
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


def _max_pending() -> int:
    raw = (os.environ.get("NM_DOCUMENTS_MAX_PENDING") or "").strip()
    try:
        return max(0, int(raw)) if raw else 0
    except ValueError:
        return 0


def sizing(profile_kind: str = "") -> dict[str, Any]:
    """Profile sizing envelope + capability invariant statement.

    Every profile carries the same specialists, formats and
    studios; only lane width adapts.  Nothing is designed down to
    small profiles."""
    return {
        "department": DEPARTMENT,
        "profile": profile_kind or "detected-at-runtime",
        "workers": resolve_workers(),
        "owner_reserve": default_reserve(),
        "max_pending": _max_pending(),
        "unlimited_owner_override": True,
        "capability_invariant": True,
        "specialists": sorted(SPECIALISTS),
        "pipeline_stages": [s["department"] for s in PIPELINE],
    }


def specialist_registry() -> dict[str, Any]:
    """The corporation chart: specialists + pipeline stages."""
    return {"department": DEPARTMENT,
            "specialists": {k: dict(v) for k, v in SPECIALISTS.items()},
            "count": len(SPECIALISTS),
            "pipeline": [dict(s) for s in PIPELINE]}


def capability_matrix() -> dict[str, Any]:
    """What the department can do, specialist by specialist, plus
    the expose facade's format/target capability card."""
    card: dict[str, Any] = {}
    try:
        from .expose import document_capabilities
        card = document_capabilities()
    except Exception as exc:  # noqa: BLE001 - honest absence
        card = {"error": str(exc)}
    return {
        "department": DEPARTMENT,
        "specialists": sorted(SPECIALISTS),
        "pipeline_stages": [s["department"] for s in PIPELINE],
        "formats": card.get("formats", []),
        "format_count": card.get("format_count", 0),
        "convert_targets": card.get("convert_targets", []),
        "parallel": "per-source FIFO batch lanes, documents "
                    "concurrent, owner-interactive reserve, aging, "
                    "backpressure",
        "state": "content-addressed version store, BM25 index "
                 "save/load + migration, requirements store",
        "recovery": "poison-document isolation, corrupt-manifest "
                    "quarantine, index rebuild migration, honest "
                    "error kinds",
        "learning": "department_learning success AND failure true "
                    "labels (denied=access path, stale=failure, "
                    "permission never success)",
        "sizing": sizing(),
    }


# ---------------------------------------------------------------------------
# Parallel batch pipeline: per-source FIFO, owner lane, failure isolation
# ---------------------------------------------------------------------------

def parallel_map(items: Iterable[Any], fn: Callable[[Any], Any], *,
                 key_fn: Callable[[Any], str] | None = None,
                 owner_fn: Callable[[Any], bool] | None = None,
                 workers: int | None = None,
                 max_pending: int | None = None) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel per-key lanes.

    Same key = strict FIFO (one source's stages never overlap);
    different keys run concurrently; owner items ride the reserved
    interactive lane.  Results in input order; the first failure
    in input order raises (other lanes still finish)."""
    seq = list(items)
    if not seq:
        return []
    width = resolve_workers(workers, items=len(seq))
    bound = _max_pending() if max_pending is None else max(0, max_pending)
    lanes = PriorityLaneExecutor(
        workers=width,
        interactive_reserve=min(default_reserve(), max(0, width - 1))
        if width > 1 else 0,
        max_pending={BACKGROUND: bound, STANDARD: bound} if bound else {},
        thread_name_prefix="nm-documents-lane", work_kind="unknown")
    try:
        futures = []
        for item in seq:
            owner = bool(owner_fn(item)) if owner_fn else False
            futures.append(lanes.submit(
                fn, item,
                priority=INTERACTIVE if owner else STANDARD,
                key=str(key_fn(item)) if key_fn else None))
        return [fut.result() for fut in futures]
    finally:
        lanes.shutdown(wait=True)


def run_document_batch(requests: Sequence[dict[str, Any]],
                       fn: Callable[[dict[str, Any]], Any], *,
                       workers: int | None = None) -> dict[str, Any]:
    """Batch pipeline stage: many document requests, parallel lanes.

    Each request carries ``source`` (the FIFO key) and optionally
    ``owner`` (reserved interactive lane).  One poison document
    failing never blocks or poisons the others; every outcome
    records into department learning under its true label."""
    started = time.perf_counter()
    seq = [dict(r) for r in requests]

    def one(request: dict[str, Any]) -> dict[str, Any]:
        action = str(request.get("action") or "batch")
        t0 = time.perf_counter()
        try:
            result = fn(request)
        except Exception as exc:  # noqa: BLE001 - isolation per lane
            kind = str(getattr(exc, "kind", "") or "")
            denied = kind in ("missing_dependency", "permission",
                              "denied")
            record_documents_outcome(
                action, False,
                detail=f"{'denied' if denied else 'errored'}: "
                       f"{type(exc).__name__}: {exc}",
                latency_ms=(time.perf_counter() - t0) * 1000,
                status="denied" if denied else "errored")
            return {"ok": False, "source": request.get("source", ""),
                    "action": action, "denied": denied,
                    "error": f"{type(exc).__name__}: {exc}",
                    "kind": kind}
        record_documents_outcome(
            action, True, detail="batch request completed",
            latency_ms=(time.perf_counter() - t0) * 1000)
        return {"ok": True, "source": request.get("source", ""),
                "action": action, "result": result}

    results = parallel_map(
        seq, one,
        key_fn=lambda r: str(r.get("source") or "default"),
        owner_fn=lambda r: bool(r.get("owner")),
        workers=workers)
    ok = sum(1 for r in results if r["ok"])
    return {"department": DEPARTMENT, "results": results,
            "ok": ok, "failed": len(results) - ok,
            "elapsed_s": round(time.perf_counter() - started, 4)}


def parse_batch(items: Sequence[dict[str, Any]], *,
                workers: int | None = None) -> dict[str, Any]:
    """Parse many documents in parallel (per-source FIFO lanes).

    Items: ``{source, data: bytes, filename, owner}`` or
    ``{source: path}``.  Results carry the parsed ``Document``;
    failures are isolated per document with their error kind."""
    from .parsers import parse_bytes, parse_path

    def parse_one(request: dict[str, Any]) -> Any:
        data = request.get("data")
        if data is not None:
            return parse_bytes(
                bytes(data),
                filename=str(request.get("filename")
                             or request.get("source") or ""))
        return parse_path(str(request.get("source") or ""))

    requests = [dict(item, action="parse_batch") for item in items]
    # parse_bytes already records its own outcome; suppress the
    # batch-level double-record for the parse action itself.
    with suppress_learning():
        batch = run_document_batch(requests, parse_one,
                                   workers=workers)
    record_documents_outcome(
        "parse_batch", batch["failed"] == 0,
        detail=f"parsed {batch['ok']}/{len(requests)} document(s) "
               f"in parallel batch",
        latency_ms=batch["elapsed_s"] * 1000,
        status=None if batch["failed"] == 0 else "errored")
    return batch


def convert_batch(items: Sequence[dict[str, Any]], target: str, *,
                  workers: int | None = None) -> dict[str, Any]:
    """Convert many documents to ``target`` in parallel lanes.

    Items as in :func:`parse_batch`; results carry the converted
    output (str or bytes) per document, failures isolated."""
    from .expose import convert_file

    def convert_one(request: dict[str, Any]) -> Any:
        data = request.get("data")
        if data is not None:
            return convert_file(
                bytes(data), target,
                filename=str(request.get("filename")
                             or request.get("source") or ""))
        return convert_file(str(request.get("source") or ""), target)

    requests = [dict(item, action="convert_batch") for item in items]
    return run_document_batch(requests, convert_one, workers=workers)


def speed_proof(items: int = 24, *, sleep_s: float = 0.02) -> dict[str, Any]:
    """Serial-vs-parallel proof on identical latency-bound work,
    plus owner-lane wait under saturation and per-source ordering.

    Stage latency is sleep-simulated IO (parse/convert stages
    block on IO and decompression); lanes parallelise it —
    measured, not asserted."""
    sources = max(2, min(12, items // 2 or 2))
    work = [(f"doc-{i % sources}", i) for i in range(items)]
    ordered: dict[str, list[int]] = {}
    order_lock = threading.Lock()

    def job(pair: tuple[str, int]) -> int:
        time.sleep(sleep_s)
        with order_lock:
            ordered.setdefault(pair[0], []).append(pair[1])
        return pair[1]

    t0 = time.perf_counter()
    for pair in work:
        time.sleep(sleep_s)
    serial_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    parallel_map(work, job, key_fn=lambda p: p[0], workers=sources)
    parallel_s = time.perf_counter() - t0
    ordering_ok = all(vals == sorted(vals) for vals in ordered.values())

    lanes = PriorityLaneExecutor(workers=3, interactive_reserve=1,
                                 thread_name_prefix="nm-documents-owner", work_kind="io")
    try:
        gate = threading.Event()
        blockers = [lanes.submit(gate.wait, 5, priority=BACKGROUND,
                                 key=f"bg-{i}") for i in range(3)]
        time.sleep(0.05)
        t0 = time.perf_counter()
        owner_fut = lanes.submit(lambda: "owner-ok",
                                 priority=INTERACTIVE, key="owner")
        assert owner_fut.result(timeout=5) == "owner-ok"
        owner_wait_s = time.perf_counter() - t0
        gate.set()
        for fut in blockers:
            fut.result(timeout=5)
        lane_stats = lanes.stats()
    finally:
        lanes.shutdown(wait=True)
    proof = {
        "department": DEPARTMENT, "ok": ordering_ok,
        "items": items, "sources": sources,
        "serial_s": round(serial_s, 4),
        "parallel_s": round(parallel_s, 4),
        "speedup": round(serial_s / parallel_s, 2) if parallel_s else None,
        "per_source_ordering": ordering_ok,
        "owner_wait_s": round(owner_wait_s, 4),
        "lanes": lane_stats,
        "note": "latency is sleep-simulated stage IO; per-source "
                "FIFO lanes parallelise independent documents",
    }
    record_documents_outcome(
        "speed_proof", bool(ordering_ok),
        detail=f"serial {serial_s:.3f}s vs parallel "
               f"{parallel_s:.3f}s, owner wait {owner_wait_s:.4f}s",
        latency_ms=(serial_s + parallel_s) * 1000,
        status=None if ordering_ok else "errored")
    return proof


# ---------------------------------------------------------------------------
# Health / status / QA / standalone proof
# ---------------------------------------------------------------------------

def department_status() -> dict[str, Any]:
    """Department status: specialists, pipeline, metrics, learning,
    lanes, format card.  Never raises."""
    card: dict[str, Any] = {}
    try:
        from .expose import document_capabilities
        card = document_capabilities()
    except Exception as exc:  # noqa: BLE001 - status never raises
        _log.debug("documents capability card unavailable: %s", exc)
    return {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "pipeline": [dict(s) for s in PIPELINE],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": sizing(),
        "format_count": card.get("format_count", 0),
        "convert_targets": card.get("convert_targets", []),
    }


def health() -> dict[str, Any]:
    """Department health surface (never raises)."""
    try:
        return department_status()
    except Exception as exc:  # noqa: BLE001 - health never raises
        return {"department": DEPARTMENT, "status": "degraded",
                "error": f"{type(exc).__name__}: {exc}"}


def doctor() -> dict[str, Any]:
    """Doctor: QA gate + health, one report."""
    qa = qa_self_check()
    return {"department": DEPARTMENT, "ok": qa["ok"], "qa": qa,
            "health": health()}


_SAMPLE_MD = (
    "# Quarterly Report\n\n"
    "Revenue grew across every region this quarter. "
    "The northern region led growth with strong demand. "
    "Costs stayed flat while revenue grew steadily.\n\n"
    "## Outlook\n\n"
    "The outlook remains bright for the next quarter. "
    "Growth should continue as demand stays strong.\n")


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists importable, parse/convert/summarize/
    compare/citations, index, versions, lanes ordering / owner
    reserve / backpressure, learning wiring, profile invariants.
    Failure is reported, never hidden."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("specialists-declared", len(SPECIALISTS) >= 20
          and all(s["module"] and s["responsibility"]
                  for s in SPECIALISTS.values()))
    importable = []
    for spec in SPECIALISTS.values():
        try:
            importlib.import_module(spec["module"])
            importable.append(spec["module"])
        except Exception as exc:  # noqa: BLE001 - reported, not hidden
            check(f"import-{spec['module']}", False, str(exc))
    check("specialists-importable",
          set(importable) == {s["module"]
                              for s in SPECIALISTS.values()},
          f"{len(set(importable))} modules")
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    check("capability-invariant",
          sizing("embedded")["specialists"]
          == sizing("server")["specialists"]
          and sizing("embedded")["capability_invariant"])

    from .expose import convert_document, document_capabilities, read_document, summarize_document
    from .model import full_text
    card = document_capabilities()
    check("format-card", card["format_count"] >= 16
          and len(card["convert_targets"]) >= 8,
          f"{card['format_count']} formats")
    doc = read_document(data=_SAMPLE_MD.encode(), filename="qa.md")
    check("parse-markdown", "Revenue grew" in full_text(doc))
    csv_doc = read_document(data=b"name,value\nalpha,1\nbeta,2\n",
                            filename="qa.csv")
    check("parse-csv-table", bool(csv_doc.tables))
    json_doc = read_document(data=b'{"title": "QA", "n": 3}',
                             filename="qa.json")
    check("parse-json", bool(full_text(json_doc).strip()))
    html_doc = read_document(
        data=b"<html><head><title>QA Page</title></head>"
             b"<body><h1>Hello</h1><p>World text.</p></body></html>",
        filename="qa.html")
    check("parse-html", "World text" in full_text(html_doc))
    check("convert-markdown",
          "Revenue" in str(convert_document(doc, "markdown")))
    check("convert-html", "<" in str(convert_document(doc, "html")))
    check("summarize", bool(summarize_document(doc, sentences=2)))

    from .citations import verify_citations
    from .compare import compare_documents
    other = read_document(
        data=_SAMPLE_MD.replace("bright", "uncertain").encode(),
        filename="qa2.md")
    comparison = compare_documents(doc, other)
    check("compare", 0.0 <= comparison.similarity <= 1.0
          and comparison.similarity < 1.0)
    report = verify_citations(
        "Growth was strong [1].\n\nReferences\n[1] Smith, J. "
        "Quarterly Growth. 2024.\n")
    check("citations", report is not None)

    with tempfile.TemporaryDirectory() as tmp:
        from .index import DocumentIndex
        from .versions import VersionStore
        index = DocumentIndex()
        doc.id = doc.id or "qa-doc"
        index.add(doc)
        hits = index.search("revenue growth")
        check("index-search", bool(hits))
        index_path = Path(tmp) / "index.sqlite"
        index.save(index_path)
        loaded = DocumentIndex.load(index_path)
        check("index-save-load", bool(loaded.search("revenue")))
        store = VersionStore(Path(tmp) / "home")
        v1 = store.snapshot(_SAMPLE_MD.encode(), source="qa.md",
                            filename="qa.md", label="first")
        v2 = store.snapshot(
            _SAMPLE_MD.replace("bright", "brighter").encode(),
            source="qa.md", filename="qa.md", label="second")
        check("versions-snapshot",
              len(store.list("qa.md")) == 2 and v1.id != v2.id)
        check("versions-restore",
              b"brighter" in store.restore("qa.md", v2.id))
        check("versions-diff",
              store.diff("qa.md", v1.id, v2.id) is not None)
        removed = store.prune("qa.md", keep=1)
        check("versions-prune",
              removed == 1 and len(store.list("qa.md")) == 1)

    ordered: dict[str, list[int]] = {}
    lock = threading.Lock()

    def record(pair: tuple[str, int]) -> None:
        with lock:
            ordered.setdefault(pair[0], []).append(pair[1])

    parallel_map([(f"s{t}", n) for t in range(4) for n in range(15)],
                 record, key_fn=lambda p: p[0], workers=4)
    check("per-source-ordering",
          all(v == list(range(15)) for v in ordered.values()))
    lanes = PriorityLaneExecutor(
        workers=1, interactive_reserve=0,
        max_pending={STANDARD: 2, BACKGROUND: 2},
        thread_name_prefix="nm-documents-qa", work_kind="io")
    try:
        gate = threading.Event()
        lanes.submit(gate.wait, 5, priority=STANDARD, key="slow")
        deadline = time.monotonic() + 5
        while lanes.stats()["running"] < 1 \
                and time.monotonic() < deadline:
            time.sleep(0.005)
        lanes.submit(lambda: None, priority=STANDARD, key="a")
        lanes.submit(lambda: None, priority=STANDARD, key="b")
        try:
            lanes.submit(lambda: None, priority=STANDARD, key="c")
            check("backpressure-bounded", False, "no LaneFull raised")
        except LaneFull:
            check("backpressure-bounded", True)
        gate.set()
    finally:
        lanes.shutdown(wait=True)

    outcome = record_documents_outcome(
        "qa_self_check", True, detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    with suppress_learning():
        failed = record_documents_outcome(
            "qa_self_check", False,
            detail="errored: qa failure-path probe", status="errored")
        denied = record_documents_outcome(
            "qa_self_check", False,
            detail="denied: qa access-path probe", status="denied")
    check("failure-learning-wired",
          isinstance(failed, dict) and isinstance(denied, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


def self_proof(*, documents: int = 12, handler_sleep_s: float = 0.02,
               ) -> dict[str, Any]:
    """Standalone proof in an isolated temp home, no live system.

    Parallel parse batch (poison isolated) -> convert batch ->
    index search/save/load -> version snapshot/diff/restore/prune
    -> corrupt-manifest recovery -> owner lane + speed proof ->
    QA.  Raises on any failed step; the caller reports."""
    started = time.perf_counter()
    try:
        with tempfile.TemporaryDirectory(
                prefix="nm-documents-proof-") as tmp:
            home = Path(tmp)
            items = []
            for i in range(documents):
                text = _SAMPLE_MD.replace(
                    "Quarterly Report", f"Report {i}").replace(
                    "Revenue", f"Revenue{i}")
                items.append({
                    "source": f"doc-{i}.md", "filename": f"doc-{i}.md",
                    "data": text.encode(), "owner": i == 0})
            items.append({"source": "poison.docx",
                          "filename": "poison.docx",
                          "data": b"not a zip at all"})
            with suppress_learning():
                parsed = parse_batch(items, workers=6)
            assert parsed["ok"] == documents, parsed
            assert parsed["failed"] == 1
            docs = [r["result"] for r in parsed["results"] if r["ok"]]

            with suppress_learning():
                converted = convert_batch(items[:-1], "html",
                                          workers=6)
            assert converted["ok"] == documents, converted
            assert all("<" in str(r["result"])
                       for r in converted["results"])

            from .index import DocumentIndex
            from .versions import VersionStore
            index = DocumentIndex()
            for i, doc in enumerate(docs):
                doc.id = f"proof-{i}"
                index.add(doc)
            assert index.search("revenue growth")
            index_path = home / "index.sqlite"
            index.save(index_path)
            assert DocumentIndex.load(index_path).search("outlook")

            store = VersionStore(home)
            v1 = store.snapshot(items[0]["data"], source="doc-0.md",
                                filename="doc-0.md", label="first")
            changed = items[0]["data"].replace(b"bright", b"brighter")
            v2 = store.snapshot(changed, source="doc-0.md",
                                filename="doc-0.md", label="second")
            assert store.restore("doc-0.md", v2.id) == changed
            assert store.diff("doc-0.md", v1.id, v2.id) is not None
            assert store.prune("doc-0.md", keep=1) == 1

            # Corrupt-manifest recovery: named error + quarantine
            # copy kept for audit, never a silent empty history.
            manifest = store._manifest_path("doc-0.md")
            manifest.write_text("{corrupt", encoding="utf-8")
            try:
                store.list("doc-0.md")
                raise AssertionError("corrupt manifest not reported")
            except Exception as exc:
                assert "unreadable" in str(exc) or \
                    "malformed" in str(exc), exc
            assert Path(str(manifest) + ".corrupt").exists(), \
                "corrupt manifest was not quarantined"

            speed = speed_proof(items=24, sleep_s=handler_sleep_s)
            assert speed["ok"] and speed["speedup"] > 1.5, speed
            qa = qa_self_check()
            assert qa["ok"], f"qa failed: {qa}"
            proof = {
                "department": DEPARTMENT, "ok": True,
                "documents": documents,
                "parsed_ok": parsed["ok"],
                "poison_isolated": parsed["failed"],
                "converted_ok": converted["ok"],
                "index_documents": len(index),
                "versions_pruned": 1,
                "corrupt_manifest_quarantined": True,
                "speed": speed, "qa": qa,
                "health_status": health()["status"],
                "elapsed_s": round(time.perf_counter() - started, 3),
            }
    except Exception as exc:
        record_documents_outcome(
            "standalone_proof", False,
            detail=f"errored: {type(exc).__name__}: {exc}",
            status="errored")
        raise
    record_documents_outcome(
        "standalone_proof", True, detail="standalone proof completed",
        latency_ms=(time.perf_counter() - started) * 1000)
    return proof


# ---------------------------------------------------------------------------
# Tool dispatcher + CLI
# ---------------------------------------------------------------------------

def run_documents_department(action: str = "health",
                             **kwargs: Any) -> dict[str, Any]:
    """One dispatcher for the department tool surface."""
    verb = (action or "health").strip().lower().replace("_", "-")
    if verb in ("health", "status"):
        return {"ok": True, "health": health()}
    if verb == "metrics":
        return {"ok": True, "metrics": metrics()}
    if verb == "learning":
        return {"ok": True, "learning": learning_stats()}
    if verb == "targets":
        return {"ok": True,
                "targets": evolution_targets(int(kwargs.get("limit", 10)))}
    if verb == "capabilities":
        return {"ok": True, "capabilities": capability_matrix()}
    if verb == "specialists":
        return {"ok": True, "registry": specialist_registry()}
    if verb == "qa":
        qa = qa_self_check()
        return {"ok": qa["ok"], "qa": qa}
    if verb == "doctor":
        doc = doctor()
        return {"ok": doc["ok"], "doctor": doc}
    if verb in ("demo", "proof"):
        return {"ok": True, "proof": self_proof()}
    if verb in ("speed-proof", "fairness"):
        return {"ok": True, "speed_proof": speed_proof()}
    return {"ok": False, "error": f"unknown action {action!r}",
            "actions": list(TOOL_SPEC["actions"])}


def register_tool(registry: Any) -> Any:
    """Register the ``documents_department`` tool if a registry is
    handed to us (coordinator wires the shared registry)."""
    def documents_department(action: str = "health",
                             **kwargs: Any) -> dict[str, Any]:
        return run_documents_department(action, **kwargs)

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(
            "documents_department",
            description=TOOL_SPEC["description"], capability="db.read")
    except TypeError:
        decorator = register("documents_department")
    return decorator(documents_department)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.documents [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.documents",
        description="Documents department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            doc = doctor()
            print(json.dumps(doc, indent=2, default=str))
            return 0 if doc["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"documents department standalone proof: ok "
                  f"({proof['parsed_ok']} parsed in parallel batch, "
                  f"{proof['poison_isolated']} poison isolated, "
                  f"{proof['converted_ok']} converted, index "
                  f"{proof['index_documents']} docs, versions ok, "
                  f"owner wait {sp['owner_wait_s']}s under "
                  f"saturation, serial {sp['serial_s']}s vs parallel "
                  f"{sp['parallel_s']}s ({sp['speedup']}x), "
                  f"corrupt-manifest quarantine ok, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 - named failure, exit 1
        print(f"documents department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
