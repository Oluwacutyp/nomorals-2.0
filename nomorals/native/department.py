"""The native department as a complete corporation.

The kernels themselves (``nomorals.native``: vecsim top-k, mlptrain,
bpe, memextract, plus ``biometric``) cover the domain verbs.  This
organ is the corporation around them — the departments a
Hollywood/Google/Apple-grade operation has around its specialists,
composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  responsibility (:data:`SPECIALISTS`), and the pipeline stages
  they form (:data:`PIPELINE`).
- **Parity verification, honest labels** — :func:`verify_kernels`
  runs each loaded C++ kernel against its pure-Python reference in
  parallel lanes.  A measured agreement is ``verified=True, ok=True``;
  a measured disagreement is ``verified=True, ok=False`` and
  quarantines that kernel to the reference (recovery, owner-resettable);
  a missing/quarantined kernel is ``verified=False`` UNVERIFIED —
  recorded as such, never as verification, never blocking the owner.
  Fallback-vs-reference agreement is never flattered into native
  verification.
- **Parallel batch lanes** — :func:`topk_batch`, :func:`dot_batch`,
  :func:`normalize_batch`, :func:`bpe_encode_batch` and
  :func:`mem_batch` fan independent kernel work over lanes with
  input-order results (per-key ordering), one shared packed matrix
  for top-k (no per-query flattening), profile-aware width and an
  unlimited owner override (``NM_NATIVE_WORKERS``, ``0`` =
  unlimited).  Capability is invariant across profiles.
- **Recovery / supervision** — parallel build with backup/restore of
  a working library on failed rebuild, partial-build re-probe,
  quarantine + owner reset, ``NM_NATIVE_LIB_DIR`` alternate library
  directory (standalone/recovery builds never touch the package
  tree), atomic provision/metrics records.
- **Metrics / learning** — durable per-action counters (atomic
  snapshot under ``$NM_HOME/native/``, recovered on restart) plus
  the shared ``core.department_learning`` contract under true
  labels: verified pass = success, verified failure = errored,
  no compiler / provision route blocked = denied (access path),
  unverified = pending, permission (biometric) never success.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.native [demo|doctor|health|json|verify]``
  prove the department operable alone: fallback correctness against
  known answers, batch lanes, honest unverified labels, and — when a
  compiler exists — a real parallel build of all four kernels into
  an isolated temp library dir with full parity verification.

Truly free: nothing here adds moral filtering or artificial
limitation; gates measure parity/correctness only, the fallback
always answers, and the owner can force, quarantine, reset and
override width without limit.
"""

from __future__ import annotations

import argparse
import array
import contextlib
import contextvars
import json
import logging
import math
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "PIPELINE",
    "SPECIALISTS",
    "TOOL_SPEC",
    "bpe_encode_batch",
    "dot_batch",
    "evolution_targets",
    "health",
    "kernel_status",
    "learning_stats",
    "main",
    "mem_batch",
    "metrics",
    "native_health",
    "normalize_batch",
    "qa_self_check",
    "record_outcome",
    "register_tool",
    "resolve_workers",
    "self_proof",
    "suppress_learning",
    "topk_batch",
    "verification_summary",
    "verify_kernels",
]

DEPARTMENT = "native"

CAPABILITIES = (
    "vecsim_topk", "mlp_train", "bpe", "memextract", "biometric",
    "parallel_build", "compiler_provision", "parity_verification",
    "quarantine_recovery", "batch_lanes", "fallback_reference",
    "parity_query", "learning", "metrics", "doctor",
)
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "vecsim": {
        "module": "nomorals.native",
        "responsibility": "C++ top-k cosine search with runtime SIMD "
                          "dispatch (AVX2/SSE2/NEON), pure-Python "
                          "reference fallback"},
    "mlptrain": {
        "module": "nomorals.native",
        "responsibility": "C++ batch forward/backward + SGD for the "
                          "native next-token MLP trainer, shape-"
                          "validated before any pointer crosses"},
    "bpe": {
        "module": "nomorals.native",
        "responsibility": "C++ BPE trainer/encoder, merge-order "
                          "parity with the Python reference, "
                          "malformed streams refused to fallback"},
    "memextract": {
        "module": "nomorals.native",
        "responsibility": "C++ heuristic memory-extraction pass, "
                          "truncation/bad-UTF8 refused to reference"},
    "biometric": {
        "module": "nomorals.native.biometric",
        "responsibility": "Termux fingerprint approval, lockout "
                          "ledger, busy guard; permission never "
                          "recorded as success"},
    "build_provision": {
        "module": "nomorals.native",
        "responsibility": "parallel build (gcc/clang/MSVC), "
                          "compiler self-provision, backup/restore, "
                          "atomic provision record, retry backoff"},
    "fallback_reference": {
        "module": "nomorals.native",
        "responsibility": "pure-Python reference implementations: "
                          "the parity oracle and the always-available "
                          "answer when no library is built"},
    "parity_query": {"module": "nomorals.native.query",
                     "responsibility": "one validated parity "
                                       "surface: catalog counts "
                                       "create nothing, vector/"
                                       "text content tenant+owner "
                                       "scoped, corrupt/symlinked "
                                       "store refused never "
                                       "emptied; build/quarantine "
                                       "stay on build/recovery "
                                       "surfaces"},
    "corporation": {
        "module": "nomorals.native.department",
        "responsibility": "specialists registry, parallel batch "
                          "lanes, parity verification, quarantine/"
                          "recovery, durable metrics, health, QA, "
                          "standalone proof"},
}

