"""Implicit-concat ratchet: missing-comma traps in collections.

Pure stdlib over path->text, parse/tokenize only. Python joins
adjacent string literals silently, so a forgotten comma merges
two intended elements into one and nothing complains:

- ``implicit_concat_in_collection``  ``["alpha" "beta", "gamma"]``
  is a two-element list whose first element is ``"alphabeta"``;
  same trap in tuple/set/dict displays, match sequence/mapping
  patterns, and ``Literal["a" "b"]``.
- ``implicit_concat_in_call``  ``send("alpha" "beta", urgent)``
  passes one merged argument where two were intended.

The AST cannot see this (adjacent literals parse as one
constant), so adjacency is proven at token level -- STRING
tokens and f-string units separated only by newlines/comments
-- and then mapped back to the AST node that owns the merged
literal. A group is only a finding where a comma could have
separated siblings: a collection/pattern with at least two
elements (``Literal[...]`` always, since merging there is the
trap itself), or a call with at least two positional arguments.

Counted safe, never findings: a lone literal element/argument,
a group that is the only element/argument (the deliberate
long-string spelling), keyword-argument values, subscript keys,
assignment/return/standalone groups, parenthesised groups
``[("a" "b"), "c"]`` (deliberate marker), and groups nested
inside a larger expression (``"a" "b" + suffix``). Those
deliberate groups are counted separately, not hidden. Unknown
counted, never guessed: parse/tokenize errors (including the
str/bytes adjacency SyntaxError) and adjacent groups that do
not map to an AST literal node. Unknowns block a clean verdict.
The denominator is direct str/bytes/f-string literal elements
and positional arguments examined, named as such; no such sites
is ``no_sites``, never clean. Identity is stable across line
moves and carries a digest of the merged value, never the raw
literal text. Ratchet is tighten-only; a falling total with a
new site is a regression; an unknown scan cannot pass.

Residuals named: a deliberate unparenthesised group among
siblings is flagged (exclusion identity is the marker until a
slice-2 comment marker exists); implicit concat of literals
separated by a backslash continuation is token-adjacent and
covered; string literals built by ``+`` are a different organ.
"""
from __future__ import annotations

import ast
import hashlib
import io
import tokenize

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "implicit_concat_in_collection",
    "implicit_concat_in_call",
)

_FSTRING_START = getattr(tokenize, "FSTRING_START", None)
_FSTRING_END = getattr(tokenize, "FSTRING_END", None)
_SKIP = {tokenize.NL, tokenize.COMMENT, tokenize.INDENT,
         tokenize.DEDENT, tokenize.ENCODING
         if hasattr(tokenize, "ENCODING") else -1}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _literal_units(text):
    """Adjacent-literal groups as (start, end, count, parenthesised).

    A unit is one STRING token or one whole f-string. Units
    separated only by NL/COMMENT tokens are implicitly joined.
    Raises tokenize.TokenError / SyntaxError / IndentationError
    on unparseable input; the caller counts that unknown.
    """
    tokens = list(tokenize.generate_tokens(
        io.StringIO(text).readline))
    # Significant tokens with f-strings collapsed to one unit.
    units = []  # (kind, string, start, end) kind: lit|op|other
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.type in _SKIP:
            i += 1
            continue
        if tok.type == tokenize.STRING:
            units.append(("lit", tok.string, tok.start, tok.end))
            i += 1
        elif _FSTRING_START is not None \
                and tok.type == _FSTRING_START:
            depth = 1
            j = i + 1
            while j < len(tokens) and depth:
                if tokens[j].type == _FSTRING_START:
                    depth += 1
                elif tokens[j].type == _FSTRING_END:
                    depth -= 1
                j += 1
            if depth:
                raise tokenize.TokenError("unterminated f-string")
            units.append(("lit", "<fstring>", tok.start,
                          tokens[j - 1].end))
            i = j
        elif tok.type == tokenize.OP:
            units.append(("op", tok.string, tok.start, tok.end))
            i += 1
        else:
            units.append(("other", tok.string, tok.start, tok.end))
            i += 1
    groups = []
    run = []
    run_start = 0
    for idx, unit in enumerate(units):
        if unit[0] == "lit":
            if not run:
                run_start = idx
            run.append(unit)
            continue
        if len(run) >= 2:
            groups.append((run, run_start, idx))
        run = []
    if len(run) >= 2:
        groups.append((run, run_start, len(units)))
    out = []
    for run, pos, after_idx in groups:
        start = run[0][2]
        end = run[-1][3]
        before = units[pos - 1] if pos > 0 else None
        after = units[after_idx] if after_idx < len(units) else None
        parenthesised = bool(
            before and before[0] == "op" and before[1] == "("
            and after and after[0] == "op" and after[1] == ")")
        out.append((start, end, len(run), parenthesised))
    return out


