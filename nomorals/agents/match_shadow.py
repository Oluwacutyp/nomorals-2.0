"""Match-shadow ratchet: case clauses that can never run.

Pure stdlib over path->text, parse only. The compiler rejects
an unguarded wildcard/capture that is not last, but
``ast.parse`` accepts it, and nothing names the quieter
shadows at all:

- ``case_after_wildcard``  a case after an unguarded
  wildcard/capture case (``case _:`` / ``case y:``).

- ``duplicate_case_pattern``  ``case 1:`` after ``case 1:``
  (numeric equality counts: ``case True:`` after ``case 1:``
  is dead, literal patterns compare by equality).
- ``shadowed_case_pattern``  an earlier unguarded pattern
  provably covers a later one: an or-alternative, a bare class
  pattern ``case Point():`` before ``case Point(x=1):``, a
  builtin class pattern before a literal it instances
  (``case int():`` before ``case 1:``), a mapping pattern
  whose keys are a subset with covering values, or a sequence
  pattern whose elements cover elementwise (``case [_, _]:``
  before ``case [1, 2]:``, ``case [*_]:`` before any later
  sequence pattern).
- ``partially_shadowed_case``  some alternatives of a later
  or-pattern are dead; the dead alternatives are named.
- ``duplicate_or_alternative``  ``case 1 | 1:`` -- the second
  alternative can never be the one that matches.
- ``unreachable_guarded_case``  ``case 1 if False:`` -- a
  constant-falsy guard means the clause never runs.

A guarded earlier case never shadows (its guard may fail),
unless the guard is a constant-truthy literal. Counted safe:
first cases, distinct literals, guarded earlier cases, and
provably disjoint shapes (literal vs sequence/mapping,
sequence vs mapping). Unknown counted, never guessed: parse
errors and later cases where an earlier unguarded pattern is opaque
-- a class pattern with arguments, a different dotted value,
a different class name -- so cover can neither be proven nor
ruled out. Unknowns block a clean verdict. The denominator is
case clauses in multi-case ``match`` statements, named as
such; single-case matches are not sites, and no sites is
``no_sites``, never clean. Identity is stable across line
moves. Ratchet is tighten-only; a falling total with a new
site is a regression; an unknown scan cannot pass.

Residuals named: subclass relations between user classes are
not tracked (different class names are unknown, not safe);
value patterns compare by spelling, so rebinding a dotted
name between cases is out of scope (no code runs between
cases); sequence cover does not reason about ``str``/``bytes``
subjects beyond literal disjointness.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "case_after_wildcard",
    "duplicate_case_pattern",
    "shadowed_case_pattern",
    "partially_shadowed_case",
    "duplicate_or_alternative",
    "unreachable_guarded_case",
)

# Builtin class patterns and the literal types they instance.
_BUILTIN_LITERAL_TYPES = {
    "bool": (bool,),
    "int": (int,),          # bool is an int subclass: covered
    "float": (float,),
    "complex": (complex,),
    "str": (str,),
    "bytes": (bytes,),
    "bytearray": (bytearray,),
    "list": (list,),
    "tuple": (tuple,),
    "dict": (dict,),
    "set": (set,),
    "frozenset": (frozenset,),
    "type": (type,),
    "object": (object,),
}

_MISSING = object()


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _literal_value(pattern):
    """Provable literal value of a pattern, or _MISSING."""
    if isinstance(pattern, ast.MatchSingleton):
        return pattern.value
    if isinstance(pattern, ast.MatchValue):
        node = pattern.value
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(
                node.op, (ast.USub, ast.UAdd)) and isinstance(
                node.operand, ast.Constant) and isinstance(
                node.operand.value, (int, float, complex)):
            return -node.operand.value if isinstance(
                node.op, ast.USub) else node.operand.value
        if isinstance(node, ast.BinOp) and isinstance(
                node.op, (ast.Add, ast.Sub)):
            left = _literal_value(ast.MatchValue(value=node.left))
            right = _literal_value(ast.MatchValue(value=node.right))
            if left is not _MISSING and right is not _MISSING \
                    and isinstance(left, complex) \
                    and isinstance(right, complex):
                return left + right if isinstance(
                    node.op, ast.Add) else left - right
    return _MISSING


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _is_wildcard(pattern):
    return isinstance(pattern, ast.MatchAs) \
        and pattern.pattern is None


def _unwrap(pattern):
    while isinstance(pattern, ast.MatchAs) \
            and pattern.pattern is not None:
        pattern = pattern.pattern
    return pattern


def _pattern_text(pattern):
    try:
        return ast.unparse(pattern)[:60]
    except Exception:
        return type(pattern).__name__


def _covers(earlier, later):
    """True provably covers, False provably disjoint, None unknown."""
    earlier = _unwrap(earlier)
    later = _unwrap(later)
    if _is_wildcard(earlier):
        return True
    if isinstance(earlier, ast.MatchOr):
        results = [_covers(alt, later) for alt in earlier.patterns]
        if any(r is True for r in results):
            return True
        if all(r is False for r in results):
            return False
        return None
    if isinstance(later, ast.MatchOr):
        # Whole-or cover only; partial handled by the caller.
        results = [_covers(earlier, alt) for alt in later.patterns]
        if all(r is True for r in results):
            return True
        if all(r is False for r in results):
            return False
        return None
    if _is_wildcard(later):
        # Only a wildcard (handled) or or-of-wildcards covers all;
        # a literal/class/sequence/mapping leaves subjects over.
        return False
    e_lit = _literal_value(earlier)
    l_lit = _literal_value(later)
    if e_lit is not _MISSING and l_lit is not _MISSING:
        if isinstance(e_lit, bool) or isinstance(l_lit, bool) \
                or e_lit is None or l_lit is None:
            # Singletons match by identity, but a numeric literal
            # still equality-matches True/False (case 1 eats True).
            if e_lit is l_lit:
                return True
            if isinstance(e_lit, (int, float)) \
                    and isinstance(l_lit, bool):
                return e_lit == l_lit
            return False
        return e_lit == l_lit
    if isinstance(earlier, ast.MatchValue) \
            and isinstance(later, ast.MatchValue):
        e_name, l_name = _dotted(earlier.value), _dotted(later.value)
        if e_name and l_name:
            return True if e_name == l_name else None
        return None
    if isinstance(earlier, ast.MatchClass):
        e_name = _dotted(earlier.cls)
        bare = not earlier.patterns and not earlier.kwd_patterns
        if l_lit is not _MISSING:
            if e_name in _BUILTIN_LITERAL_TYPES:
                if not bare:
                    return None
                return isinstance(
                    l_lit, _BUILTIN_LITERAL_TYPES[e_name])
            return None
        if isinstance(later, ast.MatchClass):
            l_name = _dotted(later.cls)
            if e_name and e_name == l_name:
                return True if bare else None
            if e_name == "object" and bare:
                return True
            return None
        if isinstance(later, (ast.MatchSequence, ast.MatchMapping)):
            if e_name == "object" and bare:
                return True
            if e_name in ("list", "tuple") and bare and isinstance(
                    later, ast.MatchSequence):
                return None  # sequence may match other types
            return None
        return None
    if e_lit is not _MISSING:
        # A literal subject-value never matches sequence/mapping/
        # class patterns of a later case in reverse: here the
        # earlier literal only matches its own value, so a later
        # sequence/mapping/class case stays reachable.
        if isinstance(later, (ast.MatchSequence, ast.MatchMapping,
                              ast.MatchClass)):
            return False
        return None
    if isinstance(earlier, ast.MatchSequence):
        if isinstance(later, ast.MatchMapping):
            return False
        if l_lit is not _MISSING:
            return False  # sequence patterns skip str/bytes/scalars
        if isinstance(later, ast.MatchSequence):
            return _sequence_covers(earlier, later)
        if isinstance(later, ast.MatchClass):
            return False  # other lengths/types still reach it
        return None
    if isinstance(earlier, ast.MatchMapping):
        if isinstance(later, ast.MatchSequence):
            return False
        if l_lit is not _MISSING:
            return False
        if isinstance(later, ast.MatchMapping):
            return _mapping_covers(earlier, later)
        if isinstance(later, ast.MatchClass):
            return False  # mappings without the keys reach it
        return None
    return None


def _sequence_covers(earlier, later):
    e_pats, l_pats = earlier.patterns, later.patterns
    e_star = [i for i, p in enumerate(e_pats)
              if isinstance(p, ast.MatchStar)]
    l_star = [i for i, p in enumerate(l_pats)
              if isinstance(p, ast.MatchStar)]
    if e_star and len(e_pats) == 1:
        return True  # [*_] matches every sequence pattern subject
    if l_star:
        return None
    if len(e_pats) != len(l_pats):
        return False
    results = []
    for e_pat, l_pat in zip(e_pats, l_pats):
        if isinstance(e_pat, ast.MatchStar) \
                or isinstance(l_pat, ast.MatchStar):
            return None
        results.append(_covers(e_pat, l_pat))
    if all(r is True for r in results):
        return True
    if any(r is False for r in results):
        return False
    return None


def _mapping_covers(earlier, later):
    e_keys = []
    for key in earlier.keys:
        if not isinstance(key, ast.Constant):
            return None
        e_keys.append(key.value)
    l_map = {}
    for key, pat in zip(later.keys, later.patterns):
        if not isinstance(key, ast.Constant):
            return None
        l_map[key.value] = pat
    if not set(e_keys) <= set(l_map):
        return False
    results = [_covers(pat, l_map[key])
               for key, pat in zip(e_keys, earlier.patterns)]
    if all(r is True for r in results):
        return True
    if any(r is False for r in results):
        return False
    return None


def _guard_state(case):
    """'unguarded', 'guarded', or 'dead' (constant-falsy guard)."""
    if case.guard is None:
        return "unguarded"
    if isinstance(case.guard, ast.Constant):
        return "unguarded" if case.guard.value else "dead"
    return "guarded"


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0}
        self.seen = {}

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        self._walk(tree, "")
        return self

    def _walk(self, node, qual):
        for child in ast.iter_child_nodes(node):
            child_qual = qual
            if isinstance(child, (ast.FunctionDef,
                                  ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                child_qual = qual + child.name + "."
            if isinstance(child, ast.Match):
                self._check_match(child, qual)
            self._walk(child, child_qual)

    def _check_match(self, node, qual):
        cases = node.cases
        if len(cases) < 2:
            return
        for index, case in enumerate(cases):
            self.counts["sites"] += 1
            if self._check_case(cases, index, qual):
                pass
            # _check_case records safe/unknown/finding itself

    def _check_case(self, cases, index, qual):
        case = cases[index]
        state = _guard_state(case)
        if state == "dead":
            self._add("unreachable_guarded_case", qual, case,
                      f"case {_pattern_text(case.pattern)} "
                      "guard is constant-falsy")
            return True
        # Duplicate alternative inside this case's or-pattern.
        pattern = _unwrap(case.pattern)
        if isinstance(pattern, ast.MatchOr):
            for j, alt in enumerate(pattern.patterns):
                for prev in pattern.patterns[:j]:
                    if _covers(prev, alt) is True:
                        self._add(
                            "duplicate_or_alternative", qual, case,
                            f"alternative {_pattern_text(alt)} "
                            f"already covered by "
                            f"{_pattern_text(prev)}")
                        return True
        earlier_live = [c for c in cases[:index]
                        if _guard_state(c) == "unguarded"]
        if not earlier_live:
            self.counts["safe"] += 1
            return True
        # Partial or-shadow: some alternatives dead, some live.
        if isinstance(pattern, ast.MatchOr):
            dead, unknown = [], False
            for alt in pattern.patterns:
                verdicts = [_covers(c.pattern, alt)
                            for c in earlier_live]
                if any(v is True for v in verdicts):
                    dead.append(alt)
                elif any(v is None for v in verdicts):
                    unknown = True
            if dead and len(dead) < len(pattern.patterns):
                self._add(
                    "partially_shadowed_case", qual, case,
                    "dead alternatives: " + ", ".join(
                        _pattern_text(a) for a in dead))
                return True
            if len(dead) == len(pattern.patterns):
                self._add_shadowed(cases, index, qual, earlier_live)
                return True
            if unknown:
                self.counts["unknown"] += 1
            else:
                self.counts["safe"] += 1
            return True
        verdicts = [(c, _covers(c.pattern, case.pattern))
                    for c in earlier_live]
        covering = [c for c, v in verdicts if v is True]
        if covering:
            self._add_shadowed(cases, index, qual, covering)
            return True
        if any(v is None for _, v in verdicts):
            self.counts["unknown"] += 1
        else:
            self.counts["safe"] += 1
        return True

    def _add_shadowed(self, cases, index, qual, covering):
        case = cases[index]
        first = covering[0]
        same = _pattern_text(first.pattern) == \
            _pattern_text(case.pattern)
        if _is_wildcard(_unwrap(first.pattern)):
            kind = "case_after_wildcard"
        elif same:
            kind = "duplicate_case_pattern"
        else:
            kind = "shadowed_case_pattern"
        self._add(kind, qual, case,
                  f"case {_pattern_text(case.pattern)} shadowed "
                  f"by case {_pattern_text(first.pattern)}")

    def _add(self, kind, qual, case, detail):
        base = f"{self.path}|{qual}|{kind}|{detail}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        identity = _digest(base + f"|{ordinal}")
        self.findings.append({
            "identity": identity, "kind": kind, "path": self.path,
            "qualname": qual.rstrip(".") or "<module>",
            "line": case.pattern.lineno, "detail": detail})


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
