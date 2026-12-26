"""Archive-extraction ratchet: extraction shapes that trust member names.

Pure stdlib over path->text, parse only. Finds archive-extraction
sites whose form alone lets a crafted archive write outside the
destination (tar members may carry ``../``, absolute paths, symlinks
and device nodes; a manual join of a member name does the same):

- ``tar_extractall_no_filter``  proven tarfile receiver
  ``.extractall(...)`` with no ``filter=``: every member name and
  link target is trusted.
- ``tar_extract_no_filter``  proven tarfile receiver
  ``.extract(member, ...)`` with no ``filter=``.
- ``tar_unsafe_filter``  ``filter=None`` or
  ``filter="fully_trusted"`` spelled out: the filter argument is
  present but explicitly disables sanitisation.
- ``unpack_archive_unchecked``  ``shutil.unpack_archive`` on a tar
  format (literal format or tar filename suffix): unpacks through
  tarfile with no filter argument available at this door.
- ``member_name_path_join``  ``os.path.join(dest, member.name)`` /
  ``Path(dest) / info.filename`` where the member comes from a
  proven ``getmembers()``/``infolist()``/``namelist()`` loop: the
  member name is joined onto the destination unchecked.

Counted safe, never flagged: tar extraction with a literal
``filter="data"``/``filter="tar"``, zipfile extraction (the stdlib
sanitises member names itself, counted as ``zip_sanitized``),
``unpack_archive`` with a literal zip format/suffix, and a member
name reduced through ``Path(member.name).name`` before joining.

Unknown counted, never guessed: ``.extractall`` on an unproven
receiver, a non-literal ``filter=``, ``unpack_archive`` whose format
cannot be proven, shadowed ``tarfile``/``zipfile``/``shutil`` names,
star/keyword shapes, parse errors. Unknowns block a clean verdict.
No sites at all is ``no_sites``, never clean. Identity is stable
across line moves. Ratchet is tighten-only; a falling total with a
new site is a regression; an unknown scan cannot pass.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "tar_extractall_no_filter",
    "tar_extract_no_filter",
    "tar_unsafe_filter",
    "unpack_archive_unchecked",
    "member_name_path_join",
)

_TAR_SUFFIXES = (".tar", ".tgz", ".tar.gz", ".tar.bz2", ".tbz2",
                 ".tar.xz", ".txz")
_TAR_FORMATS = {"tar", "gztar", "bztar", "xztar"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


class _Scanner(ast.NodeVisitor):
    def __init__(self, path, tree):
        self.path = path
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "filtered": 0, "zip_sanitized": 0}
        self.qualname = []
        self._seen = {}
        # import provenance (module level; local shadowing tracked
        # per scope below)
        self.tar_mods, self.zip_mods, self.shutil_mods = set(), set(), set()
        self.os_mods, self.pathlib_mods = set(), set()
        self.tar_ctors, self.zip_ctors = set(), set()
        self.unpack_names, self.join_names, self.path_names = set(), set(), set()
        self.module_shadow = set()
        self._imports(tree)
        self.scope_shadow = [set(self.module_shadow)]
        self.receivers = [self._collect_receivers(tree.body)]
        self.member_vars = [{}]

    # -- provenance --------------------------------------------------
    def _imports(self, tree):
        for node in tree.body:
            if isinstance(node, ast.Import):
                for a in node.names:
                    local = a.asname or a.name.split(".")[0]
                    if a.name == "tarfile":
                        self.tar_mods.add(local)
                    elif a.name == "zipfile":
                        self.zip_mods.add(local)
                    elif a.name == "shutil":
                        self.shutil_mods.add(local)
                    elif a.name in ("os", "posixpath", "ntpath"):
                        self.os_mods.add(local)
                    elif a.name == "pathlib":
                        self.pathlib_mods.add(local)
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    local = a.asname or a.name
                    if node.module == "tarfile" \
                            and a.name in ("open", "TarFile"):
                        self.tar_ctors.add(local)
                    elif node.module == "zipfile" and a.name == "ZipFile":
                        self.zip_ctors.add(local)
                    elif node.module == "shutil" \
                            and a.name == "unpack_archive":
                        self.unpack_names.add(local)
                    elif node.module in ("os.path", "posixpath",
                                         "ntpath") and a.name == "join":
                        self.join_names.add(local)
                    elif node.module == "pathlib" and a.name == "Path":
                        self.path_names.add(local)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                self.module_shadow.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name):
                            self.module_shadow.add(n.id)
        known = (self.tar_mods | self.zip_mods | self.shutil_mods
                 | self.unpack_names)
        self.module_shadow &= known

    def _ctor_kind(self, node):
        """'tar'/'zip' if node is a call constructing that archive."""
        if not isinstance(node, ast.Call):
            return None
        func = node.func
        shadow = self.scope_shadow[-1]
        if isinstance(func, ast.Attribute) \
                and isinstance(func.value, ast.Name):
            mod = func.value.id
            if mod in shadow:
                return None
            if mod in self.tar_mods and func.attr in ("open", "TarFile"):
                return "tar"
            if mod in self.zip_mods and func.attr == "ZipFile":
                return "zip"
        if isinstance(func, ast.Name) and func.id not in shadow:
            if func.id in self.tar_ctors:
                return "tar"
            if func.id in self.zip_ctors:
                return "zip"
        return None

    def _annotation_kind(self, node):
        if node is None:
            return None
        if isinstance(node, ast.Name):
            if node.id == "TarFile":
                return "tar"
            if node.id == "ZipFile":
                return "zip"
        if isinstance(node, ast.Attribute):
            if node.attr == "TarFile":
                return "tar"
            if node.attr == "ZipFile":
                return "zip"
            return self._annotation_kind(node.value)
        if isinstance(node, ast.Subscript):
            return self._annotation_kind(node.value)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return self._annotation_kind(
                ast.parse(node.value, mode="eval").body) \
                if node.value else None
        return None

    def _collect_receivers(self, stmts):
        """Names provably bound to a tar/zip archive in these
        statements (not nested functions); a name also bound to a
        non-archive is dropped."""
        good, bad = {}, set()

        def bind(name, kind):
            if kind:
                good[name] = kind
            else:
                bad.add(name)

        def visit(node):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef, ast.Lambda)):
                return
            if isinstance(node, ast.Assign):
                kind = self._ctor_kind(node.value)
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        bind(t.id, kind)
            elif isinstance(node, ast.AnnAssign) \
                    and isinstance(node.target, ast.Name):
                kind = self._annotation_kind(node.annotation) or (
                    self._ctor_kind(node.value)
                    if node.value is not None else None)
                bind(node.target.id, kind)
            elif isinstance(node, ast.With):
                for item in node.items:
                    if isinstance(item.optional_vars, ast.Name):
                        bind(item.optional_vars.id,
                             self._ctor_kind(item.context_expr))
            for child in ast.iter_child_nodes(node):
                visit(child)

        for stmt in stmts:
            visit(stmt)
        return {k: v for k, v in good.items() if k not in bad}

    def _receiver_kind(self, node):
        kind = self._ctor_kind(node)
        if kind:
            return kind
        if isinstance(node, ast.Name):
            return self.receivers[-1].get(node.id)
        return None

    # -- findings ----------------------------------------------------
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

    # -- scope tracking ----------------------------------------------
    def _function(self, node):
        args = node.args
        all_args = list(args.posonlyargs) + list(args.args) \
            + list(args.kwonlyargs)
        params = {a.arg for a in all_args}
        if args.vararg:
            params.add(args.vararg.arg)
        if args.kwarg:
            params.add(args.kwarg.arg)
        known = (self.tar_mods | self.zip_mods | self.shutil_mods
                 | self.unpack_names | self.tar_ctors | self.zip_ctors)
        shadow = set(self.scope_shadow[-1]) | (params & known)
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) \
                    and n.id in known:
                shadow.add(n.id)
        self.scope_shadow.append(shadow)
        receivers = dict(self.receivers[-1])
        receivers.update(self._collect_receivers(node.body))
        for a in all_args:
            kind = self._annotation_kind(a.annotation)
            if kind:
                receivers[a.arg] = kind
        self.receivers.append(receivers)
        self.member_vars.append({})
        self.qualname.append(node.name)
        self.generic_visit(node)
        self.qualname.pop()
        self.member_vars.pop()
        self.receivers.pop()
        self.scope_shadow.pop()

    visit_FunctionDef = _function
    visit_AsyncFunctionDef = _function

    def visit_ClassDef(self, node):
        self.qualname.append(node.name)
        self.generic_visit(node)
        self.qualname.pop()

    def _member_loop(self, target, it):
        """{name: 'tar'/'zip'/'name'} if iterating archive members."""
        if not isinstance(target, ast.Name) or not isinstance(it, ast.Call) \
                or not isinstance(it.func, ast.Attribute):
            return {}
        kind = self._receiver_kind(it.func.value)
        attr = it.func.attr
        if kind == "tar" and attr in ("getmembers", "getnames"):
            return {target.id: "tar" if attr == "getmembers" else "name"}
        if kind == "zip" and attr in ("infolist", "namelist"):
            return {target.id: "zip" if attr == "infolist" else "name"}
        return {}

    def visit_For(self, node):
        members = self._member_loop(node.target, node.iter)
        self.visit(node.iter)
        self.member_vars[-1].update(members)
        for stmt in node.body + node.orelse:
            self.visit(stmt)
        for name in members:
            self.member_vars[-1].pop(name, None)

    def _comprehension(self, node):
        added = {}
        for gen in node.generators:
            added.update(self._member_loop(gen.target, gen.iter))
        self.member_vars[-1].update(added)
        self.generic_visit(node)
        for name in added:
            self.member_vars[-1].pop(name, None)

    visit_ListComp = _comprehension
    visit_SetComp = _comprehension
    visit_DictComp = _comprehension
    visit_GeneratorExp = _comprehension

    # -- member-name expressions --------------------------------------
    def _member_name(self, node):
        """True if node is a proven archive member name expression."""
        if isinstance(node, ast.Attribute) \
                and isinstance(node.value, ast.Name):
            kind = self.member_vars[-1].get(node.value.id)
            if kind == "tar" and node.attr == "name":
                return True
            if kind == "zip" and node.attr == "filename":
                return True
            return False
        if isinstance(node, ast.Name):
            return self.member_vars[-1].get(node.id) == "name"
        if isinstance(node, ast.BinOp):
            return self._member_name(node.left) \
                or self._member_name(node.right)
        if isinstance(node, ast.JoinedStr):
            return any(self._member_name(v) for v in node.values
                       if isinstance(v, ast.FormattedValue))
        return False

    def _basename_reduced(self, node):
        """Path(member.name).name -- reduced to a bare filename."""
        return isinstance(node, ast.Attribute) and node.attr == "name" \
            and isinstance(node.value, ast.Call) \
            and self._member_name(node.value.args[0]) \
            if isinstance(node, ast.Attribute) \
            and isinstance(node.value, ast.Call) \
            and node.value.args else False

    # -- the extraction itself ----------------------------------------
    def _extract(self, node, attr):
        self.counts["sites"] += 1
        kind = self._receiver_kind(node.func.value)
        shadow = self.scope_shadow[-1]
        recv = node.func.value
        if isinstance(recv, ast.Name) and recv.id in shadow:
            kind = None
        if any(isinstance(a, ast.Starred) for a in node.args) \
                or any(k.arg is None for k in node.keywords):
            self.counts["unknown"] += 1
            return
        if kind == "zip":
            self.counts["safe"] += 1
            self.counts["zip_sanitized"] += 1
            return
        if kind != "tar":
            self.counts["unknown"] += 1
            return
        filt = next((k.value for k in node.keywords
                     if k.arg == "filter"), None)
        if filt is None:
            self._add(f"tar_{attr}_no_filter", node)
        elif isinstance(filt, ast.Constant) \
                and filt.value in ("data", "tar"):
            self.counts["safe"] += 1
            self.counts["filtered"] += 1
        elif isinstance(filt, ast.Constant) \
                and filt.value in (None, "fully_trusted"):
            self._add("tar_unsafe_filter", node)
        else:
            self.counts["unknown"] += 1

    def _unpack(self, node):
        self.counts["sites"] += 1
        if any(isinstance(a, ast.Starred) for a in node.args) \
                or any(k.arg is None for k in node.keywords):
            self.counts["unknown"] += 1
            return
        fmt = next((k.value for k in node.keywords
                    if k.arg == "format"), None)
        if fmt is not None:
            if isinstance(fmt, ast.Constant) and fmt.value == "zip":
                self.counts["safe"] += 1
                self.counts["zip_sanitized"] += 1
            elif isinstance(fmt, ast.Constant) \
                    and fmt.value in _TAR_FORMATS:
                self._add("unpack_archive_unchecked", node)
            else:
                self.counts["unknown"] += 1
            return
        first = node.args[0] if node.args else None
        if isinstance(first, ast.Constant) \
                and isinstance(first.value, str):
            name = first.value.lower()
            if name.endswith(".zip"):
                self.counts["safe"] += 1
                self.counts["zip_sanitized"] += 1
            elif name.endswith(_TAR_SUFFIXES):
                self._add("unpack_archive_unchecked", node)
            else:
                self.counts["unknown"] += 1
        else:
            self.counts["unknown"] += 1

    def _is_join(self, func):
        shadow = self.scope_shadow[-1]
        if isinstance(func, ast.Name):
            return func.id in self.join_names and func.id not in shadow
        if isinstance(func, ast.Attribute) and func.attr == "join":
            recv = func.value
            if isinstance(recv, ast.Attribute) and recv.attr == "path" \
                    and isinstance(recv.value, ast.Name):
                return recv.value.id in self.os_mods \
                    and recv.value.id not in shadow
            if isinstance(recv, ast.Name):
                return recv.id in self.os_mods \
                    and recv.id not in shadow
        return False

    def visit_Call(self, node):
        func = node.func
        shadow = self.scope_shadow[-1]
        if isinstance(func, ast.Attribute) \
                and func.attr in ("extractall", "extract"):
            if func.attr == "extractall" \
                    or self._receiver_kind(func.value) \
                    or (node.args and self._member_name(node.args[0])):
                self._extract(node, func.attr)
        elif (isinstance(func, ast.Name)
              and func.id in self.unpack_names) or (
                isinstance(func, ast.Attribute)
                and func.attr == "unpack_archive"
                and isinstance(func.value, ast.Name)
                and func.value.id in self.shutil_mods):
            name = func.id if isinstance(func, ast.Name) \
                else func.value.id
            if name in shadow:
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
            else:
                self._unpack(node)
        elif self._is_join(func) and len(node.args) >= 2:
            tail = node.args[1:]
            if any(self._member_name(a) for a in tail):
                self.counts["sites"] += 1
                self._add("member_name_path_join", node)
            elif any(self._basename_reduced(a) for a in tail):
                self.counts["sites"] += 1
                self.counts["safe"] += 1
        self.generic_visit(node)

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.Div):
            if self._member_name(node.right):
                self.counts["sites"] += 1
                self._add("member_name_path_join", node)
            elif self._basename_reduced(node.right):
                self.counts["sites"] += 1
                self.counts["safe"] += 1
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
    counts = {"sites": 0, "safe": 0, "unknown": 0, "filtered": 0,
              "zip_sanitized": 0, "exempt_tests": 0, "excluded": 0,
              "files": 0}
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
