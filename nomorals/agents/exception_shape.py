"""Exception-shape ratchet: raises whose shape loses or invents failure.

Pure stdlib over path->text, parse only. Finds raise sites whose form
alone is a defect or destroys diagnostic context:

- ``generic_exception_raise``  ``raise Exception(...)`` / BaseException
  (call or bare class): callers cannot catch it selectively.
- ``bare_raise_outside_except``  bare ``raise`` with no enclosing
  except handler in the same function: RuntimeError at runtime.
- ``raise_from_none``  ``raise New(...) from None`` inside an except
  handler: the original cause is deliberately severed from the chain.
- ``raise_non_exception``  raising a literal, or a locally defined
  class that provably does not inherit Exception: TypeError.
- ``raise_in_finally``  a raise directly in a finally block (not
  nested in an inner try/function): masks any in-flight exception.

Counted safe, never flagged: specific builtin exceptions, locally
defined Exception subclasses (chain resolved in-file), bare raise
inside except, ``raise X from cause``, raising the caught name,
``from None`` outside except (no chain exists to sever), raising a
specific exception class uninstantiated (legal Python).

Unknown counted, never guessed: unproven names/calls/attributes,
shadowed ``Exception``/``BaseException``, local classes with
unresolvable bases, parse errors. Unknowns block a clean verdict.
No raises at all is ``no_raises``, never clean. Identity is stable
across line moves. Ratchet is tighten-only; a falling total with a
new site is a regression; an unknown scan cannot pass.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "generic_exception_raise",
    "bare_raise_outside_except",
    "raise_from_none",
    "raise_non_exception",
    "raise_in_finally",
)

_GENERIC = {"Exception", "BaseException"}
_BUILTIN_EXC = {
    "ArithmeticError", "AssertionError", "AttributeError", "BufferError",
    "EOFError", "FloatingPointError", "GeneratorExit", "ImportError",
    "ModuleNotFoundError", "IndexError", "KeyError", "KeyboardInterrupt",
    "LookupError", "MemoryError", "NameError", "UnboundLocalError",
    "OSError", "IOError", "BlockingIOError", "ChildProcessError",
    "ConnectionError", "BrokenPipeError", "ConnectionAbortedError",
    "ConnectionRefusedError", "ConnectionResetError", "FileExistsError",
    "FileNotFoundError", "InterruptedError", "IsADirectoryError",
    "NotADirectoryError", "PermissionError", "ProcessLookupError",
    "TimeoutError", "ReferenceError", "RuntimeError", "NotImplementedError",
    "RecursionError", "StopIteration", "StopAsyncIteration", "SyntaxError",
    "IndentationError", "TabError", "SystemError", "SystemExit", "TypeError",
    "ValueError", "UnicodeError", "UnicodeDecodeError", "UnicodeEncodeError",
    "UnicodeTranslateError", "ZeroDivisionError", "OverflowError",
    "EnvironmentError", "WindowsError", "VMSError",
}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") or name.endswith("_test.py")


def _bound_names(tree):
    """Names bound at module level (defs/classes/assigns/imports)."""
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        names.add(n.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.Import):
            for a in node.names:
                names.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                names.add(a.asname or a.name)
    return names


class _Scanner(ast.NodeVisitor):
    def __init__(self, path, tree):
        self.path = path
        self.findings = []
        self.counts = {"raises": 0, "safe": 0, "unknown": 0,
                       "bare_in_except": 0, "chained": 0, "specific": 0}
        self.qualname = []
        self.except_depth = 0
        self.finally_depth = 0
        self.inner_try_depth = 0
        self.caught = []
        self.module_shadow = _bound_names(tree) & _GENERIC
        self.scope_shadow = [set(self.module_shadow)]
        self.classes = {}
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                self.classes[node.name] = node
        self._seen = {}

    # -- classification helpers -------------------------------------
    def _class_verdict(self, name, seen=None):
        """'exception' / 'non_exception' / 'unknown' for a local class."""
        seen = seen or set()
        if name in seen or name not in self.classes:
            return "unknown"
        seen.add(name)
        node = self.classes[name]
        if not node.bases:
            return "non_exception"
        verdicts = []
        for base in node.bases:
            if isinstance(base, ast.Name):
                if base.id in _GENERIC or base.id in _BUILTIN_EXC:
                    if base.id in self.module_shadow:
                        verdicts.append("unknown")
                    else:
                        verdicts.append("exception")
                elif base.id in self.classes:
                    verdicts.append(self._class_verdict(base.id, seen))
                elif base.id == "object":
                    verdicts.append("non_exception")
                else:
                    verdicts.append("unknown")
            else:
                verdicts.append("unknown")
        if "exception" in verdicts:
            return "exception"
        if all(v == "non_exception" for v in verdicts):
            return "non_exception"
        return "unknown"

    def _add(self, kind, node):
        expr = ast.dump(node, annotate_fields=True, include_attributes=False)
        qual = ".".join(self.qualname) or "<module>"
        identity = f"{self.path}:{qual}:{kind}:{_digest(expr)}"
        n = self._seen.get(identity, 0)
        self._seen[identity] = n + 1
        if n:
            identity = f"{identity}#{n + 1}"
        self.findings.append({"identity": identity, "kind": kind,
                              "path": self.path, "qualname": qual,
                              "line": getattr(node, "lineno", 0)})

    # -- scope tracking ---------------------------------------------
    def _function(self, node):
        args = node.args
        params = {a.arg for a in list(args.posonlyargs) + list(args.args)
                  + list(args.kwonlyargs)}
        if args.vararg:
            params.add(args.vararg.arg)
        if args.kwarg:
            params.add(args.kwarg.arg)
        shadow = set(self.scope_shadow[-1]) | (params & _GENERIC)
        # local binding of Exception anywhere in the body shadows it
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) \
                    and n.id in _GENERIC:
                shadow.add(n.id)
        saved = (self.except_depth, self.finally_depth,
                 self.inner_try_depth, list(self.caught))
        self.except_depth = self.finally_depth = self.inner_try_depth = 0
        self.caught = []
        self.scope_shadow.append(shadow)
        self.qualname.append(node.name)
        self.generic_visit(node)
        self.qualname.pop()
        self.scope_shadow.pop()
        (self.except_depth, self.finally_depth,
         self.inner_try_depth, self.caught) = saved

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node):
        self.qualname.append(node.name)
        self.generic_visit(node)
        self.qualname.pop()

    def visit_Try(self, node):
        nested = self.finally_depth > 0
        if nested:
            self.inner_try_depth += 1
        for stmt in node.body:
            self.visit(stmt)
        for handler in node.handlers:
            self.except_depth += 1
            if handler.name:
                self.caught.append(handler.name)
            for stmt in handler.body:
                self.visit(stmt)
            if handler.name:
                self.caught.pop()
            self.except_depth -= 1
        for stmt in node.orelse:
            self.visit(stmt)
        if node.finalbody:
            self.finally_depth += 1
            for stmt in node.finalbody:
                self.visit(stmt)
            self.finally_depth -= 1
        if nested:
            self.inner_try_depth -= 1

    visit_TryStar = visit_Try

    # -- the raise itself -------------------------------------------
    def visit_Raise(self, node):
        self.counts["raises"] += 1
        flagged = False
        if self.finally_depth > 0 and self.inner_try_depth == 0:
            self._add("raise_in_finally", node)
            flagged = True
        if node.exc is None:
            if self.except_depth > 0:
                self.counts["bare_in_except"] += 1
                if not flagged:
                    self.counts["safe"] += 1
            else:
                self._add("bare_raise_outside_except", node)
            return
        if node.cause is not None:
            if isinstance(node.cause, ast.Constant) and node.cause.value is None:
                if self.except_depth > 0:
                    self._add("raise_from_none", node)
                    flagged = True
            else:
                self.counts["chained"] += 1
        exc = node.exc
        target = exc.func if isinstance(exc, ast.Call) else exc
        if isinstance(exc, (ast.Constant, ast.List, ast.Dict, ast.Set,
                            ast.Tuple, ast.JoinedStr)):
            self._add("raise_non_exception", node)
            return
        if isinstance(target, ast.Name):
            name = target.id
            if name in self.caught and not isinstance(exc, ast.Call):
                if not flagged:
                    self.counts["safe"] += 1
                return
            if name in _GENERIC:
                if name in self.scope_shadow[-1]:
                    self.counts["unknown"] += 1
                else:
                    self._add("generic_exception_raise", node)
                return
            if name in _BUILTIN_EXC:
                self.counts["specific"] += 1
                if not flagged:
                    self.counts["safe"] += 1
                return
            if name in self.classes:
                verdict = self._class_verdict(name)
                if verdict == "exception":
                    self.counts["specific"] += 1
                    if not flagged:
                        self.counts["safe"] += 1
                elif verdict == "non_exception":
                    self._add("raise_non_exception", node)
                else:
                    self.counts["unknown"] += 1
                return
            self.counts["unknown"] += 1
            return
        # attribute / subscript / other callables: unproven
        self.counts["unknown"] += 1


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
    counts = {"raises": 0, "safe": 0, "unknown": 0, "bare_in_except": 0,
              "chained": 0, "specific": 0, "exempt_tests": 0,
              "excluded": 0, "files": 0}
    used = set()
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
        scanner = _Scanner(path, tree)
        scanner.visit(tree)
        for key, value in scanner.counts.items():
            counts[key] += value
        for finding in scanner.findings:
            if finding["identity"] in excluded:
                counts["excluded"] += 1
                used.add(finding["identity"])
            else:
                findings.append(finding)
    findings.sort(key=lambda f: f["identity"])
    by_kind = {}
    for f in findings:
        by_kind[f["kind"]] = by_kind.get(f["kind"], 0) + 1
    if counts["files"] == 0:
        status = "unknown"
    elif counts["raises"] == 0 and counts["unknown"] == 0:
        status = "no_raises"
    elif findings:
        status = "findings"
    elif counts["unknown"]:
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings, "by_kind": by_kind,
            "counts": counts, "unused_exclusions": sorted(excluded - used)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a regression,
    even when the total falls. Unknown scans cannot pass."""
    if not isinstance(result, dict) or "findings" not in result \
            or isinstance(baseline, str) or not all(
                isinstance(b, str) for b in baseline):
        return {"status": "bad_input", "new": [], "stale": []}
    if result.get("status") in ("unknown", "bad_input", "no_sources",
                                "no_raises"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live), "baseline": len(base)}
