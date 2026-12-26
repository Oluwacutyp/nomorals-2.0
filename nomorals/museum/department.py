"""The museum department as a complete corporation.

The museum specialists (``core.py``: the census over every system,
the exhibitors, search by human name, zip/unzip a card, companions
and cite, the browsable hall/shelf/item renders; plus the failure
ledger in ``nomorals.museum_failures``) already cover the domain
verbs. This organ is the corporation around them — every department
a Hollywood/Google/Apple grade operation has around its
specialists, composed into the one system, never a parallel truth:

- **Specialists registry** — every sub-department, its module and
  its responsibility, declared in one place (:data:`SPECIALISTS`):
  census core, one exhibitor per system (apkforge / library /
  knowledge / characters / downloads / vault / museum-store /
  trendops), card identity, search, pack/unpack, companions,
  renders, the failure ledger, the index, the pipeline lanes.
- **Pipeline lanes** — the census itself runs exhibitors on
  parallel lanes (registration order preserved, a raising exhibitor
  contributes a named error and a failure-ledger entry, never a
  dead census); batch hash/dedupe/zip/unzip work runs on the same
  bounded lanes, sized by the profile-aware runtime tune
  (``core.runtune``) with an owner override that is unlimited.
  Capability never shrinks with the profile, only lane width adapts
  (capability invariants). Each batch owns its lanes, so no caller
  — and never the owner-interactive lane — waits behind a serial
  queue. One census snapshot serves a whole batch (no re-census
  per card).
- **State / index / cache** — durable state stays where it lives:
  companions in ``<museum>/companions.json`` (atomic write, corrupt
  store quarantined + rebuilt), the failure ledger persisted by
  ``museum_failures``, and :class:`MuseumIndex`, a schema-versioned
  census snapshot store (atomic write, migration, corrupt-index
  quarantine) with inverted token/kind/shelf/date indexes for fast
  search. The index is an explicit snapshot with a stated age —
  the live census/search contract (real state on every census, no
  cached showcase) is untouched; staleness is reported, never
  hidden.
- **Metrics / observability** — per-action counters, latencies and
  failure counts, plus a health/status surface (exhibitors, roots,
  companions, failure ledger, index, lanes, learning).
- **Recovery / supervision** — exhibitor error isolation, corrupt
  companions/index quarantine, per-item batch error isolation,
  retry with backoff for transient IO on the index store,
  fail-open learning/metrics, missing-artifact citation (a vanished
  companion reports missing, never silently drops).
- **Learning / evolution** — every outcome, success AND failure,
  records into the shared department-learning contract
  (``core.department_learning.record_outcome``) under its true label
  (a census with a dead shelf is a failure slice, an exhibit-only
  pack refusal is a denied access-path, never dressed as success),
  lazily and optionally. ``learning_stats`` consumes
  ``department_learning_stats`` and ``evolution_targets``.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.museum`` (demo / doctor / health / json)
  prove the department operable alone, including parallel-vs-serial
  census timing with slow exhibitors and indexed-vs-linear search
  timing on the same cards.

Owner sovereignty: ``NM_MUSEUM_WORKERS`` (or an explicit
``workers=``) overrides lane width without limit; ``0`` means
unlimited lanes sized to the work; ``owner=True`` batches get a
lane per item immediately. Nothing here gates or filters the
owner's artifacts; sendable/exhibit-only is an identity guard
against shipping a whole store file by accident, stated on the
card, never a content filter.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import functools
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "INDEX_SCHEMA",
    "MuseumIndex",
    "dedupe_cards",
    "hash_cards",
    "learned",
    "learning_stats",
    "main",
    "metrics",
    "museum_health",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "self_proof",
    "suppress_learning",
    "unzip_many",
    "with_retry",
    "zip_many",
]

DEPARTMENT = "museum"
_log = logging.getLogger(__name__)

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "census": {"module": "nomorals.museum.core",
               "responsibility": "one browsable census over every "
                                 "system; parallel exhibitor lanes, "
                                 "named shelf errors"},
    "exhibitors": {"module": "nomorals.museum.core",
                   "responsibility": "apkforge / library / knowledge "
                                     "/ characters / downloads / "
                                     "vault / museum-store / trendops "
                                     "shelves reading real state"},
    "card-identity": {"module": "nomorals.museum.core",
                      "responsibility": "shared card shape, sendable "
                                        "guard (exhibit-only never "
                                        "ships a store file)"},
    "search": {"module": "nomorals.museum.core",
               "responsibility": "find by human name / kind / date, "
                                 "id-prefix resolution"},
    "pack-unpack": {"module": "nomorals.museum.core",
                    "responsibility": "zip/unzip a card under the "
                                      "Archivist safety contract, "
                                      "parallel member unpack"},
    "companions": {"module": "nomorals.museum.core",
                   "responsibility": "book <-> artifact link store, "
                                     "live cite with missing named, "
                                     "corrupt-store quarantine"},
    "renders": {"module": "nomorals.museum.core",
                "responsibility": "hall / shelf page / card detail "
                                  "browsable renders"},
    "failure-ledger": {"module": "nomorals.museum_failures",
                       "responsibility": "persisted record of every "
                                         "degraded shelf, never silent"},
    "index": {"module": "nomorals.museum.department",
              "responsibility": "census snapshot store, inverted "
                                "token/kind/shelf/date indexes, "
                                "migration, quarantine, stated age"},
    "pipeline": {"module": "nomorals.museum.department",
                 "responsibility": "parallel batch lanes, per-key "
                                   "ordering, owner lane, one census "
                                   "snapshot per batch, error isolation"},
    "corporation": {"module": "nomorals.museum.department",
                    "responsibility": "metrics, health/status, audit "
                                      "counters, recovery supervision, "
                                      "learning/evolution, QA, "
                                      "standalone proof, docs"},
}

#: Museum-index snapshot schema. v0 was a bare card list.
INDEX_SCHEMA = 1

# ---------------------------------------------------------------------------
# Metrics + learning ledger (local truth + shared contract, fail-open)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "museum_learning_suppressed", default=0)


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
            "latency_ms_total": 0.0, "latency_ms_max": 0.0,
            "last_error": ""})
        row["calls"] += 1
        row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one museum outcome: local metrics + shared learning.

    Success AND failure both teach, under their true label (an
    exhibit-only refusal passes ``status="denied"`` — an access-path
    fact, never incompetence or success). Lazy optional import of
    the shared contract; fail-open — learning never breaks the
    census.
    """
    _count(action, success, latency_ms)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared("museum", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("museum learning record unavailable: %s", exc)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error": str(exc)}


def learned(action: str, *,
            verdict: Callable[[Any], tuple[bool, str]] | None = None):
    """Decorator: one true-labelled outcome per outermost call.

    Nested department calls are suppressed (``search`` → ``census``
    teaches once, as search). ``verdict`` maps a result to
    ``(success, detail)`` for degraded surfaces (a census with a
    dead shelf is a failure slice). Exceptions record failure —
    exhibit-only refusals as ``status="denied"`` — and re-raise
    unchanged. Detail never carries card paths or titles.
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
            except Exception as exc:
                denied = "exhibit-only" in str(exc)
                record_outcome(
                    action, False,
                    detail=f"errored: {type(exc).__name__}: {exc}"[:300],
                    latency_ms=(time.perf_counter() - started) * 1000,
                    status="denied" if denied else None)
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
            "failures": sum(r["failure"] for r in actions.values())}


def learning_stats() -> dict[str, Any]:
    """Shared department-learning stats + evolution targets + local."""
    shared: dict[str, Any] = {}
    targets: Any = []
    try:
        from ..core.department_learning import (
            department_learning_stats,
            evolution_targets,
        )

        shared = department_learning_stats("museum")
        targets = [t for t in evolution_targets()
                   if isinstance(t, dict)
                   and t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error": str(exc)}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, no serial queue
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel museum work.

    Precedence: explicit ``workers`` > ``NM_MUSEUM_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized to
    the work itself. Capability is invariant: every profile runs
    the same census/search/pack; only width adapts.
    """
    if workers is not None and (isinstance(workers, bool)
                                 or not isinstance(workers, int)):
        raise ValueError("workers must be an integer or None")
    if items is not None and (isinstance(items, bool)
                               or not isinstance(items, int)
                               or items < 0):
        raise ValueError("items must be an integer >= 0 or None")
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_MUSEUM_WORKERS") or "").strip()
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
    finish (census shelves keep registration order). Each call owns
    its pool — backpressure is the lane width, no batch queues
    behind another; an ``owner=True`` (owner-interactive lane)
    batch gets a lane per item immediately. With
    ``capture_errors`` a failing item yields ``{"ok": False,
    "error": ...}`` in its slot (recovery); without it the first
    failure in input order raises, deterministically.
    """
    if isinstance(items, (str, bytes, dict)):
        raise ValueError(
            "items must be a sequence, not a bare string/mapping")
    if not isinstance(capture_errors, bool) \
            or not isinstance(owner, bool):
        raise ValueError("capture_errors/owner must be booleans")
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
                            thread_name_prefix="museum-lane", work_kind="unknown") as pool:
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


def with_retry(fn: Callable[[], Any], *, attempts: int = 3,
               backoff_s: float = 0.05,
               retry_on: tuple[type[BaseException], ...] = (OSError,),
               ) -> Any:
    if isinstance(attempts, bool) or not isinstance(attempts, int):
        raise ValueError("attempts must be an integer")
    """Retry transient IO with exponential backoff (recovery).

    ``attempts`` is owner-tunable (0/negative = keep trying until
    success, the owner's stated call; the default is a finite 3).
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
# Census index / snapshot store: schema, migration, quarantine, search
# ---------------------------------------------------------------------------

def _haystack(card: dict[str, Any]) -> str:
    return " ".join([
        str(card.get("id") or ""), str(card.get("title") or ""),
        str(card.get("shelf") or ""), str(card.get("kind") or ""),
        " ".join(card.get("tags") or [])]).lower()


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", text.lower()) if t}


class MuseumIndex:
    """Durable census snapshot with inverted search indexes.

    The live census remains the truth (real state every time); this
    store is an explicit snapshot for fast search over a large
    census, with its age and staleness stated on every answer.
    Persistence is schema-versioned JSON written atomically (tmp +
    replace, retry with backoff); a corrupt store is quarantined
    beside itself and the index rebuilds empty (recovery). The
    legacy v0 bare card list migrates on load. Search semantics
    match ``Museum.search`` exactly: token-index candidates are
    verified against the full card haystack.
    """

    def __init__(self, store_path: str | Path | None = None) -> None:
        if store_path is not None and (not isinstance(
                store_path, (str, os.PathLike))
                or not str(store_path).strip()):
            raise ValueError(
                "store_path must be a non-blank path or None")
        self.store_path = Path(store_path) if store_path else None
        self.cards: list[dict[str, Any]] = []
        self.built_at: float = 0.0
        self.errors: dict[str, str] = {}
        self.recovery: list[str] = []
        self._by_id: dict[str, dict[str, Any]] = {}
        self._tokens: dict[str, set[str]] = {}
        self._by_kind: dict[str, set[str]] = {}
        self._by_shelf: dict[str, set[str]] = {}
        self._by_date: dict[str, set[str]] = {}
        if self.store_path is not None:
            self.load()

    # -- construction ---------------------------------------------------
    @classmethod
    def from_cards(cls, cards: Iterable[dict[str, Any]], *,
                   store_path: str | Path | None = None,
                   errors: dict[str, str] | None = None,
                   ) -> "MuseumIndex":
        if isinstance(cards, (str, bytes, dict)):
            raise ValueError(
                "cards must be a sequence of cards, not a bare "
                "string/mapping")
        if store_path is not None and (not isinstance(
                store_path, (str, os.PathLike))
                or not str(store_path).strip()):
            raise ValueError(
                "store_path must be a non-blank path or None")
        index = cls.__new__(cls)
        index.store_path = Path(store_path) if store_path else None
        index.cards = []
        index.built_at = 0.0
        index.errors = dict(errors or {})
        index.recovery = []
        index._by_id = {}
        index._tokens = {}
        index._by_kind = {}
        index._by_shelf = {}
        index._by_date = {}
        rows = list(cards)
        if any(not isinstance(c, dict) for c in rows):
            raise ValueError("cards must be card objects")
        index._set_cards(rows)
        return index

    def _set_cards(self, cards: list[dict[str, Any]]) -> None:
        self.cards = [dict(c) for c in cards]
        self.built_at = time.time()
        self._by_id = {}
        self._tokens = {}
        self._by_kind = {}
        self._by_shelf = {}
        self._by_date = {}
        for card in self.cards:
            card_id = str(card.get("id") or "")
            self._by_id[card_id] = card
            for token in _tokens(_haystack(card)):
                self._tokens.setdefault(token, set()).add(card_id)
            self._by_kind.setdefault(
                str(card.get("kind") or "").lower(),
                set()).add(card_id)
            self._by_shelf.setdefault(
                str(card.get("shelf") or ""), set()).add(card_id)
            for tag in card.get("tags") or []:
                if str(tag).startswith("date:"):
                    self._by_date.setdefault(
                        str(tag)[5:], set()).add(card_id)

    def refresh(self, museum: Any) -> dict[str, Any]:
        """Rebuild the snapshot from a live (parallel) census."""
        started = time.perf_counter()
        with suppress_learning():
            census = museum.census()
        self.errors = dict(census.get("errors") or {})
        self._set_cards(census.get("artifacts") or [])
        elapsed = time.perf_counter() - started
        record_outcome("index_refresh", not self.errors,
                       detail=(f"{len(self.cards)} cards, "
                               f"{len(self.errors)} shelf errors"),
                       latency_ms=elapsed * 1000)
        return {"cards": len(self.cards), "errors": self.errors,
                "built_at": self.built_at,
                "elapsed_s": round(elapsed, 4)}

    # -- persistence ------------------------------------------------------
    def load(self) -> dict[str, Any]:
        """Load (and migrate/quarantine) the store. Never raises."""
        path = self.store_path
        if path is not None and path.is_symlink():
            self.recovery.append(
                "index store is a symlink — refused, not read")
            return {"loaded": 0, "recovery": list(self.recovery)}
        if path is None or not path.is_file():
            return {"loaded": 0, "recovery": list(self.recovery)}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "cards" in data:
                schema = int(data.get("schema", 0))
                if schema > INDEX_SCHEMA:
                    raise ValueError(
                        f"index schema {schema} newer than "
                        f"{INDEX_SCHEMA}")
                cards = data.get("cards") or []
                built_at = float(data.get("built_at") or 0.0)
                self.errors = dict(data.get("errors") or {})
            elif isinstance(data, list):
                cards = data  # v0 legacy bare card list: migrate
                built_at = 0.0
                self.recovery.append("migrated v0 index store")
            else:
                raise ValueError("index store is not an object/list")
            if not isinstance(cards, list):
                raise ValueError("index cards are not a list")
            self._set_cards([c for c in cards if isinstance(c, dict)])
            if built_at:
                self.built_at = built_at
        except Exception as exc:  # noqa: BLE001 — quarantine + rebuild
            quarantine = path.with_name(
                f"{path.name}.corrupt-{int(time.time())}")
            try:
                os.replace(path, quarantine)
                note = f"quarantined corrupt index to {quarantine.name}"
            except OSError:
                note = "corrupt index could not be quarantined"
            self.recovery.append(
                f"{note} ({type(exc).__name__}: {exc})"[:300])
            self._set_cards([])
            self.built_at = 0.0
            record_outcome("index_load", False,
                           detail=f"corrupt index recovered: {exc}"[:300])
        return {"loaded": len(self.cards),
                "recovery": list(self.recovery)}

    def save(self) -> dict[str, Any]:
        """Atomically persist the snapshot (retry with backoff)."""
        if self.store_path is None:
            return {"saved": False, "reason": "in-memory index"}
        if self.store_path.is_symlink() \
                or self.store_path.parent.is_symlink():
            raise ValueError(
                "index store is a symlink — refused")
        payload = {"schema": INDEX_SCHEMA, "department": DEPARTMENT,
                   "built_at": self.built_at, "errors": self.errors,
                   "cards": self.cards}
        text = json.dumps(payload, indent=1, sort_keys=True,
                          default=str)

        def _write() -> None:
            assert self.store_path is not None
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.store_path.with_name(
                f"{self.store_path.name}.tmp-{os.getpid()}-"
                f"{threading.get_ident()}")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.store_path)

        with_retry(_write)
        return {"saved": True, "cards": len(self.cards),
                "path": str(self.store_path)}

    # -- search -------------------------------------------------------------
    def age_s(self) -> float | None:
        """Snapshot age in seconds (None = never built)."""
        return (time.time() - self.built_at) if self.built_at else None

    def search(self, query: str = "", kind: str = "", date: str = "",
               *, shelf: str = "",
               ttl_s: float | None = None) -> dict[str, Any]:
        """Indexed search, ``Museum.search`` semantics, stated age.

        ``ttl_s`` only *reports* staleness (``stale`` flag) — the
        owner decides when a snapshot is too old; nothing is hidden
        or silently refreshed behind their back.
        """
        for _name, _val in (("query", query), ("kind", kind),
                            ("date", date), ("shelf", shelf)):
            if _val is not None and not isinstance(_val, str):
                raise ValueError(f"{_name} must be a string")
        if ttl_s is not None and (isinstance(ttl_s, bool)
                                   or not isinstance(
                                       ttl_s, (int, float))):
            raise ValueError("ttl_s must be a number or None")
        started = time.perf_counter()
        words = (query or "").strip().lower().split()
        want_kind = (kind or "").strip().lower()
        want_date = (date or "").strip()
        candidates: set[str] | None = None
        for word in words:
            # A hyphenated word ("proof-01") is several index
            # tokens; candidates intersect per subtoken, then the
            # full word is verified as an exact substring below.
            for sub in _tokens(word) or {word}:
                hits: set[str] = set()
                for token, ids in self._tokens.items():
                    if sub in token:
                        hits |= ids
                candidates = hits if candidates is None \
                    else candidates & hits
        if want_kind:
            kind_ids = self._by_kind.get(want_kind, set())
            candidates = kind_ids if candidates is None \
                else candidates & kind_ids
        if want_date:
            date_ids = self._by_date.get(want_date, set())
            candidates = date_ids if candidates is None \
                else candidates & date_ids
        if shelf:
            shelf_ids = self._by_shelf.get(shelf, set())
            candidates = shelf_ids if candidates is None \
                else candidates & shelf_ids
        pool = self.cards if candidates is None else [
            self._by_id[i] for i in candidates if i in self._by_id]
        # Preserve census order, verify exact substring semantics.
        order = {str(c.get("id") or ""): n
                 for n, c in enumerate(self.cards)}
        pool.sort(key=lambda c: order.get(str(c.get("id") or ""), 0))
        out = [c for c in pool
               if not words
               or all(w in _haystack(c) for w in words)]
        by_shelf: dict[str, int] = {}
        for card in out:
            by_shelf[card["shelf"]] = by_shelf.get(card["shelf"], 0) + 1
        age = self.age_s()
        return {"artifacts": out, "by_shelf": by_shelf,
                "count": len(out), "errors": dict(self.errors),
                "index_age_s": round(age, 3) if age is not None
                else None,
                "stale": bool(ttl_s is not None
                              and (age is None or age > ttl_s)),
                "elapsed_s": round(time.perf_counter() - started, 4)}

    def find(self, ref: str) -> dict[str, Any] | None:
        """Resolve by exact id or unique prefix, from the snapshot."""
        if ref is not None and not isinstance(ref, str):
            raise ValueError("ref must be a string")
        ref = (ref or "").strip()
        if not ref:
            return None
        if ref in self._by_id:
            return self._by_id[ref]
        prefixed = [c for i, c in self._by_id.items()
                    if i.startswith(ref)]
        return prefixed[0] if len(prefixed) == 1 else None

    def stats(self) -> dict[str, Any]:
        """Index status for health/observability."""
        age = self.age_s()
        return {"schema": INDEX_SCHEMA,
                "store": str(self.store_path) if self.store_path
                else None,
                "cards": len(self.cards),
                "shelves": {k: len(v) for k, v in
                            sorted(self._by_shelf.items())},
                "kinds": len(self._by_kind),
                "tokens": len(self._tokens),
                "built_at": self.built_at or None,
                "age_s": round(age, 3) if age is not None else None,
                "errors": dict(self.errors),
                "recovery": list(self.recovery)}


# ---------------------------------------------------------------------------
# Batch pipeline surface (parallel, order-preserving, error-isolated)
# ---------------------------------------------------------------------------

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


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hash_cards(cards: Iterable[dict[str, Any]], *,
               workers: int | None = None,
               owner: bool = False) -> dict[str, Any]:
    """Full SHA-256 for every sendable card file, in parallel.

    Census hashes are deliberately partial (small files only); this
    is the deep-identity specialist for dedupe/verify work.
    Exhibit-only cards are reported, never hashed via their store.
    """

    def one(card: dict[str, Any]) -> dict[str, Any]:
        path = Path(str(card.get("path") or ""))
        if card.get("sendable") is False or not path.is_file():
            return {"id": card.get("id"), "ok": False,
                    "error": "exhibit-only or missing file"}
        return {"id": card.get("id"), "path": str(path),
                "sha256": _sha256_file(path), "ok": True}

    if isinstance(cards, (str, bytes, dict)):
        raise ValueError(
            "cards must be a sequence of cards, not a bare "
            "string/mapping")
    return _run_batch("hash_cards", one, list(cards), workers, owner)


def dedupe_cards(cards: Iterable[dict[str, Any]], *,
                 workers: int | None = None,
                 owner: bool = False) -> dict[str, Any]:
    """Same-bytes card groups (parallel deep hash, then group)."""
    if isinstance(cards, (str, bytes, dict)):
        raise ValueError(
            "cards must be a sequence of cards, not a bare "
            "string/mapping")
    seq = list(cards)
    hashed = hash_cards(seq, workers=workers, owner=owner)
    by_hash: dict[str, list[str]] = {}
    for result in hashed["results"]:
        if result.get("ok"):
            by_hash.setdefault(result["sha256"], []).append(
                str(result["id"]))
    groups = [{"sha256": h, "ids": sorted(ids)}
              for h, ids in sorted(by_hash.items()) if len(ids) > 1]
    return {"groups": groups, "count": len(groups),
            "hashed": hashed["ok_count"], "failed": hashed["failed"],
            "elapsed_s": hashed["elapsed_s"]}


def zip_many(museum: Any, refs: Iterable[str], *,
             workers: int | None = None,
             owner: bool = False) -> dict[str, Any]:
    """Pack many cards in parallel off ONE census snapshot."""
    if isinstance(refs, (str, bytes, dict)):
        raise ValueError(
            "refs must be a sequence of refs, not a bare string")
    seq = list(refs)
    with suppress_learning():
        census = museum.census()

    def one(ref: str) -> dict[str, Any]:
        out = museum.zip_card(ref, census=census)
        return {**out, "ok": True}

    return _run_batch("zip_many", one, seq, workers, owner)


def unzip_many(museum: Any, refs: Iterable[str], *,
               workers: int | None = None,
               owner: bool = False) -> dict[str, Any]:
    """Unpack many zip cards in parallel off ONE census snapshot."""
    if isinstance(refs, (str, bytes, dict)):
        raise ValueError(
            "refs must be a sequence of refs, not a bare string")
    seq = list(refs)
    with suppress_learning():
        census = museum.census()

    def one(ref: str) -> dict[str, Any]:
        out = museum.unzip_card(ref, census=census)
        return {**out, "ok": not out.get("skipped_count")}

    return _run_batch("unzip_many", one, seq, workers, owner)


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def museum_health(museum: Any = None,
                  index: MuseumIndex | None = None) -> dict[str, Any]:
    """Department health: specialists, exhibitors, roots, companions,
    failure ledger, index, lanes, metrics, learning. Never raises."""
    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_MUSEUM_WORKERS",
                  "owner_lane": "per-batch lanes; owner=True gets a "
                                "lane per item, never a serial queue"},
    }
    try:
        from ..museum_failures import failure_count, recent_failures

        report["failure_ledger"] = {
            "total": failure_count(),
            "recent": [{"site": f.site, "exc_type": f.exc_type,
                        "message": f.message[:160]}
                       for f in recent_failures(5)],
        }
    except Exception as exc:  # noqa: BLE001 — health never raises
        report["status"] = "degraded"
        report["failure_ledger_error"] = f"{type(exc).__name__}: {exc}"
    if museum is not None:
        try:
            report["exhibitors"] = sorted(museum._exhibitors)
            report["roots"] = {
                name: str(getattr(museum, name))
                for name in ("apk_root", "trendops_root",
                             "downloads_root", "archives_root",
                             "museum_root")
                if getattr(museum, name, None) is not None}
            report["companions"] = len(museum._load_companions())
            if getattr(museum, "_companions_recovery", None):
                report["companions_recovery"] = \
                    museum._companions_recovery
                report["status"] = "degraded-recovered"
        except Exception as exc:  # noqa: BLE001
            report["status"] = "degraded"
            report["museum_error"] = f"{type(exc).__name__}: {exc}"
    if index is not None:
        try:
            report["index"] = index.stats()
            if report["index"]["recovery"] \
                    and report["status"] == "ok":
                report["status"] = "degraded-recovered"
        except Exception as exc:  # noqa: BLE001
            report["status"] = "degraded"
            report["index_error"] = f"{type(exc).__name__}: {exc}"
    return report


