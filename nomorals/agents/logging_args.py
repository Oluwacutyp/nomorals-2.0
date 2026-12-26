"""Logging-call argument ratchet (Workshop 49, pure slice).

Statically finds proven-logger calls whose message is built eagerly
(f-string / ``.format`` / concatenation / ``%``) before the level check,
whose lazy ``%`` placeholders disagree with the supplied arguments,
``exception``/``exc_info`` used outside an ``except`` block, non-integer
levels, and ``extra=`` mappings that collide with ``LogRecord`` keys.
Lazy ``logger.info("x %s", value)`` is the counted-safe shape.

Pure stdlib over ``path -> text``; parses, never imports or executes.
Unproven receivers (a bare ``log.info`` with no provenance) and dynamic
shapes are counted ``unknown``, never guessed.  No wiring, no census.
"""
from __future__ import annotations

import ast
import hashlib
import re
from collections import Counter
from typing import Any, Mapping

__all__ = ["scan_logging_args", "ratchet_logging_args", "KINDS"]

KINDS = (
    "eager_fstring", "eager_format", "eager_concat", "eager_percent",
    "arg_mismatch", "exception_outside_except", "non_int_level",
    "extra_key_collision", "extra_not_mapping",
)
_LEVELS = {"debug", "info", "warning", "warn", "error", "critical",
           "exception", "log"}
_RESERVED = frozenset({
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName",
    "processName", "process", "message", "asctime", "taskName",
})
_PLACEHOLDER = re.compile(
    r"%(?:\((?P<key>[^)]+)\))?[#0\- +]*\d*(?:\.\d+)?[diouxXeEfFgGcrsa%]")
_FACTORIES = {"getLogger", "get_logger", "child_logger"}


