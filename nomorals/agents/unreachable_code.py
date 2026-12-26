"""Unreachable-code ratchet: dead statements must be named, not shipped.

Pure stdlib over path->text mappings. A statement run after a terminator
(return/raise/break/continue, or an if/else whose both branches terminate)
can never execute, and neither can the body of a constant-false branch.
Such code is read as live by reviewers, counted in coverage denominators,
and silently rots: a fix applied there changes nothing. This organ finds
those runs, names why each is dead, and ratchets them so a new run
regresses even when the total falls.

Scope, honestly: intra-procedural and syntactic only. It does not prove a
function is called, does not follow sys.exit()/os._exit() or other
never-returning calls (named residual), and treats only literal constants
as constant conditions -- ``if DEBUG:`` is never guessed.
"""
from __future__ import annotations

import ast
import fnmatch
from datetime import date

_TERMINATORS = (ast.Return, ast.Raise, ast.Break, ast.Continue)
_TERMINATOR_KIND = {ast.Return: "after_return", ast.Raise: "after_raise",
                    ast.Break: "after_break", ast.Continue: "after_continue"}


def _bad(reason):
    return {"verdict": "bad_input", "reason": reason, "sites": [],
            "counts": {}, "denominator": {"sources_scanned": 0}}


def _parse_today(today):
    if today is None:
        return date.today(), None
    if isinstance(today, date):
        return today, None
    if isinstance(today, str):
        parts = today.strip().split("-")
        if len(parts) == 3:
            try:
                return date(int(parts[0]), int(parts[1]), int(parts[2])), None
            except ValueError:
                pass
    return None, "today must be a date or YYYY-MM-DD string"


def _is_test_path(path):
    name = path.rsplit("/", 1)[-1]
    return (path.startswith("tests/") or "/tests/" in path
            or name.startswith("test_") or name.endswith("_test.py")
            or name == "conftest.py")


def _const_truth(node):
    """True/False for literal constants, None when not provably constant."""
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = _const_truth(node.operand)
        return None if inner is None else not inner
    return None


def _block_terminates(stmts):
    return bool(stmts) and _stmt_terminates(stmts[-1])


def _stmt_terminates(stmt):
    if isinstance(stmt, _TERMINATORS):
        return True
    if isinstance(stmt, ast.If):
        truth = _const_truth(stmt.test)
        if truth is True:
            return _block_terminates(stmt.body)
        if truth is False:
            return _block_terminates(stmt.orelse)
        return bool(stmt.orelse) and _block_terminates(stmt.body) \
            and _block_terminates(stmt.orelse)
    if isinstance(stmt, ast.Try):
        if stmt.finalbody and _block_terminates(stmt.finalbody):
            return True
        return _block_terminates(stmt.body) and all(
            _block_terminates(h.body) for h in stmt.handlers) \
            and (not stmt.orelse or _block_terminates(stmt.orelse))
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return _block_terminates(stmt.body)
    return False


