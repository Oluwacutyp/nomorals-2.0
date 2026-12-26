"""Identical-branch ratchet: branch arms that cannot differ.

Pure stdlib over path->text, parse only. Nothing in the tree
names the branch constructs whose arms are syntactically the
same body, so the choice between them decides nothing:

- ``identical_if_arms``  two or more arms of one if/elif/else
  chain with the same normalised body (``if c: return 1``
  ``else: return 1``). The condition may still matter -- a
  call, await, yield, or walrus in a test is named
  ``condition_effect=possible`` in the detail -- but which
  arm runs does not.
- ``identical_ternary_arms``  ``a if c else a``.
- ``identical_match_arms``  two or more ``case`` bodies the
  same. A duplicate body that reads a name captured by its
  own or a sibling pattern (or bound by a guard walrus) is
  not judged identical -- the captured values can differ --
  and is counted unknown instead, unless the patterns and
  guards are themselves identical.
- ``identical_except_handlers``  two or more handlers of one
  try with the same body. A duplicate body that reads the
  bound exception name is likewise unknown, not a finding,
  unless the handler types and bound names are identical.

Recognised shapes (the denominator, named as such): if
chains with at least two arms, every ternary, match
statements with at least two cases, and try/except with at
least two handlers. Bodies are compared by normalised AST
dump: no-op statements (``pass``, bare constants) are
dropped, so ``pass`` and a lone docstring are the same arm;
everything else must match exactly, names included. A site
with no duplicate arm is safe; a site whose only duplicate
candidate is capture- or exception-dependent is unknown.
Unknown counted, never guessed: those candidates and parse
errors. Unknowns block a clean verdict; no sites is
``no_sites``, never clean. Identity is stable across line
moves and carries arm indices and a body digest only, never
raw source. Ratchet is tighten-only; a falling total with a
new site is a regression; an unknown scan cannot pass.

Residuals named: deliberate identical arms (a placeholder
for future divergence, a platform split not yet written)
are still findings -- the ratchet baselines them by
identity, it does not bless them; semantically equal but
syntactically different arms (``return 1`` beside
``return True``, reordered independent statements) are not
judged; duplicate conditions and duplicate patterns are
condition-shape / match-shadow territory and are not
rebuilt here; generated code is scanned like any other
source unless excluded by identity.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "identical_if_arms",
    "identical_ternary_arms",
    "identical_match_arms",
    "identical_except_handlers",
)

_EFFECT_NODES = (ast.Call, ast.Await, ast.Yield, ast.YieldFrom,
                 ast.NamedExpr)


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _is_noop(stmt):
    return isinstance(stmt, ast.Pass) or (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant))


def _body_key(body):
    kept = [stmt for stmt in body if not _is_noop(stmt)]
    if not kept:
        return "<noop>"
    return "|".join(ast.dump(stmt) for stmt in kept)


def _expr_key(node):
    return ast.dump(node)


def _refs(body):
    names = set()
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) \
                    and isinstance(node.ctx, ast.Load):
                names.add(node.id)
    return names


def _has_effect(node):
    if node is None:
        return False
    return any(isinstance(n, _EFFECT_NODES)
               for n in ast.walk(node))


def _pattern_captures(pattern):
    names = set()
    for node in ast.walk(pattern):
        if isinstance(node, (ast.MatchAs, ast.MatchStar)) \
                and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
    return names


def _guard_bindings(guard):
    names = set()
    if guard is not None:
        for node in ast.walk(guard):
            if isinstance(node, ast.NamedExpr) \
                    and isinstance(node.target, ast.Name):
                names.add(node.target.id)
    return names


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
        self._visit(tree, "")
        return self

    def _visit(self, node, qual):
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef,
                             ast.ClassDef)):
            qual = qual + node.name + "."
            for child in ast.iter_child_nodes(node):
                self._visit(child, qual)
            return
        if isinstance(node, ast.If):
            self._check_if_chain(node, qual)
            return
        if isinstance(node, ast.IfExp):
            self._check_ternary(node, qual)
            # fall through: nested ternaries in arms/test count too
        elif isinstance(node, ast.Match):
            self._check_match(node, qual)
        elif isinstance(node, (ast.Try, ast.TryStar)):
            self._check_try(node, qual)
        for child in ast.iter_child_nodes(node):
            self._visit(child, qual)

    # -- arm grouping -------------------------------------------------
    def _groups(self, keys):
        groups = {}
        for index, key in enumerate(keys):
            groups.setdefault(key, []).append(index)
        return [idxs for idxs in groups.values() if len(idxs) > 1]

    def _finish_site(self, found, unknown):
        if found:
            if unknown:
                self.counts["unknown"] += 1
        elif unknown:
            self.counts["unknown"] += 1
        else:
            self.counts["safe"] += 1

    # -- if / elif / else ---------------------------------------------
    def _check_if_chain(self, node, qual):
        arms = []          # (test-or-None, body)
        current = node
        while True:
            arms.append((current.test, current.body))
            if len(current.orelse) == 1 \
                    and isinstance(current.orelse[0], ast.If):
                current = current.orelse[0]
                continue
            if current.orelse:
                arms.append((None, current.orelse))
            break
        if len(arms) >= 2:
            self.counts["sites"] += 1
            keys = [_body_key(body) for _, body in arms]
            effect = any(_has_effect(test) for test, _ in arms)
            found = False
            for idxs in self._groups(keys):
                detail = "arms=" + ",".join(map(str, idxs)) \
                    + " condition_effect=" \
                    + ("possible" if effect else "pure")
                self._add("identical_if_arms", qual, node,
                          detail, keys[idxs[0]])
                found = True
            self._finish_site(found, False)
        # nested constructs inside tests and arm bodies
        for test, body in arms:
            if test is not None:
                self._visit(test, qual)
            for stmt in body:
                self._visit(stmt, qual)

    def _check_ternary(self, node, qual):
        self.counts["sites"] += 1
        if _expr_key(node.body) == _expr_key(node.orelse):
            effect = _has_effect(node.test)
            detail = "arms=0,1 condition_effect=" \
                + ("possible" if effect else "pure")
            self._add("identical_ternary_arms", qual, node,
                      detail, _expr_key(node.body))
            self._finish_site(True, False)
        else:
            self._finish_site(False, False)

    def _check_match(self, node, qual):
        if len(node.cases) >= 2:
            self.counts["sites"] += 1
            keys = [_body_key(case.body) for case in node.cases]
            found = False
            unknown = False
            for idxs in self._groups(keys):
                captures = set()
                for i in idxs:
                    captures |= _pattern_captures(
                        node.cases[i].pattern)
                    captures |= _guard_bindings(node.cases[i].guard)
                body_refs = _refs(node.cases[idxs[0]].body)
                shapes = {
                    (ast.dump(node.cases[i].pattern),
                     ast.dump(node.cases[i].guard)
                     if node.cases[i].guard is not None else "")
                    for i in idxs}
                if body_refs & captures and len(shapes) > 1:
                    unknown = True
                    continue
                effect = any(
                    _has_effect(node.cases[i].guard)
                    for i in idxs)
                detail = "arms=" + ",".join(map(str, idxs)) \
                    + " condition_effect=" \
                    + ("possible" if effect else "pure")
                self._add("identical_match_arms", qual, node,
                          detail, keys[idxs[0]])
                found = True
            self._finish_site(found, unknown)

    def _check_try(self, node, qual):
        if len(node.handlers) >= 2:
            self.counts["sites"] += 1
            keys = [_body_key(h.body) for h in node.handlers]
            found = False
            unknown = False
            for idxs in self._groups(keys):
                bound = {node.handlers[i].name for i in idxs
                         if node.handlers[i].name}
                body_refs = _refs(node.handlers[idxs[0]].body)
                shapes = {
                    (ast.dump(node.handlers[i].type)
                     if node.handlers[i].type is not None else "",
                     node.handlers[i].name or "")
                    for i in idxs}
                if body_refs & bound and len(shapes) > 1:
                    unknown = True
                    continue
                detail = "arms=" + ",".join(map(str, idxs))
                self._add("identical_except_handlers", qual,
                          node, detail, keys[idxs[0]])
                found = True
            self._finish_site(found, unknown)

    def _add(self, kind, qual, node, detail, body_key):
        base = f"{self.path}|{qual}|{kind}|{detail}|" \
               f"{_digest(body_key)}"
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
    if result.get("status") in ("unknown", "bad_input",
                                "no_sources", "no_sites"):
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
