"""Injectable clock (ARCHITECTURE.md §3, corrected).

There is no single global clock in the codebase: ``time.time()`` appears
in logic paths across ``core/``, ``memory/``, ``llm/`` and elsewhere.
This module is the one injectable clock those paths should use, so
decay, backoff, TTLs and schedules are unit-testable at arbitrary
speed without patching ``time`` globally.

Options (user-configurable, all valid — pick per call site):

* :class:`SystemClock` (default) — real wall + monotonic time.
* :class:`FakeClock` — deterministic, manually advanced; for tests.
* Any object with ``now() -> float`` and ``monotonic() -> float``
  (the :class:`Clock` protocol) — pass it as ``clock=`` to
  :class:`~nomorals.core.policy.Policy`,
  :class:`~nomorals.core.process_isolation.run_isolated`, etc.

``core/policy.py`` used to define its own private ``_DefaultClock``;
it now re-exports :class:`SystemClock` and accepts any
:class:`Clock`.

Wave 64 adds the call-site inventory (:func:`clock_inventory`):
every direct ``time.time()`` / ``time.monotonic()`` /
``datetime.now()`` site in the tree is classified by shape —
wall timestamp (epoch stored/displayed/compared against a stored
epoch: wall is CORRECT there, monotonic would break restart),
duration anchor/elapsed (in-process interval: must ride
monotonic, a wall jump corrupts it), or wall read of unshaped
purpose.  The inventory is the honest ledger behind the
clock-skew drill claim: scheduling departments must show zero
duration-shaped wall sites, and the tree-wide duration/unshaped
counts are ratcheted in tests so they can only shrink.
"""

from __future__ import annotations

import time
from typing import Protocol, runtime_checkable

__all__ = ["Clock", "SystemClock", "FakeClock",
           "wall_now", "mono_now", "deadline_after", "remaining",
           "ClockSite", "classify_clock_line", "scan_clock_sites",
           "clock_inventory", "clock_inventory_slices",
           "SCHEDULING_DEPARTMENTS"]


@runtime_checkable
class Clock(Protocol):
    """Minimal clock interface: wall time and a monotonic tick."""

    def now(self) -> float:
        """Wall-clock seconds since the epoch (``time.time()``)."""
        ...

    def monotonic(self) -> float:
        """Monotonic seconds (``time.monotonic()``); never goes backwards."""
        ...


class SystemClock:
    """The real clock: ``time.time()`` / ``time.monotonic()``."""

    def now(self) -> float:
        return time.time()

    def monotonic(self) -> float:
        return time.monotonic()

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return "SystemClock()"


class FakeClock:
    """Deterministic clock for tests.

    Starts at ``start`` (default 1_000_000.0) and only moves when
    :meth:`advance` is called, so TTLs, backoffs and decays can be
    exercised without sleeping.
    """

    def __init__(self, start: float = 1_000_000.0) -> None:
        self._now = float(start)
        self._mono = float(start)

    def now(self) -> float:
        return self._now

    def monotonic(self) -> float:
        return self._mono

    def advance(self, seconds: float) -> None:
        """Move both wall and monotonic time forward by ``seconds``."""
        self._now += float(seconds)
        self._mono += float(seconds)

    def skew_wall(self, delta_s: float) -> None:
        """Jump ONLY the wall clock (NTP step / manual change):
        monotonic time — what schedules ride — does not move."""
        self._now += float(delta_s)

    def set(self, timestamp: float) -> None:
        """Jump both clocks to an absolute timestamp."""
        self._now = float(timestamp)
        self._mono = float(timestamp)

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"FakeClock(now={self._now!r})"


# ---------------------------------------------------------------------------
# Seams: say which clock you mean at the call site
# ---------------------------------------------------------------------------

_SYSTEM = SystemClock()


def wall_now() -> float:
    """Epoch seconds — for timestamps that are stored, displayed,
    or compared against a stored epoch (expiry across restarts)."""
    return _SYSTEM.now()


def mono_now() -> float:
    """Monotonic seconds — for in-process intervals, deadlines and
    schedules; immune to wall-clock jumps."""
    return _SYSTEM.monotonic()


