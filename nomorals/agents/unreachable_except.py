"""Unreachable-except ratchet: handlers shadowed by earlier clauses.

Pure stdlib over path->text, parse only. In a multi-handler
``try``, clauses are tried in order, so a later clause whose
every type is already caught by an earlier clause can never
run -- the specific recovery the author wrote is dead code and
the broad clause silently owns the case:

- ``duplicate_handler``        ``except ValueError`` after an
  identical earlier ``except ValueError`` (plain-name spelling).
- ``shadowed_handler``         every type in the later clause
  is a subclass-or-equal of some earlier clause's type, e.g.
  ``except Exception`` then ``except ValueError``, or
  ``except OSError`` then ``except FileNotFoundError``.
- ``partially_shadowed_handler`` some tuple members are dead
  (``except (ValueError, KeyError)`` after ``except
  LookupError`` kills only ``KeyError``); the dead members are
  named in the detail, the clause itself still runs.

Subclass proof is structural, never guessed: the builtin
exception hierarchy (including aliases ``IOError`` /
``EnvironmentError`` for ``OSError`` and ``builtins.`` spelling),
plus classes defined in the same source whose bases are
themselves provable. An earlier bare ``except:`` or
``except BaseException`` covers everything, including types
this organ cannot resolve. ``except*`` (exception groups)
follows the same order: a fully covered later clause receives
an empty subgroup and never runs.

Counted safe: the first clause of a try (always reachable in
principle), specific-before-broad ordering, and sibling types
(``ValueError`` after ``KeyError``). Unknown counted, never
guessed: a later clause whose type cannot be proven (custom
imported class, attribute spelling, dynamic type expression,
a builtin name shadowed by assignment/import/class in the
source, a local class with unprovable bases or redefined)
when an earlier clause might cover it, an earlier unprovable
clause that might be an alias of a broad type, and parse
errors. Unknowns block a clean verdict. The denominator is
handler clauses in multi-handler ``try`` statements, named as
such; single-handler tries are not sites. No sites at all is
``no_sites``, never clean. Identity is stable across line
moves. Ratchet is tighten-only; a falling total with a new
site is a regression; an unknown scan cannot pass.

Residuals named: redundancy *inside* one tuple
(``except (Exception, ValueError)``) is owned by error_scan
E105 and is not claimed here; cross-module class hierarchies
need import tracking (slice 2) and are unknown here; a handler
for a type the try body can never raise is a different organ.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "duplicate_handler",
    "shadowed_handler",
    "partially_shadowed_handler",
)

# Builtin exception hierarchy: name -> direct bases.
_BUILTIN_BASES = {
    "BaseException": (),
    "Exception": ("BaseException",),
    "KeyboardInterrupt": ("BaseException",),
    "SystemExit": ("BaseException",),
    "GeneratorExit": ("BaseException",),
    "ArithmeticError": ("Exception",),
    "FloatingPointError": ("ArithmeticError",),
    "OverflowError": ("ArithmeticError",),
    "ZeroDivisionError": ("ArithmeticError",),
    "AssertionError": ("Exception",),
    "AttributeError": ("Exception",),
    "BufferError": ("Exception",),
    "EOFError": ("Exception",),
    "ImportError": ("Exception",),
    "ModuleNotFoundError": ("ImportError",),
    "LookupError": ("Exception",),
    "IndexError": ("LookupError",),
    "KeyError": ("LookupError",),
    "MemoryError": ("Exception",),
    "NameError": ("Exception",),
    "UnboundLocalError": ("NameError",),
    "OSError": ("Exception",),
    "BlockingIOError": ("OSError",),
    "ChildProcessError": ("OSError",),
    "ConnectionError": ("OSError",),
    "BrokenPipeError": ("ConnectionError",),
    "ConnectionAbortedError": ("ConnectionError",),
    "ConnectionRefusedError": ("ConnectionError",),
    "ConnectionResetError": ("ConnectionError",),
    "FileExistsError": ("OSError",),
    "FileNotFoundError": ("OSError",),
    "InterruptedError": ("OSError",),
    "IsADirectoryError": ("OSError",),
    "NotADirectoryError": ("OSError",),
    "PermissionError": ("OSError",),
    "ProcessLookupError": ("OSError",),
    "TimeoutError": ("OSError",),
    "ReferenceError": ("Exception",),
    "RuntimeError": ("Exception",),
    "NotImplementedError": ("RuntimeError",),
    "RecursionError": ("RuntimeError",),
    "StopAsyncIteration": ("Exception",),
    "StopIteration": ("Exception",),
    "SyntaxError": ("Exception",),
    "IndentationError": ("SyntaxError",),
    "TabError": ("IndentationError",),
    "SystemError": ("Exception",),
    "TypeError": ("Exception",),
    "ValueError": ("Exception",),
    "UnicodeError": ("ValueError",),
    "UnicodeDecodeError": ("UnicodeError",),
    "UnicodeEncodeError": ("UnicodeError",),
    "UnicodeTranslateError": ("UnicodeError",),
    "Warning": ("Exception",),
    "DeprecationWarning": ("Warning",),
    "PendingDeprecationWarning": ("Warning",),
    "RuntimeWarning": ("Warning",),
    "SyntaxWarning": ("Warning",),
    "UserWarning": ("Warning",),
    "FutureWarning": ("Warning",),
    "ImportWarning": ("Warning",),
    "UnicodeWarning": ("Warning",),
    "BytesWarning": ("Warning",),
    "ResourceWarning": ("Warning",),
    "EncodingWarning": ("Warning",),
    "ExceptionGroup": ("Exception",),
    "BaseExceptionGroup": ("BaseException",),
}
_ALIASES = {"IOError": "OSError", "EnvironmentError": "OSError"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


class _Resolver:
    """Provable exception types in one source file."""

    def __init__(self, tree):
        self.local = {}       # class name -> tuple of base names
        self.shadowed = set()  # builtin names rebound in source
        self._collect(tree)

    def _collect(self, tree):
        defined = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases = []
                ok = True
                for base in node.bases:
                    name = _dotted(base)
                    if not name:
                        ok = False
                        break
                    bases.append(name)
                if node.name in defined:
                    defined[node.name] = None  # redefined: unprovable
                else:
                    defined[node.name] = tuple(bases) if ok else None
                if node.name in _BUILTIN_BASES or node.name in _ALIASES:
                    self.shadowed.add(node.name)
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if node.module == "builtins" and not alias.asname:
                        continue
                    if bound in _BUILTIN_BASES or bound in _ALIASES:
                        self.shadowed.add(bound)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    if bound in _BUILTIN_BASES or bound in _ALIASES:
                        self.shadowed.add(bound)
            elif isinstance(node, (ast.Assign, ast.AnnAssign,
                                   ast.AugAssign, ast.For,
                                   ast.AsyncFor, ast.comprehension)):
                targets = []
                if isinstance(node, ast.Assign):
                    targets = node.targets
                elif hasattr(node, "target"):
                    targets = [node.target]
                for target in targets:
                    for sub in ast.walk(target):
                        if isinstance(sub, ast.Name) and (
                                sub.id in _BUILTIN_BASES
                                or sub.id in _ALIASES):
                            self.shadowed.add(sub.id)
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                args = node.args
                params = (args.posonlyargs + args.args
                          + args.kwonlyargs)
                for param in params:
                    if param.arg in _BUILTIN_BASES \
                            or param.arg in _ALIASES:
                        self.shadowed.add(param.arg)
        for name, bases in defined.items():
            if bases is not None and name not in self.shadowed:
                self.local[name] = bases
            elif bases is not None:
                # A local class reusing a builtin name: its own
                # hierarchy is still provable under that name.
                self.local[name] = bases

    def canonical(self, dotted):
        """Canonical provable name for a spelling, else None."""
        if not dotted:
            return None
        if dotted.startswith("builtins."):
            name = dotted[len("builtins."):]
            if "." in name or "builtins" in self.shadowed:
                return None
            dotted = name
        if "." in dotted:
            return None  # attribute spelling: module unknown
        if dotted in self.local:
            return dotted
        if dotted in self.shadowed:
            return None
        if dotted in _ALIASES:
            return _ALIASES[dotted]
        if dotted in _BUILTIN_BASES:
            return dotted
        return None

    def ancestors(self, name, seen=None):
        """All provable ancestors incl. self, or None if any
        step is unprovable."""
        if seen is None:
            seen = set()
        if name in seen:
            return set()
        seen.add(name)
        if name in self.local and name not in _BUILTIN_BASES:
            bases = self.local[name]
            if not bases:
                return None  # implicit object: not an exception?
            out = {name}
            for base in bases:
                canon = self.canonical(base)
                if canon is None:
                    return None
                sub = self.ancestors(canon, seen)
                if sub is None:
                    return None
                out |= sub
            return out
        if name in _BUILTIN_BASES:
            out = {name}
            for base in _BUILTIN_BASES[name]:
                out |= self.ancestors(base, seen)
            return out
        if name in self.local:  # builtin-named local class
            bases = self.local[name]
            if not bases:
                return None
            out = {name}
            for base in bases:
                canon = self.canonical(base)
                if canon is None or canon == name:
                    return None
                sub = self.ancestors(canon, seen)
                if sub is None:
                    return None
                out |= sub
            return out
        return None


class _Scanner:
    def __init__(self, path, tree):
        self.path = path
        self.tree = tree
        self.resolver = _Resolver(tree)
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0}
        self.seen = {}

    def run(self):
        self._walk(self.tree, qual="")
        return self

    def _walk(self, node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                self._walk(child, qual + child.name + ".")
            elif isinstance(child, (ast.FunctionDef,
                                    ast.AsyncFunctionDef)):
                self._walk(child, qual + child.name + ".")
            else:
                if isinstance(child, (ast.Try, ast.TryStar)) \
                        and len(child.handlers) >= 2:
                    self._check_try(child, qual)
                self._walk(child, qual)

    def _handler_types(self, handler):
        """(spellings, canonical-or-None list, covers_all)."""
        if handler.type is None:
            return (["<bare>"], ["BaseException"], True)
        elts = handler.type.elts if isinstance(
            handler.type, ast.Tuple) else [handler.type]
        spellings = []
        canons = []
        for elt in elts:
            dotted = _dotted(elt)
            spellings.append(dotted or "<dynamic>")
            canons.append(self.resolver.canonical(dotted))
        covers_all = any(c == "BaseException" for c in canons)
        return (spellings, canons, covers_all)

    def _check_try(self, node, qual):
        earlier = []  # (spellings, canons, covers_all)
        for index, handler in enumerate(node.handlers):
            self.counts["sites"] += 1
            spellings, canons, covers_all = \
                self._handler_types(handler)
            if index == 0:
                self.counts["safe"] += 1
                earlier.append((spellings, canons, covers_all))
                continue
            self._check_handler(handler, qual, spellings, canons,
                                earlier)
            earlier.append((spellings, canons, covers_all))

    def _check_handler(self, handler, qual, spellings, canons,
                       earlier):
        if any(covers for _, _, covers in earlier):
            self._add("shadowed_handler", qual, handler,
                      "+".join(spellings) + "<=BaseException")
            return
        # Exact duplicate of an earlier plain-name clause.
        for prev_spellings, _, _ in earlier:
            if spellings == prev_spellings and all(
                    "." not in s and s != "<dynamic>"
                    for s in spellings):
                self._add("duplicate_handler", qual, handler,
                          "+".join(spellings))
                return
        earlier_canons = [c for _, cs, _ in earlier
                          for c in cs if c is not None]
        earlier_unknown = any(c is None for _, cs, _ in earlier
                              for c in cs)
        dead = []
        alive = []
        unknown_members = []
        for spelling, canon in zip(spellings, canons):
            if canon is None:
                unknown_members.append(spelling)
                continue
            ancestors = self.resolver.ancestors(canon)
            if ancestors is None:
                unknown_members.append(spelling)
                continue
            covering = [e for e in earlier_canons
                        if e in ancestors]
            if covering:
                dead.append(f"{spelling}<={covering[0]}")
            else:
                alive.append(spelling)
        if dead and not alive and not unknown_members:
            self._add("shadowed_handler", qual, handler,
                      ",".join(dead))
        elif dead:
            detail = ",".join(dead)
            if unknown_members:
                detail += "|unknown:" + "+".join(unknown_members)
            self._add("partially_shadowed_handler", qual, handler,
                      detail)
        elif unknown_members or earlier_unknown:
            # Might be covered; never guessed either way.
            self.counts["unknown"] += 1
        else:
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
            "stale": stale, "live": len(live),
            "baseline": len(base)}