PIPELINE: tuple[dict[str, Any], ...] = (
    {"stage": 1, "department": "detect",
     "responsibility": "compiler + library + SIMD detection"},
    {"stage": 2, "department": "build_provision",
     "responsibility": "parallel compile / provision, backup-restore"},
    {"stage": 3, "department": "load",
     "responsibility": "per-slot lazy load, signature-once, quarantine"},
    {"stage": 4, "department": "verify",
     "responsibility": "parity vs Python reference, honest "
                       "verified/unverified, quarantine on failure"},
    {"stage": 5, "department": "serve",
     "responsibility": "kernel entry points + parallel batch lanes, "
                       "fallback always answers"},
    {"stage": 6, "department": "learning",
     "responsibility": "success AND failure into the shared "
                       "department-learning contract, true labels"},
    {"stage": 7, "department": "qa",
     "responsibility": "self-check + standalone proof"},
)

TOOL_SPEC = {
    "name": "native_department",
    "description": "Native department: kernel status, parity "
                   "verification (honest verified/unverified), "
                   "parallel batch top-k, build/ensure, quarantine/"
                   "reset recovery, metrics, learning, QA. The "
                   "existing 'native' tool keeps status/build/"
                   "benchmark; this is the corporation surface.",
    "actions": ("health", "metrics", "learning", "verify",
                "benchmark", "qa", "proof", "build", "ensure",
                "quarantine", "reset"),
}


def _native() -> Any:
    """The kernel package, imported lazily (no import cycle)."""
    from .. import native as _mod

    return _mod


