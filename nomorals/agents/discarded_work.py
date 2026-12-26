"""Discarded-work ratchet: thread/future work nobody holds must be named.

Pure stdlib over path->text mappings. The house already disciplines
the neighbouring shapes: ``core/farm_executor.py`` is the executor
on-ramp and a migration audit ratchets remaining raw
``ThreadPoolExecutor`` constructions, ``core/lanes.py`` holds its
deliberate daemon threads and joins them on shutdown, and the
orphan-task organ covers async ``create_task``. But nothing finds
the synchronous twin: ``threading.Thread(...).start()`` discarded,
a thread assigned and started but never joined or stored, or
``pool.submit(...)`` whose Future nobody holds. That work cannot be
joined, stopped, or asked how it ended -- a thread exception goes
to stderr, a Future exception is never retrieved at all, and a
daemon thread is killed mid-write at shutdown while a non-daemon
one silently blocks exit. It reads exactly like fire-and-forget
plumbing at the call site.

Only resolved constructions are judged: ``threading.Thread`` /
``Timer`` (including same-file subclasses), ``multiprocessing``
``Process``, and ``submit``/``map`` on a receiver proven to be an
executor by a same-file assignment or ``with`` binding. Held work
-- joined, returned, stored on an attribute or in a collection,
passed to a registry, ``result()``/``exception()`` retrieved, or a
done-callback attached (the executor holds the Future strongly
until completion, unlike the event loop's weak task reference) --
is counted in the denominator, never flagged. ``submit`` on an
untracked receiver and shadowed constructor names are counted,
never guessed.
"""
from __future__ import annotations

import ast
import re
from datetime import date, datetime, timezone

_TEST_RE = re.compile(r"(^|/)(tests?|conftest\.py)(/|$)|(^|/)test_[^/]*\.py$|"
                      r"_test\.py$")
_THREAD_FUNCS = {"Thread": "thread", "Timer": "timer"}
_PROCESS_FUNCS = {"Process": "process"}
_EXECUTOR_FUNCS = {"ThreadPoolExecutor", "ProcessPoolExecutor",
                   "FarmThreadPoolExecutor"}
_HELD_ATTRS = {"join", "result", "exception", "add_done_callback",
               "cancel", "terminate", "kill"}
_OBSERVE_ATTRS = {"is_alive", "done", "running", "cancelled", "ident",
                  "name", "daemon", "exitcode", "pid"}


def _bad(reason):
    return {"verdict": "bad_input", "reason": reason, "sites": [],
            "counts": {}, "unknowns": [],
            "denominator": {"sources_scanned": 0},
            "exclusions": [], "exclusions_unused": []}


def _parse_today(today):
    if today is None:
        return date.today(), None
    if isinstance(today, datetime):
        return today.date(), None
    if isinstance(today, date):
        return today, None
    if isinstance(today, str):
        try:
            return date.fromisoformat(today.strip()), None
        except ValueError:
            pass
    return None, "today must be a date or YYYY-MM-DD string"


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _target_label(call, work):
    for kw in call.keywords:
        if kw.arg == "target":
            return _dotted(kw.value) or "callable"
    args = call.args
    if work in ("thread", "process") and len(args) > 1:
        return _dotted(args[1]) or "callable"
    if work == "timer" and len(args) > 1:
        return _dotted(args[1]) or "callable"
    if work in ("future", "executor_map") and args:
        return _dotted(args[0]) or "callable"
    return "anonymous"


def _daemon_state(call):
    for kw in call.keywords:
        if kw.arg == "daemon":
            if isinstance(kw.value, ast.Constant) and \
                    isinstance(kw.value.value, bool):
                return "daemon" if kw.value.value else "non_daemon"
            return "daemon_unknown"
    return "daemon_default"


