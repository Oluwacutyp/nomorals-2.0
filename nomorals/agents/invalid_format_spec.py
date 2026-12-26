"""Invalid-format-spec ratchet: specs that can only raise.

Pure stdlib over path->text, parse only. Nothing in the tree
judges the literal format spec handed to an f-string field,
``format(value, spec)`` or a literal ``"...".format(...)``
template (ruff select E/F/W/I/B/UP/SIM carries no
format-spec family; the logging-args organ judges log call
arguments, the strftime organ judges date directives):

- ``invalid_presentation_type``  a presentation type the
  provable value type does not accept (``f"{1:s}"``,
  ``format(1.5, "d")``, ``"{:d}".format("a")``, any
  non-empty spec on bytes/None). Every one raises
  ``ValueError``/``TypeError`` at runtime.
- ``invalid_spec_syntax``  a spec that does not parse under
  the format-spec mini-language for a provable builtin
  value (``"..2f"``, ``"10.2.3f"``, ``".f"``, ``"ff"``).
- ``invalid_spec_option``  a parsed option the presentation
  forbids: sign/alternate/grouping/z on strings, precision
  or z on integer presentations, ``,`` grouping with
  ``b``/``o``/``x``/``n``/``s``/``c``, ``=`` alignment on
  strings, sign/alternate/grouping on ``c``.
- ``invalid_spec_type``  a literal non-string spec
  (``format(x, 123)``, ``format(x, None)``).
- ``invalid_template_field``  a literal template whose
  fields cannot resolve against the provable arguments:
  index out of range, missing keyword, automatic/manual
  numbering mixed, unknown conversion, single brace.
- ``invalid_call_shape``  a recognised call whose shape can
  only raise (``format()``, ``format(a, b, c)``, keywords,
  a provably non-string ``.format`` receiver).

Recognised sites (the denominator, named as such): every
f-string field carrying a format spec, every bare
``format(...)``/``builtins.format(...)`` call, and every
``.format(...)``/``.format_map(...)`` attribute call.
A site is judged only when both the spec and the value
type are provable from literals, same-scope constants,
builtin constructors (``int``/``float``/``str``/``bool``/
``len``) or a literal template argument. A custom
``__format__`` may accept anything, so an unprovable value
type or a dynamic/nested spec is counted
``dynamic_skipped``, never guessed and never safe; a scan
whose sites are all dynamic is ``unknown``, not clean.
Unknown counted, never guessed: splat arguments, a local
definition shadowing ``format``, and parse errors.
Unknowns block a clean verdict; no sites is ``no_sites``,
never clean. Identity is stable across line moves and
carries kind, site form and a type/option token only,
never the raw spec or template. Ratchet is tighten-only;
a falling total with a new site is a regression; an
unknown scan cannot pass.

Residuals named: ``%``-formatting and ``string.Template``
are not judged; Decimal/datetime/complex values are
unprovable here and skipped, not judged by float rules;
attribute/index template fields (``{0.x}``) resolve for
existence but their value type is unprovable; deliberate
invalid specs in dead code are still findings -- the
ratchet baselines them by identity.
"""
from __future__ import annotations

import ast
import hashlib
import string

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "invalid_presentation_type",
    "invalid_spec_syntax",
    "invalid_spec_option",
    "invalid_spec_type",
    "invalid_template_field",
    "invalid_call_shape",
)

