"""The family department as a complete corporation — privacy first.

The family specialists already cover the domain verbs — ``members``
(household roster, owner controls, audit log), ``store`` (per-person
directories, shared/private visibility enforced on every read),
``roles`` (owner > adult > teen > child, permissions in code),
``policy`` (closed capability allowlist, default-deny), ``registry``
(the closed family tool allowlist, roster-derived authority),
``safety`` (the household owner's own filtering config for the
child/teen roles that owner assigned — off/mask/refuse per role,
owner term overrides, entirely disable-able) and ``locales`` (N
packs, Nigeria default, never a boundary). This organ is the
corporation around them, composed into the one system, never a
parallel truth — and never a leak:

**Scope isolation (the privacy contract).** Two scopes, kept apart
in code, not by convention:

- **owner-private** — what the household owner may audit: every
  member's counts, the audit digest, the full export, integrity
  reports. Owner-only surfaces resolve authority from the roster
  record for ``actor_id``; a claimed role gains nothing.
- **group** — what the household shares: shared-visibility items
  only, for any active member. Private items are excluded
  structurally (visibility re-checked after the store's own
  enforcement), even for the owner: a group board is group-visible
  by definition, so nothing private can ride it into a group chat.
- **visible-to-actor** — digests/search count and return only what
  ``PerPersonStore.list_items`` already allows that actor to see
  (own private + others' shared; owner: all; revoked: nothing;
  a revoked member's items: owner only). Child/teen actors
  additionally get the household owner's safety config on read
  (store-enforced), exactly as the registry applies.

**Learning without leaking.** Every outcome, success AND failure,
records into the shared department-learning contract
(``core.department_learning.record_outcome``, lazily and optionally,
fail-open) under its true label — denied = access-path slice, never
success or incompetence. The detail is *constructed* from counts
and error types only: this module's ``record_outcome`` takes no
free-text detail at all, so no person id, item id, title, body or
display name can ever enter the shared ledger, metrics or health.
Family state itself never leaves the family root through this
organ; exports are explicit, scope-labelled, and validated.

- **Specialists registry** — :data:`SPECIALISTS`, every
  sub-department with module + responsibility.
- **Pipeline lanes** — per-person work (digests, shared board,
  visible search, kid-safe scans) runs on bounded parallel lanes
  sized by the profile-aware runtime tune with an unlimited owner
  override; capability never shrinks with the profile, only lane
  width adapts. Per-key ordering: one person's work is FIFO inside
  their key lane, different people run concurrently, so no member's
  request waits behind another's and none starves; the
  owner-interactive lane (``owner=True``) gets a lane per person
  immediately. Backpressure is the lane width.
- **State / cache / export** — family state stays in the
  specialists' per-person store (the truth). This organ adds a
  counts-only digest cache (stat-keyed, scope-keyed: the actor is
  part of the key, so a cached owner digest can never serve a
  peer; the safety-config stat is in the key too), schema-versioned scope-labelled exports with a leak
  validator, and integrity supervision (roster/audit/per-person
  validation, corrupt per-person file quarantine on repair — the
  roster and audit log are never quarantined or rewritten).
- **Metrics / observability** — per-action counters/latencies and a
  health/status surface carrying counts only (roles, statuses,
  locales, tools, policy, lanes, learning) — no names, no items.
- **Recovery / supervision** — per-person error isolation (one
  corrupt person file never sinks a household digest), retry with
  backoff for transient IO, fail-open learning/metrics, integrity
  check + repair, honest denied verdicts.
- **QA + standalone proof** — :func:`qa_self_check` and
  ``python -m nomorals.family`` (demo / doctor / health / json)
  prove the department operable alone in a temp household,
  including the isolation checks themselves (peer-private denied,
  group board private-free, child filter, revoked cut, claimed
  role ignored, export leak validator, learning detail clean) and
  parallel-vs-serial digest timing on the same household.

Owner sovereignty: ``NM_FAMILY_WORKERS`` (or ``workers=``) overrides
lane width without limit; ``0`` means unlimited, sized to the work.
The closed family tool allowlist is unchanged by this organ: the
department dispatcher is an owner-side surface and must never be
registered as a family-facing tool (see :data:`TOOL_SPEC`).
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

from . import locales as locales_mod
from . import roles as roles_mod
from .members import Household
from .policy import FAMILY_CAPABILITIES, family_policy
from .registry import FAMILY_TOOL_NAMES
from .safety import filter_for_role
from .store import sanitize_person_id

__all__ = [
    "DEPARTMENT",
    "SPECIALISTS",
    "SCOPES",
    "EXPORT_SCHEMA",
    "TOOL_SPEC",
    "DigestCache",
    "audit_digest",
    "department_tool_spec",
    "export_household",
    "family_health",
    "integrity_check",
    "keyed_parallel_map",
    "kid_safe_scan_many",
    "safety_config",
    "set_safety_config",
    "learned",
    "learning_stats",
    "locale_matrix",
    "main",
    "member_digests",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "run_department_action",
    "search_visible",
    "self_proof",
    "shared_board",
    "suppress_learning",
    "validate_export",
    "with_retry",
]

DEPARTMENT = "family"
_log = logging.getLogger(__name__)

#: The two scopes, kept apart in code (see module docstring).
SCOPES = ("owner-private", "group")

EXPORT_SCHEMA = 1

#: The corporation: sub-department -> (module, responsibility).
SPECIALISTS: dict[str, dict[str, str]] = {
    "roster": {"module": "nomorals.family.members",
               "responsibility": "household roster, bootstrap owner, "
                                 "add/revoke/role owner controls, "
                                 "last-owner protection"},
    "audit": {"module": "nomorals.family.members",
              "responsibility": "append-only audit log, owner-only "
                                "read, roster-derived authority"},
    "per-person-store": {"module": "nomorals.family.store",
                         "responsibility": "one directory per "
                                           "person, shared/private "
                                           "visibility on every "
                                           "read, profiles, atomic "
                                           "writes, root lock"},
    "roles": {"module": "nomorals.family.roles",
              "responsibility": "owner/adult/teen/child hierarchy + "
                                "permission sets in code"},
    "policy": {"module": "nomorals.family.policy",
               "responsibility": "closed capability allowlist, "
                                 "default-deny, fail-closed"},
    "tool-registry": {"module": "nomorals.family.registry",
                      "responsibility": "closed family tool "
                                        "allowlist dispatcher, "
                                        "claimed role never trusted"},
    "kid-safety": {"module": "nomorals.family.safety",
                   "responsibility": "household-owner-configured "
                                     "filter for owner-assigned "
                                     "child/teen roles: per-role "
                                     "off/mask/refuse, owner term "
                                     "add/remove over locale packs, "
                                     "entirely disable-able, "
                                     "adult/owner unchanged + flags, "
                                     "mode/source always reported"},
    "locales": {"module": "nomorals.family.locales",
                "responsibility": "N locale packs, Nigeria default, "
                                  "never a boundary"},
    "scope-pipeline": {"module": "nomorals.family.department",
                       "responsibility": "owner-private vs group vs "
                                         "visible-to-actor digests, "
                                         "shared board, visible "
                                         "search, kid-safe scans"},
    "digest-cache": {"module": "nomorals.family.department",
                     "responsibility": "counts-only stat+scope-keyed "
                                       "digest cache"},
    "export": {"module": "nomorals.family.department",
               "responsibility": "schema-versioned scope-labelled "
                                 "export + leak validator"},
    "integrity": {"module": "nomorals.family.department",
                  "responsibility": "roster/audit/per-person "
                                    "validation, corrupt-file "
                                    "quarantine repair, supervision"},
    "pipeline": {"module": "nomorals.family.department",
                 "responsibility": "parallel per-person lanes, "
                                   "per-key ordering, owner lane, "
                                   "backpressure by lane width, "
                                   "error isolation"},
    "corporation": {"module": "nomorals.family.department",
                    "responsibility": "metrics, health/status "
                                      "(counts only), recovery, "
                                      "learning/evolution without "
                                      "leaking, QA, standalone "
                                      "proof, docs"},
}

# ---------------------------------------------------------------------------
# Metrics + learning (counts/error-types only — privacy by construction)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_metrics: dict[str, dict[str, Any]] = {}
_suppressed: contextvars.ContextVar[int] = contextvars.ContextVar(
    "family_learning_suppressed", default=0)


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
            "latency_ms_total": 0.0, "latency_ms_max": 0.0})
        row["calls"] += 1
        if status in ("denied", "permission"):
            row["denied"] += 1
        else:
            row["success" if success else "failure"] += 1
        if latency_ms is not None:
            row["latency_ms_total"] += float(latency_ms)
            row["latency_ms_max"] = max(row["latency_ms_max"],
                                        float(latency_ms))


def record_outcome(action: str, success: bool, *,
                   count: int | None = None,
                   error_type: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> dict[str, Any]:
    """Record one family outcome: local metrics + shared learning.

    Privacy by construction: there is deliberately **no free-text
    detail parameter**. The shared-ledger detail is built here from
    ``count`` and ``error_type`` only, so no person id, item id,
    title, body or display name can enter department learning,
    metrics or health — ever. Success AND failure both teach, under
    their true label (``status="denied"`` is the access-path slice,
    never success or incompetence). Lazy optional import of the
    shared contract; fail-open — learning never breaks family work.
    """
    _count(action, success, latency_ms, status)
    if _suppressed.get():
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "suppressed": True}
    parts = []
    if count is not None:
        parts.append(f"count={int(count)}")
    if error_type:
        parts.append(f"errored: {error_type}")
    if status:
        parts.append(f"status={status}")
    detail = ", ".join(parts)
    try:
        from ..core.department_learning import record_outcome as _shared

        return _shared("family", action, success, detail=detail,
                       latency_ms=latency_ms, status=status)
    except Exception as exc:  # noqa: BLE001 — fail-open by contract
        _log.debug("family learning record unavailable: %s",
                   type(exc).__name__)
        return {"department": DEPARTMENT, "action": action,
                "recorded": False, "error_type": type(exc).__name__}


def learned(action: str, *,
            verdict: Callable[[Any], tuple[bool, int | None]]
            | None = None):
    """Decorator: one true-labelled, leak-free outcome per call.

    Nested department calls are suppressed. ``verdict`` maps a
    result to ``(success, count)`` for honest-partial surfaces.
    Exceptions record failure with the error *type* only (messages
    can carry person ids — they stay out) and re-raise unchanged;
    PermissionError/LookupError record the denied slice.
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
            except (PermissionError, LookupError) as exc:
                record_outcome(
                    action, False, status="denied",
                    error_type=type(exc).__name__,
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise
            except Exception as exc:
                record_outcome(
                    action, False, error_type=type(exc).__name__,
                    latency_ms=(time.perf_counter() - started) * 1000)
                raise
            success, count = verdict(result) if verdict else (True, None)
            record_outcome(
                action, success, count=count,
                latency_ms=(time.perf_counter() - started) * 1000)
            return result

        return wrapper

    return decorate


def metrics() -> dict[str, Any]:
    """Per-action counters with mean/max latency (counts only)."""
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

        shared = department_learning_stats("family")
        targets = [t for t in evolution_targets()
                   if isinstance(t, dict)
                   and t.get("department") == DEPARTMENT]
    except Exception as exc:  # noqa: BLE001 — honest absence
        shared = {"known": False, "error_type": type(exc).__name__}
    return {"department": DEPARTMENT, "shared": shared,
            "evolution_targets": targets, "local": metrics()}


# ---------------------------------------------------------------------------
# Pipeline lanes: profile-aware sizing, owner override, per-key ordering
# ---------------------------------------------------------------------------

def resolve_workers(workers: int | None = None, *,
                    items: int | None = None) -> int:
    """Lane width for parallel family work.

    Precedence: explicit ``workers`` > ``NM_FAMILY_WORKERS`` owner
    override > runtime-tune sizing envelope (profile-aware) > CPU
    count. ``0``/negative from the owner means unlimited — sized to
    the work itself. Capability is invariant: every profile runs
    the same digests/boards/searches; only width adapts.
    """
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get("NM_FAMILY_WORKERS") or "").strip()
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
    item immediately. Captured errors carry the error *type* only
    (messages can carry person ids).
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
                            "error_type": type(exc).__name__})
        return out
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="family-lane", work_kind="unknown") as pool:
        futures = [pool.submit(fn, item) for item in seq]
        out = []
        for fut in futures:  # input order, never completion order
            try:
                out.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                if not capture_errors:
                    raise
                out.append({"ok": False,
                            "error_type": type(exc).__name__})
        return out


