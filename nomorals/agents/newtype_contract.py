"""Static ratchet for the ``typing.NewType`` contract.

Pure stdlib, parse only: the scanner takes a ``path -> text`` mapping and
judges same-source ``NewType`` uses without importing or executing any of
the scanned code.

Judged (denominator = judged constructions + subclass bases +
isinstance/issubclass uses + calls of same-source NewTypes):

- construction shape: exactly a name and a supertype (``name=``/``tp=``
  keywords accepted), no duplicate or unknown arguments;
- a provably non-string or empty name, and a literal name that does not
  match its assignment target;
- a provably non-type supertype (literal, ``None``, collection literal,
  lambda), and a supertype that circularly names the target being
  defined with no prior definition;
- definition outside module level, definition assigned to a
  non-name target or left unassigned, and straight-line module-level
  redefinition of the same name;
- subclassing a same-source NewType, using one in
  ``isinstance``/``issubclass``, and calling one with anything other
  than exactly one positional argument.

Well-shaped constructions (chained NewType supertypes included) and
one-argument calls are counted safe.  Foreign ``NewType`` markers are
outside the denominator and never counted safe.  Shadowed, unimported,
star-imported, conditional, starred and parse-error shapes are
``unknown`` and block a clean verdict; dynamic names/supertypes are
``dynamic_skipped``, never guessed.  ``no_sites`` is never clean,
garbage input is ``bad_input`` and an empty mapping is ``no_sources``.
Identities are line-move stable and carry no raw source.  The ratchet
is tighten-only and an unknown scan cannot pass it.

Residuals (named, not judged): cross-module NewTypes, deliberate
markers, generated code, ``cast`` misuse, and annotation-position
misuse of a NewType name.
"""

from __future__ import annotations

import ast
from collections import Counter

__all__ = ["scan_sources", "check_ratchet", "identities", "KINDS"]

KINDS = (
    "construction_shape",
    "name_not_str",
    "name_mismatch",
    "supertype_not_type",
    "circular_supertype",
    "definition_position",
    "definition_target",
    "newtype_redefinition",
    "newtype_subclassed",
    "newtype_isinstance",
    "call_shape",
)