def _is_test(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


class _File:
    def __init__(self, path: str, tree: ast.Module) -> None:
        self.path, self.tree = path, tree
        self.logging_mods: set[str] = set()      # names bound to logging module
        self.factories: set[str] = set()         # proven logger factories
        self.logger_types: set[str] = set()      # Logger annotation names
        self.shadowed: set[str] = set()          # rebound provenance names
        self.attrs: set[str] = set()             # self.<attr> proven loggers
        self.findings: list[dict[str, Any]] = []
        self.counts: Counter = Counter()
        self._collect_imports(tree)

    def _collect_imports(self, tree: ast.Module) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name == "logging":
                        self.logging_mods.add(a.asname or "logging")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                for a in node.names:
                    bound = a.asname or a.name
                    if mod == "logging" and a.name == "getLogger":
                        self.factories.add(bound)
                    elif mod == "logging" and a.name in ("Logger", "LoggerAdapter"):
                        self.logger_types.add(bound)
                    elif mod.endswith("logging_setup") and a.name in _FACTORIES:
                        self.factories.add(bound)
        # module-level rebinding of a provenance name shadows it file-wide
        for node in tree.body:
            targets: list[ast.expr] = []
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and t.id in (
                        self.logging_mods | self.factories):
                    self.shadowed.add(t.id)

    # -- provenance -----------------------------------------------------
    def _is_factory_call(self, node: ast.expr, shadow: set[str], proven: set[str] | None = None) -> bool:
        if not isinstance(node, ast.Call):
            return False
        f = node.func
        if isinstance(f, ast.Name):
            return f.id in self.factories and f.id not in shadow
        if isinstance(f, ast.Attribute) and f.attr in _FACTORIES:
            return (isinstance(f.value, ast.Name)
                    and f.value.id in self.logging_mods
                    and f.value.id not in shadow)
        if isinstance(f, ast.Attribute) and f.attr == "getChild":
            return self._proven(f.value, proven or set(), shadow)
        if isinstance(f, ast.Name) and f.id in self.logger_types and node.args:
            return self._proven(node.args[0], proven or set(), shadow)
        if isinstance(f, ast.Attribute) and f.attr == 'LoggerAdapter' and isinstance(f.value, ast.Name) and f.value.id in self.logging_mods and node.args:
            return self._proven(node.args[0], proven or set(), shadow)
        return False

    def _annotation_is_logger(self, ann: ast.expr | None) -> bool:
        if ann is None:
            return False
        if isinstance(ann, ast.Name):
            return ann.id in self.logger_types
        if isinstance(ann, ast.Attribute):
            return (ann.attr in ("Logger", "LoggerAdapter")
                    and isinstance(ann.value, ast.Name)
                    and ann.value.id in self.logging_mods)
        if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
            return ann.value.split(".")[-1] in ("Logger", "LoggerAdapter")
        return False

    def _proven(self, node: ast.expr, proven: set[str],
                shadow: set[str]) -> bool:
        if isinstance(node, ast.Name):
            return node.id in proven
        if isinstance(node, ast.Attribute):
            if (isinstance(node.value, ast.Name)
                    and node.value.id == "self" and node.attr in self.attrs):
                return True
            return False
        return self._is_factory_call(node, shadow, proven)

    # -- main walk ------------------------------------------------------
    def run(self) -> None:
        self._walk_body(self.tree.body, "<module>", set(), set(), 0, frozenset())

    def _walk_body(self, body, qual, proven, shadow, except_depth, guards):
        proven, shadow = set(proven), set(shadow)
        for node in body:
            self._walk(node, qual, proven, shadow, except_depth, guards)

    def _walk(self, node, qual, proven, shadow, except_depth, guards):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inner_p, inner_s = set(proven), set(shadow)
            args = node.args
            for a in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
                if self._annotation_is_logger(a.annotation):
                    inner_p.add(a.arg)
                elif a.arg in self.logging_mods | self.factories:
                    inner_s.add(a.arg)
            if args.vararg and args.vararg.arg in self.logging_mods:
                inner_s.add(args.vararg.arg)
            if args.kwarg and args.kwarg.arg in self.logging_mods:
                inner_s.add(args.kwarg.arg)
            for dec in node.decorator_list:
                self._walk(dec, qual, proven, shadow, except_depth, guards)
            # a nested function does not inherit the except context
            self._walk_body(node.body, f"{qual}.{node.name}" if qual != "<module>"
                            else node.name, inner_p, inner_s, 0, frozenset())
            return
        if isinstance(node, ast.ClassDef):
            for stmt in node.body:
                self._walk(stmt, f"{qual}.{node.name}" if qual != "<module>"
                           else node.name, proven, shadow, except_depth, guards)
            return
        if isinstance(node, ast.ExceptHandler):
            self._walk_body(node.body, qual, proven, shadow,
                            except_depth + 1, guards)
            return
        if isinstance(node, ast.If):
            self._walk(node.test, qual, proven, shadow, except_depth, guards)
            extra = set()
            for sub in ast.walk(node.test):
                if (isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Attribute)
                        and sub.func.attr == "isEnabledFor"):
                    extra.add(ast.dump(sub.func.value))
            self._walk_body(node.body, qual, proven, shadow, except_depth,
                            guards | extra)
            self._walk_body(node.orelse, qual, proven, shadow, except_depth,
                            guards)
            return
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if value is not None:
                self._walk(value, qual, proven, shadow, except_depth, guards)
            ann = node.annotation if isinstance(node, ast.AnnAssign) else None
            for t in targets:
                if isinstance(t, ast.Name):
                    if value is not None and (self._is_factory_call(value, shadow, proven)
                                              or self._proven(value, proven, shadow)
                                              or self._annotation_is_logger(ann)):
                        proven.add(t.id)
                    elif t.id in self.logging_mods | self.factories:
                        shadow.add(t.id)
                        proven.discard(t.id)
                    elif t.id in proven and value is not None:
                        proven.discard(t.id)  # rebound to unproven value
                elif (isinstance(t, ast.Attribute)
                      and isinstance(t.value, ast.Name)
                      and t.value.id == "self" and value is not None
                      and (self._is_factory_call(value, shadow, proven)
                           or self._proven(value, proven, shadow))):
                    self.attrs.add(t.attr)
            return
        if isinstance(node, ast.Call):
            self._maybe_log_call(node, qual, proven, shadow, except_depth, guards)
        for child in ast.iter_child_nodes(node):
            self._walk(child, qual, proven, shadow, except_depth, guards)

    # -- one call -------------------------------------------------------
    def _flag(self, kind, qual, node, detail):
        digest = hashlib.sha256(ast.dump(node).encode()).hexdigest()[:8]
        ident = f"{self.path}:{qual}:{kind}:{digest}"
        same = sum(1 for f in self.findings if f["identity"] == ident)
        if same:
            ident = f"{ident}#{same + 1}"
        self.findings.append({"identity": ident, "kind": kind,
                              "path": self.path, "qualname": qual,
                              "line": getattr(node, "lineno", None),
                              "detail": detail})
        self.counts["flagged"] += 1

    def _maybe_log_call(self, node, qual, proven, shadow, except_depth, guards):
        f = node.func
        if not isinstance(f, ast.Attribute) or f.attr not in _LEVELS:
            return
        receiver, method = f.value, f.attr
        module_call = (isinstance(receiver, ast.Name)
                       and receiver.id in self.logging_mods
                       and receiver.id not in shadow)
        if not module_call and not self._proven(receiver, proven, shadow):
            # plausible logger shape but unproven: counted, never guessed
            if isinstance(receiver, (ast.Name, ast.Attribute)):
                self.counts["unknown"] += 1
            return
        self.counts["calls"] += 1
        args = list(node.args)
        if method == "log":
            if not args:
                self.counts["unknown"] += 1
                return
            level, args = args[0], args[1:]
            if isinstance(level, ast.Constant) and not isinstance(level.value, int) \
                    or isinstance(level, ast.Constant) and isinstance(level.value, bool):
                self._flag("non_int_level", qual, node,
                           f"level literal {level.value!r} is not an int")
            elif isinstance(level, ast.Constant):
                self.counts["safe"] += 1
            else:
                self.counts["unknown"] += 1  # bound level: not guessed
        if not args:
            self.counts["unknown"] += 1
            return
        msg, rest = args[0], args[1:]
        guarded = ast.dump(receiver) in guards
        eager = self._eager_kind(msg)
        if eager and not guarded:
            self._flag(eager, qual, node,
                       "message built before the level check")
        elif eager:
            self.counts["safe"] += 1  # isEnabledFor-guarded eager build
        else:
            self._check_lazy(msg, rest, node, qual)
        # exception / exc_info outside except
        exc_kw = next((k for k in node.keywords if k.arg == "exc_info"), None)
        wants_exc = method == "exception" or (
            exc_kw is not None and isinstance(exc_kw.value, ast.Constant)
            and bool(exc_kw.value.value))
        if wants_exc and except_depth == 0:
            self._flag("exception_outside_except", qual, node,
                       "no active exception to attach")
        elif wants_exc:
            self.counts["safe"] += 1
        if exc_kw is not None and not isinstance(exc_kw.value, ast.Constant):
            self.counts["unknown"] += 1
        # extra= mapping
        extra_kw = next((k for k in node.keywords if k.arg == "extra"), None)
        if extra_kw is not None:
            self._check_extra(extra_kw.value, node, qual)

    def _eager_kind(self, msg: ast.expr) -> str | None:
        if isinstance(msg, ast.JoinedStr):
            if any(isinstance(v, ast.FormattedValue) for v in msg.values):
                return "eager_fstring"
            return None
        if isinstance(msg, ast.Call) and isinstance(msg.func, ast.Attribute) \
                and msg.func.attr in ("format", "format_map"):
            return "eager_format"
        if isinstance(msg, ast.BinOp) and isinstance(msg.op, ast.Add):
            leaves = [msg.left, msg.right]
            if any(isinstance(x, (ast.JoinedStr,)) or
                   (isinstance(x, ast.Constant) and isinstance(x.value, str))
                   for x in leaves) and not all(
                       isinstance(x, ast.Constant) for x in leaves):
                return "eager_concat"
            return None
        if isinstance(msg, ast.BinOp) and isinstance(msg.op, ast.Mod):
            if isinstance(msg.left, ast.Constant) and isinstance(msg.left.value, str):
                return "eager_percent"
        return None

    def _check_lazy(self, msg, rest, node, qual):
        if any(isinstance(a, ast.Starred) for a in rest):
            self.counts["unknown"] += 1
            return
        if not (isinstance(msg, ast.Constant) and isinstance(msg.value, str)):
            # bound/dynamic message: placeholder agreement unprovable
            self.counts["unknown" if rest else "safe"] += 1
            return
        keys, positional = [], 0
        for m in _PLACEHOLDER.finditer(msg.value):
            token = m.group(0)
            if token.endswith("%%"):
                continue
            if m.group("key"):
                keys.append(m.group("key"))
            else:
                positional += 1
        if keys and positional:
            self._flag("arg_mismatch", qual, node,
                       "mixed mapping and positional placeholders")
            return
        if keys:
            if len(rest) != 1:
                self._flag("arg_mismatch", qual, node,
                           f"{len(keys)} mapping placeholders, {len(rest)} args")
            elif isinstance(rest[0], ast.Dict) and all(
                    isinstance(k, ast.Constant) for k in rest[0].keys):
                supplied = {k.value for k in rest[0].keys if k is not None}
                if supplied != set(keys):
                    self._flag("arg_mismatch", qual, node,
                               f"mapping keys {sorted(supplied)} != "
                               f"placeholders {sorted(set(keys))}")
                else:
                    self.counts["safe"] += 1
            else:
                self.counts["unknown"] += 1  # mapping supplied dynamically
            return
        if positional != len(rest):
            self._flag("arg_mismatch", qual, node,
                       f"{positional} placeholders, {len(rest)} args")
        else:
            self.counts["safe"] += 1

    def _check_extra(self, value, node, qual):
        if isinstance(value, ast.Dict):
            keys = [k.value for k in value.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)]
            if len(keys) != len(value.keys):
                self.counts["unknown"] += 1
                return
            bad = sorted(set(keys) & _RESERVED)
            if bad:
                self._flag("extra_key_collision", qual, node,
                           f"extra keys collide with LogRecord: {bad}")
            else:
                self.counts["safe"] += 1
        elif isinstance(value, ast.Constant) or isinstance(
                value, (ast.List, ast.Tuple, ast.Set)):
            self._flag("extra_not_mapping", qual, node,
                       "extra= must be a mapping")
        else:
            self.counts["unknown"] += 1


