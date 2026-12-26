"""Unspecified-encoding ratchet (coding workshop 18).

Devon runs on Windows boxes where the locale encoding is cp1252
(the console crash pinned in ``tests/test_windows_console_encoding.py``
fixed stdout/stderr and help text).  File IO is the other half of
that failure: ``open(path)``, ``Path.read_text()`` and
``subprocess.run(..., text=True)`` without an explicit ``encoding=``
decode with the locale encoding, so the same code reads UTF-8 on
the Linux box and mojibake -- or ``UnicodeDecodeError`` -- on the
Windows box.  Nothing in the tree finds those sites: ruff select is
E/F/W/I/B/UP/SIM (no PLW1514 unspecified-encoding family),
``security/audit_repo.py`` insecure patterns cover SQL/eval/shell/
yaml/pickle/TLS/CORS/debug/weak-hash, and the clock inventory in
``core/clock.py`` already owns wall-vs-monotonic duration sites.

This organ statically finds text-IO call sites with a missing or
``None`` encoding and ratchets them: a new site regresses even when
the total falls.  Binary modes are exempt and counted, never
flagged.  A non-literal mode or a ``**kwargs`` that may carry the
encoding is ``unknown`` named, never guessed clean.  ``errors=``
alone does not fix the locale and is still flagged.  Pure stdlib
over path->text mappings; no wiring, no census move.
"""

from __future__ import annotations

import ast
import fnmatch
from typing import Any

__all__ = ["scan_encoding", "check_ratchet", "validate_baseline_transition"]

_SUBPROCESS_FUNCS = {"run", "Popen", "check_output", "call", "check_call"}
_STALE_AFTER_S = 180 * 24 * 3600


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"verdict": "bad_input", "field": field, "detail": detail,
            "sites": [], "unknown_sites": []}


def _is_excluded(path: str, patterns: list[str]) -> str | None:
    for pat in patterns:
        if pat.endswith("/") and path.startswith(pat):
            return pat
        if fnmatch.fnmatch(path, pat):
            return pat
    return None


