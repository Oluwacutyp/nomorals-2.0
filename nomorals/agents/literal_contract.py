"""Static ratchet for the ``typing.Literal`` contract.

Pure stdlib, parse only: the scanner takes a ``path -> text`` mapping and
judges same-source ``Literal`` uses without importing or executing any of
the scanned code.

Judged (denominator = judged ``Literal[...]`` subscripts + bare/call
forms + base and isinstance/issubclass uses):

- arguments that are not literal values: arbitrary expressions
  (``Literal[1 + 2]``, calls, collections, f-strings), a same-source
  non-``Final`` variable or class name, -- ``Literal`` parameters must be
  literal expressions, enum members, ``Final`` constants, or nested
  ``Literal`` (flattened);
- unsupported literal types: ``float``/``complex``/``Ellipsis`` values
  (runtime accepts them silently; the typing contract does not);
- duplicate parameters, including across nested ``Literal`` and the
  ``1``/``True`` equivalence (silently deduplicated or redundant);
- an enum member that provably does not exist on a same-source enum
  class (``Literal[Colour.PURPLE]`` raises ``AttributeError``);
- bare ``Literal`` with no parameters in an annotation or alias
  (incomplete type), and the ``Literal(...)`` call form;
- subclassing ``Literal[...]`` and ``isinstance``/``issubclass``
  against it (both raise ``TypeError`` at runtime).

Well-shaped uses are counted safe, including nested ``Literal``
(flattened for duplicate detection), negative ints, ``None``, bytes,
same-source enum members and ``Final`` constants, and string
annotations that parse.  Foreign markers are outside the denominator
and never counted safe.  Shadowed, unimported, star-imported and
parse-error shapes are ``unknown`` and block a clean verdict; imported
or otherwise unprovable names/attributes are ``dynamic_skipped``, never
guessed.  ``no_sites`` is never clean, garbage input is ``bad_input``
and an empty mapping is ``no_sources``.  Identities are line-move
stable and carry no raw source.  The ratchet is tighten-only and an
unknown scan cannot pass it.

Residuals (named, not judged): cross-module enums/Final constants,
deliberate markers, generated code, and whether a ``Literal`` type is
the right modelling choice at all.
"""

from __future__ import annotations

import ast
from collections import Counter

__all__ = ["scan_sources", "check_ratchet", "identities", "KINDS"]

KINDS = (
    "non_literal_argument",
    "unsupported_literal_type",
    "duplicate_literal",
    "enum_member_missing",
    "bare_literal",
    "literal_call_form",
    "literal_as_base",
    "literal_isinstance",
)

