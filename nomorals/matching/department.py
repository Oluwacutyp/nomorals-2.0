"""The matching department as a complete corporation.

The matching specialists already cover the domain verbs — ``batches``
(curated daily picks, MMR diversity, Thompson explore/exploit,
like/pass feedback), ``stable`` (Gale-Shapley, Hospital-Resident
capacities, Irving roommates, top trading cycles, serial
dictatorship, Hungarian assignment), ``questionnaire``
(importance-weighted preferences, deal-breakers, rankings,
capacities), ``chat`` (the ``/match`` control), ``tools`` (the
registered ``matching`` brain tool) and ``failures`` (the honest
failure ledger). This organ is the corporation around them — every
department a Hollywood/Google/Apple-grade operation has around its
specialists, composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and its
  responsibility, declared in one place (:data:`SPECIALISTS`):
  curation, mechanisms, verification, preferences, deal-breakers,
  feedback learning, chat/tool surface, failure ledger, candidate
  index, run ledger, pipeline lanes, corporation.
- **Pipeline lanes** — batch work (score/explain many candidates, run
  many mechanisms across many groups/surfaces, curate many daily
  batches, record many feedback events, verify many results) runs on
  bounded parallel lanes sized by the profile-aware runtime tune
  (``core.runtune`` sizing envelope) with an owner override that is
  unlimited; capability never shrinks with the profile, only lane
  width adapts (capability invariants). Per-key ordering: jobs that
  share a store key run FIFO inside their key lane while different
  keys run concurrently, so one group's batch never waits behind
  another group's work and no group starves; the owner-interactive
  lane (``owner=True``) gets a lane per job/group immediately.
  Backpressure is the lane width; each call owns its lanes.
- **State / index / ledger / cache** — :class:`CandidateIndex` is the
  durable candidate store (schema-versioned JSON, atomic write,
  migration from the legacy plain shape, corrupt-store quarantine +
  rebuild, inverted token index over title/tags/summary) and
  :class:`MatchRunLedger` is the durable audit ledger of mechanism
  runs (mechanism, sizes, matched/unmatched, verified stability,
  blocking pairs, latency — counts and verdicts, never preference
  contents). The specialists' own SQLite stores remain the truth for
  candidates, batches, feedback, answers, rankings and capacities.
- **Metrics / observability** — per-action counters, latencies and
  failure counts, plus a health/status surface (surfaces, mechanisms,
  verbs, stores, failure ledger, index, run ledger, lanes, learning).
- **Recovery / supervision** — corrupt index/ledger quarantine,
  per-item batch error isolation (one bad job never sinks the
  batch), retry with backoff for transient IO on the department
  stores, fail-open learning/metrics (they never break matching),
  honest verdicts from the mechanisms themselves (no stable pairing
  is reported as such, never fabricated).
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true label
  (errored = failure, an empty batch = failure slice, blocking pairs
  in a supposedly stable result = failure, a denied/invalid request
  = access-path slice, never dressed as success), lazily and
  optionally: if the shared organ is absent the local ledger still
  counts. ``learning_stats`` consumes ``department_learning_stats``
  and ``evolution_targets`` so the department reads what it learns.
  The ``/match`` chat control (and therefore the ``matching`` tool,
  which delegates to it) records through this same contract.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.matching`` (demo / doctor / health / json)
  prove the department operable alone, including parallel-vs-serial
  mechanism and multi-group curation timing on the same inputs.

Owner sovereignty: ``NM_MATCHING_WORKERS`` (or an explicit
``workers=``) overrides lane width without limit; ``0`` means
unlimited lanes sized to the work; ``owner=True`` batches get a lane
per item/group immediately. Nothing here gates, filters or refuses
the owner's matching; deal-breakers are the owner's own stated
boundaries, applied because the owner set them.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import functools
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
    "SURFACES",
    "MECHANISMS",
    "INDEX_SCHEMA",
    "LEDGER_SCHEMA",
    "TOOL_SPEC",
    "CandidateIndex",
    "MatchRunLedger",
    "add_candidates_many",
    "curate_many",
    "department_tool_spec",
    "explain_many",
    "feedback_many",
    "keyed_parallel_map",
    "learned",
    "learning_stats",
    "main",
    "match_many",
    "matching_health",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "run_department_action",
    "run_mechanism",
    "score_many",
    "self_proof",
    "suppress_learning",
    "verify_many",
    "with_retry",
]

DEPARTMENT = "matching"
_log = logging.getLogger(__name__)

#: Canonical surfaces (chat aliases mentoring/mentor/mentee -> learning).
SURFACES = ("gig", "community", "learning")

#: Every mechanism the pipeline can run + verify.
MECHANISMS = ("stable", "capacities", "roommates", "ttc", "draft",
              "assign")

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "curation": {"module": "nomorals.matching.batches",
                 "responsibility": "curated daily batches, MMR "
                                   "diversity, Thompson explore/"
                                   "exploit, no-repeat ritual, "
                                   "explain_pick"},
    "candidate-store": {"module": "nomorals.matching.batches",
                        "responsibility": "DailyBatchStore SQLite/"
                                          "sidecar store: candidates, "
                                          "batches, shown, feedback"},
    "mechanisms": {"module": "nomorals.matching.stable",
                   "responsibility": "Gale-Shapley, Hospital-"
                                     "Resident capacities, Irving "
                                     "roommates, top trading cycles, "
                                     "serial dictatorship, Hungarian "
                                     "assignment"},
    "verification": {"module": "nomorals.matching.stable",
                     "responsibility": "verify_stable / "
                                       "verify_roommate_stable "
                                       "blocking-pair proof"},
    "preferences": {"module": "nomorals.matching.questionnaire",
                    "responsibility": "importance-weighted "
                                      "questionnaire, acceptable "
                                      "answers, satisfaction, "
                                      "match_percent"},
    "deal-breakers": {"module": "nomorals.matching.questionnaire",
                      "responsibility": "front-loaded boundaries "
                                        "filtered before matching"},
    "rankings": {"module": "nomorals.matching.questionnaire",
                 "responsibility": "proposer/reviewer rankings + "
                                   "reviewer capacities store"},
    "feedback-learning": {"module": "nomorals.matching.batches",
                          "responsibility": "like/pass feedback "
                                            "training future batches"},
    "chat-surface": {"module": "nomorals.matching.chat",
                     "responsibility": "the /match control, every "
                                       "verb, never raises"},
    "tool-surface": {"module": "nomorals.matching.tools",
                     "responsibility": "the registered `matching` "
                                       "brain tool delegating to "
                                       "/match"},
    "failure-ledger": {"module": "nomorals.matching.failures",
                       "responsibility": "honest failure ledger for "
                                         "never-raises specialists"},
    "index": {"module": "nomorals.matching.department",
              "responsibility": "durable candidate index/store, "
                                "token search, duplicates, "
                                "migration, corrupt quarantine"},
    "run-ledger": {"module": "nomorals.matching.department",
                   "responsibility": "durable audit ledger of "
                                     "mechanism runs + verdicts"},
    "pipeline": {"module": "nomorals.matching.department",
                 "responsibility": "parallel batch lanes, per-key "
                                   "ordering, owner lane, "
                                   "backpressure by lane width, "
                                   "error isolation"},
    "corporation": {"module": "nomorals.matching.department",
                    "responsibility": "metrics, health/status, "
                                      "audit counters, recovery "
                                      "supervision, learning/"
                                      "evolution, QA, standalone "
                                      "proof, docs"},
}

INDEX_SCHEMA = 1
LEDGER_SCHEMA = 1

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "matching_learning_suppressed", default=0)


@contextlib.contextmanager
def suppress_learning():
    """Inner calls don't double-record; the outer surface records once."""
    token = _suppressed.set(_suppressed.get() + 1)
    try:
        yield
    finally:
        _suppressed.reset(token)


