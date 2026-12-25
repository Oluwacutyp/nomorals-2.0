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

_RE_MONO = _re.compile(r"\b_?time\.(?:monotonic|perf_counter)\s*\(")  # _time alias too (wave 110)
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

# ---------------------------------------------------------------------------
# AST context provenance (wave 88)
#
# A bare line cannot prove what a SQL tuple parameter binds to:
# ``(service, username, time.time())`` is unshaped on its own, but
# inside ``execute("INSERT INTO t (..., created_at) VALUES
# (?,?,?)", (...))`` the epoch is persisted — wall is correct and
# monotonic would corrupt it across restarts.  The same holds for
# epoch-keyed dict/setdefault writes and elapsed-vs-stored-epoch
# subtraction.  This pass proves only those shapes from the syntax
# tree; anything it cannot prove stays wall_unshaped, honestly.
# It never reclassifies a duration-shaped site.
# ---------------------------------------------------------------------------

import ast as _ast

_EPOCH_KEY = _re.compile(
    r"^(?:\w*_at(?:_s|_ms|_unix)?|\w*_ts|last_\w+|first_\w+|"
    r"timestamp|at|ts|at_s|round_started|started|finished|"
    r"added|since|created\w*|expires\w*|expiry|due\w*|"
    r"scheduled\w*|fire_at|mtime|epoch\w*|day0|now|now_\w+)$")
_SQL_WRITE = _re.compile(r"\b(?:INSERT|UPDATE|REPLACE)\b", _re.I)
_SQL_READ = _re.compile(r"\b(?:SELECT|DELETE)\b", _re.I)
_SQL_EPOCH_COL = _re.compile(
    r"\b(?:\w*_at|\w*_ts|last_\w+|created\w*|expires\w*|"
    r"scheduled\w*|\w*_date|timestamp|ts|at)\b[\"'`\]]?"
    r"\s*(?:=|<|>|<=|>=|!=|BETWEEN|IN\b)",
    _re.I)
# Wave 106: the DB wrappers Devon actually calls — query/submit/
# scalar bind params exactly like execute does.
_SQL_EXEC = {"execute", "executemany", "query", "query_one",
             "submit", "scalar"}


def _is_wall_call(node: _ast.AST) -> bool:
    return (isinstance(node, _ast.Call)
            and isinstance(node.func, _ast.Attribute)
            and node.func.attr == "time"
            and isinstance(node.func.value, _ast.Name)
            and node.func.value.id in ("time", "_time"))


def _sql_literal(node: _ast.AST) -> str:
    if isinstance(node, _ast.Constant) \
            and isinstance(node.value, str):
        return node.value
    if isinstance(node, _ast.JoinedStr):
        return "".join(
            v.value for v in node.values
            if isinstance(v, _ast.Constant)
            and isinstance(v.value, str))
    if isinstance(node, _ast.BinOp) \
            and isinstance(node.op, _ast.Add):
        return _sql_literal(node.left) + _sql_literal(node.right)
    return ""


def _epoch_name(node: _ast.AST) -> bool:
    """True when an expression names a stored epoch."""
    if isinstance(node, _ast.Name):
        return bool(_EPOCH_KEY.match(node.id))
    if isinstance(node, _ast.Attribute):
        return bool(_EPOCH_KEY.match(node.attr))
    if isinstance(node, _ast.Subscript):
        key = node.slice
        if isinstance(key, _ast.IfExp):
            # row["last_success_at" if ok else "last_failure_at"]
            return all(
                isinstance(k, _ast.Constant)
                and isinstance(k.value, str)
                and _EPOCH_KEY.match(k.value)
                for k in (key.body, key.orelse))
        return (isinstance(key, _ast.Constant)
                and isinstance(key.value, str)
                and bool(_EPOCH_KEY.match(key.value)))
    if isinstance(node, _ast.Call):
        # s.get("round_started"), float(row["ts"]) wrappers
        func = node.func
        if isinstance(func, _ast.Attribute) \
                and func.attr in ("get", "setdefault") \
                and node.args \
                and isinstance(node.args[0], _ast.Constant) \
                and isinstance(node.args[0].value, str):
            return bool(_EPOCH_KEY.match(node.args[0].value))
        # getattr(message, "ts", 0) — stored epoch attribute
        if isinstance(func, _ast.Name) and func.id == "getattr" \
                and len(node.args) >= 2 \
                and isinstance(node.args[1], _ast.Constant) \
                and isinstance(node.args[1].value, str):
            return bool(_EPOCH_KEY.match(node.args[1].value))
        if node.args:
            return _epoch_name(node.args[0])
    if isinstance(node, _ast.BoolOp):
        return any(_epoch_name(v) for v in node.values)
    if isinstance(node, _ast.IfExp):
        return _epoch_name(node.body) or _epoch_name(node.orelse)
    return False