def _literal_str(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _kw(call: ast.Call, name: str) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def _has_kwargs(call: ast.Call) -> bool:
    return any(kw.arg is None for kw in call.keywords)


def _encoding_state(call: ast.Call, positional_index: int | None) -> str:
    """explicit / none / missing / kwargs_unknown."""
    node = _kw(call, "encoding")
    if node is None and positional_index is not None \
            and len(call.args) > positional_index:
        node = call.args[positional_index]
    if node is not None:
        if isinstance(node, ast.Constant) and node.value is None:
            return "none"
        return "explicit"
    if _has_kwargs(call):
        return "kwargs_unknown"
    return "missing"


class _Scanner(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.qualname: list[str] = []
        self.sites: list[dict[str, Any]] = []
        self.unknown: list[dict[str, Any]] = []
        self.examined = 0
        self.explicit = 0
        self.binary_exempt = 0
        self.shadowed_skipped = 0
        self.io_aliases = {"io"}
        self.codecs_aliases = {"codecs"}
        self.subprocess_aliases = {"subprocess"}
        self._ordinals: dict[tuple[str, str], int] = {}
        self._shadow_stack: list[set[str]] = [set()]

    # -- scope tracking -------------------------------------------------
    def _qual(self) -> str:
        return ".".join(self.qualname) if self.qualname else "<module>"

    def visit_Module(self, node: ast.Module) -> None:
        for stmt in node.body:
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    root = alias.name.split(".")[0]
                    if root == "io":
                        self.io_aliases.add(alias.asname or "io")
                    elif root == "codecs":
                        self.codecs_aliases.add(alias.asname or "codecs")
                    elif root == "subprocess":
                        self.subprocess_aliases.add(alias.asname or "subprocess")
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and stmt.name == "open":
                self._shadow_stack[0].add("open")
            elif isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    if isinstance(target, ast.Name) and target.id == "open":
                        self._shadow_stack[0].add("open")
        self.generic_visit(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        shadowed: set[str] = set()
        args = node.args
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
            if arg.arg == "open":
                shadowed.add("open")
        if args.vararg and args.vararg.arg == "open":
            shadowed.add("open")
        if args.kwarg and args.kwarg.arg == "open":
            shadowed.add("open")
        for stmt in ast.walk(node):
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and stmt is not node and stmt.name == "open":
                shadowed.add("open")
        self.qualname.append(node.name)
        self._shadow_stack.append(shadowed)
        for stmt in node.body:
            self.visit(stmt)
        self._shadow_stack.pop()
        self.qualname.pop()

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.qualname.append(node.name)
        for stmt in node.body:
            self.visit(stmt)
        self.qualname.pop()

    def _open_shadowed(self) -> bool:
        return any("open" in scope for scope in self._shadow_stack)

    # -- site recording -------------------------------------------------
    def _record(self, kind: str, reason: str, lineno: int,
                unknown: bool = False) -> None:
        qual = self._qual()
        key = (qual, kind)
        ordinal = self._ordinals.get(key, 0)
        self._ordinals[key] = ordinal + 1
        site = {
            "id": f"{self.path}:{qual}:{kind}#{ordinal}",
            "path": self.path, "qualname": qual, "kind": kind,
            "reason": reason, "line": lineno,
        }
        (self.unknown if unknown else self.sites).append(site)

    def _classify_open(self, call: ast.Call, kind: str,
                       encoding_pos: int) -> None:
        self.examined += 1
        mode_node = _kw(call, "mode")
        if mode_node is None and len(call.args) > 1:
            mode_node = call.args[1]
        mode = _literal_str(mode_node) if mode_node is not None else "r"
        state = _encoding_state(call, encoding_pos)
        if mode is not None and "b" in mode:
            self.binary_exempt += 1
            return
        if state == "explicit":
            self.explicit += 1
            return
        if mode is None:
            self._record(kind, "mode_not_literal_may_be_binary",
                         call.lineno, unknown=True)
            return
        if state == "kwargs_unknown":
            self._record(kind, "kwargs_may_carry_encoding",
                         call.lineno, unknown=True)
            return
        self._record(kind, "encoding_none_locale" if state == "none"
                     else "missing_encoding_locale", call.lineno)

    def _classify_text_method(self, call: ast.Call, kind: str,
                              encoding_pos: int) -> None:
        self.examined += 1
        state = _encoding_state(call, encoding_pos)
        if state == "explicit":
            self.explicit += 1
        elif state == "kwargs_unknown":
            self._record(kind, "kwargs_may_carry_encoding",
                         call.lineno, unknown=True)
        else:
            self._record(kind, "encoding_none_locale" if state == "none"
                         else "missing_encoding_locale", call.lineno)

    def _classify_subprocess(self, call: ast.Call) -> None:
        text_node = _kw(call, "text")
        if text_node is None:
            text_node = _kw(call, "universal_newlines")
        if text_node is None:
            return  # binary pipes: not a text site, not examined
        self.examined += 1
        state = _encoding_state(call, None)
        if state == "explicit":
            self.explicit += 1
            return
        if isinstance(text_node, ast.Constant) and text_node.value is True:
            if state == "kwargs_unknown":
                self._record("subprocess_text", "kwargs_may_carry_encoding",
                             call.lineno, unknown=True)
            else:
                self._record("subprocess_text",
                             "encoding_none_locale" if state == "none"
                             else "missing_encoding_locale", call.lineno)
        elif isinstance(text_node, ast.Constant) and not text_node.value:
            self.binary_exempt += 1
        else:
            self._record("subprocess_text", "text_flag_not_literal",
                         call.lineno, unknown=True)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name) and func.id == "open":
            if self._open_shadowed():
                self.shadowed_skipped += 1
            else:
                self._classify_open(node, "open", 3)
        elif isinstance(func, ast.Attribute):
            receiver = func.value
            root = receiver.id if isinstance(receiver, ast.Name) else None
            if root in self.io_aliases and func.attr == "open":
                self._classify_open(node, "io_open", 3)
            elif root in self.codecs_aliases and func.attr == "open":
                self._classify_open(node, "codecs_open", 2)
            elif root in self.subprocess_aliases \
                    and func.attr in _SUBPROCESS_FUNCS:
                self._classify_subprocess(node)
            elif func.attr == "read_text":
                self._classify_text_method(node, "read_text", 0)
            elif func.attr == "write_text":
                self._classify_text_method(node, "write_text", 1)
            # other .open receivers are not guessed (av.open, zipfile...)
        self.generic_visit(node)


def scan_encoding(sources: Any, exclusions: Any = None) -> dict[str, Any]:
    """Scan path->text sources for unspecified-encoding text IO."""
    if not isinstance(sources, dict):
        return _bad("sources", "sources must be a path->text mapping")
    if exclusions is None:
        patterns: list[str] = []
    elif isinstance(exclusions, (list, tuple)) and all(
            isinstance(p, str) and p for p in exclusions):
        patterns = list(exclusions)
    else:
        return _bad("exclusions",
                    "exclusions must be a list of non-empty patterns, "
                    "not a bare string")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "unknown_sites": [],
                "files_scanned": 0, "examined": 0}
    for path, text in sources.items():
        if not isinstance(path, str) or not path:
            return _bad("sources", "every path must be a non-empty string")
        if not isinstance(text, str):
            return _bad("sources", f"text for {path} must be a string")

    sites: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    parse_errors: list[str] = []
    examined = explicit = binary = shadowed = 0
    excluded_files = 0
    used_patterns: set[str] = set()
    scanned = 0
    for path in sorted(sources):
        pat = _is_excluded(path, patterns)
        if pat is not None:
            excluded_files += 1
            used_patterns.add(pat)
            continue
        scanned += 1
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            parse_errors.append(path)
            continue
        scanner = _Scanner(path)
        scanner.visit(tree)
        sites.extend(scanner.sites)
        unknown.extend(scanner.unknown)
        examined += scanner.examined
        explicit += scanner.explicit
        binary += scanner.binary_exempt
        shadowed += scanner.shadowed_skipped

    if scanned == 0:
        verdict = "unknown"
    elif parse_errors:
        verdict = "unknown"
    elif sites:
        verdict = "encoding_found"
    elif unknown:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {
        "verdict": verdict,
        "sites": sites,
        "unknown_sites": unknown,
        "parse_errors": parse_errors,
        "files_scanned": scanned,
        "files_excluded": excluded_files,
        "unused_exclusions": [p for p in patterns if p not in used_patterns],
        "exclusions": patterns,
        "examined": examined,
        "explicit_encoding": explicit,
        "binary_exempt": binary,
        "shadowed_skipped": shadowed,
        "denominator": (
            f"{examined} catalogue text-IO sites examined in "
            f"{scanned} files ({explicit} explicit, {binary} binary "
            f"exempt, {len(unknown)} unknown, {shadowed} shadowed "
            f"skipped, {excluded_files} files excluded)"),
    }


def _validate_baseline(baseline: Any) -> str | None:
    if not isinstance(baseline, dict):
        return "baseline must be a mapping"
    sites = baseline.get("sites")
    if not isinstance(sites, list) or not all(
            isinstance(s, str) and s for s in sites):
        return "baseline.sites must be a list of site id strings"
    exclusions = baseline.get("exclusions", [])
    if not isinstance(exclusions, list) or not all(
            isinstance(p, str) and p for p in exclusions):
        return "baseline.exclusions must be a list of patterns"
    recorded = baseline.get("recorded_at")
    if recorded is not None and (isinstance(recorded, bool)
                                 or not isinstance(recorded, (int, float))):
        return "baseline.recorded_at must be a number"
    return None


def check_ratchet(scan: Any, baseline: Any, now_s: Any = None) -> dict[str, Any]:
    """A new unspecified-encoding site regresses even if total falls."""
    if not isinstance(scan, dict) or "verdict" not in scan:
        return _bad("scan", "scan must be a scan_encoding result")
    problem = _validate_baseline(baseline)
    if problem:
        return _bad("baseline", problem)
    if now_s is not None and (isinstance(now_s, bool)
                              or not isinstance(now_s, (int, float))):
        return _bad("now_s", "now_s must be a number")
    if scan["verdict"] in ("unknown", "no_sources", "bad_input"):
        return {"verdict": "unknown",
                "detail": f"scan verdict {scan['verdict']} cannot ratchet",
                "new_sites": []}
    known = set(baseline["sites"])
    current = [s["id"] for s in scan.get("sites", [])]
    new_sites = [s for s in current if s not in known]
    widened = [p for p in scan.get("exclusions", [])
               if p not in baseline.get("exclusions", [])]
    notes: list[str] = []
    recorded = baseline.get("recorded_at")
    if recorded is not None and now_s is not None:
        if recorded > now_s:
            notes.append("future_baseline")
        elif now_s - recorded > _STALE_AFTER_S:
            notes.append("stale_baseline")
    if widened:
        return {"verdict": "regression", "new_sites": new_sites,
                "detail": f"exclusion widening refused: {widened}",
                "notes": notes}
    if new_sites:
        return {"verdict": "regression", "new_sites": new_sites,
                "detail": (f"{len(new_sites)} new unspecified-encoding "
                           f"site(s) regress even though total moved "
                           f"{len(known)} -> {len(current)}"),
                "notes": notes}
    return {"verdict": "ok", "new_sites": [],
            "detail": f"no new sites; total {len(known)} -> {len(current)}",
            "notes": notes}


def validate_baseline_transition(old: Any, new: Any) -> dict[str, Any]:
    """Tighten-only: blessing new sites or exclusions is refused."""
    for name, baseline in (("old", old), ("new", new)):
        problem = _validate_baseline(baseline)
        if problem:
            return _bad(name, problem)
    blessed = [s for s in new["sites"] if s not in set(old["sites"])]
    if blessed:
        return {"verdict": "regression",
                "detail": f"blessing new site(s) refused: {blessed}"}
    added = [p for p in new.get("exclusions", [])
             if p not in old.get("exclusions", [])]
    if added:
        return {"verdict": "regression",
                "detail": f"added exclusion(s) refused: {added}"}
    return {"verdict": "ok",
            "detail": (f"sites {len(old['sites'])} -> {len(new['sites'])}, "
                       "tighten-only")}
