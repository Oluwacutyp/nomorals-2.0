"""Overload contract ratchet (Workshop 101).

Pure stdlib, parse-only judge over path->text sources.  Finds
``typing.overload`` / ``typing_extensions.overload`` uses that break
the overload contract in ways CPython rejects at call time or that
silently discard the registered variants:

- an overload group with no implementation following it in the same
  suite (module, class or function body): calling it raises
  ``NotImplementedError`` ("You should not call an overloaded
  function").  In a ``.pyi`` stub the same shape is correct and is
  counted safe; an implementation in a stub is the finding there.
  A group also dies unimplemented when the name is rebound by an
  assignment, class or import before any implementation;
- an overload declared after an implementation of the same name:
  the implementation is discarded and the name again points at an
  uncallable overload stub until a further implementation;
- duplicate overload signatures in one group (same parameter kinds
  and annotations; return annotation does not distinguish them),
  so one variant can never be selected distinctly;
- an overload body that is not ``...`` / ``pass`` (after an optional
  docstring): the body is dead code that never runs;
- the call form ``@overload()``: ``TypeError`` at definition time;
- ``@overload`` on a class;
- async mismatch: overload variants and the implementation must
  agree on ``async`` -- a sync implementation behind async variants
  (or the reverse) breaks every caller's await / non-await;
- descriptor mismatch: variants declared ``@staticmethod`` /
  ``@classmethod`` with a plain implementation (or the reverse)
  shift the receiver argument at call time;
- an implementation that cannot accept a call an overload variant
  promises: it requires more positional arguments than the variant
  guarantees, accepts fewer positional arguments than the variant
  allows (including a variant ``*args`` the implementation lacks),
  requires a keyword-only argument the variant does not guarantee,
  cannot accept a keyword-only argument the variant requires, or
  renamed a parameter the variant lets callers pass by keyword
  (with no ``**kwargs`` to absorb it);
- ``get_overloads`` / ``clear_overloads`` call shape: exactly one
  positional argument and no keywords for the former, no arguments
  at all for the latter.

Safe counterparts are counted beside findings: a complete group
(variants plus a compatible implementation) counts its variants and
implementation safe, stub variants count safe in ``.pyi`` sources,
and well-shaped registry calls count safe.  Anything that makes a
site unjudgeable -- a shadowed or unimported ``overload`` name, an
unrecognised decorator stacked on a variant, a conditional
(``if`` / ``try``) overload definition, a manual ``overload(f)``
registration call, parse errors -- is counted unknown and blocks a
clean verdict, never guessed.  A foreign ``overload`` imported from
another module is outside the denominator, never counted safe;
cross-module re-exports, overlapping-but-not-identical variant
signatures, decorator order among recognised descriptors, and
deliberate-marker residuals are named, not judged.
"""
from __future__ import annotations

import ast
import hashlib

TEST_MARKERS = ("test_", "_test.py", "/tests/", "tests/")
MARKERS = {"overload", "get_overloads", "clear_overloads"}
MODULES = {"typing", "typing_extensions"}
DESCRIPTORS = {"staticmethod", "classmethod"}


def _is_test_path(path):
    return any(m in path for m in TEST_MARKERS)


def _identity(path, qualname, kind, detail, occurrence):
    raw = f"{path}\0{qualname}\0{kind}\0{detail}\0{occurrence}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _dump(node):
    if node is None:
        return None
    return ast.dump(node)


def _signature_key(node):
    """Normalised variant signature; return annotation excluded."""
    args = node.args
    parts = []
    for kind, group in (("posonly", args.posonlyargs),
                        ("arg", args.args)):
        for a in group:
            parts.append((kind, _dump(a.annotation)))
    if args.vararg is not None:
        parts.append(("vararg", _dump(args.vararg.annotation)))
    for a in args.kwonlyargs:
        parts.append(("kwonly", a.arg, _dump(a.annotation)))
    if args.kwarg is not None:
        parts.append(("kwarg", _dump(args.kwarg.annotation)))
    if all(p[-1] is None for p in parts):
        # Unannotated variants are distinguished by parameter names.
        names = [a.arg for a in args.posonlyargs + args.args]
        names += ["*" + args.vararg.arg] if args.vararg else []
        names += [a.arg for a in args.kwonlyargs]
        names += ["**" + args.kwarg.arg] if args.kwarg else []
        return ("names", tuple(names))
    return ("annotated", tuple(parts))


