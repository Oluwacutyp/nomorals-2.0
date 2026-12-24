"""Priority lanes: departments work in parallel, one system.

The old shape queued everything behind everything: a background job
ahead of the owner made the owner wait, and independent work ran
serially because it shared one queue.  This organ is the Hollywood
model as an executor:

* **Departments in parallel** — a generous worker pool runs
  independent work concurrently.  Nothing serialises globally.
* **Per-key ordering** — work sharing a ``key`` (one conversation,
  one user, one resource) runs strictly FIFO, never overlapping
  itself.  Different keys never wait on each other.
* **Owner-interactive lane** — ``INTERACTIVE`` work jumps every
  backlog, and background work may never occupy the reserved
  workers, so the owner is never stuck behind background jobs even
  when the pool is saturated.
* **Aging** — waiting work steadily gains priority, so background
  lanes are delayed under load, never starved forever.
* **Backpressure per lane** — a bounded lane raises :class:`LaneFull`
  instead of silently growing; the interactive lane is unbounded by
  default (no artificial limit on the owner).
* **Failure isolation** — a raising job lands in its own future;
  other lanes and keys keep moving.

Wave 16 — department pools ride the farm: a
:class:`PriorityLaneExecutor` is now an *adapter* over the shared
:class:`VirtualCPUFarm` by default, so every existing department
pool (132 construction sites) executes on its department virtual
core instead of spawning private threads, with identical pool
semantics (concurrency cap, interactive reserve, per-key FIFO,
aging, per-lane backpressure) enforced by the adapter before
dispatch.  Per-department opt-out (``farm=False`` constructor arg,
``NM_DEPT_FARM=off``, ``NM_DEPT_FARM_ONLY=`` / ``NM_DEPT_FARM_EXCLUDE=``)
and honest private-thread fallback when the farm cannot be built or
dies keep every department sovereign — Devon is never caged by the
farm, and a department that wants its own threads keeps them.

Wave 17 — host vCPU truth: lanes/vcores are concurrency and
fairness, not compute.  ``utilization()`` reports lane occupancy
(synthetic, includes IO waits) separately from measured
``host_cpu_utilization`` (/proc/stat delta) and ``process_cpu_cores``;
work is classified IO/CPU/blocking-native and CPU-bound work routes
to a process pool, blocking-native to a sacrificial process, idle
work only into measured headroom under a ceiling.  See
:func:`classify_work`, :func:`host_cpu_capacity`,
:class:`HostCpuSampler`, :func:`idle_headroom`.

Standalone: ``python -m nomorals.core.lanes`` runs a self-proof
(concurrency, ordering, priority jump) and prints the result.
"""
from __future__ import annotations

import heapq
import os
import sys
import threading
import time
import weakref
from collections import deque
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any, Callable

__all__ = [
    "INTERACTIVE", "STANDARD", "BACKGROUND", "IDLE", "IDLE_CATEGORIES",
    "LaneFull", "PriorityLaneExecutor", "default_workers",
    "default_reserve", "VirtualCore", "VirtualCPUFarm",
    "get_shared_farm", "peek_shared_farm", "shutdown_shared_farm",
    "department_pool_stats", "department_farm_mode",
    # Wave 17 host-vCPU truth: work classification, real capacity,
    # measured host/process CPU, idle headroom, CPU routing.
    "WORK_KINDS", "classify_work", "normalize_work_kind",
    "host_cpu_capacity", "HostCpuSampler", "parse_proc_stat",
    "idle_headroom", "route_for_work", "run_cpu_bound",
    "run_blocking_native", "cpu_pool_workers_for",
    # Wave 19 work-kind substrate: declarations, unified routing
    # (native / mesh seam / owner+background process pools /
    # capped sacrificial processes / IO lanes), truthful routing
    # metrics, and the static declaration audit.
    "work_kind", "declare_work_kind", "declared_work_kind",
    "route_declared_work", "register_mesh_borrower",
    "mesh_borrower_status", "work_routing_stats",
    "audit_work_kind_declarations", "OFF_LANE_KINDS",
]

#: Lane priorities; lower runs first.  Any int is accepted.
INTERACTIVE = 0
STANDARD = 10
BACKGROUND = 20
#: Idle work: useful-but-deferrable (prefetch/index/eval/learning/
#: cache-warm/speculative).  Runs only in otherwise-idle slices,
#: cooperative + preemptible, never ahead of owner/standard work.
IDLE = 30

#: The only labels idle work may carry — no busywork for metrics.
IDLE_CATEGORIES = ("prefetch", "indexing", "evals", "learning",
                   "cache_warming", "speculative")

_LANE_NAMES = {INTERACTIVE: "interactive", STANDARD: "standard",
               BACKGROUND: "background", IDLE: "idle"}


# ── Wave 17: actual host vCPU truth ─────────────────────────────────
# Stephanie's correction, absorbed at full strength: she meant actual
# host vCPU use.  Software vcores/lanes are concurrency + fairness,
# NOT compute.  A farm thread occupied by a job that is asleep on IO
# is "lane busy" while the host CPU is idle; presenting lane-busy %
# (the wave-15/16 "busy 99.3%") as vCPU utilization was synthetic.
# From here on three different numbers are measured and named
# separately, and never conflated:
#
# * ``lane_busy_fraction`` — farm worker-thread occupancy
#   (wall-clock, includes IO waits).  Synthetic/scheduling metric.
# * ``host_cpu_utilization`` — measured /proc/stat delta over the
#   window (busy = total - idle - iowait), with steal/iowait split
#   out.  None when unmeasurable — never fabricated.
# * ``process_cpu_cores`` — this process's own CPU burn
#   (process_time delta / wall), i.e. how many real cores *we* used.
#
# Work is classified IO vs CPU vs blocking-native (explicit kind
# wins; heuristics only label, honest ``unknown`` otherwise) because
# the route differs in kind, not degree: IO scales on threads/lanes,
# CPU-bound Python does not scale past the GIL in-process and routes
# to a process pool / mesh borrowing, and blocking-native work that
# can wedge a thread forever routes to a sacrificial process with a
# timeout kill.  Idle work fills only measured headroom under a
# ceiling well below 100% — the owner/system reserve is real CPU
# capacity, not a lane label.

#: Work classes with different physics.  ``unknown`` is honest:
#: unclassified work runs on lanes and is *observed* (thread CPU /
#: wall ratio) so failures/misroutes teach the classifier stats.
WORK_KINDS = ("io", "cpu", "blocking_native", "unknown")

_WORK_KIND_ALIASES = {
    "io": "io", "i/o": "io", "network": "io", "disk": "io",
    "cpu": "cpu", "compute": "cpu", "cpu_bound": "cpu",
    "cpu-bound": "cpu",
    "blocking_native": "blocking_native",
    "blocking-native": "blocking_native", "native": "blocking_native",
    "blocking": "blocking_native", "ffi": "blocking_native",
    "unknown": "unknown", "balanced": "unknown", "": "unknown",
}

# Heuristic name tokens.  Deliberately conservative: a token match
# labels + recommends a route, it never silently reroutes a callable
# with in-process semantics into another process.  Only an explicit
# work_kind (or a fn's own __nm_work_kind__) routes.
_CPU_TOKENS = (
    "hash", "checksum", "compress", "decompress", "encrypt",
    "decrypt", "pbkdf", "bcrypt", "scrypt", "argon", "render",
    "encode_video", "transcode", "fft", "matrix", "matmul",
    "infer", "train_step", "tokenize", "parse_ast", "compile_",
    "resize_image", "thumbnail", "ocr_", "embed_text", "score_batch",
)
_IO_TOKENS = (
    "fetch", "http", "request_", "download", "upload", "socket",
    "poll_", "sleep", "wait_", "api_call", "query_", "read_file",
    "write_file", "stream_", "websocket", "dns_", "smtp", "imap",
)
_BLOCKING_NATIVE_TOKENS = (
    "ctypes", "native_", "_native", "mt5", "metatrader", "terminal64",
    "playwright", "selenium", "dll", "ffi_", "gpu_sync", "cuda_sync",
    "win32", "com_call",
)


#: Kinds whose physics take work *off* the lane thread.  ``io``
#: is a real declaration too, but its route is the lane itself
#: (threads release the GIL on IO) — wave 19 root fix: explicit
#: ``io`` must never fall through to the sacrificial-process
#: branch the way it did when ``routes`` alone gated routing.
OFF_LANE_KINDS = ("cpu", "blocking_native")

#: Canonical actual-route names (metrics keys).  ``route_counts``
#: on farm/adapters may also carry the legacy ordering label
#: ``local-key-ordered``; ``actual_route_counts`` /
#: ``kind_route_counts`` always name where work really ran.
ROUTE_IO_LANE = "io-lane"
ROUTE_FARM_LANE = "farm-lane"
ROUTE_PROCESS_POOL = "process-pool"
ROUTE_PROCESS_POOL_OWNER = "process-pool-owner"
ROUTE_NATIVE = "native-inprocess"
ROUTE_MESH = "mesh-borrowed"
ROUTE_SACRIFICIAL = "sacrificial-process"
ROUTE_LOCAL_UNPICKLABLE = "local-unpicklable"
ROUTE_REFUSED = "refused-unpicklable"


def normalize_work_kind(kind: Any) -> str:
    """Canonical work kind; raises on a kind we do not understand
    (silently guessing a route for a typo would misroute work).
    ``blocking`` is accepted as the short alias of
    ``blocking_native``."""
    key = str(kind or "").strip().lower()
    if key not in _WORK_KIND_ALIASES:
        raise ValueError(
            f"unknown work_kind {kind!r}; expected one of {WORK_KINDS} "
            "(aliases: blocking, compute, network, disk, ffi, native)")
    return _WORK_KIND_ALIASES[key]


def _unwrap_callable(fn: Any) -> Any:
    """Follow partial / bound-method / wraps chains to the callable
    that carries the declaration.  A declaration on the underlying
    function must survive ``functools.partial`` and method binding
    (wave 19: partials silently lost their kind and ran unrouted)."""
    seen: set[int] = set()
    current = fn
    # Bounded (wave 44 suite root): classification runs on every
    # submit, so unwrap must be O(1) for ANY callable shape.  An
    # auto-vivifying attribute object (a MagicMock standing in for
    # a patched method) mints a fresh ``func``/``__wrapped__`` on
    # every access — an unbounded walk never repeats an id and
    # OOM-killed the missions batch.  Real partial/bound/wraps
    # chains are a few links deep; past the bound the callable is
    # treated as itself (undeclared), never chased.
    for _ in range(16):
        if current is None or id(current) in seen:
            break
        seen.add(id(current))
        nxt = (getattr(current, "func", None)          # partial
               or getattr(current, "__func__", None)   # bound method
               or getattr(current, "__wrapped__", None))
        if nxt is None or nxt is current:
            break
        current = nxt
    return current


def declared_work_kind(fn: Callable[..., Any] | None) -> str:
    """The callable's own declaration, or ``""``.

    ``__nm_work_kind__`` is authoritative (a typo there raises —
    it is unambiguously ours).  A plain ``work_kind`` attribute is
    honoured only when it names a known kind: other departments
    use ``work_kind`` for unrelated domains (``"tv"``/``"film"``
    placements), and crashing their submission — or guessing —
    would both be wrong (wave 19 root fix)."""
    if fn is None:
        return ""
    # Wave 44: unwrap once (this runs on every submit); the old
    # shape walked the partial/bound chain up to three times.
    unwrapped = _unwrap_callable(fn)
    candidates = (fn,) if unwrapped is fn else (fn, unwrapped)
    for candidate in candidates:
        declared = getattr(candidate, "__nm_work_kind__", "")
        # Only a real string is a declaration: an auto-vivifying
        # attribute (mock) is truthy but declares nothing.
        if isinstance(declared, str) and declared:
            return normalize_work_kind(declared)
    for candidate in candidates:
        declared = getattr(candidate, "work_kind", "")
        if isinstance(declared, str) and declared.strip() and \
                declared.strip().lower() in _WORK_KIND_ALIASES:
            return normalize_work_kind(declared)
    return ""


def declare_work_kind(fn: Callable[..., Any], kind: str, *,
                      native: Callable[..., Any] | None = None,
                      timeout_s: float | None = None,
                      ) -> Callable[..., Any]:
    """Declare a callable's physics in place; returns ``fn``.

    ``native=`` registers an in-process native implementation
    (ctypes/C-ABI kernel that releases the GIL — the polyglot
    hotpath shape): CPU work with a native impl routes to
    ``native-inprocess`` instead of paying pickle + process-pool
    copies.  ``timeout_s=`` is the declared sacrificial timeout
    for blocking work.  Annotating a module-level function keeps
    it picklable (pickle is by reference; the declaration is read
    in the submitting process)."""
    canonical = normalize_work_kind(kind)
    fn.__nm_work_kind__ = canonical  # type: ignore[attr-defined]
    if native is not None:
        fn.__nm_native_impl__ = native  # type: ignore[attr-defined]
    if timeout_s is not None:
        if float(timeout_s) <= 0:
            raise ValueError("declared timeout_s must be > 0")
        fn.__nm_work_timeout_s__ = float(timeout_s)  # type: ignore[attr-defined]
    return fn


def work_kind(kind: str, *, native: Callable[..., Any] | None = None,
              timeout_s: float | None = None):
    """Decorator form of :func:`declare_work_kind`::

        @work_kind("cpu")
        def score_batch(rows): ...

        @work_kind("blocking")          # alias of blocking_native
        def mt5_terminal_call(...): ...

        @work_kind("io")
        def fetch_group_history(...): ...

    The declaration is the contract that lets every executor
    (farm, department lanes, thread-pool adapter, BorrowFarm)
    route by physics with no per-call-site ``work_kind=``."""
    # Validate eagerly: a typo fails at import, not at 3am routing.
    normalize_work_kind(kind)

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        return declare_work_kind(fn, kind, native=native,
                                 timeout_s=timeout_s)
    return decorate


def _native_impl(fn: Any) -> Callable[..., Any] | None:
    for candidate in (fn, _unwrap_callable(fn)):
        impl = getattr(candidate, "__nm_native_impl__", None)
        if callable(impl):
            return impl
    return None


def _declared_timeout(fn: Any, default: float) -> float:
    for candidate in (fn, _unwrap_callable(fn)):
        value = getattr(candidate, "__nm_work_timeout_s__", None)
        if value:
            return float(value)
    return float(default)


def _classification(kind: str, source: str, confidence: float,
                    reason: str) -> dict[str, Any]:
    declared = source not in ("heuristic", "unknown", "cooperative")
    return {"kind": kind, "source": source,
            "confidence": confidence,
            # Legacy field: a declaration exists and is honoured.
            # It does NOT mean "off lane" — io's honoured route is
            # the lane.  Use ``off_lane`` for that question.
            "routes": declared and kind != "unknown",
            "declared": declared and kind != "unknown",
            "off_lane": declared and kind in OFF_LANE_KINDS,
            "route": (ROUTE_IO_LANE if kind == "io" and declared
                      else ROUTE_PROCESS_POOL if kind == "cpu"
                      else ROUTE_SACRIFICIAL
                      if kind == "blocking_native"
                      else ROUTE_FARM_LANE),
            "recommended_route": route_for_work(kind),
            "reason": reason}


def classify_work(fn: Callable[..., Any] | None = None, *,
                  explicit: str = "", label: str = "") -> dict[str, Any]:
    """Classify work IO / CPU / blocking-native / unknown.

    Precedence: explicit caller kind > callable declaration
    (:func:`work_kind` decorator / ``__nm_work_kind__``, surviving
    partials and bound methods) > name/label token heuristics >
    honest ``unknown``.  Heuristics label + recommend only; they
    never move a callable across a process boundary on a name
    guess.  ``off_lane`` is True only for declared cpu/blocking."""
    if explicit:
        return _classification(normalize_work_kind(explicit),
                               "explicit", 1.0,
                               "caller declared work_kind")
    declared = declared_work_kind(fn)
    if declared:
        return _classification(declared, "fn.__nm_work_kind__", 1.0,
                               "callable declares its work_kind")
    unwrapped = _unwrap_callable(fn)
    # Wave 44: the heuristic verdict depends only on (module,
    # qualname, label) — cache it.  Every submit used to rescan
    # ~40 name tokens; department handlers submit the same
    # callables for the life of the process.  Declarations are
    # checked above, before the cache, so a callable that gains a
    # declaration is never served a stale heuristic.  Bounded:
    # cleared wholesale past the cap (labels are caller strings).
    # Non-string __module__/__qualname__ (auto-vivifying mock
    # attributes) name nothing — treat as absent, never join them.
    _mod = getattr(unwrapped, "__module__", "")
    _qual = getattr(unwrapped, "__qualname__", "")
    cache_key = (_mod if isinstance(_mod, str) else "",
                 _qual if isinstance(_qual, str) else "",
                 str(label or ""))
    cached = _HEURISTIC_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached)
    name = " ".join(part for part in cache_key if part).lower()
    result = None
    for kind, tokens in (("blocking_native", _BLOCKING_NATIVE_TOKENS),
                         ("cpu", _CPU_TOKENS), ("io", _IO_TOKENS)):
        hit = next((t for t in tokens if t in name), "")
        if hit:
            result = _classification(
                kind, "heuristic", 0.6,
                f"name token {hit!r} (label only; "
                "declare work_kind to route)")
            break
    if result is None:
        result = _classification(
            "unknown", "unknown", 0.0,
            "no declaration, no heuristic hit — observed "
            "thread-CPU/wall ratio will teach the stats")
    if len(_HEURISTIC_CACHE) > 4096:
        _HEURISTIC_CACHE.clear()
    _HEURISTIC_CACHE[cache_key] = result
    return dict(result)


_HEURISTIC_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}


def _resolve_classification(fn: Any, explicit: str, label: str,
                            pool: dict[str, Any] | None,
                            ) -> dict[str, Any]:
    """Executor classification precedence (wave 19): per-job
    explicit > callable declaration > pool/department declaration
    > heuristic label > unknown.  An explicit ``unknown`` is a
    real override (force lane + observation), not a missing
    value."""
    if explicit:
        return classify_work(fn, explicit=explicit, label=label)
    classification = classify_work(fn, label=label)
    if classification["declared"]:
        return classification
    if pool is not None and pool.get("declared"):
        return dict(pool)
    return classification


def _cooperative_kind(work: Any, explicit: str) -> str:
    """Declared kind for cooperative (generator) work.

    Generators cannot cross a process boundary, so cpu/io labels
    are accounting + admission truth (idle gate, observed ratio),
    not routing.  ``blocking`` is refused outright: a single
    ``next()`` can wedge the lane thread unkillably."""
    kind = normalize_work_kind(explicit) if explicit else \
        (declared_work_kind(work) or "unknown")
    if kind == "blocking_native":
        raise ValueError(
            "cooperative work cannot declare blocking_native: one "
            "slice can wedge a lane thread unkillably; submit a "
            "picklable callable with work_kind='blocking' for "
            "sacrificial-process routing instead")
    return kind


def route_for_work(kind: str) -> str:
    """Where each work class belongs, by physics."""
    return {
        "io": "farm-lane (threads release the GIL on IO; lanes scale)",
        "cpu": "process-pool / subinterpreter / mesh borrowing "
               "(in-process threads do not scale past the GIL)",
        "blocking_native": "sacrificial process with timeout kill "
                           "(a wedged native call must not wedge a lane)",
        "unknown": "farm-lane, observed (declare work_kind to route)",
    }[normalize_work_kind(kind)]