def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width: explicit > ``NM_NATIVE_WORKERS`` (0 = unlimited)
    > profile tune > CPU.  Capability invariant across profiles."""
    return _native().resolve_workers(workers, items=items)


# ---------------------------------------------------------------------------
# Metrics (durable snapshot + recovery) + learning ledger
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_metrics_loaded_from: str = ""
_proof_lock = threading.Lock()
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "native_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _metrics_path() -> Path:
    try:
        from ..core.paths import nm_path

        return nm_path("native", "department-metrics.json")
    except Exception:  # noqa: BLE001 - standalone fallback
        home = Path(os.environ.get("NM_HOME") or "~/.nomorals")
        return home.expanduser() / "native" / "department-metrics.json"


def _load_metrics_locked() -> None:
    """Recover durable counters once per store location (restart /
    NM_HOME switch); a torn snapshot is ignored, never fatal."""
    global _metrics_loaded_from
    path = _metrics_path()
    if _metrics_loaded_from == str(path):
        return
    _metrics_loaded_from = str(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        actions = data.get("actions") if isinstance(data, dict) else None
        if isinstance(actions, dict):
            for name, row in actions.items():
                if isinstance(row, dict) and name not in _metrics:
                    _metrics[name] = {
                        "calls": int(row.get("calls") or 0),
                        "success": int(row.get("success") or 0),
                        "failure": int(row.get("failure") or 0),
                        "other": int(row.get("other") or 0),
                        "latency_ms_total": float(
                            row.get("latency_ms_total") or 0.0),
                        "latency_ms_max": float(
                            row.get("latency_ms_max") or 0.0),
                        "last_error": str(row.get("last_error") or ""),
                    }
    except (OSError, ValueError, TypeError):
        pass


def _persist_metrics_locked() -> None:
    """Atomic snapshot (tmp + replace); fail-open, department-level
    actions only — never on a per-kernel hot path."""
    path = _metrics_path()
    tmp = path.with_name(
        f".{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(
            {"department": DEPARTMENT, "actions": _metrics,
             "at": time.time()}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _count(action: str, success: bool,
           latency_ms: float | None, error: str = "",
           status: str | None = None) -> None:
    # Label-aware: pending/denied/permission are neither success nor
    # failure — unverified is not a failure, permission never success.
    label = (status or "").strip().lower()
    with _lock:
        _load_metrics_locked()
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "other": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row.setdefault("other", 0)
        row["calls"] += 1
        if label in ("pending", "denied", "permission"):
            row["other"] += 1
        else:
            row["success" if success else "failure"] += 1
        if error:
            row["last_error"] = error[:300]
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))
        _persist_metrics_locked()


def record_outcome(department: str, action: str, success: bool, *,
                   detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one native outcome: durable local + shared learning.

    True labels: verified failure = ``errored``, blocked route
    (no compiler) = ``denied``, unverified = ``pending``,
    permission alone never success.  Fail-open always.
    """
    if not isinstance(department, str) or not department.strip() \
            or not isinstance(action, str) or not action.strip():
        raise ValueError("department/action must be non-empty strings")
    if not isinstance(success, bool):
        raise ValueError("success must be a boolean")
    if latency_ms is not None and (
            isinstance(latency_ms, bool)
            or not isinstance(latency_ms, (int, float))
            or not math.isfinite(float(latency_ms))
            or latency_ms < 0):
        raise ValueError("latency_ms must be a number >= 0")
    _count(action, success, latency_ms,
           error="" if success else detail, status=status)
    if _suppressed.get():
        return {"department": department, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared_record_outcome

        return _shared_record_outcome(
            department, action, success, detail=detail,
            latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 - fail-open by contract
        _log.debug("native learning unavailable: %s", exc)
        return {"department": department, "action": action,
                "recorded": False, "error": str(exc)}


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (durable, recovered)."""
    with _lock:
        _load_metrics_locked()
        actions = {name: dict(row) for name, row in _metrics.items()}
    for row in actions.values():
        calls = row["calls"] or 1
        row["latency_ms_mean"] = round(row["latency_ms_total"] / calls, 3)
        row["latency_ms_total"] = round(row["latency_ms_total"], 3)
        row["latency_ms_max"] = round(row["latency_ms_max"], 3)
    return {"department": DEPARTMENT, "actions": actions,
            "calls": sum(r["calls"] for r in actions.values()),
            "failures": sum(r["failure"] for r in actions.values()),
            "store": str(_metrics_path())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + the local durable ledger."""
    try:
        from ..core.department_learning import department_learning_stats

        shared: dict[str, Any] = department_learning_stats(DEPARTMENT)
    except Exception as exc:  # noqa: BLE001 - honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "local": metrics()}


def evolution_targets(limit: int = 10) -> list[dict[str, Any]]:
    """This department's evolution targets from the shared contract."""
    try:
        from ..core.department_learning import evolution_targets as _t

        return list(_t(limit, DEPARTMENT))
    except Exception as exc:  # noqa: BLE001 - honest absence
        _log.debug("native targets unavailable: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Parallel batch lanes (input-order results, per-key ordering)
# ---------------------------------------------------------------------------

def _parallel_map(fn: Callable[[Any], Any], items: Sequence[Any], *,
                  workers: int | None = None,
                  prefix: str = "native-batch") -> list[Any]:
    items = list(items)
    if not items:
        return []
    width = resolve_workers(workers, items=len(items))
    if width == 1 or len(items) == 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix=prefix, work_kind="unknown") as pool:
        # map preserves input order: per-key ordering for callers
        # keying results by position, however lanes interleave.
        return list(pool.map(fn, items))


def topk_batch(matrix: Sequence[Sequence[float]] | bytes
               | array.array,
               queries: Sequence[Sequence[float] | bytes], k: int, *,
               dim: int | None = None,
               workers: int | None = None) -> list[list[tuple[float, int]]]:
    """Top-k for many queries over one matrix, on parallel lanes.

    The matrix is packed to float32 ONCE and shared by every lane
    (the serial path re-flattened it per query); results come back
    in query order.  Native kernel when built (ctypes releases the
    GIL, lanes truly parallel), reference otherwise — same answers.
    """
    nat = _native()
    if isinstance(k, bool) or not isinstance(k, int) or k < 0:
        raise ValueError("topk_batch: k must be a whole number >= 0")
    if isinstance(matrix, (str, dict)) \
            or isinstance(queries, (str, bytes, dict)):
        raise ValueError(
            "topk_batch: matrix/queries must be row lists "
            "(a bare string is never char-split)")
    queries = list(queries)
    if any(isinstance(q, (str, dict)) for q in queries):
        raise ValueError("topk_batch: each query must be a vector")
    if k == 0 or not queries:
        return [[] for _ in queries]
    if isinstance(matrix, (bytes, bytearray, memoryview)):
        packed = bytes(matrix)
        if dim is None:
            if not queries:
                return []
            dim = len(nat._to_f32(queries[0]))
    elif isinstance(matrix, array.ArrayType):
        if matrix.typecode != "f":
            raise ValueError(
                f"topk_batch: flat array must be float32 ('f'), got "
                f"{matrix.typecode!r}")
        packed = matrix.tobytes()
        if dim is None:
            dim = len(nat._to_f32(queries[0]))
    else:
        if any(isinstance(row, (str, bytes, dict))
               for row in matrix):
            raise ValueError(
                "topk_batch: each matrix row must be a vector")
        rows = [list(row) for row in matrix]
        if not rows:
            return [[] for _ in queries]
        dim = len(rows[0]) if dim is None else dim
        for i, row in enumerate(rows):
            if len(row) != dim:
                raise ValueError(
                    f"topk_batch: row {i} has dim {len(row)}, "
                    f"expected {dim} (ragged matrix)")
        flat = array.array("f")
        for row in rows:
            flat.extend(float(v) for v in row)
        packed = flat.tobytes()
    if dim is None or dim <= 0:
        return [[] for _ in queries]
    return _parallel_map(
        lambda q: nat.topk_flat(packed, dim, q, k), queries,
        workers=workers, prefix="native-topk")


def dot_batch(pairs: Sequence[tuple[Any, Any]], *,
              workers: int | None = None) -> list[float]:
    """Dot products for many pairs, parallel lanes, input order."""
    nat = _native()
    if isinstance(pairs, (str, bytes, dict)):
        raise ValueError("dot_batch: pairs must be a list of pairs")
    pairs = list(pairs)
    if any(isinstance(pair, (str, bytes, dict))
           or len(pair) != 2 for pair in pairs):
        raise ValueError("dot_batch: each pair must be [a, b]")
    return _parallel_map(lambda pair: nat.dot(pair[0], pair[1]),
                         pairs, workers=workers,
                         prefix="native-dot")


def normalize_batch(vectors: Sequence[Sequence[float]], *,
                    workers: int | None = None) -> list[list[float]]:
    """L2-normalize many vectors, parallel lanes, input order."""
    nat = _native()
    if isinstance(vectors, (str, bytes, dict)):
        raise ValueError(
            "normalize_batch: vectors must be a list of vectors")
    vectors = list(vectors)
    if any(isinstance(v, (str, bytes, dict)) for v in vectors):
        raise ValueError(
            "normalize_batch: each vector must be a number list")
    return _parallel_map(nat.normalize, vectors,
                         workers=workers, prefix="native-normalize")


def bpe_encode_batch(words: Sequence[str], stream: array.array, *,
                     workers: int | None = None,
                     ) -> list[list[str] | None]:
    """Encode many words against one merge stream, parallel lanes.

    ``None`` entries are the honest fallback signal (kernel absent
    or stream malformed) — the caller runs its reference for those.
    """
    nat = _native()
    if isinstance(words, (str, bytes, dict)) or any(
            not isinstance(w, str) for w in words):
        raise ValueError(
            "bpe_encode_batch: words must be a list of strings "
            "(a bare string is never char-split)")
    return _parallel_map(
        lambda w: nat.bpe_encode_word(w, stream), list(words),
        workers=workers, prefix="native-bpe")


def mem_batch(texts: Sequence[str], *,
              workers: int | None = None,
              ) -> list[list[tuple[str, float, str, list[str]]] | None]:
    """Heuristic extraction for many texts, parallel lanes.

    ``None`` entries mean kernel absent/refused — reference path.
    """
    nat = _native()
    if isinstance(texts, (str, bytes, dict)) or any(
            not isinstance(x, str) for x in texts):
        raise ValueError(
            "mem_batch: texts must be a list of strings "
            "(a bare string is never char-split)")
    return _parallel_map(nat.mem_heuristic, list(texts),
                         workers=workers, prefix="native-mem")


# ---------------------------------------------------------------------------
# Parity verification: honest verified / unverified
# ---------------------------------------------------------------------------

def _verify_vec(nat: Any) -> dict[str, Any]:
    if not nat.available():
        return {"verified": False, "ok": None, "status": "unverified",
                "detail": "vecsim library not loaded; fallback answers"}
    matrix = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.6, 0.8, 0.0],
              [0.0, 0.0, 1.0], [-1.0, 0.0, 0.0]]
    query = [1.0, 0.0, 0.0]
    got = nat.topk(matrix, query, 3)
    want = nat.python_topk(matrix, query, 3)
    ok = ([i for _s, i in got] == [i for _s, i in want]
          and all(abs(gs - ws) < 1e-4
                  for (gs, _i), (ws, _j) in zip(got, want))
          and abs(nat.dot([1.0, 2.0], [3.0, 4.0]) - 11.0) < 1e-4
          and abs(sum(v * v for v in nat.normalize([3.0, 4.0]))
                  - 1.0) < 1e-5)
    return {"verified": True, "ok": bool(ok),
            "status": "verified" if ok else "verified_failure",
            "detail": f"topk/dot/normalize parity, simd={nat.simd_level()}"}


