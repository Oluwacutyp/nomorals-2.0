"""Invalid-regex ratchet: literal patterns that can only raise.

Pure stdlib over path->text, parse only (plus compiling the
literal pattern itself, never matching it against data).
``re.compile("[")`` is not a style issue: it raises ``re.error``
the first time that line runs, which for a rarely-taken branch
can be long after the typo landed. The same holds for a bytes
pattern searched in a str (or the reverse), flags that cannot
combine with the pattern type, a replacement template naming a
group the pattern does not have, and call shapes no ``re``
function accepts. All of these are provable from literals alone.

Kinds:
- ``invalid_regex_literal``  a literal pattern that does not
  compile under its provable literal flags.
- ``invalid_regex_flags``  literal flags that cannot combine
  with the pattern type, or a non-integer literal flags value.
- ``pattern_type_mismatch``  a literal bytes pattern used on a
  literal str string/replacement, or the reverse.
- ``invalid_repl_reference``  a literal replacement template
  naming a missing group or carrying a bad escape.
- ``invalid_regex_call``  a recognised ``re`` call shape that
  can only raise ``TypeError`` (missing/extra/unknown/duplicate
  arguments).

Recognised shapes (the denominator, named as such): calls to
``re.compile/search/match/fullmatch/findall/finditer/split/
sub/subn`` with import aliases tracked (``import re as rx``,
``from re import search as rx_search``), carrying a provably
literal pattern (str/bytes, literal concatenation and
placeholder-free f-strings folded) or an invalid call shape.
A recognised call whose pattern is dynamic is counted
``dynamic_skipped``, never guessed either way, because whether
it compiles depends on a runtime value this organ does not
track. Counted safe: a literal pattern that compiles, with no
provable type mismatch and no provable bad replacement.
Unknown counted, never guessed: a rebound ``re`` module or
from-imported name, a splat or ``**kwargs`` that could carry
the pattern/flags, dynamic flags beside a literal pattern
(they could change validity either way), a literal pattern
over the compile cap, and parse errors. Unknowns block a
clean verdict; no sites is ``no_sites``, never clean.
Identity is stable across line moves and carries no raw
pattern text (error messages are scrubbed of quoted names).
Ratchet is tighten-only; a falling total with a new site is
a regression; an unknown scan cannot pass.

Residuals named: a dynamic pattern that is invalid at runtime
is the bigger hole and is counted, not found -- validating
patterns at the door where user/config patterns enter is the
slice-2 door, not this ratchet; catastrophic-backtracking
(ReDoS) shape is a different organ and is not claimed here;
compiled-pattern method calls (``pat.search(...)``) are not
sites because the receiver's pattern is not tracked; the
third-party ``regex`` module is not recognised; a deliberate
invalid pattern inside a test of error handling is still a
finding -- the ratchet baselines it by identity (or the
caller exempts tests), it does not bless it.
"""
from __future__ import annotations

import ast
import hashlib
import re

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "invalid_regex_literal",
    "invalid_regex_flags",
    "pattern_type_mismatch",
    "invalid_repl_reference",
    "invalid_regex_call",
)

# function -> parameter names in order; flags position varies.
_PARAMS = {
    "compile": ("pattern", "flags"),
    "search": ("pattern", "string", "flags"),
    "match": ("pattern", "string", "flags"),
    "fullmatch": ("pattern", "string", "flags"),
    "findall": ("pattern", "string", "flags"),
    "finditer": ("pattern", "string", "flags"),
    "split": ("pattern", "string", "maxsplit", "flags"),
    "sub": ("pattern", "repl", "string", "count", "flags"),
    "subn": ("pattern", "repl", "string", "count", "flags"),
}
_REQUIRED = {
    "compile": 1, "search": 2, "match": 2, "fullmatch": 2,
    "findall": 2, "finditer": 2, "split": 2, "sub": 3, "subn": 3,
}
_FLAGS = {
    "I": re.IGNORECASE, "IGNORECASE": re.IGNORECASE,
    "M": re.MULTILINE, "MULTILINE": re.MULTILINE,
    "S": re.DOTALL, "DOTALL": re.DOTALL,
    "X": re.VERBOSE, "VERBOSE": re.VERBOSE,
    "A": re.ASCII, "ASCII": re.ASCII,
    "U": re.UNICODE, "UNICODE": re.UNICODE,
    "L": re.LOCALE, "LOCALE": re.LOCALE,
    "DEBUG": re.DEBUG,
}
_PATTERN_CAP = 10000
_QUOTED = re.compile(r"'[^']*'")


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _literal(node):
    """Provable str/bytes literal value, else None."""
    if isinstance(node, ast.Constant) and isinstance(
            node.value, (str, bytes)):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal(node.left), _literal(node.right)
        if left is not None and right is not None and \
                type(left) is type(right):
            return left + right
        return None
    if isinstance(node, ast.JoinedStr) and all(
            isinstance(v, ast.Constant) for v in node.values):
        return "".join(str(v.value) for v in node.values)
    return None