def keyed_parallel_map(fn: Callable[[Any], Any], items: Iterable[Any],
                       key: Callable[[Any], Any], *,
                       workers: int | None = None,
                       capture_errors: bool = False,
                       owner: bool = False) -> list[Any]:
    """Parallel lanes with per-key FIFO ordering.

    Items sharing a key (one person, one household) run in
    submission order inside their key lane; different keys run
    concurrently, so no member waits behind another member's work
    and none starves — key lanes start oldest-first (aging by
    submission order). ``owner=True`` gives every key lane its own
    worker immediately. Results keep input order; captured errors
    carry the error type only.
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
                                "error_type": type(exc).__name__}))
        return out

    width = len(group_list) if owner else resolve_workers(
        workers, items=len(group_list))
    if width == 1 or len(group_list) == 1:
        grouped = [run_group(g) for g in group_list]
    else:
        with ThreadPoolExecutor(
                max_workers=width,
                thread_name_prefix="family-key-lane", work_kind="unknown") as pool:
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
# Scope resolution: authority is always the roster record
# ---------------------------------------------------------------------------

def _actor(household: Household, actor_id: str) -> tuple[str, str]:
    """(actor_id, roster role) for an ACTIVE member, or raise.

    The claimed role is never an input here: authority is exactly
    the roster record, and revoked/non-members are refused outright
    (the registry's rule, applied to every department surface).
    """
    pid = sanitize_person_id(actor_id)
    record = household.get_member(pid)
    if record is None or record.get("status") != "active":
        raise PermissionError("actor is not an active household member")
    return pid, roles_mod.validate_role(str(record.get("role", "")))


def _visible_items(household: Household, person_id: str,
                   actor_id: str, actor_role: str) -> list[Any]:
    """Items of ``person_id`` visible to the actor (store-enforced).

    The store applies visibility AND the household owner's safety
    config for the actor's role on read (refuse withholds, mask
    returns masked copies, off/adult/owner unchanged), exactly as
    the registry's item list applies it.
    """
    return household.store.list_items(
        person_id, requester_id=actor_id, requester_role=actor_role,
        requester_revoked=False,
        owner_revoked=household.is_revoked(person_id))


class DigestCache:
    """Counts-only digest cache, stat-keyed and scope-keyed.

    A cached digest is valid only while the person's ``items.json``
    and the roster ``members.json`` stats are unchanged (changed
    bytes always recompute), and the cache key carries the actor
    and their roster role — an owner's digest (which counts private
    items) can never serve a peer, and a peer's digest can never
    serve the owner. Values are counts only; no titles or bodies
    are ever cached. In-memory only: nothing private is persisted
    by this organ.
    """

    def __init__(self) -> None:
        self._entries: dict[tuple[Any, ...], dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _stat(path: Path) -> tuple[int, int]:
        try:
            st = path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return (0, 0)

    def key(self, household: Household, person_id: str,
            actor_id: str, actor_role: str) -> tuple[Any, ...]:
        return (str(household.root), person_id, actor_id, actor_role,
                self._stat(household.root / "members.json"),
                # The owner's safety config decides what a child/teen
                # actor counts; a config change must not serve a
                # digest computed under the old config.
                self._stat(household.root / "safety.json"),
                self._stat(household.store.person_dir(person_id)
                           / "items.json"))

    def get(self, key: tuple[Any, ...]) -> dict[str, Any] | None:
        with self._lock:
            value = self._entries.get(key)
            if value is None:
                self.misses += 1
                return None
            self.hits += 1
            return dict(value)

    def put(self, key: tuple[Any, ...], value: dict[str, Any]) -> None:
        with self._lock:
            self._entries[key] = dict(value)

    def stats(self) -> dict[str, Any]:
        """Cache status (counts only)."""
        with self._lock:
            return {"entries": len(self._entries), "hits": self.hits,
                    "misses": self.misses}


def _digest_one(household: Household, member: dict[str, Any],
                actor_id: str, actor_role: str,
                cache: DigestCache | None) -> dict[str, Any]:
    person_id = str(member["person_id"])
    key = cache.key(household, person_id, actor_id, actor_role) \
        if cache is not None else None
    if cache is not None and key is not None:
        cached = cache.get(key)
        if cached is not None:
            return {**cached, "cache_hit": True}
    items = _visible_items(household, person_id, actor_id, actor_role)
    by_visibility: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    kid_safe = 0
    for it in items:
        by_visibility[it.visibility] = \
            by_visibility.get(it.visibility, 0) + 1
        by_kind[it.kind] = by_kind.get(it.kind, 0) + 1
        kid_safe += 1 if it.kid_safe else 0
    digest = {
        "ok": True,
        "person_id": person_id,
        "role": member.get("role"),
        "status": member.get("status"),
        "visible_items": len(items),
        "by_visibility": by_visibility,
        "by_kind": by_kind,
        "kid_safe_items": kid_safe,
        "cache_hit": False,
    }
    if cache is not None and key is not None:
        cache.put(key, digest)
    return digest


def member_digests(household: Household, actor_id: str, *,
                   workers: int | None = None, owner: bool = False,
                   cache: DigestCache | None = None,
                   ) -> dict[str, Any]:
    """Per-member item-count digests, visible-to-actor scope.

    Counts only — never titles or bodies. What each digest counts
    is exactly what the actor may see: the owner counts everything
    (including revoked members, flagged by status); a peer counts
    their own private items plus everyone else's shared items, and
    revoked members do not appear at all; a child counts only
    safety-config-visible items. Per-person lanes run concurrently with
    per-person error isolation (one corrupt person file yields an
    error-type slot, never a sunk household digest).
    """
    actor, role = _actor(household, actor_id)
    started = time.perf_counter()
    members = household.list_members(
        actor_role=role, include_revoked=(role == roles_mod.OWNER))
    with suppress_learning():
        results = parallel_map(
            lambda m: _digest_one(household, m, actor, role, cache),
            members, workers=workers, owner=owner, capture_errors=True)
    failed = sum(1 for r in results
                 if isinstance(r, dict) and r.get("ok") is False)
    elapsed = time.perf_counter() - started
    record_outcome("member_digests", failed == 0, count=len(members),
                   latency_ms=elapsed * 1000)
    return {"scope": "owner-private" if role == roles_mod.OWNER
            else "visible-to-actor",
            "actor_role": role, "members": len(members),
            "failed": failed, "digests": results,
            "cache": cache.stats() if cache is not None else None,
            "workers": len(members) if owner and members else
            resolve_workers(workers, items=len(members) or None),
            "elapsed_s": round(elapsed, 4)}


def shared_board(household: Household, actor_id: str, *,
                 workers: int | None = None,
                 owner: bool = False) -> dict[str, Any]:
    """The group board: shared items only, for any active member.

    Group scope by construction: items come through the store's
    visibility enforcement and are then re-filtered to
    ``visibility == "shared"``, so private items cannot ride the
    board even when the actor is the owner. Child/teen actors
    receive flagged shared content only as the household owner's
    safety config allows (refuse withholds, mask masks, off
    passes). Revoked members' items never
    appear. Sorted by creation, then owner, then id.
    """
    actor, role = _actor(household, actor_id)
    started = time.perf_counter()
    members = household.list_members(actor_role=role)

    def one(member: dict[str, Any]) -> list[dict[str, Any]]:
        items = _visible_items(household, str(member["person_id"]),
                               actor, role)
        return [it.to_dict() for it in items
                if it.visibility == "shared"]

    with suppress_learning():
        per_person = parallel_map(one, members, workers=workers,
                                  owner=owner, capture_errors=True)
    board: list[dict[str, Any]] = []
    failed = 0
    for chunk in per_person:
        if isinstance(chunk, list):
            board.extend(chunk)
        else:
            failed += 1
    board.sort(key=lambda it: (it.get("created_ts") or 0,
                               it.get("owner_id") or "",
                               it.get("id") or ""))
    elapsed = time.perf_counter() - started
    record_outcome("shared_board", failed == 0, count=len(board),
                   latency_ms=elapsed * 1000)
    return {"scope": "group", "actor_role": role,
            "count": len(board), "failed": failed, "items": board,
            "workers": len(members) if owner and members else
            resolve_workers(workers, items=len(members) or None),
            "elapsed_s": round(elapsed, 4)}


def search_visible(household: Household, actor_id: str, query: str, *,
                   scope: str = "visible",
                   workers: int | None = None,
                   owner: bool = False) -> dict[str, Any]:
    """Search items the actor may see — nothing else exists here.

    ``scope="visible"`` searches exactly the actor's visible set;
    ``scope="group"`` narrows to shared items only (even for the
    owner). Matching is substring over title/body/kind, but results
    carry metadata + title only (no bodies — minimisation). A peer
    searching a private title finds nothing: the item is not in
    their visible set, so it cannot match.
    """
    if scope not in ("visible", "group"):
        raise ValueError(f"unknown search scope {scope!r}")
    actor, role = _actor(household, actor_id)
    started = time.perf_counter()
    needle = (query or "").strip().lower()
    members = household.list_members(
        actor_role=role,
        include_revoked=(role == roles_mod.OWNER
                         and scope == "visible"))

    def one(member: dict[str, Any]) -> list[dict[str, Any]]:
        person_id = str(member["person_id"])
        items = _visible_items(household, person_id, actor, role)
        hits = []
        for it in items:
            if scope == "group" and it.visibility != "shared":
                continue
            hay = f"{it.title}\n{it.body}\n{it.kind}".lower()
            if needle and needle not in hay:
                continue
            hits.append({"person_id": person_id, "item_id": it.id,
                         "kind": it.kind, "title": it.title,
                         "visibility": it.visibility,
                         "kid_safe": it.kid_safe})
        return hits

    with suppress_learning():
        per_person = parallel_map(one, members, workers=workers,
                                  owner=owner, capture_errors=True)
    hits: list[dict[str, Any]] = []
    failed = 0
    for chunk in per_person:
        if isinstance(chunk, list):
            hits.extend(chunk)
        else:
            failed += 1
    hits.sort(key=lambda h: (h["person_id"], h["item_id"]))
    elapsed = time.perf_counter() - started
    record_outcome("search_visible", failed == 0, count=len(hits),
                   latency_ms=elapsed * 1000)
    return {"scope": "group" if scope == "group" else
            ("owner-private" if role == roles_mod.OWNER
             else "visible-to-actor"),
            "actor_role": role, "count": len(hits),
            "failed": failed, "hits": hits,
            "elapsed_s": round(elapsed, 4)}


def kid_safe_scan_many(texts: Iterable[str], *, role: str,
                       locale: str = "ng",
                       workers: int | None = None,
                       owner: bool = False,
                       household: Household | None = None,
                       config: dict[str, Any] | None = None,
                       ) -> dict[str, Any]:
    """Safety scan of many texts in parallel lanes.

    Runs under ``config`` if given, else the ``household`` owner's
    saved safety config, else the shipped default for
    owner-assigned child/teen roles. Each result (and the summary)
    reports the effective mode/enabled/config source — a household
    whose owner disabled filtering passes child/teen text unchanged.
    Learning records counts only, never the texts.
    """
    from .safety import default_safety_config, normalize_safety_config

    checked_role = roles_mod.validate_role(role)
    if config is not None:
        cfg = normalize_safety_config(config)
    elif household is not None:
        cfg = household.store.get_safety_config()
    else:
        cfg = default_safety_config()
    seq = [str(t) for t in texts]
    started = time.perf_counter()
    with suppress_learning():
        results = parallel_map(
            lambda t: dict(filter_for_role(t, checked_role, locale, cfg)),
            seq, workers=workers, owner=owner, capture_errors=True)
    refused = sum(1 for r in results
                  if isinstance(r, dict) and r.get("allowed") is False)
    failed = sum(1 for r in results
                 if isinstance(r, dict) and r.get("ok") is False)
    elapsed = time.perf_counter() - started
    record_outcome("kid_safe_scan_many", failed == 0, count=len(seq),
                   latency_ms=elapsed * 1000)
    return {"role": checked_role, "locale": locale,
            "enabled": bool(cfg["enabled"]),
            "config_source": cfg["source"],
            "count": len(seq), "refused": refused, "failed": failed,
            "results": results,
            "workers": len(seq) if owner and seq else
            resolve_workers(workers, items=len(seq) or None),
            "elapsed_s": round(elapsed, 4)}


def safety_config(household: Household, actor_id: str) -> dict[str, Any]:
    """Read the household owner's safety config (owner-only).

    Authority is the roster record via ``Household.get_safety_config``;
    a non-owner actor is refused. The config carries its provenance
    (``source``): shipped default vs owner-configured.
    """
    actor, role = _actor(household, actor_id)
    cfg = household.get_safety_config(actor_id=actor, actor_role=role)
    record_outcome("safety_config", True, count=1)
    return {"scope": "owner-private", "safety": cfg}


def set_safety_config(household: Household, actor_id: str,
                      **changes: Any) -> dict[str, Any]:
    """Change the household owner's safety config (owner-only, audited).

    ``changes`` are ``Household.set_safety_config`` fields:
    ``enabled`` (False turns filtering entirely off for this
    household), ``child_mode``/``teen_mode`` (off|mask|refuse),
    ``extra_terms``/``removed_terms`` (replace), ``add_terms``/
    ``remove_terms`` (adjust). Unknown fields refuse cleanly.
    """
    actor, role = _actor(household, actor_id)
    allowed = {"enabled", "child_mode", "teen_mode", "extra_terms",
               "removed_terms", "add_terms", "remove_terms"}
    unknown = sorted(set(changes) - allowed)
    if unknown:
        raise ValueError(f"unknown safety config change(s) {unknown}")
    cfg = household.set_safety_config(
        actor_id=actor, actor_role=role, **changes)
    record_outcome("set_safety_config", True, count=1)
    return {"scope": "owner-private", "safety": cfg}


def locale_matrix() -> dict[str, Any]:
    """Every locale pack as plain data (packs are data, never gates)."""
    packs = {}
    for code in locales_mod.list_locale_packs():
        pack = locales_mod.get_locale_pack(code)
        packs[code] = {
            "country": pack.get("country"),
            "default_city": pack.get("default_city"),
            "timezone": pack.get("timezone"),
            "languages": pack.get("languages"),
            "currency": pack.get("currency"),
            "extra_blocked_terms": len(
                pack.get("extra_blocked_terms") or ()),
        }
    return {"default": locales_mod.DEFAULT_LOCALE, "packs": packs,
            "count": len(packs)}


def audit_digest(household: Household, actor_id: str) -> dict[str, Any]:
    """Owner-private audit digest: counts by action, nothing else.

    Authority is the roster record (via ``Household.audit_log``);
    a non-owner actor is refused and the refusal records as the
    denied slice. The digest carries no actor/target ids — the
    owner reads the full log through the specialist surface.
    """
    actor, role = _actor(household, actor_id)
    started = time.perf_counter()
    try:
        entries = household.audit_log(actor_role=role, actor_id=actor)
    except PermissionError:
        record_outcome("audit_digest", False, status="denied",
                       error_type="PermissionError",
                       latency_ms=(time.perf_counter() - started) * 1000)
        raise
    by_action: dict[str, int] = {}
    for entry in entries:
        action = str(entry.get("action") or "")
        by_action[action] = by_action.get(action, 0) + 1
    record_outcome("audit_digest", True, count=len(entries),
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {"scope": "owner-private", "entries": len(entries),
            "by_action": by_action,
            "last_ts": max((float(e.get("ts") or 0) for e in entries),
                           default=None)}


# ---------------------------------------------------------------------------
# Export (scope-labelled, leak-validated) + integrity supervision
# ---------------------------------------------------------------------------

def export_household(household: Household, actor_id: str, *,
                     scope: str = "group",
                     workers: int | None = None,
                     owner: bool = False) -> dict[str, Any]:
    """Schema-versioned, scope-labelled household export.

    ``scope="group"`` (any active member): active roster
    (id/display/role/locale) + shared items only — the export a
    group surface may carry. ``scope="owner-private"`` (owner
    only): every member including revoked, every item, and the
    audit entries — the owner's own backup/audit artifact. The
    payload is validated before it returns; a group export
    containing a private item cannot be produced.
    """
    if scope not in SCOPES:
        raise ValueError(f"unknown export scope {scope!r}")
    actor, role = _actor(household, actor_id)
    started = time.perf_counter()
    if scope == "owner-private" and role != roles_mod.OWNER:
        record_outcome("export_household", False, status="denied",
                       error_type="PermissionError")
        raise PermissionError(
            "owner-private export is owner-only")
    members = household.list_members(
        actor_role=role, include_revoked=(scope == "owner-private"))

    def one(member: dict[str, Any]) -> list[dict[str, Any]]:
        person_id = str(member["person_id"])
        items = _visible_items(household, person_id, actor, role)
        if scope == "group":
            items = [it for it in items if it.visibility == "shared"]
        return [it.to_dict() for it in items]

    with suppress_learning():
        per_person = parallel_map(one, members, workers=workers,
                                  owner=owner, capture_errors=True)
    items: list[dict[str, Any]] = []
    failed = 0
    for chunk in per_person:
        if isinstance(chunk, list):
            items.extend(chunk)
        else:
            failed += 1
    payload: dict[str, Any] = {
        "schema": EXPORT_SCHEMA,
        "department": DEPARTMENT,
        "scope": scope,
        "exported_at": time.time(),
        "members": [{
            "person_id": m.get("person_id"),
            "display_name": m.get("display_name"),
            "role": m.get("role"),
            "locale": m.get("locale"),
            "status": m.get("status"),
        } for m in members],
        "items": items,
    }
    if scope == "owner-private":
        payload["audit"] = household.audit_log(
            actor_role=role, actor_id=actor)
    verdict = validate_export(payload)
    if not verdict["ok"]:
        record_outcome("export_household", False, count=len(items),
                       error_type="ExportValidationError")
        raise ValueError(
            f"export failed leak validation: {verdict['problems']}")
    record_outcome("export_household", failed == 0, count=len(items),
                   latency_ms=(time.perf_counter() - started) * 1000)
    return {**payload, "failed": failed, "validation": verdict}


def validate_export(payload: Any) -> dict[str, Any]:
    """Validate an export payload, above all for scope leaks.

    A ``group`` export containing any private item, a revoked
    member, or audit entries is invalid — that is the leak this
    validator exists to catch, wherever the payload came from.
    """
    problems: list[str] = []
    if not isinstance(payload, dict):
        return {"ok": False, "problems": ["payload is not an object"]}
    if payload.get("schema") != EXPORT_SCHEMA:
        problems.append(f"schema {payload.get('schema')!r} != "
                        f"{EXPORT_SCHEMA}")
    scope = payload.get("scope")
    if scope not in SCOPES:
        problems.append(f"unknown scope {scope!r}")
    members = payload.get("members")
    items = payload.get("items")
    if not isinstance(members, list):
        problems.append("members is not a list")
        members = []
    if not isinstance(items, list):
        problems.append("items is not a list")
        items = []
    if scope == "group":
        private = [it for it in items if isinstance(it, dict)
                   and it.get("visibility") != "shared"]
        if private:
            problems.append(
                f"group export leaks {len(private)} private item(s)")
        revoked = [m for m in members if isinstance(m, dict)
                   and m.get("status") == "revoked"]
        if revoked:
            problems.append(
                f"group export carries {len(revoked)} revoked member(s)")
        if payload.get("audit"):
            problems.append("group export carries audit entries")
    return {"ok": not problems, "scope": scope,
            "members": len(members), "items": len(items),
            "problems": problems}


def integrity_check(root: str | Path | Household, *,
                    repair: bool = False) -> dict[str, Any]:
    """Household integrity supervision (owner-private report).

    Validates the roster (parse, roles, statuses, at least one
    active owner), the audit log (parse per line), and every
    per-person directory (items parse + owner match, profile
    parse, orphan/missing directories) on parallel lanes. The
    report carries counts and issue kinds with person ids — it is
    an owner-facing artifact; learning records counts only.
    ``repair=True`` quarantines corrupt per-person files beside
    themselves (evidence preserved, household keeps running); the
    roster and audit log are never quarantined or rewritten.
    """
    household = root if isinstance(root, Household) else None
    base = household.root if household is not None else Path(root)
    started = time.perf_counter()
    issues: list[dict[str, Any]] = []

    def issue(kind: str, person_id: str = "") -> None:
        issues.append({"kind": kind, "person_id": person_id})

    members: dict[str, Any] = {}
    members_path = base / "members.json"
    if members_path.is_file():
        try:
            raw = json.loads(members_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                issue("roster-not-object")
            else:
                members = raw
        except Exception:  # noqa: BLE001 — named, counted
            issue("roster-corrupt")
    owners = 0
    for pid, record in members.items():
        if not isinstance(record, dict):
            issue("member-not-object", str(pid))
            continue
        try:
            role = roles_mod.validate_role(str(record.get("role", "")))
        except ValueError:
            issue("member-bad-role", str(pid))
            continue
        if record.get("status") not in ("active", "revoked"):
            issue("member-bad-status", str(pid))
        if role == roles_mod.OWNER and record.get("status") == "active":
            owners += 1
    if members and owners == 0:
        issue("no-active-owner")

    audit_entries = 0
    audit_path = base / "audit.jsonl"
    if audit_path.is_file():
        for line in audit_path.read_text(
                encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                json.loads(line)
                audit_entries += 1
            except Exception:  # noqa: BLE001
                issue("audit-line-corrupt")

    safety_path = base / "safety.json"
    if safety_path.is_file():
        try:
            from .safety import normalize_safety_config
            normalize_safety_config(
                json.loads(safety_path.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001 — named, counted
            issue("safety-config-corrupt")

    person_dirs = []
    if base.is_dir():
        person_dirs = sorted(
            p.name for p in base.iterdir() if p.is_dir())
    for pid in person_dirs:
        if pid not in members:
            issue("orphan-person-dir", pid)
    for pid, record in members.items():
        if isinstance(record, dict) \
                and record.get("status") == "active" \
                and pid not in person_dirs:
            issue("missing-person-dir", str(pid))

    quarantined: list[str] = []

    def check_person(pid: str) -> dict[str, Any]:
        found: list[dict[str, Any]] = []
        items_count = 0
        for name in ("items.json", "profile.json"):
            path = base / pid / name
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                found.append({"kind": f"{name}-corrupt",
                              "person_id": pid})
                if repair:
                    quarantine = path.with_name(
                        f"{name}.corrupt-{int(time.time())}")
                    try:
                        with_retry(lambda: os.replace(path, quarantine))
                        quarantined.append(f"{pid}/{quarantine.name}")
                    except OSError:
                        found.append({"kind": "quarantine-failed",
                                      "person_id": pid})
                continue
            if name == "items.json":
                if not isinstance(data, list):
                    found.append({"kind": "items-not-list",
                                  "person_id": pid})
                    continue
                items_count = len(data)
                for row in data:
                    if not isinstance(row, dict) or \
                            str(row.get("owner_id")) != pid:
                        found.append({"kind": "item-owner-mismatch",
                                      "person_id": pid})
                        break
        return {"person_id": pid, "items": items_count,
                "issues": found}

    with suppress_learning():
        per_person = parallel_map(check_person, person_dirs,
                                  capture_errors=True)
    total_items = 0
    for chunk in per_person:
        if isinstance(chunk, dict) and chunk.get("ok") is not False:
            total_items += int(chunk.get("items") or 0)
            issues.extend(chunk.get("issues") or [])
        else:
            issue("person-check-failed")
    elapsed = time.perf_counter() - started
    record_outcome("integrity_check", not issues, count=len(issues),
                   latency_ms=elapsed * 1000)
    return {"scope": "owner-private", "ok": not issues,
            "members": len(members), "active_owners": owners,
            "person_dirs": len(person_dirs), "items": total_items,
            "audit_entries": audit_entries, "issues": issues,
            "quarantined": quarantined,
            "elapsed_s": round(elapsed, 4)}


# ---------------------------------------------------------------------------
# Health / status / QA
# ---------------------------------------------------------------------------

def family_health(household: Household | None = None) -> dict[str, Any]:
    """Department health: counts only, never names or items.

    Without a household, reports the corporation surface (tools,
    policy, roles, locales, lanes, metrics, learning) and creates
    no state. With one, adds roster counts by role/status.
    """
    report: dict[str, Any] = {
        "department": DEPARTMENT,
        "status": "ok",
        "specialists": SPECIALISTS,
        "scopes": list(SCOPES),
        "tools": list(FAMILY_TOOL_NAMES),
        "policy": family_policy(),
        "capabilities": sorted(FAMILY_CAPABILITIES),
        "roles": {role: sorted(perms)
                  for role, perms in roles_mod.PERMISSIONS.items()},
        "locales": locale_matrix(),
        "metrics": metrics(),
        "learning": learning_stats().get("shared", {}),
        "lanes": {"workers": resolve_workers(),
                  "owner_override_env": "NM_FAMILY_WORKERS",
                  "owner_lane": "per-person lanes; owner=True gets "
                                "a lane per person immediately, "
                                "per-key FIFO, no slow queues "
                                "between members"},
        "privacy": "learning/metrics/health carry counts and error "
                   "types only; group scope is shared-items only; "
                   "owner-private scope is roster-owner only",
    }
    if household is not None:
        try:
            members = household.list_members(
                actor_role=roles_mod.OWNER, include_revoked=True)
            by_role: dict[str, int] = {}
            by_status: dict[str, int] = {}
            for m in members:
                by_role[str(m.get("role"))] = \
                    by_role.get(str(m.get("role")), 0) + 1
                by_status[str(m.get("status"))] = \
                    by_status.get(str(m.get("status")), 0) + 1
            report["household"] = {"members": len(members),
                                   "by_role": by_role,
                                   "by_status": by_status}
            cfg = household.store.get_safety_config()
            report["household"]["safety"] = {
                "enabled": bool(cfg["enabled"]),
                "child_mode": cfg["child_mode"],
                "teen_mode": cfg["teen_mode"],
                "config_source": cfg["source"],
                "extra_terms": len(cfg["extra_terms"]),
                "removed_terms": len(cfg["removed_terms"]),
            }
        except Exception as exc:  # noqa: BLE001 — health never raises
            report["status"] = "degraded"
            report["household_error_type"] = type(exc).__name__
    return report


def _demo_household(root: Path, *, members: int = 8,
                    items_per: int = 6) -> Household:
    """A temp household: owner + adults + teen + child, mixed items."""
    from .registry import family_registry

    household = Household(root)
    household.add_person(actor_id="owner1", actor_role="owner",
                         person_id="owner1", display_name="Owner",
                         role="owner")
    roster = [("adult1", "adult"), ("teen1", "teen"),
              ("kid1", "child")]
    roster += [(f"adult{i}", "adult") for i in range(2, members - 2)]
    for pid, role in roster[:max(0, members - 1)]:
        household.add_person(actor_id="owner1", actor_role="owner",
                             person_id=pid, display_name=pid.title(),
                             role=role)
    reg = family_registry(root)
    for member in household.list_members(actor_role="owner"):
        pid, role = member["person_id"], member["role"]
        for i in range(items_per):
            reg.call("family_item_put", actor_id=pid, actor_role=role,
                     person_id=pid, item_id=f"{pid}-item{i}",
                     kind="note",
                     title=f"{pid} {'shared' if i % 2 else 'private'} "
                           f"note {i}",
                     body=f"body {i} for {pid}",
                     visibility="shared" if i % 2 else "private")
    return household


def qa_self_check() -> dict[str, Any]:
    """QA gate: scope isolation itself, plus lanes/cache/export/
    integrity/learning-privacy. Runs in a temp household."""
    from .registry import family_registry

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "fam"
        household = _demo_household(root, members=5, items_per=4)
        reg = family_registry(root)
        # Peer-private denied, both directions; shared readable.
        try:
            reg.call("family_item_get", actor_id="adult1",
                     actor_role="adult", person_id="owner1",
                     item_id="owner1-item0")
            check("peer-private-denied", False, "private item leaked")
        except PermissionError:
            check("peer-private-denied", True)
        shared = reg.call("family_item_get", actor_id="adult1",
                          actor_role="adult", person_id="owner1",
                          item_id="owner1-item1")
        check("peer-shared-readable",
              shared["visibility"] == "shared")
        # Claimed role gains nothing.
        try:
            reg.call("family_audit_list", actor_id="adult1",
                     actor_role="owner")
            check("claimed-role-ignored", False, "audit leaked")
        except PermissionError:
            check("claimed-role-ignored", True)
        # Group board: shared only, even for the owner.
        board = shared_board(household, "owner1")
        check("group-board-private-free",
              board["count"] > 0 and all(
                  it["visibility"] == "shared"
                  for it in board["items"]))
        # Peer search cannot find a private title; owner can.
        peer_hits = search_visible(household, "adult1",
                                   "owner1 private note")
        owner_hits = search_visible(household, "owner1",
                                    "owner1 private note")
        check("search-scope-isolation",
              peer_hits["count"] == 0 and owner_hits["count"] >= 1)
        group_hits = search_visible(household, "owner1", "private",
                                    scope="group")
        check("group-search-private-free", group_hits["count"] == 0)
        # Digests: peer counts differ from owner counts (private
        # items are invisible to the peer), counts only.
        cache = DigestCache()
        owner_digest = member_digests(household, "owner1", cache=cache)
        peer_digest = member_digests(household, "adult1", cache=cache)
        owner_total = sum(d["visible_items"]
                          for d in owner_digest["digests"])
        peer_total = sum(d["visible_items"]
                         for d in peer_digest["digests"])
        check("digest-scope-counts", owner_total > peer_total > 0,
              f"owner={owner_total} peer={peer_total}")
        again = member_digests(household, "owner1", cache=cache)
        check("digest-cache-hit",
              all(d.get("cache_hit") for d in again["digests"]))
        # Default config: flagged shared item withheld from child.
        reg.call("family_item_put", actor_id="adult1",
                 actor_role="adult", person_id="adult1",
                 item_id="adult1-flagged", kind="note",
                 title="casino night", body="betting talk",
                 visibility="shared")
        kid_board = shared_board(household, "kid1")
        check("child-board-kid-safe",
              all(it["id"] != "adult1-flagged"
                  for it in kid_board["items"]))
        scan = kid_safe_scan_many(["hello", "casino night"],
                                  role="child")
        check("kid-scan-refuses", scan["refused"] == 1)
        # Teen read: shared flagged content arrives masked, not raw.
        teen_board = shared_board(household, "teen1")
        flagged = [it for it in teen_board["items"]
                   if it["id"] == "adult1-flagged"]
        check("teen-board-masked",
              len(flagged) == 1 and "casino" not in flagged[0]["title"]
              and "***" in flagged[0]["title"])
        # Owner turns filtering entirely off: the same child now
        # receives the flagged shared item and kid_check passes —
        # no imposed filtering survives the owner's off switch.
        household.set_safety_config(actor_id="owner1",
                                    actor_role="owner", enabled=False)
        kid_board_off = shared_board(household, "kid1")
        check("owner-safety-off-switch",
              any(it["id"] == "adult1-flagged"
                  for it in kid_board_off["items"])
              and reg.call("family_kid_check", text="casino night",
                           role="child")["allowed"] is True)
        household.set_safety_config(actor_id="owner1",
                                    actor_role="owner", enabled=True)
        # Export scopes + leak validator.
        group_export = export_household(household, "adult1",
                                        scope="group")
        check("group-export-clean",
              validate_export(group_export)["ok"]
              and all(it["visibility"] == "shared"
                      for it in group_export["items"])
              and "audit" not in group_export)
        try:
            export_household(household, "adult1",
                             scope="owner-private")
            check("owner-export-owner-only", False, "export leaked")
        except PermissionError:
            check("owner-export-owner-only", True)
        planted = json.loads(json.dumps(group_export))
        planted["items"].append({"id": "x", "owner_id": "owner1",
                                 "visibility": "private"})
        check("export-leak-caught",
              not validate_export(planted)["ok"])
        # Revoked cut: immediate, and invisible to peers.
        household.revoke_person(actor_id="owner1", actor_role="owner",
                                person_id="teen1", reason="qa")
        try:
            member_digests(household, "teen1")
            check("revoked-actor-refused", False, "revoked read state")
        except PermissionError:
            check("revoked-actor-refused", True)
        peer_after = member_digests(household, "adult1")
        check("revoked-invisible-to-peer",
              all(d["person_id"] != "teen1"
                  for d in peer_after["digests"]))
        # Integrity + corrupt quarantine repair.
        integrity = integrity_check(household)
        check("integrity-clean", integrity["ok"],
              str(integrity["issues"][:2]))
        victim = root / "adult1" / "items.json"
        victim.write_text("{corrupt", encoding="utf-8")
        broken = integrity_check(household)
        repaired = integrity_check(household, repair=True)
        check("integrity-quarantine",
              not broken["ok"] and bool(repaired["quarantined"])
              and any(p.name.startswith("items.json.corrupt-")
                      for p in (root / "adult1").iterdir()))
        # Audit digest owner-only, counts only.
        digest = audit_digest(household, "owner1")
        check("audit-digest-counts", digest["entries"] > 0
              and "person_add" in digest["by_action"])
    ordered = parallel_map(lambda n: n * n, range(50), workers=8)
    check("lanes-ordered", ordered == [n * n for n in range(50)])
    captured = parallel_map(lambda n: 1 // n, [1, 0, 2], workers=3,
                            capture_errors=True)
    check("lanes-error-isolated",
          captured[0] == 1 and captured[1].get("ok") is False
          and "error" not in captured[1])  # type only, no message
    check("owner-unlimited-lanes", resolve_workers(0, items=500) >= 500)
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise OSError("transient")
        return "landed"

    check("retry-backoff",
          with_retry(flaky, attempts=3, backoff_s=0.001) == "landed")
    outcome = record_outcome("qa_self_check", True, count=1)
    detail = str(outcome.get("detail") or "")
    check("learning-wired-clean",
          isinstance(outcome, dict)
          and "owner1" not in detail and "adult1" not in detail)
    record_outcome("qa_self_check_probe", False, count=1,
                   error_type="ProbeError")
    check("learning-failure-labelled",
          metrics()["actions"]["qa_self_check_probe"]["failure"] >= 1)
    record_outcome("qa_self_check_probe", False, status="denied",
                   error_type="PermissionError")
    check("learning-denied-slice",
          metrics()["actions"]["qa_self_check_probe"]["denied"] >= 1)
    return {"department": DEPARTMENT,
            "ok": all(c["ok"] for c in checks), "checks": checks}


# ---------------------------------------------------------------------------
# Standalone proof
# ---------------------------------------------------------------------------

def self_proof(*, members: int = 24, items_per: int = 12,
               ) -> dict[str, Any]:
    """Standalone proof in an isolated temp household.

    Build a household → owner digests serially (per-person loop) vs
    parallel lanes (same counts, timed) → group board (private-free)
    → peer/owner search isolation → exports both scopes → integrity
    → QA. Raises on any failed step; prints counts only.
    """
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="nm-family-proof-") as tmp:
        root = Path(tmp) / "fam"
        household = _demo_household(root, members=members,
                                    items_per=items_per)
        roster = household.list_members(actor_role="owner")
        resolve_workers(items=len(roster))  # warm lane sizing
        t0 = time.perf_counter()
        serial_counts = {}
        for member in roster:
            items = _visible_items(household, member["person_id"],
                                   "owner1", "owner")
            serial_counts[member["person_id"]] = len(items)
        serial_s = time.perf_counter() - t0
        digests = member_digests(household, "owner1",
                                 cache=DigestCache())
        assert digests["failed"] == 0, f"digests failed: {digests}"
        parallel_counts = {d["person_id"]: d["visible_items"]
                           for d in digests["digests"]}
        assert serial_counts == parallel_counts, \
            "parallel digests differ from serial"
        board = shared_board(household, "adult1")
        assert board["count"] > 0 and all(
            it["visibility"] == "shared" for it in board["items"])
        peer_hits = search_visible(household, "adult1",
                                   "owner1 private note")
        assert peer_hits["count"] == 0, "peer search leaked private"
        group_export = export_household(household, "adult1",
                                        scope="group")
        owner_export = export_household(household, "owner1",
                                        scope="owner-private")
        assert validate_export(group_export)["ok"]
        assert len(owner_export["items"]) > len(group_export["items"])
        integrity = integrity_check(household)
        assert integrity["ok"], f"integrity failed: {integrity}"
        qa = qa_self_check()
        assert qa["ok"], f"qa failed: {qa}"
        result = {
            "department": DEPARTMENT, "ok": True,
            "members": len(roster),
            "items_total": sum(serial_counts.values()),
            "digest_workers": digests["workers"],
            "group_board_items": board["count"],
            "group_export_items": len(group_export["items"]),
            "owner_export_items": len(owner_export["items"]),
            "peer_private_hits": peer_hits["count"],
            "speed": {
                "serial_digest_s": round(serial_s, 4),
                "parallel_digest_s": digests["elapsed_s"],
                "digest_speedup": round(
                    serial_s / digests["elapsed_s"], 2)
                if digests["elapsed_s"] else None,
                "digest_counts_equal":
                    serial_counts == parallel_counts,
                "note": "per-person lanes parallelise household "
                        "reads; on a CPU-starved box small "
                        "households can tie serial — measured, not "
                        "asserted. No member waits behind another "
                        "member either way.",
            },
            "qa": qa,
            "health_status": family_health(household)["status"],
            "elapsed_s": round(time.perf_counter() - started, 3),
        }
    record_outcome("standalone_proof", True, count=1,
                   latency_ms=(time.perf_counter() - started) * 1000)
    return result


# ---------------------------------------------------------------------------
# Tool surface (coordinator wiring spec + ready dispatcher)
# ---------------------------------------------------------------------------

#: The department tool surface for coordinator wiring. The closed
#: family allowlist (registry.FAMILY_TOOL_NAMES + policy
#: FAMILY_CAPABILITIES) is UNCHANGED: these department actions are
#: owner-side corporation surfaces and must never be registered as
#: family-facing tools or given family capabilities — a family agent
#: reaching them would break the isolation contract. The
#: coordinator wires them on the owner side only (or not at all);
#: ``run_department_action`` is the ready dispatcher behind them and
#: every scoped action still resolves authority from the roster.
TOOL_SPEC: dict[str, Any] = {
    "tool": "family_department (owner-side only)",
    "existing_surface": "registry.family_registry closed allowlist "
                        "(FAMILY_TOOL_NAMES, unchanged)",
    "warning": "never add department actions to FAMILY_TOOL_NAMES "
               "or FAMILY_CAPABILITIES; never expose to a "
               "family-facing agent",
    "department_actions": {
        "health": "family_health(household?) — counts-only health",
        "qa": "qa_self_check() — isolation + corporation QA gate",
        "metrics": "metrics() — per-action counters (counts only)",
        "learning": "learning_stats() — shared stats + evolution "
                    "targets + local (counts only)",
        "specialists": "SPECIALISTS registry",
        "member_digests": "member_digests(household, actor_id) — "
                          "visible-to-actor counts, per-person lanes",
        "shared_board": "shared_board(household, actor_id) — group "
                        "scope, shared items only",
        "search_visible": "search_visible(household, actor_id, "
                          "query, scope?) — visible/group search",
        "kid_safe_scan_many": "kid_safe_scan_many(texts, role, "
                              "locale?, household?/config?) — parallel "
                              "safety scans under the household "
                              "owner's config",
        "safety_config": "safety_config(household, actor_id) — read "
                         "the household owner's safety config "
                         "(owner-only, source reported)",
        "set_safety_config": "set_safety_config(household, actor_id, "
                             "enabled?/child_mode?/teen_mode?/"
                             "add_terms?/remove_terms?/...) — change "
                             "it (owner-only, audited; enabled=False "
                             "turns filtering entirely off)",
        "audit_digest": "audit_digest(household, actor_id) — "
                        "owner-private counts",
        "export_household": "export_household(household, actor_id, "
                            "scope) — scope-labelled export",
        "integrity_check": "integrity_check(root, repair?) — "
                           "owner-private supervision",
        "locale_matrix": "locale_matrix() — locale packs as data",
    },
    "standalone": "python -m nomorals.family "
                  "[demo|doctor|health|json]",
    "owner_override_env": "NM_FAMILY_WORKERS",
}


def department_tool_spec() -> dict[str, Any]:
    """The tool-surface spec for coordinator wiring (plain data)."""
    return json.loads(json.dumps(TOOL_SPEC))


def run_department_action(action: str, *,
                          household: Household | None = None,
                          actor_id: str = "",
                          **kwargs: Any) -> dict[str, Any]:
    """Dispatch one department action (owner-side surface).

    Scoped actions require ``household`` + ``actor_id`` and still
    resolve authority from the roster — the dispatcher grants
    nothing by itself. Unknown actions raise ValueError.
    """
    act = (action or "").strip().lower()
    if act == "health":
        return {"ok": True, "result": family_health(household)}
    if act == "qa":
        qa = qa_self_check()
        return {"ok": qa["ok"], "result": qa}
    if act == "metrics":
        return {"ok": True, "result": metrics()}
    if act == "learning":
        return {"ok": True, "result": learning_stats()}
    if act == "specialists":
        return {"ok": True, "result": SPECIALISTS}
    if act == "locale_matrix":
        return {"ok": True, "result": locale_matrix()}
    if act == "kid_safe_scan_many":
        return kid_safe_scan_many(
            kwargs.get("texts") or [], role=kwargs.get("role") or "adult",
            locale=kwargs.get("locale") or "ng",
            workers=kwargs.get("workers"),
            owner=bool(kwargs.get("owner")),
            household=household, config=kwargs.get("config"))
    if act == "integrity_check":
        root = kwargs.get("root") or household
        if root is None:
            raise ValueError("integrity_check needs root or household")
        return integrity_check(root, repair=bool(kwargs.get("repair")))
    scoped = ("member_digests", "shared_board", "search_visible",
              "audit_digest", "export_household", "safety_config",
              "set_safety_config")
    if act in scoped:
        if household is None or not actor_id:
            raise ValueError(
                f"{act} needs household + actor_id (roster authority)")
        if act == "member_digests":
            return member_digests(household, actor_id,
                                  workers=kwargs.get("workers"),
                                  owner=bool(kwargs.get("owner")))
        if act == "shared_board":
            return shared_board(household, actor_id,
                                workers=kwargs.get("workers"),
                                owner=bool(kwargs.get("owner")))
        if act == "search_visible":
            return search_visible(
                household, actor_id, kwargs.get("query") or "",
                scope=kwargs.get("scope") or "visible",
                workers=kwargs.get("workers"),
                owner=bool(kwargs.get("owner")))
        if act == "audit_digest":
            return audit_digest(household, actor_id)
        if act == "safety_config":
            return safety_config(household, actor_id)
        if act == "set_safety_config":
            return set_safety_config(household, actor_id, **kwargs)
        return export_household(
            household, actor_id, scope=kwargs.get("scope") or "group",
            workers=kwargs.get("workers"),
            owner=bool(kwargs.get("owner")))
    raise ValueError(
        f"unknown family department action {action!r} — "
        + " | ".join(sorted(TOOL_SPEC["department_actions"])))


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ``python -m nomorals.family [demo|doctor|health|json]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.family",
        description="Family department standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(family_health(), indent=2, default=str))
            return 0
        if args.action == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": family_health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        proof = self_proof()
        if args.action == "json":
            print(json.dumps(proof, indent=2, default=str))
        else:
            sp = proof["speed"]
            print(f"family department standalone proof: ok "
                  f"({proof['members']} members, "
                  f"{proof['items_total']} items; digests serial "
                  f"{sp['serial_digest_s']}s vs parallel "
                  f"{sp['parallel_digest_s']}s on "
                  f"{proof['digest_workers']} lanes, counts equal; "
                  f"group board {proof['group_board_items']} shared "
                  f"items, peer private hits "
                  f"{proof['peer_private_hits']}, qa ok)")
        return 0
    except Exception as exc:  # noqa: BLE001 — named failure, exit 1
        record_outcome("standalone_proof", False,
                       error_type=type(exc).__name__)
        print(f"family department proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
