"""Unbounded-queue ratchet: a queue with no bound must be named.

Pure stdlib over path->text mappings. The house queues already bound
themselves -- ``storage/queue.py`` WorkQueue raises ``QueueFull`` past
``max_depth``, the camwall RequestQueue drops oldest at capacity, and
``core/logging_setup.py`` builds ``Queue(maxsize=queue_size)`` -- and
the unbounded-cache / global-state / timeout organs cover neighbouring
growth shapes. But nothing finds a stdlib queue constructed with no
bound at all: ``queue.Queue()``, ``asyncio.Queue()`` (``maxsize<=0``
means infinite), ``multiprocessing.Queue()``, ``SimpleQueue`` (which
cannot be bounded), or ``collections.deque()`` with no ``maxlen``.
In a long-running multi-audience process a producer that outruns its
consumer then grows memory until the process dies, while the
construction site reads like ordinary plumbing.

Only resolved stdlib constructors are judged. A positive literal (or a
module constant resolving to one) is counted bounded; a missing,
zero, negative, or ``None`` bound is flagged by kind; a bound
expression that cannot be proven (parameter, call, attribute,
``**kwargs``) is named unknown, never counted clean. Unknown
receivers (``ctx.Queue()``), unimported bare names, and shadowed roots
are counted in the denominator, never guessed at.
"""
from __future__ import annotations

import ast
import re
from datetime import date, datetime, timezone

_TEST_RE = re.compile(r"(^|/)(tests?|conftest\.py)(/|$)|(^|/)test_[^/]*\.py$|"
                      r"_test\.py$")

# module -> {constructor: bound parameter name or None if unboundable}
_CATALOGUE = {
    "queue": {"Queue": "maxsize", "LifoQueue": "maxsize",
              "PriorityQueue": "maxsize", "SimpleQueue": None},
    "asyncio": {"Queue": "maxsize"},
    "multiprocessing": {"Queue": "maxsize", "JoinableQueue": "maxsize",
                        "SimpleQueue": None},
    "collections": {"deque": "maxlen"},
}
# submodule spellings that still resolve to a catalogue module
_SUBMODULES = {("asyncio", "queues"): "asyncio",
               ("multiprocessing", "queues"): "multiprocessing"}
_CTOR_NAMES = {name for ctors in _CATALOGUE.values() for name in ctors}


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