class _Scanner:
    def __init__(self, path):
        self.path = path
        self.sites = []           # (qual, line, kind, detail)
        self.resolved = 0
        self.held = 0
        self.callback_observed = 0
        self.unknown_receivers = 0
        self.shadowed = 0
        self.threading_modules = set()
        self.multiprocessing_modules = set()
        self.futures_modules = set()
        self.thread_funcs = {}    # local name -> thread/timer
        self.process_funcs = {}
        self.executor_funcs = set()
        self.subclasses = {}      # local name -> thread/process
        self.executor_receivers = set()  # dotted receiver proven executor
        self.parents = {}

    # -- imports / subclasses / executor receivers ---------------------
    def _collect(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    local = a.asname or a.name.split(".")[0]
                    if a.name == "threading":
                        self.threading_modules.add(local)
                    elif a.name == "multiprocessing":
                        self.multiprocessing_modules.add(local)
                    elif a.name in ("concurrent.futures",
                                    "concurrent"):
                        self.futures_modules.add(local)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                for a in node.names:
                    local = a.asname or a.name
                    if mod == "threading" and a.name in _THREAD_FUNCS:
                        self.thread_funcs[local] = _THREAD_FUNCS[a.name]
                    elif mod == "multiprocessing" and \
                            a.name in _PROCESS_FUNCS:
                        self.process_funcs[local] = "process"
                    elif a.name in _EXECUTOR_FUNCS:
                        self.executor_funcs.add(local)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    work = self._constructor_work(base)
                    if work in ("thread", "timer", "process"):
                        self.subclasses[node.name] = work
        for node in ast.walk(tree):
            targets, value = [], None
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value:
                targets, value = [node.target], node.value
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if item.optional_vars is not None and \
                            self._is_executor_call(item.context_expr):
                        key = _dotted(item.optional_vars)
                        if key:
                            self.executor_receivers.add(key)
                continue
            if value is not None and self._is_executor_call(value):
                for t in targets:
                    key = _dotted(t)
                    if key:
                        self.executor_receivers.add(key)

    def _constructor_work(self, func):
        """Work kind for a constructor expression, or None."""
        if isinstance(func, ast.Name):
            if func.id in self.thread_funcs:
                return self.thread_funcs[func.id]
            if func.id in self.process_funcs:
                return "process"
            if func.id in self.subclasses:
                return self.subclasses[func.id]
            return None
        if isinstance(func, ast.Attribute) and \
                isinstance(func.value, ast.Name):
            root = func.value.id
            if root in self.threading_modules and \
                    func.attr in _THREAD_FUNCS:
                return _THREAD_FUNCS[func.attr]
            if root in self.multiprocessing_modules and \
                    func.attr in _PROCESS_FUNCS:
                return "process"
        return None

    def _is_executor_call(self, node):
        if not isinstance(node, ast.Call):
            return False
        func = node.func
        if isinstance(func, ast.Name):
            return func.id in self.executor_funcs
        if isinstance(func, ast.Attribute):
            return func.attr in _EXECUTOR_FUNCS
        return False

    def _classify(self, node):
        """(work, detail) for a work-creation call, or None."""
        if not isinstance(node, ast.Call):
            return None
        work = self._constructor_work(node.func)
        if work:
            detail = f"{work}:{_target_label(node, work)}"
            if work in ("thread", "timer"):
                detail += f":{_daemon_state(node)}"
            return work, detail
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in ("submit",
                                                             "map"):
            receiver = _dotted(func.value)
            if receiver is not None and \
                    receiver in self.executor_receivers:
                work = "future" if func.attr == "submit" \
                    else "executor_map"
                return work, f"{work}:{_target_label(node, work)}"
            if func.attr == "submit":
                self.unknown_receivers += 1
        return None

    # -- scope helpers --------------------------------------------------
    def _enclosing_scope(self, node):
        cur = self.parents.get(node)
        while cur is not None and not isinstance(
                cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            cur = self.parents.get(cur)
        return cur

    def _qualname(self, node):
        parts = []
        cur = self.parents.get(node)
        while cur is not None:
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef,
                                ast.ClassDef)):
                parts.append(cur.name)
            cur = self.parents.get(cur)
        return ".".join(reversed(parts)) or "<module>"

    def _shadowed_here(self, node):
        """Constructor name rebound by a local binding in scope."""
        func = node.func
        name = None
        if isinstance(func, ast.Name) and (
                func.id in self.thread_funcs or
                func.id in self.process_funcs or
                func.id in self.subclasses):
            name = func.id
        elif isinstance(func, ast.Attribute) and \
                isinstance(func.value, ast.Name) and (
                    func.value.id in self.threading_modules or
                    func.value.id in self.multiprocessing_modules):
            name = func.value.id
        if name is None:
            return False
        scope = self._enclosing_scope(node)
        if scope is None or isinstance(scope, ast.Module):
            return False
        bound = set()
        args = scope.args
        for a in list(args.posonlyargs) + list(args.args) + \
                list(args.kwonlyargs):
            bound.add(a.arg)
        if args.vararg:
            bound.add(args.vararg.arg)
        if args.kwarg:
            bound.add(args.kwarg.arg)
        for sub in ast.walk(scope):
            if isinstance(sub, ast.Name) and \
                    isinstance(sub.ctx, ast.Store):
                bound.add(sub.id)
            elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                bound.add(sub.name)
        return name in bound

    def _name_uses(self, scope, name):
        """(held, started, observed, assignments) for a local name."""
        held = started = observed = False
        assignments = 0
        for sub in ast.walk(scope):
            if isinstance(sub, ast.Name) and sub.id == name:
                if isinstance(sub.ctx, ast.Store):
                    assignments += 1
                    continue
                if not isinstance(sub.ctx, ast.Load):
                    continue
                parent = self.parents.get(sub)
                if isinstance(parent, ast.Attribute) and \
                        parent.value is sub:
                    if parent.attr in _HELD_ATTRS:
                        held = True
                    elif parent.attr == "start":
                        started = True
                    elif parent.attr in _OBSERVE_ATTRS:
                        observed = True
                    else:
                        held = True
                else:
                    held = True
        return held, started, observed, assignments

    # -- fate ------------------------------------------------------------
    def _fate(self, node, work, detail):
        """Flag kind or None (held). Counts held/observed itself."""
        parent = self.parents.get(node)
        # Chained attribute call on the creation: .start()/.join()/...
        if isinstance(parent, ast.Attribute) and parent.value is node:
            grand = self.parents.get(parent)
            if isinstance(grand, ast.Call) and grand.func is parent:
                if parent.attr == "start":
                    base = "thread" if work in ("thread", "timer") else work
                    return f"discarded_{base}_start"
                if parent.attr in _HELD_ATTRS:
                    if parent.attr == "add_done_callback":
                        self.callback_observed += 1
                    self.held += 1
                    return None
                if parent.attr in _OBSERVE_ATTRS:
                    return self._discarded_kind(work, "observed")
            self.held += 1
            return None
        # Walk up through containers / conditionals to the statement fate.
        cur = node
        while parent is not None and isinstance(
                parent, (ast.List, ast.Tuple, ast.Set, ast.Dict,
                         ast.BoolOp, ast.IfExp, ast.Starred)):
            cur, parent = parent, self.parents.get(parent)
        if parent is None or isinstance(parent, ast.Expr):
            return self._discarded_kind(work, "discarded")
        if isinstance(parent, (ast.Return, ast.Yield, ast.YieldFrom)):
            self.held += 1
            return None
        if isinstance(parent, ast.Call):
            # Handed to a registry / wait() / as_completed() / print().
            self.held += 1
            return None
        if isinstance(parent, ast.keyword):
            self.held += 1
            return None
        if isinstance(parent, (ast.Assign, ast.AnnAssign)):
            targets = parent.targets if isinstance(parent, ast.Assign) \
                else [parent.target]
            if len(targets) == 1 and isinstance(targets[0], ast.Name):
                name = targets[0].id
                if name == "_":
                    return self._discarded_kind(work, "discarded_name")
                scope = self._enclosing_scope(node)
                if isinstance(scope, ast.Module):
                    # A module global holds the reference for the
                    # process lifetime; another module can join it.
                    self.held += 1
                    return None
                held, started, observed, assigns = \
                    self._name_uses(scope, name)
                if assigns > 1:
                    # Rebound name: reads are ambiguous, never guess.
                    self.unknown_receivers += 1
                    self.held += 1
                    return None
                if held:
                    self.held += 1
                    return None
                if work in ("thread", "timer", "process"):
                    base = "thread" if work in ("thread", "timer") \
                        else "process"
                    if started or observed:
                        return f"unjoined_{base}"
                    return f"unstarted_{base}"
                if work == "future":
                    return "unread_future"
                return "unread_executor_map"
            # Stored on attribute/subscript or unpacked: held.
            self.held += 1
            return None
        # Any other context (comparison, subscript, await, ...): held.
        self.held += 1
        return None

    @staticmethod
    def _discarded_kind(work, fate):
        if work in ("thread", "timer"):
            return "discarded_thread"
        if work == "process":
            return "discarded_process"
        if work == "future":
            return "discarded_future"
        return "discarded_executor_map"

    def walk(self, tree):
        self._collect(tree)
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        for node in ast.walk(tree):
            classified = self._classify(node)
            if classified is None:
                continue
            if self._shadowed_here(node):
                self.shadowed += 1
                continue
            work, detail = classified
            self.resolved += 1
            kind = self._fate(node, work, detail)
            if kind:
                self.sites.append((self._qualname(node), node.lineno,
                                   kind, detail))


