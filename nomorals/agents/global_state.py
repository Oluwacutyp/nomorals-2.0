"""Global-state ratchet: process-lifetime mutable state must be named.

Pure stdlib over path->text mappings. Devon is long-running and serves many
audiences from one process, so a module-level dict/list/set mutated inside
functions is hidden shared state: it survives requests, can leak one
audience's data into another's turn, grows without an owner, and makes tests
order-dependent. This organ finds mutable module globals that functions
mutate, globals rebound under ``global``, and public mutable globals exposed
to importers, then ratchets them so a new site regresses even when the total
falls.

Scope, honestly: intra-module and syntactic only. It does not follow aliases
passed into other modules, attribute mutation on arbitrary objects, class
attributes, or imported names mutated here (counted as a named residual).
Module-level initialization mutations are counted separately: building a
registry at import is a different shape from mutating it per request.
"""
from __future__ import annotations

import ast
import fnmatch
from datetime import date

_MUTABLE_CALLS = {"dict", "list", "set", "bytearray", "defaultdict",
                  "Counter", "deque", "OrderedDict"}
_IMMUTABLE_CALLS = {"tuple", "frozenset", "str", "bytes", "int", "float",
                    "bool", "complex"}
_GROWTH_METHODS = {"append", "extend", "add", "update", "setdefault",
                   "insert", "push", "enqueue"}
_REMOVAL_METHODS = {"pop", "clear", "remove", "discard", "popleft",
                    "popitem", "dequeue"}
_MUTATING_METHODS = _GROWTH_METHODS | _REMOVAL_METHODS | {
    "sort", "reverse", "rotate"}


def _bad(reason):
    return {"verdict": "bad_input", "reason": reason, "sites": [],
            "counts": {}, "denominator": {"sources_scanned": 0}}


def _parse_today(today):
    if today is None:
        return date.today(), None
    if isinstance(today, date):
        return today, None
    if isinstance(today, str):
        parts = today.strip().split("-")
        if len(parts) == 3:
            try:
                return date(int(parts[0]), int(parts[1]), int(parts[2])), None
            except ValueError:
                pass
    return None, "today must be a date or YYYY-MM-DD string"


def _is_test_path(path):
    name = path.rsplit("/", 1)[-1]
    return (path.startswith("tests/") or "/tests/" in path
            or name.startswith("test_") or name.endswith("_test.py")
            or name == "conftest.py")


def _call_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _classify_value(node):
    """mutable / immutable / unknown for a module-level assigned value."""
    if isinstance(node, (ast.Dict, ast.List, ast.Set, ast.ListComp,
                         ast.SetComp, ast.DictComp)):
        return "mutable"
    if isinstance(node, ast.Call):
        name = _call_name(node.func)
        if name in _MUTABLE_CALLS:
            return "mutable"
        if name in _IMMUTABLE_CALLS:
            return "immutable"
        return "unknown"
    if isinstance(node, (ast.Constant, ast.Tuple, ast.BinOp, ast.UnaryOp,
                         ast.JoinedStr)):
        return "immutable"
    if isinstance(node, ast.Name):
        return "alias"
    return "unknown"


def _target_names(node):
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        out = []
        for elt in node.elts:
            out.extend(_target_names(elt))
        return out
    return []


class _Global:
    def __init__(self, name, kind, line, conditional=False):
        self.name = name
        self.kind = kind  # mutable / immutable / unknown / alias
        self.line = line
        self.conditional = conditional
        self.alias_of = None
        self.init_mutations = 0
        self.mutations = []       # (qualname, method-or-shape, growth?)
        self.rebindings = []      # qualnames assigning under `global`
        self.reads = 0