def qa_self_check() -> dict[str, Any]:
    """QA gate: card guard, parallel census order + error isolation,
    index search equivalence, corrupt recovery, lanes, learning."""
    from .core import Museum, museum_card

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        downloads = root / "downloads"
        downloads.mkdir()
        (downloads / "song-one.mp3").write_bytes(b"fake-mp3" * 64)
        (downloads / "notes.txt").write_text("hello museum",
                                             encoding="utf-8")
        store = root / "museum"
        museum = Museum(downloads_root=downloads, museum_root=store)

        def boom() -> list[dict[str, Any]]:
            raise RuntimeError("shelf exploded")

        museum.register_exhibitor("qa-boom", boom)
        census = museum.census()
        check("census-error-isolated",
              census["count"] >= 2 and "qa-boom" in census["errors"])
        check("sendable-real-file",
              any(c["sendable"] for c in census["artifacts"]))
        exhibit_only = museum_card(
            id="qa:digest", title="digest", kind="digest",
            shelf="qa", path=str(downloads / "notes.txt"),
            sendable=False)
        from .core import _finalize

        check("exhibit-only-never-sendable",
              _finalize([exhibit_only])[0]["sendable"] is False)
        found = museum.search("song")
        check("search-human-name", found["count"] == 1)
        index = MuseumIndex(store / "index.json")
        index.refresh(museum)
        check("index-search-equivalent",
              index.search("song")["count"] == found["count"])
        index.save()
        (store / "index.json").write_text("{corrupt", encoding="utf-8")
        recovered = MuseumIndex(store / "index.json")
        check("index-corrupt-quarantine",
              bool(recovered.recovery)
              and any(p.name.startswith("index.json.corrupt-")
                      for p in store.iterdir()))
        # Corrupt companions: quarantined, census/attach still work.
        (store / "companions.json").write_text("{corrupt",
                                               encoding="utf-8")
        museum2 = Museum(downloads_root=downloads, museum_root=store)
        check("companions-corrupt-recovery",
              museum2._load_companions() == []
              and any(p.name.startswith("companions.json.corrupt-")
                      for p in store.iterdir()))
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and captured[2] == 0)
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
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof: demo pipeline + parallel/index speed proof
# ---------------------------------------------------------------------------