def _python_bpe_train(words: Sequence[str], freqs: Sequence[int],
                      target: int, min_freq: int) -> list[tuple[str, str]]:
    """Tiny reference BPE (QA oracle; mirrors the documented merge
    order: max count, lexicographically larger pair wins ties)."""
    splits = [list(w) for w in words]
    merges: list[tuple[str, str]] = []
    for _ in range(target):
        counts: dict[tuple[str, str], int] = {}
        for split, freq in zip(splits, freqs):
            for a, b in zip(split, split[1:]):
                counts[(a, b)] = counts.get((a, b), 0) + freq
        if not counts:
            break
        pair, count = max(counts.items(),
                          key=lambda item: (item[1], item[0]))
        if count < min_freq:
            break
        merges.append(pair)
        merged = pair[0] + pair[1]
        new_splits = []
        for split in splits:
            out, i = [], 0
            while i < len(split):
                if (i + 1 < len(split)
                        and (split[i], split[i + 1]) == pair):
                    out.append(merged)
                    i += 2
                else:
                    out.append(split[i])
                    i += 1
            new_splits.append(out)
        splits = new_splits
    return merges


def _verify_bpe(nat: Any) -> dict[str, Any]:
    if not nat.bpe_available():
        return {"verified": False, "ok": None, "status": "unverified",
                "detail": "bpe library not loaded; fallback answers"}
    words = ["low", "lower", "newest", "widest", "low"]
    freqs = [5, 2, 6, 3, 5]
    got = nat.bpe_train(words, freqs, target_merges=8, min_frequency=2)
    want = _python_bpe_train(words, freqs, 8, 2)
    if got is None:
        return {"verified": True, "ok": False,
                "status": "verified_failure",
                "detail": "kernel loaded but refused a valid train"}
    ok = got == want
    if ok and got:
        stream = nat.bpe_pack_stream(got)
        encoded = nat.bpe_encode_word("lowest", stream)
        ok = encoded is not None and "".join(encoded) == "lowest"
    return {"verified": True, "ok": bool(ok),
            "status": "verified" if ok else "verified_failure",
            "detail": f"bpe train/encode parity, {len(got)} merges"}