class _Scanner:
    def __init__(self, path):
        self.path = path
        self.globals = {}
        self.imported = set()
        self.functions = 0
        self.statements = 0
        self.shadowed_mutations = 0
        self.imported_mutations = 0

    # -- module level -------------------------------------------------
    def collect_module(self, tree):
        for stmt in tree.body:
            self._module_stmt(stmt, conditional=False)
        # Resolve simple aliases to known mutables.
        for g in self.globals.values():
            if g.kind == "alias" and g.alias_of in self.globals:
                target = self.globals[g.alias_of]
                if target.kind == "mutable":
                    g.kind = "mutable"

    def _module_stmt(self, stmt, conditional):
        self.statements += 1
        if isinstance(stmt, ast.Import):
            for a in stmt.names:
                self.imported.add((a.asname or a.name).split(".")[0])
        elif isinstance(stmt, ast.ImportFrom):
            for a in stmt.names:
                self.imported.add(a.asname or a.name)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            value = stmt.value
            targets = stmt.targets if isinstance(stmt, ast.Assign) \
                else [stmt.target]
            if value is not None:
                for t in targets:
                    for name in _target_names(t):
                        g = _Global(name, _classify_value(value),
                                    stmt.lineno, conditional)
                        if isinstance(value, ast.Name):
                            g.alias_of = value.id
                        self.globals[name] = g
            self._record_mutations(stmt, "<module>", [], init=True)
        elif isinstance(stmt, (ast.If, ast.Try)):
            for block in ([stmt.body, stmt.orelse] if isinstance(stmt, ast.If)
                          else [stmt.body, stmt.orelse, stmt.finalbody]
                          + [h.body for h in stmt.handlers]):
                for s in block:
                    self._module_stmt(s, conditional=True)
        elif isinstance(stmt, (ast.With, ast.AsyncWith, ast.For,
                               ast.AsyncFor, ast.While)):
            for s in stmt.body + getattr(stmt, "orelse", []):
                self._module_stmt(s, conditional=True)
        else:
            self._record_mutations(stmt, "<module>", [], init=True)

    # -- scope handling ------------------------------------------------
    def _bound_names(self, func):
        bound, globals_, nonlocals = set(), set(), set()
        args = func.args
        for a in (list(args.posonlyargs) + list(args.args)
                  + list(args.kwonlyargs)):
            bound.add(a.arg)
        if args.vararg:
            bound.add(args.vararg.arg)
        if args.kwarg:
            bound.add(args.kwarg.arg)

        def visit(node):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                bound.add(node.name)
                return  # nested scope: its body is not this scope
            if isinstance(node, ast.Lambda):
                return
            if isinstance(node, ast.Global):
                globals_.update(node.names)
            elif isinstance(node, ast.Nonlocal):
                nonlocals.update(node.names)
            elif isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store):
                bound.add(node.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    bound.add(a.asname or a.name.split(".")[0])
            elif isinstance(node, ast.ExceptHandler) and node.name:
                bound.add(node.name)
            for child in ast.iter_child_nodes(node):
                visit(child)
        for stmt in func.body:
            visit(stmt)
        return bound, globals_, nonlocals

    def _resolves_global(self, name, scopes):
        """True if `name` here refers to the module global, False if a
        local/closure binding shadows it."""
        for scope in reversed(scopes):
            if name in scope["globals"]:
                return True
            if name in scope["nonlocals"]:
                return False
            if scope["kind"] in ("function", "lambda", "comprehension") \
                    and name in scope["bound"]:
                return False
            if scope["kind"] == "class" and scope is scopes[-1] \
                    and name in scope["bound"]:
                return False
        return True

    # -- mutation recording ---------------------------------------------
    def _record_mutations(self, node, qualname, scopes, init=False):
        # Prune nested scopes: their mutations belong to their own qualname
        # and are recorded when that scope is walked, never double-counted.
        stack = [node]
        nodes = []
        while stack:
            cur = stack.pop()
            nodes.append(cur)
            for child in ast.iter_child_nodes(cur):
                if child is not node and isinstance(
                        child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                ast.ClassDef, ast.Lambda)):
                    continue
                stack.append(child)
        for child in nodes:
            name = shape = None
            growth = False
            if isinstance(child, ast.Call) and \
                    isinstance(child.func, ast.Attribute) and \
                    child.func.attr in _MUTATING_METHODS and \
                    isinstance(child.func.value, ast.Name):
                name, shape = child.func.value.id, child.func.attr
                growth = shape in _GROWTH_METHODS
            elif isinstance(child, (ast.Assign, ast.AnnAssign, ast.AugAssign,
                                    ast.Delete)):
                targets = child.targets if isinstance(child, (ast.Assign,
                                                              ast.Delete)) \
                    else [child.target]
                for t in targets:
                    root = t
                    while isinstance(root, (ast.Subscript, ast.Attribute)):
                        root = root.value
                    if isinstance(t, ast.Subscript) and \
                            isinstance(root, ast.Name):
                        name = root.id
                        shape = "del_item" if isinstance(child, ast.Delete) \
                            else "set_item"
                        growth = shape == "set_item"
                    elif isinstance(child, ast.AugAssign) and \
                            isinstance(t, ast.Name):
                        # `CACHE += x` rebinds unless declared global.
                        if init or self._declared_global(t.id, scopes):
                            name, shape, growth = t.id, "aug_assign", True
            if name is None:
                continue
            if not init and not self._resolves_global(name, scopes):
                self.shadowed_mutations += 1
                continue
            if name in self.globals:
                g = self.globals[name]
                if init:
                    g.init_mutations += 1
                else:
                    g.mutations.append((qualname, shape, growth))
            elif name in self.imported and not init:
                self.imported_mutations += 1

    def _declared_global(self, name, scopes):
        return any(name in s["globals"] for s in scopes)

    def walk_scopes(self, node, qualname, scopes):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions += 1
                bound, globals_, nonlocals = self._bound_names(child)
                scope = {"kind": "function", "bound": bound,
                         "globals": globals_, "nonlocals": nonlocals}
                q = f"{qualname}.{child.name}" if qualname else child.name
                for stmt in child.body:
                    self._function_stmt(stmt, q, scopes + [scope])
            elif isinstance(child, ast.ClassDef):
                bound = set()
                for stmt in child.body:
                    if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                        targets = stmt.targets if isinstance(stmt, ast.Assign) \
                            else [stmt.target]
                        for t in targets:
                            bound.update(_target_names(t))
                scope = {"kind": "class", "bound": bound,
                         "globals": set(), "nonlocals": set()}
                q = f"{qualname}.{child.name}" if qualname else child.name
                for stmt in child.body:
                    if not isinstance(stmt, (ast.FunctionDef,
                                             ast.AsyncFunctionDef,
                                             ast.ClassDef)):
                        self._record_mutations(stmt, q, scopes + [scope])
                self.walk_scopes(child, q, scopes + [scope])
            else:
                self.walk_scopes(child, qualname, scopes)

    def _function_stmt(self, stmt, qualname, scopes):
        # Rebinding under `global` is its own site shape, including in
        # nested blocks of this function (nested scopes pruned).
        stack = [stmt]
        while stack:
            node = stack.pop()
            if node is not stmt and isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef,
                           ast.ClassDef, ast.Lambda)):
                continue
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) \
                    else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name) and \
                            self._declared_global(t.id, scopes) and \
                            t.id in self.globals:
                        self.globals[t.id].rebindings.append(qualname)
            stack.extend(ast.iter_child_nodes(node))
        self._record_mutations(stmt, qualname, scopes)
        self.walk_scopes(stmt, qualname, scopes)

    def sites(self):
        out = []
        for name in sorted(self.globals):
            g = self.globals[name]
            kinds = []
            if g.mutations and g.kind == "mutable":
                kinds.append("mutated_mutable_global")
            elif g.mutations and g.kind == "unknown":
                kinds.append("mutated_unknown_global")
            if g.rebindings:
                kinds.append("global_rebinding")
            if g.kind == "mutable" and not name.startswith("_") \
                    and name != "__all__":
                kinds.append("exposed_mutable_global")
            for kind in kinds:
                out.append({
                    "id": f"{self.path}:{name}:{kind}",
                    "path": self.path, "name": name, "kind": kind,
                    "line": g.line, "conditional": g.conditional,
                    "alias_of": g.alias_of,
                    "mutation_count": len(g.mutations),
                    "growth_mutations": sum(1 for m in g.mutations if m[2]),
                    "removal_mutations": sum(
                        1 for m in g.mutations
                        if m[1] in _REMOVAL_METHODS or m[1] == "del_item"),
                    "mutation_shapes": sorted({m[1] for m in g.mutations}),
                    "mutated_in": sorted({m[0] for m in g.mutations}),
                    "rebinding_count": len(g.rebindings),
                    "rebound_in": sorted(set(g.rebindings)),
                    "init_mutations": g.init_mutations,
                    "reason": {
                        "mutated_mutable_global":
                            "mutable module global mutated inside functions; "
                            "state survives requests and audiences",
                        "mutated_unknown_global":
                            "module global of unknown construction mutated "
                            "inside functions",
                        "global_rebinding":
                            "module global rebound under `global` inside "
                            "functions",
                        "exposed_mutable_global":
                            "public mutable module global importers can "
                            "mutate",
                    }[kind],
                })
        return out


