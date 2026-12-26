"""Static ratchet for the ``functools.total_ordering`` contract.

Pure stdlib, parse only: the scanner takes a ``path -> text`` mapping and
judges same-source ``total_ordering`` uses without importing or executing
any of the scanned code.

Judged (denominator = judged decorated classes + decorated functions +
manual ``total_ordering(...)`` calls):

- a decorated class with provably no ordering root (``__lt__``/``__le__``/
  ``__gt__``/``__ge__``) in its own body or a same-source base -- the
  decorator raises ``ValueError`` at class creation (an ``__eq__`` alone
  is not a root);
- an effective root (own definition wins, else same-source bases in
  order) that cannot serve as one: assigned a provably non-callable
  literal (``__lt__ = None`` still counts as a root for the decorator,
  then the generated operations fail), ``async def`` (generated
  operations treat the coroutine as truthy), a ``property``/
  ``classmethod`` descriptor (type lookup does not call it as
  ``(self, other)``; ``staticmethod`` is safe), or a plain function that
  cannot accept exactly ``(self, other)``;
- an ``__eq__`` in the decorated class that generated operations would
  misuse the same way (non-callable literal, async, descriptor, arity),
  since ``__le__``/``__ge__`` are derived through ``__eq__``;
- ``@total_ordering()`` / ``@total_ordering(x)`` call form, and
  ``@total_ordering`` on a function (silently fills attributes on the
  function instead of ordering a class);
- manual ``total_ordering(...)`` with other than exactly one positional
  argument, a provably non-class literal argument, or a same-source
  class argument judged by the same root rules.

Decorated classes with a well-shaped root (own or inherited from a
same-source base, ``staticmethod`` roots included) are counted safe.
Foreign ``total_ordering`` markers are outside the denominator and never
counted safe.  Shadowed, unimported, star-imported, conditional,
unknown-base and parse-error shapes are ``unknown`` and block a clean
verdict; dynamically assigned roots and unknown manual arguments are
``dynamic_skipped``, never guessed.  ``no_sites`` is never clean,
garbage input is ``bad_input`` and an empty mapping is ``no_sources``.
Identities are line-move stable and carry no raw source.  The ratchet
is tighten-only and an unknown scan cannot pass it.

Residuals (named, not judged): cross-module bases/classes, deliberate
markers, generated code, root return-type/``NotImplemented`` handling,
missing ``__eq__`` beside a root, and ordering consistency.
"""

from __future__ import annotations

import ast
from collections import Counter

__all__ = ["scan_sources", "check_ratchet", "identities", "KINDS"]

KINDS = (
    "no_ordering_root",
    "root_not_callable",
    "root_async",
    "root_descriptor",
    "root_arity",
    "eq_shape",
    "decorator_call_form",
    "decorator_on_function",
    "manual_call_shape",
    "manual_non_class",
)

_ROOTS = ("__lt__", "__le__", "__gt__", "__ge__")
# Builtin bases that provably supply (or provably lack) ordering roots.
_BUILTIN_WITH_ROOT = {
    "int", "float", "complex", "str", "bytes", "bytearray", "tuple",
    "list", "set", "frozenset", "bool",
}
_BUILTIN_NO_ROOT = {"object", "dict"}


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        "tests" in parts[:-1]
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _arity_ok(fn):
    """True if plain function fn can be called as fn(self, other)."""
    args = fn.args
    positional = list(args.posonlyargs) + list(args.args)
    required = len(positional) - len(args.defaults)
    if args.vararg is not None:
        return required <= 2
    return required <= 2 <= len(positional)


def _descriptor_kind(fn):
    for dec in fn.decorator_list:
        if isinstance(dec, ast.Name) and dec.id in (
                "property", "classmethod", "staticmethod"):
            return dec.id
        if isinstance(dec, ast.Attribute) and dec.attr in (
                "property", "classmethod", "staticmethod"):
            return dec.attr
    return None