def _int_literal(node):
    """Int value of a literal (incl. unary +/-), else None sentinel pair."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int) \
            and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op,
                                                     (ast.USub, ast.UAdd)):
        inner = _int_literal(node.operand)
        if inner is not None:
            return -inner if isinstance(node.op, ast.USub) else inner
    return None


class _Scope:
    __slots__ = ("kind", "modules", "ctors", "bindings", "constants")

    def __init__(self, kind):
        self.kind = kind            # module / function / class / comp
        self.modules = {}           # local name -> catalogue module
        self.ctors = {}             # local name -> (module, ctor)
        self.bindings = set()       # names bound non-import in this scope
        self.constants = {}         # name -> int value or None if rebound


def _collect_bindings(stmts, scope):
    """Names bound in this scope (not nested scopes), imports recorded."""
    stack = list(stmts)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            scope.bindings.add(node.name)
            continue  # nested scope: do not descend
        if isinstance(node, ast.Lambda):
            continue
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp,
                             ast.DictComp)):
            for gen in node.generators:
                stack.append(gen.iter)
            continue
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                local = alias.asname or root
                if root in _CATALOGUE and (alias.asname or
                                           alias.name == root):
                    scope.modules[local] = root
                else:
                    scope.bindings.add(local)
            continue
        if isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module in _CATALOGUE:
                for alias in node.names:
                    if alias.name in _CATALOGUE[node.module]:
                        scope.ctors[alias.asname or alias.name] = (
                            node.module, alias.name)
                    else:
                        scope.bindings.add(alias.asname or alias.name)
            else:
                for alias in node.names:
                    if alias.name != "*":
                        scope.bindings.add(alias.asname or alias.name)
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            scope.bindings.add(node.id)
        if isinstance(node, ast.ExceptHandler) and node.name:
            scope.bindings.add(node.name)
        stack.extend(ast.iter_child_nodes(node))


def _collect_constants(stmts, scope):
    """Module-level single-assignment int constants, for bound proof."""
    for node in stmts:
        target = value = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and \
                isinstance(node.targets[0], ast.Name):
            target, value = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and \
                isinstance(node.target, ast.Name) and node.value is not None:
            target, value = node.target.id, node.value
        if target is None:
            continue
        val = _int_literal(value)
        if target in scope.constants or val is None:
            scope.constants[target] = None  # rebound / unprovable
        else:
            scope.constants[target] = val


def _params(node):
    args = node.args
    names = [a.arg for a in list(args.posonlyargs) + list(args.args) +
             list(args.kwonlyargs)]
    if args.vararg:
        names.append(args.vararg.arg)
    if args.kwarg:
        names.append(args.kwarg.arg)
    return names


class _Scanner:
    def __init__(self, path):
        self.path = path
        self.sites = []        # (qualname, line, kind, detail)
        self.unknowns = []     # (qualname, line, detail)
        self.bounded = 0
        self.unknown_receivers = 0
        self.unknown_origins = 0
        self.shadowed = 0
        self.resolved = 0

    # -- name resolution -------------------------------------------------
    def _lookup(self, name, scopes):
        """('module', mod) / ('ctor', (mod, ctor)) / 'shadowed' / None."""
        for scope in reversed(scopes):
            if scope.kind == "class" and scope is not scopes[-1]:
                continue  # methods do not see class-scope names
            if name in scope.ctors:
                return ("ctor", scope.ctors[name])
            if name in scope.modules:
                return ("module", scope.modules[name])
            if name in scope.bindings:
                return "shadowed"
        return None

    def _constant(self, name, scopes):
        for scope in reversed(scopes):
            if scope.kind == "module":
                return scope.constants.get(name)
            if name in scope.bindings or name in scope.ctors or \
                    name in scope.modules:
                return None
        return None

    # -- bound judgement -------------------------------------------------
    def _judge(self, module, ctor, node, scopes):
        """Return (kind, detail) flagged, ('bounded', detail),
        or ('unknown', detail)."""
        param = _CATALOGUE[module][ctor]
        label = f"{module}.{ctor}"
        if param is None:
            return "unbounded_simple_queue", f"{label}:no_bound_parameter"
        # locate the bound argument
        bound = None
        starred = kwargs = False
        positional = 1 if ctor == "deque" else 0  # deque(iterable, maxlen)
        for i, arg in enumerate(node.args):
            if isinstance(arg, ast.Starred):
                starred = True
            elif i == positional:
                bound = arg
        for kw in node.keywords:
            if kw.arg is None:
                kwargs = True
            elif kw.arg == param:
                bound = kw.value
        if bound is None:
            if starred or kwargs:
                return "unknown", f"{label}:{param}_in_starred_or_kwargs"
            kind = "unbounded_deque" if ctor == "deque" \
                else "unbounded_queue"
            return kind, f"{label}:{param}_missing"
        if isinstance(bound, ast.Constant) and bound.value is None:
            if ctor == "deque":
                return "unbounded_deque", f"{label}:maxlen_none"
            return "invalid_bound", f"{label}:{param}_none"
        if isinstance(bound, ast.Constant) and \
                isinstance(bound.value, bool):
            return "invalid_bound", f"{label}:{param}_bool"
        val = _int_literal(bound)
        if val is None and isinstance(bound, ast.Name):
            val = self._constant(bound.id, scopes)
            if val is not None:
                detail = f"{label}:{param}_constant"
                return ("bounded", detail) if val > 0 or \
                    (ctor == "deque" and val == 0) else \
                    self._unbounded(module, ctor, label, param, val)
        if val is None:
            if isinstance(bound, ast.Constant):
                return "invalid_bound", f"{label}:{param}_not_an_int"
            return "unknown", f"{label}:{param}_expression"
        if val > 0 or (ctor == "deque" and val == 0):
            return "bounded", f"{label}:{param}_literal"
        return self._unbounded(module, ctor, label, param, val)

    @staticmethod
    def _unbounded(module, ctor, label, param, val):
        if ctor == "deque":  # negative maxlen raises at runtime
            return "invalid_bound", f"{label}:maxlen_negative"
        word = "zero" if val == 0 else "negative"
        return "unbounded_queue", f"{label}:{param}_{word}"

    def _record(self, module, ctor, node, qual, scopes):
        self.resolved += 1
        kind, detail = self._judge(module, ctor, node, scopes)
        if kind == "bounded":
            self.bounded += 1
        elif kind == "unknown":
            self.unknowns.append((qual, node.lineno, detail))
        else:
            self.sites.append((qual, node.lineno, kind, detail))

    # -- walk ------------------------------------------------------------
    def walk(self, tree):
        scope = _Scope("module")
        _collect_bindings(tree.body, scope)
        _collect_constants(tree.body, scope)
        # a module-level rebinding of an imported root shadows it
        for name in list(scope.modules) + list(scope.ctors):
            if name in scope.bindings:
                scope.modules.pop(name, None)
                scope.ctors.pop(name, None)
        self._walk_body(tree.body, "<module>", [scope])

    def _walk_body(self, stmts, qual, scopes):
        for stmt in stmts:
            self._walk_node(stmt, qual, scopes)

    def _walk_node(self, node, qual, scopes):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                self._walk_node(dec, qual, scopes)
            for default in list(node.args.defaults) + \
                    [d for d in node.args.kw_defaults if d is not None]:
                self._walk_node(default, qual, scopes)
            scope = _Scope("function")
            scope.bindings.update(_params(node))
            _collect_bindings(node.body, scope)
            for name in list(scope.modules) + list(scope.ctors):
                if name in scope.bindings:
                    scope.modules.pop(name, None)
                    scope.ctors.pop(name, None)
            nqual = node.name if qual == "<module>" \
                else f"{qual}.{node.name}"
            self._walk_body(node.body, nqual, scopes + [scope])
            return
        if isinstance(node, ast.ClassDef):
            for dec in node.decorator_list:
                self._walk_node(dec, qual, scopes)
            for base in node.bases:
                self._walk_node(base, qual, scopes)
            scope = _Scope("class")
            _collect_bindings(node.body, scope)
            nqual = node.name if qual == "<module>" \
                else f"{qual}.{node.name}"
            self._walk_body(node.body, nqual, scopes + [scope])
            return
        if isinstance(node, ast.Lambda):
            scope = _Scope("function")
            scope.bindings.update(_params(node))
            self._walk_node(node.body, qual, scopes + [scope])
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp,
                             ast.DictComp)):
            scope = _Scope("comp")
            for gen in node.generators:
                for sub in ast.walk(gen.target):
                    if isinstance(sub, ast.Name):
                        scope.bindings.add(sub.id)
            for child in ast.iter_child_nodes(node):
                self._walk_node(child, qual, scopes + [scope])
            return
        if isinstance(node, ast.Call):
            self._call(node, qual, scopes)
        for child in ast.iter_child_nodes(node):
            self._walk_node(child, qual, scopes)

    def _call(self, node, qual, scopes):
        func = node.func
        if isinstance(func, ast.Subscript):  # Queue[int](...)
            func = func.value
        if isinstance(func, ast.Name):
            found = self._lookup(func.id, scopes)
            if isinstance(found, tuple) and found[0] == "ctor":
                module, ctor = found[1]
                self._record(module, ctor, node, qual, scopes)
            elif found == "shadowed":
                if func.id in _CTOR_NAMES:
                    self.shadowed += 1
            elif func.id in _CTOR_NAMES:
                self.unknown_origins += 1
            return
        if isinstance(func, ast.Attribute) and func.attr in _CTOR_NAMES:
            recv = func.value
            if isinstance(recv, ast.Name):
                found = self._lookup(recv.id, scopes)
                if isinstance(found, tuple) and found[0] == "module" and \
                        func.attr in _CATALOGUE[found[1]]:
                    self._record(found[1], func.attr, node, qual, scopes)
                    return
                if found == "shadowed" and recv.id in _CATALOGUE:
                    self.shadowed += 1
                    return
            elif isinstance(recv, ast.Attribute) and \
                    isinstance(recv.value, ast.Name):
                found = self._lookup(recv.value.id, scopes)
                if isinstance(found, tuple) and found[0] == "module":
                    module = _SUBMODULES.get((found[1], recv.attr))
                    if module and func.attr in _CATALOGUE[module]:
                        self._record(module, func.attr, node, qual, scopes)
                        return
            self.unknown_receivers += 1


def scan_unbounded_queues(sources, *, exclusions=(), include_tests=False):
    """Scan {path: text} for unbounded stdlib queue constructions.

    Verdicts: unbounded_queue_found / clean / no_queue_sites / unknown /
    no_sources / bad_input. Empty, all-excluded, or a bound that cannot
    be proven is never clean.
    """
    if not isinstance(sources, dict):
        return _bad("sources must be a dict of path->text")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "unknowns": [],
                "denominator": {"sources_scanned": 0, "sources_excluded": 0,
                                "test_files_exempt": 0, "queue_sites": 0,
                                "bounded_sites": 0,
                                "unknown_bound_sites": 0,
                                "unknown_receivers": 0,
                                "unknown_origins": 0, "shadowed_sites": 0},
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
    sites, unknowns, counts = [], [], {}
    scanned = excluded = test_exempt = 0
    resolved = bounded = unknown_recv = unknown_orig = shadowed = 0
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
        bounded += scanner.bounded
        unknown_recv += scanner.unknown_receivers
        unknown_orig += scanner.unknown_origins
        shadowed += scanner.shadowed
        for qual, line, detail in scanner.unknowns:
            unknowns.append({"path": path, "line": line,
                             "qualname": qual, "detail": detail})
        for qual, line, kind, detail in scanner.sites:
            base_id = f"{path}:{qual}:{kind}:{detail}"
            seen[base_id] = seen.get(base_id, 0) + 1
            sites.append({"id": f"{base_id}#{seen[base_id]}",
                          "path": path, "line": line, "kind": kind,
                          "qualname": qual, "detail": detail})
            counts[kind] = counts.get(kind, 0) + 1
    denominator = {"sources_scanned": scanned, "sources_excluded": excluded,
                   "test_files_exempt": test_exempt,
                   "queue_sites": resolved, "bounded_sites": bounded,
                   "unknown_bound_sites": len(unknowns),
                   "unknown_receivers": unknown_recv,
                   "unknown_origins": unknown_orig,
                   "shadowed_sites": shadowed,
                   "parse_failures": parse_failures}
    if parse_failures or scanned == 0:
        verdict = "unknown"
    elif sites:
        verdict = "unbounded_queue_found"
    elif unknowns:
        verdict = "unknown"
    elif resolved:
        verdict = "clean"
    else:
        verdict = "no_queue_sites"
    return {"verdict": verdict, "sites": sites, "counts": counts,
            "unknowns": unknowns, "denominator": denominator,
            "exclusions": list(excl),
            "exclusions_unused": [e for e in excl if e not in used_excl]}


def make_baseline(scan, *, recorded_at=None, exclusions=None):
    if not isinstance(scan, dict) or "sites" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_unbounded_queues result"}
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
    """New unbounded site regresses even when the total falls."""
    if not isinstance(scan, dict) or "sites" not in scan or \
            "verdict" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_unbounded_queues result"}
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
    """Tighten-only: blessing new sites or widening exclusions is refused."""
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