def deadline_after(seconds: float, clock: Clock | None = None) -> float:
    """A monotonic deadline ``seconds`` from now."""
    return (clock or _SYSTEM).monotonic() + float(seconds)


def remaining(deadline: float, clock: Clock | None = None) -> float:
    """Seconds left until a monotonic deadline (never negative)."""
    return max(0.0, float(deadline) - (clock or _SYSTEM).monotonic())


# ---------------------------------------------------------------------------
# Call-site inventory (wave 64)
# ---------------------------------------------------------------------------

import os as _os
import re as _re
from dataclasses import dataclass as _dataclass
from pathlib import Path as _Path
from typing import Iterator as _Iterator

#: Departments that own scheduling/deadline decisions.  The
#: clock-skew guard is proven for these only when their inventory
#: shows zero duration-shaped wall-clock sites.
SCHEDULING_DEPARTMENTS = ("core", "scheduler", "anticipation")

_DURATION_NAMES = (
    r"(?:started|start_time|start|t0|begin|began|deadline|"
    r"timeout_at|end_time|stop_at|_started|_start|_t0|_deadline)")
_WALL_NAMES = (
    r"(?:\w*_at|\w*_ts|at|ts|timestamp|now|now_\w+|moment|taken|"
    r"cutoff|today|created|updated|started|finished|added|since|"
    r"expires|expiry|seen|stamp|epoch|last_\w+|first_\w+|due|"
    r"scheduled|fire_at)")

_RE_MONO = _re.compile(r"\btime\.(?:monotonic|perf_counter)\s*\(")
_RE_WALL = _re.compile(r"\b_?time\.time\s*\(")
_RE_DATETIME = _re.compile(r"\bdatetime\.(?:now|today|utcnow)\s*\(")
_RE_DURATION_ANCHOR = _re.compile(
    # *_at / *_ts / *_now names are epoch timestamps (wall),
    # not duration anchors (started_at, _started_ts, start_now).
    r"(?:^|[^\w.])(?:self\.)?" + _DURATION_NAMES +
    r"(?<!_at)(?<!_ts)(?<!_now)\w*"
    r"(?<!_at)(?<!_ts)(?<!_now)\s*=\s*_?time\.time\s*\(")
# Elapsed against a stored epoch (room.started_at, habit.last_*,
# enqueued_at, a file's st_mtime, state["ts"]): wall is CORRECT
# there — monotonic cannot be compared with a persisted epoch.
_RE_WALL_ELAPSED = _re.compile(
    r"_?time\.time\s*\(\s*\)\s*-\s*\(?\s*(?:float\s*\()?\s*"
    r"[\w.\[\]()]*?(?:\w*_at|\w*_ts|last_\w+|st_mtime|mtime|"
    r"created\w*|expires\w*|\bts\b)")
_RE_DURATION_ELAPSED = _re.compile(
    r"(?:time\.time\s*\(\s*\)\s*-\s*(?:self\.)?" + _DURATION_NAMES +
    r"(?!\w*_at\b)\w*\b|(?:elapsed|latency|duration|took|age_s|runtime)\w*\s*="
    r"[^#]*time\.time\s*\(\s*\)\s*-)")