_TYPES = {
    "int": frozenset("bcdeEfFgGnoxX%"),
    "bool": frozenset("bcdeEfFgGnoxX%"),
    "float": frozenset("eEfFgGn%"),
    "str": frozenset("s"),
}
_INT_PRESENTATIONS = frozenset("bcdoxXn")
_FLOAT_PRESENTATIONS = frozenset("eEfFgG%")
_CONSTRUCTORS = {"int": "int", "float": "float", "str": "str",
                 "bool": "bool", "len": "int"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _parse_spec(spec):
    """Parsed option dict, or None when the spec does not
    parse under [[fill]align][sign][z][#][0][width]
    [grouping][.precision][type]."""
    opts = {"align": None, "sign": None, "z": False,
            "alt": False, "zero": False, "width": None,
            "grouping": None, "precision": None, "type": ""}
    i, n = 0, len(spec)
    if n >= 2 and spec[1] in "<>=^":
        opts["align"] = spec[1]
        i = 2
    elif n >= 1 and spec[0] in "<>=^":
        opts["align"] = spec[0]
        i = 1
    if i < n and spec[i] in "+- ":
        opts["sign"] = spec[i]
        i += 1
    if i < n and spec[i] == "z":
        opts["z"] = True
        i += 1
    if i < n and spec[i] == "#":
        opts["alt"] = True
        i += 1
    if i < n and spec[i] == "0":
        opts["zero"] = True
        i += 1
    start = i
    while i < n and spec[i].isdigit():
        i += 1
    if i > start:
        opts["width"] = spec[start:i]
    if i < n and spec[i] in ",_":
        opts["grouping"] = spec[i]
        i += 1
    if i < n and spec[i] == ".":
        i += 1
        start = i
        while i < n and spec[i].isdigit():
            i += 1
        if i == start:
            return None
        opts["precision"] = spec[start:i]
    rest = spec[i:]
    if len(rest) > 1:
        return None
    opts["type"] = rest
    return opts


def _judge(vtype, spec):
    """[(kind, token)] for a provable builtin value type."""
    if vtype in ("bytes", "none"):
        if spec == "":
            return []
        return [("invalid_presentation_type",
                 f"{vtype}:nonempty")]
    opts = _parse_spec(spec)
    if opts is None:
        return [("invalid_spec_syntax", vtype)]
    pres = opts["type"]
    if pres and pres not in _TYPES[vtype]:
        return [("invalid_presentation_type",
                 f"{vtype}:{pres}")]
    # Effective presentation for option rules.
    eff = pres or {"str": "s", "float": "g"}.get(vtype, "d")
    bad = []

    def option(name):
        bad.append(("invalid_spec_option", f"{vtype}:{name}"))

    if eff == "s":
        if opts["sign"]:
            option("sign")
        if opts["z"]:
            option("z")
        if opts["alt"]:
            option("alternate")
        if opts["grouping"]:
            option("grouping")
        if opts["align"] == "=":
            option("align_eq")
    elif eff == "c":
        if opts["sign"]:
            option("sign")
        if opts["z"]:
            option("z")
        if opts["alt"]:
            option("alternate")
        if opts["grouping"]:
            option("grouping")
        if opts["precision"] is not None:
            option("precision")
    elif eff in _INT_PRESENTATIONS and not (
            eff == "n" and vtype == "float"):
        if opts["precision"] is not None:
            option("precision")
        if opts["z"]:
            option("z")
        if opts["grouping"] == "," and eff in "boxXn":
            option("grouping")
        if opts["grouping"] == "_" and eff == "n":
            option("grouping")
    else:  # float presentations, incl. int with e/f/g/%
        if opts["grouping"] and eff == "n":
            option("grouping")
    return bad


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "dynamic_skipped": 0}
        self.seen = {}
        self.shadowed = set()   # locally defined format()
        self.builtins_alias = set()

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef,
                                 ast.AsyncFunctionDef)) \
                    and node.name == "format":
                self.shadowed.add("format")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "builtins":
                        self.builtins_alias.add(
                            alias.asname or "builtins")
        self._block(tree.body, "", {})
        return self

    # -- proofs ---------------------------------------------------
    def _literal_str(self, node, env):
        """(state, value): literal/dynamic/bad_type."""
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return "literal", node.value
            return "bad_type", None
        if isinstance(node, ast.BinOp) and \
                isinstance(node.op, ast.Add):
            left = self._literal_str(node.left, env)
            right = self._literal_str(node.right, env)
            if left[0] == right[0] == "literal":
                return "literal", left[1] + right[1]
            if "bad_type" in (left[0], right[0]):
                return "bad_type", None
            return "dynamic", None
        if isinstance(node, ast.JoinedStr):
            parts = []
            for value in node.values:
                if isinstance(value, ast.Constant) and \
                        isinstance(value.value, str):
                    parts.append(value.value)
                else:
                    return "dynamic", None
            return "literal", "".join(parts)
        if isinstance(node, ast.Name):
            entry = env.get(node.id)
            if entry and entry[1] is not None:
                return "literal", entry[1]
            return "dynamic", None
        if isinstance(node, (ast.List, ast.Tuple, ast.Set,
                             ast.Dict)):
            return "bad_type", None
        return "dynamic", None

    def _vtype(self, node, env):
        """Provable builtin value type, or None."""
        if isinstance(node, ast.Constant):
            value = node.value
            if isinstance(value, bool):
                return "bool"
            if isinstance(value, int):
                return "int"
            if isinstance(value, float):
                return "float"
            if isinstance(value, str):
                return "str"
            if isinstance(value, bytes):
                return "bytes"
            if value is None:
                return "none"
            return None
        if isinstance(node, ast.UnaryOp) and \
                isinstance(node.op, (ast.USub, ast.UAdd)):
            inner = self._vtype(node.operand, env)
            return inner if inner in ("int", "float") else None
        if isinstance(node, ast.Name):
            entry = env.get(node.id)
            return entry[0] if entry else None
        if isinstance(node, ast.JoinedStr):
            return "str"
        if isinstance(node, ast.Compare):
            return "bool"
        if isinstance(node, ast.IfExp):
            body = self._vtype(node.body, env)
            orelse = self._vtype(node.orelse, env)
            return body if body and body == orelse else None
        if isinstance(node, ast.BinOp) and \
                isinstance(node.op, ast.Add):
            left = self._vtype(node.left, env)
            right = self._vtype(node.right, env)
            if left == right == "str":
                return "str"
            if left in ("int", "float") and \
                    right in ("int", "float"):
                return "float" if "float" in (left, right) \
                    else "int"
            return None
        if isinstance(node, ast.Call) and \
                isinstance(node.func, ast.Name):
            name = node.func.id
            if name in _CONSTRUCTORS and \
                    name not in self.shadowed:
                return _CONSTRUCTORS[name]
            if name == "format" and name not in self.shadowed:
                return "str"
        return None

    def _entry(self, node, env):
        """Env entry (vtype, literal_str) for an assignment."""
        state, value = self._literal_str(node, env)
        return (self._vtype(node, env),
                value if state == "literal" else None)

    # -- walking ---------------------------------------------------
    def _block(self, stmts, qual, env):
        for stmt in stmts:
            self._stmt(stmt, qual, env)

    def _stmt(self, stmt, qual, env):
        if isinstance(stmt, (ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            for dec in stmt.decorator_list:
                self._expr(dec, qual, env)
            for default in stmt.args.defaults + \
                    [d for d in stmt.args.kw_defaults if d]:
                self._expr(default, qual, env)
            inner = dict(env)
            for arg in ast.walk(stmt.args):
                if isinstance(arg, ast.arg):
                    inner[arg.arg] = (None, None)
            self._block(stmt.body, qual + stmt.name + ".", inner)
            env[stmt.name] = (None, None)
            return
        if isinstance(stmt, ast.ClassDef):
            for dec in stmt.decorator_list:
                self._expr(dec, qual, env)
            for base in stmt.bases:
                self._expr(base, qual, env)
            self._block(stmt.body, qual + stmt.name + ".",
                        dict(env))
            env[stmt.name] = (None, None)
            return
        if isinstance(stmt, ast.If):
            self._expr(stmt.test, qual, env)
            body_env = dict(env)
            self._block(stmt.body, qual, body_env)
            else_env = dict(env)
            self._block(stmt.orelse, qual, else_env)
            for key in set(body_env) | set(else_env):
                if body_env.get(key) != else_env.get(key):
                    env[key] = (None, None)
                elif key in body_env:
                    env[key] = body_env[key]
            return
        if isinstance(stmt, ast.Assign) and \
                len(stmt.targets) == 1 and \
                isinstance(stmt.targets[0], ast.Name):
            self._expr(stmt.value, qual, env)
            env[stmt.targets[0].id] = self._entry(
                stmt.value, env)
            return
        if isinstance(stmt, ast.AnnAssign) and \
                isinstance(stmt.target, ast.Name) and stmt.value:
            self._expr(stmt.value, qual, env)
            env[stmt.target.id] = self._entry(stmt.value, env)
            return
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.expr):
                self._expr(child, qual, env)
            elif isinstance(child, ast.stmt):
                self._stmt(child, qual, env)
            elif isinstance(child, ast.keyword):
                self._expr(child.value, qual, env)
            elif isinstance(child, ast.excepthandler):
                self._block(child.body, qual, env)
            elif isinstance(child, ast.withitem):
                self._expr(child.context_expr, qual, env)
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store):
                if node.id in env and not isinstance(
                        stmt, (ast.Assign, ast.AnnAssign)):
                    env[node.id] = (None, None)

    def _expr(self, node, qual, env):
        if isinstance(node, ast.Lambda):
            inner = dict(env)
            for arg in ast.walk(node.args):
                if isinstance(arg, ast.arg):
                    inner[arg.arg] = (None, None)
            self._expr(node.body, qual, inner)
            return
        if isinstance(node, ast.FormattedValue) and \
                node.format_spec is not None:
            self._fstring_field(node, qual, env)
        if isinstance(node, ast.Call):
            self._call(node, qual, env)
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._expr(child, qual, env)
            elif isinstance(child, ast.keyword):
                self._expr(child.value, qual, env)
            elif isinstance(child, ast.comprehension):
                inner = dict(env)
                for sub in ast.walk(child.target):
                    if isinstance(sub, ast.Name):
                        inner[sub.id] = (None, None)
                self._expr(child.iter, qual, inner)
                for cond in child.ifs:
                    self._expr(cond, qual, inner)

    # -- site judgement ---------------------------------------------
    def _judge_site(self, qual, node, form, vtype, spec,
                    count_safe=True):
        problems = _judge(vtype, spec)
        if not problems:
            if count_safe:
                self.counts["safe"] += 1
            return
        for kind, token in problems:
            self._add(kind, qual, node, f"{form}:{token}")

    def _fstring_field(self, node, qual, env):
        self.counts["sites"] += 1
        spec_node = node.format_spec
        parts = []
        for value in spec_node.values:
            if isinstance(value, ast.Constant) and \
                    isinstance(value.value, str):
                parts.append(value.value)
            else:
                self.counts["dynamic_skipped"] += 1
                return
        vtype = self._vtype(node.value, env)
        if vtype is None:
            self.counts["dynamic_skipped"] += 1
            return
        self._judge_site(qual, node, "fstring", vtype,
                         "".join(parts))

    def _call(self, node, qual, env):
        func = node.func
        if isinstance(func, ast.Name) and func.id == "format":
            self._format_call(node, qual, env)
        elif isinstance(func, ast.Attribute) and \
                func.attr == "format" and \
                isinstance(func.value, ast.Name) and \
                func.value.id in self.builtins_alias:
            self._format_call(node, qual, env)
        elif isinstance(func, ast.Attribute) and \
                func.attr in ("format", "format_map"):
            self._template_call(node, qual, env, func.attr)

    def _splat(self, node):
        return any(isinstance(a, ast.Starred)
                   for a in node.args) or \
            any(k.arg is None for k in node.keywords)

    def _format_call(self, node, qual, env):
        self.counts["sites"] += 1
        if "format" in self.shadowed:
            self.counts["unknown"] += 1
            return
        if self._splat(node):
            self.counts["unknown"] += 1
            return
        if node.keywords or len(node.args) not in (1, 2):
            self._add("invalid_call_shape", qual, node,
                      f"format:argc{len(node.args)}")
            return
        if len(node.args) == 1:
            self.counts["safe"] += 1
            return
        state, spec = self._literal_str(node.args[1], env)
        if state == "bad_type":
            self._add("invalid_spec_type", qual, node, "format")
            return
        vtype = self._vtype(node.args[0], env)
        if state == "dynamic" or vtype is None:
            self.counts["dynamic_skipped"] += 1
            return
        self._judge_site(qual, node, "format", vtype, spec)

    def _template_call(self, node, qual, env, method):
        self.counts["sites"] += 1
        receiver = node.func.value
        state, template = self._literal_str(receiver, env)
        if state == "bad_type":
            rtype = self._vtype(receiver, env) or "literal"
            self._add("invalid_call_shape", qual, node,
                      f"{method}:receiver:{rtype}")
            return
        if state == "dynamic":
            self.counts["dynamic_skipped"] += 1
            return
        if self._splat(node):
            self.counts["unknown"] += 1
            return
        try:
            fields = list(string.Formatter().parse(template))
        except ValueError:
            self._add("invalid_template_field", qual, node,
                      f"{method}:brace")
            return
        # Argument map: name/index -> value node or None.
        if method == "format_map":
            argmap = self._format_map_args(node)
            if argmap is None:
                self.counts["dynamic_skipped"] += 1
                return
            positional = []
        else:
            if node.keywords and any(
                    k.arg is None for k in node.keywords):
                self.counts["unknown"] += 1
                return
            positional = list(node.args)
            argmap = {k.arg: k.value for k in node.keywords}
        self._template_fields(node, qual, env, method, fields,
                              positional, argmap)

    def _format_map_args(self, node):
        if len(node.args) != 1 or node.keywords or \
                not isinstance(node.args[0], ast.Dict):
            return None
        argmap = {}
        for key, value in zip(node.args[0].keys,
                              node.args[0].values):
            if not (isinstance(key, ast.Constant) and
                    isinstance(key.value, str)):
                return None
            argmap[key.value] = value
        return argmap

    def _template_fields(self, node, qual, env, method,
                         fields, positional, argmap):
        auto = 0
        numbering = None  # "auto" | "manual"
        judged = 0
        findings_before = len(self.findings)
        dynamic_before = self.counts["dynamic_skipped"]
        for _lit, field, spec, conversion in fields:
            if field is None:
                continue
            if conversion is not None and \
                    conversion not in "rsa":
                self._add("invalid_template_field", qual, node,
                          f"{method}:conversion")
                judged += 1
                continue
            base = field
            for sep in (".", "["):
                if sep in base:
                    base = base.split(sep, 1)[0]
            suffix = field[len(base):]
            value_node = None
            if base == "":
                if numbering == "manual":
                    self._add("invalid_template_field", qual,
                              node, f"{method}:numbering")
                    judged += 1
                    continue
                numbering = "auto"
                index, auto = auto, auto + 1
                if index >= len(positional):
                    self._add("invalid_template_field", qual,
                              node, f"{method}:index")
                    judged += 1
                    continue
                value_node = positional[index]
            elif base.isdigit():
                if numbering == "auto":
                    self._add("invalid_template_field", qual,
                              node, f"{method}:numbering")
                    judged += 1
                    continue
                numbering = "manual"
                index = int(base)
                if index >= len(positional):
                    self._add("invalid_template_field", qual,
                              node, f"{method}:index")
                    judged += 1
                    continue
                value_node = positional[index]
            else:
                if base not in argmap:
                    self._add("invalid_template_field", qual,
                              node, f"{method}:keyword")
                    judged += 1
                    continue
                value_node = argmap[base]
            if not spec:
                judged += 1
                continue
            if "{" in spec:
                # Nested replacement field: spec is dynamic;
                # existence of the nested field still judged
                # by the same numbering rules is a residual.
                self.counts["dynamic_skipped"] += 1
                judged += 1
                continue
            if suffix:
                self.counts["dynamic_skipped"] += 1
                judged += 1
                continue
            vtype = self._vtype(value_node, env)
            if vtype is None:
                self.counts["dynamic_skipped"] += 1
                judged += 1
                continue
            self._judge_site(qual, node, method, vtype, spec,
                             count_safe=False)
            judged += 1
        if len(self.findings) == findings_before and \
                self.counts["dynamic_skipped"] == dynamic_before:
            # No fields, or every field resolved and judged
            # safe: one safe site, counted once.
            self.counts["safe"] += 1

    def _add(self, kind, qual, node, detail):
        base = f"{self.path}|{qual}|{kind}|{detail}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        identity = _digest(base + f"|{ordinal}")
        self.findings.append({
            "identity": identity, "kind": kind,
            "path": self.path,
            "qualname": qual.rstrip(".") or "<module>",
            "line": node.lineno, "detail": detail})