def _contains(parent: _ast.AST, node: _ast.AST) -> bool:
    """Span containment — cheaper than walking the subtree."""
    try:
        return ((parent.lineno, parent.col_offset)
                <= (node.lineno, node.col_offset)
                and (node.end_lineno, node.end_col_offset)
                <= (parent.end_lineno, parent.end_col_offset))
    except AttributeError:
        return parent is node


_CLASS_FIELDS_CACHE: dict[str, tuple[int, dict[str, list[str]]]] = {}
_IMPORTED_DEFS_CACHE: dict[str, tuple[int, dict[str, list[list[str]]]]] = {}


def _class_fields(tree: _ast.AST) -> dict[str, list[str]]:
    """Class name -> annotated field names in declaration order
    (dataclass constructor positional order)."""
    out: dict[str, list[str]] = {}
    for node in _ast.walk(tree):
        if isinstance(node, _ast.ClassDef):
            fields = []
            for stmt in node.body:
                if isinstance(stmt, _ast.AnnAssign) \
                        and isinstance(stmt.target, _ast.Name) \
                        and "ClassVar" not in _ast.dump(stmt.annotation):
                    fields.append(stmt.target.id)
            if fields:
                out[node.name] = fields
    return out


def _imported_class_fields(
        tree: _ast.AST, path: _Path | None) -> dict[str, list[str]]:
    """Fields of classes imported from sibling/package modules:
    ``BlobInfo(..., time.time())`` in s3blob.py binds the
    ``created_at`` field declared in blob.py — the import is the
    provenance.  Unresolvable imports prove nothing."""
    if path is None:
        return {}
    out: dict[str, list[str]] = {}
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.ImportFrom) or not node.module:
            continue
        parts = node.module.split(".")
        if node.level:
            base = path.parent
            for _ in range(node.level - 1):
                base = base.parent
            cand = base.joinpath(*parts)
        elif parts[0] == "nomorals":
            root = next((p for p in path.parents
                         if p.name == "nomorals"), None)
            if root is None:
                continue
            cand = root.parent.joinpath(*parts)
        else:
            continue
        target = cand.with_suffix(".py")
        if not target.is_file():
            target = cand / "__init__.py"
        if not target.is_file():
            continue
        try:
            mtime = target.stat().st_mtime_ns
        except OSError:
            continue
        cached = _CLASS_FIELDS_CACHE.get(str(target))
        if cached and cached[0] == mtime:
            fields_by_class = cached[1]
        else:
            try:
                fields_by_class = _class_fields(_ast.parse(
                    target.read_text(encoding="utf-8",
                                     errors="replace")))
            except (OSError, SyntaxError):
                continue
            _CLASS_FIELDS_CACHE[str(target)] = (mtime, fields_by_class)
        for alias in node.names:
            if alias.name in fields_by_class:
                out[alias.asname or alias.name] = \
                    fields_by_class[alias.name]
    return out