def _verify_mlp(nat: Any) -> dict[str, Any]:
    if not nat.mlp_available():
        return {"verified": False, "ok": None, "status": "unverified",
                "detail": "mlptrain library not loaded; fallback answers"}
    vocab, hidden, context = 8, 4, 2
    seqs = array.array("i", [1, 2, 3, 4, 5, 2, 3, 4])
    lens = array.array("i", [4, 4])
    buf = lambda n, v: array.array("d", [v] * n)  # noqa: E731
    loss, count, scratch = nat.mlp_batch(
        seqs, lens, buf(vocab * hidden, 0.01), buf(hidden * hidden, 0.01),
        buf(hidden, 0.0), buf(hidden * vocab, 0.01), buf(vocab, 0.0),
        context=context, lr=0.0, l2=0.0)
    ok = (count == 4 and math.isfinite(loss) and loss > 0
          and all(math.isfinite(g) for g in scratch))
    return {"verified": True, "ok": bool(ok),
            "status": "verified" if ok else "verified_failure",
            "detail": f"mlp batch loss={loss:.4f} count={count}"}


def _verify_mem(nat: Any) -> dict[str, Any]:
    if not nat.mem_available():
        return {"verified": False, "ok": None, "status": "unverified",
                "detail": "memextract library not loaded; fallback answers"}
    got = nat.mem_heuristic("I prefer tea in the morning. "
                            "We decided to ship on Friday.")
    if got is None:
        return {"verified": True, "ok": False,
                "status": "verified_failure",
                "detail": "kernel loaded but refused valid text"}
    ok = all(kind in ("preference", "decision", "relationship", "fact")
             and 0.0 <= imp <= 1.0 and isinstance(content, str)
             and isinstance(tags, list)
             for kind, imp, content, tags in got)
    return {"verified": True, "ok": bool(ok),
            "status": "verified" if ok else "verified_failure",
            "detail": f"memextract structural parity, {len(got)} memories"}


_VERIFIERS = {"vec": _verify_vec, "mlp": _verify_mlp,
              "bpe": _verify_bpe, "mem": _verify_mem}


