"""Path-join-absolute ratchet: components that discard the prefix.

Pure stdlib over path->text, parse only. ``os.path.join(base,
"/etc/passwd")`` does not join under ``base`` at all: an
absolute later component discards every earlier component, so
a join written as containment silently becomes the absolute
path. The same law holds for ``pathlib``: ``Path(base) /
"/etc"``, ``Path(base, "/etc")`` and ``p.joinpath("/etc")``
all drop ``base``. On Windows flavours a drive or UNC later
component (``C:\\x``, ``C:x``, ``\\\\server\\share``) discards
or re-roots the prefix too, which is a portability trap in
``os.path``/``Path`` code whose flavour is the host's.

Kinds:
- ``absolute_component_discards_prefix``  a provably absolute
  literal (or literal ``Path``) component after the first.
- ``windows_drive_component``  a drive/drive-relative literal
  component after the first, in a windows or host flavour.
- ``unc_component``  a UNC literal component after the first,
  in a windows or host flavour.
- ``invalid_join_call``  ``join()`` with no arguments or with
  keyword arguments: a shape that can only raise ``TypeError``.

Recognised shapes (the denominator, named as such):
``os.path.join`` / ``posixpath.join`` / ``ntpath.join`` (import
aliases tracked, ``from os.path import join`` included),
``Path``/``PurePath``/``PosixPath``/``WindowsPath``/
``PurePosixPath``/``PureWindowsPath`` constructors (aliases
tracked), ``.joinpath(...)`` calls, and ``/`` division whose
left side is provably a path expression (a recognised
constructor, a ``joinpath`` call, or a division chain rooted
in one). A site is a recognised shape carrying at least one
provably literal component after the first, or an invalid
join shape; a join whose later components are all dynamic is
counted ``dynamic_skipped``, never guessed either way, because
whether it discards depends on a runtime value this organ
does not track. Counted safe: an absolute first component
(the intended root), relative/empty/dot literals after it,
and a drive-looking literal in a proven posix flavour, where
it is an ordinary relative name. Unknown counted, never
guessed: a splat that could carry components (unless a later
literal already proves the discard), a rebound ``os``/
``posixpath``/``ntpath``/path-class name, a ``joinpath`` on a
literal receiver, and parse errors. Unknowns block a clean
verdict; no sites is ``no_sites``, never clean. Identity is
stable across line moves and carries no raw literal text.
Ratchet is tighten-only; a falling total with a new site is
a regression; an unknown scan cannot pass.

Residuals named: a dynamic component that is absolute at
runtime is the bigger containment hole and is counted, not
found -- a runtime guard (resolve-and-check containment) is
the slice-2 door, not this ratchet; ``..`` components escape
by climbing rather than discarding and are a different
organ; a custom class with a ``joinpath`` method is treated
as path-shaped by name, so its findings are reviewable, not
proven; deliberate re-rooting is still a finding -- the
ratchet baselines it by identity, it does not bless it.
"""
from __future__ import annotations

import ast
import hashlib
import re

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "absolute_component_discards_prefix",
    "windows_drive_component",
    "unc_component",
    "invalid_join_call",
)

_PATH_CLASSES = {
    "Path": "host", "PurePath": "host",
    "PosixPath": "posix", "PurePosixPath": "posix",
    "WindowsPath": "windows", "PureWindowsPath": "windows",
}
_JOIN_MODULES = {"os.path": "host", "posixpath": "posix",
                 "ntpath": "windows"}
_DRIVE = re.compile(r"^[A-Za-z]:")


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _literal(node):
    """Provable str/bytes literal value, else None.

    Folds literal concatenation and placeholder-free f-strings;
    anything dynamic returns None (not a literal component).
    """
    if isinstance(node, ast.Constant) and isinstance(
            node.value, (str, bytes)):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal(node.left), _literal(node.right)
        if left is not None and right is not None and \
                type(left) is type(right):
            return left + right
        return None
    if isinstance(node, ast.JoinedStr) and all(
            isinstance(v, ast.Constant) for v in node.values):
        return "".join(str(v.value) for v in node.values)
    return None