def scan_logging_args(sources: Any, *, exclude_tests: bool = False,
                      exclusions: Any = ()) -> dict[str, Any]:
    """Scan ``path -> text`` sources.  Never a bare empty success."""
    if not isinstance(sources, Mapping) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input",
                "detail": "sources must be a mapping of path -> text",
                "findings": [], "counts": {}}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "counts": {}}
    try:
        excluded_ids = set(exclusions)
    except TypeError:
        return {"verdict": "bad_input", "detail": "exclusions not iterable",
                "findings": [], "counts": {}}
    counts: Counter = Counter()
    findings: list[dict[str, Any]] = []
    for path in sorted(sources):
        if exclude_tests and _is_test(path):
            counts["exempt_files"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            counts["unknown"] += 1
            counts["parse_errors"] += 1
            continue
        f = _File(path, tree)
        f.run()
        counts.update(f.counts)
        findings.extend(f.findings)
    kept, excluded = [], 0
    for item in findings:
        if item["identity"] in excluded_ids:
            excluded += 1
        else:
            kept.append(item)
    used = {f["identity"] for f in findings} & excluded_ids
    counts["excluded"] = excluded
    counts["flagged"] = len(kept)
    by_kind = Counter(f["kind"] for f in kept)
    if counts["calls"] == 0 and counts["unknown"] == 0:
        verdict = "no_log_sites"
    elif kept:
        verdict = "findings"
    elif counts["unknown"]:
        verdict = "unknown"
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": kept,
            "counts": dict(counts), "by_kind": dict(by_kind),
            "unused_exclusions": sorted(excluded_ids - used)}