def _imported_defs(
        tree: _ast.AST, path: _Path | None,
        ) -> dict[str, list[list[str]]]:
    """Parameter lists of functions imported from sibling/package
    modules: ``parse_schedule_args(tail, time.time())`` binds the
    ``now`` parameter declared in chatops.py — the import is the
    provenance, exactly as for imported dataclass fields.
    Unresolvable imports prove nothing."""
    if path is None:
        return {}
    out: dict[str, list[list[str]]] = {}
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.ImportFrom) or not node.module:
            continue
        parts = node.module.split(".")
        if node.level:
            base = path.parent
            for _ in range(node.level - 1):
                base = base.parent
            cand = base.joinpath(*parts)
        elif parts[0] == "nomorals":
            root = next((q for q in path.parents
                         if q.name == "nomorals"), None)
            if root is None:
                continue
            cand = root.parent.joinpath(*parts)
        else:
            continue
        target = cand.with_suffix(".py")
        if not target.is_file():
            target = cand / "__init__.py"
        if not target.is_file():
            continue
        try:
            mtime = target.stat().st_mtime_ns
        except OSError:
            continue
        cached = _IMPORTED_DEFS_CACHE.get(str(target))
        if cached and cached[0] == mtime:
            defs_by_name = cached[1]
        else:
            try:
                parsed = _ast.parse(target.read_text(
                    encoding="utf-8", errors="replace"))
            except (OSError, SyntaxError):
                continue
            defs_by_name = {}
            for fn in _ast.walk(parsed):
                if isinstance(fn, (_ast.FunctionDef,
                                   _ast.AsyncFunctionDef)):
                    defs_by_name.setdefault(fn.name, []).append(
                        [q.arg for q in
                         fn.args.posonlyargs + fn.args.args])
            _IMPORTED_DEFS_CACHE[str(target)] = (mtime, defs_by_name)
        for alias in node.names:
            if alias.name in defs_by_name:
                out.setdefault(alias.asname or alias.name, []).extend(
                    defs_by_name[alias.name])
    return out