_RE_WALL_SHAPE = _re.compile(
    r"(?:(?:self\.)?" + _WALL_NAMES + r"\s*[:=][^#]*_?time\.time\s*\(|"
    r"['\"]" + _WALL_NAMES + r"['\"]\s*:\s*_?time\.time\s*\(|"
    # dict-subscript epoch assignment: row["updated_at"] = time.time()
    r"\[(?:\w*_at|\w*_ts|last_\w+|first_\w+|finished|started|"
    r"added|since|at|ts)\]\s*=\s*\(?\s*(?:\w+\s+or\s+)?_?time\.time\s*\(|"
    # activity/since/last anchors stored as epoch
    r"\w*(?:activity|_since|_last)\w*\s*(?:\[[^\]]*\])?\s*="
    r"\s*(?:\w+\s+or\s+)?_?time\.time\s*\(|"
    # epoch fallback: now/ts/*_at ... else/or time.time()
    r"\b(?:now|ts|at|when|after|before|start_time|\w*_at|\w*_ts|last_\w+)\b[^#]*?"
    r"\b(?:else|or)\s+(?:float\s*\()?\s*_?time\.time\s*\(|"
    # epoch conversion / wall kwarg / wall-key tuple value
    r"(?:fromtimestamp|gmtime|localtime|day_key|season_id_for)"
    r"\s*\([^#]*_?time\.time\s*\(|"
    r"\b(?:until|since|default)\s*=\s*(?:int\s*\()?\s*_?time\.time\s*\(|"
    r"(?:\w*_at|\w*_ts)\s*,\s*(?:str\s*\(|int\s*\(|float\s*\()*"
    r"_?time\.time\s*\(|"
    # uppercase epoch constants / epoch-ms / epoch buckets
    r"[A-Z][A-Z0-9_]*_(?:AT|TS)\s*=\s*_?time\.time\s*\(|"
    r"_?time\.time\s*\(\s*\)\s*(?:\*\s*1000|//)|"
    # wall attr/subscript with non-literal key: seen_at[key] = ...
    r"\w*(?:_at|_ts|_timestamp_ms|_at_ms)\s*(?:\[[^\]]*\])?\s*="
    r"\s*(?:int\s*\()?\s*_?time\.time\s*\(|"
    r"\[(?:last|updated|round_started|at_s)\]\s*=\s*\(?\s*"
    r"_?time\.time\s*\(|"
    r"\b(?:at_s|wall|date)\s*[:=][^#]*_?time\.time\s*\(|"
    r"_?time\.time\s*\(\s*\)\s+if\s+(?:now|ts)\b|"
    r"\breturn\s+(?:int\s*\(|float\s*\()?\s*_?time\.time\s*\(|"
    r"_?time\.time\s*\(\s*\)\s*(?:[-+<>]=?|==|!=)|"
    r"(?:[-+<>]=?|==|!=)\s*_?time\.time\s*\()")
# SQL column assignment on the same line as its epoch parameter:
# "updated_at=? WHERE id=?", (time.time(), ...)
_RE_SQL_WALL = _re.compile(r"\w*_at\s*=\s*\?")


@_dataclass(frozen=True)
class ClockSite:
    path: str          # relative to the package root's parent
    line: int
    kind: str          # wall | monotonic | datetime
    category: str      # see classify_clock_line

    def to_dict(self) -> dict:
        return {"path": self.path, "line": self.line,
                "kind": self.kind, "category": self.category}


def classify_clock_line(line: str) -> list[tuple[str, str]]:
    """Classify every direct clock read on one source line.

    Returns ``(kind, category)`` per read.  Categories:
    ``monotonic`` (already skew-immune), ``duration_anchor`` /
    ``duration_elapsed`` (in-process interval on the wall clock —
    the skew-vulnerable shape), ``wall_timestamp`` (epoch-shaped
    use: stored/displayed/compared with a stored epoch — wall is
    correct), ``wall_datetime``, and ``wall_unshaped`` (a wall
    read whose purpose the line shape does not prove either way —
    counted honestly, never assumed safe)."""
    raw = line.split("#", 1)[0]
    text = _re.sub(r"``[^`]*``", "", raw)
    # Quoted dict keys keep their shape; other string contents are
    # data, not clock reads (probe literals, log text).
    text = _re.sub(r"""['"](\w+)['"]\s*:""", r"\1:", text)
    # Wall-shaped quoted keys keep their shape too:
    # s.get("started_at") is an epoch subtrahend, not a duration.
    text = _re.sub(
        r"""['"](\w*_at|\w*_ts|last_\w+|first_\w+|created\w*|"""
        r"""expires\w*|finished|started|added|since|last|updated|"""
        r"""round_started|at_s|at|ts)['"]""",
        r"\1", text)
    text = _re.sub(r'"[^"]*"', '""', text)
    text = _re.sub(r"'[^']*'", "''", text)
    out: list[tuple[str, str]] = []
    for _ in _RE_MONO.finditer(text):
        out.append(("monotonic", "monotonic"))
    for _ in _RE_DATETIME.finditer(text):
        out.append(("datetime", "wall_datetime"))
    wall = list(_RE_WALL.finditer(text))
    if not wall:
        return out
    if _RE_DURATION_ANCHOR.search(text):
        category = "duration_anchor"
    elif _RE_WALL_ELAPSED.search(text):
        category = "wall_timestamp"
    elif _RE_DURATION_ELAPSED.search(text):
        category = "duration_elapsed"
    elif _RE_WALL_SHAPE.search(text) or _RE_SQL_WALL.search(raw):
        category = "wall_timestamp"
    else:
        category = "wall_unshaped"
    out.extend(("wall", category) for _ in wall)
    return out


