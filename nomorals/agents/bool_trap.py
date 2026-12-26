"""Bool-trap ratchet: boolean flags that read as bare True/False.

Pure stdlib over path->text, parse only. Finds the two shapes where
a boolean stops carrying its name and starts carrying a silent
swap / misread risk:

- ``adjacent_bool_params``   two or more consecutive positional
  parameters provably boolean (``bool`` annotation, ``True`` /
  ``False`` default, or a ``bool(...)`` default): swapping them at
  a call site type-checks and reads identically.
- ``bool_flag_param``        a single provably-boolean positional
  parameter after at least one non-boolean positional parameter:
  every positional call site spells it as a bare ``True`` /
  ``False`` whose meaning lives only in the definition.
- ``positional_bool_literal`` a call passing a ``True`` / ``False``
  literal positionally beyond the first argument, whatever the
  callee: the reader cannot tell which flag it sets without
  opening the definition, and two such literals can be swapped
  silently.

Scope is deliberately narrow. A boolean that is the sole or first
positional parameter is counted safe (``set_enabled(True)`` reads
fine), keyword-only booleans are counted safe (the name is forced
at every call site), and keyword call arguments are counted safe.
Positional-only boolean parameters are findings with detail
``positional_only`` -- the caller cannot even choose the keyword
spelling. Known default-value methods (``.get`` / ``.setdefault``
/ ``.pop``) and ``assert*`` calls are counted safe at call sites:
there the literal is a value/default, not a flag. The denominator
is provably-boolean parameters plus boolean-literal call
arguments, named as such.

Unknown counted, never guessed: a ``bool`` annotation in a module
that rebinds ``bool`` (assignment, def, class, import alias), a
parameter whose annotation and default disagree (``x: int = True``
-- bool is an int subclass, intent unprovable), boolean-looking
parameters of decorated callables (signature parity with a
framework/wrapper is plausible), and parse errors. Unknowns block
a clean verdict. No boolean sites at all is ``no_sites``, never
clean. Identity is stable across line moves. Ratchet is
tighten-only; a falling total with a new site is a regression; an
unknown scan cannot pass.

Residuals named: value-printing calls (``print(x, True)``) look
like flags to a static scan and need exclusions, counted and
named; overrides of a base-class signature, generated code, and
deliberate two-flag APIs are the same exclusion shape; boolean
parameters proven only by a name (``is_ready`` with no annotation
or default) are not guessed; ``Optional[bool]`` / ``bool | None``
count as boolean because the flag trap is identical.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "adjacent_bool_params",
    "bool_flag_param",
    "positional_bool_literal",
)

_DEFAULT_METHODS = {"get", "setdefault", "pop"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _annotation_is_bool(node):
    """True/False/None: provably bool / provably other / unproven."""
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return node.id == "bool"
    if isinstance(node, ast.Constant):
        if node.value is None:
            return None  # neutral side of bool | None
        if isinstance(node.value, str):
            return node.value.strip() in ("bool", "Optional[bool]",
                                          "bool | None", "None | bool")
        return False
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        sides = [_annotation_is_bool(node.left),
                 _annotation_is_bool(node.right)]
        if True in sides and False not in sides:
            return True
        return False
    if isinstance(node, ast.Subscript):
        base = node.value
        name = base.id if isinstance(base, ast.Name) else \
            base.attr if isinstance(base, ast.Attribute) else ""
        if name in ("Optional", "Union"):
            elts = node.slice.elts if isinstance(node.slice,
                                                 ast.Tuple) \
                else [node.slice]
            vals = [_annotation_is_bool(e) for e in elts]
            if True in vals and False not in vals:
                return True
            return False
        return False
    return False


def _default_is_bool(node):
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, bool):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id == "bool":
        return True
    return None


def _bool_rebound(tree):
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)) and node.name == "bool":
            return True
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "bool":
                    return True
        if isinstance(node, ast.Import):
            for alias in node.names:
                if (alias.asname or alias.name.split(".")[0]) == "bool":
                    return True
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (alias.asname or alias.name) == "bool":
                    return True
    return False


def _callee_name(func):
    parts = []
    node = func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return "<dynamic>"


class _Scanner:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0}
        self.rebound = _bool_rebound(tree)
        self.seen = {}

    def run(self):
        self._walk(self.tree, qual="", in_class=False)
        return self

    def _walk(self, node, qual, in_class):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                self._walk(child, qual + child.name + ".", True)
            elif isinstance(child, (ast.FunctionDef,
                                    ast.AsyncFunctionDef)):
                self._check_def(child, qual + child.name, in_class)
                self._walk(child, qual + child.name + ".", False)
            elif isinstance(child, ast.Lambda):
                self._check_params(child.args, qual + "<lambda>",
                                   child.lineno, decorated=False,
                                   receiver=False)
                self._walk(child, qual, in_class)
            elif isinstance(child, ast.Call):
                self._check_call(child, qual)
                self._walk(child, qual, in_class)
            else:
                self._walk(child, qual, in_class)

    def _param_verdict(self, arg, default):
        """'bool' / 'other' / 'unknown' / 'unproven' for one param."""
        ann = _annotation_is_bool(arg.annotation)
        dflt = _default_is_bool(default)
        if ann is True and self.rebound:
            return "unknown"
        if ann is False and dflt is True:
            return "unknown"  # x: int = True, intent unprovable
        if ann is True or dflt is True:
            return "bool"
        if ann is False:
            return "other"
        return "unproven"

    def _check_def(self, node, qual, in_class):
        self._check_params(node.args, qual, node.lineno,
                           decorated=bool(node.decorator_list),
                           receiver=in_class)

    def _check_params(self, args, qual, line, decorated, receiver):
        posonly = list(args.posonlyargs)
        regular = list(args.args)
        positional = posonly + regular
        defaults = [None] * (len(positional) - len(args.defaults)) \
            + list(args.defaults)
        if receiver and positional:
            positional = positional[1:]
            defaults = defaults[1:]
            if posonly:
                posonly = posonly[1:]
        verdicts = [self._param_verdict(a, d)
                    for a, d in zip(positional, defaults)]
        # Adjacent runs of provably-bool positional params.
        adjacent = set()
        run = []
        for i, verdict in enumerate(verdicts + ["other"]):
            if verdict == "bool":
                run.append(i)
            else:
                if len(run) >= 2:
                    adjacent.update(run)
                run = []
        for i, (arg, verdict) in enumerate(zip(positional, verdicts)):
            if verdict == "unproven" or verdict == "other":
                continue
            self.counts["sites"] += 1
            if verdict == "unknown" or decorated:
                self.counts["unknown"] += 1
            elif i in adjacent:
                detail = "positional_only" if i < len(posonly) \
                    else "swap_trap"
                self._add("adjacent_bool_params", qual, arg.arg,
                          line, detail)
            elif i == 0:
                self.counts["safe"] += 1  # sole/first flag reads fine
            else:
                detail = "positional_only" if i < len(posonly) \
                    else "bare_literal_at_call_site"
                self._add("bool_flag_param", qual, arg.arg, line,
                          detail)
        # Keyword-only booleans: name forced at call site, safe.
        for arg, default in zip(args.kwonlyargs, args.kw_defaults):
            verdict = self._param_verdict(arg, default)
            if verdict in ("unproven", "other"):
                continue
            self.counts["sites"] += 1
            if verdict == "unknown" or decorated:
                self.counts["unknown"] += 1
            else:
                self.counts["safe"] += 1

    def _check_call(self, node, qual):
        callee = _callee_name(node.func)
        last = callee.rsplit(".", 1)[-1]
        known_value = last in _DEFAULT_METHODS \
            or last.startswith("assert")
        for index, arg in enumerate(node.args):
            if isinstance(arg, ast.Constant) \
                    and isinstance(arg.value, bool):
                self.counts["sites"] += 1
                if index == 0 or known_value:
                    self.counts["safe"] += 1
                else:
                    self._add("positional_bool_literal",
                              qual.rstrip(".") or "<module>",
                              f"{callee}[{index}]", node.lineno,
                              "bare_literal_beyond_first_arg")
        for keyword in node.keywords:
            if isinstance(keyword.value, ast.Constant) \
                    and isinstance(keyword.value.value, bool):
                self.counts["sites"] += 1
                self.counts["safe"] += 1  # name spelled at call site

    def _add(self, kind, qual, param, line, detail):
        base = f"{self.path}|{qual}|{kind}|{param}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        identity = _digest(base + f"|{ordinal}")
        self.findings.append({
            "identity": identity, "kind": kind, "path": self.path,
            "qualname": qual, "param": param, "line": line,
            "detail": detail})


def scan(sources, exempt_tests=False, exclusions=()):
    """Scan {path: text}. Returns a verdict dict; never bare-empty."""
    if not isinstance(sources, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in sources.items()):
        return {"status": "bad_input", "findings": [], "counts": {},
                "detail": "sources must be a dict of path->text"}
    if not sources:
        return {"status": "no_sources", "findings": [], "counts": {},
                "detail": "no sources supplied"}
    if isinstance(exclusions, str) or not all(
            isinstance(e, str) for e in exclusions):
        return {"status": "bad_input", "findings": [], "counts": {},
                "detail": "exclusions must be an iterable of identities"}
    excluded = set(exclusions)
    findings = []
    counts = {"sites": 0, "safe": 0, "unknown": 0,
              "exempt_tests": 0, "excluded": 0, "files": 0}
    used_exclusions = set()
    for path in sorted(sources):
        if exempt_tests and _is_test_path(path):
            counts["exempt_tests"] += 1
            continue
        counts["files"] += 1
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            counts["unknown"] += 1
            continue
        scanner = _Scanner(path, tree).run()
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
    elif counts["unknown"]:
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings,
            "by_kind": by_kind, "counts": counts,
            "unused_exclusions": sorted(excluded - used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a regression,
    even when the total falls. Unknown scans cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input", "no_sources",
                                "no_sites"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} "
                          "cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live), "baseline": len(base)}
