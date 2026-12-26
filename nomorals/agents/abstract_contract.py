"""Abstract-contract ratchet (Workshop 88, pure slice).

Statically judges the ``abc`` contract.  ``@abstractmethod`` only
enforces anything when the class is created by ``ABCMeta`` -- through
an ``ABC`` (or ``Protocol``) base, ``metaclass=ABCMeta``, or a
same-source base that is itself enforced.  Without that, the class
instantiates happily and the abstract method is decoration.  The
decorator order matters: ``@abstractmethod`` applied to a
``staticmethod``/``classmethod``/``property`` object (abstractmethod
written above it) raises ``AttributeError`` at class creation, while
the reverse order is the correct spelling.  Calling the decorator
(``@abstractmethod()``) is a ``TypeError`` at decoration time.  An
abstract definition later overwritten by a plain definition or
assignment in the same class body silently drops the abstract name,
so the class becomes instantiable.  ``@abstractmethod`` on a
function that is not a direct class-body member marks a lone
function nobody enforces.  Instantiating, at module level, a
same-source class whose remaining abstract set (own plus inherited,
minus same-source implementations) is provably non-empty and whose
enforcement is provable raises ``TypeError``.  Enforced abstract
classes, correct descriptor order, abstract subclasses that are
never instantiated, and concrete same-source instantiations are
counted safe beside findings.  Semantics verified against CPython.

Pure stdlib over a path -> text mapping, parse only, never executes
the scanned source.  Only provable sites are judged: shadowed or
foreign ``abc`` names, unknown bases or metaclasses that could
supply ``ABCMeta``, conditional abstract definitions or
implementations, unknown decorators over ``@abstractmethod``,
``cached_property`` combinations, dynamic ``__abstractmethods__``
assignment and conditional instantiation are ``unknown``, never
guessed.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan_sources", "check_ratchet", "KINDS"]

KINDS = ("abstract_without_abcmeta", "abstract_decorator_order",
         "invalid_abstract_decorator_call", "abstract_overwritten",
         "abstractmethod_outside_class", "abstract_instantiation")

_CANON = ("abstractmethod", "ABC", "ABCMeta", "Protocol", "Generic",
          "object", "staticmethod", "classmethod", "property",
          "cached_property", "type")
_DESCRIPTORS = ("staticmethod", "classmethod", "property")
_FROM = {"abc": ("abstractmethod", "ABC", "ABCMeta"),
         "typing": ("Protocol", "Generic"),
         "functools": ("cached_property",)}


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


class _Names:
    """Local name -> canonical abc/typing/builtin name, plus shadowed."""

    def __init__(self, tree):
        self.aliases = {}
        self.shadowed = set()
        self.modules = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                for alias in node.names:
                    if alias.name in _CANON:
                        local = alias.asname or alias.name
                        if alias.name in _FROM.get(node.module, ()):
                            self.aliases[local] = alias.name
                        else:
                            self.shadowed.add(local)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in ("abc", "typing", "functools"):
                        self.modules[alias.asname or alias.name] = \
                            alias.name
                    elif alias.asname in _CANON:
                        self.shadowed.add(alias.asname)
        # Module-level rebinding of a canonical or aliased name shadows
        # it: the bare spelling no longer provably means abc's.
        for node in tree.body:
            bound = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                bound = [node.name]
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) \
                    else [node.target]
                for target in targets:
                    bound += [sub.id for sub in ast.walk(target)
                              if isinstance(sub, ast.Name)]
            for name in bound:
                if name in _CANON or name in self.aliases:
                    self.shadowed.add(name)
        for name in _CANON:
            self.aliases.setdefault(name, name)

    def classify(self, node):
        """(canonical, form, shadowed) for an expression.

        form is 'bare', 'call_empty', 'call_args' or None when the
        expression is not a recognised canonical name."""
        target, form = node, "bare"
        if isinstance(node, ast.Call):
            target = node.func
            form = "call_args" if (node.args or node.keywords) \
                else "call_empty"
        if isinstance(target, ast.Name) and target.id in self.aliases:
            return (self.aliases[target.id], form,
                    target.id in self.shadowed)
        if isinstance(target, ast.Attribute) and target.attr in _CANON:
            if isinstance(target.value, ast.Name):
                module = self.modules.get(target.value.id,
                                          target.value.id)
                if target.attr in _FROM.get(module, ()):
                    return target.attr, form, False
            return target.attr, form, True
        return None, None, False


def _collect(tree):
    """(qualname, node, in_class_body) for functions and classes."""
    out = []

    def visit(node, qual, in_class):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                q = qual + "." + child.name if qual else child.name
                out.append((q, child, in_class))
                visit(child, q, isinstance(child, ast.ClassDef))
            else:
                visit(child, qual, False)

    visit(tree, "", False)
    out.sort(key=lambda s: (s[1].lineno, s[1].col_offset))
    return out


class _ClassInfo:
    def __init__(self, qual, node):
        self.qual = qual
        self.node = node
        self.abstract_own = set()       # final-binding abstract names
        self.implemented = set()        # final-binding plain names
        self.has_abstract_decorator = False
        self.conditional = set()        # conditionally bound names
        self.dynamic = False            # __abstractmethods__ assigned
        self.shadowed_abstract = False
        self.enforcement = "unknown"    # enforced|unenforced|unknown
        self.base_names = []            # same-source base class names
        self.unknown_base = False
        self.lineage = False            # abstract lineage provable


class _Judge:
    def __init__(self, emit, unknown, counts, names, module_classes):
        self.emit, self.unknown, self.counts = emit, unknown, counts
        self.names = names
        self.module_classes = module_classes  # name -> _ClassInfo
        self._findings = 0
        self._unknowns = 0
        self._remaining_cache = {}

    def _site(self, findings_before, unknowns_before):
        self.counts["sites"] += 1
        if self._unknowns == unknowns_before:
            self.counts["judged"] += 1
            if self._findings == findings_before:
                self.counts["safe"] += 1
        else:
            self.counts["dynamic_skipped"] += 1

    def _emit(self, qual, kind, detail):
        self._findings += 1
        self.emit(qual, kind, detail)

    def _mark(self, qual, reason):
        self._unknowns += 1
        self.unknown(qual, reason)

    # -- class body parsing -------------------------------------------
    def parse_class(self, qual, node):
        info = _ClassInfo(qual, node)
        final = {}      # name -> 'abstract'|'plain'
        abstract_seen = set()
        order_findings = []
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                status = self._abstract_status(qual, stmt,
                                               order_findings)
                if status == "abstract":
                    info.has_abstract_decorator = True
                    abstract_seen.add(stmt.name)
                    final[stmt.name] = "abstract"
                elif status == "shadowed":
                    info.has_abstract_decorator = True
                    info.shadowed_abstract = True
                    final[stmt.name] = "plain"
                elif status == "call":
                    info.has_abstract_decorator = True
                    final[stmt.name] = "plain"
                else:
                    final[stmt.name] = "plain"
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                if isinstance(stmt, ast.AnnAssign) and \
                        stmt.value is None:
                    continue  # annotation only binds nothing
                targets = stmt.targets if isinstance(stmt, ast.Assign) \
                    else [stmt.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        if target.id == "__abstractmethods__":
                            info.dynamic = True
                        final[target.id] = "plain"
            else:
                for sub in ast.walk(stmt):
                    if isinstance(sub, (ast.FunctionDef,
                                        ast.AsyncFunctionDef)):
                        info.conditional.add(sub.name)
                        if self._has_abstract(sub):
                            info.has_abstract_decorator = True
                            info.conditional.add(
                                "__abstract__:" + sub.name)
                    elif isinstance(sub, ast.Name) and \
                            isinstance(sub.ctx, ast.Store):
                        info.conditional.add(sub.id)
        info.abstract_own = {n for n, s in final.items()
                             if s == "abstract"}
        info.implemented = {n for n, s in final.items()
                            if s == "plain"}
        info.overwritten = sorted(
            n for n in abstract_seen if final.get(n) == "plain")
        info.order_findings = order_findings
        self._classify_bases(info, node)
        return info

    def _has_abstract(self, func):
        return any(self.names.classify(dec)[0] == "abstractmethod"
                   for dec in func.decorator_list)

    def _abstract_status(self, qual, func, order_findings):
        """'abstract'|'call'|'shadowed'|None for a class-body def.

        Records decorator-order findings and unknown marks as side
        effects are deferred: order findings are returned through
        ``order_findings`` as (kind, detail); unknown reasons are
        appended there as (None, reason)."""
        status = None
        decs = [self.names.classify(dec) for dec in func.decorator_list]
        for index, (canon, form, shadowed) in enumerate(decs):
            if canon != "abstractmethod":
                continue
            if shadowed:
                status = "shadowed"
                continue
            if form == "call_empty":
                order_findings.append(
                    ("invalid_abstract_decorator_call",
                     "method=%s" % func.name))
                status = "call"
                continue
            if form == "call_args":
                order_findings.append((None, "decorator_call_form"))
                status = "call"
                continue
            status = "abstract"
            for other_index, (other, other_form, other_shadowed) in \
                    enumerate(decs):
                if other_index == index:
                    continue
                if other in _DESCRIPTORS and not other_shadowed and \
                        other_form == "bare":
                    if index < other_index:
                        order_findings.append(
                            ("abstract_decorator_order",
                             "method=%s descriptor=%s"
                             % (func.name, other)))
                    else:
                        self.counts["descriptor_order_correct"] += 1
                elif other == "cached_property":
                    order_findings.append(
                        (None, "cached_property_abstract"))
                elif other_index < index and other != "abstractmethod":
                    # A decorator above @abstractmethod wraps the
                    # marked function; whether the wrapper preserves
                    # __isabstractmethod__ is not provable here.
                    order_findings.append(
                        (None, "unknown_decorator_over_abstract"))
        return status

    def _classify_bases(self, info, node):
        plain = True
        enforced = False
        unknown = False
        for base in node.bases:
            kind = self._base_kind(base)
            if kind in ("ABC", "Protocol"):
                enforced = True
                plain = False
                info.lineage = True
            elif kind == "plain":
                pass
            elif kind.startswith("same:"):
                plain = False
                info.base_names.append(kind[5:])
            else:
                plain = False
                unknown = True
                info.unknown_base = True
        metaclass = None
        for keyword in node.keywords:
            if keyword.arg == "metaclass":
                canon, form, shadowed = self.names.classify(
                    keyword.value)
                if canon == "ABCMeta" and form == "bare" and \
                        not shadowed:
                    metaclass = "abcmeta"
                elif canon == "type" and form == "bare" and \
                        not shadowed:
                    metaclass = "type"
                else:
                    metaclass = "unknown"
            elif keyword.arg is None:
                unknown = True
        info.metaclass_unknown = metaclass == "unknown"
        if metaclass == "unknown":
            info.enforcement = "unknown"
        elif enforced or metaclass == "abcmeta":
            info.enforcement = "enforced"
            info.lineage = True
        elif info.base_names:
            # Resolved after every module class is parsed.
            info.enforcement = "deferred"
        elif plain and not unknown and metaclass in (None, "type"):
            info.enforcement = "unenforced"
        else:
            info.enforcement = "unknown"

    def _base_kind(self, base):
        if isinstance(base, ast.Subscript):
            canon, form, shadowed = self.names.classify(base.value)
            if canon == "Generic" and not shadowed:
                return "plain"
            if isinstance(base.value, ast.Name) and \
                    base.value.id in self.module_classes:
                return "same:" + base.value.id
            return "unknown"
        if isinstance(base, ast.Name) and \
                base.id in self.module_classes and \
                base.id not in self.names.shadowed:
            return "same:" + base.id
        canon, form, shadowed = self.names.classify(base)
        if canon in ("ABC", "Protocol") and form == "bare" and \
                not shadowed:
            return canon
        if canon in ("object", "Generic") and form == "bare" and \
                not shadowed:
            return "plain"
        return "unknown"

    def resolve_enforcement(self, info, seen=()):
        if info.enforcement != "deferred":
            return info.enforcement
        if info.qual in seen:
            return "unknown"
        results = []
        for name in info.base_names:
            base = self.module_classes.get(name)
            if base is None:
                results.append("unknown")
            else:
                results.append(self.resolve_enforcement(
                    base, seen + (info.qual,)))
                if base.lineage or base.abstract_own:
                    info.lineage = True
        if "enforced" in results:
            info.enforcement = "enforced"
            info.lineage = True
        elif results and all(r == "unenforced" for r in results) and \
                not info.unknown_base:
            info.enforcement = "unenforced"
        else:
            info.enforcement = "unknown"
        return info.enforcement

    def remaining(self, info, seen=()):
        """(remaining abstract names lower bound, unknown flag)."""
        if info.qual in seen:
            return set(), True
        names = set(info.abstract_own)
        unknown = info.unknown_base or info.dynamic or \
            info.shadowed_abstract
        for name in info.base_names:
            base = self.module_classes.get(name)
            if base is None:
                unknown = True
                continue
            inherited, base_unknown = self.remaining(
                base, seen + (info.qual,))
            names |= inherited
            unknown = unknown or base_unknown
        conditional_relevant = {n for n in info.conditional
                                if not n.startswith("__abstract__:")}
        if names & conditional_relevant:
            unknown = True
        if any(n.startswith("__abstract__:")
               for n in info.conditional):
            unknown = True
        names -= info.implemented
        return names, unknown

    # -- judging -------------------------------------------------------
    def judge_class(self, info):
        if not info.has_abstract_decorator and not info.overwritten:
            return
        before_f, before_u = self._findings, self._unknowns
        self.counts["classes"] += 1
        self.counts["abstract_methods"] += len(info.abstract_own)
        for kind, detail in info.order_findings:
            if kind is None:
                self._mark(info.qual, detail)
            else:
                self._emit(info.qual, kind, detail)
        for name in info.overwritten:
            self._emit(info.qual, "abstract_overwritten",
                       "method=%s" % name)
        if info.shadowed_abstract:
            self._mark(info.qual, "shadowed_abstractmethod")
        if any(n.startswith("__abstract__:")
               for n in info.conditional):
            self._mark(info.qual, "conditional_abstract")
        if info.dynamic:
            self._mark(info.qual, "dynamic_abstractmethods")
        if info.abstract_own:
            enforcement = self.resolve_enforcement(info)
            if enforcement == "enforced":
                self.counts["enforced_classes"] += 1
            elif enforcement == "unenforced":
                self._emit(info.qual, "abstract_without_abcmeta",
                           "methods=%s"
                           % ",".join(sorted(info.abstract_own)))
            else:
                self._mark(info.qual, "enforcement_unknown")
        self._site(before_f, before_u)

    def judge_outside_function(self, qual, node):
        decs = [self.names.classify(dec) for dec in node.decorator_list]
        matched = [d for d in decs if d[0] == "abstractmethod"]
        if not matched:
            return
        before_f, before_u = self._findings, self._unknowns
        self.counts["functions"] += 1
        for canon, form, shadowed in matched:
            if shadowed:
                self._mark(qual, "shadowed_abstractmethod")
            elif form == "call_empty":
                self._emit(qual, "invalid_abstract_decorator_call",
                           "method=%s" % node.name)
            elif form == "call_args":
                self._mark(qual, "decorator_call_form")
            else:
                self._emit(qual, "abstractmethod_outside_class",
                           "method=%s" % node.name)
        self._site(before_f, before_u)

    def judge_instantiation(self, qual, name, conditional, rebound):
        info = self.module_classes.get(name)
        if info is None:
            return
        self.resolve_enforcement(info)
        if not (info.lineage or info.abstract_own):
            return
        before_f, before_u = self._findings, self._unknowns
        self.counts["instantiations"] += 1
        if conditional:
            self._mark(qual, "conditional_instantiation")
        elif rebound:
            self._mark(qual, "rebound_class_name")
        else:
            remaining, unknown = self.remaining(info)
            if remaining and info.enforcement == "enforced":
                self._emit(qual, "abstract_instantiation",
                           "class=%s methods=%s"
                           % (name, ",".join(sorted(remaining))))
            elif remaining and info.enforcement == "unenforced":
                self.counts["concrete_instantiations"] += 1
            elif not remaining and not unknown:
                self.counts["concrete_instantiations"] += 1
            else:
                self._mark(qual, "abstract_set_unknown")
        self._site(before_f, before_u)


def _instantiation_sites(tree):
    """(qualname, class name, conditional) module-level call sites."""
    out = []

    def visit(node, conditional):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, ast.Call) and \
                isinstance(node.func, ast.Name):
            out.append((node.func.id, conditional))
        child_conditional = conditional or isinstance(
            node, (ast.If, ast.Try, ast.TryStar, ast.For, ast.AsyncFor,
                   ast.While, ast.IfExp, ast.BoolOp))
        for child in ast.iter_child_nodes(node):
            visit(child, child_conditional)

    for stmt in tree.body:
        visit(stmt, False)
    return out


def scan_sources(sources, *, exempt_tests=False, exclusions=()):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input",
                "detail": "sources must be path->text"}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": [],
                "counts": {}, "denominator": 0}
    exclusions = tuple(exclusions or ())
    findings, unknown = [], []
    counts = {"sites": 0, "judged": 0, "safe": 0, "classes": 0,
              "functions": 0, "abstract_methods": 0,
              "enforced_classes": 0, "descriptor_order_correct": 0,
              "instantiations": 0, "concrete_instantiations": 0,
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
        names = _Names(tree)
        seen = {}

        def emit(qual, kind, detail, path=path, seen=seen):
            occ = seen.get((qual, kind, detail), 0)
            seen[(qual, kind, detail)] = occ + 1
            identity = hashlib.sha256(
                f"{path}|{qual}|{kind}|{detail}|{occ}".encode()
            ).hexdigest()[:16]
            findings.append({"kind": kind, "path": path,
                             "qualname": qual, "detail": detail,
                             "identity": identity})

        def mark(qual, reason, path=path):
            unknown.append({"path": path, "qualname": qual,
                            "reason": reason})

        collected = _collect(tree)
        module_class_nodes = {}
        rebound = set()
        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef):
                if stmt.name in module_class_nodes:
                    rebound.add(stmt.name)
                module_class_nodes[stmt.name] = stmt
            elif isinstance(stmt, (ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                rebound.add(stmt.name)
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) \
                    else [stmt.target]
                for target in targets:
                    rebound.update(sub.id for sub in ast.walk(target)
                                   if isinstance(sub, ast.Name))
        judge = _Judge(emit, mark, counts, names,
                       {name: None for name in module_class_nodes})
        infos = {}
        # Parse module classes first so same-source bases resolve;
        # nested classes are parsed with the module map available.
        for qual, node, in_class in collected:
            if isinstance(node, ast.ClassDef) and "." not in qual:
                infos[qual] = judge.parse_class(qual, node)
                judge.module_classes[node.name] = infos[qual]
        for qual, node, in_class in collected:
            if isinstance(node, ast.ClassDef):
                info = infos.get(qual)
                if info is None:
                    info = judge.parse_class(qual, node)
                    infos[qual] = info
                judge.judge_class(info)
            elif not in_class:
                judge.judge_outside_function(qual, node)
        for name, conditional in _instantiation_sites(tree):
            judge.judge_instantiation(name, name, conditional,
                                      name in rebound)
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
    return {"verdict": verdict, "findings": findings,
            "unknown": unknown, "counts": counts,
            "denominator": counts["judged"],
            "unused_exclusions": unused}


def check_ratchet(scan, baseline_identities):
    """Tighten-only: any identity outside the baseline is a
    regression, even when the total falls.  An unknown scan can
    never pass."""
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
