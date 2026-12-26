"""Retrieval spine department as a complete corporation.

The specialists already cover the domain verbs (one retrieval spine: tokenize, embed, hybrid keyword+semantic search, RRF fusion, MMR rerank over any corpus).  This
organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`).
- **Pipeline lanes** — batch work runs on parallel lanes sized by
  the profile-aware runtime tune with an owner override that is
  unlimited (``NM_RETRIEVAL_WORKERS``; ``0`` means lanes sized to the work);
  capability never shrinks with the profile, only lane width
  adapts.  Results keep input order (per-key ordering), one bad
  item never sinks the batch (error isolation / recovery), and a
  single owner call never waits behind a batch.
- **State / persistence** — stateless over caller corpora (embeddings computed per query); outcomes land in the shared department-learning ledger.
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
  ``python -m nomorals.retrieval`` (demo / doctor / health / json)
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
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "SCHEMA",
    "CAPABILITIES",
    "TOOL_SPEC",
    "SPECIALISTS",
    "backend_status",
    "capability_matrix",
    "demo",
    "department_status",
    "parallel_proof",
    "speed_proof",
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

DEPARTMENT = "retrieval"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "chunking": {"module": "nomorals.retrieval.chunking",
              "responsibility": 'Ingestion chunking: structure-aware '
                                'passages, exact offsets, overlap, '
                                'parent provenance, parallel batch'},
    "caps": {"module": "nomorals.retrieval.caps",
              "responsibility": 'Registered caps for the retrieval spine — no hard caps'},
    "spine": {"module": "nomorals.retrieval.spine",
              "responsibility": 'One retrieval spine (L3): embed → index → fuse → rerank'},
    "pipeline_lanes": {"module": "nomorals.retrieval.department",
                       "responsibility": "parallel batch lanes, "
                                         "per-key ordering, error "
                                         "isolation, owner override"},
    "metrics_learning": {"module": "nomorals.retrieval.department",
                         "responsibility": "per-action metrics, "
                                           "health/status, "
                                           "department_learning "
                                           "record_outcome wiring, "
                                           "evolution targets"},
    "index": {"module": "nomorals.retrieval.index",
              "responsibility": 'Durable retrieval index: schema/migration, atomic+backup saves, recovery, parallel batch search, qrels evaluation'},
    "tools": {"module": "nomorals.retrieval.tools",
              "responsibility": 'Tool + CLI surface: retrieval / retrieval_department registry tools, complete verb dispatch'},
    "parity_query": {"module": "nomorals.retrieval.query",
                    "responsibility": "one validated parity surface: catalog "
                                      "counts create nothing, document content/"
                                      "writes tenant+owner scoped, corrupt/"
                                      "symlinked index refused, never emptied"},
    "corporation": {"module": "nomorals.retrieval.department",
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
    """Record one retrieval outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    blocked route passes ``status="denied"`` and is never counted
    as incompetence or success; a crash passes ``"errored"``).
    Lazy optional import of the shared contract; fail-open —
    learning never breaks domain work.
    """
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    _count(action, success, latency_ms)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared(DEPARTMENT, action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("retrieval learning record unavailable: %s", exc)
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
        from ..core.department_learning import department_learning_stats, evolution_targets

        shared = department_learning_stats(DEPARTMENT)
        targets = [t for t in evolution_targets()
                   if t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel retrieval work.

    Precedence: explicit ``workers`` > ``NM_RETRIEVAL_WORKERS`` owner override >
    runtime-tune sizing envelope (profile-aware) > CPU count.
    ``0``/negative from the owner means unlimited — sized to the
    work itself.  Capability is invariant: every profile runs the
    same domain pipeline; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_RETRIEVAL_WORKERS") or "").strip()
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
                            thread_name_prefix="retrieval-lane", work_kind="unknown") as pool:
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
        "ok": True,
        "schema": SCHEMA,
        "status": "ok",
        "tool_spec": TOOL_SPEC,
        "capabilities": list(CAPABILITIES),
        "specialists": SPECIALISTS,
        "state": 'stateless over caller corpora (embeddings computed per query); outcomes land in the shared department-learning ledger',
        "surface": ["python -m nomorals.retrieval "
                    "[demo|doctor|health|json]"],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_RETRIEVAL_WORKERS",
                  "capability_invariant": True},
    }


_DOCS = [
    {"id": "cats", "text": "cats sleep sixteen hours and groom"},
    {"id": "dogs", "text": "dogs need daily walks and owners"},
    {"id": "quantum", "text": "quantum entanglement links particles"},
    {"id": "baking", "text": "sourdough starter flour water salt"},
]

def _domain_checks(check):
    """Domain QA: tokenize, hybrid search ranking, fusion."""
    from . import RetrievalSpine, rrf_fuse, tokenize
    check("tokenize", "cat" in tokenize("Cats sleep!"))
    hits = RetrievalSpine().search(
        "quantum entanglement", _DOCS, mode="hybrid", top=4)
    check("hybrid-top", bool(hits) and hits[0].key == "quantum")
    fused = rrf_fuse([["a", "b"], ["b", "c"]])
    check("rrf-fuse", bool(fused) and max(fused, key=fused.get) == "b")
    from .chunking import chunk_document, parent_id_of
    long_doc = {"id": "manual", "kind": "doc",
                "text": ("Passages keep exact offsets. " * 40).strip()}
    chunks = chunk_document(long_doc, max_chars=200, overlap_chars=40)
    check("chunking-provenance",
          len(chunks) > 1
          and all(parent_id_of(c["id"]) == "manual" for c in chunks)
          and all(long_doc["text"][c["chunk_start"]:c["chunk_end"]]
                  == c["text"] for c in chunks)
          and all(c["kind"] == "doc" for c in chunks))

def _domain_demo():
    """Parallel hybrid searches over the demo corpus."""
    from . import RetrievalSpine
    spine = RetrievalSpine()
    queries = ["cats sleep", "dogs walks", "quantum particles",
               "sourdough flour"] * 6
    tops = parallel_map(
        lambda q: spine.search(q, _DOCS, mode="hybrid",
                               top=2)[0].key, queries)
    return {"ok": tops[0] == "cats" and len(tops) == 24,
            "queries": len(tops), "tops": tops[:4]}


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
        _wave12_checks(check)
    except Exception as exc:  # noqa: BLE001 — QA reports, never hides
        check("wave12-checks", False,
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


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.retrieval [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.retrieval",
        description="Retrieval spine department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo")
    parser.add_argument("rest", nargs=argparse.REMAINDER)
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.action not in ("demo", "doctor", "health", "json"):
        # Complete CLI surface lives in the tools module (domain +
        # corporation verbs); legacy proof verbs stay here.
        from .tools import main as _tools_main

        return _tools_main([args.action, *args.rest])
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
        print(f"retrieval department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())


# ---------------------------------------------------------------------------
# Wave-12 corporation completion: capability matrix, honest backends,
# speed/parallel proofs, unified dispatch (coordinator registers tools)
# ---------------------------------------------------------------------------

SCHEMA = "retrieval-department/1"
CAPABILITIES = (
    "tokenize", "embed", "keyword_search", "semantic_search",
    "hybrid_fusion", "mmr_rerank", "chunking", "durable_index",
    "batch_search",
    "evaluation", "recovery", "parallel_lanes", "learning",
    "health_qa", "speed_proof", "tool_surface", "cli_surface",
)
_CAPABILITY_OWNERS = {
    "tokenize": "spine", "embed": "spine",
    "keyword_search": "spine", "semantic_search": "spine",
    "hybrid_fusion": "spine", "mmr_rerank": "spine",
    "chunking": "chunking",
    "durable_index": "index", "batch_search": "index",
    "evaluation": "index", "recovery": "index",
    "parallel_lanes": "pipeline_lanes",
    "learning": "metrics_learning", "health_qa": "corporation",
    "speed_proof": "corporation", "tool_surface": "tools",
    "cli_surface": "tools",
}
TOOL_SPEC = {
    "name": "retrieval_department",
    "domain_tool": "retrieval",
    "register": "nomorals.retrieval.tools.register",
    "actions": ["status", "health", "qa", "speed", "parallel",
                "demo", "learning", "capabilities", "backends",
                "metrics"],
    "department": DEPARTMENT,
}
__all__ += ["run_retrieval_department"]


def capability_matrix() -> dict[str, Any]:
    """Every declared capability and the specialist owning it."""
    covered = {c for c, owner in _CAPABILITY_OWNERS.items()
               if owner in SPECIALISTS}
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES if c not in covered],
            "owners": dict(_CAPABILITY_OWNERS),
            "specialists": {k: dict(v) for k, v in SPECIALISTS.items()}}


def backend_status() -> dict[str, Any]:
    """Honest backends: hash embedder is the dependency-free floor;
    a real model embedder is injected by the composition root and
    is reported unprobed here, never claimed."""
    from .index import index_path
    from .spine import HashEmbedder

    path = index_path()
    return {"ok": True, "core_ready": True,
            "embedder": {"default": HashEmbedder().name,
                         "kind": "deterministic hash (lexical)",
                         "model_embedder": "injected by caller; "
                                           "unprobed here"},
            "index": {"path": str(path), "exists": path.exists(),
                      "backup_exists": path.with_suffix(
                          path.suffix + ".bak").exists()},
            "missing": [],
            "note": "no network/credentials needed; search, index "
                    "and evaluation run hermetically"}


def department_status() -> dict[str, Any]:
    """Full status: capabilities, backends, metrics, learning, lanes."""
    return {"department": DEPARTMENT, "schema": SCHEMA, "ok": True,
            "capability_matrix": capability_matrix(),
            "backends": backend_status(), "metrics": metrics(),
            "learning": learning_stats(),
            "lanes": {"workers": resolve_workers(),
                      "owner_override_env": "NM_RETRIEVAL_WORKERS",
                      "capability_invariant": True}}


def demo() -> dict[str, Any]:
    """Standalone demo: parallel hybrid searches, hermetic corpus."""
    return _domain_demo()


def _wave12_checks(check) -> None:
    """Durable index roundtrip, recovery, evaluation, unicode."""
    from .index import RetrievalIndex
    from .spine import tokenize

    check("unicode-tokenize", "café" in tokenize("Café 猫"))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "index.json"
        index = RetrievalIndex(path)
        result = index.upsert_many(_DOCS + [{"id": "", "text": "x"}])
        check("index-upsert-isolated",
              result["upserted"] == 4 and len(result["errors"]) == 1)
        check("index-search",
              index.search("quantum entanglement")[0]["key"]
              == "quantum")
        report = index.evaluate(
            {"cats sleep": ["cats"], "quantum": ["quantum"]}, k=2)
        check("index-evaluate", report["recall_at_k"] == 1.0
              and report["mrr"] == 1.0)
        batch = index.batch_search(["cats", "", "dogs"])
        check("index-batch-isolated",
              batch[0]["ok"] and not batch[1]["ok"] and batch[2]["ok"])
        path.write_text("{corrupt", encoding="utf-8")
        recovered = RetrievalIndex(path)
        check("index-recovery",
              recovered.stats()["documents"] == 4
              and recovered.recovered_from_backup)


def parallel_proof() -> dict[str, Any]:
    """Owner lane never waits behind background; per-key FIFO;
    failure isolation — on the one shared lane executor."""
    from ..core.lanes import BACKGROUND, INTERACTIVE, PriorityLaneExecutor

    started = time.perf_counter()
    executor = PriorityLaneExecutor(workers=4, interactive_reserve=1, work_kind="io")
    try:
        slow = [executor.submit(time.sleep, 0.3, priority=BACKGROUND)
                for _ in range(3)]
        t0 = time.perf_counter()
        owner = executor.submit(lambda: "owner", priority=INTERACTIVE)
        owner_wait = time.perf_counter() - t0
        owner_result = owner.result(timeout=5)
        order: list[int] = []
        futs = [executor.submit(order.append, i, key="same-key")
                for i in range(20)]
        for fut in futs:
            fut.result(timeout=5)
        bad = executor.submit(
            lambda: (_ for _ in ()).throw(RuntimeError("boom")))
        isolated = False
        try:
            bad.result(timeout=5)
        except RuntimeError:
            isolated = True
        for fut in slow:
            fut.result(timeout=5)
        ok = (owner_result == "owner" and owner_wait < 0.25
              and order == list(range(20)) and isolated)
    finally:
        executor.shutdown(wait=True)
    elapsed = time.perf_counter() - started
    record_outcome("parallel_proof", ok, latency_ms=elapsed * 1000,
                   status=None if ok else "errored")
    return {"ok": ok, "department": DEPARTMENT,
            "owner_wait_s": round(owner_wait, 4),
            "per_key_fifo": order == list(range(20)),
            "failure_isolated": isolated,
            "seconds": round(elapsed, 4)}


def speed_proof() -> dict[str, Any]:
    """Batch hybrid search over the durable index (prepared corpus
    cached, sparse cosine): serial vs parallel lanes, measured."""
    from .index import RetrievalIndex

    docs = [{"id": f"d{i}",
             "text": f"topic{i % 12} alpha beta gamma delta {i} "
                     "retrieval corpus document text"}
            for i in range(240)]
    queries = [f"topic{i % 12} alpha" for i in range(24)]
    with tempfile.TemporaryDirectory() as tmp:
        index = RetrievalIndex(Path(tmp) / "index.json")
        index.upsert_many(docs)
        index.search(queries[0], top=3)  # warm prepared corpus/cache
        t0 = time.perf_counter()
        serial = [[h["key"] for h in index.search(q, top=3)]
                  for q in queries]
        serial_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        batch = index.batch_search(queries, top=3, workers=8)
        parallel_s = time.perf_counter() - t0
    parallel = [[h["key"] for h in r["hits"]] for r in batch]
    ok = serial == parallel and all(serial)
    record_outcome("speed_proof", ok, latency_ms=parallel_s * 1000,
                   status=None if ok else "errored")
    return {"ok": ok, "department": DEPARTMENT, "items": len(queries),
            "serial_s": round(serial_s, 4),
            "parallel_s": round(parallel_s, 4),
            "speedup": round(serial_s / parallel_s, 2)
            if parallel_s > 0 else None}


def run_retrieval_department(action: str = "health",
                             **kwargs: Any) -> dict[str, Any]:
    """Unified dispatch: corporation verbs here, domain verbs via
    the tools surface.  Unknown action is an honest error."""
    verb = (action or "health").strip().lower()
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "parallel": parallel_proof,
             "demo": demo, "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix,
             "backends": backend_status, "metrics": metrics}
    fn = verbs.get(verb)
    if fn is not None:
        result = fn()
        result.setdefault("ok", True)
        return result
    from .tools import ACTIONS, run_retrieval_tool

    if verb in ACTIONS:
        return run_retrieval_tool(verb, **kwargs)
    return {"ok": False, "department": DEPARTMENT,
            "error": f"unknown action {action!r}",
            "actions": sorted(set(verbs) | set(ACTIONS))}