def scan_global_state(sources, *, exclusions=(), include_test_files=False):
    """Scan {path: text}. Verdicts: clean / global_state_found / unknown /
    no_sources / bad_input. Nothing scanned is never clean."""
    if not isinstance(sources, dict):
        return _bad("sources must be a dict of path->text")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "denominator": {"sources_scanned": 0, "sources_excluded": 0,
                                "test_files_exempt": 0},
                "exclusions_unused": list(exclusions or ())}
    if not all(isinstance(k, str) and isinstance(v, str)
               for k, v in sources.items()):
        return _bad("sources keys and values must be strings")
    if exclusions is None or isinstance(exclusions, str) or \
            not all(isinstance(e, str) for e in exclusions):
        return _bad("exclusions must be an iterable of path strings")
    if not isinstance(include_test_files, bool):
        return _bad("include_test_files must be a bool")
    excl = tuple(exclusions)
    used_excl = set()
    sites, parse_errors = [], []
    scanned = excluded = exempt = functions = statements = 0
    globals_total = mutable_total = init_mutations = 0
    shadowed = imported_mutations = 0
    for path in sorted(sources):
        hit = next((e for e in excl
                    if path == e or path.startswith(e.rstrip("/") + "/")
                    or fnmatch.fnmatch(path, e)), None)
        if hit is not None:
            used_excl.add(hit); excluded += 1; continue
        if _is_test_path(path) and not include_test_files:
            exempt += 1; continue
        if not path.endswith(".py"):
            continue
        scanned += 1
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append({"path": path, "line": exc.lineno,
                                 "error": exc.msg})
            continue
        scanner = _Scanner(path)
        scanner.collect_module(tree)
        scanner.walk_scopes(tree, "", [])
        sites.extend(scanner.sites())
        functions += scanner.functions
        statements += scanner.statements
        globals_total += len(scanner.globals)
        mutable_total += sum(1 for g in scanner.globals.values()
                             if g.kind == "mutable")
        init_mutations += sum(g.init_mutations
                              for g in scanner.globals.values())
        shadowed += scanner.shadowed_mutations
        imported_mutations += scanner.imported_mutations
    counts = {}
    for site in sites:
        counts[site["kind"]] = counts.get(site["kind"], 0) + 1
    counts["mutations_total"] = sum(s["mutation_count"] for s in sites)
    counts["growth_mutations"] = sum(s["growth_mutations"] for s in sites)
    if scanned == 0:
        verdict = "unknown"
    elif parse_errors:
        verdict = "unknown"
    elif sites:
        verdict = "global_state_found"
    elif statements == 0:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "sites": sites, "counts": counts,
            "parse_errors": parse_errors,
            "denominator": {"sources_scanned": scanned,
                            "sources_excluded": excluded,
                            "test_files_exempt": exempt,
                            "module_globals": globals_total,
                            "mutable_globals": mutable_total,
                            "init_mutations": init_mutations,
                            "shadowed_mutations": shadowed,
                            "imported_mutations_residual": imported_mutations,
                            "functions_scanned": functions,
                            "statements_scanned": statements,
                            "sites_total": len(sites)},
            "exclusions_unused": [e for e in excl if e not in used_excl]}


