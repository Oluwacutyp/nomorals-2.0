"""Debug-output ratchet: production print/debugger sites bypassing logging.

Devon is long-running and multi-audience, and ``core/logging_setup.py``
exists precisely so log lines are structured and redacted.  A bare
``print`` (or ``pprint``, ``sys.stdout.write``) in production code writes
straight to the process stdout: unredacted, unstructured, and able to
carry one audience's data into an operator log nobody audited.  A leftover
``breakpoint()`` / ``pdb.set_trace()`` is worse: it drops a live process
into an interactive debugger and hangs the turn.

No existing organ finds these sites: ruff's select list (E/F/W/I/B/UP/SIM)
has no T20 print family and no debugger family, the security audit
patterns carry no print/pdb rule, and error_scan covers except shapes.
This module is the pure slice: it scans path->text mappings, names every
site by kind, and ratchets them by identity so a new site regresses even
when the total falls.

Legitimate surfaces are counted, never silently dropped: CLI paths
(``cmdline``/``cli``/``scripts`` parts, ``*_cli.py``) print to the user on
purpose, ``if __name__ == "__main__":`` bodies are entry points, test
files are exempt unless opted in, ``print(..., file=<buffer>)`` is a
redirect, and a shadowed ``print`` is somebody else's function.  A
debugger site is flagged even on a CLI surface: it hangs automation
wherever it lives.  Unknown receivers are never guessed.
"""

from __future__ import annotations

import ast
import fnmatch
from datetime import date

__all__ = ["scan_debug_output", "check_ratchet", "validate_baseline_transition"]

_CLI_PARTS = {"cmdline", "cli", "scripts"}
_DEBUGGER_KINDS = {"breakpoint_call", "pdb_call"}
_STALE_DAYS = 90


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") or name.endswith("_test.py")


def _is_cli_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return bool(_CLI_PARTS & set(parts[:-1])) or name == "cli.py" or name.endswith("_cli.py")


def _excluded(path, exclusions):
    for pattern in exclusions:
        if pattern.endswith("/") and path.startswith(pattern):
            return pattern
        if path == pattern or fnmatch.fnmatch(path, pattern):
            return pattern
    return None


def _bad(field, detail):
    return {"verdict": "bad_input", "field": field, "detail": detail, "sites": []}


def _is_main_guard(test):
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], ast.Eq):
        return False
    sides = [test.left, test.comparators[0]]
    names = [s.id for s in sides if isinstance(s, ast.Name)]
    consts = [s.value for s in sides if isinstance(s, ast.Constant)]
    return names == ["__name__"] and consts == ["__main__"]


