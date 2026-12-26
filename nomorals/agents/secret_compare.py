"""Timing-unsafe secret-comparison ratchet (workshop 29).

Pure stdlib over a path->text mapping. Finds equality, membership and
prefix comparisons on secret-named operands (token/password/secret/
api_key/signature/otp/session/credential/digest ...). ``==`` on strings
short-circuits at the first differing byte, so response timing leaks how
much of a guessed token is correct; ``hmac.compare_digest`` is the safe
shape and is counted, never flagged. Non-secret comparisons are
classified and counted, never flagged; empty/None/length checks on a
secret are counted safe (they leak no content). Unknown receivers are
never guessed. No I/O, no wiring, no census.
"""
from __future__ import annotations

import ast
import fnmatch
import hashlib
import re
from collections import Counter

SECRET_WORDS = (
    "token", "password", "passwd", "secret", "api_key", "apikey",
    "signature", "hmac", "otp", "credential", "bearer", "session_key",
    "private_key", "access_key", "auth_key", "verification_code",
    "reset_code", "digest", "pin_code", "passphrase",
)
_WORD_RE = re.compile(r"[a-z0-9]+")
_TEST_RE = re.compile(r"(^|/)(tests?/|test_[^/]*\.py$|[^/]*_test\.py$|conftest\.py$)")


def _is_test(path):
    return bool(_TEST_RE.search(path))


def _secret_context(name):
    """Return the secret word in a name/attr/key, or None."""
    if not name:
        return None
    low = name.lower()
    for w in SECRET_WORDS:
        if w in low:
            return w
    return None