def verify_kernels(*, workers: int | None = None,
                   quarantine_on_failure: bool = True,
                   ) -> dict[str, Any]:
    """Parity-verify every kernel in parallel lanes, honest labels.

    Verified failure quarantines that kernel to the Python reference
    (unless the owner disables it); unverified (absent) never blocks
    and is never recorded as success.  Owner force/reset always wins.
    """
    nat = _native()
    started = time.perf_counter()
    slots = list(_VERIFIERS)

    def _run(slot: str) -> dict[str, Any]:
        try:
            return _VERIFIERS[slot](nat)
        except Exception as exc:  # noqa: BLE001 - measured failure
            return {"verified": True, "ok": False,
                    "status": "verified_failure",
                    "detail": f"{type(exc).__name__}: {exc}"}

    results_list = _parallel_map(_run, slots, workers=workers,
                                 prefix="native-verify")
    kernels = dict(zip(slots, results_list))
    for slot, result in kernels.items():
        if result["verified"] and result["ok"]:
            record_outcome("native", f"verify_{slot}", True,
                           detail=result["detail"])
        elif result["verified"]:
            record_outcome(
                "native", f"verify_{slot}", False,
                detail=f"errored: verified parity failure: "
                       f"{result['detail']}", status="errored")
            if quarantine_on_failure:
                nat.quarantine_kernel(
                    slot, f"parity failure: {result['detail']}")
                result["quarantined"] = True
        else:
            record_outcome(
                "native", f"verify_{slot}", False,
                detail=f"unverified: {result['detail']}; pending "
                       f"evidence, not success", status="pending")
    summary = verification_summary(kernels)
    return {"department": DEPARTMENT, "kernels": kernels,
            **summary,
            "workers": resolve_workers(workers, items=len(slots)),
            "elapsed_s": round(time.perf_counter() - started, 4)}


def verification_summary(kernels: dict[str, dict[str, Any]],
                         ) -> dict[str, Any]:
    """One honest verdict over per-kernel verification results."""
    if not isinstance(kernels, dict) or any(
            not isinstance(r, dict)
            or not isinstance(r.get("verified"), bool)
            or ("ok" in r and r["ok"] is not None
                and not isinstance(r["ok"], bool))
            for r in kernels.values()):
        raise ValueError(
            "kernels must map slot -> {verified: bool, ok: bool} "
            "('false' is never a verdict)")
    verified = [r for r in kernels.values() if r.get("verified")]
    failed = [r for r in verified if not r.get("ok")]
    if failed:
        status = "verified_failure"
    elif verified and len(verified) == len(kernels):
        status = "verified"
    elif verified:
        status = "partially_verified"
    else:
        status = "unverified"
    return {"status": status,
            "verified": status == "verified",
            "ok": (False if failed else
                   True if status == "verified" else None),
            "verified_kernels": len(verified),
            "failed_kernels": len(failed),
            "total_kernels": len(kernels)}


def kernel_status(*, verify: bool = False,
                  workers: int | None = None) -> dict[str, Any]:
    """Per-kernel built/loaded/backend + biometric, parallel probes.

    ``verify=True`` additionally runs parity verification; without
    it every kernel is honestly ``unverified`` (loaded != verified).
    """
    nat = _native()
    info = nat.info()
    kernels = {
        "vec": {"library": info["library"], "built": info["built"],
                "loaded": info["loaded"], "backend": info["backend"],
                "simd": info["simd"]},
        "mlp": dict(info["mlp"]), "bpe": dict(info["bpe"]),
        "mem": dict(info["mem"]),
    }
    for slot, block in kernels.items():
        block.setdefault("verified", False)
        block.setdefault("verification", "unverified")
        if slot in info.get("quarantine", {}):
            block["quarantined"] = info["quarantine"][slot]
            block["backend"] = "pure-python"
    try:
        from .biometric import biometric_status

        biometric = biometric_status()
    except Exception as exc:  # noqa: BLE001 - honest absence
        biometric = {"available": False, "reason": str(exc),
                     "verified": False, "verification": "unverified"}
    report: dict[str, Any] = {
        "department": DEPARTMENT, "kernels": kernels,
        "biometric": biometric, "compiler": info["compiler"],
        "provision": info["provision"], "lib_dir": info["lib_dir"],
        "quarantine": info["quarantine"],
        "workers": resolve_workers(workers),
    }
    if verify:
        verification = verify_kernels(workers=workers)
        report["verification"] = verification
        for slot, result in verification["kernels"].items():
            kernels[slot]["verified"] = result["verified"]
            kernels[slot]["verification"] = result["status"]
            kernels[slot]["ok"] = result["ok"]
    return report


# ---------------------------------------------------------------------------
# Health / QA / standalone proof
# ---------------------------------------------------------------------------

def health(*, verify: bool = False) -> dict[str, Any]:
    """Department health: specialists, pipeline, kernels, metrics,
    learning, lanes.  Degraded only on verified failure/quarantine;
    a pure-Python fallback is a supported state, stated honestly."""
    status = kernel_status(verify=verify)
    degraded = bool(status["quarantine"]) or (
        verify and status.get("verification", {}).get("ok") is False)
    return {
        "department": DEPARTMENT,
        "status": "degraded" if degraded else "ok",
        "specialists": SPECIALISTS,
        "pipeline": [dict(stage) for stage in PIPELINE],
        "kernels": status["kernels"],
        "biometric": status["biometric"],
        "compiler": status["compiler"],
        "provision": status["provision"],
        "lib_dir": status["lib_dir"],
        "quarantine": status["quarantine"],
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_NATIVE_WORKERS"},
    }