class _Scanner(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.cli = _is_cli_path(path)
        self.sites = []
        self.counts = {
            "cli_surface": 0, "main_guard": 0, "redirected": 0,
            "shadowed": 0, "unknown_receiver": 0, "unknown_kwargs": 0,
            "calls_seen": 0,
        }
        self.unknown = []
        self._qual = []
        self._scopes = [set()]       # bound names per scope
        self._aliases = {}           # local name -> canonical dotted name
        self._ordinals = {}
        self._main_guard_depth = 0

    # -- scope bookkeeping -------------------------------------------------
    def _bound(self, name):
        return any(name in scope for scope in self._scopes)

    def _collect_bindings(self, node):
        # Bindings of this scope only: nested function/class bodies are
        # their own scopes, so their locals must not shadow outer names.
        bound = set()
        stack = list(ast.iter_child_nodes(node))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bound.update(a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs)
            if node.args.vararg:
                bound.add(node.args.vararg.arg)
            if node.args.kwarg:
                bound.add(node.args.kwarg.arg)
        while stack:
            child = stack.pop()
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bound.add(child.name)
                continue
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                bound.add(child.id)
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                for alias in child.names:
                    bound.add(alias.asname or alias.name.split(".")[0])
            stack.extend(ast.iter_child_nodes(child))
        return bound

    def visit_Import(self, node):
        for alias in node.names:
            local = alias.asname or alias.name.split(".")[0]
            self._aliases[local] = alias.name if alias.asname else local
            self._scopes[-1].add(local)

    def visit_ImportFrom(self, node):
        if node.module:
            for alias in node.names:
                local = alias.asname or alias.name
                self._aliases[local] = f"{node.module}.{alias.name}"
                self._scopes[-1].add(local)

    def _visit_function(self, node):
        self._qual.append(node.name)
        self._scopes.append(self._collect_bindings(node))
        for child in node.body:
            self.visit(child)
        for decorator in node.decorator_list:
            self.visit(decorator)
        self._scopes.pop()
        self._qual.pop()

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function

    def visit_ClassDef(self, node):
        self._qual.append(node.name)
        self._scopes.append(self._collect_bindings(node))
        for child in node.body:
            self.visit(child)
        self._scopes.pop()
        self._qual.pop()

    def visit_If(self, node):
        if _is_main_guard(node.test):
            self._main_guard_depth += 1
            for child in node.body:
                self.visit(child)
            self._main_guard_depth -= 1
            for child in node.orelse:
                self.visit(child)
        else:
            self.generic_visit(node)

    # -- call classification ------------------------------------------------
    def _resolve(self, func):
        """Canonical dotted name for a call target, or None if unknown."""
        parts = []
        node = func
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None, None
        root = node.id
        parts.reverse()
        if root in self._aliases:
            base = self._aliases[root]
            return ".".join([base] + parts), root
        return ".".join([root] + parts), root

    def _record(self, kind, node, detail):
        if self._main_guard_depth and kind not in _DEBUGGER_KINDS:
            self.counts["main_guard"] += 1
            return
        if self.cli and kind not in _DEBUGGER_KINDS:
            self.counts["cli_surface"] += 1
            return
        qual = ".".join(self._qual) or "<module>"
        key = (qual, kind)
        self._ordinals[key] = self._ordinals.get(key, 0) + 1
        identity = f"{self.path}:{qual}:{kind}#{self._ordinals[key]}"
        self.sites.append({
            "identity": identity, "path": self.path, "qualname": qual,
            "kind": kind, "line": node.lineno, "detail": detail,
        })

    def visit_Call(self, node):
        self.counts["calls_seen"] += 1
        canonical, root = self._resolve(node.func)
        if canonical is not None:
            head = canonical.split(".")[0]
            imported = root in self._aliases
            # A locally bound name that is not an import alias shadows the
            # builtin/module: somebody else's function, counted not flagged.
            shadowed = (
                not imported and self._bound(root)
                and canonical.split(".")[0] in {"print", "breakpoint", "pprint", "pdb", "sys", "builtins", "ipdb"}
            )
            if shadowed:
                self.counts["shadowed"] += 1
                self.generic_visit(node)
                return
            kind = detail = None
            if canonical in {"print", "builtins.print"}:
                kind, detail = "print_call", "print"
                for kw in node.keywords:
                    if kw.arg == "file":
                        target, _ = self._resolve(kw.value)
                        if target in {"sys.stdout", "sys.stderr"}:
                            detail = f"print(file={target})"
                        else:
                            self.counts["redirected"] += 1
                            kind = None
                    elif kw.arg is None:
                        self.counts["unknown_kwargs"] += 1
                        self.unknown.append(f"{self.path}:{node.lineno} print(**kwargs) may redirect")
                        kind = None
            elif canonical in {"pprint.pprint", "pprint.pp"}:
                kind, detail = "pprint_call", canonical
            elif canonical in {"breakpoint", "builtins.breakpoint"}:
                kind, detail = "breakpoint_call", "breakpoint()"
            elif canonical in {"pdb.set_trace", "pdb.post_mortem", "ipdb.set_trace", "ipdb.post_mortem"}:
                kind, detail = "pdb_call", canonical
            elif canonical in {"sys.stdout.write", "sys.stdout.writelines"}:
                kind, detail = "stdout_write", canonical
            elif canonical in {"sys.stderr.write", "sys.stderr.writelines"}:
                kind, detail = "stderr_write", canonical
            if kind:
                self._record(kind, node, detail)
            elif isinstance(node.func, ast.Attribute) and node.func.attr in {"print", "write", "set_trace"}:
                self.counts["unknown_receiver"] += 1
        self.generic_visit(node)


def scan_debug_output(sources, exclusions=(), include_test_files=False):
    """Scan path->text sources for production debug-output sites."""
    if not isinstance(sources, dict):
        return _bad("sources", "sources must be a path->text mapping")
    if not isinstance(exclusions, (list, tuple)) or not all(
        isinstance(e, str) and e for e in exclusions
    ):
        return _bad("exclusions", "exclusions must be non-empty strings")
    if not isinstance(include_test_files, bool):
        return _bad("include_test_files", "include_test_files must be a bool")
    for path, text in sources.items():
        if not isinstance(path, str) or not path:
            return _bad("sources", "every path must be a non-empty string")
        if not isinstance(text, str):
            return _bad("sources", f"text for {path} must be a string")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "detail": "nothing scanned is never clean"}

    sites, unknown, parse_errors = [], [], []
    counts = {"files_scanned": 0, "test_exempt": 0, "excluded_files": 0}
    used_exclusions = set()
    for path in sorted(sources):
        pattern = _excluded(path, exclusions)
        if pattern:
            counts["excluded_files"] += 1
            used_exclusions.add(pattern)
            continue
        if _is_test_path(path) and not include_test_files:
            counts["test_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append(f"{path}: {exc.msg} line {exc.lineno}")
            continue
        scanner = _Scanner(path)
        scanner._scopes[0] = scanner._collect_bindings(tree)
        # Import aliases are bindings too, but resolved, not shadowed:
        # pre-register them so _bound() does not misclassify.
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                scanner.visit(node)
        scanner.visit(tree)
        counts["files_scanned"] += 1
        for key, value in scanner.counts.items():
            counts[key] = counts.get(key, 0) + value
        sites.extend(scanner.sites)
        unknown.extend(scanner.unknown)

    unused = [e for e in exclusions if e not in used_exclusions]
    by_kind = {}
    for site in sites:
        by_kind[site["kind"]] = by_kind.get(site["kind"], 0) + 1
    if parse_errors or unknown:
        verdict = "unknown"
    elif counts["files_scanned"] == 0:
        verdict = "unknown"
    elif sites:
        verdict = "debug_output_found"
    else:
        verdict = "clean"
    return {
        "verdict": verdict,
        "sites": sites,
        "by_kind": by_kind,
        "counts": counts,
        "denominator": (
            f"{counts['files_scanned']} files scanned, "
            f"{counts.get('calls_seen', 0)} calls seen, "
            f"{counts['test_exempt']} test-exempt, "
            f"{counts['excluded_files']} excluded"
        ),
        "exclusions": list(exclusions),
        "unused_exclusions": unused,
        "parse_errors": parse_errors,
        "unknown": unknown,
    }


def _baseline_sites(baseline):
    if not isinstance(baseline, dict):
        return None
    sites = baseline.get("sites")
    if isinstance(sites, dict):
        return set(sites)
    if isinstance(sites, (list, tuple)) and all(isinstance(s, str) for s in sites):
        return set(sites)
    return None


def check_ratchet(scan, baseline, today=None):
    """New site regresses even when the total falls; unknown never passes."""
    if not isinstance(scan, dict) or "verdict" not in scan:
        return _bad("scan", "scan must be a scan_debug_output result")
    known = _baseline_sites(baseline)
    if known is None:
        return _bad("baseline", "baseline needs a sites list or mapping")
    if scan["verdict"] in {"bad_input", "no_sources", "unknown"}:
        return {"verdict": "unknown", "detail": f"scan verdict {scan['verdict']} cannot ratchet",
                "new_sites": [], "removed_sites": []}
    current = {s["identity"] for s in scan["sites"]}
    new_sites = sorted(current - known)
    removed = sorted(known - current)
    widened = sorted(set(scan.get("exclusions", [])) - set(baseline.get("exclusions", [])))
    notes = []
    recorded = baseline.get("recorded_at")
    if recorded:
        try:
            recorded_date = date.fromisoformat(str(recorded))
            today_date = date.fromisoformat(today) if today else date.today()
            age = (today_date - recorded_date).days
            if age < 0:
                notes.append(f"future_baseline recorded_at {recorded}")
            elif age > _STALE_DAYS:
                notes.append(f"stale_baseline recorded_at {recorded} age {age}d")
        except ValueError:
            notes.append(f"invalid recorded_at {recorded!r}")
    if new_sites or widened:
        verdict = "regression"
    elif notes:
        verdict = "stale_baseline"
    else:
        verdict = "ok"
    return {"verdict": verdict, "new_sites": new_sites, "removed_sites": removed,
            "exclusion_widening": widened, "notes": notes,
            "total": len(current), "baseline_total": len(known)}


def validate_baseline_transition(old, new):
    """Tighten-only: no blessing new sites, no widening, no time travel."""
    old_sites, new_sites = _baseline_sites(old), _baseline_sites(new)
    if old_sites is None or new_sites is None:
        return _bad("baseline", "both baselines need a sites list or mapping")
    problems = []
    blessed = sorted(new_sites - old_sites)
    if blessed:
        problems.append(f"blesses new sites: {blessed}")
    widened = sorted(set(new.get("exclusions", [])) - set(old.get("exclusions", [])))
    if widened:
        problems.append(f"widens exclusions: {widened}")
    old_rec, new_rec = old.get("recorded_at"), new.get("recorded_at")
    if old_rec and new_rec and str(new_rec) < str(old_rec):
        problems.append(f"recorded_at moves backwards {old_rec} -> {new_rec}")
    return {"verdict": "refused" if problems else "ok", "problems": problems,
            "removed_sites": sorted(old_sites - new_sites)}