def make_baseline(scan, *, recorded_at=None, exclusions=()):
    if not isinstance(scan, dict) or "sites" not in scan:
        return _bad("scan must be a scan_global_state result")
    rec, err = _parse_today(recorded_at)
    if err:
        return _bad(err)
    return {"ids": sorted(s["id"] for s in scan["sites"]),
            "mutations": {s["id"]: s["mutation_count"] + s["rebinding_count"]
                          for s in scan["sites"]},
            "recorded_at": rec.isoformat(), "exclusions": list(exclusions)}


def check_ratchet(scan, baseline, *, today=None, max_age_days=90):
    """New global-state site regresses even when the total falls; a known
    site gaining mutation/rebinding sites also regresses. Unknown scan
    cannot pass."""
    if not isinstance(scan, dict) or "sites" not in scan or \
            not isinstance(baseline, dict) or "ids" not in baseline:
        return _bad("scan and baseline (with ids) required")
    today_d, err = _parse_today(today)
    if err:
        return _bad(err)
    rec, err = _parse_today(baseline.get("recorded_at"))
    if err or rec is None:
        return _bad("baseline recorded_at must be YYYY-MM-DD")
    age = (today_d - rec).days
    stale = age > max_age_days or age < 0
    base_ids = set(baseline["ids"])
    base_mut = baseline.get("mutations", {})
    current = {s["id"]: s for s in scan["sites"]}
    new = sorted(set(current) - base_ids)
    resolved = sorted(base_ids - set(current))
    worsened = sorted(
        sid for sid in set(current) & base_ids
        if current[sid]["mutation_count"] + current[sid]["rebinding_count"]
        > base_mut.get(sid, 0))
    regressions = []
    if scan.get("verdict") == "unknown":
        regressions.append({"kind": "unknown_scan"})
    if new:
        regressions.append({"kind": "new_global_state", "ids": new})
    if worsened:
        regressions.append({"kind": "worsened_global_state", "ids": worsened})
    if stale:
        regressions.append({"kind": "stale_baseline", "age_days": age})
    return {"verdict": "regression" if regressions else "ok",
            "new": new, "resolved": resolved, "worsened": worsened,
            "stale_baseline": stale, "age_days": age,
            "regressions": regressions,
            "denominator": scan.get("denominator", {})}