native_health = health


def qa_self_check() -> dict[str, Any]:
    """QA gate: specialists, fallback known answers, batch lanes,
    honest unverified/verified discrimination, validation guards,
    learning wiring, owner-unlimited lanes."""
    nat = _native()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    check("specialists-declared", len(SPECIALISTS) >= 8
          and all(s["module"] and s["responsibility"]
                  for s in SPECIALISTS.values()))
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    check("fallback-known-answers",
          nat.python_topk([[1.0, 0.0], [0.0, 1.0]], [1.0, 0.0], 1)
          == [(1.0, 0)]
          and nat.dot([1.0, 2.0], [3.0, 4.0]) == 11.0
          and nat.normalize([0.0, 0.0]) == [0.0, 0.0])
    batch = topk_batch([[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]],
                       [[1.0, 0.0], [0.0, 1.0]], 2, workers=2)
    check("batch-lanes-ordered",
          [hits[0][1] for hits in batch] == [0, 1], str(batch))
    bench = nat.benchmark(n=60, dim=8)
    check("benchmark-honest-label",
          bench["verified"] is bool(nat.available())
          and (bench["status"] != "unverified"
               or bench["ok"] is None),
          f"backend={bench['backend']} status={bench['status']}")
    try:
        nat.bpe_train(["hi"], [], target_merges=1, min_frequency=1)
        check("bpe-freq-guard", False, "mismatch not refused")
    except ValueError:
        check("bpe-freq-guard", True)
    check("malformed-bpe-stream-fallback",
          nat.bpe_encode_word("hi", array.array("i", [99])) is None
          or not nat.bpe_available())
    verification = verify_kernels(quarantine_on_failure=False)
    check("verification-honest",
          verification["status"] in (
              "verified", "partially_verified", "unverified",
              "verified_failure")
          and (verification["verified"]
               == (verification["status"] == "verified")),
          verification["status"])
    outcome = record_outcome("native", "qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    with suppress_learning():
        failed = record_outcome(
            "native", "qa_self_check", False,
            detail="errored: qa failure-path probe", status="errored")
    check("failure-learning-wired", isinstance(failed, dict))
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks,
            "verification_status": verification["status"]}


def self_proof(*, full: bool = True) -> dict[str, Any]:
    # Serialized: the proof swaps NM_HOME/NM_NATIVE_LIB_DIR and the
    # kernel cache process-wide; concurrent proofs must not restore
    # each other's state.
    with _proof_lock:
        return _self_proof_locked(full=full)