def _operand_name(node):
    """Best static name for an operand: name, attribute, dict key, call."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _operand_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Subscript):
        if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            return node.slice.value
        return _operand_name(node.value)
    if isinstance(node, ast.Call):
        return _operand_name(node.func)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return None  # literal value, not a context
    return None


def _is_empty_check(node):
    return (isinstance(node, ast.Constant)
            and node.value in (None, "", b"", True, False))


def _is_len_call(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "len")


class _Scanner(ast.NodeVisitor):
    def __init__(self, path):
        self.path = path
        self.qual = []
        self.sites = []
        self.safe_compare_digest = 0
        self.safe_empty_or_len = 0
        self.non_secret = 0
        self.ordinal = Counter()

    def _qualname(self):
        return ".".join(self.qual) if self.qual else "<module>"

    def _add(self, kind, context, detail):
        key = (self._qualname(), kind, context)
        self.ordinal[key] += 1
        ident = f"{self.path}:{self._qualname()}:{kind}:{context}#{self.ordinal[key]}"
        self.sites.append({"id": ident, "path": self.path,
                           "qualname": self._qualname(), "kind": kind,
                           "context": context, "detail": detail})

    def visit_ClassDef(self, node):
        self.qual.append(node.name); self.generic_visit(node); self.qual.pop()

    def _func(self, node):
        self.qual.append(node.name); self.generic_visit(node); self.qual.pop()
    visit_FunctionDef = _func
    visit_AsyncFunctionDef = _func

    def visit_Call(self, node):
        name = _operand_name(node.func) or ""
        if name.endswith("compare_digest"):
            self.safe_compare_digest += 1
        elif isinstance(node.func, ast.Attribute) and node.func.attr in (
                "startswith", "endswith"):
            ctx = _secret_context(_operand_name(node.func.value))
            arg_ctx = (_secret_context(_operand_name(node.args[0]))
                       if node.args else None)
            if ctx or arg_ctx:
                self._add("secret_prefix", ctx or arg_ctx,
                          f"{node.func.attr} leaks prefix timing")
            else:
                self.non_secret += 1
        self.generic_visit(node)

    def visit_Compare(self, node):
        operands = [node.left] + list(node.comparators)
        for op, left, right in zip(node.ops, operands, operands[1:]):
            if isinstance(op, (ast.Eq, ast.NotEq)):
                if _is_empty_check(left) or _is_empty_check(right) \
                        or _is_len_call(left) or _is_len_call(right):
                    if _secret_context(_operand_name(left)) or \
                            _secret_context(_operand_name(right)):
                        self.safe_empty_or_len += 1
                    else:
                        self.non_secret += 1
                    continue
                ctx = (_secret_context(_operand_name(left))
                       or _secret_context(_operand_name(right)))
                if ctx:
                    self._add("secret_equality", ctx,
                              "==/!= short-circuits; use compare_digest")
                else:
                    self.non_secret += 1
            elif isinstance(op, (ast.In, ast.NotIn)):
                ctx = (_secret_context(_operand_name(left))
                       or _secret_context(_operand_name(right)))
                # membership in a literal collection of secrets, or a
                # secret checked against a secret-named collection
                if ctx and not isinstance(right, ast.Constant):
                    self._add("secret_membership", ctx,
                              "in-collection scan short-circuits per element")
                else:
                    self.non_secret += 1
            else:
                self.non_secret += 1
        self.generic_visit(node)


def _bad(field, msg):
    return {"verdict": "bad_input", "field": field, "detail": msg,
            "sites": [], "counts": {}}


def scan_secret_comparisons(sources, exclusions=(), include_tests=False):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return _bad("sources", "sources must be a path->text mapping")
    if not isinstance(exclusions, (list, tuple)) or not all(
            isinstance(e, str) for e in exclusions):
        return _bad("exclusions", "exclusions must be strings")
    if not isinstance(include_tests, bool):
        return _bad("include_tests", "include_tests must be bool")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "detail": "empty mapping is never clean"}
    sites, parse_errors = [], []
    excluded, test_exempt, scanned = [], [], 0
    safe_digest = safe_empty = non_secret = 0
    used_exclusions = set()
    for path in sorted(sources):
        if _is_test(path) and not include_tests:
            test_exempt.append(path); continue
        matched = [e for e in exclusions
                   if fnmatch.fnmatch(path, e) or path.startswith(e.rstrip("/") + "/")]
        if matched:
            used_exclusions.update(matched); excluded.append(path); continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append({"path": path, "error": str(exc)}); continue
        scanned += 1
        sc = _Scanner(path); sc.visit(tree)
        sites.extend(sc.sites)
        safe_digest += sc.safe_compare_digest
        safe_empty += sc.safe_empty_or_len
        non_secret += sc.non_secret
    unused = [e for e in exclusions if e not in used_exclusions]
    counts = {
        "files_scanned": scanned, "files_excluded": len(excluded),
        "test_files_exempt": len(test_exempt),
        "safe_compare_digest": safe_digest,
        "safe_empty_or_len": safe_empty,
        "non_secret_comparisons": non_secret,
        "sites": len(sites),
        "by_kind": dict(Counter(s["kind"] for s in sites)),
    }
    base = {"sites": sites, "counts": counts, "excluded": excluded,
            "test_exempt": test_exempt, "unused_exclusions": unused,
            "parse_errors": parse_errors,
            "denominator": scanned + len(excluded) + len(test_exempt)}
    if parse_errors:
        return {**base, "verdict": "unknown",
                "detail": "parse error; unscanned file never clean"}
    if scanned == 0:
        return {**base, "verdict": "unknown",
                "detail": "nothing scanned (all excluded/exempt)"}
    if not sites and safe_digest == 0 and safe_empty == 0:
        return {**base, "verdict": "no_secret_sites",
                "detail": "no secret comparisons found; not a clean bill"}
    return {**base, "verdict": "findings" if sites else "clean"}


def make_baseline(scan, recorded_at):
    if not isinstance(recorded_at, (int, float)) or isinstance(recorded_at, bool):
        raise ValueError("recorded_at must be a number")
    return {"site_ids": sorted(s["id"] for s in scan.get("sites", [])),
            "exclusions": sorted(scan.get("excluded", [])),
            "recorded_at": recorded_at}


def check_ratchet(scan, baseline, now=None, max_age_s=None):
    if not isinstance(scan, dict) or not isinstance(baseline, dict):
        return {"verdict": "bad_input", "detail": "scan/baseline mappings"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown_scan",
                "detail": "unknown scan cannot pass a ratchet"}
    known = set(baseline.get("site_ids", []))
    current = {s["id"] for s in scan.get("sites", [])}
    new = sorted(current - known)
    problems = []
    if new:
        problems.append({"kind": "new_sites", "sites": new})
    widened = sorted(set(scan.get("excluded", []))
                     - set(baseline.get("exclusions", [])))
    if widened:
        problems.append({"kind": "exclusion_widening", "paths": widened})
    recorded = baseline.get("recorded_at")
    if now is not None and isinstance(recorded, (int, float)):
        if recorded > now:
            problems.append({"kind": "future_baseline"})
        elif max_age_s is not None and now - recorded > max_age_s:
            problems.append({"kind": "stale_baseline",
                             "age_s": now - recorded})
    return {"verdict": "regression" if problems else "ratchet_ok",
            "problems": problems,
            "removed_sites": sorted(known - current),
            "total": len(current), "baseline_total": len(known)}


def validate_baseline_transition(old, new):
    if not isinstance(old, dict) or not isinstance(new, dict):
        return {"verdict": "bad_input"}
    problems = []
    blessed = sorted(set(new.get("site_ids", [])) - set(old.get("site_ids", [])))
    if blessed:
        problems.append({"kind": "blessed_new_sites", "sites": blessed})
    widened = sorted(set(new.get("exclusions", []))
                     - set(old.get("exclusions", [])))
    if widened:
        problems.append({"kind": "exclusion_widening", "paths": widened})
    return {"verdict": "regression" if problems else "tighten_only_ok",
            "problems": problems}