class _Scanner:
    def __init__(self, path):
        self.path = path
        self.sites = []
        self.blocks = 0
        self.statements = 0
        self.functions = 0
        self._seen = {}

    def _add(self, qualname, kind, stmts, reason):
        if not stmts:
            return
        base = f"{self.path}:{qualname or '<module>'}:{kind}"
        self._seen[base] = self._seen.get(base, 0) + 1
        self.sites.append({
            "id": f"{base}#{self._seen[base]}", "path": self.path,
            "qualname": qualname or "<module>", "kind": kind, "reason": reason,
            "line": stmts[0].lineno,
            "end_line": getattr(stmts[-1], "end_lineno", stmts[-1].lineno),
            "statements": len(stmts),
            "first_statement": type(stmts[0]).__name__,
        })

    def scan_block(self, stmts, qualname):
        self.blocks += 1
        self.statements += len(stmts)
        for i, stmt in enumerate(stmts):
            if _stmt_terminates(stmt) and i + 1 < len(stmts):
                kind = _TERMINATOR_KIND.get(type(stmt), "after_both_branches_terminate")
                self._add(qualname, kind, stmts[i + 1:],
                          f"statements after {type(stmt).__name__} in same block")
                # Still descend into the dead run: nested dead code is
                # counted in its own scope, never double-named here.
                for dead in stmts[i + 1:]:
                    self._descend(dead, qualname, in_dead=True)
                break
            self._descend(stmt, qualname)

    def _descend(self, stmt, qualname, in_dead=False):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.functions += 1
            self.scan_block(stmt.body, f"{qualname}.{stmt.name}" if qualname else stmt.name)
        elif isinstance(stmt, ast.ClassDef):
            self.scan_block(stmt.body, f"{qualname}.{stmt.name}" if qualname else stmt.name)
        elif isinstance(stmt, ast.If):
            truth = _const_truth(stmt.test)
            if truth is False:
                self._add(qualname, "constant_false_branch", stmt.body,
                          "if condition is a false literal")
                for s in stmt.body:
                    self._descend(s, qualname, in_dead=True)
            else:
                self.scan_block(stmt.body, qualname)
            if truth is True and stmt.orelse:
                self._add(qualname, "constant_true_else", stmt.orelse,
                          "else of a true-literal if")
                for s in stmt.orelse:
                    self._descend(s, qualname, in_dead=True)
            elif stmt.orelse:
                self.scan_block(stmt.orelse, qualname)
        elif isinstance(stmt, ast.While):
            if _const_truth(stmt.test) is False:
                self._add(qualname, "constant_false_loop", stmt.body,
                          "while condition is a false literal")
                for s in stmt.body:
                    self._descend(s, qualname, in_dead=True)
            else:
                self.scan_block(stmt.body, qualname)
            if stmt.orelse:
                self.scan_block(stmt.orelse, qualname)
        elif isinstance(stmt, (ast.For, ast.AsyncFor)):
            self.scan_block(stmt.body, qualname)
            if stmt.orelse:
                self.scan_block(stmt.orelse, qualname)
        elif isinstance(stmt, ast.Try):
            self.scan_block(stmt.body, qualname)
            for handler in stmt.handlers:
                self.scan_block(handler.body, qualname)
            if stmt.orelse:
                self.scan_block(stmt.orelse, qualname)
            if stmt.finalbody:
                self.scan_block(stmt.finalbody, qualname)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            self.scan_block(stmt.body, qualname)
        elif isinstance(stmt, ast.Match):
            for case in stmt.cases:
                self.scan_block(case.body, qualname)


def scan_unreachable(sources, *, exclusions=(), include_test_files=False):
    """Scan {path: text}. Verdicts: clean / unreachable_found / unknown /
    no_sources / bad_input. Nothing scanned is never clean."""
    if not isinstance(sources, dict):
        return _bad("sources must be a dict of path->text")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "denominator": {"sources_scanned": 0, "sources_excluded": 0,
                                "test_files_exempt": 0},
                "exclusions_unused": list(exclusions or ())}
    if not all(isinstance(k, str) and isinstance(v, str)
               for k, v in sources.items()):
        return _bad("sources keys and values must be strings")
    if exclusions is None or isinstance(exclusions, str) or \
            not all(isinstance(e, str) for e in exclusions):
        return _bad("exclusions must be an iterable of path strings")
    if not isinstance(include_test_files, bool):
        return _bad("include_test_files must be a bool")
    excl = tuple(exclusions)
    used_excl = set()
    sites, parse_errors = [], []
    scanned = excluded = exempt = blocks = statements = functions = 0
    for path in sorted(sources):
        hit = next((e for e in excl
                    if path == e or path.startswith(e.rstrip("/") + "/")
                    or fnmatch.fnmatch(path, e)), None)
        if hit is not None:
            used_excl.add(hit); excluded += 1; continue
        if _is_test_path(path) and not include_test_files:
            exempt += 1; continue
        if not path.endswith(".py"):
            continue
        scanned += 1
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append({"path": path, "line": exc.lineno,
                                 "error": exc.msg})
            continue
        scanner = _Scanner(path)
        scanner.scan_block(tree.body, "")
        sites.extend(scanner.sites)
        blocks += scanner.blocks
        statements += scanner.statements
        functions += scanner.functions
    counts = {}
    for site in sites:
        counts[site["kind"]] = counts.get(site["kind"], 0) + 1
    counts["unreachable_statements"] = sum(s["statements"] for s in sites)
    if scanned == 0:
        verdict = "unknown"  # all excluded/exempt: never clean
    elif parse_errors:
        verdict = "unknown"
    elif sites:
        verdict = "unreachable_found"
    elif statements == 0:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "sites": sites, "counts": counts,
            "parse_errors": parse_errors,
            "denominator": {"sources_scanned": scanned,
                            "sources_excluded": excluded,
                            "test_files_exempt": exempt,
                            "blocks_scanned": blocks,
                            "statements_scanned": statements,
                            "functions_scanned": functions,
                            "sites_total": len(sites)},
            "exclusions_unused": [e for e in excl if e not in used_excl]}