def _is_literal_node(node):
    if isinstance(node, ast.JoinedStr):
        return True
    return isinstance(node, ast.Constant) \
        and isinstance(node.value, (str, bytes))


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "deliberate": 0}
        self.seen = {}

    def run(self):
        try:
            tree = ast.parse(self.text)
            groups = _literal_units(self.text)
        except (SyntaxError, ValueError, tokenize.TokenError,
                IndentationError):
            self.counts["unknown"] += 1
            return self
        parents = {}
        quals = {}
        self._index(tree, "", parents, quals)
        # Direct literal sites: elements / positional arguments.
        site_nodes = {}  # id(node) -> (context, siblings)
        for node in ast.walk(tree):
            if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
                for elt in node.elts:
                    if _is_literal_node(elt):
                        site_nodes[id(elt)] = (
                            type(node).__name__.lower(),
                            len(node.elts))
            elif isinstance(node, ast.Dict):
                for key in node.keys:
                    if key is not None and _is_literal_node(key):
                        site_nodes[id(key)] = (
                            "dict_key", len(node.keys))
                for value in node.values:
                    if _is_literal_node(value):
                        site_nodes[id(value)] = (
                            "dict_value", len(node.values))
            elif isinstance(node, ast.Call):
                for arg in node.args:
                    if _is_literal_node(arg):
                        site_nodes[id(arg)] = (
                            "call", len(node.args))
            elif isinstance(node, ast.MatchSequence):
                for pat in node.patterns:
                    if isinstance(pat, ast.MatchValue) \
                            and _is_literal_node(pat.value):
                        site_nodes[id(pat.value)] = (
                            "match_sequence", len(node.patterns))
            elif isinstance(node, ast.MatchMapping):
                for key in node.keys:
                    if _is_literal_node(key):
                        site_nodes[id(key)] = (
                            "match_mapping", len(node.keys))
            elif isinstance(node, ast.Subscript) \
                    and isinstance(node.value, ast.Name) \
                    and node.value.id == "Literal":
                elts = node.slice.elts if isinstance(
                    node.slice, ast.Tuple) else [node.slice]
                for elt in elts:
                    if _is_literal_node(elt):
                        # Literal[...] merging is the trap even
                        # with no other element.
                        site_nodes[id(elt)] = ("literal", 2)
        self.counts["sites"] = len(site_nodes)
        # Map each adjacent group to its owning literal node by
        # exact span. AST spans for a merged constant cover the
        # whole group.
        by_span = {}
        for node in ast.walk(tree):
            if _is_literal_node(node) and hasattr(node, "lineno"):
                by_span[(node.lineno, node.col_offset,
                         node.end_lineno, node.end_col_offset)] \
                    = node
        flagged = set()
        for start, end, count, parenthesised in groups:
            node = by_span.get((start[0], start[1], end[0], end[1]))
            if node is None:
                self.counts["unknown"] += 1
                continue
            site = site_nodes.get(id(node))
            if parenthesised or site is None or site[1] < 2:
                self.counts["deliberate"] += 1
                continue
            context = site[0]
            kind = "implicit_concat_in_call" if context == "call" \
                else "implicit_concat_in_collection"
            value = node.value if isinstance(node, ast.Constant) \
                else "<fstring>"
            if isinstance(value, bytes):
                value = value.decode("utf-8", "replace")
            detail = f"{context}:{count}_literals:" \
                     f"{_digest(str(value))}"
            self._add(kind, quals.get(id(node), ""), node, detail)
            flagged.add(id(node))
        self.counts["safe"] = self.counts["sites"] - len(flagged)
        return self

    def _index(self, node, qual, parents, quals):
        quals[id(node)] = qual
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
            child_qual = qual
            if isinstance(child, (ast.FunctionDef,
                                  ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                child_qual = qual + child.name + "."
            self._index(child, child_qual, parents, quals)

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
    counts = {"sites": 0, "safe": 0, "unknown": 0, "deliberate": 0,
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