def _shape(node, in_class, descriptor):
    """Call-shape facts for one definition."""
    args = node.args
    pos = args.posonlyargs + args.args
    pos_names = [a.arg for a in pos]
    kw_names = [a.arg for a in pos[len(args.posonlyargs):]]
    receiver = None
    if in_class and descriptor != "staticmethod" and pos_names:
        receiver = pos_names[0]
        if receiver in kw_names:
            kw_names.remove(receiver)
    defaults = len(args.defaults)
    kwonly_required = {a.arg for a, d in zip(args.kwonlyargs,
                                             args.kw_defaults)
                       if d is None}
    return {
        "pos_names": pos_names,
        "kw_names": kw_names,
        "receiver": receiver,
        "required_pos": len(pos) - defaults,
        "max_pos": None if args.vararg is not None else len(pos),
        "vararg": args.vararg is not None,
        "kwonly_required": kwonly_required,
        "kwonly_all": {a.arg for a in args.kwonlyargs},
        "kwarg": args.kwarg is not None,
        "async": isinstance(node, ast.AsyncFunctionDef),
    }


def scan(sources, *, include_tests=False, exclusions=()):
    """Judge overload contracts in ``sources`` (path -> text).

    Denominator is judged overload variant definitions, the
    implementation closing each group, overload-decorated classes,
    and ``get_overloads`` / ``clear_overloads`` calls on recognised
    markers.  Returns a dict with verdict/findings/unknown/
    dynamic_skipped/sites/safe/exempted and exclusion accounting.
    Garbage input is ``bad_input``; an empty mapping is
    ``no_sources``; zero judged sites is ``no_sites``, never clean.
    """
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "findings": [], "unknown": 0,
                "dynamic_skipped": 0, "sites": 0, "safe": {},
                "exempted": 0, "exclusions_used": [],
                "exclusions_unused": []}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": 0,
                "dynamic_skipped": 0, "sites": 0, "safe": {},
                "exempted": 0, "exclusions_used": [],
                "exclusions_unused": list(exclusions or ())}
    exclusions = tuple(exclusions or ())
    findings = []
    unknown = 0
    sites = 0
    exempted = 0
    safe = {"overload": 0, "implementation": 0, "stub_overload": 0,
            "get_overloads": 0, "clear_overloads": 0,
            "abstract_overload": 0, "protocol_overload": 0}
    excluded_hits = set()
    seen = {}

    def add(path, qualname, kind, detail):
        key = (path, qualname, kind, detail)
        occurrence = seen.get(key, 0)
        seen[key] = occurrence + 1
        fid = _identity(path, qualname, kind, detail, occurrence)
        if fid in exclusions:
            excluded_hits.add(fid)
            return True
        findings.append({"id": fid, "path": path, "qualname": qualname,
                         "kind": kind, "detail": detail})
        return False

    for path in sorted(sources):
        if _is_test_path(path) and not include_tests:
            exempted += 1
            continue
        stub = path.endswith(".pyi")
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError, MemoryError, RecursionError):
            unknown += 1
            continue

        markers = {}        # local name -> canonical marker
        module_alias = set()  # local names for typing modules
        foreign = set()     # overload imported from elsewhere
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom) and stmt.module in MODULES:
                for alias in stmt.names:
                    if alias.name in MARKERS:
                        markers[alias.asname or alias.name] = alias.name
            elif isinstance(stmt, ast.ImportFrom):
                for alias in stmt.names:
                    if alias.name in MARKERS:
                        foreign.add(alias.asname or alias.name)
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.name in MODULES:
                        module_alias.add(alias.asname or alias.name)

        # A marker name rebound anywhere in the file is shadowed:
        # its decorator uses cannot be proven to be typing's.
        shadowed = set()
        for node in ast.walk(tree):
            bound = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                bound = [node.name]
            elif isinstance(node, ast.Name) and isinstance(
                    node.ctx, ast.Store):
                bound = [node.id]
            elif isinstance(node, ast.arg):
                bound = [node.arg]
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                bound = [(a.asname or a.name).split(".")[0]
                         for a in node.names
                         if not (isinstance(node, ast.ImportFrom)
                                 and node.module in MODULES
                                 and a.name in MARKERS)
                         and not (isinstance(node, ast.Import)
                                  and a.name in MODULES)]
            for name in bound:
                if name in markers or name in module_alias:
                    shadowed.add(name)
                if name in DESCRIPTORS:
                    shadowed.add(name)

        def marker_of(node):
            """Canonical marker for a decorator/call func, or None.

            Returns "unknown" for a shadowed or unimported overload
            name, "foreign" for an overload imported from another
            module (outside the denominator)."""
            if isinstance(node, ast.Name):
                if node.id in markers:
                    return "unknown" if node.id in shadowed \
                        else markers[node.id]
                if node.id in foreign:
                    return "foreign"
                if node.id in MARKERS:
                    return "unknown"
                return None
            if isinstance(node, ast.Attribute) \
                    and isinstance(node.value, ast.Name) \
                    and node.value.id in module_alias \
                    and node.attr in MARKERS:
                return "unknown" if node.value.id in shadowed \
                    else node.attr
            if isinstance(node, ast.Attribute) \
                    and isinstance(node.value, ast.Name) \
                    and node.value.id in MODULES \
                    and node.attr in MARKERS:
                return "unknown"
            return None

        def classify(node):
            """(is_overload, call_form, descriptor, unknown_decorator)"""
            is_overload = False
            call_form = False
            descriptor = "plain"
            unknown_dec = False
            foreign_dec = False
            abstract = False
            for dec in node.decorator_list:
                target = dec.func if isinstance(dec, ast.Call) else dec
                marker = marker_of(target)
                if marker == "overload":
                    if isinstance(dec, ast.Call):
                        call_form = True
                    is_overload = True
                elif marker == "unknown":
                    unknown_dec = True
                elif marker == "foreign":
                    foreign_dec = True
                elif isinstance(dec, ast.Name) \
                        and dec.id in DESCRIPTORS \
                        and dec.id not in shadowed:
                    descriptor = dec.id
                elif isinstance(dec, ast.Name) \
                        and dec.id == "abstractmethod" \
                        and dec.id not in shadowed:
                    abstract = True
                elif isinstance(dec, ast.Attribute) \
                        and dec.attr == "abstractmethod":
                    abstract = True
                else:
                    unknown_dec = True
            return is_overload, call_form, descriptor, unknown_dec, \
                foreign_dec, abstract

        def body_is_ellipsis(node):
            body = list(node.body)
            if body and isinstance(body[0], ast.Expr) \
                    and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                body = body[1:]
            if len(body) != 1:
                return False
            stmt = body[0]
            if isinstance(stmt, ast.Pass):
                return True
            return isinstance(stmt, ast.Expr) \
                and isinstance(stmt.value, ast.Constant) \
                and stmt.value.value is Ellipsis

        def close_group(qualname, group, rebound=False):
            """Suite ended / name rebound with variants unimplemented."""
            nonlocal sites
            if not group["overloads"] or group["impl"] is not None:
                return
            if stub or group.get("no_impl_ok"):
                if not group["dirty"]:
                    key = "stub_overload" if stub else "protocol_overload"
                    safe[key] += len(group["overloads"])
                return
            if group["overloads"] and all(
                    v.get("abstract") for v in group["overloads"]):
                if not group["dirty"]:
                    safe["abstract_overload"] += len(group["overloads"])
                return
            detail = "rebound" if rebound else "suite_end"
            if not add(path, qualname,
                       "overload_without_implementation", detail):
                pass
            group["dirty"] = True

        def judge_implementation(qualname, group, node, descriptor,
                                 in_class):
            """Judge a plain def closing an overload group."""
            impl = _shape(node, in_class, descriptor)
            dirty = group["dirty"]
            if stub:
                add(path, qualname, "implementation_in_stub", node.name)
                dirty = True
            asyncs = {v["shape"]["async"] for v in group["overloads"]}
            if len(asyncs) > 1 or asyncs != {impl["async"]}:
                add(path, qualname, "async_mismatch", node.name)
                dirty = True
            descriptors = {v["descriptor"] for v in group["overloads"]}
            if descriptors != {descriptor}:
                add(path, qualname, "descriptor_mismatch",
                    ",".join(sorted(descriptors)) + "->" + descriptor)
                dirty = True
            for variant in group["overloads"]:
                var = variant["shape"]
                problems = []
                if impl["required_pos"] > var["required_pos"]:
                    problems.append("required_positional")
                if var["max_pos"] is None and not impl["vararg"]:
                    problems.append("vararg_not_accepted")
                elif var["max_pos"] is not None \
                        and impl["max_pos"] is not None \
                        and impl["max_pos"] < var["max_pos"]:
                    problems.append("max_positional")
                if not impl["kwonly_required"] <= var["kwonly_required"]:
                    problems.append("kwonly_required_not_guaranteed")
                accepted_kw = set(impl["pos_names"]) | impl["kwonly_all"]
                if not impl["kwarg"] and not (
                        var["kwonly_required"] <= accepted_kw):
                    problems.append("kwonly_not_accepted")
                if not impl["kwarg"]:
                    renamed = [n for n in var["kw_names"]
                               if n not in accepted_kw]
                    if renamed:
                        problems.append("renamed:" + ",".join(renamed))
                if problems:
                    add(path, qualname, "implementation_signature_mismatch",
                        ";".join(problems))
                    dirty = True
            group["dirty"] = dirty
            if not dirty:
                safe["overload"] += len(group["overloads"])
                safe["implementation"] += 1

        def process_suite(stmts, prefix, in_class, no_impl_ok=False):
            nonlocal unknown, sites
            groups = {}  # name -> group dict
            for stmt in stmts:
                if isinstance(stmt, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    qualname = prefix + stmt.name
                    is_ov, call_form, descriptor, unknown_dec, \
                        foreign_dec, abstract = classify(stmt)
                    if foreign_dec and not is_ov:
                        pass  # outside the denominator
                    elif is_ov:
                        sites += 1
                        group = groups.get(stmt.name)
                        if group is not None \
                                and group["impl"] is not None:
                            add(path, qualname,
                                "overload_after_implementation",
                                stmt.name)
                            group = None
                        if group is None:
                            group = {"overloads": [], "impl": None,
                                     "dirty": False, "sigs": {},
                                     "no_impl_ok": no_impl_ok}
                            groups[stmt.name] = group
                        if call_form:
                            add(path, qualname, "overload_call_form",
                                stmt.name)
                            group["dirty"] = True
                        if unknown_dec:
                            unknown += 1
                            group["dirty"] = True
                        if not body_is_ellipsis(stmt):
                            add(path, qualname,
                                "overload_body_not_ellipsis", stmt.name)
                            group["dirty"] = True
                        sig = _signature_key(stmt)
                        if sig in group["sigs"]:
                            add(path, qualname,
                                "duplicate_overload_signature",
                                hashlib.sha256(
                                    repr(sig).encode()
                                ).hexdigest()[:12])
                            group["dirty"] = True
                        else:
                            group["sigs"][sig] = stmt
                        group["overloads"].append({
                            "node": stmt, "descriptor": descriptor,
                            "abstract": abstract,
                            "shape": _shape(stmt, in_class, descriptor)})
                    else:
                        if unknown_dec and any(
                                marker_of(d.func if isinstance(d, ast.Call)
                                          else d) == "unknown"
                                for d in stmt.decorator_list):
                            unknown += 1
                        group = groups.get(stmt.name)
                        if group is not None and group["overloads"] \
                                and group["impl"] is None:
                            sites += 1
                            if unknown_dec:
                                unknown += 1
                                group["dirty"] = True
                            judge_implementation(qualname, group, stmt,
                                                 descriptor, in_class)
                            group["impl"] = stmt
                        else:
                            # Plain definition: a later overload would
                            # discard it.
                            groups[stmt.name] = {
                                "overloads": [], "impl": stmt,
                                "dirty": False, "sigs": {}}
                    process_suite(stmt.body, qualname + ".", False,
                                  no_impl_ok=stub)
                elif isinstance(stmt, ast.ClassDef):
                    qualname = prefix + stmt.name
                    is_ov, call_form, descriptor, unknown_dec, \
                        foreign_dec, abstract = classify(stmt)
                    if is_ov:
                        sites += 1
                        add(path, qualname, "overload_on_class",
                            stmt.name)
                    elif unknown_dec and any(
                            marker_of(d.func if isinstance(d, ast.Call)
                                      else d) == "unknown"
                            for d in stmt.decorator_list):
                        unknown += 1
                    group = groups.pop(stmt.name, None)
                    if group is not None:
                        close_group(prefix + stmt.name, group,
                                    rebound=True)
                    protocol = any(
                        (isinstance(b, ast.Name) and b.id == "Protocol")
                        or (isinstance(b, ast.Attribute)
                            and b.attr == "Protocol")
                        or (isinstance(b, ast.Subscript)
                            and isinstance(b.value, ast.Name)
                            and b.value.id == "Protocol")
                        for b in stmt.bases)
                    process_suite(stmt.body, qualname + ".", True,
                                  no_impl_ok=stub or protocol)
                else:
                    # Name rebound by assignment / import / loop etc.
                    bound = set()
                    for node in ast.walk(stmt):
                        if isinstance(node, ast.Name) and isinstance(
                                node.ctx, ast.Store):
                            bound.add(node.id)
                        elif isinstance(node, (ast.Import,
                                               ast.ImportFrom)):
                            for a in node.names:
                                bound.add((a.asname or a.name)
                                          .split(".")[0])
                    for name in sorted(bound):
                        group = groups.pop(name, None)
                        if group is not None and group["overloads"] \
                                and group["impl"] is None:
                            close_group(prefix + name, group,
                                        rebound=True)
                    # Conditional / nested suites: overload definitions
                    # there cannot be grouped provably.
                    for node in ast.walk(stmt):
                        if isinstance(node, (ast.FunctionDef,
                                             ast.AsyncFunctionDef,
                                             ast.ClassDef)):
                            is_ov, _, _, unknown_dec, foreign_dec, \
                                _abstract = classify(node)
                            if is_ov or (unknown_dec and any(
                                    marker_of(
                                        d.func if isinstance(d, ast.Call)
                                        else d) == "unknown"
                                    for d in node.decorator_list)):
                                unknown += 1
            for name, group in groups.items():
                close_group(prefix + name, group)

        process_suite(tree.body, "", False, no_impl_ok=stub)

        # Registry calls and manual registration anywhere in the file.
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            marker = marker_of(node.func)
            if marker in ("get_overloads", "clear_overloads"):
                sites += 1
                want = 1 if marker == "get_overloads" else 0
                starred = any(isinstance(a, ast.Starred)
                              for a in node.args) or any(
                                  k.arg is None for k in node.keywords)
                if starred:
                    unknown += 1
                elif len(node.args) != want or node.keywords:
                    add(path, marker, "registry_call_shape",
                        f"{marker}:{len(node.args)}")
                else:
                    safe[marker] += 1
            elif marker == "overload":
                # Manual overload(f) registration outside a decorator:
                # grouping cannot be proven.  Decorator call forms are
                # already judged in their suite; they appear here too,
                # so only count calls that are not decorators.
                unknown += 1
        # Decorator call forms were counted above as manual calls;
        # subtract them back out of unknown.
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                for dec in node.decorator_list:
                    if isinstance(dec, ast.Call) \
                            and marker_of(dec.func) == "overload":
                        unknown -= 1

    unused = [e for e in exclusions if e not in excluded_hits]
    if sites == 0 and not findings:
        verdict = "unknown" if unknown else "no_sites"
    elif findings:
        verdict = "findings"
    elif unknown:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings, "unknown": unknown,
            "dynamic_skipped": 0, "sites": sites, "safe": safe,
            "exempted": exempted,
            "exclusions_used": sorted(excluded_hits),
            "exclusions_unused": unused}


def check_ratchet(baseline_ids, result):
    """Tighten-only: current finding ids must be a subset of baseline."""
    if not isinstance(baseline_ids, (list, tuple, set)) \
            or not isinstance(result, dict):
        return {"verdict": "bad_input"}
    if result.get("verdict") in ("bad_input", "no_sources", "unknown",
                                 "no_sites"):
        return {"verdict": "unknown_scan", "passed": False}
    current = {f["id"] for f in result.get("findings", [])}
    baseline = set(baseline_ids)
    new = sorted(current - baseline)
    return {"verdict": "regression" if new else "ok", "passed": not new,
            "new": new, "fixed": sorted(baseline - current),
            "current_total": len(current),
            "baseline_total": len(baseline)}