def scan_discarded_work(sources, *, exclusions=(), include_tests=False):
    """Scan {path: text} for thread/future work nobody holds.

    Verdicts: discarded_work_found / clean / no_work_sites /
    unknown / no_sources / bad_input. Empty, all-excluded, or a
    parse failure is never clean.
    """
    if not isinstance(sources, dict):
        return _bad("sources must be a dict of path->text")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "unknowns": [],
                "denominator": {"sources_scanned": 0,
                                "sources_excluded": 0,
                                "test_files_exempt": 0, "work_sites": 0,
                                "held_sites": 0,
                                "callback_observed_sites": 0,
                                "unknown_receivers": 0,
                                "shadowed_sites": 0},
                "exclusions": list(exclusions or ()),
                "exclusions_unused": list(exclusions or ())}
    if not all(isinstance(k, str) and isinstance(v, str)
               for k, v in sources.items()):
        return _bad("sources keys and values must be strings")
    if exclusions is None or isinstance(exclusions, str) or \
            not all(isinstance(e, str) for e in exclusions):
        return _bad("exclusions must be an iterable of path strings")
    if not isinstance(include_tests, bool):
        return _bad("include_tests must be a bool")
    excl = tuple(exclusions)
    used_excl = set()
    sites, counts = [], {}
    scanned = excluded = test_exempt = 0
    resolved = held = callback = unknown_recv = shadowed = 0
    parse_failures = []
    seen = {}
    for path in sorted(sources):
        hit = next((e for e in excl
                    if path == e or path.startswith(e.rstrip("/") + "/")),
                   None)
        if hit is not None:
            used_excl.add(hit)
            excluded += 1
            continue
        if not include_tests and _TEST_RE.search(path):
            test_exempt += 1
            continue
        scanned += 1
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            parse_failures.append(path)
            continue
        scanner = _Scanner(path)
        scanner.walk(tree)
        resolved += scanner.resolved
        held += scanner.held
        callback += scanner.callback_observed
        unknown_recv += scanner.unknown_receivers
        shadowed += scanner.shadowed
        for qual, line, kind, detail in scanner.sites:
            base_id = f"{path}:{qual}:{kind}:{detail}"
            seen[base_id] = seen.get(base_id, 0) + 1
            sites.append({"id": f"{base_id}#{seen[base_id]}",
                          "path": path, "line": line, "kind": kind,
                          "qualname": qual, "detail": detail})
            counts[kind] = counts.get(kind, 0) + 1
    denominator = {"sources_scanned": scanned,
                   "sources_excluded": excluded,
                   "test_files_exempt": test_exempt,
                   "work_sites": resolved, "held_sites": held,
                   "callback_observed_sites": callback,
                   "unknown_receivers": unknown_recv,
                   "shadowed_sites": shadowed,
                   "parse_failures": parse_failures}
    if parse_failures or scanned == 0:
        verdict = "unknown"
    elif sites:
        verdict = "discarded_work_found"
    elif resolved:
        verdict = "clean"
    else:
        verdict = "no_work_sites"
    return {"verdict": verdict, "sites": sites, "counts": counts,
            "unknowns": [], "denominator": denominator,
            "exclusions": list(excl),
            "exclusions_unused": [e for e in excl if e not in used_excl]}