def _read_text(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return None


def _parse_cpu_list(text: str | None) -> int | None:
    """Count CPUs in a cpuset list like ``0-3,5,7-8``."""
    if not text:
        return None
    total = 0
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo, _, hi = part.partition("-")
            try:
                total += max(0, int(hi) - int(lo) + 1)
            except ValueError:
                return None
        else:
            try:
                int(part)
            except ValueError:
                return None
            total += 1
    return total or None


def host_cpu_capacity(*, cgroup_root: str = "/sys/fs/cgroup",
                      proc_stat_path: str = "/proc/stat") -> dict[str, Any]:
    """Actual CPU capacity of this host/container, with provenance.

    ``effective_cpus`` is the binding constraint among sched
    affinity, cgroup v2 ``cpu.max`` quota, cgroup v1 CFS quota, and
    cpuset width — the number real CPU parallelism can use.  Every
    input is reported with its source; missing inputs are None with
    the reason in ``provenance``, never silently assumed."""
    provenance: list[str] = []
    logical = os.cpu_count()
    provenance.append(f"os.cpu_count={logical}")
    affinity: int | None = None
    affinity_set: list[int] | None = None
    if hasattr(os, "sched_getaffinity"):
        try:
            affinity_set = sorted(os.sched_getaffinity(0))
            affinity = len(affinity_set)
            provenance.append(
                f"sched_getaffinity={affinity} cpus {affinity_set}")
        except OSError as exc:
            provenance.append(f"sched_getaffinity unavailable: {exc}")
    proc_cpus: int | None = None
    stat_text = _read_text(proc_stat_path)
    if stat_text:
        parsed = parse_proc_stat(stat_text)
        proc_cpus = len(parsed["per_cpu"]) or None
        provenance.append(f"{proc_stat_path} per-cpu lines={proc_cpus}")
    else:
        provenance.append(f"{proc_stat_path} unreadable")
    quota_cpus: float | None = None
    quota_source = ""
    cpu_max = _read_text(f"{cgroup_root}/cpu.max")
    if cpu_max:
        parts = cpu_max.split()
        if len(parts) == 2 and parts[0] != "max":
            try:
                quota_cpus = int(parts[0]) / max(1, int(parts[1]))
                quota_source = f"cgroup v2 cpu.max={cpu_max!r}"
            except ValueError:
                provenance.append(f"cgroup v2 cpu.max unparsable: "
                                  f"{cpu_max!r}")
        else:
            provenance.append(f"cgroup v2 cpu.max={cpu_max!r} "
                              "(unlimited)")
    else:
        # v1 layout (or v2 root, where cpu.max may not exist).
        for quota_path, period_path in (
                (f"{cgroup_root}/cpu/cpu.cfs_quota_us",
                 f"{cgroup_root}/cpu/cpu.cfs_period_us"),
                (f"{cgroup_root}/cpu.cfs_quota_us",
                 f"{cgroup_root}/cpu.cfs_period_us")):
            quota_raw = _read_text(quota_path)
            if quota_raw is None:
                continue
            try:
                quota_us = int(quota_raw)
                period_us = int(_read_text(period_path) or 100000)
            except ValueError:
                continue
            if quota_us > 0:
                quota_cpus = quota_us / max(1, period_us)
                quota_source = (f"cgroup v1 {quota_path}={quota_us} "
                                f"period={period_us}")
            else:
                provenance.append("cgroup v1 CFS quota unlimited (-1)")
            break
        else:
            provenance.append("no cgroup CPU quota file found "
                              "(unlimited or not containerised)")
    if quota_source:
        provenance.append(quota_source)
    cpuset: int | None = None
    for name in ("cpuset.cpus.effective", "cpuset.cpus",
                 "cpuset/cpuset.cpus"):
        raw = _read_text(f"{cgroup_root}/{name}")
        if raw:
            cpuset = _parse_cpu_list(raw)
            provenance.append(f"cgroup {name}={raw!r} -> {cpuset}")
            break
    constraints = [float(v) for v in (affinity, logical, proc_cpus,
                                      cpuset) if v]
    if quota_cpus:
        constraints.append(float(quota_cpus))
    effective = min(constraints) if constraints else 1.0
    binding = ("cgroup quota" if quota_cpus and quota_cpus == effective
               else "sched affinity" if affinity and affinity == effective
               else "cpuset" if cpuset and cpuset == effective
               else "logical cpu count")
    reserve = owner_reserve_cpus(effective)
    return {
        "logical_cpus": logical,
        "affinity_cpus": affinity,
        "affinity_set": affinity_set,
        "proc_stat_cpus": proc_cpus,
        "cgroup_quota_cpus": (round(quota_cpus, 3)
                              if quota_cpus else None),
        "cpuset_cpus": cpuset,
        "effective_cpus": round(float(effective), 3),
        "binding_constraint": binding,
        "owner_reserve_cpus": reserve,
        "cpu_pool_workers": cpu_pool_workers_for(effective),
        "provenance": provenance,
    }


def owner_reserve_cpus(effective_cpus: float) -> float:
    """Real capacity held back for owner/system: a quarter of the
    machine, at least 0.25 core, at most 1 whole core.  Idle and
    CPU-pool sizing respect it; owner work itself is never capped."""
    return round(min(1.0, max(0.25, float(effective_cpus) * 0.25)), 3)


def cpu_pool_workers_for(effective_cpus: float) -> int:
    """Process-pool width for CPU-bound work: effective cores minus
    the owner reserve (floor 1 — on a 1-core host the reserve is a
    headroom target for idle work, not a ban on compute)."""
    import math
    return max(1, math.floor(float(effective_cpus)
                             - owner_reserve_cpus(effective_cpus)
                             + 1e-9)) \
        if float(effective_cpus) >= 2 else 1


def parse_proc_stat(text: str) -> dict[str, Any]:
    """Parse /proc/stat aggregate + per-CPU jiffy counters."""
    aggregate: list[int] | None = None
    per_cpu: dict[str, list[int]] = {}
    for line in str(text or "").splitlines():
        parts = line.split()
        if not parts or not parts[0].startswith("cpu"):
            continue
        try:
            values = [int(v) for v in parts[1:]]
        except ValueError:
            continue
        if parts[0] == "cpu":
            aggregate = values
        elif parts[0][3:].isdigit():
            per_cpu[parts[0]] = values
    return {"aggregate": aggregate, "per_cpu": per_cpu}


class HostCpuSampler:
    """Measured host/process CPU from counter deltas.

    ``sample()`` snapshots /proc/stat, loadavg, PSI cpu.pressure and
    process CPU time; ``delta(baseline)`` turns two snapshots into
    utilization fractions.  Short windows and missing counters yield
    None + reason — a fabricated 0% would be the old sin in new
    clothes."""

    def __init__(self, *, proc_stat_path: str = "/proc/stat",
                 loadavg_path: str = "/proc/loadavg",
                 pressure_path: str = "/sys/fs/cgroup/cpu.pressure",
                 min_window_s: float = 0.05) -> None:
        self.proc_stat_path = proc_stat_path
        self.loadavg_path = loadavg_path
        self.pressure_path = pressure_path
        self.min_window_s = max(0.0, float(min_window_s))

    def sample(self) -> dict[str, Any]:
        stat_text = _read_text(self.proc_stat_path)
        parsed = parse_proc_stat(stat_text) if stat_text else {
            "aggregate": None, "per_cpu": {}}
        load = None
        load_text = _read_text(self.loadavg_path)
        if load_text:
            try:
                load = [float(v) for v in load_text.split()[:3]]
            except ValueError:
                load = None
        pressure_some_avg10 = None
        pressure_text = _read_text(self.pressure_path)
        if pressure_text:
            for line in pressure_text.splitlines():
                if line.startswith("some"):
                    for token in line.split():
                        if token.startswith("avg10="):
                            try:
                                pressure_some_avg10 = float(
                                    token.split("=", 1)[1])
                            except ValueError:
                                pass
        times = os.times()
        return {
            "at": time.monotonic(),
            "aggregate": parsed["aggregate"],
            "per_cpu": parsed["per_cpu"],
            "loadavg": load,
            "cpu_pressure_some_avg10": pressure_some_avg10,
            "process_cpu_s": time.process_time(),
            # Reaped-children CPU only (Linux): a live process pool's
            # burn shows in host utilization, here once workers exit.
            "children_cpu_s": times.children_user + times.children_system,
        }

    def delta(self, baseline: dict[str, Any] | None,
              now: dict[str, Any] | None = None) -> dict[str, Any]:
        """Utilization over baseline->now.  Fractions are of total
        host jiffies (all CPUs in /proc/stat aggregate)."""
        now = now or self.sample()
        if not baseline:
            return {"host_cpu_utilization": None,
                    "reason": "no baseline sample yet"}
        window = now["at"] - baseline["at"]
        out: dict[str, Any] = {"window_s": round(window, 3)}
        if window < self.min_window_s:
            out.update({"host_cpu_utilization": None,
                        "reason": f"window {window:.3f}s < "
                                  f"{self.min_window_s}s minimum; "
                                  "delta would be noise"})
            return out
        proc_delta = now["process_cpu_s"] - baseline["process_cpu_s"]
        child_delta = now["children_cpu_s"] - baseline["children_cpu_s"]
        out["process_cpu_cores"] = round(proc_delta / window, 4)
        out["children_cpu_cores"] = round(child_delta / window, 4)
        out["loadavg"] = now.get("loadavg")
        out["cpu_pressure_some_avg10"] = now.get(
            "cpu_pressure_some_avg10")
        agg_now, agg_base = now.get("aggregate"), baseline.get("aggregate")
        if not agg_now or not agg_base or len(agg_now) < 8 \
                or len(agg_base) < 8:
            out.update({"host_cpu_utilization": None,
                        "reason": "/proc/stat aggregate unavailable"})
            return out
        diffs = [max(0, a - b) for a, b in zip(agg_now[:8], agg_base[:8])]
        total = sum(diffs)
        if total <= 0:
            out.update({"host_cpu_utilization": None,
                        "reason": "no jiffy advance in window"})
            return out
        idle, iowait, steal = diffs[3], diffs[4], diffs[7]
        busy = total - idle - iowait
        per_cpu_util: dict[str, float] = {}
        for name, values in (now.get("per_cpu") or {}).items():
            base_values = (baseline.get("per_cpu") or {}).get(name)
            if not base_values or len(values) < 8:
                continue
            d = [max(0, a - b) for a, b in zip(values[:8],
                                               base_values[:8])]
            t = sum(d)
            if t > 0:
                per_cpu_util[name] = round((t - d[3] - d[4]) / t, 4)
        out.update({
            "host_cpu_utilization": round(busy / total, 4),
            "host_idle_fraction": round(idle / total, 4),
            "host_iowait_fraction": round(iowait / total, 4),
            "host_steal_fraction": round(steal / total, 4),
            "per_cpu_utilization": per_cpu_util,
            "reason": "measured /proc/stat delta "
                      "(busy = total - idle - iowait)",
        })
        return out


def idle_headroom(capacity: dict[str, Any],
                  host: dict[str, Any] | None, *,
                  ceiling: float = 0.70,
                  idle_running: int = 0) -> dict[str, Any]:
    """May labelled idle work run now, and how wide?

    Idle work never targets 100%: it admits only while measured host
    utilization is under ``ceiling`` (default 70%), steal is low,
    load per effective CPU is not queueing, and PSI pressure is not
    screaming — leaving the owner/system reserve as real headroom.
    Unmeasured host (no /proc/stat): admit at width 1, labelled
    unmeasured, rather than pretending either way."""
    effective = float(capacity.get("effective_cpus") or 1.0)
    reserve = float(capacity.get("owner_reserve_cpus")
                    or owner_reserve_cpus(effective))
    budget = max(0.0, ceiling * effective - reserve)
    host = host or {}
    util = host.get("host_cpu_utilization")
    steal = host.get("host_steal_fraction")
    load = host.get("loadavg")
    load_per_cpu = (load[0] / effective
                    if load and effective else None)
    pressure = host.get("cpu_pressure_some_avg10")
    reasons: list[str] = []
    admitted = True
    if util is not None and util >= ceiling:
        admitted = False
        reasons.append(f"host_cpu_utilization {util:.0%} >= "
                       f"idle ceiling {ceiling:.0%}")
    if steal is not None and steal >= 0.05:
        admitted = False
        reasons.append(f"steal {steal:.0%} >= 5% (hypervisor "
                       "pressure; idle work stops)")
    if load_per_cpu is not None and load_per_cpu >= 1.0:
        admitted = False
        reasons.append(f"load/effective_cpu {load_per_cpu:.2f} >= 1 "
                       "(runqueue already queueing)")
    if pressure is not None and pressure >= 20.0:
        admitted = False
        reasons.append(f"cpu PSI some avg10 {pressure:.1f}% >= 20%")
    if util is None and admitted:
        reasons.append("host utilization unmeasured "
                       f"({host.get('reason', 'no sample')}); "
                       "admitting width 1 only")
        budget = min(budget, 1.0)
    max_idle = int(budget) if admitted else 0
    if admitted and idle_running >= max(1, max_idle):
        admitted = False
        reasons.append(f"idle concurrency cap reached "
                       f"({idle_running} running, budget "
                       f"{budget:.2f} cores)")
    if admitted and not reasons:
        reasons.append(f"host {util:.0%} < ceiling {ceiling:.0%}, "
                       f"reserve {reserve} cores held for owner/system")
    return {"admitted": admitted, "ceiling": ceiling,
            "effective_cpus": effective,
            "owner_reserve_cpus": reserve,
            "idle_budget_cores": round(budget, 3),
            "max_idle_concurrency": max(1, max_idle) if admitted else 0,
            "host_cpu_utilization": util,
            "host_steal_fraction": steal,
            "load_per_effective_cpu": (round(load_per_cpu, 3)
                                       if load_per_cpu is not None
                                       else None),
            "reason": "; ".join(reasons)}


# -- real CPU execution: process pools + sacrificial processes -------
# Wave 19 routing substrate.  One unified entry point
# (route_declared_work) decides by declared physics:
#
#   io / unknown     -> lane thread (caller executes; route io-lane)
#   cpu + native     -> native-inprocess (ctypes kernel, GIL released)
#   cpu + mesh       -> mesh-borrowed (registered BorrowFarm seam;
#                       owner work is NEVER borrowed)
#   cpu              -> process-pool (background width = effective
#                       CPUs minus owner reserve) or
#                       process-pool-owner (dedicated owner worker,
#                       never queued behind background CPU burn)
#   cpu unpicklable  -> local-unpicklable (dedicated local CPU
#                       threads, async; GIL-bound and labelled)
#   blocking         -> sacrificial-process (capped concurrency +
#                       one owner-reserve slot background can never
#                       take; timeout kill)
#   blocking unpick. -> refused-unpicklable (never a lane thread:
#                       a wedge there is unkillable)
#
# Every route is counted in work_routing_stats() by kind x route x
# outcome with wall time — metrics come only from real submissions,
# never from busywork generated to look utilized.
_CPU_POOL: Any = None
_CPU_POOL_OWNER: Any = None
_CPU_POOL_LOCK = threading.Lock()
_CPU_POOL_WORKERS = 0
_LOCAL_CPU_POOL: Any = None
_NATIVE_POOL: Any = None

_ROUTE_LOCK = threading.Lock()
_ROUTE_METRICS: dict[str, dict[str, Any]] = {}
_MESH_BORROWER: Callable[..., Any] | None = None
_MESH_STATS = {"offered": 0, "accepted": 0, "declined": 0,
               "errors": 0, "owner_never_borrowed": 0}
_SACRIFICIAL = {"spawned": 0, "completed": 0, "failed": 0,
                "timeouts": 0, "refused": 0, "running": 0,
                "queued": 0, "peak_running": 0,
                "queue_wait_total_s": 0.0, "queue_wait_max_s": 0.0}
_SACRIFICIAL_SEM: threading.BoundedSemaphore | None = None
_SACRIFICIAL_OWNER_SEM: threading.BoundedSemaphore | None = None
_SACRIFICIAL_CAP = 0


def _route_metric(kind: str, route: str, *, outcome: str = "",
                  wall_s: float | None = None) -> None:
    key = f"{kind}:{route}"
    with _ROUTE_LOCK:
        entry = _ROUTE_METRICS.setdefault(key, {
            "kind": kind, "route": route, "submitted": 0,
            "completed": 0, "failed": 0, "cancelled": 0,
            "wall_total_s": 0.0, "wall_max_s": 0.0})
        if outcome == "submitted":
            entry["submitted"] += 1
        elif outcome in ("completed", "failed", "cancelled"):
            entry[outcome] += 1
            if wall_s is not None:
                entry["wall_total_s"] += wall_s
                entry["wall_max_s"] = max(entry["wall_max_s"], wall_s)


def _track_future(kind: str, route: str, future: Future) -> Future:
    """Count the real outcome of a routed future exactly once."""
    started = time.monotonic()
    _route_metric(kind, route, outcome="submitted")

    def _done(done: Future) -> None:
        wall = time.monotonic() - started
        if done.cancelled():
            _route_metric(kind, route, outcome="cancelled",
                          wall_s=wall)
        elif done.exception() is not None:
            _route_metric(kind, route, outcome="failed", wall_s=wall)
        else:
            _route_metric(kind, route, outcome="completed",
                          wall_s=wall)
    future.add_done_callback(_done)
    return future


def register_mesh_borrower(borrower: Callable[..., Any] | None,
                           ) -> Callable[..., Any] | None:
    """Register the mesh-borrowing seam (BorrowFarm / peer farm).

    ``borrower(fn, args, kwargs, meta) -> Future | None``: return a
    Future to accept the work on borrowed capacity, ``None`` to
    decline (local process pool then runs it), raise to signal a
    broken peer (counted, local fallback).  Only declared ``cpu``
    work is offered; owner/interactive work is never borrowed
    (sovereignty + privacy), blocking work never leaves the host
    (its wedge must stay killable here), and ``NM_WORK_MESH=off``
    disables offering without unregistering.  Returns the previous
    borrower so tests/integrators can restore it."""
    global _MESH_BORROWER
    with _ROUTE_LOCK:
        previous, _MESH_BORROWER = _MESH_BORROWER, borrower
    return previous


def mesh_borrower_status() -> dict[str, Any]:
    with _ROUTE_LOCK:
        return {"registered": _MESH_BORROWER is not None,
                "borrower": (getattr(_MESH_BORROWER, "__qualname__",
                                     repr(_MESH_BORROWER))
                             if _MESH_BORROWER else None),
                "env_enabled": os.environ.get(
                    "NM_WORK_MESH", "").strip().lower()
                not in ("0", "off", "no", "false"),
                **dict(_MESH_STATS)}


def _shared_cpu_pool(workers: int | None = None,
                     *, owner: bool = False) -> Any:
    """Lazy process pool.  Background width = effective CPUs minus
    the owner reserve; the owner pool is one dedicated worker so
    owner CPU work never queues behind background burn in a shared
    FIFO.  Spawned only when CPU work actually routes — an idle
    farm holds no processes."""
    global _CPU_POOL, _CPU_POOL_OWNER, _CPU_POOL_WORKERS
    with _CPU_POOL_LOCK:
        if owner:
            if _CPU_POOL_OWNER is None:
                from concurrent.futures import ProcessPoolExecutor
                _CPU_POOL_OWNER = ProcessPoolExecutor(max_workers=1)
            return _CPU_POOL_OWNER
        if _CPU_POOL is None:
            from concurrent.futures import ProcessPoolExecutor
            width = workers or host_cpu_capacity()["cpu_pool_workers"]
            _CPU_POOL = ProcessPoolExecutor(
                max_workers=max(1, int(width)))
            _CPU_POOL_WORKERS = max(1, int(width))
        return _CPU_POOL


def _reset_cpu_pool(*, owner: bool = False) -> None:
    global _CPU_POOL, _CPU_POOL_OWNER
    with _CPU_POOL_LOCK:
        pool = _CPU_POOL_OWNER if owner else _CPU_POOL
        if owner:
            _CPU_POOL_OWNER = None
        else:
            _CPU_POOL = None
    if pool is not None:
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except Exception:  # noqa: BLE001 - already broken
            pass


class _LocalPool:
    """Minimal capacity-layer thread pool below the farm.

    Dedicated daemon threads for local-unpicklable CPU work and
    native kernels: async (never the submitting/owner/lane thread
    inline), width = CPU-pool width, labelled GIL-bound where the
    work is Python.  Hand-rolled queue+threads because this layer
    sits *below* the farm adapters (like remote_vcpu's capacity
    layer) and must not itself spawn a raw department pool.
    Lazy: threads start on first submit."""

    def __init__(self, width: int, name: str) -> None:
        self._width = max(1, int(width))
        self._name = name
        self._queue: list[tuple[Future, Any, tuple, dict]] = []
        self._cond = threading.Condition()
        self._started = False

    def submit(self, fn: Any, *args: Any, **kwargs: Any) -> Future:
        future: Future = Future()
        with self._cond:
            if not self._started:
                self._started = True
                for i in range(self._width):
                    threading.Thread(
                        target=self._worker, daemon=True,
                        name=f"{self._name}-{i}").start()
            self._queue.append((future, fn, args, kwargs))
            self._cond.notify()
        return future

    def _worker(self) -> None:
        while True:
            with self._cond:
                while not self._queue:
                    self._cond.wait()
                future, fn, args, kwargs = self._queue.pop(0)
            if not future.set_running_or_notify_cancel():
                continue
            try:
                result = fn(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001 - own future
                if not future.done():
                    future.set_exception(exc)
            else:
                if not future.done():
                    future.set_result(result)


def _local_thread_pool(kind: str) -> _LocalPool:
    global _LOCAL_CPU_POOL, _NATIVE_POOL
    with _CPU_POOL_LOCK:
        width = host_cpu_capacity()["cpu_pool_workers"]
        if kind == "native":
            if _NATIVE_POOL is None:
                _NATIVE_POOL = _LocalPool(width, "nm-native")
            return _NATIVE_POOL
        if _LOCAL_CPU_POOL is None:
            _LOCAL_CPU_POOL = _LocalPool(width, "nm-local-cpu")
        return _LOCAL_CPU_POOL


def _subinterpreter_available() -> bool:
    """True when PEP 734 interpreters exist (Python 3.14+).  On
    older Pythons CPU routing uses the process pool — reported
    honestly in the capability manifest, never claimed."""
    try:
        import concurrent.interpreters  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _picklable(fn: Any, args: tuple, kwargs: dict) -> bool:
    import pickle
    try:
        pickle.dumps((fn, args, kwargs))
        return True
    except Exception:  # noqa: BLE001 - any pickle failure = local
        return False


def _sacrificial_semaphores() -> tuple[threading.BoundedSemaphore,
                                        threading.BoundedSemaphore,
                                        int]:
    """Concurrency cap for sacrificial processes + owner reserve.

    Unbounded process spawning is a self-DoS: a burst of declared
    blocking work must queue, not fork-bomb the host.  Background
    cap = ``NM_BLOCKING_MAX_PROCESSES`` or ``2 x cpu_pool_workers``
    (floor 2); one extra slot is owner-only, so background
    blocking work can never occupy every sacrificial slot."""
    global _SACRIFICIAL_SEM, _SACRIFICIAL_OWNER_SEM, _SACRIFICIAL_CAP
    with _ROUTE_LOCK:
        if _SACRIFICIAL_SEM is None:
            env = os.environ.get(
                "NM_BLOCKING_MAX_PROCESSES", "").strip()
            try:
                cap = int(env) if env else 0
            except ValueError:
                cap = 0
            if cap <= 0:
                cap = max(2, 2 * int(
                    host_cpu_capacity()["cpu_pool_workers"]))
            _SACRIFICIAL_CAP = cap
            _SACRIFICIAL_SEM = threading.BoundedSemaphore(cap)
            _SACRIFICIAL_OWNER_SEM = threading.BoundedSemaphore(1)
        return _SACRIFICIAL_SEM, _SACRIFICIAL_OWNER_SEM, \
            _SACRIFICIAL_CAP


def work_routing_stats() -> dict[str, Any]:
    """Truthful routing metrics: kind x route x outcome, pool
    widths, sacrificial cap/queue, mesh seam.  Counts only real
    routed submissions; lane occupancy and host CPU stay in
    ``VirtualCPUFarm.utilization()`` under their own names."""
    with _ROUTE_LOCK:
        matrix = {key: dict(entry) for key, entry in
                  sorted(_ROUTE_METRICS.items())}
        sacrificial = dict(_SACRIFICIAL)
    for entry in matrix.values():
        done = entry["completed"] + entry["failed"]
        entry["wall_avg_s"] = round(
            entry["wall_total_s"] / done, 4) if done else 0.0
        entry["wall_total_s"] = round(entry["wall_total_s"], 4)
        entry["wall_max_s"] = round(entry["wall_max_s"], 4)
    cap = _SACRIFICIAL_CAP
    return {
        "kind_route_matrix": matrix,
        "cpu_pool": {
            "background_workers": _CPU_POOL_WORKERS or None,
            "background_spawned": _CPU_POOL is not None,
            "owner_workers": 1 if _CPU_POOL_OWNER is not None else 0,
            "owner_reserve": "dedicated owner process worker + "
                             "background width excludes owner "
                             "reserve CPUs",
        },
        "sacrificial": {**sacrificial,
                        "background_cap": cap or None,
                        "owner_reserve_slots": 1,
                        "queue_wait_total_s": round(
                            sacrificial["queue_wait_total_s"], 4),
                        "queue_wait_max_s": round(
                            sacrificial["queue_wait_max_s"], 4)},
        "mesh": mesh_borrower_status(),
        "subinterpreter_available": _subinterpreter_available(),
    }


def run_cpu_bound(fn: Callable[..., Any], args: tuple = (),
                  kwargs: dict | None = None, *,
                  workers: int | None = None,
                  priority: int = STANDARD,
                  allow_mesh: bool = True,
                  label: str = "") -> tuple[Future, str]:
    """Run declared CPU work where CPU physics works.

    Order: registered native impl (in-process kernel) -> mesh
    borrower (non-owner only) -> process pool (owner-dedicated
    worker for INTERACTIVE).  Unpicklable callables run async on
    dedicated local CPU threads, labelled ``local-unpicklable``
    (GIL-bound; declare module-level functions for real cores) —
    never inline on the submitting thread, which wave 17 did and
    which could block the owner lane on a closure."""
    kwargs = kwargs or {}
    owner = int(priority) <= INTERACTIVE
    native = _native_impl(fn)
    if native is not None:
        future = _local_thread_pool("native").submit(
            native, *args, **kwargs)
        return _track_future("cpu", ROUTE_NATIVE, future), ROUTE_NATIVE
    if not _picklable(fn, args, kwargs):
        future = _local_thread_pool("local").submit(
            fn, *args, **kwargs)
        return (_track_future("cpu", ROUTE_LOCAL_UNPICKLABLE, future),
                ROUTE_LOCAL_UNPICKLABLE)
    if allow_mesh and not owner:
        with _ROUTE_LOCK:
            borrower = _MESH_BORROWER
            mesh_on = os.environ.get(
                "NM_WORK_MESH", "").strip().lower() \
                not in ("0", "off", "no", "false")
        if borrower is not None and mesh_on:
            with _ROUTE_LOCK:
                _MESH_STATS["offered"] += 1
            try:
                borrowed = borrower(fn, args, kwargs, {
                    "kind": "cpu", "priority": int(priority),
                    "label": label, "owner": False})
            except Exception:  # noqa: BLE001 - broken peer: fall back
                borrowed = None
                with _ROUTE_LOCK:
                    _MESH_STATS["errors"] += 1
            if borrowed is not None:
                with _ROUTE_LOCK:
                    _MESH_STATS["accepted"] += 1
                return (_track_future("cpu", ROUTE_MESH, borrowed),
                        ROUTE_MESH)
            with _ROUTE_LOCK:
                _MESH_STATS["declined"] += 1
    elif owner and _MESH_BORROWER is not None:
        with _ROUTE_LOCK:
            _MESH_STATS["owner_never_borrowed"] += 1
    route = ROUTE_PROCESS_POOL_OWNER if owner else ROUTE_PROCESS_POOL
    pool = _shared_cpu_pool(workers, owner=owner)
    try:
        future = pool.submit(fn, *args, **kwargs)
    except Exception:  # noqa: BLE001 - broken pool: rebuild once
        _reset_cpu_pool(owner=owner)
        future = _shared_cpu_pool(workers, owner=owner).submit(
            fn, *args, **kwargs)
    return _track_future("cpu", route, future), route


def _sacrificial_entry(conn: Any, fn: Any, args: tuple,
                       kwargs: dict) -> None:  # pragma: no cover - child
    try:
        conn.send(("ok", fn(*args, **kwargs)))
    except BaseException as exc:  # noqa: BLE001 - report to parent
        try:
            conn.send(("error", f"{type(exc).__name__}: {exc}"))
        except Exception:  # noqa: BLE001
            pass
    finally:
        conn.close()


def run_blocking_native(fn: Callable[..., Any], args: tuple = (),
                        kwargs: dict | None = None, *,
                        timeout_s: float = 30.0,
                        priority: int = STANDARD,
                        ) -> tuple[Future, str]:
    """Run blocking-native work in a capped sacrificial process.

    A wedged native call (MT5 terminal, ctypes, GPU sync) cannot
    be interrupted in a thread; here it can: on ``timeout_s``
    (execution time, after the concurrency slot is granted) the
    child is terminated and the future fails with TimeoutError.
    Background concurrency is capped with one owner-reserve slot
    background can never take.  Unpicklable callables are refused
    honestly — running them in a lane thread would reintroduce
    exactly the wedge this prevents."""
    kwargs = kwargs or {}
    if float(timeout_s) <= 0:
        raise ValueError("blocking timeout_s must be > 0")
    future: Future = Future()
    if not _picklable(fn, args, kwargs):
        with _ROUTE_LOCK:
            _SACRIFICIAL["refused"] += 1
        future.set_exception(TypeError(
            "blocking_native work must be picklable (module-level "
            "function) to run in a sacrificial process; refusing to "
            "run it on a lane thread where a wedge is unkillable"))
        return (_track_future("blocking_native", ROUTE_REFUSED,
                              future), ROUTE_REFUSED)
    owner = int(priority) <= INTERACTIVE
    background_sem, owner_sem, _cap = _sacrificial_semaphores()
    enqueued_at = time.monotonic()

    def _wait() -> None:
        # Owner tries its reserve slot first, then background slots;
        # background can only ever take background slots.
        sem = None
        with _ROUTE_LOCK:
            _SACRIFICIAL["queued"] += 1
        try:
            if owner and owner_sem.acquire(blocking=False):
                sem = owner_sem
            else:
                background_sem.acquire()
                sem = background_sem
        finally:
            with _ROUTE_LOCK:
                _SACRIFICIAL["queued"] -= 1
                wait = time.monotonic() - enqueued_at
                _SACRIFICIAL["queue_wait_total_s"] += wait
                _SACRIFICIAL["queue_wait_max_s"] = max(
                    _SACRIFICIAL["queue_wait_max_s"], wait)
        import multiprocessing as mp
        ctx = mp.get_context("fork") if "fork" in \
            mp.get_all_start_methods() else mp.get_context()
        parent_conn, child_conn = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=_sacrificial_entry,
                           args=(child_conn, fn, args, kwargs),
                           daemon=True, name="nm-sacrificial")
        with _ROUTE_LOCK:
            _SACRIFICIAL["spawned"] += 1
            _SACRIFICIAL["running"] += 1
            _SACRIFICIAL["peak_running"] = max(
                _SACRIFICIAL["peak_running"], _SACRIFICIAL["running"])
        try:
            proc.start()
            child_conn.close()
            if parent_conn.poll(float(timeout_s)):
                status, payload = parent_conn.recv()
                if status == "ok":
                    if not future.done():
                        future.set_result(payload)
                    with _ROUTE_LOCK:
                        _SACRIFICIAL["completed"] += 1
                else:
                    if not future.done():
                        future.set_exception(RuntimeError(payload))
                    with _ROUTE_LOCK:
                        _SACRIFICIAL["failed"] += 1
            else:
                proc.terminate()
                proc.join(timeout=2.0)
                if proc.is_alive():  # pragma: no cover - stubborn
                    proc.kill()
                    proc.join(timeout=2.0)
                if not future.done():
                    future.set_exception(TimeoutError(
                        f"blocking_native work exceeded {timeout_s}s; "
                        "sacrificial process terminated"))
                with _ROUTE_LOCK:
                    _SACRIFICIAL["timeouts"] += 1
                    _SACRIFICIAL["failed"] += 1
        except BaseException as exc:  # noqa: BLE001 - own future
            if not future.done():
                future.set_exception(exc)
            with _ROUTE_LOCK:
                _SACRIFICIAL["failed"] += 1
        finally:
            parent_conn.close()
            if proc.is_alive():
                proc.terminate()
            proc.join(timeout=2.0)
            with _ROUTE_LOCK:
                _SACRIFICIAL["running"] -= 1
            sem.release()

    threading.Thread(target=_wait, daemon=True,
                     name="nm-sacrificial-waiter").start()
    return (_track_future("blocking_native", ROUTE_SACRIFICIAL,
                          future), ROUTE_SACRIFICIAL)


def route_declared_work(fn: Callable[..., Any], args: tuple = (),
                        kwargs: dict | None = None, *,
                        kind: str = "", priority: int = STANDARD,
                        timeout_s: float = 30.0,
                        allow_mesh: bool = True,
                        label: str = "",
                        ) -> tuple[Future | None, str]:
    """Unified routing for declared work (wave 19 substrate).

    Returns ``(future, actual_route)`` for off-lane kinds
    (cpu/blocking) and ``(None, "io-lane"|"farm-lane")`` for
    io/unknown, meaning *the caller executes on its lane* — IO
    lanes are the correct physics for IO, and unknown work is
    observed there.  Every executor (farm, department lanes,
    thread-pool adapter) goes through here so routing semantics
    cannot drift between surfaces again."""
    kwargs = kwargs or {}
    canonical = normalize_work_kind(kind) if kind \
        else (declared_work_kind(fn) or "unknown")
    if canonical == "cpu":
        return run_cpu_bound(fn, args, kwargs, priority=priority,
                             allow_mesh=allow_mesh, label=label)
    if canonical == "blocking_native":
        return run_blocking_native(
            fn, args, kwargs, priority=priority,
            timeout_s=_declared_timeout(fn, timeout_s)
            if not kind else float(timeout_s))
    return None, (ROUTE_IO_LANE if canonical == "io"
                  else ROUTE_FARM_LANE)


def _observed_work_recommendations(
        stats: Any) -> list[dict[str, Any]]:
    """Declaration recommendations from observed thread-CPU/wall.

    Accepts the shapes the system already emits: a farm
    ``utilization()`` dict (``observed_work`` keyed by kind), a
    department stats dict with the same key, or a mapping of
    department -> such a dict.  Approximate by construction: the
    ratio is measured over lane slices, so it can name *where to
    look* (unknown work that is cpu-like, io labels that burn a
    core, cpu labels that mostly wait) — it never auto-declares,
    because only the department knows whether its hot callable is
    picklable / affinity-bound / safe to route."""
    recommendations: list[dict[str, Any]] = []

    def _scan(department: str, observed: Any) -> None:
        if not isinstance(observed, dict):
            return
        for kind, vals in sorted(observed.items()):
            if not isinstance(vals, dict):
                continue
            ratio = vals.get("observed_cpu_ratio")
            if ratio is None:
                wall = float(vals.get("wall_s") or 0.0)
                cpu = float(vals.get("thread_cpu_s") or 0.0)
                ratio = (cpu / wall) if wall > 0 else None
            if ratio is None:
                continue
            ratio = float(ratio)
            wall = float(vals.get("wall_s") or 0.0)
            slices = int(vals.get("slices") or 0)
            # Too little evidence: a ratio over milliseconds is
            # noise, not physics.  Labelled, never hidden.
            if wall < 0.05 and slices < 3:
                continue
            canonical = _WORK_KIND_ALIASES.get(
                str(kind).strip().lower(), str(kind))
            rec = ""
            if ratio >= 0.8 and canonical == "unknown":
                rec = ("declare cpu on the hot picklable callables "
                       "(or the pool if homogeneous); unknown "
                       "cpu-like work is GIL-bound on lanes")
            elif ratio >= 0.8 and canonical == "io":
                rec = ("io label looks misdeclared: observed "
                       "cpu-like; review for cpu declaration")
            elif ratio <= 0.2 and canonical == "unknown":
                rec = ("declare io on the hot callables/pool; "
                       "observed work mostly waits")
            elif ratio <= 0.2 and canonical == "cpu":
                rec = ("cpu label mostly waits: review for io "
                       "(process-pool routing may be pure overhead)")
            if rec:
                recommendations.append({
                    "department": department, "kind": canonical,
                    "observed_cpu_ratio": round(ratio, 4),
                    "wall_s": round(wall, 4), "slices": slices,
                    "recommendation": rec, "approximate": True,
                    "basis": "thread-CPU/wall over lane slices "
                             "(cpu-like >= 0.8, io-like <= 0.2; "
                             "min evidence wall >= 0.05s or "
                             ">= 3 slices)"})

    if isinstance(stats, dict):
        if isinstance(stats.get("observed_work"), dict):
            _scan(str(stats.get("department") or "farm"),
                  stats["observed_work"])
        for dept, sub in stats.items():
            if isinstance(sub, dict) and \
                    isinstance(sub.get("observed_work"), dict):
                _scan(str(dept), sub["observed_work"])
    recommendations.sort(key=lambda r: -r["wall_s"])
    return recommendations


def audit_work_kind_declarations(
        root: str | None = None,
        observed_stats: Any = None) -> dict[str, Any]:
    """Static audit of work-kind declarations across the package.

    Line-scan (labelled approximate: it counts declaration-shaped
    text, not runtime behaviour) of ``nomorals/**/*.py`` for
    explicit ``work_kind="..."`` literals, ``@work_kind(...)``
    decorators, ``declare_work_kind(...)`` calls,
    ``__nm_work_kind__`` assignments, executor constructions and
    ``.submit(`` sites — so the gap between routing substrate and
    declared call sites is a measured number, not a vibe.
    Comment-only lines are excluded.  Unrelated ``work_kind``
    domains (``"tv"``/``"film"``) are counted separately, never as
    routing declarations.

    Wave 20: per-department declaration coverage (by kind, with
    ``unknown`` split out — an explicit unknown is a deliberate
    observed door, not routed coverage) plus observed-physics
    recommendations from ``observed_stats`` (farm/department
    stats shape; when omitted and auditing the real package, the
    live shared farm's ``observed_work`` if one already exists —
    the audit never spawns a farm to measure)."""
    import pathlib
    import re
    base = pathlib.Path(root) if root else \
        pathlib.Path(__file__).resolve().parent.parent
    literal = re.compile(r"""work_kind\s*=\s*["']([^"']+)["']""")
    decorator = re.compile(r"""@work_kind\(\s*["']([^"']+)["']""")
    declare_call = re.compile(
        r"""declare_work_kind\([^,)]+,\s*["']([^"']+)["']""")
    known = set(_WORK_KIND_ALIASES) - {""}
    declarations: dict[str, int] = {}
    substrate_declarations = 0
    call_site_declarations = 0
    unrelated: dict[str, int] = {}
    sites: list[dict[str, Any]] = []
    files = submit_sites = executor_sites = process_pool_sites = 0
    by_top: dict[str, dict[str, Any]] = {}
    for path in sorted(base.rglob("*.py")):
        files += 1
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # Comment-only lines are prose, not declarations/sites.
        text = "\n".join(
            line for line in text.splitlines()
            if not line.lstrip().startswith("#"))
        rel = str(path.relative_to(base.parent)) \
            if root is None else str(path.relative_to(base))
        top = rel.split("/")[1] if rel.startswith("nomorals/") \
            and "/" in rel[9:] else rel.split("/")[0]
        bucket = by_top.setdefault(top, {
            "declarations": 0, "declarations_by_kind": {},
            "non_unknown_declarations": 0,
            "unknown_declarations": 0,
            "submit_sites": 0, "executor_sites": 0,
            "process_pool_sites": 0})
        submits = text.count(".submit(") + text.count(".submit_kind(")
        executors = text.count("PriorityLaneExecutor(") \
            + text.count("FarmThreadPoolExecutor(") \
            + text.count("ThreadPoolExecutor(")
        process_pools = text.count("ProcessPoolExecutor(")
        submit_sites += submits
        executor_sites += executors
        process_pool_sites += process_pools
        bucket["submit_sites"] += submits
        bucket["executor_sites"] += executors
        bucket["process_pool_sites"] += process_pools
        substrate = rel in ("nomorals/core/lanes.py",
                            "nomorals/core/farm_executor.py") \
            or rel.startswith("nomorals/polyglot/")
        for pattern, source in ((literal, "work_kind="),
                                (decorator, "@work_kind"),
                                (declare_call, "declare_work_kind")):
            for match in pattern.finditer(text):
                value = match.group(1).strip().lower()
                if value in known:
                    kind = _WORK_KIND_ALIASES[value]
                    declarations[kind] = declarations.get(kind, 0) + 1
                    bucket["declarations"] += 1
                    by_kind = bucket["declarations_by_kind"]
                    by_kind[kind] = by_kind.get(kind, 0) + 1
                    if kind == "unknown":
                        bucket["unknown_declarations"] += 1
                    else:
                        bucket["non_unknown_declarations"] += 1
                    if substrate:
                        substrate_declarations += 1
                    else:
                        call_site_declarations += 1
                    if len(sites) < 200:
                        sites.append({"file": rel, "kind": kind,
                                      "source": source,
                                      "substrate": substrate})
                elif value.replace("_", "").isalpha():
                    unrelated[value] = unrelated.get(value, 0) + 1
        assigned = text.count("__nm_work_kind__ =") \
            + text.count("__nm_work_kind__=")
        if assigned:
            declarations["__nm_work_kind__"] = \
                declarations.get("__nm_work_kind__", 0) + assigned
            bucket["declarations"] += assigned
            by_kind = bucket["declarations_by_kind"]
            by_kind["__nm_work_kind__"] = \
                by_kind.get("__nm_work_kind__", 0) + assigned
            bucket["non_unknown_declarations"] += assigned
            if substrate:
                substrate_declarations += assigned
            else:
                call_site_declarations += assigned
    for bucket in by_top.values():
        execs = bucket["executor_sites"]
        bucket["declarations_by_kind"] = dict(sorted(
            bucket["declarations_by_kind"].items()))
        # Approximate coverage: one pool declaration can cover a
        # whole pool and one callable declaration many submits, so
        # this ratio is a migration gauge, not a proof.  Unknown
        # declarations are excluded from routed coverage.
        bucket["routed_declaration_coverage_of_executor_sites"] = (
            round(min(1.0, bucket["non_unknown_declarations"]
                      / execs), 4) if execs else None)
        bucket["declarations_per_executor_site"] = (
            round(bucket["declarations"] / execs, 4)
            if execs else None)
        bucket["declarations_per_submit_site"] = (
            round(bucket["declarations"] / bucket["submit_sites"], 4)
            if bucket["submit_sites"] else None)
    total_declared = sum(declarations.values())
    non_unknown = sum(v for k, v in declarations.items()
                      if k != "unknown")
    stats = observed_stats
    observed_source = "caller-supplied observed_stats"
    if stats is None and root is None:
        farm = peek_shared_farm()
        if farm is not None:
            try:
                stats = farm.utilization()
                observed_source = "live shared farm utilization()"
            except Exception:  # noqa: BLE001 - audit never breaks
                stats = None
        if stats is None:
            observed_source = ("none (no live farm; pass "
                               "observed_stats to get recommendations)")
    elif stats is None:
        observed_source = "none (pass observed_stats)"
    return {
        "root": str(base), "files_scanned": files,
        "method": "line-scan of declaration-shaped text "
                  "(approximate; runtime classification is "
                  "classify_work)",
        "declarations_by_kind": declarations,
        "total_declarations": total_declared,
        "non_unknown_declarations": non_unknown,
        "unknown_declarations": declarations.get("unknown", 0),
        "substrate_declarations": substrate_declarations,
        "call_site_declarations": call_site_declarations,
        "audit_note": "substrate = lanes/farm_executor/polyglot "
                      "declarations + docstring examples; "
                      "call_site = departments declaring their "
                      "own work (the migration gap); explicit "
                      "unknown = deliberate observed door, not "
                      "routed coverage",
        "unrelated_work_kind_literals": unrelated,
        "submit_sites": submit_sites,
        "executor_construction_sites": executor_sites,
        "process_pool_construction_sites": process_pool_sites,
        "declared_fraction_of_submit_sites": (
            round(total_declared / submit_sites, 4)
            if submit_sites else None),
        "routed_declaration_coverage_of_executor_sites": (
            round(min(1.0, non_unknown / executor_sites), 4)
            if executor_sites else None),
        "by_top_level": dict(sorted(by_top.items())),
        "observed_source": observed_source,
        "observed_recommendations":
            _observed_work_recommendations(stats),
        "sites_sample": sites,
    }

class LaneFull(RuntimeError):
    """A bounded lane is at its pending limit (backpressure)."""


_SIZING_CACHE: dict[tuple, Any] = {}


def _tune_sizing(tune: Any = None, settings: Any = None) -> Any:
    """Sizing envelope from ``tune``/``settings``, else the machine.

    Lazy import: lanes stays importable standalone and never pulls
    config at module load.  The machine-derived envelope is cached
    per relevant-env snapshot so constructing executors is cheap and
    env pins are honoured the moment they change."""
    if tune is not None:
        sizing = getattr(tune, "sizing", None)
        return sizing if sizing is not None else tune
    if settings is not None:
        from .runtune import build_tune
        return build_tune(settings).sizing
    key = tuple(sorted(
        (k, v) for k, v in os.environ.items()
        if k.startswith("NM_RUNTIME_") or k in (
            "NM_PROFILE", "NM_LANES_WORKERS",
            "NM_LANES_INTERACTIVE_RESERVE")))
    cached = _SIZING_CACHE.get(key)
    if cached is None:
        try:
            from .runtune import build_tune
            cached = build_tune(None).sizing
        except Exception:  # noqa: BLE001 - sizing must never break lanes
            cached = None
        _SIZING_CACHE.clear()
        _SIZING_CACHE[key] = cached
    return cached


def _sizing_value(sizing: Any, knob: str) -> int | None:
    if sizing is None:
        return None
    value = getattr(sizing, knob, None)
    if value is None and isinstance(sizing, dict):
        value = sizing.get(knob)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def default_workers(tune: Any = None, settings: Any = None) -> int:
    """Profile-aware default pool width from the runtime tune.

    Precedence: ``NM_LANES_WORKERS`` env pin → explicit ``tune`` →
    ``settings`` tune → detected environment profile + live signals
    (``nomorals.core.runtune.build_tune`` sizing envelope).  Small
    profiles get a narrower background pool but always the fairness
    floor (owner reserve + background room); big machines scale up.
    Capability never adapts — only scheduling width."""
    env = os.environ.get("NM_LANES_WORKERS", "").strip()
    if env:
        try:
            return max(1, int(env))
        except ValueError:
            pass
    width = _sizing_value(_tune_sizing(tune, settings), "lane_workers")
    if width:
        return max(1, width)
    cpu = os.cpu_count() or 4
    return min(32, max(8, cpu * 4))


def default_reserve(tune: Any = None, settings: Any = None) -> int:
    """Owner-interactive reserve from the tune (floor 1 auto).

    ``NM_LANES_INTERACTIVE_RESERVE`` pins it (0 disables, owner
    sovereignty); otherwise the sizing envelope's
    ``lane_interactive_reserve``."""
    env = os.environ.get("NM_LANES_INTERACTIVE_RESERVE", "").strip()
    if env:
        try:
            return max(0, int(env))
        except ValueError:
            pass
    reserve = _sizing_value(_tune_sizing(tune, settings),
                            "lane_interactive_reserve")
    return max(0, reserve) if reserve is not None else 2


@dataclass
class _Job:
    seq: int
    priority: int
    key: str | None
    fn: Callable[..., Any]
    args: tuple
    kwargs: dict
    future: Future
    enqueued_at: float
    label: str = ""
    category: str = ""          # idle category when priority >= IDLE
    slot: bool = True           # consumes a pool concurrency slot
    started: bool = False
    accounted: bool = True      # False for internal idle-slice jobs
    work_kind: str = "unknown"  # io|cpu|blocking_native|unknown
    work_routes: bool = False   # declared cpu/blocking -> off-lane routing
    timeout_s: float = 30.0     # blocking_native sacrificial timeout
    queued: bool = False        # wave 44: in the indexed pending set


@dataclass
class _LaneStats:
    submitted: int = 0
    completed: int = 0
    failed: int = 0
    rejected: int = 0
    wait_total_s: float = 0.0
    wait_max_s: float = 0.0


_POOL_SEQ_LOCK = threading.Lock()
_POOL_SEQ = 0


def _next_pool_uid() -> int:
    global _POOL_SEQ
    with _POOL_SEQ_LOCK:
        _POOL_SEQ += 1
        return _POOL_SEQ


def _env_list(name: str) -> set[str]:
    return {part.strip().lower() for part in
            os.environ.get(name, "").split(",") if part.strip()}


def department_farm_mode(department: str = "") -> tuple[bool, str]:
    """Auto-mode farm decision for one department (owner sovereignty).

    Default: farm — departments feed the shared virtual cores
    instead of spawning private threads.  The owner can flip the
    whole system private (``NM_DEPT_FARM=off``), restrict migration
    to an opt-in list (``NM_DEPT_FARM_ONLY=accounts,finance``), or
    exempt named departments (``NM_DEPT_FARM_EXCLUDE=...``).  An
    explicit ``farm=`` constructor argument beats all of these."""
    dept = str(department or "").strip().lower()
    mode = os.environ.get("NM_DEPT_FARM", "").strip().lower()
    if mode in ("0", "off", "no", "false", "private", "none"):
        return False, "NM_DEPT_FARM=off (owner kill switch)"
    only = _env_list("NM_DEPT_FARM_ONLY")
    if only and dept not in only:
        return False, f"not in NM_DEPT_FARM_ONLY opt-in list"
    if dept and dept in _env_list("NM_DEPT_FARM_EXCLUDE"):
        return False, "in NM_DEPT_FARM_EXCLUDE opt-out list"
    return True, "shared farm (default)"


def _derive_department(explicit: str, thread_name_prefix: str) -> str:
    """Department identity for the virtual core / opt-in lists.

    Explicit ``department=`` wins; else the pool's thread-name
    prefix (``nm-accounts-dept`` -> ``accounts``); else the calling
    module (``nomorals.finance.department`` -> ``finance``), so all
    132 existing construction sites get a stable identity with no
    call-site edits."""
    if explicit:
        return str(explicit).strip().lower()
    prefix = str(thread_name_prefix or "").strip().lower()
    if prefix not in ("", "nm-lane", "lane", "nm"):
        name = prefix[3:] if prefix.startswith("nm-") else prefix
        for suffix in ("-department", "-dept", "-lane", "-owner",
                       "-batch", "-qa"):
            if name.endswith(suffix) and len(name) > len(suffix):
                name = name[: -len(suffix)]
                break
        if name:
            return name
    frame = sys._getframe(1)
    try:
        while frame is not None:
            module = str(frame.f_globals.get("__name__", ""))
            if module != __name__ and not module.startswith(
                    "nomorals.core.lanes"):
                parts = module.split(".")
                if parts[0] == "nomorals" and len(parts) > 1:
                    return parts[1]
                return parts[-1] or "default"
            frame = frame.f_back
    finally:
        del frame
    return "default"


class PriorityLaneExecutor:
    """Concurrent executor with priority lanes and per-key FIFO.

    Wave 16 adapter: by default this pool has **no private
    threads** — it enforces its own semantics (``workers``
    concurrency cap, interactive reserve, per-key FIFO, aging,
    per-lane ``max_pending`` backpressure) in its queue, then
    dispatches eligible jobs onto the shared
    :class:`VirtualCPUFarm` department virtual core
    (``dept:<department>``, stride-weighted by pool cap).  Owner
    (INTERACTIVE) jobs dispatch to the farm's reserved owner lane
    and bypass a full pool cap — the owner never waits behind
    standard/background saturation — except in an explicitly
    serial pool (``workers=1, interactive_reserve=0``), where
    serial execution is the department's own correctness
    invariant, and except behind an earlier same-key job, where
    FIFO is the invariant.  Keys are namespaced per pool instance
    on the farm, so two departments using ``key="chat-1"`` never
    serialise against each other.

    ``farm=False`` keeps private threads (per-department opt-out);
    ``farm=True`` forces the shared farm; ``farm=<VirtualCPUFarm>``
    injects a farm; ``farm_factory=`` is a construction seam.  If
    the farm cannot be built, or dies under a live pool, the pool
    falls back to private threads and says so in
    :meth:`stats` (``backend="private-fallback"`` + reason) —
    work is never lost and farm semantics are never faked.
    ``shutdown()`` never shuts down the shared farm."""

    def __init__(
        self,
        workers: int | None = None,
        *,
        interactive_reserve: int | None = None,
        max_pending: dict[int, int] | None = None,
        aging_s: float | None = None,
        thread_name_prefix: str = "nm-lane",
        tune: Any = None,
        settings: Any = None,
        department: str = "",
        farm: Any = None,
        farm_factory: Callable[..., Any] | None = None,
        work_kind: str = "",
        timeout_s: float = 30.0,
    ) -> None:
        # Wave 19: department-level work declaration.  A pool whose
        # work is uniformly cpu/io/blocking declares once here;
        # per-job explicit kinds and callable declarations still
        # win (see _resolve_classification).
        self._pool_classification = classify_work(explicit=work_kind) \
            if work_kind else _classification(
                "unknown", "unknown", 0.0, "pool declares no kind")
        if work_kind:
            self._pool_classification["source"] = "pool"
        self.work_kind = self._pool_classification["kind"]
        if float(timeout_s) <= 0:
            raise ValueError("timeout_s must be > 0")
        self._timeout_s = float(timeout_s)
        self._kind_route_counts: dict[str, int] = {}
        # Sizing precedence: explicit constructor args → env pins
        # (NM_LANES_WORKERS / NM_LANES_INTERACTIVE_RESERVE) → tune /
        # settings sizing envelope → detected profile + live signals.
        explicit_workers = workers is not None
        self.workers = (max(1, int(workers)) if explicit_workers
                        else default_workers(tune, settings))
        self.sizing_source = (
            "explicit constructor" if explicit_workers
            else "env NM_LANES_WORKERS"
            if os.environ.get("NM_LANES_WORKERS", "").strip()
            else "runtime tune sizing envelope")
        # Background may never take the last `reserve` workers; that
        # is the guarantee the owner-interactive lane always has a
        # department free.  Reserve 0 disables it explicitly.
        if interactive_reserve is None:
            reserve = default_reserve(tune, settings)
            if explicit_workers:
                # A caller who pinned a small pool keeps at least
                # half of it for standard/background work.
                reserve = min(reserve, max(1, self.workers // 2))
        else:
            reserve = int(interactive_reserve)
        self.interactive_reserve = max(
            0, min(reserve, self.workers - 1)) \
            if self.workers > 1 else 0
        # Backpressure bounds per lane; absent/0 = unbounded.
        # Interactive is unbounded unless the owner says otherwise.
        self._max_pending = dict(max_pending or {BACKGROUND: 10000,
                                                  STANDARD: 10000})
        if aging_s is None:
            sizing = _tune_sizing(tune, settings)
            aging_s = float(getattr(sizing, "aging_s", 5.0) or 5.0)
        self.aging_s = max(0.0, float(aging_s))
        self.thread_name_prefix = thread_name_prefix
        self.department = _derive_department(
            department, thread_name_prefix)
        self._uid = _next_pool_uid()
        self._cond = threading.Condition()
        # Wave 44 indexed queue.  The old shape kept one pending
        # list and rescanned it (plus a Future.cancelled() lock
        # per element) on every pick, submit bound-check and
        # dispatch: O(n^2) drain — 1,000 queued trivial jobs took
        # ~4.5s to drain on 2 workers, 4,000 queued submits ~0.55s
        # before any ran.  Now: pending is a seq->job dict with
        # per-priority counters (O(1) bound/stats/fast-path), jobs
        # sit in per-key FIFO deques (keyed) or per-priority
        # deques (unkeyed), and only queue *heads* are candidates,
        # held in one lazy heap per gate class (owner / mid /
        # background / idle — the reserve and cap gates act on
        # whole classes, so a blocked class never hides an
        # eligible one).  Pick is O(log candidates); submit O(1).
        self._pending: dict[int, _Job] = {}
        self._pending_by_priority: dict[int, int] = {}
        self._owner_pending = 0
        self._key_queues: dict[str, deque] = {}
        self._unkeyed_queues: dict[int, deque] = {}
        self._ready_heaps: dict[str, list] = {
            "owner": [], "mid": [], "background": [], "idle": []}
        self._running_keys: set[str] = set()
        self._running = 0           # cap slots dispatched/running
        self._owner_running = 0     # owner-lane bypass jobs
        self._executing = 0
        self._dispatched_by_lane: dict[int, int] = {}
        self._work_kind_counts: dict[str, int] = {}
        self._route_counts: dict[str, int] = {}
        self._seq = 0
        self._shutdown = False
        self._stats: dict[int, _LaneStats] = {}
        self._threads: list[threading.Thread] = []
        # -- backend selection: farm adapter vs private threads ----
        self._farm: Any = None
        self._shared_lease = False
        self.fallback_reason = ""
        self.backend_reason = ""
        if farm is False:
            self.backend = "private"
            self.backend_reason = "farm=False (department opt-out)"
        elif farm is not None and farm is not True:
            self._farm = farm
            self.backend = "farm"
            self.backend_reason = "injected VirtualCPUFarm"
        elif farm_factory is not None:
            try:
                self._farm = farm_factory()
                self.backend = "farm"
                self.backend_reason = "farm_factory"
            except Exception as exc:  # noqa: BLE001 - honest fallback
                self.backend = "private-fallback"
                self.fallback_reason = f"{type(exc).__name__}: {exc}"
        else:
            use_farm, reason = (True, "farm=True (forced)") \
                if farm is True else department_farm_mode(self.department)
            self.backend_reason = reason
            if use_farm:
                try:
                    self._farm = get_shared_farm()
                    self._shared_lease = True
                    self.backend = "farm"
                except Exception as exc:  # noqa: BLE001 - fallback
                    self.backend = "private-fallback"
                    self.fallback_reason = \
                        f"{type(exc).__name__}: {exc}"
            else:
                self.backend = "private"
        if self.backend == "farm":
            # Department virtual core: unbounded pending here —
            # backpressure is this adapter's per-lane bound, and
            # dispatch is capped by `workers`, so the farm queue
            # for one department stays shallow by construction.
            try:
                core = self._farm.core(f"dept:{self.department}",
                                       max_pending=0)
                core.max_pending = 0
            except Exception as exc:  # noqa: BLE001 - honest fallback
                self.backend = "private-fallback"
                self.fallback_reason = f"{type(exc).__name__}: {exc}"
                self._farm = None
                if self._shared_lease:
                    self._shared_lease = False
                    release_shared_farm()
        if self.backend != "farm":
            self._start_private_threads()
        _register_pool(self)

    # -- backend helpers ----------------------------------------------
    @property
    def using_farm(self) -> bool:
        return self.backend == "farm" and self._farm is not None

    @property
    def farm_vcore(self) -> str:
        return f"dept:{self.department}"

    def _start_private_threads(self) -> None:
        self._threads = [
            threading.Thread(target=self._worker, daemon=True,
                             name=f"{self.thread_name_prefix}-{i}")
            for i in range(self.workers)
        ]
        started: list[threading.Thread] = []
        try:
            for t in self._threads:
                t.start()
                started.append(t)
        except BaseException:
            # A starved start must not leak the workers that did
            # start: signal shutdown and join them before the
            # failure propagates to the caller's fallback.
            self._shutdown = True
            with self._cond:
                self._cond.notify_all()
            for t in started:
                t.join(timeout=2.0)
            self._threads = []
            raise

    # -- wave 44 indexed queue -------------------------------------
    @staticmethod
    def _gate_class(priority: int) -> str:
        if priority <= INTERACTIVE:
            return "owner"
        if priority >= IDLE:
            return "idle"
        if priority >= BACKGROUND:
            return "background"
        return "mid"

    def _rank_key(self, job: _Job) -> float:
        """Static heap key whose order is effective-priority order.

        Uncapped effective priority is
        ``priority - (now - enqueued_at) / aging_s``
        ``= (priority + enqueued_at / aging_s) - now / aging_s``,
        so ordering by ``priority + enqueued_at / aging_s`` is
        ordering by effective priority at any instant.  The aging
        cap only flattens fully-aged jobs to one effective value;
        among those, heap order is virtual-arrival order instead
        of seq order — still oldest-wait-first in spirit, and the
        owner (effective <= INTERACTIVE < cap) is never jumped.
        Exact effective priority is recomputed for the <=4 class
        tops at pick time, so cross-class choice is exact."""
        if self.aging_s and job.priority > INTERACTIVE:
            return job.priority + job.enqueued_at / self.aging_s
        return float(job.priority)

    def _push_candidate_locked(self, job: _Job) -> None:
        heapq.heappush(
            self._ready_heaps[self._gate_class(job.priority)],
            (self._rank_key(job), job.seq, job))

    def _is_head_locked(self, job: _Job) -> bool:
        if job.key is not None:
            queue = self._key_queues.get(job.key)
        else:
            queue = self._unkeyed_queues.get(job.priority)
        return bool(queue) and queue[0] is job

    def _enqueue_pending_locked(self, job: _Job, *,
                                front: bool = False) -> None:
        job.queued = True
        self._pending[job.seq] = job
        self._pending_by_priority[job.priority] = \
            self._pending_by_priority.get(job.priority, 0) + 1
        if job.priority <= INTERACTIVE:
            self._owner_pending += 1
        if job.key is not None:
            queue = self._key_queues.setdefault(job.key, deque())
        else:
            queue = self._unkeyed_queues.setdefault(
                job.priority, deque())
        if front:
            queue.appendleft(job)
        else:
            queue.append(job)
        if queue[0] is job and job.key not in self._running_keys:
            self._push_candidate_locked(job)

    def _remove_pending_locked(self, job: _Job, *,
                               advance_keyed: bool = True) -> None:
        """Remove a queued job; advance its queue's candidate."""
        if not job.queued:
            return
        job.queued = False
        self._pending.pop(job.seq, None)
        left = self._pending_by_priority.get(job.priority, 1) - 1
        if left > 0:
            self._pending_by_priority[job.priority] = left
        else:
            self._pending_by_priority.pop(job.priority, None)
        if job.priority <= INTERACTIVE:
            self._owner_pending = max(0, self._owner_pending - 1)
        if job.key is not None:
            queue = self._key_queues.get(job.key)
        else:
            queue = self._unkeyed_queues.get(job.priority)
        if queue:
            if queue[0] is job:
                queue.popleft()
            else:
                try:
                    queue.remove(job)
                except ValueError:
                    pass
            if queue:
                # Unkeyed next head is a candidate at once; keyed
                # next head only when the key is free (pick passes
                # advance_keyed=False: the key is about to run and
                # _finish pushes the head when it frees).
                if job.key is None or (
                        advance_keyed
                        and job.key not in self._running_keys):
                    self._push_candidate_locked(queue[0])
            elif job.key is not None:
                self._key_queues.pop(job.key, None)
            else:
                self._unkeyed_queues.pop(job.priority, None)

    def _note_cancelled(self, job: _Job) -> None:
        """Future done-callback: a cancelled queued job leaves the
        queue immediately (unblocking its key head and shutdown)
        instead of being discovered by a full pending rescan."""
        if not job.future.cancelled():
            return
        with self._cond:
            if not job.queued:
                return
            self._remove_pending_locked(job)
            self._stats.setdefault(
                job.priority, _LaneStats()).completed += 1
            backend = self.backend
            if backend == "farm" or self._shutdown:
                self._cond.notify_all()
            else:
                self._cond.notify(1)
        if backend == "farm":
            self._dispatch()

    def _convert_to_private(self, reason: str,
                            requeue: list[_Job]) -> None:
        """Farm died under a live pool: private threads take over.

        ``requeue`` jobs were dispatched toward the farm but never
        accepted by it; they return to the head of the queue in
        submission order.  Jobs the farm already accepted finish
        there; their completion notifies the private workers."""
        with self._cond:
            if self.backend == "farm":
                self.backend = "private-fallback"
                self.fallback_reason = reason
                _cumulative("fallback_conversions", 1)
                if self._shared_lease:
                    self._shared_lease = False
                    release_shared_farm()
                self._farm = None
                self._start_private_threads()
            for job in sorted(requeue, key=lambda j: j.seq,
                              reverse=True):
                if job.slot:
                    self._running -= 1
                else:
                    self._owner_running -= 1
                self._dispatched_by_lane[job.priority] = max(
                    0, self._dispatched_by_lane.get(job.priority, 0) - 1)
                if job.key is not None:
                    self._running_keys.discard(job.key)
                self._enqueue_pending_locked(job, front=True)
            self._cond.notify_all()

    # -- submission --------------------------------------------------
    def submit(self, fn: Callable[..., Any], *args: Any,
               priority: int = STANDARD, key: str | None = None,
               label: str = "", category: str = "",
               work_kind: str = "", timeout_s: float | None = None,
               **kwargs: Any) -> Future:
        """Queue ``fn``; returns a Future.  Same ``key`` = FIFO serial,
        different keys = parallel.  ``priority`` is a lane constant
        or any int (lower first).  IDLE priority must carry a
        useful-work ``category`` (see :data:`IDLE_CATEGORIES`) —
        unlabelled idle work is refused, never busywork; prefer
        :meth:`submit_idle` for cooperative preemptible idle work."""
        if int(priority) >= IDLE and category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle work must be labelled with a category in "
                f"{IDLE_CATEGORIES}, got {category!r}")
        # Declared work routes by physics (io -> lane, cpu ->
        # native/mesh/process, blocking -> sacrificial);
        # heuristics only label.  See classify_work.
        classification = _resolve_classification(
            fn, work_kind, label, self._pool_classification)
        with self._cond:
            if self._shutdown:
                raise RuntimeError("PriorityLaneExecutor is shut down")
            stats = self._stats.setdefault(priority, _LaneStats())
            bound = self._max_pending.get(priority, 0)
            if bound and self._pending_by_priority.get(
                    priority, 0) >= bound:
                stats.rejected += 1
                raise LaneFull(
                    f"lane {_LANE_NAMES.get(priority, priority)} full "
                    f"({bound} pending); backpressure, retry later")
            self._seq += 1
            job = _Job(seq=self._seq, priority=int(priority),
                       key=str(key) if key is not None else None,
                       fn=fn, args=args, kwargs=kwargs,
                       future=Future(), enqueued_at=time.monotonic(),
                       label=label or getattr(fn, "__name__", ""),
                       category=category,
                       work_kind=classification["kind"],
                       work_routes=bool(classification["off_lane"]),
                       timeout_s=(self._timeout_s if timeout_s is None
                                  else float(timeout_s)))
            self._work_kind_counts[classification["kind"]] = \
                self._work_kind_counts.get(classification["kind"], 0) + 1
            self._enqueue_pending_locked(job)
            job.future.add_done_callback(
                lambda _f, _job=job: self._note_cancelled(_job))
            stats.submitted += 1
            backend = self.backend
            if backend != "farm":
                # One new job needs one worker; notify_all woke the
                # whole pool to rescan the queue under the lock
                # (thundering herd) on every submit.
                self._cond.notify(1)
        _cumulative(f"jobs_submitted_{'farm' if backend == 'farm' else 'private'}", 1)
        if backend == "farm":
            self._dispatch()
        return job.future

    def submit_idle(self, work: Any, *args: Any, category: str,
                    label: str = "", key: str | None = None,
                    work_kind: str = "",
                    **kwargs: Any) -> Future:
        """Labelled, cooperative, preemptible idle work for this
        department (prefetch/indexing/evals/learning/cache-warming/
        speculative).  On the farm it fills otherwise-idle slices
        and yields instantly to real work; it never consumes a
        pool concurrency slot and never delays the owner.  On the
        private fallback it runs in requeued IDLE-priority slices
        — labelled and accounted either way."""
        if category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle category {category!r} not in {IDLE_CATEGORIES}; "
                "idle work must be labelled useful work")
        coop_kind = _cooperative_kind(work, work_kind)
        gen = work(*args, **kwargs) if callable(work) else work
        if not hasattr(gen, "__next__"):
            raise TypeError("idle work must be cooperative (generator) "
                            "so it can yield instantly to real work")
        with self._cond:
            if self._shutdown:
                raise RuntimeError("PriorityLaneExecutor is shut down")
            stats = self._stats.setdefault(IDLE, _LaneStats())
            stats.submitted += 1
            backend = self.backend
        _cumulative(f"idle_submitted_{'farm' if backend == 'farm' else 'private'}", 1)
        if backend == "farm" and self._farm is not None:
            future = self._farm.submit_idle(
                gen, category=category,
                label=label or f"dept:{self.department}:{category}",
                key=(f"pool{self._uid}:{key}" if key else None),
                work_kind=coop_kind)

            with self._cond:
                self._dispatched_by_lane[IDLE] = \
                    self._dispatched_by_lane.get(IDLE, 0) + 1

            def _idle_done(f: Future) -> None:
                with self._cond:
                    self._dispatched_by_lane[IDLE] = max(
                        0, self._dispatched_by_lane.get(IDLE, 0) - 1)
                    s = self._stats.setdefault(IDLE, _LaneStats())
                    if f.cancelled() or f.exception() is None:
                        s.completed += 1
                    else:
                        s.failed += 1
                    self._cond.notify_all()
            future.add_done_callback(_idle_done)
            return future
        # Private fallback: slice + requeue at IDLE priority.
        future = Future()

        def _slice() -> None:
            deadline = time.monotonic() + 0.005
            try:
                while True:
                    try:
                        next(gen)
                    except StopIteration as done:
                        if not future.done():
                            future.set_result(done.value)
                        with self._cond:
                            self._stats[IDLE].completed += 1
                            self._cond.notify_all()
                        return
                    if time.monotonic() >= deadline:
                        break
            except BaseException as exc:  # noqa: BLE001 - own future
                if not future.done():
                    future.set_exception(exc)
                with self._cond:
                    self._stats[IDLE].failed += 1
                    self._cond.notify_all()
                return
            if not future.cancelled():
                # Bypass submit(): pool may be shutting down, but
                # accepted idle work still drains like queued work.
                with self._cond:
                    self._seq += 1
                    self._enqueue_pending_locked(_Job(
                        seq=self._seq, priority=IDLE, key=key,
                        fn=_slice, args=(), kwargs={},
                        future=Future(), enqueued_at=time.monotonic(),
                        label=label or category, category=category, accounted=False))
                    self._cond.notify(1)

        with self._cond:
            self._seq += 1
            self._enqueue_pending_locked(_Job(
                seq=self._seq, priority=IDLE, key=key, fn=_slice,
                args=(), kwargs={}, future=Future(),
                enqueued_at=time.monotonic(),
                label=label or category, category=category, accounted=False))
            self._cond.notify(1)
        return future

    def map(self, fn: Callable[[Any], Any], items: Any, *,
            priority: int = STANDARD,
            key: Callable[[Any], str | None] | None = None,
            work_kind: str = "",
            timeout_s: float | None = None) -> list:
        """Run ``fn`` over ``items`` in parallel; results in input
        order.  ``work_kind=`` declares the whole batch's physics."""
        futures = [self.submit(fn, item, priority=priority,
                               key=key(item) if key else None,
                               work_kind=work_kind,
                               timeout_s=timeout_s)
                   for item in items]
        return [f.result() for f in futures]

    # -- scheduling ----------------------------------------------------
    def _effective(self, job: _Job, now: float) -> float:
        if not self.aging_s or job.priority <= INTERACTIVE:
            return float(job.priority)
        waited = max(0.0, now - job.enqueued_at)
        # Aging lifts background at most to just above interactive,
        # and idle at most to background: starved work eventually
        # runs, but never jumps the owner (or, for idle, real work).
        cap = float(BACKGROUND) if job.priority >= IDLE \
            else float(INTERACTIVE) + 0.5
        return max(cap, job.priority - waited / self.aging_s)

    def _purge_cancelled_locked(self) -> None:
        """Full cancelled sweep — shutdown only (O(pending)).

        The hot path never calls this: cancellation removes a
        queued job via its done-callback (_note_cancelled), and
        pick only ever inspects heap tops.  This remains as the
        belt-and-braces drain check so a cancel racing shutdown
        cannot wedge the wait."""
        for job in list(self._pending.values()):
            if job.future.cancelled():
                self._remove_pending_locked(job)
                self._stats.setdefault(
                    job.priority, _LaneStats()).completed += 1

    def _eligible_classes_locked(self, *, for_dispatch: bool) -> tuple:
        """Gate classes a pick may draw from right now.

        Reserve: background/idle may never take the last
        ``interactive_reserve`` workers.  Dispatch cap: when the
        pool cap is full only owner work may still dispatch
        (owner bypass — INTERACTIVE never waits behind non-owner
        saturation), unless this pool is explicitly serial
        (workers=1, reserve=0), the department's own invariant,
        or owner work already fills the cap (an owner batch keeps
        its width; it queues behind owner work, never behind
        background)."""
        if for_dispatch and self._running >= self.workers:
            owner_dispatched = sum(
                n for prio, n in self._dispatched_by_lane.items()
                if prio <= INTERACTIVE)
            if (owner_dispatched < self.workers
                    and not (self.workers == 1
                             and self.interactive_reserve == 0)):
                return ("owner",)
            return ()
        if (self.interactive_reserve
                and self._running
                >= self.workers - self.interactive_reserve):
            return ("owner", "mid")
        return ("owner", "mid", "background", "idle")

    def _clean_heap_top_locked(self, heap: list) -> _Job | None:
        """Valid candidate at a gate-class heap top, or None.

        Lazy invalidation: entries for jobs no longer queued, no
        longer their queue's head, or behind a running key are
        dropped here (the key's head is re-pushed by _finish when
        the key frees).  A cancelled top that raced its callback
        is removed and counted, exactly as the old purge did."""
        while heap:
            job = heap[0][2]
            if not job.queued or not self._is_head_locked(job) \
                    or job.key in self._running_keys:
                heapq.heappop(heap)
                continue
            if job.future.cancelled():
                heapq.heappop(heap)
                self._remove_pending_locked(job)
                self._stats.setdefault(
                    job.priority, _LaneStats()).completed += 1
                continue
            return job
        return None

    def _pick_locked(self, *, for_dispatch: bool) -> _Job | None:
        """Pop the best eligible candidate (already dequeued).

        Compares only the <=4 gate-class heap tops by exact
        effective priority — O(log candidates), independent of
        backlog depth.  Per-key FIFO holds because only a key
        queue's head is ever a candidate."""
        classes = self._eligible_classes_locked(
            for_dispatch=for_dispatch)
        if not classes:
            return None
        now = time.monotonic()
        best: _Job | None = None
        best_rank: tuple | None = None
        best_heap: list | None = None
        for gate_class in classes:
            heap = self._ready_heaps[gate_class]
            job = self._clean_heap_top_locked(heap)
            if job is None:
                continue
            rank = (self._effective(job, now), job.seq)
            if best_rank is None or rank < best_rank:
                best, best_rank, best_heap = job, rank, heap
        if best is None:
            return None
        heapq.heappop(best_heap)
        self._remove_pending_locked(best, advance_keyed=False)
        return best

    def _dispatch(self) -> None:
        """Move eligible queued jobs onto the farm (farm backend).

        Triggered on submit and on every completion — no dispatcher
        thread.  Fast path: a full cap with no owner work queued
        costs O(1), so batch submission stays cheap."""
        while True:
            with self._cond:
                if self.backend != "farm" or self._farm is None:
                    self._cond.notify_all()
                    return
                if (self._running >= self.workers
                        and not self._owner_pending):
                    return
                job = self._pick_locked(for_dispatch=True)
                if job is None:
                    return
                job.slot = self._running < self.workers
                if job.slot:
                    self._running += 1
                else:
                    self._owner_running += 1
                self._dispatched_by_lane[job.priority] = \
                    self._dispatched_by_lane.get(job.priority, 0) + 1
                if job.key is not None:
                    self._running_keys.add(job.key)
                farm = self._farm
            # Submit outside the pool lock: farm enqueue is quick,
            # but a dying farm must not wedge pool accounting.
            farm_key = (f"pool{self._uid}:{job.key}"
                        if job.key is not None else None)
            try:
                if job.priority <= INTERACTIVE:
                    farm.submit_owner(
                        self._execute, job, key=farm_key,
                        label=f"dept:{self.department}:{job.label}")
                elif job.priority >= IDLE:
                    farm.submit(
                        self._execute, job, vcore=f"idle:{job.category}",
                        priority=job.priority, key=farm_key,
                        label=job.label or job.category,
                        kind=f"idle:{job.category}", max_pending=0)
                else:
                    farm.submit(
                        self._execute, job, vcore=self.farm_vcore,
                        priority=job.priority, key=farm_key,
                        label=job.label,
                        kind=f"dept:{self.department}", max_pending=0)
            except LaneFull:
                # Farm-side backpressure (should not happen with an
                # unbounded dept core): requeue and retry shortly —
                # accepted work is never dropped.
                with self._cond:
                    if job.slot:
                        self._running -= 1
                    else:
                        self._owner_running -= 1
                    self._dispatched_by_lane[job.priority] = max(
                        0, self._dispatched_by_lane.get(
                            job.priority, 0) - 1)
                    if job.key is not None:
                        self._running_keys.discard(job.key)
                    self._enqueue_pending_locked(job, front=True)
                timer = threading.Timer(0.05, self._dispatch)
                timer.daemon = True
                timer.start()
                return
            except Exception as exc:  # noqa: BLE001 - farm died
                self._convert_to_private(
                    f"farm dispatch failed: {type(exc).__name__}: {exc}",
                    [job])
                return

    def _worker(self) -> None:
        """Private-thread backend worker (opt-out / fallback)."""
        while True:
            with self._cond:
                while True:
                    if self._shutdown and not self._pending:
                        return
                    job = self._pick_locked(for_dispatch=False)
                    if job is not None:
                        break
                    self._cond.wait(timeout=0.25)
                job.slot = True
                self._running += 1
                self._dispatched_by_lane[job.priority] = \
                    self._dispatched_by_lane.get(job.priority, 0) + 1
                if job.key is not None:
                    self._running_keys.add(job.key)
            self._execute(job)

    def _record_route(self, kind: str, route: str) -> None:
        with self._cond:
            self._route_counts[route] = \
                self._route_counts.get(route, 0) + 1
            key = f"{kind}:{route}"
            self._kind_route_counts[key] = \
                self._kind_route_counts.get(key, 0) + 1

    def _execute(self, job: _Job) -> None:
        """Run one dispatched job (farm thread or private thread)."""
        with self._cond:
            job.started = True
            self._executing += 1
            stats = self._stats.setdefault(job.priority, _LaneStats())
            wait = time.monotonic() - job.enqueued_at
            stats.wait_total_s += wait
            stats.wait_max_s = max(stats.wait_max_s, wait)
        if not job.future.set_running_or_notify_cancel():
            self._finish(job, failed=False)
            return
        # Wave 28: lane identity in the thread name while the job
        # runs. Farm threads are shared (nm-farm-N) across every
        # department, so a stack sample / thread dump could not say
        # WHICH lane was stuck — the private-thread era named them
        # (nm-group-N). Rename for the job's duration, restore after:
        # diagnostics name the department again, the farm keeps its
        # own name between jobs.
        _thread = threading.current_thread()
        _orig_name = _thread.name
        _suffix = _orig_name.rsplit("-", 1)[-1]
        if _suffix.isdigit() and not _orig_name.startswith(
                self.thread_name_prefix):
            _thread.name = f"{self.thread_name_prefix}-{_suffix}"
        try:
            if job.work_routes:
                # Declared cpu/blocking delegates off-lane while
                # this job holds its cap slot + key (per-key FIFO
                # and pool width stay the invariant; the lane
                # thread waits with the GIL released).  Owner
                # priority reaches the owner process worker /
                # sacrificial reserve slot, never mesh borrowing.
                routed, route = route_declared_work(
                    job.fn, job.args, job.kwargs, kind=job.work_kind,
                    priority=job.priority, timeout_s=job.timeout_s,
                    label=job.label)
                assert routed is not None
                self._record_route(job.work_kind, route)
                result = routed.result()
            else:
                # io and unknown run on the lane: that IS the
                # correct physics for IO, and unknown is observed.
                route = ROUTE_IO_LANE if job.work_kind == "io" \
                    else ROUTE_FARM_LANE
                self._record_route(job.work_kind, route)
                result = job.fn(*job.args, **job.kwargs)
        except BaseException as exc:  # isolation: own future only
            if not job.future.done():
                job.future.set_exception(exc)
            self._finish(job, failed=True)
        else:
            if not job.future.done():
                job.future.set_result(result)
            self._finish(job, failed=False)
        finally:
            _thread.name = _orig_name

    def _finish(self, job: _Job, *, failed: bool) -> None:
        with self._cond:
            if job.started:
                self._executing -= 1
            if job.slot:
                self._running -= 1
            else:
                self._owner_running -= 1
            self._dispatched_by_lane[job.priority] = max(
                0, self._dispatched_by_lane.get(job.priority, 0) - 1)
            if job.key is not None:
                self._running_keys.discard(job.key)
                queue = self._key_queues.get(job.key)
                if queue:
                    # Key freed: its head becomes a candidate.
                    self._push_candidate_locked(queue[0])
            if job.accounted:
                stats = self._stats.setdefault(job.priority, _LaneStats())
                if failed:
                    stats.failed += 1
                else:
                    stats.completed += 1
            backend = self.backend
            if backend == "farm" or self._shutdown:
                self._cond.notify_all()
            else:
                # One slot/key/reserve place freed = one more job
                # can start; waking every worker just serialises
                # them on the lock.
                self._cond.notify(1)
        if job.accounted:
            _cumulative(
                f"jobs_completed_{'farm' if backend == 'farm' else 'private'}", 1)
        if backend == "farm":
            self._dispatch()

    # -- introspection / lifecycle ------------------------------------
    def stats(self) -> dict[str, Any]:
        with self._cond:
            lanes = {}
            for prio, s in sorted(self._stats.items()):
                lanes[_LANE_NAMES.get(prio, str(prio))] = {
                    "submitted": s.submitted, "completed": s.completed,
                    "failed": s.failed, "rejected": s.rejected,
                    "pending": self._pending_by_priority.get(prio, 0),
                    "running": self._dispatched_by_lane.get(prio, 0),
                    "wait_avg_s": round(
                        s.wait_total_s / s.submitted, 4) if s.submitted else 0.0,
                    "wait_max_s": round(s.wait_max_s, 4),
                }
            farm = self._farm
            return {"workers": self.workers,
                    "interactive_reserve": self.interactive_reserve,
                    "sizing_source": self.sizing_source,
                    "backend": self.backend,
                    "backend_reason": self.backend_reason,
                    "fallback_reason": self.fallback_reason or None,
                    "department": self.department,
                    "farm_vcore": self.farm_vcore
                    if self.backend == "farm" else None,
                    "farm_physical_threads": getattr(
                        farm, "physical_threads", None)
                    if farm is not None else None,
                    "private_threads": sum(
                        1 for t in self._threads if t.is_alive()),
                    "thread_name_prefix": self.thread_name_prefix,
                    "running": self._running + self._owner_running,
                    "cap_slots_used": self._running,
                    "owner_running": self._owner_running,
                    "executing": self._executing,
                    "pending": len(self._pending), "lanes": lanes,
                    "work_kind": self.work_kind,
                    "work_kind_counts": dict(self._work_kind_counts),
                    "route_counts": dict(self._route_counts),
                    "actual_route_counts": dict(self._route_counts),
                    "kind_route_counts": dict(
                        self._kind_route_counts),
                    "work_routing": work_routing_stats()}

    def shutdown(self, wait: bool = True) -> None:
        with self._cond:
            already = self._shutdown
            self._shutdown = True
            backend = self.backend
            self._cond.notify_all()
        if not already:
            _mark_pool_closed(self._uid)
            if self._shared_lease:
                self._shared_lease = False
                release_shared_farm()
        if backend == "farm":
            # Queued work drains onto the farm; the shared farm
            # itself is never shut down by one department.
            self._dispatch()
            if wait:
                with self._cond:
                    while True:
                        self._purge_cancelled_locked()
                        if not self._pending and not (
                                self._running + self._owner_running):
                            break
                        self._cond.wait(timeout=0.25)
                        # A completion may have converted us to
                        # private; then private threads drain it.
                        if self.backend != "farm":
                            break
                if self.backend != "farm" and wait:
                    for t in list(self._threads):
                        t.join()
            return
        if wait:
            for t in list(self._threads):
                t.join()

    def __enter__(self) -> "PriorityLaneExecutor":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()



def _self_proof() -> int:
    """Standalone run: concurrency, per-key order, priority jump."""
    import time as _t
    with PriorityLaneExecutor(workers=4, interactive_reserve=1,
                              department="core", work_kind="unknown") as ex:
        start = _t.monotonic()
        futs = [ex.submit(lambda: _t.sleep(0.3), priority=BACKGROUND)
                for _ in range(3)]
        owner = ex.submit(lambda: "owner", priority=INTERACTIVE)
        assert owner.result(timeout=5) == "owner"
        [f.result(timeout=5) for f in futs]
        elapsed = _t.monotonic() - start
        order: list[int] = []
        lock = threading.Lock()

        def rec(n: int) -> None:
            with lock:
                order.append(n)
        [f.result(timeout=5) for f in
         [ex.submit(rec, i, key="chat-1") for i in range(20)]]
        assert order == list(range(20)), order
        print(f"lanes self-proof OK: 3x0.3s background + owner in "
              f"{elapsed:.2f}s (serial would be 0.9s+), per-key FIFO "
              f"preserved, stats={ex.stats()}")
    return 0


# ── Virtual CPU farm ─────────────────────────────────────────────────
# Stephanie's directive: vCPU + farms assisting systems with even
# smaller threads — more space and lanes than the physical host has.
# A VirtualCore is a cheap logical core (a runqueue + accounting, no
# thread): one per department / group / command, created on demand,
# unbounded by default.  Many virtual cores are time-sliced onto few
# physical worker threads (1-2 on a tiny host) by stride scheduling
# with aging; idle physical workers steal from busier virtual cores.
# The owner lane is a reserved, parked thread (plus on-demand owner
# overflow) so owner work never waits behind farm/background/idle
# work even on a 1-thread host.  Idle work (IDLE lane) is cooperative
# generator work sliced by quantum: it fills otherwise-idle slices
# and yields the moment real work arrives — labelled by category,
# never busywork.  Capability is invariant: the same virtual cores,
# lanes, ordering and features exist on 1 thread as on 32; only
# scheduling width adapts.  Honest limit: Python threads share the
# GIL, so virtual cores multiply *lanes/space* and IO/cooperative
# concurrency, not raw CPU parallelism — that comes from borrowing
# process-pool / mesh-peer capacity (workspace.remote_vcpu.BorrowFarm).


@dataclass
class VirtualCore:
    """One logical core: runqueue + fairness/accounting state.

    No thread of its own — that is the point.  100 groups get 100 of
    these on a 2-thread host for the cost of 100 deques."""

    name: str
    weight: float = 1.0
    max_pending: int = 0            # 0 = unbounded (owner sovereignty)
    home_worker: int = 0            # locality hint; stealing overrides
    pass_value: float = 0.0         # stride-scheduling virtual time
    # Wave 44: seq->job dict (was a list rescanned/removed O(n)
    # per pick); len() is the pending count everywhere it is read.
    pending: dict = field(default_factory=dict)
    running: int = 0
    submitted: int = 0
    completed: int = 0
    failed: int = 0
    rejected: int = 0
    stolen_in: int = 0
    stolen_out: int = 0
    slices: int = 0
    busy_s: float = 0.0            # lane-thread wall (synthetic)
    idle_busy_s: float = 0.0
    wait_total_s: float = 0.0
    wait_max_s: float = 0.0
    # Wave 19: off-lane routed work is NOT lane busy time.  Its
    # wall clock (process/mesh/native execution + queueing) is
    # accounted separately so core busy_s stays thread occupancy.
    routed_submitted: int = 0
    routed_completed: int = 0
    routed_failed: int = 0
    routed_wall_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "weight": self.weight,
            "home_worker": self.home_worker,
            "pending": len(self.pending), "running": self.running,
            "submitted": self.submitted, "completed": self.completed,
            "failed": self.failed, "rejected": self.rejected,
            "stolen_in": self.stolen_in, "stolen_out": self.stolen_out,
            "slices": self.slices, "busy_s": round(self.busy_s, 4),
            "idle_busy_s": round(self.idle_busy_s, 4),
            "wait_avg_s": round(self.wait_total_s / self.submitted, 4)
            if self.submitted else 0.0,
            "wait_max_s": round(self.wait_max_s, 4),
            "max_pending": self.max_pending,
            "routed_submitted": self.routed_submitted,
            "routed_completed": self.routed_completed,
            "routed_failed": self.routed_failed,
            "routed_wall_s": round(self.routed_wall_s, 4),
        }