_TYPING_MODULES = {"typing", "typing_extensions"}


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (
        "tests" in parts[:-1]
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


class _FileScan:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self.unknown = []
        self.dynamic_skipped = 0
        self.denominator = 0
        self.safe = 0
        self.markers = set()          # bare names bound to NewType
        self.module_aliases = set()   # names bound to typing module
        self.star_import = False
        self.shadowed_markers = set()
        self.local_defs = set()       # class/function names defined here
        self.registry = {}            # module NewType name -> count
        self.ambiguous = set()        # conditionally defined NewType names
        self._collect_imports()
        self._collect_module_defs()

    # -- collection -------------------------------------------------
    def _collect_imports(self):
        for node in self.tree.body:
            if isinstance(node, ast.ImportFrom) and node.module in _TYPING_MODULES:
                for alias in node.names:
                    if alias.name == "NewType":
                        self.markers.add(alias.asname or alias.name)
                    elif alias.name == "*":
                        self.star_import = True
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in _TYPING_MODULES:
                        self.module_aliases.add(alias.asname or alias.name)
        # Module-level rebinding of a marker name shadows it everywhere.
        for node in self.tree.body:
            bound = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bound = [node.name]
                self.local_defs.add(node.name)
            elif isinstance(node, ast.Assign):
                bound = [t.id for t in node.targets if isinstance(t, ast.Name)]
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                bound = [node.target.id]
            for name in bound:
                if name in self.markers or name in self.module_aliases:
                    self.shadowed_markers.add(name)

    def _is_marker_call(self, node):
        """Return True/False/'unknown' for a Call node."""
        if not isinstance(node, ast.Call):
            return False
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in self.markers:
                return "unknown" if func.id in self.shadowed_markers else True
            if func.id == "NewType" and func.id not in self.local_defs:
                return "unknown"  # unimported or star-imported
            return False
        if isinstance(func, ast.Attribute) and func.attr == "NewType":
            if isinstance(func.value, ast.Name) and func.value.id in self.module_aliases:
                if func.value.id in self.shadowed_markers:
                    return "unknown"
                return True
            return False  # foreign attribute marker
        return False

    def _collect_module_defs(self):
        for node in self.tree.body:
            target, value = self._assign_parts(node)
            if target and self._is_marker_call(value) is True:
                self.registry[target] = self.registry.get(target, 0) + 1
        # Conditional module-level definitions make the name ambiguous.
        for node in self.tree.body:
            if isinstance(node, (ast.If, ast.Try, ast.For, ast.While, ast.With)):
                for sub in ast.walk(node):
                    target, value = self._assign_parts(sub)
                    if target and self._is_marker_call(value) is True:
                        self.ambiguous.add(target)
                        self.registry.pop(target, None)

    @staticmethod
    def _assign_parts(node):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            return node.targets[0].id, node.value
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and node.value is not None:
            return node.target.id, node.value
        return None, None

    # -- recording --------------------------------------------------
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

    # -- construction judging ---------------------------------------
    def _judge_construction(self, node, target, module_level, conditional, seen):
        """seen: dict of straight-line module definitions before this one."""
        subject = target or "<unassigned>"
        if conditional:
            self._unknown(subject, "conditional_definition")
            return
        self.denominator += 1
        before = len(self.findings)
        dynamic = False

        if any(isinstance(a, ast.Starred) for a in node.args) or \
                any(k.arg is None for k in node.keywords):
            self.denominator -= 1
            self._unknown(subject, "starred_arguments")
            return

        positional = list(node.args)
        keywords = {k.arg: k.value for k in node.keywords}
        shape_bad = False
        if len(positional) > 2:
            shape_bad = True
        if set(keywords) - {"name", "tp"}:
            shape_bad = True
        name_node = positional[0] if len(positional) >= 1 else keywords.get("name")
        tp_node = positional[1] if len(positional) >= 2 else keywords.get("tp")
        if len(positional) >= 1 and "name" in keywords:
            shape_bad = True
        if len(positional) >= 2 and "tp" in keywords:
            shape_bad = True
        if name_node is None or tp_node is None:
            shape_bad = True
        if shape_bad:
            self._finding("construction_shape", subject,
                          "NewType takes exactly a name and a supertype")

        literal_name = None
        if name_node is not None:
            if isinstance(name_node, ast.Constant):
                if isinstance(name_node.value, str) and name_node.value:
                    literal_name = name_node.value
                else:
                    self._finding("name_not_str", subject,
                                  "NewType name is not a non-empty string")
            elif isinstance(name_node, (ast.List, ast.Dict, ast.Set, ast.Tuple,
                                        ast.Lambda)):
                self._finding("name_not_str", subject,
                              "NewType name is provably not a string")
            else:
                dynamic = True
        if literal_name is not None and target is not None and literal_name != target:
            self._finding("name_mismatch", subject,
                          "NewType literal name does not match its target")

        if tp_node is not None:
            if isinstance(tp_node, (ast.Constant, ast.List, ast.Dict, ast.Set,
                                    ast.Tuple, ast.Lambda, ast.JoinedStr)):
                self._finding("supertype_not_type", subject,
                              "NewType supertype is provably not a type")
            elif isinstance(tp_node, ast.Call):
                dynamic = True
            elif isinstance(tp_node, ast.Name) and target is not None \
                    and tp_node.id == target and seen.get(target, 0) == 0:
                self._finding("circular_supertype", subject,
                              "NewType supertype circularly names its target")

        if not module_level:
            self._finding("definition_position", subject,
                          "NewType defined outside module level")
        if target is None:
            self._finding("definition_target", subject,
                          "NewType result is not assigned to a plain name")
        if module_level and target is not None and seen.get(target, 0) >= 1:
            self._finding("newtype_redefinition", subject,
                          "NewType name redefined at module level")

        if dynamic:
            self.dynamic_skipped += 1
        elif len(self.findings) == before:
            self.safe += 1

    # -- walk --------------------------------------------------------
    def run(self):
        seen = {}
        self._walk_body(self.tree.body, module_level=True, conditional=False,
                        seen=seen, shadowed=frozenset())
        return self

    def _walk_body(self, body, module_level, conditional, seen, shadowed):
        for node in body:
            self._walk(node, module_level, conditional, seen, shadowed)

    def _walk(self, node, module_level, conditional, seen, shadowed):
        # Assignments whose value is a marker call are constructions.
        target, value = self._assign_parts(node)
        if value is not None and isinstance(value, ast.Call):
            marker = self._is_marker_call(value)
            if marker is True and not (shadowed & self._marker_names(value)):
                self._judge_construction(value, target, module_level,
                                         conditional, seen)
                if module_level and not conditional and target:
                    seen[target] = seen.get(target, 0) + 1
                return
            if marker == "unknown":
                self._unknown(target or "<unassigned>", "shadowed_or_unimported_marker")
                return
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            marker = self._is_marker_call(node.value)
            if marker is True:
                # Tuple/attribute/subscript/multiple targets.
                self._judge_construction(node.value, None, module_level,
                                         conditional, seen)
                return
            if marker == "unknown":
                self._unknown("<unassigned>", "shadowed_or_unimported_marker")
                return

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            params = {a.arg for a in
                      list(node.args.posonlyargs) + list(node.args.args)
                      + list(node.args.kwonlyargs)}
            if node.args.vararg:
                params.add(node.args.vararg.arg)
            if node.args.kwarg:
                params.add(node.args.kwarg.arg)
            inner_shadow = shadowed | (params & (self.markers | self.module_aliases
                                                 | set(self.registry)))
            for dec in node.decorator_list:
                self._walk(dec, False, conditional, seen, shadowed)
            self._walk_body(node.body, False, conditional, {}, inner_shadow)
            return
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                self._judge_base(node, base, shadowed)
            for dec in node.decorator_list:
                self._walk(dec, module_level, conditional, seen, shadowed)
            self._walk_body(node.body, False, conditional, {}, shadowed)
            return
        if isinstance(node, (ast.If, ast.Try, ast.For, ast.AsyncFor,
                             ast.While, ast.With, ast.AsyncWith)):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.expr):
                    self._walk(child, module_level, conditional, seen, shadowed)
                elif isinstance(child, ast.stmt):
                    self._walk(child, module_level, True, seen, shadowed)
                else:
                    for sub in ast.iter_child_nodes(child):
                        if isinstance(sub, ast.stmt):
                            self._walk(sub, module_level, True, seen, shadowed)
                        elif isinstance(sub, ast.expr):
                            self._walk(sub, module_level, conditional, seen, shadowed)
            return
        if isinstance(node, ast.Call):
            if self._judge_call(node, shadowed, module_level, conditional):
                for arg in list(node.args) + [k.value for k in node.keywords]:
                    if not (isinstance(arg, ast.Call)
                            and self._is_marker_call(arg) is True):
                        self._walk(arg, module_level, conditional, seen, shadowed)
                return
        for child in ast.iter_child_nodes(node):
            self._walk(child, module_level, conditional, seen, shadowed)

    def _marker_names(self, call):
        func = call.func
        if isinstance(func, ast.Name):
            return {func.id}
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            return {func.value.id}
        return set()

    def _judge_base(self, class_node, base, shadowed):
        name = None
        if isinstance(base, ast.Name):
            name = base.id
        elif isinstance(base, ast.Subscript) and isinstance(base.value, ast.Name):
            name = base.value.id
        if name is None:
            return
        if name in self.ambiguous:
            self._unknown(name, "ambiguous_newtype_name")
        elif name in self.registry and name not in shadowed:
            self.denominator += 1
            self._finding("newtype_subclassed", name,
                          "class subclasses a same-source NewType")

    def _judge_call(self, node, shadowed, module_level=True, conditional=False):
        """Judge isinstance/issubclass/NewType-call sites. True if handled."""
        func = node.func
        marker = self._is_marker_call(node)
        if marker is True and not (shadowed & self._marker_names(node)):
            # Bare/unassigned construction expression.
            self._judge_construction(node, None, module_level, conditional, {})
            return True
        if marker == "unknown":
            self._unknown("<unassigned>", "shadowed_or_unimported_marker")
            return True
        if isinstance(func, ast.Name) and func.id in ("isinstance", "issubclass") \
                and func.id not in shadowed and func.id not in self.local_defs:
            if len(node.args) >= 2:
                names = self._type_arg_names(node.args[1])
                hit = [n for n in names if n in self.registry and n not in shadowed]
                amb = [n for n in names if n in self.ambiguous]
                if amb:
                    self._unknown(amb[0], "ambiguous_newtype_name")
                    return True
                if hit:
                    self.denominator += 1
                    self._finding("newtype_isinstance", hit[0],
                                  f"{func.id} against a same-source NewType")
                    return True
            return False
        if isinstance(func, ast.Name) and func.id in self.ambiguous:
            self._unknown(func.id, "ambiguous_newtype_name")
            return True
        if isinstance(func, ast.Name) and func.id in self.registry \
                and func.id not in shadowed:
            if any(isinstance(a, ast.Starred) for a in node.args) or \
                    any(k.arg is None for k in node.keywords):
                self._unknown(func.id, "starred_arguments")
                return True
            self.denominator += 1
            if len(node.args) != 1 or node.keywords:
                self._finding("call_shape", func.id,
                              "NewType call takes exactly one positional argument")
            else:
                self.safe += 1
            return True
        return False

    @staticmethod
    def _type_arg_names(node):
        if isinstance(node, ast.Name):
            return [node.id]
        if isinstance(node, ast.Tuple):
            names = []
            for elt in node.elts:
                names.extend(_FileScan._type_arg_names(elt))
            return names
        if isinstance(node, ast.BinOp):  # X | Y union
            return (_FileScan._type_arg_names(node.left)
                    + _FileScan._type_arg_names(node.right))
        return []


def scan_sources(sources, *, include_tests=False, exclusions=()):
    """Scan a ``path -> text`` mapping for NewType contract violations."""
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

    # Disambiguate duplicate identities deterministically (line-move stable).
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
