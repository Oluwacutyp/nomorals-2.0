"""Unsorted-order ratchet (Workshop 45).

Pure stdlib static scan over ``path -> text`` sources.  Finds places where
an order nobody promised -- directory listing order (``os.listdir``,
``os.scandir``, ``Path.iterdir``/``glob``/``rglob``, ``glob.glob``) or set
iteration order (set/frozenset literals, comprehensions and constructors,
hash-dependent for strings) -- reaches an observable sink without a
``sorted()`` (or ``.sort()``) in between, so output, first-pick and
processing order change between machines, filesystems and runs:

* ``unsorted_iteration`` -- ``for name in os.listdir(p):`` / iterating a
  set, where the loop body is not provably order-insensitive.
* ``unsorted_materialised`` -- ``list(os.listdir(p))`` / ``tuple({...})``
  built as a value (starred into a list/tuple counts too).
* ``unsorted_returned`` -- returning or yielding the unsorted producer
  (or a materialisation of it) to a caller.
* ``unsorted_joined`` -- ``", ".join(os.listdir(p))``: the string itself
  is order-dependent.
* ``unsorted_pick_first`` -- ``os.listdir(p)[0]`` / ``next(iter({...}))``:
  "the first" of an unordered source is arbitrary.

Counted in the denominator, never flagged: ``sorted(producer)`` and
``name.sort()`` before the use, order-insensitive consumers (``set()``,
``len()``, ``any()``/``all()``, ``min()``/``max()``/``sum()``, membership,
truthiness), set comprehensions over a producer, and loop bodies that only
accumulate into a set / counter.  Unknown, never guessed: unproven
receivers (``x.iterdir()`` where ``x`` is not a proven ``Path``), shadowed
``sorted``/``set``/producer names, producers handed to an unknown callable
or stored into a container/attribute, and producers captured by a lambda.
Dict order is insertion order and is not this organ's business; randomness
is Workshop 27's, hash persistence is Workshop 36's.

Honesty rules, shared with the other workshop ratchets: garbage input is
``bad_input`` naming the field, empty input is ``no_sources``, a scan with
no order sites at all is ``no_order_sites`` (never "clean"), parse
failures and all-exempt scans are ``unknown``, test files are exempt and
counted unless opted in, exclusions are counted and unused exclusions are
named, site identity is stable across line moves, and the ratchet is
tighten-only: a new site regresses even when the total falls, and an
unknown scan cannot pass.

Slice 1 is pure: no wiring, no census move.  Slice 2 (repo door, baseline
file, CI gate) is named in the PR.  Residuals: a consumer that sorts
internally, a loop whose order genuinely does not matter but whose body is
not provably order-insensitive, and cross-scope/cross-module provenance
need an exclusion or a marker; they are counted unknown where the scan
can see them and never guessed.
"""

from __future__ import annotations

import ast
import hashlib
from collections import Counter

__all__ = ["scan_sources", "check_ratchet", "validate_baseline_transition"]

_BASELINE_VERSION = 1

_DIRECTORY_ATTRS = {"listdir", "scandir", "iterdir", "glob", "rglob", "iglob"}
_SAFE_CONSUMERS = {"len", "any", "all", "min", "max", "sum", "bool"}
_WRAPPERS = {"list", "tuple", "set", "frozenset", "sorted"}