#: (path) -> (size, mtime_ns, sites); unchanged files are stat-only
#: on repeat scans, so idle re-inventory does not re-read the tree.
_SITE_CACHE: dict[str, tuple[int, int, tuple[ClockSite, ...]]] = {}


def _scan_file(path: _Path, rel: str) -> tuple[ClockSite, ...]:
    stat = path.stat()
    key = str(path)
    cached = _SITE_CACHE.get(key)
    if cached and cached[0] == stat.st_size \
            and cached[1] == stat.st_mtime_ns:
        return cached[2]
    sites: list[ClockSite] = []
    try:
        lines = path.read_text(encoding="utf-8",
                               errors="replace").splitlines()
    except OSError:
        return ()
    for lineno, line in enumerate(lines, 1):
        if "time." not in line and "datetime." not in line:
            continue
        for kind, category in classify_clock_line(line):
            sites.append(ClockSite(rel, lineno, kind, category))
    result = tuple(sites)
    _SITE_CACHE[key] = (stat.st_size, stat.st_mtime_ns, result)
    return result


def _package_root(root: str | _Path | None) -> _Path:
    # core/clock.py -> package root is two levels up.
    return _Path(root) if root is not None else _Path(__file__).parent.parent


def scan_clock_sites(
        root: str | _Path | None = None, *,
        departments: tuple[str, ...] | None = None,
        ) -> list[ClockSite]:
    """Every direct clock-read site under the package root (or only
    the named top-level departments)."""
    base = _package_root(root)
    sites: list[ClockSite] = []
    if departments is not None:
        targets = [base / d for d in departments]
    else:
        targets = [base]
    for target in targets:
        if target.is_file() and target.suffix == ".py":
            files = [target]
        elif target.is_dir():
            files = [p for p in sorted(target.rglob("*.py"))
                     if "__pycache__" not in p.parts]
        else:
            files = []
        for path in files:
            rel = str(path.relative_to(base.parent)) \
                if base.parent in path.parents else str(path)
            sites.extend(_scan_file(path, rel))
    return sites


def clock_inventory(
        root: str | _Path | None = None, *,
        departments: tuple[str, ...] | None = None,
        ) -> dict:
    """Counts by category and by department, plus the
    duration-shaped sites themselves (the actionable list)."""
    sites = scan_clock_sites(root, departments=departments)
    by_category: dict[str, int] = {}
    by_department: dict[str, dict[str, int]] = {}
    for site in sites:
        by_category[site.category] = \
            by_category.get(site.category, 0) + 1
        parts = site.path.split(_os.sep)
        dept = parts[1] if len(parts) > 2 else parts[-1]
        bucket = by_department.setdefault(dept, {})
        bucket[site.category] = bucket.get(site.category, 0) + 1
    duration = [s for s in sites
                if s.category.startswith("duration_")]
    return {"total": len(sites), "by_category": by_category,
            "by_department": by_department,
            "duration_sites": [s.to_dict() for s in duration]}


def clock_inventory_slices(
        root: str | _Path | None = None,
        ) -> _Iterator[dict]:
    """Labelled, preemptible idle inventory: one department per
    slice, cumulative counts yielded after each."""
    base = _package_root(root)
    departments = sorted(
        entry.name for entry in base.iterdir()
        if entry.is_dir() and (entry / "__init__.py").is_file())
    cumulative: dict[str, int] = {}
    for dept in departments:
        inv = clock_inventory(base, departments=(dept,))
        for category, count in inv["by_category"].items():
            cumulative[category] = cumulative.get(category, 0) + count
        yield {"category": "evals", "label": "clock:inventory",
               "department": dept, "counts": dict(inv["by_category"]),
               "cumulative": dict(cumulative)}
    yield {"category": "evals", "label": "clock:inventory",
           "department": None, "counts": {}, "cumulative": cumulative,
           "done": True}