def validate_baseline_transition(old, new):
    """Tighten-only: no added ids, no grown mutation counts, no added
    exclusions, recorded_at never backwards."""
    for b in (old, new):
        if not isinstance(b, dict) or "ids" not in b:
            return _bad("baselines with ids required")
    added = sorted(set(new["ids"]) - set(old["ids"]))
    added_excl = sorted(set(new.get("exclusions", []))
                        - set(old.get("exclusions", [])))
    grown = sorted(sid for sid in set(new["ids"]) & set(old["ids"])
                   if new.get("mutations", {}).get(sid, 0)
                   > old.get("mutations", {}).get(sid, 0))
    problems = []
    if added:
        problems.append({"kind": "blessed_new_global_state", "ids": added})
    if grown:
        problems.append({"kind": "grown_global_state", "ids": grown})
    if added_excl:
        problems.append({"kind": "exclusion_widening",
                         "exclusions": added_excl})
    old_d, _ = _parse_today(old.get("recorded_at"))
    new_d, _ = _parse_today(new.get("recorded_at"))
    if old_d and new_d and new_d < old_d:
        problems.append({"kind": "recorded_at_backwards"})
    return {"verdict": "refused" if problems else "ok", "problems": problems,
            "removed": sorted(set(old["ids"]) - set(new["ids"]))}