def _is_test_path(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        "tests" in parts[:-1]
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _call_name(node):
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


class _FileScan:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self.safe = 0
        self.unknown = 0
        self._seen = Counter()
        # Import provenance: local name -> ("module", "os"/"glob"/"pathlib")
        # or ("from", module, original name).
        self.imports = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    self.imports[alias.asname or root] = ("module", root)
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                for alias in node.names:
                    self.imports[alias.asname or alias.name] = (
                        "from", root, alias.name)
        # Module-level rebinding shadows the imported/builtin meaning.
        self.module_shadowed = set()
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                if stmt.name in self.imports or stmt.name in (
                        _WRAPPERS | _SAFE_CONSUMERS):
                    self.module_shadowed.add(stmt.name)
            elif isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    for child in ast.walk(target):
                        if isinstance(child, ast.Name) and (
                                child.id in self.imports
                                or child.id in (_WRAPPERS | _SAFE_CONSUMERS)):
                            self.module_shadowed.add(child.id)

    def flag(self, kind, qualname, name, node, detail):
        base = f"{self.path}|{kind}|{qualname}|{name}"
        self._seen[base] += 1
        identity = base if self._seen[base] == 1 else f"{base}#{self._seen[base]}"
        self.findings.append({
            "identity": identity,
            "kind": kind,
            "path": self.path,
            "qualname": qualname,
            "name": name,
            "line": getattr(node, "lineno", None),
            "detail": detail,
            "fingerprint": hashlib.sha256(identity.encode()).hexdigest()[:12],
        })


class _Scope:
    """One module/class/function scope: own bindings, own nodes."""

    def __init__(self, scan, qualname, shadowed):
        self.scan = scan
        self.qualname = qualname or "<module>"
        self.shadowed = set(shadowed) | scan.module_shadowed
        self.bindings = {}      # name -> ("producer", label) | ("path",) | ("other",)
        self.sort_lines = {}    # name -> [lineno of name.sort()]


def _own_nodes(root):
    """Nodes in this scope, not descending into nested scopes/lambdas.
    Comprehensions stay (their iterables are this scope's business)."""
    stack = list(root.body) if hasattr(root, "body") else []
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef, ast.Lambda)):
            continue
        yield node
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef, ast.Lambda)):
                continue
            stack.append(child)