_ENUM_BASES = {"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "ReprEnum"}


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
        self.markers = set()       # bare names bound to Literal
        self.module_aliases = set()  # typing / typing_extensions aliases
        self.star_import = False
        self.shadowed = set()
        self.enum_classes = {}     # name -> set of member names
        self.final_consts = {}     # name -> (is_literal, value)
        self.defined_names = set()  # module-level non-Final bindings
        self._collect()

    # -- collection -------------------------------------------------
    def _collect(self):
        for node in self.tree.body:
            if isinstance(node, ast.ImportFrom) and node.module in (
                    "typing", "typing_extensions"):
                for alias in node.names:
                    if alias.name == "Literal":
                        self.markers.add(alias.asname or alias.name)
                    elif alias.name == "*":
                        self.star_import = True
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in ("typing", "typing_extensions"):
                        self.module_aliases.add(alias.asname or alias.name)
        for node in self.tree.body:
            if isinstance(node, ast.ClassDef):
                self.defined_names.add(node.name)
                if self._is_enum_class(node):
                    members = set()
                    for stmt in node.body:
                        targets = []
                        if isinstance(stmt, ast.Assign):
                            targets = stmt.targets
                        elif isinstance(stmt, ast.AnnAssign):
                            targets = [stmt.target]
                        for t in targets:
                            if isinstance(t, ast.Name) \
                                    and not t.id.startswith("_"):
                                members.add(t.id)
                    self.enum_classes[node.name] = members
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.defined_names.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        self.defined_names.add(t.id)
            elif isinstance(node, ast.AnnAssign) \
                    and isinstance(node.target, ast.Name):
                if self._is_final_annotation(node.annotation):
                    self.final_consts[node.target.id] = \
                        self._const_value(node.value) \
                        if node.value is not None else (False, None)
                else:
                    self.defined_names.add(node.target.id)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                pass  # imported names are unprovable: dynamic, not defined
        for name in list(self.markers):
            if name in self.defined_names:
                self.shadowed.add(name)

    def _is_enum_class(self, cls):
        for base in cls.bases:
            if isinstance(base, ast.Name) and (
                    base.id in _ENUM_BASES or base.id in self.enum_classes):
                return True
            if isinstance(base, ast.Attribute) \
                    and base.attr in _ENUM_BASES:
                return True
        return False

    @staticmethod
    def _is_final_annotation(node):
        if isinstance(node, ast.Name):
            return node.id == "Final"
        if isinstance(node, ast.Subscript):
            return isinstance(node.value, ast.Name) \
                and node.value.id == "Final"
        if isinstance(node, ast.Attribute):
            return node.attr == "Final"
        return False

    @staticmethod
    def _const_value(node):
        if isinstance(node, ast.Constant):
            return True, node.value
        if isinstance(node, ast.UnaryOp) and isinstance(
                node.op, (ast.USub, ast.UAdd)) \
                and isinstance(node.operand, ast.Constant) \
                and isinstance(node.operand.value, (int, float)) \
                and not isinstance(node.operand.value, bool):
            v = node.operand.value
            return True, -v if isinstance(node.op, ast.USub) else v
        return False, None

    # -- marker resolution ------------------------------------------
    def _marker_state(self, node):
        """'ok', 'foreign', or an unknown reason for a marker expr."""
        if isinstance(node, ast.Name):
            if node.id in self.shadowed:
                return "shadowed_marker"
            if node.id in self.markers:
                return "ok"
            if node.id == "Literal":
                return "star_import_marker" if self.star_import \
                    else "unimported_marker"
            return "foreign"
        if isinstance(node, ast.Attribute) and node.attr == "Literal":
            if isinstance(node.value, ast.Name) \
                    and node.value.id in self.module_aliases:
                return "ok"
            return "foreign"
        return "foreign"

    def _finding(self, qualname, kind):
        self.findings.append({
            "path": self.path,
            "kind": kind,
            "identity": f"{self.path}:{qualname}:{kind}",
        })

    def _unknown(self, qualname, reason):
        self.unknown.append({
            "path": self.path,
            "identity": f"unknown:{self.path}:{qualname}",
            "reason": reason,
        })

    # -- argument judging -------------------------------------------
    def _judge_arg(self, qualname, node, values, bound):
        """Append a hashable identity to values; return clean bool."""
        ok, value = self._const_value(node)
        if ok:
            if isinstance(value, (float, complex)) or value is Ellipsis:
                self._finding(qualname, "unsupported_literal_type")
                values.append(("unsupported", repr(value)))
                return False
            values.append(("const", value))
            return True
        if isinstance(node, ast.Subscript) \
                and self._marker_state(node.value) == "ok":
            clean = True
            for elt in self._slice_elts(node.slice):
                clean = self._judge_arg(qualname, elt, values, bound) \
                    and clean
            return clean
        if isinstance(node, ast.Name):
            if node.id in self.final_consts:
                is_lit, val = self.final_consts[node.id]
                if is_lit and not isinstance(val, (float, complex)):
                    values.append(("const", val))
                    return True
                self._finding(qualname, "non_literal_argument")
                return False
            if node.id in bound or node.id in self.defined_names:
                self._finding(qualname, "non_literal_argument")
                return False
            self.dynamic_skipped += 1
            return False
        if isinstance(node, ast.Attribute) \
                and isinstance(node.value, ast.Name):
            cls = node.value.id
            if cls in self.enum_classes:
                if node.attr in self.enum_classes[cls]:
                    values.append(("enum", cls, node.attr))
                    return True
                self._finding(qualname, "enum_member_missing")
                return False
            self.dynamic_skipped += 1
            return False
        if isinstance(node, ast.Starred):
            self._unknown(qualname, "starred_argument")
            return False
        self._finding(qualname, "non_literal_argument")
        return False

    @staticmethod
    def _slice_elts(slice_node):
        if isinstance(slice_node, ast.Tuple):
            return list(slice_node.elts)
        return [slice_node]

    def _judge_subscript(self, node, qualname, bound):
        self.denominator += 1
        values = []
        clean = True
        for elt in self._slice_elts(node.slice):
            clean = self._judge_arg(qualname, elt, values, bound) and clean
        seen = []
        duplicate = False
        for v in values:
            for s in seen:
                if v == s or (v[0] == s[0] == "const"
                              and v[1] == s[1]
                              and type(v[1]) is not type(s[1])):
                    duplicate = True
            seen.append(v)
        if duplicate:
            self._finding(qualname, "duplicate_literal")
            clean = False
        if clean:
            self.safe += 1
        return clean

    # -- walk ---------------------------------------------------------
    def run(self):
        self._walk_body(self.tree.body, "", frozenset())
        return self

    def _walk_body(self, body, prefix, bound):
        for stmt in body:
            self._walk_stmt(stmt, prefix, bound)

    def _walk_stmt(self, stmt, prefix, bound):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qualname = f"{prefix}{stmt.name}"
            params = {a.arg for a in list(stmt.args.posonlyargs)
                      + list(stmt.args.args) + list(stmt.args.kwonlyargs)}
            if stmt.args.vararg:
                params.add(stmt.args.vararg.arg)
            if stmt.args.kwarg:
                params.add(stmt.args.kwarg.arg)
            for a in list(stmt.args.posonlyargs) + list(stmt.args.args) \
                    + list(stmt.args.kwonlyargs):
                if a.annotation is not None:
                    self._walk_annotation(a.annotation, qualname, bound)
            if stmt.returns is not None:
                self._walk_annotation(stmt.returns, qualname, bound)
            for dec in stmt.decorator_list:
                self._walk_expr(dec, qualname, bound)
            self._walk_body(stmt.body, f"{qualname}.", bound | params)
            return
        if isinstance(stmt, ast.ClassDef):
            qualname = f"{prefix}{stmt.name}"
            for base in stmt.bases:
                if self._contains_literal(base):
                    self.denominator += 1
                    self._finding(qualname, "literal_as_base")
                self._walk_expr(base, qualname, bound)
            for dec in stmt.decorator_list:
                self._walk_expr(dec, qualname, bound)
            self._walk_body(stmt.body, f"{qualname}.", bound)
            return
        if isinstance(stmt, ast.AnnAssign):
            qualname = prefix.rstrip(".") or "<module>"
            if isinstance(stmt.target, ast.Name):
                qualname = f"{prefix}{stmt.target.id}"
            self._walk_annotation(stmt.annotation, qualname, bound)
            if stmt.value is not None:
                self._walk_expr(stmt.value, qualname, bound)
            return
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.stmt):
                self._walk_stmt(child, prefix, bound)
            elif isinstance(child, ast.expr):
                self._walk_expr(child, prefix.rstrip(".") or "<module>",
                                bound)

    def _contains_literal(self, node):
        for child in ast.walk(node):
            if isinstance(child, ast.Subscript) \
                    and self._marker_state(child.value) == "ok":
                return True
            if child is node and self._marker_state(child) == "ok":
                return True
        return False

    def _walk_annotation(self, node, qualname, bound):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                parsed = ast.parse(node.value, mode="eval").body
            except SyntaxError:
                if "Literal" in node.value:
                    self._unknown(qualname, "unparseable_annotation")
                return
            self._walk_annotation(parsed, qualname, bound)
            return
        if self._marker_state(node) == "ok":
            self.denominator += 1
            self._finding(qualname, "bare_literal")
            return
        if isinstance(node, ast.Subscript) \
                and self._marker_state(node.value) == "ok":
            self._judge_subscript(node, qualname, bound)
            return
        state = self._marker_state(
            node.value if isinstance(node, ast.Subscript) else node)
        if state not in ("ok", "foreign"):
            self._unknown(qualname, state)
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._walk_annotation(child, qualname, bound)

    def _walk_expr(self, node, qualname, bound):
        if self._marker_state(node) == "ok":
            self.denominator += 1
            self._finding(qualname, "bare_literal")
            return
        # isinstance/issubclass against Literal[...]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id in ("isinstance", "issubclass") \
                and len(node.args) >= 2 \
                and self._contains_literal(node.args[1]):
            self.denominator += 1
            self._finding(qualname, "literal_isinstance")
        if isinstance(node, ast.Call):
            state = self._marker_state(node.func)
            if state == "ok":
                self.denominator += 1
                self._finding(qualname, "literal_call_form")
                return
            if state != "foreign":
                self._unknown(qualname, state)
                return
        if isinstance(node, ast.Subscript):
            state = self._marker_state(node.value)
            if state == "ok":
                self._judge_subscript(node, qualname, bound)
                return
            if state != "foreign":
                self._unknown(qualname, state)
                return
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._walk_expr(child, qualname, bound)
            elif isinstance(child, ast.keyword):
                self._walk_expr(child.value, qualname, bound)