def make_baseline(scan, *, recorded_at=None, exclusions=None):
    if not isinstance(scan, dict) or "sites" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_discarded_work result"}
    when = recorded_at or datetime.now(timezone.utc).isoformat()
    if exclusions is None:
        exclusions = scan.get("exclusions") or ()
    return {"sites": sorted(s["id"] for s in scan["sites"]),
            "exclusions": sorted(exclusions), "recorded_at": when}


def _baseline_ids(baseline):
    if not isinstance(baseline, dict) or \
            not isinstance(baseline.get("sites"), list) or \
            not all(isinstance(s, str) for s in baseline["sites"]):
        return None
    return set(baseline["sites"])


def check_ratchet(scan, baseline, *, now=None, max_age_days=90):
    """New discarded-work site regresses even when total falls."""
    if not isinstance(scan, dict) or "sites" not in scan or \
            "verdict" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_discarded_work result"}
    base_ids = _baseline_ids(baseline)
    if base_ids is None:
        return {"verdict": "bad_input",
                "reason": "baseline must carry a sites list of ids"}
    if scan["verdict"] in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown",
                "reason": f"scan verdict {scan['verdict']} cannot ratchet",
                "new_sites": [], "removed_sites": []}
    widened = sorted(set(scan.get("exclusions") or ()) -
                     set(baseline.get("exclusions") or ()))
    if widened:
        return {"verdict": "exclusion_widening",
                "widened_exclusions": widened,
                "new_sites": [], "removed_sites": []}
    now_d, err = _parse_today(now)
    if err:
        return {"verdict": "bad_input", "reason": err}
    recorded = baseline.get("recorded_at")
    stale = None
    if recorded:
        try:
            rec_d = datetime.fromisoformat(
                str(recorded).replace("Z", "+00:00")).date()
        except ValueError:
            return {"verdict": "bad_input",
                    "reason": "baseline recorded_at is not ISO-8601"}
        age = (now_d - rec_d).days
        if age < 0:
            stale = "future_baseline"
        elif age > max_age_days:
            stale = "stale_baseline"
    current = {s["id"] for s in scan["sites"]}
    new_sites = sorted(current - base_ids)
    removed = sorted(base_ids - current)
    if stale:
        verdict = stale
    elif new_sites:
        verdict = "regression"
    else:
        verdict = "ok"
    return {"verdict": verdict, "new_sites": new_sites,
            "removed_sites": removed,
            "total": len(current), "baseline_total": len(base_ids)}


def validate_baseline_transition(old, new):
    """Tighten-only: blessing new sites or widening exclusions refused."""
    old_ids, new_ids = _baseline_ids(old), _baseline_ids(new)
    if old_ids is None or new_ids is None:
        return {"verdict": "bad_input",
                "reason": "both baselines must carry sites lists"}
    blessed = sorted(new_ids - old_ids)
    old_excl = set(old.get("exclusions") or ())
    new_excl = set(new.get("exclusions") or ())
    widened = sorted(new_excl - old_excl)
    if blessed or widened:
        return {"verdict": "regression", "blessed_sites": blessed,
                "widened_exclusions": widened}
    return {"verdict": "ok", "removed_sites": sorted(old_ids - new_ids),
            "removed_exclusions": sorted(old_excl - new_excl)}