def ratchet_logging_args(scan: Any, baseline: Any) -> dict[str, Any]:
    """Tighten-only ratchet over finding identities.

    ``baseline`` is a mapping identity -> count or an iterable of
    identities.  A falling total with a new identity still regresses;
    an unknown scan can never pass.
    """
    if not isinstance(scan, Mapping) or "verdict" not in scan:
        return {"verdict": "bad_input", "detail": "scan malformed"}
    if isinstance(baseline, Mapping):
        if not all(isinstance(k, str) and isinstance(v, int)
                   for k, v in baseline.items()):
            return {"verdict": "bad_input", "detail": "baseline malformed"}
        base = Counter(baseline)
    elif isinstance(baseline, (str, bytes)):
        return {"verdict": "bad_input", "detail": "baseline malformed"}
    else:
        try:
            base = Counter(baseline)
        except TypeError:
            return {"verdict": "bad_input", "detail": "baseline malformed"}
    if scan["verdict"] in ("bad_input", "no_sources", "no_log_sites",
                           "unknown"):
        return {"verdict": "unknown", "detail": f"scan verdict {scan['verdict']}",
                "new": [], "stale": sorted(base)}
    live = Counter(f["identity"] for f in scan.get("findings", []))
    new = sorted(i for i in live if live[i] > base.get(i, 0))
    stale = sorted(i for i in base if base[i] > live.get(i, 0))
    return {"verdict": "regression" if new else "ok",
            "new": new, "stale": stale,
            "live_total": sum(live.values()),
            "baseline_total": sum(base.values())}