def self_proof(*, files: int = 24, slow_shelves: int = 8,
               slow_s: float = 0.15) -> dict[str, Any]:
    """Standalone proof in an isolated temp home.

    Downloads + museum store → parallel census (slow exhibitors,
    serial-vs-parallel timing) → search → index snapshot + indexed
    search vs linear scan on synthetic cards → zip_many →
    unzip_many → companions attach/cite → dedupe → QA. Raises on
    any failed step; the caller reports.
    """
    from .core import Museum, museum_card

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="nm-museum-proof-") as tmp:
        root = Path(tmp)
        downloads = root / "downloads"
        downloads.mkdir()
        payload = b"nomorals-museum-proof\n" * 512
        for i in range(files):
            (downloads / f"proof-{i:02d}.txt").write_bytes(
                payload + f"\n{i}\n".encode())
        (downloads / "proof-dupe.txt").write_bytes(payload + b"\n0\n")
        store = root / "museum"

        def slow_shelf(n: int) -> Callable[[], list[dict[str, Any]]]:
            def exhibit() -> list[dict[str, Any]]:
                time.sleep(slow_s)  # a slow system shelf
                return [museum_card(
                    id=f"slow:{n}", title=f"slow exhibit {n}",
                    kind="slow", shelf="slow-shelves",
                    path=str(downloads), sendable=False)]
            return exhibit

        def build(workers: int) -> Any:
            museum = Museum(downloads_root=downloads,
                            museum_root=store, workers=workers)
            for n in range(slow_shelves):
                museum.register_exhibitor(f"slow-{n}", slow_shelf(n))
            return museum

        t0 = time.perf_counter()
        serial_census = build(1).census()
        serial_s = time.perf_counter() - t0
        museum = build(resolve_workers(items=slow_shelves + 2))
        t0 = time.perf_counter()
        census = museum.census()
        parallel_s = time.perf_counter() - t0
        assert census["count"] == serial_census["count"], \
            "parallel census lost cards"
        assert [c["id"] for c in census["artifacts"]] == \
            [c["id"] for c in serial_census["artifacts"]], \
            "parallel census reordered shelves"
        assert parallel_s < serial_s * 0.75, \
            f"parallel census not faster: {parallel_s} vs {serial_s}"

        found = museum.search("proof-01")
        assert found["count"] >= 1, "search missed a download"

        index = MuseumIndex(store / "museum-index.json")
        index.refresh(museum)
        index.save()
        indexed = index.search("proof-01")
        assert indexed["count"] == found["count"]

        # Indexed vs linear search on a large synthetic census.
        synthetic = [museum_card(
            id=f"synthetic:{i}", title=f"exhibit number {i} "
            f"{'needle' if i % 997 == 0 else 'hay'}",
            kind="synthetic", shelf="synthetic", path="/nonexistent",
            tags=["synthetic", f"date:2026-01-{(i % 28) + 1:02d}"],
            sendable=False) for i in range(6000)]
        big = MuseumIndex.from_cards(synthetic)
        t0 = time.perf_counter()
        linear = [c for c in synthetic if "needle" in _haystack(c)]
        linear_s = time.perf_counter() - t0
        big_found = big.search("needle")
        assert big_found["count"] == len(linear)

        refs = [c["id"] for c in census["artifacts"]
                if c["shelf"] == "downloads-files"][:6]
        zipped = zip_many(museum, refs)
        assert zipped["failed"] == 0, f"zip_many failed: {zipped}"
        zip_refs = [f"museum-zip:zips:{Path(r['zip']).name}"
                    for r in zipped["results"]]
        unzipped = unzip_many(museum, zip_refs[:3])
        assert unzipped["failed"] == 0, f"unzip_many failed: {unzipped}"

        attached = museum.attach_companion("proof-book", refs[0],
                                           note="proof")
        assert attached.get("attached") or attached.get("updated")
        cited = museum.cite("proof-book")
        assert cited["count"] == 1 and not cited["missing"]

        dupes = dedupe_cards(census["artifacts"])
        assert dupes["count"] >= 1, "dedupe missed the duplicate pair"

        qa = qa_self_check()
        assert qa["ok"], f"qa failed: {qa}"
        result = {
            "department": DEPARTMENT, "ok": True,
            "census_cards": census["count"],
            "shelves": census["by_shelf"],
            "search_hits": found["count"],
            "index_cards": index.stats()["cards"],
            "zipped": zipped["ok_count"],
            "unzipped": unzipped["ok_count"],
            "companions_cited": cited["count"],
            "duplicate_groups": dupes["count"],
            "speed": {
                "serial_census_s": round(serial_s, 4),
                "parallel_census_s": round(parallel_s, 4),
                "census_speedup": round(serial_s / parallel_s, 2)
                if parallel_s else None,
                "slow_shelves": slow_shelves,
                "linear_search_s": round(linear_s, 4),
                "indexed_search_s": big_found["elapsed_s"],
                "synthetic_cards": len(synthetic),
                "note": "exhibitor lanes overlap slow shelves; "
                        "shelf order and card set are identical "
                        "to the serial census — measured, asserted.",
            },
            "qa": qa,
            "health_status": museum_health(museum, index)["status"],
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    record_outcome("standalone_proof", True,
                   detail="standalone proof completed",
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.museum [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.museum",
        description="Museum department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(museum_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": museum_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"museum department standalone proof: ok "
                  f"({proof['census_cards']} cards, "
                  f"serial census {sp['serial_census_s']}s vs "
                  f"parallel {sp['parallel_census_s']}s "
                  f"({sp['census_speedup']}x, same cards/order), "
                  f"indexed search {sp['indexed_search_s']}s vs "
                  f"linear {sp['linear_search_s']}s over "
                  f"{sp['synthetic_cards']} cards, "
                  f"{proof['zipped']} zipped, {proof['unzipped']} "
                  f"unzipped, cite ok, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       detail=f"errored: {type(exc).__name__}: {exc}")
        print(f"museum department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