def _scrub(message):
    return _QUOTED.sub("'...'", str(message))[:120]


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "dynamic_skipped": 0}
        self.seen = {}
        self.module_names = {}   # local name -> "re"
        self.func_names = {}     # local name -> re function
        self.flag_names = {}     # local name -> flag value
        self.shadowed = set()
        self.ambiguous = set()

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        self._collect(tree)
        self._walk(tree, "")
        return self

    def _collect(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "re":
                        self.module_names[alias.asname or "re"] = "re"
            elif isinstance(node, ast.ImportFrom) \
                    and node.module == "re":
                for alias in node.names:
                    local = alias.asname or alias.name
                    if alias.name in _PARAMS:
                        self.func_names[local] = alias.name
                    elif alias.name in _FLAGS:
                        self.flag_names[local] = _FLAGS[alias.name]
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                self.shadowed.add(node.name)
                if isinstance(node, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    args = node.args
                    params = (args.posonlyargs + args.args
                              + args.kwonlyargs)
                    if args.vararg:
                        params.append(args.vararg)
                    if args.kwarg:
                        params.append(args.kwarg)
                    for param in params:
                        self.shadowed.add(param.arg)
            elif isinstance(node, ast.Lambda):
                args = node.args
                for param in args.posonlyargs + args.args \
                        + args.kwonlyargs:
                    self.shadowed.add(param.arg)
            elif isinstance(node, ast.Name) and isinstance(
                    node.ctx, ast.Store):
                self.shadowed.add(node.id)
        # An imported name that is also rebound is not provable.
        for table in (self.module_names, self.func_names):
            for name in list(table):
                if name in self.shadowed:
                    del table[name]
                    self.ambiguous.add(name)
        for name in list(self.flag_names):
            if name in self.shadowed:
                del self.flag_names[name]

    def _walk(self, node, qual):
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef, ast.ClassDef)):
            inner = qual + node.name + "."
            for child in ast.iter_child_nodes(node):
                self._walk(child, inner)
            return
        if isinstance(node, ast.Call):
            self._check_call(node, qual)
        for child in ast.iter_child_nodes(node):
            self._walk(child, qual)

    def _func_name(self, func):
        """Re function name, 'shadowed', or None."""
        if isinstance(func, ast.Name):
            if func.id in self.ambiguous:
                return "shadowed"
            return self.func_names.get(func.id)
        if isinstance(func, ast.Attribute) \
                and func.attr in _PARAMS \
                and isinstance(func.value, ast.Name):
            name = func.value.id
            if self.module_names.get(name) == "re":
                return func.attr
            if name in self.ambiguous or (
                    name == "re" and name in self.shadowed):
                return "shadowed"
        return None

    def _flag_value(self, node):
        """(state, value): state in ok/dynamic/invalid."""
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or isinstance(
                    node.value, int):
                return "ok", int(node.value)
            return "invalid", None
        if isinstance(node, ast.Attribute) \
                and node.attr in _FLAGS \
                and isinstance(node.value, ast.Name) \
                and self.module_names.get(node.value.id) == "re":
            return "ok", int(_FLAGS[node.attr])
        if isinstance(node, ast.Name) and node.id in self.flag_names:
            return "ok", int(self.flag_names[node.id])
        if isinstance(node, ast.BinOp) and isinstance(
                node.op, ast.BitOr):
            ls, lv = self._flag_value(node.left)
            rs, rv = self._flag_value(node.right)
            if ls == "ok" and rs == "ok":
                return "ok", lv | rv
            if "invalid" in (ls, rs):
                return "invalid", None
            return "dynamic", None
        return "dynamic", None

    def _check_call(self, node, qual):
        func = self._func_name(node.func)
        if func is None:
            return
        if func == "shadowed":
            self.counts["sites"] += 1
            self.counts["unknown"] += 1
            return
        params = _PARAMS[func]
        if any(isinstance(a, ast.Starred) for a in node.args) or \
                any(k.arg is None for k in node.keywords):
            self.counts["sites"] += 1
            self.counts["unknown"] += 1
            return
        bound = {}
        problem = None
        if len(node.args) > len(params):
            problem = (f"{func} called with {len(node.args)} "
                       f"positional arguments, accepts "
                       f"{len(params)}")
        else:
            for name, arg in zip(params, node.args):
                bound[name] = arg
            for kw in node.keywords:
                if kw.arg not in params:
                    problem = (f"{func} called with unknown "
                               f"keyword {kw.arg}")
                elif kw.arg in bound:
                    problem = (f"{func} called with {kw.arg} "
                               "both positionally and by keyword")
                else:
                    bound[kw.arg] = kw.value
            if problem is None and any(
                    name not in bound
                    for name in params[:_REQUIRED[func]]):
                missing = [n for n in params[:_REQUIRED[func]]
                           if n not in bound]
                problem = (f"{func} called without required "
                           + ", ".join(missing))
        if problem is not None:
            self.counts["sites"] += 1
            self._add("invalid_regex_call", qual, node, problem)
            return
        pattern = _literal(bound["pattern"])
        if pattern is None:
            self.counts["dynamic_skipped"] += 1
            return
        self.counts["sites"] += 1
        if len(pattern) > _PATTERN_CAP:
            self.counts["unknown"] += 1
            return
        flags = 0
        if "flags" in bound:
            state, value = self._flag_value(bound["flags"])
            if state == "dynamic":
                self.counts["unknown"] += 1
                return
            if state == "invalid":
                self._add("invalid_regex_flags", qual, node,
                          f"{func} flags value is not an "
                          "integer flag")
                return
            flags = value
        try:
            compiled = re.compile(pattern, flags)
        except re.error as exc:
            self._add("invalid_regex_literal", qual, node,
                      f"{func} literal pattern does not compile "
                      f"({_scrub(exc.msg)} at position "
                      f"{exc.pos})")
            return
        except (ValueError, TypeError) as exc:
            self._add("invalid_regex_flags", qual, node,
                      f"{func} flags cannot combine with the "
                      f"pattern type ({_scrub(exc)})")
            return
        bad = False
        for role in ("string", "repl"):
            if role in bound:
                value = _literal(bound[role])
                if value is not None and \
                        type(value) is not type(pattern):
                    self._add(
                        "pattern_type_mismatch", qual, node,
                        f"{func} {type(pattern).__name__} pattern "
                        f"used with {type(value).__name__} "
                        f"{role}")
                    bad = True
        if bad:
            return
        if "repl" in bound:
            repl = _literal(bound["repl"])
            if repl is not None:
                try:
                    compiled.sub(repl, b"" if isinstance(
                        pattern, bytes) else "")
                except (re.error, IndexError) as exc:
                    self._add(
                        "invalid_repl_reference", qual, node,
                        f"{func} replacement template is invalid "
                        f"({_scrub(exc)})")
                    return
        self.counts["safe"] += 1

    def _add(self, kind, qual, node, detail):
        base = f"{self.path}|{qual}|{kind}|{detail}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        identity = _digest(base + f"|{ordinal}")
        self.findings.append({
            "identity": identity, "kind": kind, "path": self.path,
            "qualname": qual.rstrip(".") or "<module>",
            "line": node.lineno, "detail": detail})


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
            "stale": stale, "live": len(live),
            "baseline": len(base)}
