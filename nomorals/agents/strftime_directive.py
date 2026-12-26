"""Strftime-directive ratchet: formats that lie by platform.

Pure stdlib over path->text, parse only. Nothing in the tree
judges the literal format handed to ``strftime``/``strptime``
(ruff select E/F/W/I/B/UP/SIM carries no datetime-format
family; the naive-datetime organ judges tz awareness, not
directives):

- ``invalid_directive``  a ``%`` directive outside the
  documented portable set and outside known C-library
  extensions (``%q``). ``strptime`` raises ``ValueError``;
  ``strftime`` silently leaves it literal on glibc and
  raises on Windows -- the same format string is a crash,
  a literal, or a parse failure depending on platform and
  direction.
- ``platform_directive``  a known glibc/Windows extension
  (``%-d``, ``%#d``, ``%e``, ``%s``, ``%F``, ``%:z`` ...)
  that works on the author's machine and is not portable
  Python. Deliberate use is baselined by identity, not
  blessed.
- ``dangling_percent``  the format ends in a bare ``%`` (or
  a modifier with nothing after it).
- ``invalid_format_type``  a literal non-string format
  (``strftime(123)``, ``strptime(s, None)``, bytes), which
  can only raise ``TypeError``.
- ``invalid_call_shape``  a recognised call whose argument
  count can only raise ``TypeError`` (``strftime()``,
  ``strftime(fmt, extra)``, ``datetime.strptime(s)``).

Recognised sites (the denominator, named as such): every
``.strftime(...)``/``.strptime(...)`` attribute call and
bare ``strftime``/``strptime`` imported from ``time``.
Literal formats are judged, including folded concatenation
and same-scope string constants. Counted safe beside the
findings: literal formats using only portable directives
(``%%`` included) and ``time.strptime(s)`` with its
documented default format. Dynamic formats are counted
``dynamic_skipped``, never guessed and never safe; a scan
whose sites are all dynamic is ``unknown``, not clean.
Unknown counted, never guessed: splat arguments, a local
definition shadowing ``strftime``/``strptime`` (a custom
method may accept anything), and parse errors. Unknowns
block a clean verdict; no sites is ``no_sites``, never
clean. Identity is stable across line moves and carries
kind, function and directive only, never the raw format.
Ratchet is tighten-only; a falling total with a new site
is a regression; an unknown scan cannot pass.

Residuals named: a custom receiver whose ``strftime`` is
not datetime-like is judged by name convention unless it
is defined in the same source (then unknown); locale
directives that are portable but locale-dependent
(``%a``, ``%p`` ...) are safe here and judged elsewhere;
``strptime`` formats that parse but match the wrong field
widths are not judged; deliberate platform directives
are still findings -- the ratchet baselines them by
identity.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "invalid_directive",
    "platform_directive",
    "dangling_percent",
    "invalid_format_type",
    "invalid_call_shape",
)

# Documented portable directives (datetime strftime/strptime).
_PORTABLE = frozenset("aAwd bBmyYHIpMSfzZjUWcxXGuV".replace(" ", ""))
# Known C-library extensions: glibc / Windows, not portable.
_PLATFORM = frozenset("ek lPsFDRTvhCgn t".replace(" ", ""))
_MODIFIERS = frozenset("-_0#EO")
_FUNCS = ("strftime", "strptime")


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _directives(fmt, func):
    """Yield (kind, directive) problems in a literal format."""
    problems = []
    seen = set()
    i = 0
    while i < len(fmt):
        if fmt[i] != "%":
            i += 1
            continue
        rest = fmt[i + 1:]
        if not rest:
            problems.append(("dangling_percent", "%"))
            break
        head = rest[0]
        if head == "%":
            i += 2
            continue
        if head == ":":
            # %:z / %::z / %:::z -- glibc strftime extension,
            # a bad directive for strptime.
            j = 0
            while j < len(rest) and rest[j] == ":":
                j += 1
            if j < len(rest) and rest[j] == "z":
                token = "%" + rest[:j + 1]
                kind = "platform_directive" \
                    if func == "strftime" else "invalid_directive"
                if (kind, token) not in seen:
                    seen.add((kind, token))
                    problems.append((kind, token))
                i += 1 + j + 1
                continue
            token = "%:"
            if ("invalid_directive", token) not in seen:
                seen.add(("invalid_directive", token))
                problems.append(("invalid_directive", token))
            i += 2
            continue
        if head in _MODIFIERS or head.isdigit():
            j = 0
            while j < len(rest) and (rest[j] in _MODIFIERS
                                     or rest[j].isdigit()):
                j += 1
            if j >= len(rest):
                problems.append(("dangling_percent",
                                 "%" + rest))
                break
            token = "%" + rest[:j + 1]
            if rest[j] in _PORTABLE or rest[j] in _PLATFORM:
                kind = "platform_directive"
            else:
                kind = "invalid_directive"
            if (kind, token) not in seen:
                seen.add((kind, token))
                problems.append((kind, token))
            i += 1 + j + 1
            continue
        token = "%" + head
        if head in _PORTABLE:
            pass
        elif head in _PLATFORM:
            if ("platform_directive", token) not in seen:
                seen.add(("platform_directive", token))
                problems.append(("platform_directive", token))
        else:
            if ("invalid_directive", token) not in seen:
                seen.add(("invalid_directive", token))
                problems.append(("invalid_directive", token))
        i += 2
    return problems


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "dynamic_skipped": 0}
        self.seen = {}
        self.bare = {}        # local name -> func (from time)
        self.modules = set()  # time/datetime module aliases
        self.shadowed = set()  # locally defined func names

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        self._imports(tree)
        self._block(tree.body, "", {})
        return self

    def _imports(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in ("time", "datetime"):
                        self.modules.add(alias.asname
                                         or alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module == "time":
                    for alias in node.names:
                        if alias.name in _FUNCS:
                            self.bare[alias.asname
                                      or alias.name] = alias.name
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                if node.name in _FUNCS:
                    self.shadowed.add(node.name)

    # -- literal proof -------------------------------------------
    def _literal(self, node, env):
        """(state, value): state in literal/dynamic/bad_type."""
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return "literal", node.value
            return "bad_type", None
        if isinstance(node, ast.BinOp) and \
                isinstance(node.op, ast.Add):
            left = self._literal(node.left, env)
            right = self._literal(node.right, env)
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
            value = env.get(node.id)
            if isinstance(value, str):
                return "literal", value
            return "dynamic", None
        if isinstance(node, (ast.List, ast.Tuple, ast.Set,
                             ast.Dict)):
            return "bad_type", None
        return "dynamic", None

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
                    inner[arg.arg] = None
            self._block(stmt.body, qual + stmt.name + ".", inner)
            env[stmt.name] = None
            return
        if isinstance(stmt, ast.ClassDef):
            for dec in stmt.decorator_list:
                self._expr(dec, qual, env)
            for base in stmt.bases:
                self._expr(base, qual, env)
            self._block(stmt.body, qual + stmt.name + ".",
                        dict(env))
            env[stmt.name] = None
            return
        if isinstance(stmt, ast.If):
            self._expr(stmt.test, qual, env)
            body_env = dict(env)
            self._block(stmt.body, qual, body_env)
            else_env = dict(env)
            self._block(stmt.orelse, qual, else_env)
            for key in set(body_env) | set(else_env):
                if body_env.get(key) != else_env.get(key):
                    env[key] = None
                elif key in body_env:
                    env[key] = body_env[key]
            return
        if isinstance(stmt, ast.Assign) and \
                len(stmt.targets) == 1 and \
                isinstance(stmt.targets[0], ast.Name):
            self._expr(stmt.value, qual, env)
            state, value = self._literal(stmt.value, env)
            env[stmt.targets[0].id] = \
                value if state == "literal" else None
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
        # Any other binding in this statement unproves names.
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store):
                if node.id in env and not isinstance(
                        stmt, ast.Assign):
                    env[node.id] = None

    def _expr(self, node, qual, env):
        if isinstance(node, ast.Lambda):
            inner = dict(env)
            for arg in ast.walk(node.args):
                if isinstance(arg, ast.arg):
                    inner[arg.arg] = None
            self._expr(node.body, qual, inner)
            return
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
                        inner[sub.id] = None
                self._expr(child.iter, qual, inner)
                for cond in child.ifs:
                    self._expr(cond, qual, inner)

    # -- call judgement --------------------------------------------
    def _call(self, node, qual, env):
        func = None
        bare_time = False
        receiver_known = False
        if isinstance(node.func, ast.Attribute) and \
                node.func.attr in _FUNCS:
            func = node.func.attr
            receiver = node.func.value
            if isinstance(receiver, ast.Name) and \
                    receiver.id in self.modules:
                receiver_known = True
            elif isinstance(receiver, ast.Attribute) and \
                    isinstance(receiver.value, ast.Name) and \
                    receiver.value.id in self.modules:
                receiver_known = True
        elif isinstance(node.func, ast.Name) and \
                node.func.id in self.bare:
            func = self.bare[node.func.id]
            bare_time = True
            receiver_known = True
        if func is None:
            return
        self.counts["sites"] += 1
        if func in self.shadowed and not receiver_known:
            self.counts["unknown"] += 1
            return
        if any(isinstance(a, ast.Starred) for a in node.args) \
                or any(k.arg is None for k in node.keywords):
            self.counts["unknown"] += 1
            return
        if node.keywords:
            self._add("invalid_call_shape", qual, node,
                      f"{func}:keyword")
            return
        if func == "strftime":
            if len(node.args) != 1:
                self._add("invalid_call_shape", qual, node,
                          f"{func}:argc{len(node.args)}")
                return
            fmt_node = node.args[0]
        else:  # strptime
            if bare_time and len(node.args) == 1:
                self.counts["safe"] += 1
                return
            if len(node.args) != 2:
                self._add("invalid_call_shape", qual, node,
                          f"{func}:argc{len(node.args)}")
                return
            fmt_node = node.args[1]
        state, value = self._literal(fmt_node, env)
        if state == "dynamic":
            self.counts["dynamic_skipped"] += 1
            return
        if state == "bad_type":
            self._add("invalid_format_type", qual, node, func)
            return
        problems = _directives(value, func)
        if not problems:
            self.counts["safe"] += 1
            return
        for kind, token in problems:
            self._add(kind, qual, node, f"{func}:{token}")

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
    """Scan {path: text}. Returns a verdict dict; never bare-empty."""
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