def _classify(value, flavour):
    """Kind for a literal component, or None when it joins."""
    text = value.decode("utf-8", "replace") \
        if isinstance(value, bytes) else value
    if flavour != "posix":
        if text.startswith("\\\\"):
            return "unc_component"
        if _DRIVE.match(text):
            return "windows_drive_component"
        if text.startswith("\\"):
            return "absolute_component_discards_prefix"
    if text.startswith("/"):
        return "absolute_component_discards_prefix"
    return None


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "dynamic_skipped": 0}
        self.seen = {}
        # local name -> flavour, for join callables / path classes
        self.join_names = {}
        self.path_names = {}
        self.module_names = {}   # local name -> module flavour root
        self.shadowed = set()
        self.ambiguous = set()

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        self._collect(tree)
        self._walk(tree, "")
        return self

    def _collect(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    local = alias.asname or alias.name.split(".")[0]
                    if alias.name in _JOIN_MODULES and alias.asname:
                        self.module_names[alias.asname] = alias.name
                    elif alias.name == "os.path":
                        self.module_names["os"] = "os"
                    elif alias.name in ("os", "posixpath", "ntpath",
                                        "pathlib"):
                        self.module_names[local] = alias.name
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    local = alias.asname or alias.name
                    if node.module in _JOIN_MODULES and \
                            alias.name == "join":
                        self.join_names[local] = \
                            _JOIN_MODULES[node.module]
                    elif node.module == "os" and alias.name == "path":
                        self.module_names[local] = "os.path"
                    elif node.module == "pathlib" and \
                            alias.name in _PATH_CLASSES:
                        self.path_names[local] = \
                            _PATH_CLASSES[alias.name]
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                self.shadowed.add(node.name)
                if isinstance(node, (ast.FunctionDef,
                                     ast.AsyncFunctionDef)):
                    args = node.args
                    params = (args.posonlyargs + args.args
                              + args.kwonlyargs)
                    if args.vararg:
                        params.append(args.vararg)
                    if args.kwarg:
                        params.append(args.kwarg)
                    for param in params:
                        self.shadowed.add(param.arg)
            elif isinstance(node, ast.Lambda):
                args = node.args
                for param in args.posonlyargs + args.args \
                        + args.kwonlyargs:
                    self.shadowed.add(param.arg)
            elif isinstance(node, ast.Name) and isinstance(
                    node.ctx, ast.Store):
                self.shadowed.add(node.id)
        # An imported name that is also rebound is not provable.
        for name in list(self.join_names):
            if name in self.shadowed:
                del self.join_names[name]
                self.ambiguous.add(name)
        for name in list(self.path_names):
            if name in self.shadowed:
                del self.path_names[name]
        for name in list(self.module_names):
            if name in self.shadowed:
                del self.module_names[name]
                self.ambiguous.add(name)

    def _walk(self, node, qual):
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef, ast.ClassDef)):
            inner = qual + node.name + "."
            for child in ast.iter_child_nodes(node):
                self._walk(child, inner)
            return
        if isinstance(node, ast.Call):
            self._check_call(node, qual)
        elif isinstance(node, ast.BinOp) and isinstance(
                node.op, ast.Div):
            self._check_div(node, qual)
        for child in ast.iter_child_nodes(node):
            self._walk(child, qual)

    # -- shape recognition -------------------------------------
    def _join_flavour(self, func):
        """Flavour if func is a recognised join, 'shadowed' if it
        looks like one but its root name is rebound, else None."""
        if isinstance(func, ast.Name):
            if func.id in self.ambiguous:
                return "shadowed"
            return self.join_names.get(func.id)
        if not (isinstance(func, ast.Attribute)
                and func.attr == "join"):
            return None
        root = func.value
        # os.path.join / <alias>.join
        if isinstance(root, ast.Attribute) and root.attr == "path" \
                and isinstance(root.value, ast.Name):
            name = root.value.id
            if self.module_names.get(name) == "os":
                return "host"
            if name == "os" and name in self.shadowed:
                return "shadowed"
            return None
        if isinstance(root, ast.Name):
            mod = self.module_names.get(root.id)
            if mod in _JOIN_MODULES:
                return _JOIN_MODULES[mod]
            if mod == "os.path":
                return "host"
            if root.id in self.ambiguous or (
                    root.id in ("posixpath", "ntpath")
                    and root.id in self.shadowed):
                return "shadowed"
        return None

    def _path_class_flavour(self, func):
        if isinstance(func, ast.Name):
            if func.id in self.path_names:
                return self.path_names[func.id]
            if func.id in _PATH_CLASSES and \
                    func.id in self.shadowed:
                return "shadowed"
            return None
        if isinstance(func, ast.Attribute) and \
                func.attr in _PATH_CLASSES and isinstance(
                    func.value, ast.Name) and \
                self.module_names.get(func.value.id) == "pathlib":
            return _PATH_CLASSES[func.attr]
        return None

    def _component(self, node, flavour):
        """(is_literal, kind) for one later component."""
        value = _literal(node)
        if value is not None:
            return True, _classify(value, flavour)
        # A literal Path component discards the same way.
        if isinstance(node, ast.Call) and node.args:
            inner = self._path_class_flavour(node.func)
            if inner not in (None, "shadowed"):
                first = _literal(node.args[0])
                if first is not None:
                    return True, _classify(first, flavour)
        return False, None

    def _check_components(self, node, qual, flavour, components,
                          shape):
        """components: later-component nodes (after the first)."""
        literal_seen = False
        bad = []
        for index, comp in enumerate(components, start=2):
            is_literal, kind = self._component(comp, flavour)
            if is_literal:
                literal_seen = True
                if kind:
                    bad.append((kind, index))
        splat = any(isinstance(c, ast.Starred) for c in components)
        if bad:
            self.counts["sites"] += 1
            for kind, index in bad:
                self._add(kind, qual, node,
                          f"{shape} component {index} ({flavour}) "
                          "discards earlier components")
            return
        if splat:
            self.counts["sites"] += 1
            self.counts["unknown"] += 1
            return
        if not literal_seen:
            self.counts["dynamic_skipped"] += 1
            return
        self.counts["sites"] += 1
        self.counts["safe"] += 1

    def _check_call(self, node, qual):
        flavour = self._join_flavour(node.func)
        if flavour == "shadowed":
            self.counts["sites"] += 1
            self.counts["unknown"] += 1
            return
        if flavour is not None:
            if node.keywords or not node.args:
                self.counts["sites"] += 1
                self._add("invalid_join_call", qual, node,
                          f"join called with {len(node.args)} "
                          f"positional and {len(node.keywords)} "
                          "keyword arguments")
                return
            if len(node.args) == 1 and not isinstance(
                    node.args[0], ast.Starred):
                self.counts["sites"] += 1
                self.counts["safe"] += 1
                return
            self._check_components(node, qual, flavour,
                                   node.args[1:], "join")
            return
        flavour = self._path_class_flavour(node.func)
        if flavour == "shadowed":
            if len(node.args) >= 2:
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
            return
        if flavour is not None:
            if len(node.args) < 2:
                return  # single-component constructor: not a site
            self._check_components(node, qual, flavour,
                                   node.args[1:], "path constructor")
            return
        if isinstance(node.func, ast.Attribute) and \
                node.func.attr == "joinpath":
            if isinstance(node.func.value, ast.Constant):
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
                return
            if not node.args:
                return
            self._check_components(node, qual, "host",
                                   node.args, "joinpath")

    def _is_path_expr(self, node):
        if isinstance(node, ast.Call):
            if self._path_class_flavour(node.func) not in (
                    None, "shadowed"):
                return True
            return isinstance(node.func, ast.Attribute) and \
                node.func.attr == "joinpath"
        if isinstance(node, ast.BinOp) and isinstance(
                node.op, ast.Div):
            return self._is_path_expr(node.left)
        return False

    def _check_div(self, node, qual):
        if not self._is_path_expr(node.left):
            return
        self._check_components(node, qual, "host",
                               [node.right], "path division")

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
              "dynamic_skipped": 0, "exempt_tests": 0,
              "excluded": 0, "files": 0}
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