def _count(action: str, success: bool, latency_ms: float | None,
           status: str | None = None) -> None:
    with _lock:
        row = _metrics.setdefault(action, {
            "calls": 0, "success": 0, "failure": 0, "denied": 0,
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        if status in ("denied", "permission"):
            row["denied"] += 1
        else:
            row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one matching outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (a
    denied/invalid request passes ``status="denied"`` and is never
    counted as incompetence or success). Lazy optional import of the
    shared contract; fail-open — learning never breaks matching.
    Detail carries counts/verdicts, never preference contents.
    """
    _count(action, success, latency_ms, status)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared("matching", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("matching learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def learned(action: str, *,
            verdict: Callable[[Any], tuple[bool, str]] | None = None):
    """Decorator: one true-labelled outcome per outermost call.

    Nested department calls are suppressed (the outer surface owns
    the record). ``verdict`` maps a returned result to
    ``(success, detail)`` for honest-partial surfaces (a batch with
    failed items, an unstable verdict are failures, not successes).
    Exceptions record failure and re-raise unchanged; a
    PermissionError records the denied access-path slice.
    """

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if _suppressed.get():
                return fn(*args, **kwargs)
            started = time.perf_counter()
            try:
                with suppress_learning():
                    result = fn(*args, **kwargs)
            except PermissionError as exc:
                record_outcome(
                    action, False, status="denied",
                    detail=f"denied: {type(exc).__name__}",
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise
            except Exception as exc:
                record_outcome(
                    action, False,
                    detail=f"errored: {type(exc).__name__}: {exc}"[:300],
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise
            success, detail = (verdict(result) if verdict
                               else (True, ""))
            record_outcome(
                action, success, detail=detail,
                latency_ms=(time.perf_counter() - started) * 1000)
            return result

        return wrapper

    return decorate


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
            "denied": sum(r["denied"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: Any = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats("matching")
        targets = [t for t in evolution_targets()
                   if isinstance(t, dict)
                   and t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, per-key ordering
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel matching work.

    Precedence: explicit ``workers`` > ``NM_MATCHING_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized to
    the work itself. Capability is invariant: every profile runs the
    same mechanisms/curation; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_MATCHING_WORKERS") or "").strip()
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
                 owner: bool = False) -> list[Any]:
    """Run ``fn`` over ``items`` on parallel lanes, order preserved.

    Per-key ordering: result *i* answers item *i* however the lanes
    finish. Each call owns its pool — backpressure is the lane
    width, and no batch ever queues behind another batch; an
    ``owner=True`` (owner-interactive lane) batch gets a lane per
    item immediately. With ``capture_errors`` a failing item yields
    ``{"ok": False, "error": ...}`` in its slot instead of sinking
    the batch (recovery); without it the first failure in input
    order raises, deterministically.
    """
    seq = list(items)
    if not seq:
        return []
    width = len(seq) if owner else resolve_workers(workers,
                                                    items=len(seq))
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
                            thread_name_prefix="matching-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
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


def keyed_parallel_map(fn: Callable[[Any], Any], items: Iterable[Any],
                       key: Callable[[Any], Any], *,
                       workers: int | None = None,
                       capture_errors: bool = False,
                       owner: bool = False) -> list[Any]:
    """Parallel lanes with per-key FIFO ordering.

    Items sharing a key (one store, one group, one surface+owner)
    run in submission order inside their key lane; different keys
    run concurrently on separate lanes, so no group waits behind
    another group's work and none starves — every key lane starts
    as soon as a worker is free, oldest key first (aging by
    submission order). ``owner=True`` gives every key lane its own
    worker immediately. Results keep input order.
    """
    seq = list(items)
    if not seq:
        return []
    groups: dict[Any, list[int]] = {}
    for i, item in enumerate(seq):
        groups.setdefault(key(item), []).append(i)
    group_list = list(groups.values())

    def run_group(indices: list[int]) -> list[tuple[int, Any]]:
        out = []
        for i in indices:  # FIFO inside the key lane
            try:
                out.append((i, fn(seq[i])))
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append((i, {"ok": False,
                                "error": f"{type(exc).__name__}: {exc}"}))
        return out

    width = len(group_list) if owner else resolve_workers(
        workers, items=len(group_list))
    if width == 1 or len(group_list) == 1:
        grouped = [run_group(g) for g in group_list]
    else:
        with ThreadPoolExecutor(
                max_workers=width,
                thread_name_prefix="matching-key-lane", work_kind="unknown") as pool:
            grouped = list(pool.map(run_group, group_list))
    out: list[Any] = [None] * len(seq)
    for pairs in grouped:
        for i, value in pairs:
            out[i] = value
    return out


def with_retry(fn: Callable[[], Any], *, attempts: int = 3,
               backoff_s: float = 0.05,
               retry_on: tuple[type[BaseException], ...] = (OSError,),
               ) -> Any:
    """Retry transient IO with exponential backoff (recovery).

    ``attempts`` is owner-tunable and unlimited in spirit (0/negative
    means keep trying until success — the owner's call, stated, not
    a silent infinite loop: the default is a finite 3).
    """
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn()
        except retry_on:
            if attempts > 0 and attempt >= attempts:
                raise
            time.sleep(backoff_s * (2 ** (attempt - 1)))


# ---------------------------------------------------------------------------
# Durable stores: candidate index + run ledger (schema, migration, cache)
# ---------------------------------------------------------------------------

def _tokens(text: str) -> set[str]:
    out, current = set(), []
    for ch in str(text).lower():
        if ch.isalnum():
            current.append(ch)
        elif current:
            out.add("".join(current))
            current = []
    if current:
        out.add("".join(current))
    return out


def _atomic_save(path: Path, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, indent=1, sort_keys=True, default=str)

    def _write() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(
            f"{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    with_retry(_write)


def _load_store(path: Path | None, schema: int, key: str,
                recovery: list[str], action: str) -> Any:
    """Load a schema-versioned JSON store; migrate v0, quarantine bad.

    Returns the ``key`` payload (dict or list), or ``None`` when there
    is nothing readable. Never raises: a corrupt store is quarantined
    beside itself and the caller rebuilds empty (recovery), never a
    crash and never a silent overwrite of the evidence.
    """
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and key in data:
            found = int(data.get("schema", 0))
            if found > schema:
                raise ValueError(
                    f"store schema {found} newer than {schema}")
            return data.get(key)
        if isinstance(data, (dict, list)):
            recovery.append(f"migrated v0 {key} store")
            return data
        raise ValueError("store is not an object")
    except Exception as exc:  # noqa: BLE001 — quarantine + rebuild
        quarantine = path.with_name(
            f"{path.name}.corrupt-{int(time.time())}")
        try:
            os.replace(path, quarantine)
            note = f"quarantined corrupt store to {quarantine.name}"
        except OSError:
            note = "corrupt store could not be quarantined"
        recovery.append(f"{note} ({type(exc).__name__}: {exc})"[:300])
        record_outcome(action, False,
                       detail=f"corrupt store recovered: {exc}"[:300])
        return None


def _candidate_entry(surface: str, cand: Any) -> dict[str, Any] | None:
    """Normalise a Candidate/dict into an index entry (or None)."""
    if isinstance(cand, dict):
        cid = str(cand.get("candidate_id") or cand.get("id") or "")
        title = str(cand.get("title") or "")
        summary = str(cand.get("summary") or "")
        tags = cand.get("tags") or ()
        quality = cand.get("quality", 0.5)
        attrs = cand.get("attributes") or {}
    else:
        cid = str(getattr(cand, "candidate_id", "") or "")
        title = str(getattr(cand, "title", "") or "")
        summary = str(getattr(cand, "summary", "") or "")
        tags = getattr(cand, "tags", ()) or ()
        quality = getattr(cand, "quality", 0.5)
        attrs = getattr(cand, "attributes", {}) or {}
    if not cid:
        return None
    try:
        quality = max(0.0, min(1.0, float(quality)))
    except (TypeError, ValueError):
        quality = 0.5
    return {
        "surface": surface or "gig",
        "candidate_id": cid,
        "title": title,
        "summary": summary,
        "tags": sorted({str(t).strip().lower() for t in tags if t}),
        "quality": quality,
        "attributes": dict(attrs) if isinstance(attrs, dict) else {},
        "indexed_at": time.time(),
    }


class CandidateIndex:
    """Durable candidate index: the department's searchable store.

    Entries are keyed by ``surface + candidate_id``; refresh
    normalises candidates on parallel lanes and rebuilds an inverted
    token index over title/tags/summary, so search is index-narrowed
    then verified as exact substring match. Persistence is
    schema-versioned JSON written atomically (tmp + replace, retry
    with backoff); the legacy v0 plain ``{key: entry}`` shape
    migrates on load; a corrupt store is quarantined and rebuilt.
    The specialists' SQLite stores stay the truth — this index is
    the department's cross-surface search/audit layer over them.
    """

    def __init__(self, store_path: str | Path | None = None) -> None:
        self.store_path = Path(store_path) if store_path else None
        self.entries: dict[str, dict[str, Any]] = {}
        self.recovery: list[str] = []
        self._lock = threading.Lock()
        self._tokens_index: dict[str, set[str]] = {}
        if self.store_path is not None:
            self.load()

    @staticmethod
    def _key(surface: str, candidate_id: str) -> str:
        return f"{surface or 'gig'}\x1f{candidate_id}"

    def load(self) -> dict[str, Any]:
        """Load (and migrate/quarantine) the store. Never raises."""
        raw = _load_store(self.store_path, INDEX_SCHEMA, "entries",
                          self.recovery, "index_load")
        if isinstance(raw, dict):
            self.entries = {str(k): dict(v) for k, v in raw.items()
                            if isinstance(v, dict)}
        self._rebuild_tokens()
        return {"loaded": len(self.entries),
                "recovery": list(self.recovery)}

    def save(self) -> dict[str, Any]:
        """Atomically persist the index (retry with backoff)."""
        if self.store_path is None:
            return {"saved": False, "reason": "in-memory index"}
        with self._lock:
            entries = dict(self.entries)
        _atomic_save(self.store_path,
                     {"schema": INDEX_SCHEMA, "department": DEPARTMENT,
                      "saved_at": time.time(), "entries": entries})
        return {"saved": True, "entries": len(entries),
                "path": str(self.store_path)}

    def _rebuild_tokens(self) -> None:
        tokens: dict[str, set[str]] = {}
        for key, entry in self.entries.items():
            text = " ".join([str(entry.get("title") or ""),
                             str(entry.get("summary") or ""),
                             " ".join(entry.get("tags") or []),
                             str(entry.get("candidate_id") or "")])
            for token in _tokens(text):
                tokens.setdefault(token, set()).add(key)
        self._tokens_index = tokens

    def refresh(self, surface: str, candidates: Iterable[Any], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
        """Index ``candidates`` for one surface, in parallel lanes.

        Re-refreshing a surface replaces its entries (stale ids drop
        out); other surfaces are untouched. Unchanged entries are a
        cache hit (same title/tags/quality/attributes), counted so a
        re-scan's cost is visible.
        """
        seq = list(candidates)
        started = time.perf_counter()
        with suppress_learning():
            normalised = parallel_map(
                lambda c: _candidate_entry(surface, c), seq,
                workers=workers, owner=owner, capture_errors=True)
        fresh: dict[str, dict[str, Any]] = {}
        failed = 0
        for entry in normalised:
            if not isinstance(entry, dict) or entry.get("ok") is False \
                    or not entry.get("candidate_id"):
                failed += 1
                continue
            fresh[self._key(surface, entry["candidate_id"])] = entry
        hits = 0
        with self._lock:
            for key in [k for k, v in self.entries.items()
                        if v.get("surface") == (surface or "gig")]:
                old = self.entries.pop(key)
                new = fresh.get(key)
                if new is not None and all(
                        old.get(f) == new.get(f) for f in
                        ("title", "summary", "tags", "quality",
                         "attributes")):
                    hits += 1
            self.entries.update(fresh)
        self._rebuild_tokens()
        elapsed = time.perf_counter() - started
        record_outcome(
            "index_refresh", failed == 0,
            detail=(f"surface={surface or 'gig'} {len(seq)} "
                    f"candidates, {hits} cache hits, {failed} failed"),
            latency_ms=elapsed * 1000)
        return {"surface": surface or "gig", "indexed": len(fresh),
                "cache_hits": hits, "failed": failed,
                "entries": len(self.entries),
                "workers": len(seq) if owner and seq else
                resolve_workers(workers, items=len(seq) or None),
                "elapsed_s": round(elapsed, 4)}

    def refresh_many(self, by_surface: dict[str, Iterable[Any]], *,
                     workers: int | None = None,
                     owner: bool = False) -> dict[str, Any]:
        """Refresh several surfaces concurrently (one lane each)."""
        items = sorted(by_surface.items())
        with suppress_learning():
            results = parallel_map(
                lambda kv: self.refresh(kv[0], kv[1], workers=workers),
                items, workers=workers, owner=owner,
                capture_errors=True)
        failed = sum(1 for r in results
                     if not isinstance(r, dict) or r.get("ok") is False
                     or r.get("failed"))
        record_outcome("index_refresh_many", failed == 0,
                       detail=f"{len(items)} surfaces, {failed} failed")
        return {"surfaces": [s for s, _ in items], "results": results,
                "failed": failed, "entries": len(self.entries)}

    def search(self, query: str = "", *, surface: str = "",
               tag: str = "", min_quality: float | None = None,
               limit: int | None = None) -> dict[str, Any]:
        """Search by words / surface / tag / quality floor.

        Word candidates come from the inverted token index; every
        candidate is then verified against the full entry text, so
        semantics stay exact substring match.
        """
        started = time.perf_counter()
        words = (query or "").strip().lower().split()
        want_surface = (surface or "").strip().lower()
        want_tag = (tag or "").strip().lower()
        candidates: set[str] | None = None
        for word in words:
            for sub in _tokens(word) or {word}:
                hits: set[str] = set()
                for token, keys in self._tokens_index.items():
                    if sub in token:
                        hits |= keys
                candidates = hits if candidates is None \
                    else candidates & hits
        pool = (self.entries if candidates is None else
                {k: self.entries[k] for k in candidates
                 if k in self.entries})
        out = []
        for key in sorted(pool):
            entry = pool[key]
            if want_surface and entry.get("surface") != want_surface:
                continue
            if want_tag and want_tag not in (entry.get("tags") or []):
                continue
            if min_quality is not None and float(
                    entry.get("quality") or 0) < min_quality:
                continue
            if words:
                hay = " ".join(
                    [str(entry.get("candidate_id") or ""),
                     str(entry.get("title") or ""),
                     str(entry.get("summary") or ""),
                     " ".join(entry.get("tags") or [])]).lower()
                if not all(w in hay for w in words):
                    continue
            out.append(entry)
        out.sort(key=lambda e: (-float(e.get("quality") or 0),
                                e.get("candidate_id") or ""))
        if limit is not None:
            out = out[:max(0, int(limit))]
        return {"count": len(out), "entries": out,
                "elapsed_s": round(time.perf_counter() - started, 4)}

    def duplicates(self) -> dict[str, Any]:
        """Same id across surfaces + same title/tags groups."""
        by_id: dict[str, list[str]] = {}
        by_shape: dict[str, list[str]] = {}
        for entry in self.entries.values():
            by_id.setdefault(entry["candidate_id"], []).append(
                entry["surface"])
            shape = (str(entry.get("title") or "").strip().lower()
                     + "|" + ",".join(entry.get("tags") or []))
            if shape.strip("|"):
                by_shape.setdefault(shape, []).append(
                    f"{entry['surface']}:{entry['candidate_id']}")
        cross = [{"candidate_id": cid, "surfaces": sorted(s)}
                 for cid, s in sorted(by_id.items()) if len(s) > 1]
        shapes = [{"shape": s, "entries": sorted(v)}
                  for s, v in sorted(by_shape.items()) if len(v) > 1]
        return {"cross_surface": cross, "same_shape": shapes,
                "count": len(cross) + len(shapes)}

    def stats(self) -> dict[str, Any]:
        """Index status for health/observability."""
        by_surface: dict[str, int] = {}
        for entry in self.entries.values():
            by_surface[str(entry.get("surface") or "gig")] = \
                by_surface.get(str(entry.get("surface") or "gig"), 0) + 1
        return {"schema": INDEX_SCHEMA,
                "store": str(self.store_path) if self.store_path
                else None,
                "entries": len(self.entries),
                "by_surface": by_surface,
                "tokens": len(self._tokens_index),
                "recovery": list(self.recovery)}


class MatchRunLedger:
    """Durable audit ledger of mechanism runs.

    One entry per run: mechanism, surface, side sizes, matched /
    unmatched counts, verified stability, blocking-pair count,
    latency, ok verdict. Counts and verdicts only — preference
    contents never enter the ledger. Schema-versioned JSON, atomic
    write, v0 list migration, corrupt quarantine + rebuild.
    ``max_entries`` is owner-tunable; ``None`` (default) is
    unlimited, a positive cap keeps the newest entries.
    """

    def __init__(self, store_path: str | Path | None = None, *,
                 max_entries: int | None = None) -> None:
        self.store_path = Path(store_path) if store_path else None
        self.max_entries = max_entries
        self.runs: list[dict[str, Any]] = []
        self.recovery: list[str] = []
        self._lock = threading.Lock()
        if self.store_path is not None:
            self.load()

    def load(self) -> dict[str, Any]:
        """Load (and migrate/quarantine) the store. Never raises."""
        raw = _load_store(self.store_path, LEDGER_SCHEMA, "runs",
                          self.recovery, "ledger_load")
        if isinstance(raw, list):
            self.runs = [dict(r) for r in raw if isinstance(r, dict)]
        return {"loaded": len(self.runs),
                "recovery": list(self.recovery)}

    def save(self) -> dict[str, Any]:
        """Atomically persist the ledger (retry with backoff)."""
        if self.store_path is None:
            return {"saved": False, "reason": "in-memory ledger"}
        with self._lock:
            runs = list(self.runs)
        _atomic_save(self.store_path,
                     {"schema": LEDGER_SCHEMA, "department": DEPARTMENT,
                      "saved_at": time.time(), "runs": runs})
        return {"saved": True, "runs": len(runs),
                "path": str(self.store_path)}

    def record(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Append one run entry (counts/verdicts only)."""
        clean = {
            "ts": float(entry.get("ts") or time.time()),
            "mechanism": str(entry.get("mechanism") or ""),
            "surface": str(entry.get("surface") or ""),
            "proposers": int(entry.get("proposers") or 0),
            "reviewers": int(entry.get("reviewers") or 0),
            "matched": int(entry.get("matched") or 0),
            "unmatched": int(entry.get("unmatched") or 0),
            "stable": entry.get("stable"),
            "blocking_pairs": int(entry.get("blocking_pairs") or 0),
            "ok": bool(entry.get("ok")),
            "elapsed_ms": round(float(entry.get("elapsed_ms") or 0), 3),
        }
        with self._lock:
            self.runs.append(clean)
            if self.max_entries and self.max_entries > 0:
                del self.runs[:-self.max_entries]
        return clean

    def history(self, *, limit: int = 20,
                mechanism: str = "") -> list[dict[str, Any]]:
        """Newest-first run entries, optionally one mechanism."""
        rows = [r for r in self.runs
                if not mechanism or r.get("mechanism") == mechanism]
        return rows[::-1][:max(0, int(limit))]

    def stats(self) -> dict[str, Any]:
        """Per-mechanism run/match/stability rates (observability)."""
        by_mech: dict[str, dict[str, Any]] = {}
        for run in self.runs:
            row = by_mech.setdefault(str(run.get("mechanism")), {
                "runs": 0, "ok": 0, "matched": 0, "unmatched": 0,
                "stable_verified": 0, "blocking_pairs": 0,
                "elapsed_ms_total": 0.0})
            row["runs"] += 1
            row["ok"] += 1 if run.get("ok") else 0
            row["matched"] += int(run.get("matched") or 0)
            row["unmatched"] += int(run.get("unmatched") or 0)
            row["stable_verified"] += 1 if run.get("stable") else 0
            row["blocking_pairs"] += int(
                run.get("blocking_pairs") or 0)
            row["elapsed_ms_total"] += float(
                run.get("elapsed_ms") or 0)
        for row in by_mech.values():
            row["elapsed_ms_mean"] = round(
                row["elapsed_ms_total"] / max(1, row["runs"]), 3)
            row["elapsed_ms_total"] = round(row["elapsed_ms_total"], 3)
        return {"schema": LEDGER_SCHEMA,
                "store": str(self.store_path) if self.store_path
                else None,
                "runs": len(self.runs), "by_mechanism": by_mech,
                "recovery": list(self.recovery)}


# ---------------------------------------------------------------------------
# Mechanism pipeline: run + verify every mechanism, honestly
# ---------------------------------------------------------------------------

def _verify_capacities(result: dict[str, Any],
                       proposer_prefs: dict[str, list[str]],
                       reviewer_prefs: dict[str, list[str]],
                       capacities: dict[str, int],
                       ) -> tuple[bool, list[tuple[str, str]]]:
    """Blocking pairs for Hospital-Resident (capacity-aware)."""
    rosters: dict[str, list[str]] = {}
    for p, r in result.items():
        if r:
            rosters.setdefault(r, []).append(p)
    rank = {r: {p: i for i, p in enumerate(prefs)}
            for r, prefs in (reviewer_prefs or {}).items()}
    blockers: list[tuple[str, str]] = []
    for p, prefs in (proposer_prefs or {}).items():
        current = result.get(p)
        for r in prefs or []:
            if r == current:
                break  # only reviewers preferred over the match block
            roster = rosters.get(r, [])
            cap = max(1, int((capacities or {}).get(r, 1)))
            if len(roster) < cap:
                blockers.append((p, r))
            elif roster:
                worst = max(roster,
                            key=lambda x: rank.get(r, {}).get(x, 10 ** 9))
                if rank.get(r, {}).get(p, 10 ** 9) < \
                        rank.get(r, {}).get(worst, 10 ** 9):
                    blockers.append((p, r))
    return (not blockers, blockers)


def run_mechanism(job: dict[str, Any]) -> dict[str, Any]:
    """Run one mechanism job and verify its result.

    Job: ``{mechanism, surface?, proposers, reviewers,
    proposer_prefs, reviewer_prefs, capacities, pool, prefs,
    agents, items, endowments, scores, seed}`` — each mechanism
    reads the fields it needs. Returns ``{ok, mechanism, result,
    matched, unmatched, stable, blocking_pairs, verified,
    summary, elapsed_ms}``. ``ok`` is the true verdict: a stable-
    mechanism result with blocking pairs is NOT ok; a roommate
    pool with no stable pairing IS ok with ``stable=False``
    (honest mathematics, never a fabricated pairing); ttc/draft/
    assign verify allocation validity (distinct items, endowment
    permutation, individual rationality where prefs are known).
    Unknown mechanism raises ValueError (batch lanes capture it).
    """
    from .stable import (optimal_assignment, roommate_match,
                         serial_dictatorship, stable_match,
                         stable_match_capacities, top_trading_cycles,
                         verify_roommate_stable, verify_stable)

    mechanism = str(job.get("mechanism") or "stable").strip().lower()
    if mechanism not in MECHANISMS:
        raise ValueError(
            f"unknown mechanism {mechanism!r} — " + " | ".join(MECHANISMS))
    started = time.perf_counter()
    proposers = [str(p) for p in job.get("proposers") or []]
    reviewers = [str(r) for r in job.get("reviewers") or []]
    pp = {str(k): [str(x) for x in v or []]
          for k, v in (job.get("proposer_prefs") or {}).items()}
    rp = {str(k): [str(x) for x in v or []]
          for k, v in (job.get("reviewer_prefs") or {}).items()}
    stable: bool | None = None
    blockers: list[Any] = []
    verified = False
    summary = ""

    if mechanism == "stable":
        result = stable_match(proposers, reviewers, pp, rp)
        stable, blockers = verify_stable(result, pp, rp)
        verified = True
        summary = result.summary()
        outcome = dict(result)
    elif mechanism == "capacities":
        caps = {str(k): int(v) for k, v in
                (job.get("capacities") or {}).items()}
        result = stable_match_capacities(proposers, reviewers, pp, rp,
                                         caps)
        stable, blockers = _verify_capacities(result, pp, rp, caps)
        verified = True
        summary = result.summary()
        outcome = dict(result)
    elif mechanism == "roommates":
        pool = [str(p) for p in job.get("pool") or proposers]
        prefs = {str(k): [str(x) for x in v or []]
                 for k, v in (job.get("prefs") or pp).items()}
        result = roommate_match(pool, prefs)
        stable = bool(result.stable)
        if stable:
            ok_v, blockers = verify_roommate_stable(dict(result), prefs)
            stable = bool(ok_v)
        verified = True
        summary = result.summary()
        outcome = dict(result)
        proposers, reviewers = pool, pool
    elif mechanism == "ttc":
        agents = [str(a) for a in job.get("agents") or proposers]
        prefs = {str(k): [str(x) for x in v or []]
                 for k, v in (job.get("prefs") or pp).items()}
        endow = {str(k): str(v) for k, v in
                 (job.get("endowments") or {}).items()}
        outcome = dict(top_trading_cycles(agents, prefs, endow))
        got = [v for v in outcome.values() if v]
        permutation = sorted(got) == sorted(
            endow[a] for a in agents if a in endow)
        rational = True
        for a in agents:
            mine, theirs = endow.get(a), outcome.get(a)
            order = prefs.get(a) or []
            if mine in order and theirs in order and \
                    order.index(theirs) > order.index(mine):
                rational = False
        verified = True
        stable = None
        summary = (f"ttc: {len(got)}/{len(agents)} allocated, "
                   f"permutation={permutation}, "
                   f"individually_rational={rational}")
        proposers, reviewers = agents, sorted(set(endow.values()))
        if not (permutation and rational):
            blockers = [("allocation", "invalid")]
    elif mechanism == "draft":
        agents = [str(a) for a in job.get("agents") or proposers]
        prefs = {str(k): [str(x) for x in v or []]
                 for k, v in (job.get("prefs") or pp).items()}
        items = [str(i) for i in job.get("items") or reviewers]
        outcome = dict(serial_dictatorship(
            agents, prefs, items, seed=job.get("seed")))
        got = [v for v in outcome.values() if v]
        valid = len(got) == len(set(got)) and \
            all(v in items for v in got)
        verified = True
        summary = f"draft: {len(got)}/{len(agents)} picked, valid={valid}"
        proposers, reviewers = agents, items
        if not valid:
            blockers = [("allocation", "invalid")]
    else:  # assign
        scores = {str(p): {str(r): float(s) for r, s in row.items()}
                  for p, row in (job.get("scores") or {}).items()}
        outcome = dict(optimal_assignment(scores))
        got = [v for v in outcome.values() if v]
        valid = len(got) == len(set(got))
        total = sum(scores.get(p, {}).get(r, 0.0)
                    for p, r in outcome.items() if r)
        verified = True
        summary = (f"assign: {len(got)} assigned, total={total:.2f}, "
                   f"valid={valid} (efficient, not guaranteed stable)")
        proposers = list(scores)
        reviewers = sorted({r for row in scores.values() for r in row})
        if not valid:
            blockers = [("allocation", "invalid")]

    matched = sum(1 for v in outcome.values() if v)
    unmatched = sum(1 for v in outcome.values() if not v)
    if mechanism in ("stable", "capacities"):
        ok = bool(stable) and not blockers
    elif mechanism == "roommates":
        ok = stable is not None and not blockers
    else:
        ok = not blockers
    return {
        "ok": ok,
        "mechanism": mechanism,
        "surface": str(job.get("surface") or ""),
        "label": str(job.get("label") or ""),
        "result": outcome,
        "proposers": len(proposers),
        "reviewers": len(reviewers),
        "matched": matched,
        "unmatched": unmatched,
        "stable": stable,
        "blocking_pairs": len(blockers),
        "blockers": [list(b) for b in blockers[:10]],
        "verified": verified,
        "summary": summary,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
    }


def _batch(action: str, results: list[Any], started: float,
           workers: int) -> dict[str, Any]:
    failed = sum(1 for r in results
                 if isinstance(r, dict) and r.get("ok") is False)
    elapsed = time.perf_counter() - started
    record_outcome(action, failed == 0,
                   detail=f"{len(results)} items, {failed} failed",
                   latency_ms=elapsed * 1000)
    return {"action": action, "count": len(results),
            "ok_count": len(results) - failed, "failed": failed,
            "results": results, "workers": workers,
            "elapsed_s": round(elapsed, 4)}


def _run_batch(action: str, fn: Callable[[Any], Any],
               items: Sequence[Any], workers: int | None,
               owner: bool) -> dict[str, Any]:
    seq = list(items)
    started = time.perf_counter()
    width = len(seq) if owner and seq else resolve_workers(
        workers, items=len(seq) or None)
    with suppress_learning():
        results = parallel_map(fn, seq, workers=workers, owner=owner,
                               capture_errors=True)
    return _batch(action, results, started, width)


def match_many(jobs: Iterable[dict[str, Any]], *,
               workers: int | None = None, owner: bool = False,
               ledger: MatchRunLedger | None = None,
               ) -> dict[str, Any]:
    """Run many mechanism jobs (many groups/surfaces) in parallel.

    Each job is independent pure computation, so lanes never contend
    and no group waits behind another; every result is verified
    inside its lane. With a ``ledger``, each run is audit-recorded
    (counts/verdicts only). One bad job never sinks the batch.
    """
    seq = list(jobs)
    out = _run_batch("match_many", run_mechanism, seq, workers, owner)
    if ledger is not None:
        for job, result in zip(seq, out["results"]):
            if isinstance(result, dict) and "mechanism" in result:
                ledger.record({
                    "mechanism": result["mechanism"],
                    "surface": result.get("surface") or
                    job.get("surface") or "",
                    "proposers": result.get("proposers", 0),
                    "reviewers": result.get("reviewers", 0),
                    "matched": result.get("matched", 0),
                    "unmatched": result.get("unmatched", 0),
                    "stable": result.get("stable"),
                    "blocking_pairs": result.get("blocking_pairs", 0),
                    "ok": result.get("ok", False),
                    "elapsed_ms": result.get("elapsed_ms", 0),
                })
        out["ledger_runs"] = len(ledger.runs)
    return out


def verify_many(jobs: Iterable[dict[str, Any]], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """Verify many claimed results for blocking pairs, in parallel.

    Job: ``{result, proposer_prefs, reviewer_prefs, capacities?}`` —
    capacity-aware when capacities are given. A result with blocking
    pairs is a failed item under its true label.
    """
    from .stable import verify_stable

    def one(job: dict[str, Any]) -> dict[str, Any]:
        result = {str(k): v for k, v in (job.get("result") or {}).items()}
        pp = job.get("proposer_prefs") or {}
        rp = job.get("reviewer_prefs") or {}
        caps = job.get("capacities")
        if caps:
            stable, blockers = _verify_capacities(
                result, pp, rp, {str(k): int(v)
                                 for k, v in caps.items()})
        else:
            stable, blockers = verify_stable(result, pp, rp)
        return {"ok": bool(stable), "stable": bool(stable),
                "blocking_pairs": len(blockers),
                "blockers": [list(b) for b in blockers[:10]]}

    return _run_batch("verify_many", one, list(jobs), workers, owner)


def score_many(candidates: Iterable[Any],
               preferences: dict[str, float] | None = None, *,
               dealbreakers: Iterable[Any] | None = None,
               workers: int | None = None,
               owner: bool = False) -> dict[str, Any]:
    """Score + explain many candidates in parallel lanes.

    Mirrors ``curate_daily``'s base score (0.6 preference overlap +
    0.4 quality) and ``explain_pick``'s rationale; deal-breakers
    (``DealBreaker`` objects or dicts) are evaluated per candidate
    and reported, never silently dropped — the caller decides.
    Results sort by score desc, id asc (deterministic).
    """
    from .batches import Candidate, explain_pick
    from .questionnaire import DealBreaker

    prefs = {str(k).strip().lower(): float(v)
             for k, v in (preferences or {}).items() if v}
    total = sum(prefs.values()) or 1.0
    breakers: list[DealBreaker] = []
    for b in dealbreakers or []:
        if isinstance(b, DealBreaker):
            breakers.append(b)
        elif isinstance(b, dict):
            breakers.append(DealBreaker(
                name=str(b.get("name") or ""),
                attribute=str(b.get("attribute") or ""),
                predicate=str(b.get("predicate") or "eq"),
                value=b.get("value")))

    def one(cand: Any) -> dict[str, Any]:
        entry = _candidate_entry("gig", cand)
        if entry is None:
            return {"ok": False, "error": "candidate has no id"}
        overlap = sum(prefs.get(t, 0.0) for t in entry["tags"]) / total
        score = 0.6 * overlap + 0.4 * entry["quality"]
        failed = [b.name for b in breakers
                  if not b.passes(entry["attributes"])]
        explanation = explain_pick(Candidate(
            candidate_id=entry["candidate_id"], title=entry["title"],
            summary=entry["summary"], tags=tuple(entry["tags"]),
            quality=entry["quality"],
            attributes=entry["attributes"]), prefs)
        return {"ok": True, "candidate_id": entry["candidate_id"],
                "title": entry["title"], "score": round(score, 6),
                "preference_overlap": round(overlap, 6),
                "quality": entry["quality"],
                "passes_dealbreakers": not failed,
                "failed_dealbreakers": failed,
                "explanation": explanation}

    out = _run_batch("score_many", one, list(candidates), workers, owner)
    out["results"] = sorted(
        out["results"],
        key=lambda r: (-(r.get("score") or 0)
                       if isinstance(r, dict) else 0,
                       str(r.get("candidate_id") or "")
                       if isinstance(r, dict) else ""))
    return out


def explain_many(candidates: Iterable[Any],
                 preferences: dict[str, float] | None = None, *,
                 workers: int | None = None,
                 owner: bool = False) -> dict[str, Any]:
    """``explain_pick`` over many candidates, in parallel."""
    from .batches import Candidate, explain_pick

    def one(cand: Any) -> dict[str, Any]:
        entry = _candidate_entry("gig", cand)
        if entry is None:
            return {"ok": False, "error": "candidate has no id"}
        return {"ok": True, "candidate_id": entry["candidate_id"],
                "explanation": explain_pick(Candidate(
                    candidate_id=entry["candidate_id"],
                    title=entry["title"], summary=entry["summary"],
                    tags=tuple(entry["tags"]),
                    quality=entry["quality"],
                    attributes=entry["attributes"]), preferences)}

    return _run_batch("explain_many", one, list(candidates), workers,
                      owner)


def _store_key(job: dict[str, Any]) -> str:
    return str(job.get("db_path") or "<default>")


def curate_many(jobs: Iterable[dict[str, Any]], *,
                workers: int | None = None,
                owner: bool = False) -> dict[str, Any]:
    """Curate daily batches for many groups/surfaces/owners.

    Job: ``{db_path?, surface, owner, preferences, n, seed, now}``.
    Per-key ordering: jobs on the same store run FIFO inside their
    key lane (one SQLite writer per store, no lock contention);
    different stores/groups run concurrently, so a busy group never
    makes another group wait. An empty batch is a failed item under
    its true label (empty pool teaches), never a silent success.
    """
    from .batches import DailyBatchStore

    def one(job: dict[str, Any]) -> dict[str, Any]:
        store = DailyBatchStore(str(job.get("db_path") or ""))
        surface = str(job.get("surface") or "gig")
        owner_name = str(job.get("owner") or "owner")
        batch = store.today(
            surface, owner_name, job.get("preferences"),
            n=int(job.get("n") or 5), now=job.get("now"),
            seed=job.get("seed"))
        return {"ok": bool(batch), "surface": surface,
                "owner": owner_name,
                "batch": [c.candidate_id for c in batch],
                "titles": [c.title for c in batch],
                **({} if batch else {"error": "empty batch"})}

    seq = list(jobs)
    started = time.perf_counter()
    with suppress_learning():
        results = keyed_parallel_map(
            one, seq, _store_key, workers=workers, owner=owner,
            capture_errors=True)
    width = len({_store_key(j) for j in seq}) if owner and seq else \
        resolve_workers(workers, items=len(seq) or None)
    return _batch("curate_many", results, started, width)


def add_candidates_many(jobs: Iterable[dict[str, Any]], *,
                        workers: int | None = None,
                        owner: bool = False) -> dict[str, Any]:
    """Register candidates into many stores/surfaces, keyed lanes.

    Job: ``{db_path?, surface, candidates: [Candidate|dict]}``.
    """
    from .batches import Candidate, DailyBatchStore

    def one(job: dict[str, Any]) -> dict[str, Any]:
        store = DailyBatchStore(str(job.get("db_path") or ""))
        surface = str(job.get("surface") or "gig")
        added = 0
        for cand in job.get("candidates") or []:
            entry = _candidate_entry(surface, cand)
            if entry is None:
                continue
            if store.add_candidate(Candidate(
                    candidate_id=entry["candidate_id"],
                    title=entry["title"], summary=entry["summary"],
                    tags=tuple(entry["tags"]),
                    quality=entry["quality"],
                    attributes=entry["attributes"]), surface=surface):
                added += 1
        total = len(job.get("candidates") or [])
        return {"ok": added == total, "surface": surface,
                "added": added, "total": total}

    seq = list(jobs)
    started = time.perf_counter()
    with suppress_learning():
        results = keyed_parallel_map(
            one, seq, _store_key, workers=workers, owner=owner,
            capture_errors=True)
    return _batch("add_candidates_many", results, started,
                  resolve_workers(workers, items=len(seq) or None))


def feedback_many(jobs: Iterable[dict[str, Any]], *,
                  workers: int | None = None,
                  owner: bool = False) -> dict[str, Any]:
    """Record many like/pass events, keyed by store, FIFO per store.

    Job: ``{db_path?, surface, owner, candidate_id, liked}`` — the
    feedback that trains future batches (Thompson exploration).
    """
    from .batches import DailyBatchStore

    def one(job: dict[str, Any]) -> dict[str, Any]:
        store = DailyBatchStore(str(job.get("db_path") or ""))
        ok = store.record_feedback(
            str(job.get("surface") or "gig"),
            str(job.get("owner") or "owner"),
            str(job.get("candidate_id") or ""),
            liked=bool(job.get("liked")))
        return {"ok": bool(ok),
                "candidate_id": str(job.get("candidate_id") or ""),
                "liked": bool(job.get("liked"))}

    seq = list(jobs)
    started = time.perf_counter()
    with suppress_learning():
        results = keyed_parallel_map(
            one, seq, _store_key, workers=workers, owner=owner,
            capture_errors=True)
    return _batch("feedback_many", results, started,
                  resolve_workers(workers, items=len(seq) or None))


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def matching_health(index: CandidateIndex | None = None,
                    ledger: MatchRunLedger | None = None,
                    ) -> dict[str, Any]:
    """Department health: specialists, surfaces, mechanisms, stores,
    failure ledger, index, run ledger, lanes, metrics, learning.
    Never raises; creates no state."""
    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "surfaces": list(SURFACES),
        "surface_aliases": {"mentoring": "learning",
                            "mentor": "learning",
                            "mentee": "learning", "gigs": "gig"},
        "mechanisms": list(MECHANISMS),
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_MATCHING_WORKERS",
                  "owner_lane": "per-batch lanes; owner=True gets a "
                                "lane per item/group immediately, "
                                "per-key FIFO inside a store key, "
                                "no slow queues between groups"},
    }
    try:
        from .chat import _VERBS

        report["chat_verbs"] = list(_VERBS)
    except Exception as exc:  # noqa: BLE001 — health never raises
        report["status"] = "degraded"
        report["chat_error"] = f"{type(exc).__name__}: {exc}"
    try:
        from .batches import _default_db_path as _batch_db
        from .failures import failure_count
        from .questionnaire import _default_db_path as _quest_db

        report["stores"] = {"batches_db": _batch_db(),
                            "questionnaire_db": _quest_db()}
        report["failure_ledger"] = {"total": failure_count()}
    except Exception as exc:  # noqa: BLE001
        report["status"] = "degraded"
        report["store_error"] = f"{type(exc).__name__}: {exc}"
    if index is not None:
        try:
            report["index"] = index.stats()
            if report["index"]["recovery"]:
                report["status"] = "degraded-recovered"
        except Exception as exc:  # noqa: BLE001
            report["status"] = "degraded"
            report["index_error"] = f"{type(exc).__name__}: {exc}"
    if ledger is not None:
        try:
            report["run_ledger"] = ledger.stats()
            if report["run_ledger"]["recovery"]:
                report["status"] = "degraded-recovered"
        except Exception as exc:  # noqa: BLE001
            report["status"] = "degraded"
            report["ledger_error"] = f"{type(exc).__name__}: {exc}"
    return report


def _rotated_prefs(ids: list[str], others: list[str],
                   shift: int) -> dict[str, list[str]]:
    return {who: others[(i + shift) % len(others):]
            + others[:(i + shift) % len(others)]
            for i, who in enumerate(ids)}


def qa_self_check() -> dict[str, Any]:
    """QA gate: every mechanism + verification, deal-breakers,
    scoring, index cache/search/quarantine, ledger migration,
    lanes (order, per-key FIFO, error isolation, owner override),
    retry/backoff, learning wiring."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    props = [f"p{i}" for i in range(6)]
    revs = [f"r{i}" for i in range(6)]
    pp = _rotated_prefs(props, revs, 1)
    rp = _rotated_prefs(revs, props, 2)
    stable = run_mechanism({"mechanism": "stable", "proposers": props,
                            "reviewers": revs, "proposer_prefs": pp,
                            "reviewer_prefs": rp})
    check("stable-verified", stable["ok"] and stable["stable"]
          and stable["blocking_pairs"] == 0, stable["summary"][:120])
    caps = run_mechanism({"mechanism": "capacities",
                          "proposers": props, "reviewers": revs[:3],
                          "proposer_prefs": _rotated_prefs(
                              props, revs[:3], 1),
                          "reviewer_prefs": _rotated_prefs(
                              revs[:3], props, 0),
                          "capacities": {r: 2 for r in revs[:3]}})
    check("capacities-verified", caps["ok"] and caps["matched"] == 6)
    pool = [f"m{i}" for i in range(6)]
    room = run_mechanism({"mechanism": "roommates", "pool": pool,
                          "prefs": _rotated_prefs(pool, pool, 1)})
    check("roommates-honest", room["ok"]
          and room["stable"] in (True, False), room["summary"][:120])
    ttc = run_mechanism({"mechanism": "ttc", "agents": props[:3],
                         "endowments": {props[i]: f"i{i}"
                                        for i in range(3)},
                         "prefs": {props[0]: ["i1", "i0", "i2"],
                                   props[1]: ["i0", "i1", "i2"],
                                   props[2]: ["i2", "i0", "i1"]}})
    check("ttc-core", ttc["ok"] and ttc["matched"] == 3)
    draft = run_mechanism({"mechanism": "draft", "agents": props[:3],
                           "items": revs[:3],
                           "prefs": {p: revs[:3] for p in props[:3]},
                           "seed": 7})
    check("draft-valid", draft["ok"] and draft["matched"] == 3)
    assign = run_mechanism({"mechanism": "assign",
                            "scores": {"a": {"x": 9, "y": 1},
                                       "b": {"x": 8, "y": 7}}})
    check("assign-optimal", assign["ok"]
          and assign["result"] == {"a": "x", "b": "y"})
    # Verification must catch a planted unstable result.
    planted = verify_many([{"result": {"p0": "r1", "p1": "r0"},
                            "proposer_prefs": {"p0": ["r0", "r1"],
                                               "p1": ["r0", "r1"]},
                            "reviewer_prefs": {"r0": ["p0", "p1"],
                                               "r1": ["p0", "p1"]}}])
    check("blocking-pair-caught", planted["failed"] == 1
          and planted["results"][0]["blocking_pairs"] >= 1)
    scored = score_many(
        [{"candidate_id": "c1", "title": "Python gig",
          "tags": ["python"], "quality": 0.9,
          "attributes": {"budget": 500}},
         {"candidate_id": "c2", "title": "Design gig",
          "tags": ["design"], "quality": 0.9,
          "attributes": {"budget": 50}}],
        {"python": 5.0},
        dealbreakers=[{"name": "budget-floor", "attribute": "budget",
                       "predicate": "ge", "value": 100}])
    check("score-and-dealbreaker",
          scored["results"][0]["candidate_id"] == "c1"
          and scored["results"][0]["passes_dealbreakers"]
          and not scored["results"][1]["passes_dealbreakers"])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        index = CandidateIndex(root / "index.json")
        cands = [{"candidate_id": f"c{i}", "title": f"Python role {i}",
                  "tags": ["python"], "quality": 0.5 + i / 100}
                 for i in range(10)]
        first = index.refresh("gig", cands)
        second = index.refresh("gig", cands)
        check("index-cache-hit", first["cache_hits"] == 0
              and second["cache_hits"] == 10)
        check("index-search", index.search("python role 3")["count"] >= 1
              and index.search(tag="python")["count"] == 10)
        index.save()
        (root / "index.json").write_text("{corrupt", encoding="utf-8")
        recovered = CandidateIndex(root / "index.json")
        check("index-corrupt-quarantine",
              bool(recovered.recovery)
              and any(p.name.startswith("index.json.corrupt-")
                      for p in root.iterdir()))
        ledger_path = root / "ledger.json"
        ledger_path.write_text(json.dumps(
            [{"mechanism": "stable", "ok": True, "matched": 2}]),
            encoding="utf-8")
        ledger = MatchRunLedger(ledger_path)
        check("ledger-v0-migration", len(ledger.runs) == 1
              and any("migrated" in r for r in ledger.recovery))
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
    seen: list[tuple[str, int]] = []
    seen_lock = threading.Lock()

    def record(item: tuple[str, int]) -> tuple[str, int]:
        with seen_lock:
            seen.append(item)
        return item

    keyed = keyed_parallel_map(
        record, [("a", i) for i in range(5)]
        + [("b", i) for i in range(5)],
        key=lambda item: item[0], workers=2)
    per_key = {k: [n for kk, n in seen if kk == k] for k in ("a", "b")}
    check("per-key-fifo", per_key == {"a": list(range(5)),
                                      "b": list(range(5))}
          and len(keyed) == 10)
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise OSError("transient")
        return "landed"

    check("retry-backoff",
          with_retry(flaky, attempts=3, backoff_s=0.001) == "landed")
    outcome = record_outcome("qa_self_check", True,
                             detail="qa gate completed")
    check("learning-wired", isinstance(outcome, dict))
    failed_outcome = record_outcome(
        "qa_self_check_probe", False,
        detail="deliberate failure probe: failure teaches too")
    check("learning-failure-labelled",
          isinstance(failed_outcome, dict)
          and metrics()["actions"]["qa_self_check_probe"]["failure"] >= 1)
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof: multi-group pipeline + parallel speed proof
# ---------------------------------------------------------------------------

def self_proof(*, groups: int = 16, candidates: int = 30,
               match_jobs: int = 24, match_size: int = 36,
               ) -> dict[str, Any]:
    """Standalone proof in an isolated temp workspace.

    Register candidates for many groups (keyed lanes) → curate every
    group's daily batch serially on one identical store set and in
    parallel on another (same batches, timed) → run many stable
    mechanism jobs serially vs parallel lanes (same verified
    results, timed) → feedback lanes → candidate index refresh +
    search → run ledger → QA. Raises on any failed step.
    """
    from .batches import DailyBatchStore

    started = time.perf_counter()
    now = 1_700_000_000.0  # fixed day: batches comparable
    with tempfile.TemporaryDirectory(prefix="nm-matching-proof-") as tmp:
        root = Path(tmp)
        surfaces = list(SURFACES)

        def group_candidates(g: int) -> list[dict[str, Any]]:
            return [{"candidate_id": f"g{g}-c{i}",
                     "title": f"Group {g} pick {i}",
                     "tags": ["python" if i % 3 else "design",
                              f"tier{i % 4}"],
                     "quality": 0.3 + (i % 7) / 10,
                     "attributes": {"budget": 100 + i * 10}}
                    for i in range(candidates)]

        def build(tag: str) -> list[dict[str, Any]]:
            jobs = []
            for g in range(groups):
                jobs.append({
                    "db_path": str(root / f"{tag}-{g}.db"),
                    "surface": surfaces[g % len(surfaces)],
                    "owner": f"owner-{g}",
                    "preferences": {"python": 5.0, "design": 2.0},
                    "n": 5, "seed": 42, "now": now})
            added = add_candidates_many([
                {"db_path": job["db_path"], "surface": job["surface"],
                 "candidates": group_candidates(g)}
                for g, job in enumerate(jobs)])
            assert added["failed"] == 0, f"add failed: {added}"
            return jobs

        serial_jobs = build("serial")
        parallel_jobs = build("parallel")
        t0 = time.perf_counter()
        serial_batches = []
        for job in serial_jobs:
            store = DailyBatchStore(job["db_path"])
            batch = store.today(job["surface"], job["owner"],
                                job["preferences"], n=job["n"],
                                now=now, seed=job["seed"])
            serial_batches.append([c.candidate_id for c in batch])
        serial_curate_s = time.perf_counter() - t0
        curated = curate_many(parallel_jobs)
        assert curated["failed"] == 0, f"curate_many failed: {curated}"
        parallel_batches = [r["batch"] for r in curated["results"]]
        assert serial_batches == parallel_batches, \
            "parallel batches differ from serial"

        feedback = feedback_many([
            {"db_path": job["db_path"], "surface": job["surface"],
             "owner": job["owner"],
             "candidate_id": parallel_batches[g][0], "liked": True}
            for g, job in enumerate(parallel_jobs)])
        assert feedback["failed"] == 0, f"feedback failed: {feedback}"

        props = [f"p{i}" for i in range(match_size)]
        revs = [f"r{i}" for i in range(match_size)]
        jobs = [{"mechanism": "stable", "surface": surfaces[j % 3],
                 "label": f"group-{j}", "proposers": props,
                 "reviewers": revs,
                 "proposer_prefs": _rotated_prefs(props, revs, j + 1),
                 "reviewer_prefs": _rotated_prefs(revs, props, j + 2)}
                for j in range(match_jobs)]
        resolve_workers(items=match_jobs)  # warm lane sizing
        t0 = time.perf_counter()
        serial_results = [run_mechanism(job) for job in jobs]
        serial_match_s = time.perf_counter() - t0
        ledger = MatchRunLedger(root / "run-ledger.json")
        matched = match_many(jobs, ledger=ledger)
        assert matched["failed"] == 0, f"match_many failed: {matched}"
        assert all(r["stable"] and r["blocking_pairs"] == 0
                   for r in matched["results"])
        assert [r["result"] for r in serial_results] == \
            [r["result"] for r in matched["results"]], \
            "parallel matches differ from serial"
        ledger.save()
        assert len(ledger.runs) == match_jobs

        index = CandidateIndex(root / "candidate-index.json")
        refreshed = index.refresh_many({
            surface: group_candidates(g)
            for g, surface in enumerate(surfaces)})
        assert refreshed["failed"] == 0
        found = index.search("python", tag="python")
        assert found["count"] >= 1, "index search missed"
        index.save()

        qa = qa_self_check()
        assert qa["ok"], f"qa failed: {qa}"
        result = {
            "department": DEPARTMENT, "ok": True,
            "groups_curated": curated["ok_count"],
            "curate_workers": curated["workers"],
            "batch_size": len(parallel_batches[0]),
            "feedback_recorded": feedback["ok_count"],
            "match_jobs": matched["ok_count"],
            "match_workers": matched["workers"],
            "all_stable_verified": True,
            "ledger_runs": len(ledger.runs),
            "index_entries": index.stats()["entries"],
            "index_search_hits": found["count"],
            "speed": {
                "serial_curate_s": round(serial_curate_s, 4),
                "parallel_curate_s": curated["elapsed_s"],
                "curate_batches_equal":
                    serial_batches == parallel_batches,
                "serial_match_s": round(serial_match_s, 4),
                "parallel_match_s": matched["elapsed_s"],
                "match_speedup": round(
                    serial_match_s / matched["elapsed_s"], 2)
                if matched["elapsed_s"] else None,
                "match_results_equal": True,
                "note": "mechanism/curation lanes parallelise "
                        "independent groups; on a CPU-starved box "
                        "pure-Python lanes can tie serial — "
                        "measured, not asserted. No group waits "
                        "behind another group either way.",
            },
            "qa": qa,
            "health_status": matching_health(index, ledger)["status"],
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


# ---------------------------------------------------------------------------
# Tool surface (coordinator wiring spec + ready dispatcher)
# ---------------------------------------------------------------------------

#: The department tool surface for coordinator wiring. The existing
#: registered ``matching`` tool (tools.py, delegating to /match)
#: keeps every chat verb; these department actions are the
#: corporation layer the coordinator may add to that tool (or a
#: sibling) without touching the chat grammar. ``run_department_action``
#: is the ready dispatcher behind them.
TOOL_SPEC: dict[str, Any] = {
    "tool": "matching",
    "existing_surface": "tools.register -> chat.control_match "
                        "(/match verbs, unchanged)",
    "department_actions": {
        "health": "matching_health() — specialists/surfaces/"
                  "mechanisms/lanes/metrics/learning",
        "qa": "qa_self_check() — corporation QA gate",
        "metrics": "metrics() — per-action counters/latencies",
        "learning": "learning_stats() — shared stats + evolution "
                    "targets + local",
        "specialists": "SPECIALISTS registry",
        "match_many": "match_many(jobs, workers?, owner?) — parallel "
                      "verified mechanism runs across groups",
        "run_mechanism": "run_mechanism(job) — one verified run",
        "score_many": "score_many(candidates, preferences, "
                      "dealbreakers?) — parallel score+explain",
        "curate_many": "curate_many(jobs) — keyed-lane daily batches "
                       "for many groups/surfaces",
        "feedback_many": "feedback_many(jobs) — keyed like/pass lanes",
        "verify_many": "verify_many(jobs) — parallel blocking-pair "
                       "verification",
    },
    "standalone": "python -m nomorals.matching "
                  "[demo|doctor|health|json]",
    "owner_override_env": "NM_MATCHING_WORKERS",
}


def department_tool_spec() -> dict[str, Any]:
    """The tool-surface spec for coordinator wiring (plain data)."""
    return json.loads(json.dumps(TOOL_SPEC))


def run_department_action(action: str, **kwargs: Any) -> dict[str, Any]:
    """Dispatch one department action (the tool-ready surface).

    Unknown actions raise ValueError naming the valid set; every
    action records its true-labelled outcome through the pipeline
    it calls (health/qa/metrics/learning are reads and record only
    via qa's own gate).
    """
    act = (action or "").strip().lower()
    if act == "health":
        return {"ok": True, "result": matching_health()}
    if act == "qa":
        qa = qa_self_check()
        return {"ok": qa["ok"], "result": qa}
    if act == "metrics":
        return {"ok": True, "result": metrics()}
    if act == "learning":
        return {"ok": True, "result": learning_stats()}
    if act == "specialists":
        return {"ok": True, "result": SPECIALISTS}
    if act == "match_many":
        return match_many(kwargs.get("jobs") or [],
                          workers=kwargs.get("workers"),
                          owner=bool(kwargs.get("owner")))
    if act == "run_mechanism":
        return run_mechanism(kwargs.get("job") or {})
    if act == "score_many":
        return score_many(kwargs.get("candidates") or [],
                          kwargs.get("preferences"),
                          dealbreakers=kwargs.get("dealbreakers"),
                          workers=kwargs.get("workers"),
                          owner=bool(kwargs.get("owner")))
    if act == "curate_many":
        return curate_many(kwargs.get("jobs") or [],
                           workers=kwargs.get("workers"),
                           owner=bool(kwargs.get("owner")))
    if act == "feedback_many":
        return feedback_many(kwargs.get("jobs") or [],
                             workers=kwargs.get("workers"),
                             owner=bool(kwargs.get("owner")))
    if act == "verify_many":
        return verify_many(kwargs.get("jobs") or [],
                           workers=kwargs.get("workers"),
                           owner=bool(kwargs.get("owner")))
    raise ValueError(
        f"unknown matching department action {action!r} — "
        + " | ".join(sorted(TOOL_SPEC["department_actions"])))


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.matching [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.matching",
        description="Matching department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(matching_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": matching_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"matching department standalone proof: ok "
                  f"({proof['groups_curated']} groups curated on "
                  f"{proof['curate_workers']} lanes, batches equal "
                  f"to serial; {proof['match_jobs']} mechanism jobs "
                  f"on {proof['match_workers']} lanes, serial "
                  f"{sp['serial_match_s']}s vs parallel "
                  f"{sp['parallel_match_s']}s, all stable verified; "
                  f"{proof['index_entries']} indexed, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"matching department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