def make_baseline(scan, *, recorded_at=None, exclusions=()):
    if not isinstance(scan, dict) or "sites" not in scan:
        return _bad("scan must be a scan_unreachable result")
    rec, err = _parse_today(recorded_at)
    if err:
        return _bad(err)
    return {"ids": sorted(s["id"] for s in scan["sites"]),
            "statements": {s["id"]: s["statements"] for s in scan["sites"]},
            "recorded_at": rec.isoformat(), "exclusions": list(exclusions)}


def check_ratchet(scan, baseline, *, today=None, max_age_days=90):
    """New dead run regresses even when the total falls; a known run that
    grows more dead statements also regresses. Unknown scan cannot pass."""
    if not isinstance(scan, dict) or "sites" not in scan or \
            not isinstance(baseline, dict) or "ids" not in baseline:
        return _bad("scan and baseline (with ids) required")
    today_d, err = _parse_today(today)
    if err:
        return _bad(err)
    rec, err = _parse_today(baseline.get("recorded_at"))
    if err or rec is None:
        return _bad("baseline recorded_at must be YYYY-MM-DD")
    age = (today_d - rec).days
    stale = age > max_age_days or age < 0
    base_ids = set(baseline["ids"])
    base_stmts = baseline.get("statements", {})
    current = {s["id"]: s for s in scan["sites"]}
    new = sorted(set(current) - base_ids)
    resolved = sorted(base_ids - set(current))
    worsened = sorted(sid for sid in set(current) & base_ids
                      if current[sid]["statements"] > base_stmts.get(sid, 0))
    regressions = []
    if scan.get("verdict") == "unknown":
        regressions.append({"kind": "unknown_scan"})
    if new:
        regressions.append({"kind": "new_unreachable", "ids": new})
    if worsened:
        regressions.append({"kind": "worsened_unreachable", "ids": worsened})
    if stale:
        regressions.append({"kind": "stale_baseline", "age_days": age})
    return {"verdict": "regression" if regressions else "ok",
            "new": new, "resolved": resolved, "worsened": worsened,
            "stale_baseline": stale, "age_days": age,
            "regressions": regressions,
            "denominator": scan.get("denominator", {})}


def validate_baseline_transition(old, new):
    """Tighten-only: no added ids, no grown runs, no added exclusions,
    recorded_at never backwards."""
    for b in (old, new):
        if not isinstance(b, dict) or "ids" not in b:
            return _bad("baselines with ids required")
    added = sorted(set(new["ids"]) - set(old["ids"]))
    added_excl = sorted(set(new.get("exclusions", []))
                        - set(old.get("exclusions", [])))
    grown = sorted(sid for sid in set(new["ids"]) & set(old["ids"])
                   if new.get("statements", {}).get(sid, 0)
                   > old.get("statements", {}).get(sid, 0))
    problems = []
    if added:
        problems.append({"kind": "blessed_new_unreachable", "ids": added})
    if grown:
        problems.append({"kind": "grown_unreachable", "ids": grown})
    if added_excl:
        problems.append({"kind": "exclusion_widening", "exclusions": added_excl})
    old_d, _ = _parse_today(old.get("recorded_at"))
    new_d, _ = _parse_today(new.get("recorded_at"))
    if old_d and new_d and new_d < old_d:
        problems.append({"kind": "recorded_at_backwards"})
    return {"verdict": "refused" if problems else "ok", "problems": problems,
            "removed": sorted(set(old["ids"]) - set(new["ids"]))}