def scan_sources(sources, include_tests=False, exclusions=()):
    """Scan a path->text mapping for Literal-contract violations."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input",
                "detail": "sources must be a path->text dict",
                "findings": [], "unknown": [], "denominator": 0, "safe": 0,
                "dynamic_skipped": 0, "counts": {}, "excluded": 0,
                "unused_exclusions": [], "exempt_sources": 0,
                "sources_scanned": 0}
    try:
        exclusion_list = list(exclusions)
    except TypeError:
        exclusion_list = None
    if exclusion_list is None or any(
            not isinstance(e, str) for e in exclusion_list):
        return {"verdict": "bad_input",
                "detail": "exclusions must be identity strings",
                "findings": [], "unknown": [], "denominator": 0, "safe": 0,
                "dynamic_skipped": 0, "counts": {}, "excluded": 0,
                "unused_exclusions": [], "exempt_sources": 0,
                "sources_scanned": 0}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": [],
                "denominator": 0, "safe": 0, "dynamic_skipped": 0,
                "counts": {}, "excluded": 0,
                "unused_exclusions": sorted(exclusion_list),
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
            unknown.append({"path": path,
                            "identity": f"unknown:{path}:<parse>",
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
            finding["identity"] = \
                f"{finding['identity']}#{seen_counts[finding['identity']]}"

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
                  if isinstance(f, dict)
                  and isinstance(f.get("identity"), str))


def check_ratchet(baseline, scan):
    """Tighten-only ratchet: new identities regress; unknown cannot pass."""
    if not isinstance(baseline, (list, tuple, set)) or any(
            not isinstance(b, str) for b in baseline) \
            or not isinstance(scan, dict) or "verdict" not in scan:
        return {"verdict": "bad_input", "new": [], "resolved": []}
    if scan["verdict"] in ("bad_input", "no_sources", "unknown") \
            or scan.get("unknown"):
        return {"verdict": "unknown", "new": [], "resolved": []}
    current = set(identities(scan))
    base = set(baseline)
    new = sorted(current - base)
    return {
        "verdict": "regression" if new else "ok",
        "new": new,
        "resolved": sorted(base - current),
    }