class _FileScan:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self.unknown = []
        self.dynamic_skipped = 0
        self.denominator = 0
        self.safe = 0
        self.markers = set()          # bare names bound to total_ordering
        self.module_aliases = set()   # names bound to functools
        self.star_import = False
        self.shadowed_markers = set()
        self.local_defs = set()
        self.classes = {}             # module-level class name -> ClassDef
        self.ambiguous_classes = set()
        self._collect_imports()
        self._collect_classes()

    # -- collection -------------------------------------------------
    def _collect_imports(self):
        for node in self.tree.body:
            if isinstance(node, ast.ImportFrom) and node.module == "functools":
                for alias in node.names:
                    if alias.name == "total_ordering":
                        self.markers.add(alias.asname or alias.name)
                    elif alias.name == "*":
                        self.star_import = True
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "functools":
                        self.module_aliases.add(alias.asname or alias.name)
        for node in self.tree.body:
            bound = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                bound = [node.name]
                self.local_defs.add(node.name)
            elif isinstance(node, ast.Assign):
                bound = [t.id for t in node.targets if isinstance(t, ast.Name)]
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                bound = [node.target.id]
            for name in bound:
                if name in self.markers or name in self.module_aliases:
                    self.shadowed_markers.add(name)

    def _collect_classes(self):
        for node in self.tree.body:
            if isinstance(node, ast.ClassDef):
                if node.name in self.classes:
                    self.ambiguous_classes.add(node.name)
                self.classes[node.name] = node
        for node in self.tree.body:
            if isinstance(node, (ast.If, ast.Try, ast.For, ast.While, ast.With)):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.ClassDef):
                        self.ambiguous_classes.add(sub.name)
                        self.classes.pop(sub.name, None)

    # -- marker recognition ------------------------------------------
    def _marker_state(self, node):
        """'marker' / 'unknown' / None for a decorator or call func expr."""
        if isinstance(node, ast.Name):
            if node.id in self.markers:
                return "unknown" if node.id in self.shadowed_markers else "marker"
            if node.id == "total_ordering" and node.id not in self.local_defs:
                return "unknown"
            return None
        if isinstance(node, ast.Attribute) and node.attr == "total_ordering":
            if isinstance(node.value, ast.Name) and \
                    node.value.id in self.module_aliases:
                if node.value.id in self.shadowed_markers:
                    return "unknown"
                return "marker"
            return None
        return None

    def _decorator_state(self, dec):
        """(state, call_form) for one decorator expression."""
        if isinstance(dec, ast.Call):
            state = self._marker_state(dec.func)
            return (state, True) if state else (None, False)
        return self._marker_state(dec), False

    # -- recording ----------------------------------------------------
    def _finding(self, kind, subject, detail):
        self.findings.append({
            "kind": kind,
            "path": self.path,
            "identity": f"{kind}:{self.path}:{subject}",
            "detail": detail,
        })

    def _unknown(self, subject, reason):
        self.unknown.append({
            "path": self.path,
            "identity": f"unknown:{self.path}:{subject}",
            "reason": reason,
        })

    # -- root resolution ----------------------------------------------
    @staticmethod
    def _own_members(class_node):
        """name -> last defining node in the class body (straight-line)."""
        members = {}
        conditional = set()
        for node in class_node.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                members[node.name] = node
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        members[target.id] = node.value
            elif isinstance(node, ast.AnnAssign) and \
                    isinstance(node.target, ast.Name) and node.value is not None:
                members[node.target.id] = node.value
            elif isinstance(node, (ast.If, ast.Try, ast.For, ast.While, ast.With)):
                for sub in ast.walk(node):
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        conditional.add(sub.name)
                    elif isinstance(sub, ast.Assign):
                        for target in sub.targets:
                            if isinstance(target, ast.Name):
                                conditional.add(target.id)
        return members, conditional

    def _effective_member(self, class_node, name, seen=None):
        """(node|None, state) state in found/absent/unknown/dynamic-base.

        node is the defining FunctionDef/value expr for `name`.
        """
        seen = seen or set()
        if id(class_node) in seen:
            return None, "unknown"
        seen = seen | {id(class_node)}
        members, conditional = self._own_members(class_node)
        if name in members:
            return members[name], "found"
        if name in conditional:
            return None, "unknown"
        unknown_base = False
        for base in class_node.bases:
            base_name = base.id if isinstance(base, ast.Name) else None
            if base_name is None:
                unknown_base = True
                continue
            if base_name in self.ambiguous_classes:
                unknown_base = True
                continue
            if base_name in self.classes:
                node, state = self._effective_member(
                    self.classes[base_name], name, seen)
                if state == "found":
                    return node, "found"
                if state == "unknown":
                    unknown_base = True
                continue
            if name in _ROOTS and base_name in _BUILTIN_WITH_ROOT:
                return None, "builtin"
            if base_name in _BUILTIN_NO_ROOT or base_name in _BUILTIN_WITH_ROOT:
                continue
            unknown_base = True
        return None, "unknown" if unknown_base else "absent"

    def _judge_member_shape(self, subject, name, node, is_eq=False):
        """Return 'ok'/'bad'/'dynamic' for one root/eq definition node."""
        prefix = "eq" if is_eq else "root"
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            descriptor = _descriptor_kind(node)
            if descriptor in ("property", "classmethod"):
                self._finding("eq_shape" if is_eq else "root_descriptor",
                              subject,
                              f"{name} is a {descriptor}, not a plain "
                              f"(self, other) callable")
                return "bad"
            if isinstance(node, ast.AsyncFunctionDef):
                self._finding("eq_shape" if is_eq else "root_async",
                              subject,
                              f"{name} is async; generated operations "
                              f"misuse the coroutine")
                return "bad"
            if descriptor == "staticmethod":
                # Called as type(self).__lt__(self, other): plain function.
                if not _arity_ok(node):
                    self._finding("eq_shape" if is_eq else "root_arity",
                                  subject,
                                  f"{name} cannot accept (self, other)")
                    return "bad"
                return "ok"
            if node.decorator_list:
                return "dynamic"  # unknown wrapper may fix/break shape
            if not _arity_ok(node):
                self._finding("eq_shape" if is_eq else "root_arity",
                              subject,
                              f"{name} cannot accept (self, other)")
                return "bad"
            return "ok"
        if isinstance(node, ast.Lambda):
            if not _arity_ok(node):
                self._finding("eq_shape" if is_eq else "root_arity",
                              subject, f"{name} cannot accept (self, other)")
                return "bad"
            return "ok"
        if isinstance(node, (ast.Constant, ast.List, ast.Dict, ast.Set,
                             ast.Tuple, ast.JoinedStr)):
            self._finding("eq_shape" if is_eq else "root_not_callable",
                          subject,
                          f"{name} is assigned a non-callable literal; it "
                          f"still counts as a root for the decorator")
            return "bad"
        return "dynamic"

    def _judge_class(self, class_node, subject=None):
        subject = subject or class_node.name
        self.denominator += 1
        before = len(self.findings)
        dynamic = False
        roots_found = 0
        root_unknown = False
        for name in _ROOTS:
            node, state = self._effective_member(class_node, name)
            if state == "found":
                roots_found += 1
                shape = self._judge_member_shape(subject, name, node)
                if shape == "dynamic":
                    dynamic = True
            elif state == "builtin":
                roots_found += 1
            elif state == "unknown":
                root_unknown = True
        if roots_found == 0:
            if root_unknown:
                self.denominator -= 1
                self._unknown(subject, "unknown_base_no_own_root")
                return
            self._finding("no_ordering_root", subject,
                          "total_ordering class defines no ordering root; "
                          "the decorator raises ValueError")
        # __eq__ shape: generated __le__/__ge__ derive through it.
        eq_node, eq_state = self._effective_member(class_node, "__eq__")
        if eq_state == "found":
            if self._judge_member_shape(subject, "__eq__", eq_node,
                                        is_eq=True) == "dynamic":
                dynamic = True
        if dynamic:
            self.dynamic_skipped += 1
        elif len(self.findings) == before:
            self.safe += 1

    # -- walk ---------------------------------------------------------
    def run(self):
        self._walk_body(self.tree.body, conditional=False, shadowed=frozenset())
        return self

    def _walk_body(self, body, conditional, shadowed):
        for node in body:
            self._walk(node, conditional, shadowed)

    def _walk(self, node, conditional, shadowed):
        if isinstance(node, ast.ClassDef):
            handled = self._judge_decorators(node, conditional, shadowed,
                                             is_class=True)
            for base in node.bases:
                self._walk(base, conditional, shadowed)
            for dec in node.decorator_list:
                if not handled or self._decorator_state(dec)[0] is None:
                    self._walk(dec, conditional, shadowed)
            self._walk_body(node.body, conditional, shadowed)
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            handled = self._judge_decorators(node, conditional, shadowed,
                                             is_class=False)
            params = {a.arg for a in
                      list(node.args.posonlyargs) + list(node.args.args)
                      + list(node.args.kwonlyargs)}
            if node.args.vararg:
                params.add(node.args.vararg.arg)
            if node.args.kwarg:
                params.add(node.args.kwarg.arg)
            inner = shadowed | (params & (self.markers | self.module_aliases))
            for dec in node.decorator_list:
                if not handled or self._decorator_state(dec)[0] is None:
                    self._walk(dec, conditional, shadowed)
            self._walk_body(node.body, conditional, inner)
            return
        if isinstance(node, (ast.If, ast.Try, ast.For, ast.AsyncFor,
                             ast.While, ast.With, ast.AsyncWith)):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.expr):
                    self._walk(child, conditional, shadowed)
                elif isinstance(child, ast.stmt):
                    self._walk(child, True, shadowed)
                else:
                    for sub in ast.iter_child_nodes(child):
                        if isinstance(sub, ast.stmt):
                            self._walk(sub, True, shadowed)
                        elif isinstance(sub, ast.expr):
                            self._walk(sub, conditional, shadowed)
            return
        if isinstance(node, ast.Call):
            if self._judge_manual_call(node, conditional, shadowed):
                return
        for child in ast.iter_child_nodes(node):
            self._walk(child, conditional, shadowed)

    def _judge_decorators(self, node, conditional, shadowed, is_class):
        """True if a marker decorator was present (judged or unknown)."""
        found = False
        for dec in node.decorator_list:
            state, call_form = self._decorator_state(dec)
            if state is None:
                continue
            found = True
            marker_names = self.markers | self.module_aliases
            if state == "unknown" or (shadowed & marker_names and
                                      self._dec_marker_name(dec) in shadowed):
                self._unknown(node.name, "shadowed_or_unimported_marker")
                continue
            if conditional:
                self._unknown(node.name, "conditional_definition")
                continue
            if call_form:
                self.denominator += 1
                self._finding("decorator_call_form", node.name,
                              "@total_ordering() call form; the decorator "
                              "takes the class directly")
                continue
            if not is_class:
                self.denominator += 1
                self._finding("decorator_on_function", node.name,
                              "@total_ordering on a function does not "
                              "order a class")
                continue
            self._judge_class(node)
        return found

    @staticmethod
    def _dec_marker_name(dec):
        func = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            return func.value.id
        return None

    def _judge_manual_call(self, node, conditional, shadowed):
        state = self._marker_state(node.func)
        if state is None:
            return False
        if state == "unknown" or self._dec_marker_name(node) in shadowed:
            self._unknown("<manual>", "shadowed_or_unimported_marker")
            return True
        if conditional:
            self._unknown("<manual>", "conditional_definition")
            return True
        if any(isinstance(a, ast.Starred) for a in node.args) or \
                any(k.arg is None for k in node.keywords):
            self._unknown("<manual>", "starred_arguments")
            return True
        if len(node.args) != 1 or node.keywords:
            self.denominator += 1
            self._finding("manual_call_shape", "<manual>",
                          "total_ordering takes exactly one positional "
                          "class argument")
            return True
        arg = node.args[0]
        if isinstance(arg, (ast.Constant, ast.List, ast.Dict, ast.Set,
                            ast.Tuple, ast.Lambda, ast.JoinedStr)):
            self.denominator += 1
            self._finding("manual_non_class", "<manual>",
                          "total_ordering argument is provably not a class")
            return True
        if isinstance(arg, ast.Name) and arg.id in self.classes:
            self._judge_class(self.classes[arg.id], subject=arg.id)
            return True
        if isinstance(arg, ast.Name) and arg.id in self.ambiguous_classes:
            self._unknown(arg.id, "ambiguous_class_name")
            return True
        self.denominator += 1
        self.dynamic_skipped += 1
        return True


