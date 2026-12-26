"""Permissive-mode ratchet: file modes that hand write access away.

Pure stdlib over path->text, parse only. Finds mode-setting sites
whose literal form alone grants more than the owner intended:

- ``chmod_world_writable``  ``os.chmod(p, 0o777)`` / ``0o666`` /
  ``Path(p).chmod(0o757)``: the other-write bit is set, so any local
  user can rewrite the file (or replace entries in the directory).
- ``chmod_setuid_setgid``  ``os.chmod(p, 0o4755)``: setuid/setgid
  bits spelled into a literal mode.
- ``open_world_writable_mode``  ``os.open(p, flags, 0o666)``: the
  creation mode itself is world-writable before umask masking.
- ``mkdir_world_writable_mode``  ``os.mkdir(p, 0o777)`` /
  ``os.makedirs(p, mode=0o777)`` / ``Path(p).mkdir(mode=0o777)``.
- ``umask_leaves_world_write``  ``os.umask(0)`` (or any literal mask
  that fails to mask other-write): every file created afterwards
  inherits the permissive default.
- ``mode_string_literal``  ``os.chmod(p, "777")``: a string mode is
  a TypeError at runtime and a permissive intent on the page.

Mode expressions are evaluated only when provable: integer literals,
``stat.S_*`` constants, and ``|``/``&``/``+``/``~`` combinations of
those (so ``0o777 & ~0o022`` is counted safe, ``stat.S_IRWXU |
stat.S_IWOTH`` is flagged). Counted safe, never flagged: modes
without other-write (``0o600``/``0o640``/``0o644``/``0o750``/
``0o755``), group-writable-only modes (counted separately), umasks
that mask other-write (``0o022``/``0o077``), ``os.open``/``mkdir``
with no mode argument (umask-masked default, counted separately).

Unknown counted, never guessed: non-literal modes (names, calls,
arithmetic on unproven values), bool modes, negative modes,
shadowed ``os``/``stat``/``Path``, unproven module receivers,
``.chmod``/``.mkdir`` on receivers not proven to be paths, star or
unexpected keyword shapes, bad arity, parse errors. Unknowns block
a clean verdict. No sites at all is ``no_sites``, never clean.
Identity is stable across line moves. Ratchet is tighten-only; a
falling total with a new site is a regression; an unknown scan
cannot pass.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "chmod_world_writable",
    "chmod_setuid_setgid",
    "open_world_writable_mode",
    "mkdir_world_writable_mode",
    "umask_leaves_world_write",
    "mode_string_literal",
)

_OTHER_WRITE = 0o002
_GROUP_WRITE = 0o020
_SETID = 0o6000

_STAT_CONSTANTS = {
    "S_ISUID": 0o4000, "S_ISGID": 0o2000, "S_ISVTX": 0o1000,
    "S_IRWXU": 0o700, "S_IRUSR": 0o400, "S_IWUSR": 0o200,
    "S_IXUSR": 0o100, "S_IRWXG": 0o070, "S_IRGRP": 0o040,
    "S_IWGRP": 0o020, "S_IXGRP": 0o010, "S_IRWXO": 0o007,
    "S_IROTH": 0o004, "S_IWOTH": 0o002, "S_IXOTH": 0o001,
}

_OS_FUNCS = {"chmod", "open", "mkdir", "makedirs", "umask"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _imports(tree):
    """Local name -> ('os'|'stat'|'pathlib', attr-or-None) for proven
    imports; also the set of module-level bound names."""
    proven = {}
    bound = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        bound.add(n.id)
        elif isinstance(node, ast.AnnAssign) \
                and isinstance(node.target, ast.Name):
            bound.add(node.target.id)
        elif isinstance(node, ast.Import):
            for a in node.names:
                local = a.asname or a.name.split(".")[0]
                bound.add(local)
                if a.name in ("os", "stat") and a.asname is None:
                    proven[local] = (a.name, None)
                elif a.name in ("os", "stat"):
                    proven[local] = (a.name, None)
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                local = a.asname or a.name
                bound.add(local)
                if node.module == "os" and a.name in _OS_FUNCS:
                    proven[local] = ("os", a.name)
                elif node.module == "stat" and a.name in _STAT_CONSTANTS:
                    proven[local] = ("stat", a.name)
                elif node.module == "pathlib" and a.name in (
                        "Path", "PosixPath", "WindowsPath"):
                    proven[local] = ("pathlib", "Path")
    return proven, bound


def _eval_mode(node, proven, shadow):
    """Provable integer mode, or None when unproven. Bool and
    negative literals are unproven, never guessed."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) \
                or not isinstance(node.value, int) \
                or node.value < 0:
            return None
        return node.value
    if isinstance(node, ast.Attribute) \
            and isinstance(node.value, ast.Name) \
            and node.value.id not in shadow \
            and proven.get(node.value.id) == ("stat", None) \
            and node.attr in _STAT_CONSTANTS:
        return _STAT_CONSTANTS[node.attr]
    if isinstance(node, ast.Name) and node.id not in shadow:
        target = proven.get(node.id)
        if target and target[0] == "stat" and target[1]:
            return _STAT_CONSTANTS[target[1]]
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
        inner = _eval_mode(node.operand, proven, shadow)
        return None if inner is None else ~inner
    if isinstance(node, ast.BinOp) and isinstance(
            node.op, (ast.BitOr, ast.BitAnd, ast.Add)):
        left = _eval_mode(node.left, proven, shadow)
        right = _eval_mode(node.right, proven, shadow)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.BitOr):
            return left | right
        if isinstance(node.op, ast.BitAnd):
            return left & right
        return left + right
    return None