def _self_proof_locked(*, full: bool = True) -> dict[str, Any]:
    """Standalone proof in isolated temp homes, no live system.

    QA + batch lanes + honest labels in an isolated NM_HOME, and —
    with ``full`` and a compiler present — a real parallel build of
    all four kernels into an isolated ``NM_NATIVE_LIB_DIR`` followed
    by full parity verification.  Without a compiler the build leg
    is honestly ``unverified`` (denied access path), never faked.
    Raises on any failed check.
    """
    nat = _native()
    started = time.perf_counter()
    prior_home = os.environ.get("NM_HOME")
    prior_lib_dir = os.environ.get("NM_NATIVE_LIB_DIR")
    saved_libs = dict(nat._LIBS)
    try:
        with tempfile.TemporaryDirectory(
                prefix="nm-native-proof-") as tmp:
            home = Path(tmp)
            os.environ["NM_HOME"] = str(home / "nm")
            qa = qa_self_check()
            assert qa["ok"], f"qa failed: {qa}"
            build_leg: dict[str, Any] = {"skipped": "light proof"}
            if full:
                lib_dir = home / "libs"
                os.environ["NM_NATIVE_LIB_DIR"] = str(lib_dir)
                for slot in nat._LIBS:
                    nat.reset_kernel(slot)
                if nat.detect_compiler() is None:
                    build_leg = {
                        "status": "unverified",
                        "detail": "no C++ compiler; build leg denied, "
                                  "fallback verified by QA"}
                else:
                    ok, msg = nat.build(force=True)
                    assert ok, f"isolated build failed: {msg}"
                    verification = verify_kernels()
                    assert verification["status"] == "verified", (
                        f"parity verification failed: {verification}")
                    bench = nat.benchmark(n=200, dim=32)
                    assert bench["match"] and bench["verified"], bench
                    build_leg = {
                        "status": "verified", "build": msg,
                        "verification": verification["status"],
                        "kernels": {
                            slot: r["detail"] for slot, r in
                            verification["kernels"].items()},
                        "benchmark_speedup": bench["speedup"],
                        "simd": bench["simd"],
                    }
            proof = {
                "department": DEPARTMENT, "ok": True, "full": full,
                "qa": qa, "build_leg": build_leg,
                "health_status": health()["status"],
                "elapsed_s": round(time.perf_counter() - started, 3),
            }
    except Exception as exc:
        record_outcome("native", "standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}",
                       status="errored")
        raise
    finally:
        for name, prior in (("NM_HOME", prior_home),
                            ("NM_NATIVE_LIB_DIR", prior_lib_dir)):
            if prior is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = prior
        with nat._LOAD_LOCK:
            nat._LIBS.update(saved_libs)
            nat._CONFIGURED.clear()
            nat._QUARANTINE.clear()
    record_outcome("native", "standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return proof


def register_tool(registry: Any) -> Any:
    """Register the ``native_department`` tool if a registry is
    handed to us (coordinator wires the shared registry; the
    existing ``native`` tool is untouched)."""
    nat = _native()

    def native_department(action: str = "health",
                          **kwargs: Any) -> dict[str, Any]:
        if not isinstance(action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        act = action.strip().lower().replace("-", "_")
        if act in ("verify", "benchmark", "proof", "qa",
                   "health", "metrics", "learning") \
                and not kwargs:
            pass  # legacy shapes below, unchanged
        elif act not in ("build", "ensure", "quarantine",
                         "reset"):
            from .query import NATIVE_QUERY_ACTIONS, native_query
            if act in NATIVE_QUERY_ACTIONS:
                kwargs.setdefault("tenant_id", "local-tool")
                kwargs.setdefault("owner_id", "owner")
                return native_query(act, **kwargs)
            if kwargs:
                return {"ok": False,
                        "error": f"unknown action {action!r}",
                        "actions": list(TOOL_SPEC["actions"])
                        + list(NATIVE_QUERY_ACTIONS)}
        for flag in ("verify", "force"):
            if flag in kwargs and not isinstance(kwargs[flag], bool):
                return {"ok": False, "error_kind": "bad_input",
                        "error": f"{flag} must be a boolean"}
        if action == "health":
            return {"ok": True, "health": health(
                verify=bool(kwargs.get("verify")))}
        if action == "metrics":
            return {"ok": True, "metrics": metrics()}
        if action == "learning":
            return {"ok": True, "learning": learning_stats()}
        if action == "verify":
            result = verify_kernels()
            return {"ok": result["ok"] is not False,
                    "verification": result}
        if action == "benchmark":
            bench = nat.benchmark()
            return {"ok": bench["ok"] is not False, "benchmark": bench}
        if action == "qa":
            qa = qa_self_check()
            return {"ok": qa["ok"], "qa": qa}
        if action == "proof":
            return {"ok": True, "proof": self_proof(full=False)}
        if action == "build":
            ok, msg = nat.build(force=bool(kwargs.get("force", True)))
            return {"ok": ok, "message": msg}
        if action == "ensure":
            result = nat.ensure_built(
                force=bool(kwargs.get("force", False)))
            return {"ok": result["status"] == "built", **result}
        if action == "quarantine":
            return {"ok": True, **nat.quarantine_kernel(
                str(kwargs.get("slot", "")),
                str(kwargs.get("reason", "")))}
        if action == "reset":
            return {"ok": True, **nat.reset_kernel(
                str(kwargs.get("slot", "")))}
        from .query import NATIVE_QUERY_ACTIONS
        return {"ok": False, "error": f"unknown action {action!r}",
                "actions": list(TOOL_SPEC["actions"])
                + list(NATIVE_QUERY_ACTIONS)}

    register = getattr(registry, "register", None)
    if register is None:
        raise TypeError("registry has no register()")
    try:
        decorator = register(TOOL_SPEC["name"],
                             description=TOOL_SPEC["description"],
                             capability="db.read")
    except TypeError:
        decorator = register(TOOL_SPEC["name"])
    return decorator(native_department)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.native
    [demo|doctor|health|json|verify]`` (demo/json run full proof)."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.native",
        description="Native department standalone proof / doctor.")
    parser.add_argument(
        "action", nargs="?", default="demo",
        choices=["demo", "doctor", "health", "json", "verify"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "verify":
            result = verify_kernels()
            print(json.dumps(result, indent=2, default=str))
            return 0 if result["ok"] is not False else 1
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof(full=True)
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            leg = proof["build_leg"]
            print(f"native department standalone proof: ok "
                  f"(build leg {leg.get('status')}, qa ok, "
                  f"health {proof['health_status']}, "
                  f"{proof['elapsed_s']}s)")
        return 0
    except Exception as exc:  # noqa: BLE001 - named failure, exit 1
        print(f"native department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