def scan_sources(sources, *, include_tests=False, exclusions=()):
    """Scan a ``path -> text`` mapping for total_ordering violations."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "detail": "sources must be a path->text dict",
                "findings": [], "unknown": [], "denominator": 0, "safe": 0,
                "dynamic_skipped": 0, "counts": {}, "excluded": 0,
                "unused_exclusions": [], "exempt_sources": 0, "sources_scanned": 0}
    try:
        exclusion_list = list(exclusions)
    except TypeError:
        exclusion_list = None
    if exclusion_list is None or any(not isinstance(e, str) for e in exclusion_list):
        return {"verdict": "bad_input", "detail": "exclusions must be identity strings",
                "findings": [], "unknown": [], "denominator": 0, "safe": 0,
                "dynamic_skipped": 0, "counts": {}, "excluded": 0,
                "unused_exclusions": [], "exempt_sources": 0, "sources_scanned": 0}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": [],
                "denominator": 0, "safe": 0, "dynamic_skipped": 0, "counts": {},
                "excluded": 0, "unused_exclusions": sorted(exclusion_list),
                "exempt_sources": 0, "sources_scanned": 0}

    findings, unknown = [], []
    denominator = safe = dynamic = exempt = scanned = 0
    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            exempt += 1
            continue
        scanned += 1
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            unknown.append({"path": path, "identity": f"unknown:{path}:<parse>",
                            "reason": "parse_error"})
            continue
        result = _FileScan(path, tree).run()
        findings.extend(result.findings)
        unknown.extend(result.unknown)
        denominator += result.denominator
        safe += result.safe
        dynamic += result.dynamic_skipped

    seen_counts = Counter()
    for finding in findings:
        seen_counts[finding["identity"]] += 1
        if seen_counts[finding["identity"]] > 1:
            finding["identity"] = f"{finding['identity']}#{seen_counts[finding['identity']]}"

    exclusion_set = set(exclusion_list)
    kept = [f for f in findings if f["identity"] not in exclusion_set]
    excluded = len(findings) - len(kept)
    used = {f["identity"] for f in findings} & exclusion_set
    unused = sorted(exclusion_set - used)

    if kept:
        verdict = "findings"
    elif unknown:
        verdict = "unknown"
    elif denominator == 0:
        verdict = "no_sites"
    else:
        verdict = "clean"
    return {
        "verdict": verdict,
        "findings": kept,
        "unknown": unknown,
        "denominator": denominator,
        "safe": safe,
        "dynamic_skipped": dynamic,
        "counts": dict(Counter(f["kind"] for f in kept)),
        "excluded": excluded,
        "unused_exclusions": unused,
        "exempt_sources": exempt,
        "sources_scanned": scanned,
    }


def identities(scan):
    """Sorted finding identities from a scan result."""
    if not isinstance(scan, dict) or not isinstance(scan.get("findings"), list):
        return []
    return sorted(f["identity"] for f in scan["findings"]
                  if isinstance(f, dict) and isinstance(f.get("identity"), str))


def check_ratchet(baseline, scan):
    """Tighten-only ratchet: new identities regress; unknown cannot pass."""
    if not isinstance(baseline, (list, tuple, set)) or any(
            not isinstance(b, str) for b in baseline) \
            or not isinstance(scan, dict) or "verdict" not in scan:
        return {"verdict": "bad_input", "new": [], "resolved": []}
    if scan["verdict"] in ("bad_input", "no_sources", "unknown") or scan.get("unknown"):
        return {"verdict": "unknown", "new": [], "resolved": []}
    current = set(identities(scan))
    base = set(baseline)
    new = sorted(current - base)
    return {
        "verdict": "regression" if new else "ok",
        "new": new,
        "resolved": sorted(base - current),
    }