def _ast_wall_proven_lines(
        source: str, path: _Path | None = None) -> dict[int, int]:
    """Line -> count of ``time.time()`` reads the syntax tree
    proves are wall timestamps (persisted or compared against a
    stored epoch).  Unprovable reads are absent, never assumed."""
    try:
        tree = _ast.parse(source)
    except SyntaxError:
        return {}
    parents: dict[int, _ast.AST] = {}
    for node in _ast.walk(tree):
        for child in _ast.iter_child_nodes(node):
            parents[id(child)] = node
    # Wave 109: same-file callee definitions and dataclass fields.
    # f(..., time.time()) is proven when every same-file def of f
    # names that positional parameter as an epoch (now/now_ts/
    # after_ts/started_at/ts/...), and BlobInfo(..., time.time())
    # when that positional field is epoch-named (created_at).
    defs: dict[str, list[list[str]]] = {}
    for node in _ast.walk(tree):
        if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
            defs.setdefault(node.name, []).append(
                [p.arg for p in
                 node.args.posonlyargs + node.args.args])
    class_fields = _class_fields(tree)
    class_fields.update(_imported_class_fields(tree, path))
    # Wave 110: imported callee definitions join same-file ones;
    # a name defined both places must epoch-name the parameter
    # in every definition, so ambiguity stays unshaped.
    for _name, _sigs in _imported_defs(tree, path).items():
        defs.setdefault(_name, []).extend(_sigs)

    # Wave 111: epoch-stamp containers.  ``first[chat] = wall``
    # where ``first`` came from ``data.get("first_run")`` (or
    # ``sent`` from ``setdefault("room_last_sent", {})``) persists
    # an epoch under that key; the container provenance proves it.
    _container_re = _re.compile(
        r"(?:acknowledged|heartbeats?|owner_stopped|first_run|"
        r"last_sent|room_last_sent|first_seen|last_seen)")
    container_vars: set[str] = set()
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], _ast.Name):
            for sub in _ast.walk(node.value):
                if isinstance(sub, _ast.Call) \
                        and isinstance(sub.func, _ast.Attribute) \
                        and sub.func.attr in ("get", "setdefault") \
                        and sub.args \
                        and isinstance(sub.args[0], _ast.Constant) \
                        and isinstance(sub.args[0].value, str) \
                        and _container_re.search(sub.args[0].value):
                    container_vars.add(node.targets[0].id)

    def ancestors(node: _ast.AST) -> list[_ast.AST]:
        out, cur = [], parents.get(id(node))
        while cur is not None:
            out.append(cur)
            cur = parents.get(id(cur))
        return out

    proven: dict[int, int] = {}
    for node in _ast.walk(tree):
        if not _is_wall_call(node):
            continue
        ok = False
        for anc in ancestors(node):
            if isinstance(anc, _ast.Call):
                func = anc.func
                # SQL bind: write params persist the epoch; read
                # params must compare an epoch-shaped column.
                fname = (func.attr if isinstance(func, _ast.Attribute)
                         else func.id if isinstance(func, _ast.Name)
                         else "")
                if anc.args and (fname in _SQL_EXEC or any(
                        isinstance(a, (_ast.Tuple, _ast.List))
                        and _contains(a, node) for a in anc.args)):
                    # SQL may ride any argument: wrappers like
                    # _play_dl_write(db, "INSERT ... created_at",
                    # (..., time.time())) and bare submit("INSERT
                    # INTO t (ts) ...", (time.time(), ...)).
                    for a in anc.args:
                        sql = _sql_literal(a)
                        if sql and (_SQL_WRITE.search(sql)
                                    or (_SQL_READ.search(sql)
                                        and _SQL_EPOCH_COL.search(sql))):
                            ok = True
                            break
                    if ok:
                        break
                # _kv_set(db, key, time.time()) — persisted KV epoch
                if fname in ("_kv_set", "kv_set", "set_kv") \
                        and len(anc.args) >= 2 \
                        and any(_contains(a, node)
                                for a in anc.args[1:]):
                    ok = True
                    break
                # row.setdefault("at", time.time()) and kin
                if isinstance(func, _ast.Attribute) \
                        and func.attr == "setdefault" \
                        and len(anc.args) >= 2 \
                        and _contains(anc.args[1], node) \
                        and isinstance(anc.args[0], _ast.Constant) \
                        and isinstance(anc.args[0].value, str) \
                        and _EPOCH_KEY.match(anc.args[0].value):
                    ok = True
                    break
                # params.append(time.time()) beside an epoch-
                # column SQL clause in the same function.
                if isinstance(func, _ast.Attribute) \
                        and func.attr == "append" \
                        and isinstance(func.value, _ast.Name) \
                        and func.value.id in ("params", "args", "values"):
                    fn = next(
                        (a for a in ancestors(anc)
                         if isinstance(a, (_ast.FunctionDef,
                                           _ast.AsyncFunctionDef))),
                        None)
                    if fn is not None and any(
                            isinstance(n, _ast.Constant)
                            and isinstance(n.value, str)
                            and _SQL_EPOCH_COL.search(n.value)
                            for n in _ast.walk(fn)):
                        ok = True
                        break
                # datetime.fromtimestamp(time.time(), tz=...) —
                # rendering/scheduling an epoch instant; wall.
                if isinstance(func, _ast.Attribute) \
                        and func.attr == "fromtimestamp":
                    ok = True
                    break
                # self._set_meta("last_ingest", str(time.time()))
                # — persisted under an epoch-named meta key.
                if isinstance(func, _ast.Attribute) \
                        and func.attr in ("_set_meta", "set_meta") \
                        and len(anc.args) >= 2 \
                        and _contains(anc.args[1], node) \
                        and isinstance(anc.args[0], _ast.Constant) \
                        and isinstance(anc.args[0].value, str) \
                        and _EPOCH_KEY.match(anc.args[0].value):
                    ok = True
                    break
                # events.append((time.time(), ...)) — event log
                # whose first field is the event epoch (ts, ...).
                if isinstance(func, _ast.Attribute) \
                        and func.attr == "append" and anc.args \
                        and isinstance(anc.args[0], _ast.Tuple) \
                        and anc.args[0].elts \
                        and _contains(anc.args[0].elts[0], node) \
                        and ((isinstance(func.value, _ast.Attribute)
                              and func.value.attr == "events")
                             or (isinstance(func.value, _ast.Name)
                                 and func.value.id == "events")):
                    ok = True
                    break
                # epoch keyword: f(now=time.time(), created_at=...)
                for kw in anc.keywords:
                    if kw.arg and _EPOCH_KEY.match(kw.arg) \
                            and _contains(kw.value, node):
                        ok = True
                        break
                # Wave 109: positional epoch parameter / field.
                # The wall read sits in a positional argument whose
                # same-file callee parameter (now/after_ts/
                # started_at/...) or dataclass field (created_at)
                # is epoch-named in every definition of that name.
                for index, arg in enumerate(anc.args):
                    if not _contains(arg, node):
                        continue
                    fields = class_fields.get(fname)
                    if fields and index < len(fields) \
                            and _EPOCH_KEY.match(fields[index]):
                        ok = True
                        break
                    signatures = defs.get(fname)
                    if signatures:
                        offset = 1 if isinstance(
                            func, _ast.Attribute) else 0
                        names = []
                        for params in signatures:
                            j = index + offset \
                                if params and params[0] in (
                                    "self", "cls") else index
                            names.append(params[j]
                                         if j < len(params) else "")
                        if names and all(
                                _EPOCH_KEY.match(n) for n in names):
                            ok = True
                            break
                    # sibling epoch argument in the same call:
                    # log(..., float(message.ts or 0), time.time())
                    if any(other is not arg
                           and not _contains(other, node)
                           and _epoch_name(other)
                           for other in anc.args):
                        ok = True
                        break
                if ok:
                    break
            elif isinstance(anc, (_ast.Tuple, _ast.List)):
                # sibling epoch element: (message.ts, time.time())
                if any(not _contains(elt, node)
                       and _epoch_name(elt) for elt in anc.elts):
                    ok = True
                    break
                # cross-process tagged stamp: ("heartbeat", wid,
                # time.time()) / ("started", task, wid, wall) —
                # epoch the receiving process compares/displays.
                if anc.elts and isinstance(anc.elts[0], _ast.Constant) \
                        and anc.elts[0].value in ("heartbeat", "started"):
                    ok = True
                    break
            elif isinstance(anc, _ast.Dict):
                for key, value in zip(anc.keys, anc.values):
                    if isinstance(key, _ast.Constant) \
                            and isinstance(key.value, str) \
                            and _EPOCH_KEY.match(key.value) \
                            and _contains(value, node):
                        ok = True
                        break
                if ok:
                    break
            elif isinstance(anc, (_ast.Assign, _ast.AnnAssign)):
                targets = (anc.targets if isinstance(anc, _ast.Assign)
                           else [anc.target])
                # epoch-stamp container: _acknowledged[fp] = wall,
                # _heartbeats[wid] = wall, first[chat] = wall
                # (container_vars provenance above).
                for _tgt in targets:
                    if isinstance(_tgt, _ast.Subscript):
                        _cont = _tgt.value
                        if (isinstance(_cont, _ast.Name)
                                and _cont.id in container_vars) or \
                                (isinstance(_cont, _ast.Attribute)
                                 and _container_re.search(_cont.attr)):
                            ok = True
                            break
                if ok:
                    break
                if any(_epoch_name(t) for t in targets):
                    ok = True
                    break
                # (s.setdefault("last_accrue", {}))[key] = wall
                if any(isinstance(t, _ast.Subscript)
                       and _epoch_name(t.value) for t in targets):
                    ok = True
                    break
                # cursor = time.time(); _next_valid(..., cursor)
                # — the variable flows into an epoch parameter of
                # a same-file/imported callee in this function.
                flow_names = [t.id for t in targets
                              if isinstance(t, _ast.Name)]
                if flow_names and _contains(anc.value, node):
                    fn = next(
                        (a for a in ancestors(anc)
                         if isinstance(a, (_ast.FunctionDef,
                                           _ast.AsyncFunctionDef))),
                        None)
                    if fn is not None:
                        for call in _ast.walk(fn):
                            if not isinstance(call, _ast.Call):
                                continue
                            cfunc = call.func
                            cname = (cfunc.attr if isinstance(
                                cfunc, _ast.Attribute)
                                else cfunc.id if isinstance(
                                    cfunc, _ast.Name) else "")
                            for index, arg in enumerate(call.args):
                                if not (isinstance(arg, _ast.Name)
                                        and arg.id in flow_names):
                                    continue
                                signatures = defs.get(cname)
                                if not signatures:
                                    continue
                                offset = 1 if isinstance(
                                    cfunc, _ast.Attribute) else 0
                                names = []
                                for params in signatures:
                                    j = index + offset \
                                        if params and params[0] in (
                                            "self", "cls") else index
                                    names.append(
                                        params[j]
                                        if j < len(params) else "")
                                if names and all(
                                        _EPOCH_KEY.match(n)
                                        for n in names):
                                    ok = True
                                    break
                            if ok:
                                break
                            if any(kw.arg
                                   and _EPOCH_KEY.match(kw.arg)
                                   and isinstance(kw.value, _ast.Name)
                                   and kw.value.id in flow_names
                                   for kw in call.keywords):
                                ok = True
                                break
                        if ok:
                            break
                # row/params tuple handed to execute/submit in a
                # function whose SQL writes an epoch column:
                # row=(id, time.time(), ...); db.execute(
                # "INSERT INTO t (id, ts) ...", row)
                names = [t.id for t in targets
                         if isinstance(t, _ast.Name)
                         and t.id in ("row", "params", "args",
                                      "values")]
                if names:
                    fn = next(
                        (a for a in ancestors(anc)
                         if isinstance(a, (_ast.FunctionDef,
                                           _ast.AsyncFunctionDef))),
                        None)
                    if fn is not None:
                        handed = any(
                            isinstance(n, _ast.Call)
                            and ((isinstance(n.func, _ast.Attribute)
                                  and n.func.attr in _SQL_EXEC)
                                 or (isinstance(n.func, _ast.Name)
                                     and n.func.id in _SQL_EXEC))
                            and any(isinstance(a, _ast.Name)
                                    and a.id in names
                                    for a in n.args)
                            for n in _ast.walk(fn))
                        sql_epoch = any(
                            isinstance(n, _ast.Constant)
                            and isinstance(n.value, str)
                            and _SQL_WRITE.search(n.value)
                            and _re.search(
                                r"\b(?:\w*_at|\w*_ts|ts|timestamp)\b",
                                n.value)
                            for n in _ast.walk(fn))
                        if handed and sql_epoch:
                            ok = True
                            break
                # params = [state, time.time()] beside an
                # epoch-column clause ("updated_at = ?") in fn.
                if any(isinstance(t, _ast.Name)
                       and t.id in ("params", "args")
                       for t in targets):
                    fn = next(
                        (a for a in ancestors(anc)
                         if isinstance(a, (_ast.FunctionDef,
                                           _ast.AsyncFunctionDef))),
                        None)
                    if fn is not None and any(
                            isinstance(n, _ast.Constant)
                            and isinstance(n.value, str)
                            and _SQL_EPOCH_COL.search(n.value)
                            for n in _ast.walk(fn)):
                        ok = True
                        break
            elif isinstance(anc, _ast.IfExp):
                # created if created is not None else time.time()
                # — wall stands in for the stored epoch.
                other = (anc.body if _contains(anc.orelse, node)
                         else anc.orelse)
                if not _contains(other, node) \
                        and _epoch_name(other):
                    ok = True
                    break
            elif isinstance(anc, _ast.BoolOp):
                # epoch fallback: s.get("round_started") or
                # time.time() — the wall read stands in for a
                # stored epoch, so wall is correct.
                if any(_epoch_name(v) for v in anc.values
                       if not _contains(v, node)):
                    ok = True
                    break
            elif isinstance(anc, _ast.BinOp) \
                    and isinstance(anc.op, _ast.Sub):
                # elapsed vs a stored epoch, either side
                other = anc.right if _contains(anc.left, node) \
                    else anc.left
                if _epoch_name(other):
                    ok = True
                    break
            elif isinstance(anc, (_ast.FunctionDef,
                                  _ast.AsyncFunctionDef,
                                  _ast.Lambda)):
                # def _now(clock): return float(clock() or wall)
                # — the function's whole contract is epoch now,
                # stored as ts by callers.
                if getattr(anc, "name", "") in ("_now", "now",
                                                "wall_now") and any(
                        isinstance(a, _ast.Return)
                        for a in ancestors(node)):
                    ok = True
                break
        if ok:
            proven[node.lineno] = proven.get(node.lineno, 0) + 1
    return proven


def _scan_file(path: _Path, rel: str) -> tuple[ClockSite, ...]:
    stat = path.stat()
    key = str(path)
    cached = _SITE_CACHE.get(key)
    if cached and cached[0] == stat.st_size \
            and cached[1] == stat.st_mtime_ns:
        return cached[2]
    sites: list[ClockSite] = []
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()
    classified = [
        (lineno, classify_clock_line(line))
        for lineno, line in enumerate(source.splitlines(), 1)
        if "time." in line or "datetime." in line]
    proven = (_ast_wall_proven_lines(source, path)
              if any(cat == "wall_unshaped"
                     for _, cats in classified for _, cat in cats)
              else {})
    for lineno, cats in classified:
        for kind, category in cats:
            if category == "wall_unshaped" \
                    and proven.get(lineno, 0) > 0:
                proven[lineno] -= 1
                category = "wall_timestamp"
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