def _is_path_expr(scope, node) -> bool:
    """Proven pathlib.Path construction / binding."""
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name):
            imp = scope.scan.imports.get(func.id)
            if imp == ("from", "pathlib", "Path") and func.id not in scope.shadowed:
                return True
            if func.id == "Path" and func.id not in scope.shadowed \
                    and func.id not in scope.scan.imports:
                return False  # unproven bare Path: never guessed
        if isinstance(func, ast.Attribute) and func.attr == "Path" \
                and isinstance(func.value, ast.Name):
            imp = scope.scan.imports.get(func.value.id)
            if imp == ("module", "pathlib") and func.value.id not in scope.shadowed:
                return True
        # Path(...).joinpath(...) / parent chains stay Paths.
        if isinstance(func, ast.Attribute) and func.attr in (
                "joinpath", "resolve", "absolute", "with_name", "with_suffix"):
            return _is_path_expr(scope, func.value)
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        return _is_path_expr(scope, node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _is_path_expr(scope, node.left)
    if isinstance(node, ast.Name):
        return scope.bindings.get(node.id) == ("path",)
    return False


def _producer(scope, node):
    """(label, source) when node provably yields unordered items, else None.
    ``list``/``tuple`` materialisations of a producer stay producers;
    ``sorted`` never is one."""
    scan = scope.scan
    if isinstance(node, (ast.Set, ast.SetComp)):
        return ("set literal", "set")
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if isinstance(func, ast.Name):
        name = func.id
        if name in scope.shadowed:
            return None
        if name in ("set", "frozenset") and name not in scan.imports:
            return (f"{name}()", "set")
        if name in ("enumerate", "reversed", "iter") and name not in scan.imports and node.args:
            inner = _producer(scope, node.args[0])
            if inner:
                return (f"{name}({inner[0]})", inner[1])
            if isinstance(node.args[0], ast.Name):
                binding = scope.bindings.get(node.args[0].id)
                if binding and binding[0] == "producer":
                    return (f"{name}({node.args[0].id})", binding[2])
            return None
        if name in ("list", "tuple") and name not in scan.imports and node.args:
            inner = _producer(scope, node.args[0])
            if inner:
                return (f"{name}({inner[0]})", inner[1])
            if isinstance(node.args[0], ast.Name):
                binding = scope.bindings.get(node.args[0].id)
                if binding and binding[0] == "producer":
                    return (f"{name}({node.args[0].id})", binding[2])
            return None
        imp = scan.imports.get(name)
        if imp and imp[0] == "from":
            _, module, original = imp
            if module == "os" and original in ("listdir", "scandir"):
                return (f"os.{original}", "directory")
            if module == "glob" and original in ("glob", "iglob"):
                return (f"glob.{original}", "directory")
        return None
    if isinstance(func, ast.Attribute) and func.attr in _DIRECTORY_ATTRS:
        receiver = func.value
        if isinstance(receiver, ast.Name):
            imp = scan.imports.get(receiver.id)
            if receiver.id not in scope.shadowed and imp and imp[0] == "module":
                if imp[1] == "os" and func.attr in ("listdir", "scandir"):
                    return (f"os.{func.attr}", "directory")
                if imp[1] == "glob" and func.attr in ("glob", "iglob"):
                    return (f"glob.{func.attr}", "directory")
        if func.attr in ("iterdir", "glob", "rglob") and _is_path_expr(scope, receiver):
            return (f"Path.{func.attr}", "directory")
    return None


def _unknown_receiver(scope, node) -> bool:
    """Directory-shaped call whose receiver/order we cannot prove."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Name):
        # Shadowed producer / sorted / set names: counted, never trusted.
        if func.id in scope.shadowed and (
                func.id in scope.scan.imports
                or func.id in ("sorted", "set", "frozenset", "list", "tuple")):
            return True
        return False
    if isinstance(func, ast.Attribute) and func.attr in _DIRECTORY_ATTRS:
        return _producer(scope, node) is None
    return False


def _order_insensitive_body(body) -> bool:
    """Loop body provably indifferent to visit order: only set
    accumulation, numeric accumulation, membership checks, control flow."""
    for stmt in body:
        if isinstance(stmt, (ast.Pass, ast.Continue, ast.Break)):
            continue
        if isinstance(stmt, ast.AugAssign):
            continue
        if isinstance(stmt, ast.If):
            if _order_insensitive_body(stmt.body) and \
                    _order_insensitive_body(stmt.orelse):
                continue
            return False
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            func = stmt.value.func
            if isinstance(func, ast.Attribute) and func.attr in (
                    "add", "discard", "update", "difference_update",
                    "intersection_update"):
                continue
            return False
        if isinstance(stmt, ast.Assert):
            continue
        return False
    return True


def _collect_bindings(scope, root):
    # Parameters: annotated Path is proven; any parameter shadows imports.
    if isinstance(root, (ast.FunctionDef, ast.AsyncFunctionDef)):
        args = root.args
        params = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
        if args.vararg:
            params.append(args.vararg)
        if args.kwarg:
            params.append(args.kwarg)
        for param in params:
            scope.shadowed.add(param.arg)
            ann = param.annotation
            names = set()
            if ann is not None:
                for child in ast.walk(ann):
                    if isinstance(child, ast.Name):
                        names.add(child.id)
                    elif isinstance(child, ast.Attribute):
                        names.add(child.attr)
            if "Path" in names:
                scope.bindings[param.arg] = ("path",)
    # Assignments (iterate: aliases of producers/paths resolve too).
    assigns = sorted(
        (n for n in _own_nodes(root)
         if isinstance(n, (ast.Assign, ast.AnnAssign))),
        key=lambda n: (n.lineno, n.col_offset))
    applied = {}
    for _ in range(4):
        changed = False
        for index, node in enumerate(assigns):
            value = node.value
            if value is None:
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            info = None
            producer = _producer(scope, value)
            if producer:
                info = ("producer", producer[0], producer[1])
            elif _is_path_expr(scope, value):
                info = ("path",)
            elif isinstance(value, ast.Name) and value.id in scope.bindings:
                info = scope.bindings[value.id]
            else:
                info = ("other",)
            for target in targets:
                if isinstance(target, ast.Name):
                    if applied.get(target.id, -1) > index:
                        continue  # a later assignment already won
                    applied[target.id] = index
                    if scope.bindings.get(target.id) != info:
                        scope.bindings[target.id] = info
                        changed = True
        if not changed:
            break
    for node in _own_nodes(root):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "sort" \
                and isinstance(node.func.value, ast.Name):
            scope.sort_lines.setdefault(node.func.value.id, []).append(
                node.lineno)


def _sorted_before(scope, name, node) -> bool:
    return any(line < getattr(node, "lineno", 0)
               for line in scope.sort_lines.get(name, []))


def _classify(scope, node, label, source, parents, name=None):
    """Fate of one root producer expression / bound-name use."""
    scan = scope.scan
    parent = parents.get(id(node))
    detail_tail = ("directory order is filesystem-dependent"
                   if source == "directory"
                   else "set iteration order is hash-dependent")

    def flag(kind, what):
        scan.flag(kind, scope.qualname, name or label, node,
                  f"{what}: {detail_tail}; wrap in sorted() or sort "
                  f"before the order is observed")

    if parent is None:
        scan.unknown += 1
        return
    # Iteration.
    if isinstance(parent, (ast.For, ast.AsyncFor)) and parent.iter is node:
        if _order_insensitive_body(parent.body):
            scan.safe += 1
        else:
            flag("unsorted_iteration", f"iterating {label} unsorted")
        return
    if isinstance(parent, ast.comprehension) and parent.iter is node:
        grand = parents.get(id(parent))
        if isinstance(grand, ast.SetComp):
            scan.safe += 1
        elif isinstance(grand, (ast.ListComp, ast.DictComp)):
            flag("unsorted_materialised",
                 f"comprehension over {label} materialises its order")
        else:
            scan.unknown += 1  # generator: fate is the consumer's
        return
    # Return / yield (possibly nested in a container literal).
    if isinstance(parent, (ast.Return, ast.Yield, ast.YieldFrom)):
        if source == "set":
            scan.safe += 1  # a set's type signals unordered to the caller
        else:
            flag("unsorted_returned", f"returning {label} unsorted")
        return
    # Assignment: bound name defers to its uses; anything else is stored
    # somewhere this scan cannot follow.
    if isinstance(parent, (ast.Assign, ast.AnnAssign)) and parent.value is node:
        targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
        if name is None and all(isinstance(t, ast.Name) for t in targets):
            return  # deferred: uses of the name are classified instead
        scan.unknown += 1
        return
    if isinstance(parent, ast.AugAssign) and parent.value is node:
        scan.unknown += 1
        return
    # Pick-first / slicing.
    if isinstance(parent, ast.Subscript) and parent.value is node:
        flag("unsorted_pick_first", f"indexing {label} picks an arbitrary item")
        return
    # Membership / truthiness / comparison: order-insensitive.
    if isinstance(parent, ast.Compare):
        scan.safe += 1
        return
    if isinstance(parent, (ast.If, ast.While, ast.IfExp, ast.BoolOp, ast.UnaryOp)):
        scan.safe += 1
        return
    # Starred into a container display.
    if isinstance(parent, ast.Starred):
        grand = parents.get(id(parent))
        if isinstance(grand, ast.Set):
            scan.safe += 1
        elif isinstance(grand, (ast.List, ast.Tuple)):
            flag("unsorted_materialised", f"starring {label} into a sequence")
        else:
            scan.unknown += 1
        return
    # Container element: follow one level to a return, else unknown.
    if isinstance(parent, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
        if isinstance(parent, ast.Set):
            scan.safe += 1
            return
        grand = parents.get(id(parent))
        if isinstance(grand, (ast.Return, ast.Yield, ast.YieldFrom)):
            if source == "set":
                scan.safe += 1
            else:
                flag("unsorted_returned",
                     f"returning {label} inside a container")
        else:
            scan.unknown += 1
        return
    # Call argument / receiver.
    if isinstance(parent, ast.Call):
        func = parent.func
        if isinstance(func, ast.Attribute) and func.value is node:
            if func.attr == "sort":
                scan.safe += 1
            else:
                scan.unknown += 1
            return
        if isinstance(func, ast.Attribute) and func.attr == "join":
            flag("unsorted_joined", f"joining {label} unsorted")
            return
        callee = _call_name(parent)
        if isinstance(func, ast.Name) and callee not in scope.shadowed \
                and callee not in scan.imports:
            if callee == "sorted":
                scan.safe += 1
                return
            if callee in _SAFE_CONSUMERS or callee in ("set", "frozenset"):
                scan.safe += 1
                return
            if callee in ("list", "tuple"):
                # Materialisation root: classify the wrapper instead.
                _classify(scope, parent, f"{callee}({label})", source,
                          parents, name=name)
                return
            if callee == "iter":
                grand = parents.get(id(parent))
                if isinstance(grand, ast.Call) and _call_name(grand) == "next":
                    flag("unsorted_pick_first",
                         f"next(iter({label})) picks an arbitrary item")
                else:
                    scan.unknown += 1
                return
            if callee == "next":
                flag("unsorted_pick_first",
                     f"next({label}) picks an arbitrary item")
                return
            if callee == "print":
                flag("unsorted_materialised", f"printing {label} unsorted")
                return
        scan.unknown += 1  # unknown callable may or may not sort
        return
    if isinstance(parent, ast.keyword):
        scan.unknown += 1
        return
    if isinstance(parent, ast.Expr):
        scan.unknown += 1  # discarded: no order observed, not proven safe
        return
    scan.unknown += 1


def _scan_scope(scan, root, qualname, shadowed):
    scope = _Scope(scan, qualname, shadowed)
    _collect_bindings(scope, root)
    nodes = list(_own_nodes(root))
    parents = {}
    for node in [root] + nodes:
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    # Comprehension nodes are children of comp exprs; ensure their parents.
    for node in nodes:
        for child in ast.iter_child_nodes(node):
            parents.setdefault(id(child), node)

    handled = set()
    for node in nodes:
        # Unknown directory-shaped receivers / shadowed names.
        if isinstance(node, ast.Call) and _unknown_receiver(scope, node):
            # sorted(producer) with shadowed sorted: the producer inside
            # is classified unknown via this count, not safe.
            scan.unknown += 1
            handled.add(id(node))
            continue
        producer = _producer(scope, node)
        if producer is None:
            continue
        parent = parents.get(id(node))
        # Wrapper materialisations are classified as the root, once.
        if isinstance(parent, ast.Call) and _call_name(parent) in (
                "list", "tuple", "set", "frozenset", "sorted",
                "enumerate", "reversed", "iter") \
                and isinstance(parent.func, ast.Name):
            if parent.func.id not in scope.shadowed \
                    and _call_name(parent) == "sorted":
                scan.safe += 1
            continue
        if isinstance(node, ast.Call) and _call_name(node) in ("list", "tuple") \
                and node.args and isinstance(node.args[0], ast.Name) \
                and scope.bindings.get(node.args[0].id, (None,))[0] == "producer":
            handled.add(id(node.args[0]))  # name use inside wrapper
        _classify(scope, node, producer[0], producer[1], parents)
        handled.add(id(node))

    # Uses of bound producer names.
    for node in nodes:
        if not isinstance(node, ast.Name) or not isinstance(node.ctx, ast.Load):
            continue
        if id(node) in handled:
            continue
        binding = scope.bindings.get(node.id)
        if not binding or binding[0] != "producer":
            continue
        parent = parents.get(id(node))
        # Alias assignment / wrapper handled at the wrapper root.
        if isinstance(parent, (ast.Assign, ast.AnnAssign)) and parent.value is node:
            continue
        if isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name) \
                and _call_name(parent) in ("list", "tuple", "set", "frozenset",
                                           "sorted"):
            if parent.func.id not in scope.shadowed \
                    and _call_name(parent) == "sorted":
                scan.safe += 1
            continue  # wrapper root classified above / safe consumer
        if _sorted_before(scope, node.id, node):
            # Only iteration/return/materialise fates are cured by .sort();
            # classify normally would double-count, so count safe here
            # unless the use is a store/unknown hand-off.
            if isinstance(parent, (ast.For, ast.AsyncFor, ast.comprehension,
                                   ast.Return, ast.Yield, ast.Subscript)):
                scan.safe += 1
                continue
        _classify(scope, node, binding[1], binding[2], parents, name=node.id)

    used_names = {n.id for n in nodes
                  if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    for bound_name, binding in scope.bindings.items():
        if binding[0] == "producer" and bound_name not in used_names:
            scan.unknown += 1  # stored, fate beyond this scope

    # Lambda captures: producer roots inside a lambda are unknown.
    stack = list(getattr(root, "body", []))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Lambda):
            if any(_producer(scope, c) is not None for c in ast.walk(node)):
                scan.unknown += 1
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            continue
        stack.extend(ast.iter_child_nodes(node))

    # Nested scopes.
    for stmt in getattr(root, "body", []):
        _scan_nested(scan, stmt, qualname, scope.shadowed)


def _scan_nested(scan, node, qualname, shadowed):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        child_q = f"{qualname}.{node.name}" if qualname else node.name
        _scan_scope(scan, node, child_q, shadowed)
    elif isinstance(node, ast.ClassDef):
        child_q = f"{qualname}.{node.name}" if qualname else node.name
        _scan_scope(scan, node, child_q, shadowed)
    else:
        for child in ast.iter_child_nodes(node):
            _scan_nested(scan, child, qualname, shadowed)


def scan_sources(sources, *, include_tests=False, exclusions=()):
    """Scan ``{path: text}`` and return a verdict dict (see module docstring)."""
    if not isinstance(sources, dict):
        return {"status": "bad_input", "field": "sources",
                "detail": "sources must be a dict of path -> text"}
    for path, text in sources.items():
        if not isinstance(path, str) or not path:
            return {"status": "bad_input", "field": "sources",
                    "detail": f"path must be a non-empty string, got {path!r}"}
        if not isinstance(text, str):
            return {"status": "bad_input", "field": path,
                    "detail": "source text must be a string"}
    if isinstance(exclusions, str) or not hasattr(exclusions, "__iter__"):
        return {"status": "bad_input", "field": "exclusions",
                "detail": "exclusions must be an iterable of identity strings"}
    exclusion_set = set()
    for item in exclusions:
        if not isinstance(item, str):
            return {"status": "bad_input", "field": "exclusions",
                    "detail": f"exclusion must be a string, got {item!r}"}
        exclusion_set.add(item)
    if not sources:
        return {"status": "no_sources", "findings": [], "counts": {},
                "denominator": {}, "unused_exclusions": sorted(exclusion_set)}

    findings, parse_errors = [], []
    safe = unknown = exempt = excluded = 0
    used_exclusions = set()
    scanned_files = 0
    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            exempt += 1
            continue
        try:
            tree = ast.parse(sources[path], filename=path)
        except (SyntaxError, ValueError) as exc:
            parse_errors.append({"path": path, "error": str(exc)})
            continue
        scanned_files += 1
        scan = _FileScan(path, tree)
        _scan_scope(scan, tree, "", set())
        safe += scan.safe
        unknown += scan.unknown
        for finding in scan.findings:
            if finding["identity"] in exclusion_set:
                excluded += 1
                used_exclusions.add(finding["identity"])
            else:
                findings.append(finding)

    denominator = {
        "files_scanned": scanned_files,
        "files_exempt": exempt,
        "sites_flagged": len(findings),
        "safe_counted": safe,
        "unknown_counted": unknown,
        "excluded_counted": excluded,
    }
    result = {
        "findings": findings,
        "counts": dict(Counter(f["kind"] for f in findings)),
        "denominator": denominator,
        "unused_exclusions": sorted(exclusion_set - used_exclusions),
        "parse_errors": parse_errors,
    }
    if parse_errors:
        result["status"] = "unknown"
    elif scanned_files == 0:
        result["status"] = "unknown"  # everything exempt: nothing proven
    elif not findings and safe == 0 and unknown == 0 and excluded == 0:
        result["status"] = "no_order_sites"  # never "clean"
    else:
        result["status"] = "ok"
    return result


def _baseline_sites(baseline):
    """(sites set, error dict or None)."""
    if isinstance(baseline, dict):
        version = baseline.get("version", _BASELINE_VERSION)
        if not isinstance(version, int) or isinstance(version, bool):
            return None, {"status": "bad_input", "field": "baseline.version"}
        if version > _BASELINE_VERSION:
            return None, {"status": "future_baseline", "version": version,
                          "detail": "baseline was written by a newer organ"}
        sites = baseline.get("sites")
    else:
        sites = baseline
    if isinstance(sites, str) or not hasattr(sites, "__iter__"):
        return None, {"status": "bad_input", "field": "baseline.sites"}
    out = set()
    for item in sites:
        if not isinstance(item, str):
            return None, {"status": "bad_input", "field": "baseline.sites",
                          "detail": f"site must be a string, got {item!r}"}
        out.add(item)
    return out, None


def check_ratchet(scan, baseline):
    """Tighten-only ratchet: any finding outside the baseline regresses,
    even when the total falls.  An unknown scan cannot pass."""
    if not isinstance(scan, dict) or "status" not in scan:
        return {"status": "bad_input", "field": "scan"}
    sites, error = _baseline_sites(baseline)
    if error:
        return error
    if scan["status"] in ("unknown", "bad_input"):
        return {"status": "unknown", "detail": "unknown scan cannot pass",
                "scan_status": scan["status"]}
    current = {f["identity"] for f in scan.get("findings", [])}
    new_sites = sorted(current - sites)
    stale = sorted(sites - current)
    if new_sites:
        return {"status": "regressed", "new_sites": new_sites,
                "stale_baseline": stale,
                "detail": "new unsorted-order site(s) outside the baseline; "
                          "a falling total does not excuse a new site"}
    return {"status": "ok", "new_sites": [], "stale_baseline": stale,
            "detail": "no new sites; stale baseline entries named for "
                      "tightening" if stale else "no new sites"}


def validate_baseline_transition(old, new):
    """Baselines only tighten: the new site set must be a subset of the old."""
    old_sites, error = _baseline_sites(old)
    if error:
        return error
    new_sites, error = _baseline_sites(new)
    if error:
        return error
    widened = sorted(new_sites - old_sites)
    if widened:
        return {"status": "widening_refused", "widened": widened,
                "detail": "baseline transition adds sites; ratchets only "
                          "tighten"}
    return {"status": "ok", "removed": sorted(old_sites - new_sites)}
