"""Dataclass-contract ratchet (Workshop 86, pure slice).

Statically judges the ``@dataclass`` contract in a class body, in
definition order: a non-default init field after a default field is a
class-creation ``TypeError`` (keyword-only and ``init=False`` fields
are exempt); ``field(default=..., default_factory=...)`` is a
``ValueError``; ``field()`` without an annotation is a ``TypeError``;
unknown ``dataclass()``/``field()`` arguments and positional
``field(...)`` are ``TypeError``\\ s; ``order=True`` with ``eq=False``
is a ``ValueError``; a literal non-callable ``default_factory`` fails
at instantiation; a duplicate field silently discards the earlier
definition; a method/plain assignment reusing a field name (or a
field reusing a method name) silently overwrites one of them; and
``__post_init__`` arity that cannot accept ``self`` plus one argument
per ``InitVar`` raises ``TypeError``, while an ``async``
``__post_init__`` hands back a coroutine nobody awaits.  Ordinary
fields, ``ClassVar`` (including ``field()`` defaults, which CPython
resolves), ``InitVar`` with a matching ``__post_init__``, keyword-only
ordering and ``init=False`` fields are counted safe beside findings.
Mutable shared defaults are aliasing (W44), not rebuilt here.

Pure stdlib over a path -> text mapping, parse only, never executes
the scanned source.  Only direct class-body statements of a provable
``@dataclass`` class are judged; shadowed ``dataclass``/``field``
names, dynamic ``init``/``kw_only``/``order``/``eq`` values,
conditional definitions and inherited-field ordering are ``unknown``,
never guessed.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan_sources", "check_ratchet", "KINDS"]

KINDS = ("field_ordering", "default_and_factory",
         "field_without_annotation", "invalid_dataclass_argument",
         "invalid_field_argument", "order_without_eq",
         "factory_not_callable", "duplicate_field",
         "field_name_collision", "post_init_arity", "async_post_init")

_DATACLASS_KW = {"init", "repr", "eq", "order", "unsafe_hash", "frozen",
                 "match_args", "kw_only", "slots", "weakref_slot"}
_FIELD_KW = {"default", "default_factory", "init", "repr", "hash",
             "compare", "metadata", "kw_only"}


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


def _module_shadowed(tree):
    shadowed = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            if node.name in ("dataclass", "field"):
                shadowed.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name) and sub.id in (
                            "dataclass", "field"):
                        shadowed.add(sub.id)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                name = alias.asname or alias.name
                if name in ("dataclass", "field") and \
                        node.module != "dataclasses":
                    shadowed.add(name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname in ("dataclass", "field"):
                    shadowed.add(alias.asname)
    return shadowed


def _is_name(node, name):
    return (isinstance(node, ast.Name) and node.id == name) or \
        (isinstance(node, ast.Attribute) and node.attr == name)


def _literal_bool(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, bool):
        return node.value
    return None


def _annotation_kind(ann):
    """'classvar', 'initvar', 'field' or 'unknown' for an annotation."""
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        try:
            ann = ast.parse(ann.value, mode="eval").body
        except (SyntaxError, ValueError):
            return "unknown" if ("ClassVar" in ann.value or
                                 "InitVar" in ann.value) else "field"
    node = ann
    if isinstance(node, ast.Subscript):
        node = node.value
    if _is_name(node, "ClassVar"):
        return "classvar"
    if _is_name(node, "InitVar"):
        return "initvar"
    return "field"


def _is_missing(node):
    return _is_name(node, "MISSING")


def _provably_non_callable(node):
    return isinstance(node, (ast.Constant, ast.List, ast.Tuple,
                             ast.Dict, ast.Set))


def _collect_classes(tree):
    out = []

    def visit(node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                q = qual + "." + child.name if qual else child.name
                out.append((q, child))
                visit(child, q)
            elif isinstance(child, (ast.FunctionDef,
                                    ast.AsyncFunctionDef)):
                visit(child, qual + "." + child.name if qual
                      else child.name)
            else:
                visit(child, qual)

    visit(tree, "")
    out.sort(key=lambda s: (s[1].lineno, s[1].col_offset))
    return out


class _Judge:
    def __init__(self, emit, unknown, counts, shadowed):
        self.emit, self.unknown, self.counts = emit, unknown, counts
        self.shadowed = shadowed

    def dataclass_decorator(self, node):
        """(state, kwargs): state 'dataclass'/'plain'/'unknown'."""
        found = None
        for dec in node.decorator_list:
            call = dec if isinstance(dec, ast.Call) else None
            func = call.func if call else dec
            if _is_name(func, "dataclass"):
                if found is not None:
                    return "unknown", "stacked_dataclass"
                found = (call, func)
            elif isinstance(func, ast.Name) and "dataclass" in func.id:
                return "unknown", "dataclass_like_decorator"
        if found is None:
            return "plain", None
        if "dataclass" in self.shadowed:
            return "unknown", "shadowed_dataclass"
        call, _func = found
        if call is None:
            return "dataclass", {}
        if call.args or any(k.arg is None for k in call.keywords):
            return "unknown", "dataclass_call_shape"
        return "dataclass", {k.arg: k.value for k in call.keywords}

    def judge(self, node, qual):
        state, info = self.dataclass_decorator(node)
        if state == "plain":
            return
        self.counts["sites"] += 1
        if state == "unknown":
            self.unknown(info)
            self.counts["dynamic_skipped"] += 1
            return
        kwargs = info
        findings, unknowns = [], []
        for key in sorted(kwargs):
            if key not in _DATACLASS_KW:
                findings.append(("invalid_dataclass_argument",
                                 "argument=%s" % key))
        order = _literal_bool(kwargs["order"]) if "order" in kwargs \
            else False
        eq = _literal_bool(kwargs["eq"]) if "eq" in kwargs else True
        if order is True and eq is False:
            findings.append(("order_without_eq", "order=True eq=False"))
        elif ("order" in kwargs and order is None) or \
                (order is True and "eq" in kwargs and eq is None):
            unknowns.append("dynamic_order_eq")
        class_kw_only = _literal_bool(kwargs["kw_only"]) \
            if "kw_only" in kwargs else False
        if "kw_only" in kwargs and class_kw_only is None:
            unknowns.append("dynamic_kw_only")
        inherited = bool(node.bases) and not (
            len(node.bases) == 1 and _is_name(node.bases[0], "object"))
        if inherited:
            unknowns.append("inherited_field_ordering")

        fields, methods, initvars = {}, set(), 0
        seen_default = False
        post_init = None
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if stmt.name == "__post_init__":
                    post_init = stmt
                elif stmt.name in fields:
                    findings.append(("field_name_collision",
                                     "field=%s by=function" % stmt.name))
                methods.add(stmt.name)
            elif isinstance(stmt, ast.ClassDef):
                if stmt.name in fields:
                    findings.append(("field_name_collision",
                                     "field=%s by=class" % stmt.name))
                methods.add(stmt.name)
            elif isinstance(stmt, ast.AnnAssign) and \
                    isinstance(stmt.target, ast.Name):
                name = stmt.target.id
                kind = _annotation_kind(stmt.annotation)
                if kind == "unknown":
                    unknowns.append("annotation_shape")
                    continue
                if kind == "classvar":
                    self.counts["classvars"] += 1
                    continue
                if kind == "initvar":
                    initvars += 1
                if name in fields:
                    findings.append(("duplicate_field", "field=%s" % name))
                if name in methods:
                    findings.append(("field_name_collision",
                                     "field=%s prior=function" % name))
                has_default, init, kw_only = self._field_value(
                    stmt, name, findings, unknowns)
                fields[name] = True
                self.counts["fields"] += 1
                if init is False:
                    self.counts["init_false"] += 1
                    continue
                if init is None or kw_only is None or \
                        class_kw_only is None:
                    continue  # unknown already recorded
                if kw_only or class_kw_only:
                    self.counts["kw_only"] += 1
                    continue
                if has_default:
                    seen_default = True
                elif seen_default and not inherited:
                    findings.append(("field_ordering", "field=%s" % name))
            elif isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    if not isinstance(target, ast.Name):
                        continue
                    if isinstance(stmt.value, ast.Call) and \
                            _is_name(stmt.value.func, "field"):
                        if "field" in self.shadowed:
                            unknowns.append("shadowed_field")
                        else:
                            findings.append(
                                ("field_without_annotation",
                                 "field=%s" % target.id))
                    elif target.id in fields:
                        findings.append(("field_name_collision",
                                         "field=%s by=assignment"
                                         % target.id))
                    methods.add(target.id)
            elif isinstance(stmt, (ast.If, ast.Try, ast.For, ast.While,
                                   ast.With)):
                if any(_is_name(n, "field") or _is_name(n, "dataclass")
                       for n in ast.walk(stmt)
                       if isinstance(n, (ast.Name, ast.Attribute))):
                    unknowns.append("conditional_definition")

        if post_init is not None:
            self._post_init(post_init, initvars, findings)
        for kind, detail in findings:
            self.emit(qual, kind, detail)
        for reason in sorted(set(unknowns)):
            self.unknown(reason)
        if unknowns:
            self.counts["dynamic_skipped"] += 1
        else:
            self.counts["judged"] += 1
            if not findings:
                self.counts["safe"] += 1

    def _field_value(self, stmt, name, findings, unknowns):
        """(has_default, init, kw_only); None = dynamic/unknown."""
        value = stmt.value
        if value is None:
            return False, True, False
        if not (isinstance(value, ast.Call) and
                _is_name(value.func, "field")):
            return True, True, False
        if "field" in self.shadowed:
            unknowns.append("shadowed_field")
            return True, None, None
        if value.args:
            findings.append(("invalid_field_argument",
                             "field=%s positional=%d"
                             % (name, len(value.args))))
        if any(k.arg is None for k in value.keywords):
            unknowns.append("field_call_splat")
            return True, None, None
        kw = {k.arg: k.value for k in value.keywords}
        for key in sorted(kw):
            if key not in _FIELD_KW:
                findings.append(("invalid_field_argument",
                                 "field=%s argument=%s" % (name, key)))
        has_default = ("default" in kw and not _is_missing(kw["default"])) \
            or "default_factory" in kw
        if "default" in kw and "default_factory" in kw and \
                not _is_missing(kw["default"]):
            findings.append(("default_and_factory", "field=%s" % name))
        if "default_factory" in kw and \
                _provably_non_callable(kw["default_factory"]):
            findings.append(("factory_not_callable", "field=%s" % name))
        init = _literal_bool(kw["init"]) if "init" in kw else True
        kw_only = _literal_bool(kw["kw_only"]) if "kw_only" in kw \
            else False
        if init is None or kw_only is None:
            unknowns.append("dynamic_field_flag")
        return has_default, init, kw_only

    def _post_init(self, node, initvars, findings):
        if isinstance(node, ast.AsyncFunctionDef):
            findings.append(("async_post_init", "initvars=%d" % initvars))
        args = node.args
        positional = list(args.posonlyargs) + list(args.args)
        required = len(positional) - len(args.defaults)
        capacity = float("inf") if args.vararg else len(positional)
        want = 1 + initvars
        if required > want or want > capacity or \
                any(d is None for d in args.kw_defaults):
            findings.append(("post_init_arity",
                             "want=%d required=%d" % (want, required)))


def scan_sources(sources, *, exempt_tests=False, exclusions=()):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "detail": "sources must be path->text"}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": [],
                "counts": {}, "denominator": 0}
    exclusions = tuple(exclusions or ())
    findings, unknown = [], []
    counts = {"sites": 0, "judged": 0, "safe": 0, "fields": 0,
              "classvars": 0, "kw_only": 0, "init_false": 0,
              "dynamic_skipped": 0, "test_exempt": 0, "excluded": 0}
    used = set()
    for path in sorted(sources):
        if path in exclusions:
            counts["excluded"] += 1
            used.add(path)
            continue
        if exempt_tests and _is_test_path(path):
            counts["test_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            unknown.append({"path": path, "qualname": None,
                            "reason": "parse_error"})
            continue
        shadowed = _module_shadowed(tree)
        seen = {}

        def emit(qual, kind, detail, path=path, seen=seen):
            occ = seen.get((qual, kind, detail), 0)
            seen[(qual, kind, detail)] = occ + 1
            identity = hashlib.sha256(
                f"{path}|{qual}|{kind}|{detail}|{occ}".encode()
            ).hexdigest()[:16]
            findings.append({"kind": kind, "path": path, "qualname": qual,
                             "detail": detail, "identity": identity})

        for qual, class_node in _collect_classes(tree):
            def mark(reason, qual=qual, path=path):
                unknown.append({"path": path, "qualname": qual,
                                "reason": reason})
            _Judge(emit, mark, counts, shadowed).judge(class_node, qual)
    unused = [e for e in exclusions if e not in used]
    if unknown:
        verdict = "unknown"
    elif findings:
        verdict = "findings"
    elif counts["sites"] == 0:
        verdict = "no_sites"
    elif counts["judged"] == 0:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings, "unknown": unknown,
            "counts": counts, "denominator": counts["judged"],
            "unused_exclusions": unused}


def check_ratchet(scan, baseline_identities):
    """Tighten-only: any identity outside the baseline is a regression,
    even when the total falls.  An unknown scan can never pass."""
    if not isinstance(scan, dict) or "findings" not in scan or \
            not isinstance(baseline_identities,
                           (list, tuple, set, frozenset)):
        return {"verdict": "bad_input"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources",
                               "no_sites"):
        return {"verdict": "unknown", "detail": scan.get("verdict")}
    baseline = set(baseline_identities)
    current = {f["identity"] for f in scan["findings"]}
    new = sorted(current - baseline)
    if new:
        return {"verdict": "regression", "new_identities": new,
                "current": len(current), "baseline": len(baseline)}
    return {"verdict": "ok", "current": len(current),
            "baseline": len(baseline),
            "removed": len(baseline - current)}