@dataclass
class _FarmJob:
    seq: int
    priority: int
    key: str | None
    vcore: str
    fn: Callable[..., Any] | None
    args: tuple
    kwargs: dict
    future: Future
    enqueued_at: float
    label: str = ""
    kind: str = "work"              # work | idle:<category> | owner
    cost: float = 1.0
    generator: Any = None           # cooperative job state
    cooperative: bool = False
    slices: int = 0
    first_started_at: float | None = None
    work_kind: str = "unknown"
    work_source: str = "unknown"
    route: str = "farm-lane"
    idle_deferred: bool = False
    work_routes: bool = False   # declared cpu/blocking: delegate
    timeout_s: float = 30.0
    queued: bool = False        # wave 44: in the indexed pending set
    runnable_counted: bool = False  # counted in _runnable_real
    cand_token: int = 0         # unkeyed-heap entry generation
    core_obj: Any = None        # cached VirtualCore (pick hot path)


class VirtualCPUFarm:
    """Many virtual cores time-sliced onto few physical threads.

    ``physical_threads`` is the farm width (1-2 simulates / serves a
    tiny host).  The owner lane adds one parked reserved thread —
    counted honestly in :meth:`stats` — plus ephemeral overflow
    threads when the owner submits while the reserved lane is busy
    (owner unlimited; ``owner_overflow=False`` disables).  Virtual
    cores are created on demand by name (``group:<id>``,
    ``dept:<name>``, ``cmd:<name>``, ``idle:<category>``) or via
    :meth:`core`.  Per-key FIFO holds farm-wide; different keys and
    different virtual cores never queue behind each other beyond
    physical width.  Aging promotes waiting work band by band (idle
    caps at BACKGROUND, background caps below INTERACTIVE) so nothing
    starves, and the owner is never jumped.

    ``elastic=True`` (the shared department farm) grows physical
    threads on real demand — a deep queue, or every worker busy
    with work still pending (the nested-submit / cross-department
    blocking shape that deadlocks a fixed shared pool) — up to
    ``max_physical_threads``.  Parked elastic threads cost no CPU;
    utilization accounting integrates capacity over time so growth
    never flatters or hides the busy %.  Fixed-width farms (tiny
    host simulation, proofs) stay exactly fixed.
    """

    def __init__(
        self,
        physical_threads: int = 2,
        *,
        quantum_s: float = 0.005,
        aging_s: float = 5.0,
        default_max_pending: int = 1000,
        owner_overflow: bool = True,
        thread_name_prefix: str = "nm-vfarm",
        elastic: bool = False,
        max_physical_threads: int | None = None,
        shrink_idle_s: float = 30.0,
        host_sampler: HostCpuSampler | None = None,
        idle_ceiling: float | None = None,
        idle_max_defer_s: float | None = None,
    ) -> None:
        self.physical_threads = max(1, int(physical_threads))
        self.initial_physical_threads = self.physical_threads
        self.elastic = bool(elastic)
        self.max_physical_threads = max(
            self.physical_threads,
            int(max_physical_threads) if max_physical_threads
            else self.physical_threads)
        if not self.elastic:
            self.max_physical_threads = self.physical_threads
        self.thread_name_prefix = thread_name_prefix
        # Elastic threads beyond the initial width exit after this
        # long parked with nothing pending (0 = never shrink), so
        # a burst does not permanently inflate capacity accounting
        # or thread memory.  They regrow on demand.
        self.shrink_idle_s = max(0.0, float(shrink_idle_s))
        self.quantum_s = max(0.0005, float(quantum_s))
        self.aging_s = max(0.0, float(aging_s))
        self.default_max_pending = max(0, int(default_max_pending))
        self.owner_overflow = bool(owner_overflow)
        self._cond = threading.Condition()
        # Wave 44: the owner worker waits on its own condition
        # (same underlying lock) so an owner enqueue wakes exactly
        # the reserved thread instead of notify_all-herding every
        # elastic worker into a serialised O(pending log pending)
        # pick scan — the old shape's main serial point.
        self._owner_cond = threading.Condition(self._cond._lock)
        self._cores: dict[str, VirtualCore] = {}
        # Indexed pending (wave 44): seq->job dict + counters +
        # candidate heads only.  Candidates are per-key queue
        # heads (key free) and the top unkeyed job per
        # (vcore, gate class); pick scans candidates, never the
        # whole backlog, and never sorts it.
        self._pending: dict[int, _FarmJob] = {}
        self._pending_owner = 0
        self._pending_real = 0
        self._pending_idle = 0
        self._runnable_real = 0
        self._key_queues: dict[str, deque] = {}
        self._unkeyed_heaps: dict[tuple, list] = {}
        self._cand_owner: dict[Any, _FarmJob] = {}
        self._cand_real: dict[Any, _FarmJob] = {}
        self._cand_idle: dict[Any, _FarmJob] = {}
        self._running_keys: set[str] = set()
        self._held_keys: set[str] = set()   # cooperative, between slices
        self._seq = 0
        self._shutdown = False
        self._started_at = time.monotonic()
        self._window_start = self._started_at
        self._worker_busy_s = [0.0] * self.physical_threads
        self._worker_jobs = [0] * self.physical_threads
        self._owner_busy_s = 0.0
        self._owner_jobs = 0
        self._owner_running = 0
        self._owner_overflow_threads = 0
        self._busy_by_kind: dict[str, float] = {}
        self._steals = 0
        self._preemptions = 0
        self._idle_slices = 0
        # Bounded recent-wait windows (wave 44): the old unbounded
        # lists grew for the life of the process and stats()
        # sorted all of history on every call.
        self._waits: deque = deque(maxlen=4096)
        self._owner_waits: deque = deque(maxlen=4096)
        self._running_workers = 0   # non-owner workers executing
        self._spawned_elastic = 0
        self._last_grow_at = 0.0
        self._grow_timer: threading.Timer | None = None
        # Capacity integral (thread-seconds) for honest busy % when
        # elastic growth changes width mid-window.
        self._capacity_thread_s = 0.0
        self._capacity_last = self._started_at
        # Wave 17 host truth: real capacity + measured host/process
        # CPU over the utilization window; idle admission gate.
        self._host_sampler = host_sampler or HostCpuSampler()
        self._host_capacity = host_cpu_capacity()
        self._window_baseline = self._host_sampler.sample()
        self._gate_baseline = self._window_baseline
        self._gate_metrics: dict[str, Any] = {
            "host_cpu_utilization": None,
            "reason": "no gate sample yet"}
        self._gate_checked_at = 0.0
        if idle_ceiling is None:
            env_ceiling = os.environ.get(
                "NM_IDLE_HOST_CEILING", "").strip()
            try:
                idle_ceiling = float(env_ceiling) if env_ceiling else 0.70
            except ValueError:
                idle_ceiling = 0.70
        # Never target 100%: ceiling is capped at 0.95 even if the
        # owner asks higher — owner/system headroom is the point.
        # (Owner work itself is never capped by this; only idle.)
        self.idle_ceiling = min(0.95, max(0.05, float(idle_ceiling)))
        if idle_max_defer_s is None:
            env_defer = os.environ.get(
                "NM_IDLE_MAX_DEFER_S", "").strip()
            try:
                idle_max_defer_s = float(env_defer) if env_defer else 2.0
            except ValueError:
                idle_max_defer_s = 2.0
        self.idle_max_defer_s = max(0.0, float(idle_max_defer_s))
        self._work_kind_counts: dict[str, int] = {}
        self._route_counts: dict[str, int] = {}
        # Wave 19 truthful routing: actual route (where work ran)
        # and kind x actual-route, separate from the legacy
        # ordering label in _route_counts for keyed jobs.
        self._actual_route_counts: dict[str, int] = {}
        self._kind_route_counts: dict[str, int] = {}
        self._observed: dict[str, dict[str, float]] = {}
        self._idle_running = 0
        self._idle_deferred_jobs = 0
        self._idle_defer_expired = 0
        self.core("owner", max_pending=0)
        self.core("default")
        self._threads = [
            threading.Thread(target=self._worker, args=(i,), daemon=True,
                             name=f"{thread_name_prefix}-{i}")
            for i in range(self.physical_threads)
        ]
        self._owner_thread = threading.Thread(
            target=self._worker, args=(-1,), daemon=True,
            name=f"{thread_name_prefix}-owner")
        for t in [*self._threads, self._owner_thread]:
            t.start()

    # -- virtual cores -------------------------------------------------
    def core(self, name: str, *, weight: float = 1.0,
             max_pending: int | None = None) -> VirtualCore:
        """Get or create a virtual core.  Cheap; no thread spawned."""
        name = str(name or "default")
        with self._cond:
            existing = self._cores.get(name)
            if existing is not None:
                return existing
            # New cores start at the current minimum pass: no catch-up
            # burst, no penalty for arriving late.
            start_pass = min((c.pass_value for c in self._cores.values()),
                             default=0.0)
            core = VirtualCore(
                name=name, weight=max(0.01, float(weight)),
                max_pending=(self.default_max_pending
                             if max_pending is None
                             else max(0, int(max_pending))),
                home_worker=len(self._cores) % self.physical_threads,
                pass_value=start_pass)
            if name == "owner":
                core.max_pending = 0
            self._cores[name] = core
            return core

    def cores(self) -> list[VirtualCore]:
        with self._cond:
            return list(self._cores.values())

    @staticmethod
    def vcore_name(*, vcore: str = "", group: str = "",
                   department: str = "", command: str = "") -> str:
        if vcore:
            return str(vcore)
        if group:
            return f"group:{group}"
        if department:
            return f"dept:{department}"
        if command:
            return f"cmd:{command}"
        return "default"

    def capability_manifest(self) -> dict[str, Any]:
        """Capability invariant: identical on any physical width.

        Only ``physical_threads`` (scheduling width) differs between
        a 1-thread phone and a workstation — same virtual cores,
        lanes, ordering, idle categories, owner guarantee."""
        return {
            "virtual_cores": "unbounded, on demand per group/dept/cmd",
            "lanes": ["interactive(owner)", "standard", "background",
                      "idle"],
            "per_key_fifo": True, "work_stealing": True,
            "time_slicing": "cooperative quantum + stride fairness",
            "aging_anti_starvation": True,
            "owner_reserved_lane": True, "owner_unlimited": True,
            "backpressure_per_vcore": True,
            "idle_categories": list(IDLE_CATEGORIES),
            "borrow_capacity": "process-pool / mesh peers via BorrowFarm",
            "elastic_growth": self.elastic,
            "physical_threads": self.physical_threads,
            # Wave 17: lanes are concurrency/fairness, not compute.
            "work_kinds": list(WORK_KINDS),
            "work_routing": {k: route_for_work(k) for k in WORK_KINDS},
            "work_declaration": "@work_kind('cpu'|'io'|'blocking') "
                                "decorator / pool work_kind= / "
                                "per-job work_kind=",
            "cpu_routes": ["native-inprocess", "mesh-borrowed "
                           "(non-owner, registered seam)",
                           "process-pool", "process-pool-owner",
                           "local-unpicklable"],
            "blocking_routes": ["sacrificial-process (capped + "
                                "owner reserve slot)",
                                "refused-unpicklable"],
            "io_route": "io-lane (lane threads; never sacrificial)",
            "mesh_borrower_registered":
                mesh_borrower_status()["registered"],
            "host_cpu_truth": "lane_busy_fraction (synthetic thread "
                              "occupancy) vs host_cpu_utilization "
                              "(measured /proc/stat delta) vs "
                              "process_cpu_cores, reported separately",
            "idle_ceiling": self.idle_ceiling,
            "subinterpreter_available": _subinterpreter_available(),
        }

    # -- submission ------------------------------------------------------
    def submit(self, fn: Callable[..., Any], *args: Any,
               vcore: str = "", group: str = "", department: str = "",
               command: str = "", priority: int = STANDARD,
               key: str | None = None, label: str = "",
               kind: str = "work", cost: float = 1.0,
               weight: float | None = None,
               max_pending: int | None = None,
               work_kind: str = "", timeout_s: float | None = None,
               **kwargs: Any) -> Future:
        name = self.vcore_name(vcore=vcore, group=group,
                               department=department, command=command)
        if int(priority) <= INTERACTIVE:
            name = "owner" if not vcore else name
            kind = "owner" if kind == "work" else kind
        return self._enqueue(fn, args, kwargs, vcore=name,
                             priority=int(priority), key=key, label=label,
                             kind=kind, cost=cost, weight=weight,
                             max_pending=max_pending,
                             work_kind=work_kind, timeout_s=timeout_s)

    def submit_owner(self, fn: Callable[..., Any], *args: Any,
                     key: str | None = None, label: str = "",
                     work_kind: str = "",
                     timeout_s: float | None = None,
                     **kwargs: Any) -> Future:
        """Owner work: reserved lane, unbounded, never behind farm.
        Explicit cpu/blocking_native owner work routes to real
        processes (declared by the owner, submitted immediately,
        never borrowed to a peer)."""
        return self._enqueue(fn, args, kwargs, vcore="owner",
                             priority=INTERACTIVE, key=key, label=label,
                             kind="owner", cost=1.0, weight=None,
                             max_pending=0, work_kind=work_kind,
                             timeout_s=timeout_s)

    def submit_cooperative(self, work: Any, *args: Any,
                           vcore: str = "", group: str = "",
                           department: str = "", command: str = "",
                           priority: int = STANDARD,
                           key: str | None = None, label: str = "",
                           kind: str = "work", work_kind: str = "",
                           **kwargs: Any) -> Future:
        """Cooperative time-sliced work.

        ``work`` is a generator or a callable returning one; each
        ``yield`` is a slice boundary.  A slice runs at most
        ``quantum_s`` before the job requeues behind other virtual
        cores (and instantly behind owner/standard arrivals), so a
        long job on a 1-thread host never monopolises the thread.
        The generator's return value resolves the Future.
        ``work_kind=`` labels its physics honestly (default
        ``unknown``, observed — wave 19: cooperative work is not
        automatically IO); ``blocking`` is refused because one
        ``next()`` slice can wedge a lane unkillably, which is
        exactly what sacrificial routing exists to prevent."""
        coop_kind = _cooperative_kind(work, work_kind)
        gen = work(*args, **kwargs) if callable(work) else work
        if not hasattr(gen, "__next__"):
            raise TypeError("cooperative work must be a generator or "
                            "a callable returning one")
        name = self.vcore_name(vcore=vcore, group=group,
                               department=department, command=command)
        return self._enqueue(None, (), {}, vcore=name,
                             priority=int(priority), key=key, label=label,
                             kind=kind, cost=1.0, weight=None,
                             max_pending=None, generator=gen,
                             work_kind=coop_kind)

    def submit_idle(self, work: Any, *args: Any, category: str,
                    label: str = "", key: str | None = None,
                    work_kind: str = "",
                    **kwargs: Any) -> Future:
        """Useful idle work, labelled by category, preemptible.

        Must be cooperative (generator): idle work yields its slice
        the moment owner/standard work is waiting.  Unlabelled or
        non-cooperative idle work is refused — no busywork, and no
        idle job that cannot be preempted.  ``work_kind=`` labels
        physics (cpu idle work is gated by measured headroom;
        blocking cooperative work is refused, see
        :meth:`submit_cooperative`)."""
        if category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle category {category!r} not in {IDLE_CATEGORIES}; "
                "idle work must be labelled useful work")
        coop_kind = _cooperative_kind(work, work_kind)
        gen = work(*args, **kwargs) if callable(work) else work
        if not hasattr(gen, "__next__"):
            raise TypeError("idle work must be cooperative (generator) "
                            "so it can yield instantly to real work")
        return self._enqueue(
            None, (), {}, vcore=f"idle:{category}", priority=IDLE,
            key=key, label=label or category, kind=f"idle:{category}",
            cost=1.0, weight=None, max_pending=None, generator=gen,
            work_kind=coop_kind)

    def _record_route_locked(self, kind: str, route: str,
                             legacy_route: str | None = None) -> None:
        """Route accounting under the farm lock.  ``route`` is where
        work actually ran; ``legacy_route`` preserves the wave-17
        ordering label (``local-key-ordered``) in ``route_counts``
        for keyed jobs, whose actual route is in
        ``actual_route_counts`` / ``kind_route_counts``."""
        counted = legacy_route or route
        self._route_counts[counted] = \
            self._route_counts.get(counted, 0) + 1
        self._actual_route_counts[route] = \
            self._actual_route_counts.get(route, 0) + 1
        key = f"{kind}:{route}"
        self._kind_route_counts[key] = \
            self._kind_route_counts.get(key, 0) + 1

    # -- wave 44 indexed queue -------------------------------------
    def _cand_dict(self, priority: int) -> dict:
        if priority <= INTERACTIVE:
            return self._cand_owner
        if priority >= IDLE:
            return self._cand_idle
        return self._cand_real

    def _farm_rank_key(self, job: _FarmJob) -> float:
        if self.aging_s and job.priority > INTERACTIVE:
            return job.priority + job.enqueued_at / self.aging_s
        return float(job.priority)

    def _set_runnable_locked(self, job: _FarmJob, counted: bool) -> None:
        if counted and not job.runnable_counted:
            job.runnable_counted = True
            self._runnable_real += 1
        elif not counted and job.runnable_counted:
            job.runnable_counted = False
            self._runnable_real = max(0, self._runnable_real - 1)

    def _key_head_runnable_locked(self, job: _FarmJob) -> bool:
        """A key-queue head may run: key not running, and not held
        by a cooperative job other than itself between slices."""
        if job.key in self._running_keys:
            return False
        if job.key in self._held_keys:
            return job.cooperative and job.slices > 0
        return True

    def _refresh_unkeyed_candidate_locked(
            self, vcore: str, priority: int) -> None:
        gate = PriorityLaneExecutor._gate_class(priority)
        heap = self._unkeyed_heaps.get((vcore, gate))
        cand_key = ("u", vcore, gate)
        cand = self._cand_dict(priority)
        while heap:
            _k, _seq, token, job = heap[0]
            if job.queued and token == job.cand_token:
                cand[cand_key] = job
                return
            heapq.heappop(heap)
        cand.pop(cand_key, None)
        self._unkeyed_heaps.pop((vcore, gate), None)

    def _enqueue_pending_locked(self, job: _FarmJob, *,
                                front: bool = False) -> bool:
        """Index a pending job; True if it became a candidate."""
        job.queued = True
        job.cand_token += 1
        self._pending[job.seq] = job
        core = self._cores[job.vcore]
        job.core_obj = core
        core.pending[job.seq] = job
        if job.priority <= INTERACTIVE:
            self._pending_owner += 1
        elif job.priority >= IDLE:
            self._pending_idle += 1
        else:
            self._pending_real += 1
            if job.key is None:
                self._set_runnable_locked(job, True)
        if job.key is not None:
            queue = self._key_queues.setdefault(job.key, deque())
            if front:
                queue.appendleft(job)
            else:
                queue.append(job)
            if queue[0] is job and \
                    self._key_head_runnable_locked(job):
                self._cand_dict(job.priority)[("k", job.key)] = job
                if INTERACTIVE < job.priority < IDLE:
                    self._set_runnable_locked(job, True)
                return True
            return False
        gate = PriorityLaneExecutor._gate_class(job.priority)
        heap = self._unkeyed_heaps.setdefault((job.vcore, gate), [])
        heapq.heappush(heap, (self._farm_rank_key(job), job.seq,
                              job.cand_token, job))
        self._refresh_unkeyed_candidate_locked(job.vcore, job.priority)
        return self._cand_dict(job.priority).get(
            ("u", job.vcore, gate)) is job

    def _remove_pending_locked(self, job: _FarmJob, *,
                               advance_keyed: bool = True) -> None:
        if not job.queued:
            return
        job.queued = False
        self._set_runnable_locked(job, False)
        self._pending.pop(job.seq, None)
        core = self._cores.get(job.vcore)
        if core is not None:
            core.pending.pop(job.seq, None)
        if job.priority <= INTERACTIVE:
            self._pending_owner = max(0, self._pending_owner - 1)
        elif job.priority >= IDLE:
            self._pending_idle = max(0, self._pending_idle - 1)
        else:
            self._pending_real = max(0, self._pending_real - 1)
        cand = self._cand_dict(job.priority)
        if job.key is not None:
            if cand.get(("k", job.key)) is job:
                cand.pop(("k", job.key), None)
            queue = self._key_queues.get(job.key)
            if queue:
                if queue[0] is job:
                    queue.popleft()
                else:
                    try:
                        queue.remove(job)
                    except ValueError:
                        pass
                if queue:
                    head = queue[0]
                    if advance_keyed and \
                            self._key_head_runnable_locked(head):
                        self._cand_dict(head.priority)[
                            ("k", job.key)] = head
                        if INTERACTIVE < head.priority < IDLE:
                            self._set_runnable_locked(head, True)
                else:
                    self._key_queues.pop(job.key, None)
        else:
            self._refresh_unkeyed_candidate_locked(
                job.vcore, job.priority)

    def _notify_candidate_locked(self, job: _FarmJob) -> None:
        """Wake exactly the worker class that can run ``job``."""
        if self._shutdown:
            self._cond.notify_all()
            self._owner_cond.notify_all()
        elif job.priority <= INTERACTIVE:
            self._owner_cond.notify(1)
        else:
            self._cond.notify(1)

    def _note_cancelled(self, job: _FarmJob) -> None:
        """Cancelled queued work leaves at once (wave 44).

        The old pick skipped cancelled jobs but never removed
        them: they leaked in pending forever, counted against
        vcore bounds, and blocked farm shutdown worker exit."""
        if not job.future.cancelled():
            return
        with self._cond:
            if not job.queued:
                return
            key = job.key
            self._remove_pending_locked(job)
            core = self._cores.get(job.vcore)
            if core is not None:
                core.completed += 1
            # Wake for the advanced head / drained shutdown.
            head = None
            if key is not None:
                queue = self._key_queues.get(key)
                if queue:
                    head = queue[0]
            if self._shutdown:
                self._cond.notify_all()
                self._owner_cond.notify_all()
            elif head is not None and head.queued:
                self._notify_candidate_locked(head)
            else:
                self._cond.notify(1)
                self._owner_cond.notify(1)

    def _enqueue(self, fn, args, kwargs, *, vcore, priority, key, label,
                 kind, cost, weight, max_pending, generator=None,
                 work_kind: str = "",
                 timeout_s: float | None = None) -> Future:
        if generator is not None:
            coop_kind = normalize_work_kind(work_kind) \
                if work_kind else "unknown"
            classification = _classification(
                coop_kind, "cooperative", 1.0 if work_kind else 0.0,
                "cooperative work labelled by submitter; sliced on "
                "lanes, observed thread-CPU/wall ratio is truth")
            classification["declared"] = bool(work_kind)
            classification["routes"] = False
            classification["off_lane"] = False
        else:
            classification = classify_work(
                fn, explicit=work_kind, label=label)
        effective_timeout = 30.0 if timeout_s is None \
            else float(timeout_s)
        if effective_timeout <= 0:
            raise ValueError("timeout_s must be > 0")
        # Declared cpu/blocking with no ordering key routes straight
        # off-lane — no lane thread held waiting, no GIL contention
        # with the owner lane.  Declared io routes to the lane
        # (wave-19 root fix: it previously fell into the
        # sacrificial branch).  Keyed / idle-priority cpu/blocking
        # becomes a lane job that *delegates* off-lane while
        # holding its key (FIFO preserved, wedge impossible);
        # unpicklable cpu runs on local CPU threads and
        # unpicklable blocking is refused — neither ever runs
        # inline on a lane or submitting thread.
        if (classification["off_lane"] and fn is not None
                and key is None and priority < IDLE):
            with self._cond:
                if self._shutdown:
                    raise RuntimeError("VirtualCPUFarm is shut down")
                core = self.core(vcore, weight=weight or 1.0,
                                 max_pending=max_pending)
                bound = 0 if priority <= INTERACTIVE \
                    else core.max_pending
                if bound and len(core.pending) >= bound:
                    core.rejected += 1
                    raise LaneFull(
                        f"virtual core {vcore} full ({bound} pending)")
                core.submitted += 1
                core.routed_submitted += 1
                core.running += 1
                self._work_kind_counts[classification["kind"]] = \
                    self._work_kind_counts.get(
                        classification["kind"], 0) + 1
            routed, route = route_declared_work(
                fn, args, kwargs, kind=classification["kind"],
                priority=int(priority), timeout_s=effective_timeout,
                label=label)
            assert routed is not None
            with self._cond:
                self._record_route_locked(classification["kind"],
                                          route)
            future: Future = Future()
            started = time.monotonic()

            def _routed_done(done_f: Future, _core=core,
                             _started=started) -> None:
                with self._cond:
                    _core.running -= 1
                    # Routed wall is not lane busy time.
                    _core.routed_wall_s += \
                        time.monotonic() - _started
                    if done_f.cancelled():
                        _core.completed += 1
                        _core.routed_completed += 1
                    elif done_f.exception() is None:
                        _core.completed += 1
                        _core.routed_completed += 1
                    else:
                        _core.failed += 1
                        _core.routed_failed += 1
                    if self._shutdown:
                        self._cond.notify_all()
                        self._owner_cond.notify_all()
                if future.done():
                    return
                if done_f.cancelled():
                    future.cancel()
                elif done_f.exception() is not None:
                    future.set_exception(done_f.exception())
                else:
                    future.set_result(done_f.result())

            routed.add_done_callback(_routed_done)
            return future
        with self._cond:
            if self._shutdown:
                raise RuntimeError("VirtualCPUFarm is shut down")
            core = self.core(vcore, weight=weight or 1.0,
                             max_pending=max_pending)
            if weight:
                core.weight = max(0.01, float(weight))
            bound = 0 if priority <= INTERACTIVE else core.max_pending
            if bound and len(core.pending) >= bound:
                core.rejected += 1
                raise LaneFull(
                    f"virtual core {vcore} full ({bound} pending); "
                    "backpressure, retry later or borrow capacity")
            self._seq += 1
            off_lane = bool(classification["off_lane"]
                            and generator is None)
            job = _FarmJob(
                seq=self._seq, priority=int(priority),
                key=str(key) if key is not None else None, vcore=vcore,
                fn=fn, args=args, kwargs=kwargs, future=Future(),
                enqueued_at=time.monotonic(), label=label, kind=kind,
                cost=max(0.01, float(cost)), generator=generator,
                cooperative=generator is not None,
                work_kind=classification["kind"],
                work_source=classification["source"],
                route=("local-key-ordered" if off_lane
                       and key is not None
                       else ROUTE_IO_LANE
                       if classification["kind"] == "io"
                       and classification["declared"]
                       else ROUTE_FARM_LANE),
                work_routes=off_lane,
                timeout_s=effective_timeout)
            core.submitted += 1
            self._work_kind_counts[job.work_kind] = \
                self._work_kind_counts.get(job.work_kind, 0) + 1
            if not off_lane:
                # Lane routes are known at enqueue; off-lane
                # delegation routes are recorded at execution,
                # where the actual route is decided.
                self._record_route_locked(job.work_kind, job.route)
            # Owner overflow: reserved lane busy (or an owner job
            # already queued for it — the enqueue/pick race) + owner
            # submits again -> ephemeral thread now, never a queue
            # behind anything.
            if (priority <= INTERACTIVE and self.owner_overflow
                    and (self._owner_running > 0
                         or self._pending_owner > 0)
                    and not self._key_blocked_locked(job)):
                self._owner_running += 1
                self._owner_overflow_threads += 1
                if job.key is not None:
                    self._running_keys.add(job.key)
                core.running += 1
                threading.Thread(target=self._run_job, args=(job, -1),
                                 daemon=True,
                                 name="nm-vfarm-owner-overflow").start()
                return job.future
            became_candidate = self._enqueue_pending_locked(job)
            job.future.add_done_callback(
                lambda _f, _job=job: self._note_cancelled(_job))
            # Unkeyed work is runnable even when it is not its
            # core's candidate top (another worker can run it), so
            # it always wakes one worker; keyed work only wakes
            # when it becomes the free head of its key.
            if became_candidate or job.key is None:
                self._notify_candidate_locked(job)
            self._maybe_grow_locked()
            return job.future

    # -- elastic growth (shared department farm) ----------------------
    def _capacity_locked(self, now: float) -> float:
        self._capacity_thread_s += \
            (now - self._capacity_last) * self.physical_threads
        self._capacity_last = now
        return self._capacity_thread_s

    def _spawn_workers_locked(self, count: int) -> None:
        self._capacity_locked(time.monotonic())
        for _ in range(count):
            if self.physical_threads >= self.max_physical_threads:
                break
            index = self.physical_threads
            self.physical_threads += 1
            if index >= len(self._worker_busy_s):
                self._worker_busy_s.append(0.0)
                self._worker_jobs.append(0)
            self._spawned_elastic += 1
            thread = threading.Thread(
                target=self._worker, args=(index,), daemon=True,
                name=f"{self.thread_name_prefix}-{index}")
            self._threads.append(thread)
            thread.start()
        self._last_grow_at = time.monotonic()
        # No notify_all: new threads pick for themselves, and
        # parked workers were already woken per candidate enqueue.

    def _runnable_pending_locked(self) -> int:
        """Pending real work a new worker could actually run.

        Wave 44: an O(1) maintained counter (unkeyed real jobs +
        free key-queue heads), not a full pending rescan with a
        Future.cancelled() lock per element on every enqueue —
        that rescan made batch submission O(n^2) on the elastic
        shared farm.  Growing for key-blocked work would spawn
        threads that can only park, so key-blocked heads are not
        counted until their key frees."""
        return self._runnable_real

    def _maybe_grow_locked(self) -> None:
        """Grow on real demand only: deep queue now, or every
        worker busy with real work still pending (checked again
        after a short timer, so a burst of short jobs does not
        spawn threads it does not need, while blocked/nested work
        — where no completion will ever trigger growth — still
        gets a thread)."""
        if (not self.elastic or self._shutdown
                or self.physical_threads >= self.max_physical_threads):
            return
        pending_real = self._runnable_pending_locked()
        if not pending_real:
            return
        now = time.monotonic()
        if (pending_real >= max(4, self.physical_threads * 2)
                and now - self._last_grow_at >= 0.005):
            self._spawn_workers_locked(min(
                8, max(1, pending_real // 2),
                self.max_physical_threads - self.physical_threads))
            return
        if (self._running_workers >= self.physical_threads
                and self._grow_timer is None):
            timer = threading.Timer(0.01, self._grow_tick)
            timer.daemon = True
            self._grow_timer = timer
            timer.start()

    def _grow_tick(self) -> None:
        with self._cond:
            self._grow_timer = None
            if (self._shutdown or not self.elastic
                    or self.physical_threads
                    >= self.max_physical_threads):
                return
            pending_real = self._runnable_pending_locked()
            if not pending_real:
                return
            if self._running_workers >= self.physical_threads:
                self._spawn_workers_locked(1)
            # Still queued behind busy workers: keep checking —
            # each tick adds at most one thread, so growth tracks
            # sustained demand, not a momentary burst.
            if (self._grow_timer is None
                    and self.physical_threads
                    < self.max_physical_threads):
                timer = threading.Timer(0.01, self._grow_tick)
                timer.daemon = True
                self._grow_timer = timer
                timer.start()

    def _key_blocked_locked(self, job: _FarmJob) -> bool:
        if job.key is None:
            return False
        if job.key in self._running_keys or job.key in self._held_keys:
            return True
        # Any queued job for the key was submitted earlier (this
        # job is not yet enqueued), so FIFO blocks behind it.
        return bool(self._key_queues.get(job.key))

    # -- scheduling --------------------------------------------------------
    def _effective(self, job: _FarmJob, now: float) -> float:
        if job.priority <= INTERACTIVE or not self.aging_s:
            return float(job.priority)
        waited = max(0.0, now - job.enqueued_at)
        cap = float(BACKGROUND) if job.priority >= IDLE \
            else float(INTERACTIVE) + 0.5
        return max(cap, job.priority - waited / self.aging_s)

    def _pick_locked(self, worker: int) -> _FarmJob | None:
        """Best candidate for ``worker`` (wave 44 indexed pick).

        Scans candidate heads only — per-key heads with a free
        key and the top unkeyed job per (vcore, gate class) —
        never the whole backlog, and never sorts it.  Rank is
        unchanged: (aging band, core stride pass, effective
        priority, seq), with same-band home-core locality for
        non-owner workers and work stealing otherwise.

        Idle-gate root fix: when the winning candidate is idle
        work the host-headroom gate denies, fall back to the best
        real candidate instead of parking the worker while real
        work waits (the old shape returned None in that case)."""
        now = time.monotonic()
        aging = self.aging_s

        def scan(candidates, want_home: bool):
            best = None
            best_rank = None
            home = None
            home_rank = None
            for job in candidates:
                if not job.queued:
                    continue
                prio = job.priority
                if prio <= INTERACTIVE or not aging:
                    eff = float(prio)
                else:
                    waited = now - job.enqueued_at
                    if waited < 0.0:
                        waited = 0.0
                    cap = float(BACKGROUND) if prio >= IDLE \
                        else float(INTERACTIVE) + 0.5
                    eff = prio - waited / aging
                    if eff < cap:
                        eff = cap
                core = job.core_obj or self._cores[job.vcore]
                rank = (int(eff // 10), core.pass_value, eff, job.seq)
                if best_rank is None or rank < best_rank:
                    best, best_rank = job, rank
                if want_home and core.home_worker == worker and (
                        home_rank is None or rank < home_rank):
                    home, home_rank = job, rank
            return best, best_rank, home, home_rank

        if worker == -1:
            best, _rank, _h, _hr = scan(
                self._cand_owner.values(), False)
            return best
        real, real_rank, real_home, real_home_rank = scan(
            self._cand_real.values(), True)
        idle, idle_rank, idle_home, idle_home_rank = scan(
            self._cand_idle.values(), True)
        # Combine: global best, with same-band home preference.
        best, best_rank = real, real_rank
        home, home_rank = real_home, real_home_rank
        if idle is not None and (best_rank is None
                                 or idle_rank < best_rank):
            best, best_rank = idle, idle_rank
        if idle_home is not None and (home_rank is None
                                      or idle_home_rank < home_rank):
            home, home_rank = idle_home, idle_home_rank
        chosen = best
        if home is not None and best_rank is not None \
                and home_rank[0] == best_rank[0]:
            chosen = home
        if chosen is not None and chosen.priority >= IDLE:
            if not self._idle_gate_locked(chosen, now):
                # Gate denies idle: run real work instead of
                # parking.  (No real candidate -> park; the wait
                # timeout re-checks the gate / defer expiry.)
                if real is not None and real_home is not None \
                        and real_home_rank[0] == real_rank[0]:
                    return real_home
                return real
        if chosen is not None and chosen.priority < IDLE:
            core = chosen.core_obj or self._cores[chosen.vcore]
            if core.home_worker != worker:
                core.stolen_out += 1
                self._steals += 1
                for c in self._cores.values():
                    if c.home_worker == worker:
                        c.stolen_in += 1
                        break
        return chosen

    def _refresh_gate_metrics_locked(self, now: float) -> None:
        if now - self._gate_checked_at < 0.25:
            return
        self._gate_checked_at = now
        sample = self._host_sampler.sample()
        metrics = self._host_sampler.delta(self._gate_baseline, sample)
        if metrics.get("host_cpu_utilization") is not None:
            self._gate_metrics = metrics
            self._gate_baseline = sample
        elif self._gate_metrics.get("host_cpu_utilization") is None:
            self._gate_metrics = metrics

    def _idle_gate_locked(self, job: _FarmJob, now: float) -> bool:
        # Pressure stops *starting* idle work and collapses idle
        # concurrency; a started cooperative job keeps slicing
        # (quantum-bounded, preemptible by real work, owner reserve
        # intact) instead of starving slice-by-slice — many idle
        # slices are IO waits that burn no CPU at all.
        self._refresh_gate_metrics_locked(now)
        headroom = idle_headroom(
            self._host_capacity, self._gate_metrics,
            ceiling=self.idle_ceiling, idle_running=self._idle_running)
        if headroom["admitted"]:
            return True
        if job.slices > 0:
            # Already running: continue at trickle width 1.
            return self._idle_running < 1
        # Anti-starvation: a never-started idle job deferred past
        # idle_max_defer_s starts anyway (counted), so useful work
        # is delayed by pressure, never starved by it.
        if (self.idle_max_defer_s > 0
                and now - job.enqueued_at >= self.idle_max_defer_s):
            if job.idle_deferred:
                self._idle_defer_expired += 1
                job.idle_deferred = False
            return self._idle_running < 1
        if not job.idle_deferred:
            job.idle_deferred = True
            self._idle_deferred_jobs += 1
        return False

    def idle_headroom_now(self) -> dict[str, Any]:
        """Current idle admission decision (dashboard / registry)."""
        with self._cond:
            self._refresh_gate_metrics_locked(time.monotonic())
            return idle_headroom(
                self._host_capacity, self._gate_metrics,
                ceiling=self.idle_ceiling,
                idle_running=self._idle_running)

    def _worker(self, worker: int) -> None:
        idle_since = time.monotonic()
        while True:
            with self._cond:
                while True:
                    if self._shutdown and not self._pending:
                        return
                    job = self._pick_locked(worker)
                    if job is not None:
                        idle_since = time.monotonic()
                        break
                    if self._shutdown and worker == -1 \
                            and not self._pending_owner:
                        return
                    if (self.elastic and self.shrink_idle_s
                            and worker >= self.initial_physical_threads
                            and worker == self.physical_threads - 1
                            and self.physical_threads
                            > self.initial_physical_threads
                            and not self._pending
                            and time.monotonic() - idle_since
                            >= self.shrink_idle_s):
                        self._capacity_locked(time.monotonic())
                        self.physical_threads -= 1
                        current = threading.current_thread()
                        self._threads = [th for th in self._threads
                                         if th is not current]
                        self._cond.notify_all()
                        return
                    if worker == -1:
                        self._owner_cond.wait(timeout=0.25)
                    else:
                        self._cond.wait(timeout=0.25)
                self._remove_pending_locked(
                    job, advance_keyed=False)
                core = self._cores[job.vcore]
                core.running += 1
                core.pass_value += job.cost / core.weight
                if job.key is not None:
                    self._running_keys.add(job.key)
                    self._held_keys.discard(job.key)
                if worker == -1:
                    self._owner_running += 1
                else:
                    self._running_workers += 1
                if job.priority >= IDLE:
                    self._idle_running += 1
            self._run_job(job, worker)

    def _real_work_waiting_locked(self) -> bool:
        # O(1) counters (wave 44); cancelled jobs are removed by
        # their done-callback, so they no longer linger here.
        return (self._pending_owner + self._pending_real) > 0

    def _run_job(self, job: _FarmJob, worker: int) -> None:
        core = self._cores[job.vcore]
        started = time.monotonic()
        cpu_started = time.thread_time()
        if job.first_started_at is None:
            job.first_started_at = started
            wait = started - job.enqueued_at
            with self._cond:
                core.wait_total_s += wait
                core.wait_max_s = max(core.wait_max_s, wait)
                self._waits.append(wait)
                if job.priority <= INTERACTIVE:
                    self._owner_waits.append(wait)
        if job.slices == 0 and not job.future.set_running_or_notify_cancel():
            self._finish(job, worker, started, failed=False,
                             cpu_started=cpu_started)
            return
        if not job.cooperative:
            try:
                if job.work_routes:
                    # Keyed / idle-priority declared cpu/blocking:
                    # delegate off-lane while holding the key, so
                    # FIFO order holds and a native wedge is in a
                    # killable process, never this lane thread.
                    routed, route = route_declared_work(
                        job.fn, job.args, job.kwargs,  # type: ignore[arg-type]
                        kind=job.work_kind, priority=job.priority,
                        timeout_s=job.timeout_s, label=job.label)
                    assert routed is not None
                    with self._cond:
                        self._record_route_locked(
                            job.work_kind, route,
                            legacy_route=("local-key-ordered"
                                          if job.key is not None
                                          else None))
                    result = routed.result()
                else:
                    result = job.fn(*job.args, **job.kwargs)  # type: ignore[misc]
            except BaseException as exc:  # isolation: own future only
                if not job.future.done():
                    job.future.set_exception(exc)
                self._finish(job, worker, started, failed=True,
                             cpu_started=cpu_started)
            else:
                if not job.future.done():
                    job.future.set_result(result)
                self._finish(job, worker, started, failed=False,
                             cpu_started=cpu_started)
            return
        # Cooperative slice: run yields until quantum expires or real
        # work arrives (idle preemption), then requeue.  The key is
        # held across slices so per-key FIFO completion order holds.
        deadline = started + self.quantum_s
        try:
            while True:
                try:
                    next(job.generator)
                except StopIteration as done:
                    if not job.future.done():
                        job.future.set_result(done.value)
                    self._finish(job, worker, started, failed=False,
                             cpu_started=cpu_started)
                    return
                job.slices += 1
                now = time.monotonic()
                if job.future.cancelled():
                    self._finish(job, worker, started, failed=False,
                             cpu_started=cpu_started)
                    return
                preempt = False
                if job.priority >= IDLE:
                    with self._cond:
                        preempt = self._real_work_waiting_locked()
                if preempt or now >= deadline:
                    with self._cond:
                        if preempt:
                            self._preemptions += 1
                        self._account_slice_locked(job, worker, started, cpu_started)
                        core.running -= 1
                        core.slices += 1
                        if job.priority >= IDLE:
                            self._idle_slices += 1
                        if worker == -1:
                            self._owner_running -= 1
                        else:
                            self._running_workers -= 1
                        if job.priority >= IDLE:
                            self._idle_running = max(
                                0, self._idle_running - 1)
                        if job.key is not None:
                            self._running_keys.discard(job.key)
                            self._held_keys.add(job.key)
                        # Requeue: enqueued_at refreshes so aging does
                        # not let a sliced job hog its band forever;
                        # seq is preserved for per-key FIFO.
                        job.enqueued_at = now
                        became = self._enqueue_pending_locked(
                            job, front=True)
                        if became or preempt or job.key is None:
                            self._notify_candidate_locked(job)
                            if preempt:
                                # Real work is waiting: wake one
                                # more worker for it.
                                self._cond.notify(1)
                    return
        except BaseException as exc:  # noqa: BLE001 - own future only
            if not job.future.done():
                job.future.set_exception(exc)
            self._finish(job, worker, started, failed=True,
                             cpu_started=cpu_started)

    def _account_slice_locked(self, job: _FarmJob, worker: int,
                              started: float,
                              cpu_started: float | None = None) -> None:
        busy = time.monotonic() - started
        if cpu_started is not None:
            # Observed physics: thread CPU vs wall.  IO work shows
            # ratio << 1, CPU work ~1 — this is how unknown/misrouted
            # work teaches the stats instead of being guessed at.
            observed = self._observed.setdefault(
                job.work_kind,
                {"wall_s": 0.0, "thread_cpu_s": 0.0, "slices": 0.0})
            observed["wall_s"] += busy
            observed["thread_cpu_s"] += max(
                0.0, time.thread_time() - cpu_started)
            observed["slices"] += 1
        core = self._cores[job.vcore]
        core.busy_s += busy
        if job.priority >= IDLE:
            core.idle_busy_s += busy
        self._busy_by_kind[job.kind] = \
            self._busy_by_kind.get(job.kind, 0.0) + busy
        if worker == -1:
            self._owner_busy_s += busy
        elif 0 <= worker < self.physical_threads:
            self._worker_busy_s[worker] += busy

    def _finish(self, job: _FarmJob, worker: int, started: float,
                *, failed: bool,
                cpu_started: float | None = None) -> None:
        with self._cond:
            self._account_slice_locked(job, worker, started,
                                       cpu_started)
            if job.priority >= IDLE and worker >= 0:
                self._idle_running = max(0, self._idle_running - 1)
            core = self._cores[job.vcore]
            core.running -= 1
            core.slices += job.slices
            if failed:
                core.failed += 1
            else:
                core.completed += 1
            if worker == -1:
                self._owner_running -= 1
                self._owner_jobs += 1
            elif 0 <= worker < self.physical_threads:
                self._worker_jobs[worker] += 1
                self._running_workers -= 1
            next_head = None
            if job.key is not None:
                self._running_keys.discard(job.key)
                self._held_keys.discard(job.key)
                queue = self._key_queues.get(job.key)
                if queue:
                    next_head = queue[0]
                    if self._key_head_runnable_locked(next_head):
                        self._cand_dict(next_head.priority)[
                            ("k", job.key)] = next_head
                        if INTERACTIVE < next_head.priority < IDLE:
                            self._set_runnable_locked(
                                next_head, True)
            self._spawn_owner_overflow_locked()
            if self._shutdown:
                self._cond.notify_all()
                self._owner_cond.notify_all()
            else:
                # The finishing worker loops and picks same-class
                # work itself; wake one peer for gate/trickle
                # changes and the cross-class key head, if any.
                if worker >= 0:
                    self._cond.notify(1)
                if next_head is not None and next_head.queued:
                    self._notify_candidate_locked(next_head)

    def _spawn_owner_overflow_locked(self) -> None:
        """Pending owner work + busy reserved lane -> overflow now.

        Enqueue-time overflow cannot cover jobs dispatched from a
        completion callback while the finishing job's key is still
        held farm-side (department adapter dispatch): those queue
        as pending owner jobs, and without this hook they would
        wait for the reserved thread even though their key just
        freed and overflow capacity exists — serialising owner
        work that should run in parallel."""
        if not self.owner_overflow or self._shutdown:
            return
        if self._owner_running <= 0:
            return  # reserved lane free; its worker picks next
        # Candidates only (wave 44): key heads with a free key and
        # unkeyed tops; removing one refreshes the next unkeyed
        # top, so an unkeyed owner burst still all overflows.
        while self._cand_owner:
            job = next(iter(self._cand_owner.values()))
            if not job.queued:
                self._cand_owner.pop(
                    next(iter(self._cand_owner)), None)
                continue
            self._remove_pending_locked(job, advance_keyed=False)
            core = self._cores[job.vcore]
            core.running += 1
            self._owner_running += 1
            self._owner_overflow_threads += 1
            if job.key is not None:
                self._running_keys.add(job.key)
            threading.Thread(target=self._run_job, args=(job, -1),
                             daemon=True,
                             name="nm-vfarm-owner-overflow").start()

    # -- introspection -----------------------------------------------------
    def pending_count(self, *, include_idle: bool = True) -> int:
        with self._cond:
            total = self._pending_owner + self._pending_real
            return total + self._pending_idle if include_idle \
                else total

    def utilization(self) -> dict[str, Any]:
        """Truthful utilization since start or last window mark.

        Three numbers, never conflated (wave 17 correction):

        * ``lane_busy_fraction`` — farm worker-thread occupancy,
          wall-clock including IO waits.  Synthetic scheduling
          metric; a lane asleep on IO is "busy" here while the
          host CPU idles.  This is what wave 15/16 called
          ``busy_pct`` (the synthetic 99.3%).
        * ``host_cpu_utilization`` — measured /proc/stat delta over
          the window, or None with a reason.  Actual host vCPU use.
        * ``process_cpu_cores`` — cores this process actually
          burned (process_time delta / wall).

        ``busy_pct``/``idle_pct`` remain as deprecated aliases of the
        lane numbers, labelled as such in ``deprecated_aliases``."""
        with self._cond:
            now = time.monotonic()
            window = max(0.001, now - self._window_start)
            farm_busy = sum(self._worker_busy_s)
            capacity = max(0.001, self._capacity_locked(now))
            lane_busy = min(1.0, farm_busy / capacity)
            idle_work = sum(v for k, v in self._busy_by_kind.items()
                            if k.startswith("idle:"))
            baseline = self._window_baseline
            host_capacity = dict(self._host_capacity)
            observed = {k: dict(v) for k, v in self._observed.items()}
            snapshot = {
                "window_s": round(window, 3),
                "physical_threads": self.physical_threads,
                "owner_reserved_threads": 1,
                "owner_overflow_threads": self._owner_overflow_threads,
                "virtual_cores": len(self._cores),
                # Truthful names first.
                "lane_busy_fraction": round(lane_busy, 4),
                "lane_busy_pct": round(100.0 * lane_busy, 2),
                "lane_idle_fraction": round(1.0 - lane_busy, 4),
                "lane_idle_pct": round(100.0 * (1.0 - lane_busy), 2),
                "lane_busy_is_synthetic": True,
                "lane_busy_meaning": "farm worker-thread occupancy "
                    "(wall-clock, includes IO waits) — concurrency/"
                    "fairness, NOT host CPU utilization",
                # Deprecated aliases, labelled, for old dashboards.
                "busy_pct": round(100.0 * lane_busy, 2),
                "idle_pct": round(100.0 * (1.0 - lane_busy), 2),
                "deprecated_aliases": {
                    "busy_pct": "lane_busy_pct (deprecated: thread "
                                "occupancy, not host CPU)",
                    "idle_pct": "lane_idle_pct (deprecated)"},
                "farm_busy_s": round(farm_busy, 4),
                "owner_busy_s": round(self._owner_busy_s, 4),
                "idle_work_busy_s": round(idle_work, 4),
                "idle_work_share_of_busy_pct": round(
                    100.0 * idle_work / farm_busy, 2) if farm_busy else 0.0,
                "busy_by_kind_s": {k: round(v, 4) for k, v in
                                   sorted(self._busy_by_kind.items())},
                "worker_busy_s": [round(v, 4) for v in
                                  self._worker_busy_s[
                                      :self.physical_threads]],
                "worker_jobs": list(
                    self._worker_jobs[:self.physical_threads]),
                "owner_jobs": self._owner_jobs,
                "pending": len(self._pending),
                "pending_real": self._pending_owner
                + self._pending_real,
                "pending_idle": self._pending_idle,
                "steals": self._steals,
                "preemptions": self._preemptions,
                "idle_slices": self._idle_slices,
                "elastic": self.elastic,
                "initial_physical_threads":
                    self.initial_physical_threads,
                "max_physical_threads": self.max_physical_threads,
                "spawned_elastic_threads": self._spawned_elastic,
                "running_workers": self._running_workers,
                "capacity_thread_s": round(capacity, 4),
                "work_kind_counts": dict(self._work_kind_counts),
                "route_counts": dict(self._route_counts),
                "actual_route_counts": dict(
                    self._actual_route_counts),
                "kind_route_counts": dict(self._kind_route_counts),
                "route_counts_note": "keyed off-lane jobs count "
                    "under legacy local-key-ordered here; "
                    "actual_route_counts/kind_route_counts name "
                    "where work really ran",
                "work_routing": work_routing_stats(),
                "idle_running": self._idle_running,
                "idle_deferred_jobs": self._idle_deferred_jobs,
                "idle_defer_expired": self._idle_defer_expired,
                "idle_ceiling": self.idle_ceiling,
                "host_capacity": host_capacity,
            }
        # Host measurement outside the farm lock (file IO).
        host = self._host_sampler.delta(baseline)
        effective = float(host_capacity.get("effective_cpus") or 1.0)
        snapshot["host"] = host
        snapshot["host_cpu_utilization"] = host.get(
            "host_cpu_utilization")
        snapshot["host_cpu_utilization_pct"] = (
            round(100.0 * host["host_cpu_utilization"], 2)
            if host.get("host_cpu_utilization") is not None else None)
        snapshot["host_steal_fraction"] = host.get(
            "host_steal_fraction")
        snapshot["host_iowait_fraction"] = host.get(
            "host_iowait_fraction")
        snapshot["process_cpu_cores"] = host.get("process_cpu_cores")
        snapshot["children_cpu_cores"] = host.get("children_cpu_cores")
        snapshot["process_cpu_fraction_of_effective"] = (
            round(host["process_cpu_cores"] / effective, 4)
            if host.get("process_cpu_cores") is not None else None)
        snapshot["effective_cpus"] = effective
        snapshot["owner_reserve_cpus"] = host_capacity.get(
            "owner_reserve_cpus")
        snapshot["idle_headroom"] = idle_headroom(
            host_capacity, host, ceiling=self.idle_ceiling,
            idle_running=snapshot["idle_running"])
        observed_out: dict[str, Any] = {}
        for kind_name, vals in sorted(observed.items()):
            wall = vals["wall_s"]
            ratio = (vals["thread_cpu_s"] / wall) if wall > 0 else None
            observed_out[kind_name] = {
                "wall_s": round(wall, 4),
                "thread_cpu_s": round(vals["thread_cpu_s"], 4),
                "slices": int(vals["slices"]),
                "observed_cpu_ratio": (round(ratio, 4)
                                       if ratio is not None else None),
                "observed_physics": (
                    "cpu-like" if ratio is not None and ratio >= 0.8
                    else "io-like" if ratio is not None and ratio <= 0.2
                    else "mixed/unknown"),
            }
        snapshot["observed_work"] = observed_out
        host_pct = snapshot["host_cpu_utilization_pct"]
        snapshot["status_text"] = (
            f"host CPU {'unmeasured' if host_pct is None else f'{host_pct:.1f}%'} "
            f"of {effective:g} effective vCPU(s) | process "
            f"{snapshot['process_cpu_cores']} core(s) | lane occupancy "
            f"{snapshot['lane_busy_pct']:.1f}% (synthetic thread "
            f"occupancy incl. IO waits, not CPU) | "
            f"{snapshot['virtual_cores']} vcores on "
            f"{snapshot['physical_threads']} lane threads + owner reserve")
        return snapshot

    def mark_utilization_window(self) -> dict[str, Any]:
        """Return utilization so far and reset the window (before/after)."""
        snap = self.utilization()
        with self._cond:
            now = time.monotonic()
            self._window_start = now
            self._capacity_thread_s = 0.0
            self._capacity_last = now
            self._worker_busy_s = [0.0] * max(
                self.physical_threads, len(self._worker_busy_s))
            self._owner_busy_s = 0.0
            self._busy_by_kind = {}
            self._window_baseline = self._host_sampler.sample()
            self._host_capacity = host_cpu_capacity()
            self._observed = {}
        return snap

    @staticmethod
    def _pct(values: list[float], q: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        return ordered[min(len(ordered) - 1, int(q * len(ordered)))]

    def stats(self) -> dict[str, Any]:
        with self._cond:
            cores = {name: c.to_dict()
                     for name, c in sorted(self._cores.items())}
            waits = list(self._waits)
            owner_waits = list(self._owner_waits)
        return {
            "physical_threads": self.physical_threads,
            "total_threads": self.physical_threads + 1
            + self._owner_overflow_threads,
            "virtual_cores": len(cores),
            "quantum_s": self.quantum_s, "aging_s": self.aging_s,
            "capability": self.capability_manifest(),
            "utilization": self.utilization(),
            "wait_p50_ms": round(1000 * self._pct(waits, 0.50), 3),
            "wait_p95_ms": round(1000 * self._pct(waits, 0.95), 3),
            "wait_max_ms": round(1000 * max(waits, default=0.0), 3),
            "owner_wait_p95_ms": round(
                1000 * self._pct(owner_waits, 0.95), 3),
            "owner_wait_max_ms": round(
                1000 * max(owner_waits, default=0.0), 3),
            "cores": cores,
        }

    def shutdown(self, wait: bool = True) -> None:
        with self._cond:
            self._shutdown = True
            timer, self._grow_timer = self._grow_timer, None
            self._cond.notify_all()
            self._owner_cond.notify_all()
        if timer is not None:
            timer.cancel()
        if wait:
            for t in [*self._threads, self._owner_thread]:
                t.join(timeout=10)

    def __enter__(self) -> "VirtualCPUFarm":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


# ── Shared department farm + pool registry (wave 16) ─────────────────
# One process-wide VirtualCPUFarm that every department pool rides
# by default.  Before wave 16 each of the 132 PriorityLaneExecutor
# sites spawned its own private threads and the farm sat idle
# between chat turns; now department work itself feeds the virtual
# cores, idle slices fill with labelled idle work, and the
# dashboard (department_pool_stats) shows migrated vs private vs
# fallback pools with honest thread accounting.  The shared farm
# is elastic: initial width from the runtime sizing envelope,
# growing on sustained real demand up to NM_FARM_MAX_THREADS so
# migrating departments never designs concurrency down — a small
# host gets the same departments, lanes and ordering, scheduled
# onto fewer threads, with borrowing as the CPU escape hatch.

_SHARED_FARM: VirtualCPUFarm | None = None
_SHARED_LOCK = threading.Lock()
_SHARED_LEASES = 0
_REGISTRY_LOCK = threading.Lock()
_POOL_REGISTRY: dict[int, dict[str, Any]] = {}
_CUMULATIVE: dict[str, int] = {}


def _cumulative(key: str, delta: int) -> None:
    with _REGISTRY_LOCK:
        _CUMULATIVE[key] = _CUMULATIVE.get(key, 0) + delta


def get_shared_farm(physical_threads: int | None = None,
                    max_physical_threads: int | None = None,
                    ) -> VirtualCPUFarm:
    """The process-wide department farm, created on first use.

    Width: ``NM_FARM_THREADS`` pin, else the larger of the
    caller's hint and the runtime sizing envelope's lane width
    (capped at 64 initial threads).  Elastic ceiling:
    ``NM_FARM_MAX_THREADS``, else ``max_physical_threads``, else
    ``min(256, max(64, cpu*32))`` — IO concurrency departments
    had from private pools is preserved by growth, not capped
    by the initial width.  Each call takes a lease; the farm
    stays warm at zero leases (parked threads cost no CPU) until
    :func:`shutdown_shared_farm`."""
    global _SHARED_FARM, _SHARED_LEASES
    with _SHARED_LOCK:
        farm = _SHARED_FARM
        if farm is not None and not farm._shutdown:
            _SHARED_LEASES += 1
            return farm
        env_width = os.environ.get("NM_FARM_THREADS", "").strip()
        if env_width:
            try:
                width = max(1, int(env_width))
            except ValueError:
                width = 0
        else:
            width = 0
        if not width:
            # Initial width is a starting point, not a cap: elastic
            # growth + shrink track real demand, so start near CPU
            # width instead of the per-pool lane width (which would
            # park a dozen threads and dilute utilization).
            # Wave 17: size from *effective* CPUs (affinity/cgroup
            # quota/cpuset), not raw cpu_count — a container limited
            # to 1 core on a 64-core host must not pretend otherwise.
            # Lane threads are IO concurrency (elastic growth covers
            # bursts); CPU-bound width lives in the process pool,
            # sized effective-minus-owner-reserve.
            effective = host_cpu_capacity()["effective_cpus"]
            width = max(2, min(default_workers(), 32,
                               max(4, int(effective * 2)),
                               int(physical_threads or 32)))
        env_max = os.environ.get("NM_FARM_MAX_THREADS", "").strip()
        if env_max:
            try:
                ceiling = max(width, int(env_max))
            except ValueError:
                ceiling = width
        elif max_physical_threads:
            ceiling = max(width, int(max_physical_threads))
        else:
            effective = host_cpu_capacity()["effective_cpus"]
            ceiling = max(width, min(256, max(
                64, int(effective * 32))))
        farm = VirtualCPUFarm(
            physical_threads=width, elastic=ceiling > width,
            max_physical_threads=ceiling,
            thread_name_prefix="nm-farm")
        _SHARED_FARM = farm
        _SHARED_LEASES += 1
        return farm


def peek_shared_farm() -> VirtualCPUFarm | None:
    """Existing shared farm or None — never creates one (dashboard)."""
    with _SHARED_LOCK:
        farm = _SHARED_FARM
        return farm if farm is not None and not farm._shutdown else None


def release_shared_farm() -> None:
    """Drop one lease.  The farm stays warm for the next pool."""
    global _SHARED_LEASES
    with _SHARED_LOCK:
        _SHARED_LEASES = max(0, _SHARED_LEASES - 1)


def shutdown_shared_farm(wait: bool = True) -> bool:
    """Shut the shared farm down (tests, process teardown).

    Live farm-backed pools fall back to private threads on their
    next dispatch — accepted work is never lost.  Returns True
    when a farm was actually shut down."""
    global _SHARED_FARM, _SHARED_LEASES
    with _SHARED_LOCK:
        farm, _SHARED_FARM = _SHARED_FARM, None
        _SHARED_LEASES = 0
    if farm is None:
        return False
    farm.shutdown(wait=wait)
    return True


def _recompute_dept_weight(department: str) -> None:
    """Stride weight for a department core = summed concurrency
    cap of its active farm pools (clamped), preserving the
    relative throughput private pools had when the farm is
    saturated.  Fairness is per department, not per pool."""
    farm = peek_shared_farm()
    if farm is None:
        return
    with _REGISTRY_LOCK:
        cap = sum(rec["workers"] for rec in _POOL_REGISTRY.values()
                  if rec["department"] == department
                  and not rec["closed"] and rec["backend"] == "farm")
    try:
        core = farm.core(f"dept:{department}", max_pending=0)
        core.weight = float(max(1, min(cap, 64)))
    except Exception:  # noqa: BLE001 - weighting never breaks pools
        pass


def _register_pool(pool: PriorityLaneExecutor) -> None:
    record = {
        "uid": pool._uid, "department": pool.department,
        "backend": pool.backend, "workers": pool.workers,
        "interactive_reserve": pool.interactive_reserve,
        "thread_name_prefix": pool.thread_name_prefix,
        "created_at": time.time(), "closed": False,
        "ref": weakref.ref(pool, lambda _r, uid=pool._uid:
                           _mark_pool_closed(uid)),
    }
    with _REGISTRY_LOCK:
        _POOL_REGISTRY[pool._uid] = record
        # Prune old closed records; cumulative counters keep totals.
        closed = [uid for uid, rec in _POOL_REGISTRY.items()
                  if rec["closed"]]
        for uid in closed[:-1024] if len(closed) > 1024 else []:
            del _POOL_REGISTRY[uid]
        key = {"farm": "pools_created_farm",
               "private": "pools_created_private"}.get(
                   pool.backend, "pools_created_fallback")
        _CUMULATIVE[key] = _CUMULATIVE.get(key, 0) + 1
        if pool.backend == "farm":
            _CUMULATIVE["private_threads_avoided_cumulative"] = \
                _CUMULATIVE.get("private_threads_avoided_cumulative", 0) \
                + pool.workers
    if pool.backend == "farm":
        _recompute_dept_weight(pool.department)


def _mark_pool_closed(uid: int) -> None:
    with _REGISTRY_LOCK:
        record = _POOL_REGISTRY.get(uid)
        if record is None or record["closed"]:
            return
        record["closed"] = True
        department = record["department"]
    _recompute_dept_weight(department)


def department_pool_stats() -> dict[str, Any]:
    """Utilization-dashboard data for department pool migration.

    Active pools by backend, per-department caps/queues, honest
    thread accounting (private threads avoided by active farm
    pools minus the shared farm's actual threads), cumulative
    migration counters, and the shared farm's utilization when it
    exists.  Never creates the farm just to report on it."""
    with _REGISTRY_LOCK:
        records = [dict(rec) for rec in _POOL_REGISTRY.values()]
        cumulative = dict(_CUMULATIVE)
    active = [rec for rec in records if not rec["closed"]]
    departments: dict[str, dict[str, Any]] = {}
    for rec in active:
        dept = departments.setdefault(rec["department"], {
            "active_pools": 0, "farm_pools": 0, "private_pools": 0,
            "fallback_pools": 0, "workers_cap": 0, "pending": 0,
            "running": 0, "submitted": 0, "completed": 0,
            "failed": 0})
        dept["active_pools"] += 1
        dept[{"farm": "farm_pools", "private": "private_pools"}.get(
            rec["backend"], "fallback_pools")] += 1
        dept["workers_cap"] += rec["workers"]
        pool = rec["ref"]()
        if pool is not None:
            try:
                st = pool.stats()
            except Exception:  # noqa: BLE001 - dashboard never breaks
                continue
            # Backend can convert farm -> fallback mid-life.
            if st["backend"] != rec["backend"]:
                dept[{"farm": "farm_pools",
                      "private": "private_pools"}.get(
                          rec["backend"], "fallback_pools")] -= 1
                dept[{"farm": "farm_pools",
                      "private": "private_pools"}.get(
                          st["backend"], "fallback_pools")] += 1
            dept["pending"] += st["pending"]
            dept["running"] += st["running"]
            for field in ("work_kind_counts", "kind_route_counts"):
                bucket = dept.setdefault(field, {})
                for key, value in st.get(field, {}).items():
                    bucket[key] = bucket.get(key, 0) + value
            for lane in st["lanes"].values():
                dept["submitted"] += lane["submitted"]
                dept["completed"] += lane["completed"]
                dept["failed"] += lane["failed"]
    farm_pools = sum(d["farm_pools"] for d in departments.values())
    private_pools = sum(d["private_pools"]
                        for d in departments.values())
    fallback_pools = sum(d["fallback_pools"]
                         for d in departments.values())
    avoided = sum(rec["workers"] for rec in active
                  if rec["backend"] == "farm")
    farm = peek_shared_farm()
    farm_threads = 0
    utilization = None
    if farm is not None:
        util = farm.utilization()
        utilization = util
        farm_threads = (util["physical_threads"]
                        + util["owner_reserved_threads"]
                        + util["owner_overflow_threads"])
    with _SHARED_LOCK:
        leases = _SHARED_LEASES
    return {
        "active_pools": len(active),
        "active_farm_pools": farm_pools,
        "active_private_pools": private_pools,
        "active_fallback_pools": fallback_pools,
        "active_departments": len(departments),
        "departments": dict(sorted(departments.items())),
        "private_threads_avoided_active": avoided,
        "shared_farm_threads": farm_threads,
        "net_threads_saved_active": avoided - farm_threads,
        "shared_farm_leases": leases,
        "shared_farm_utilization": utilization,
        "env_mode": os.environ.get("NM_DEPT_FARM", "") or "default-farm",
        "cumulative": cumulative,
        "work_routing": work_routing_stats(),
    }


if __name__ == "__main__":
    raise SystemExit(_self_proof())