class _Scanner(ast.NodeVisitor):
    def __init__(self, path, tree):
        self.path = path
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "group_writable": 0, "default_mode": 0}
        self.qualname = []
        self.proven, bound = _imports(tree)
        # Names bound at module level but not proven imports shadow
        # the spellings this scanner would otherwise trust.
        self.module_shadow = {
            n for n in bound
            if n in ("os", "stat", "Path") and n not in self.proven}
        self.scope_shadow = [set(self.module_shadow)]
        self._seen = {}

    def _add(self, kind, node):
        expr = ast.dump(node, annotate_fields=True,
                        include_attributes=False)
        qual = ".".join(self.qualname) or "<module>"
        identity = f"{self.path}:{qual}:{kind}:{_digest(expr)}"
        n = self._seen.get(identity, 0)
        self._seen[identity] = n + 1
        if n:
            identity = f"{identity}#{n + 1}"
        self.findings.append({"identity": identity, "kind": kind,
                              "path": self.path, "qualname": qual,
                              "line": getattr(node, "lineno", 0)})

    def _function(self, node):
        args = node.args
        all_args = list(args.posonlyargs) + list(args.args) \
            + list(args.kwonlyargs)
        params = {a.arg for a in all_args}
        if args.vararg:
            params.add(args.vararg.arg)
        if args.kwarg:
            params.add(args.kwarg.arg)
        tracked = {"os", "stat", "Path"} | set(self.proven)
        shadow = set(self.scope_shadow[-1]) | (params & tracked)
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) \
                    and n.id in tracked:
                shadow.add(n.id)
        self.scope_shadow.append(shadow)
        self.qualname.append(node.name)
        self.generic_visit(node)
        self.qualname.pop()
        self.scope_shadow.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node):
        self.qualname.append(node.name)
        self.generic_visit(node)
        self.qualname.pop()

    # -- classification ----------------------------------------------
    def _classify_mode(self, node, call, kind_ww, allow_setid=False):
        """node is the mode expression of call. Exactly one of
        finding / safe / unknown is counted by the caller having
        already counted the site."""
        shadow = self.scope_shadow[-1]
        if isinstance(node, ast.Constant) \
                and isinstance(node.value, str):
            self._add("mode_string_literal", call)
            return
        mode = _eval_mode(node, self.proven, shadow)
        if mode is None:
            self.counts["unknown"] += 1
            return
        if allow_setid and mode & _SETID:
            self._add("chmod_setuid_setgid", call)
            return
        if mode & _OTHER_WRITE:
            self._add(kind_ww, call)
            return
        self.counts["safe"] += 1
        if mode & _GROUP_WRITE:
            self.counts["group_writable"] += 1

    def _mode_arg(self, node, pos_index):
        """(mode_node_or_None, shape_ok). Keyword ``mode=`` wins."""
        if any(isinstance(a, ast.Starred) for a in node.args):
            return None, False
        for kw in node.keywords:
            if kw.arg == "mode":
                return kw.value, True
            if kw.arg is None:
                return None, False
        if len(node.args) > pos_index:
            return node.args[pos_index], True
        return None, True

    def _os_call(self, func_name, node):
        """A proven os.<func> (or from-os import) call."""
        shadow = self.scope_shadow[-1]
        if func_name == "umask":
            self.counts["sites"] += 1
            if node.keywords or len(node.args) != 1 or any(
                    isinstance(a, ast.Starred) for a in node.args):
                self.counts["unknown"] += 1
                return
            mask = _eval_mode(node.args[0], self.proven, shadow)
            if mask is None:
                self.counts["unknown"] += 1
            elif mask & _OTHER_WRITE:
                self.counts["safe"] += 1
            else:
                self._add("umask_leaves_world_write", node)
            return
        if func_name == "chmod":
            self.counts["sites"] += 1
            mode, ok = self._mode_arg(node, 1)
            if not ok or mode is None or len(node.args) > 3:
                self.counts["unknown"] += 1
                return
            self._classify_mode(mode, node, "chmod_world_writable",
                                allow_setid=True)
            return
        if func_name == "open":
            # Only a site when a mode is spelled (3rd positional or
            # mode=); the umask-masked default is counted separately
            # only when flags are present, else it is not our shape.
            mode, ok = self._mode_arg(node, 2)
            if mode is None and ok and len(node.args) >= 2:
                self.counts["sites"] += 1
                self.counts["safe"] += 1
                self.counts["default_mode"] += 1
                return
            if mode is None:
                return
            self.counts["sites"] += 1
            if not ok:
                self.counts["unknown"] += 1
                return
            self._classify_mode(mode, node, "open_world_writable_mode")
            return
        if func_name in ("mkdir", "makedirs"):
            mode, ok = self._mode_arg(node, 1)
            self.counts["sites"] += 1
            if not ok:
                self.counts["unknown"] += 1
            elif mode is None:
                self.counts["safe"] += 1
                self.counts["default_mode"] += 1
            else:
                self._classify_mode(mode, node,
                                    "mkdir_world_writable_mode")
            return

    def _proven_path_receiver(self, node):
        shadow = self.scope_shadow[-1]
        return isinstance(node, ast.Call) \
            and isinstance(node.func, ast.Name) \
            and node.func.id not in shadow \
            and self.proven.get(node.func.id) == ("pathlib", "Path")

    def visit_Call(self, node):
        func = node.func
        shadow = self.scope_shadow[-1]
        if isinstance(func, ast.Attribute) and func.attr in _OS_FUNCS \
                and isinstance(func.value, ast.Name) \
                and (func.value.id == "os"
                     or self.proven.get(func.value.id) == ("os", None)):
            recv = func.value.id
            if recv not in shadow \
                    and self.proven.get(recv) == ("os", None):
                self._os_call(func.attr, node)
            else:
                # Spelled os.<func> but os is shadowed/unproven.
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
        elif isinstance(func, ast.Name):
            target = self.proven.get(func.id)
            if target and target[0] == "os" and target[1] \
                    and func.id not in shadow:
                self._os_call(target[1], node)
        elif isinstance(func, ast.Attribute) \
                and func.attr in ("chmod", "mkdir"):
            # Both Path.chmod(mode) and Path.mkdir(mode, ...) take
            # the mode as first positional.
            mode, ok = self._mode_arg(node, 0)
            # Path.mkdir's first positional is mode; parents/exist_ok
            # are keywords. Only count when a mode is spelled or the
            # receiver is a proven Path.
            if self._proven_path_receiver(func.value):
                self.counts["sites"] += 1
                if not ok:
                    self.counts["unknown"] += 1
                elif mode is None:
                    self.counts["safe"] += 1
                    self.counts["default_mode"] += 1
                elif func.attr == "chmod":
                    self._classify_mode(mode, node,
                                        "chmod_world_writable",
                                        allow_setid=True)
                else:
                    self._classify_mode(mode, node,
                                        "mkdir_world_writable_mode")
            elif mode is not None:
                # A spelled mode on an unproven receiver: unknown,
                # never guessed to be a path.
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
        self.generic_visit(node)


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
              "group_writable": 0, "default_mode": 0,
              "exempt_tests": 0, "excluded": 0, "files": 0}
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
    elif counts["sites"] == 0 and counts["unknown"] == 0:
        status = "no_sites"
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
                                "no_sites"):
        return {"status": "unknown", "new": [], "stale": [],
                "detail": f"scan status {result.get('status')} cannot pass"}
    live = {f["identity"] for f in result["findings"]}
    base = set(baseline)
    new = sorted(live - base)
    stale = sorted(base - live)
    return {"status": "regression" if new else "ok", "new": new,
            "stale": stale, "live": len(live), "baseline": len(base)}