def scan(sources, exempt_tests=False, exclusions=()):
    """Scan {path: text}. Returns a verdict dict; never
    bare-empty."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"status": "bad_input", "findings": [],
                "counts": {},
                "detail": "sources must be a dict of path->text"}
    if not sources:
        return {"status": "no_sources", "findings": [],
                "counts": {}, "detail": "no sources supplied"}
    if isinstance(exclusions, str) or not all(
            isinstance(e, str) for e in exclusions):
        return {"status": "bad_input", "findings": [],
                "counts": {},
                "detail": "exclusions must be an iterable of "
                          "identities"}
    excluded = set(exclusions)
    findings = []
    counts = {"sites": 0, "safe": 0, "unknown": 0,
              "dynamic_skipped": 0, "exempt_tests": 0,
              "excluded": 0, "files": 0}
    used_exclusions = set()
    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            counts["exempt_tests"] += 1
            continue
        counts["files"] += 1
        scanner = _Scanner(path, sources[path]).run()
        for key, value in scanner.counts.items():
            counts[key] += value
        for finding in scanner.findings:
            if finding["identity"] in excluded:
                counts["excluded"] += 1
                used_exclusions.add(finding["identity"])
            else:
                findings.append(finding)
    findings.sort(key=lambda f: f["identity"])
    by_kind = {}
    for f in findings:
        by_kind[f["kind"]] = by_kind.get(f["kind"], 0) + 1
    if counts["files"] == 0:
        status = "unknown"
    elif counts["sites"] == 0 and counts["unknown"] == 0:
        status = "no_sites"
    elif findings:
        status = "findings"
    elif counts["unknown"] or (
            counts["dynamic_skipped"] and not counts["safe"]):
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings,
            "by_kind": by_kind, "counts": counts,
            "unused_exclusions": sorted(excluded -
                                        used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a
    regression, even when the total falls. Unknown scans
    cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input",
                                "no_sources", "no_sites"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} "
                          "cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok",
            "new": new, "stale": stale, "live": len(live),
            "baseline": len(base)}
