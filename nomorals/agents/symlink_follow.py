"""Symlink-follow ratchet: following a link by choice or race.

Pure stdlib over path->text, parse only. Nothing in the tree
judges when code follows a symbolic link (ruff select
E/F/W/I/B/UP/SIM carries no symlink family; audit_repo
INSECURE_RULES has no symlink rule; the archive organ judges
extraction members, the temp-path organ judges predictable
paths, the permissive-mode organ judges mode bits, and the
path-join organ judges absolute components):

- ``explicit_follow_symlinks``  a recognised call spells
  following out: ``follow_symlinks=True`` (os metadata,
  shutil copy family), ``followlinks=True`` (os.walk),
  ``follow_symlinks=True`` (glob), or
  ``recurse_symlinks=True`` on a provable ``Path`` glob.
  A provably truthy literal counts; a provably falsy one
  is the safe counterpart, counted beside it.
- ``copy_follows_symlink``  a shutil copy-family call
  (``copy``/``copy2``/``copyfile``/``copymode``/
  ``copystat``) with no ``follow_symlinks=False``, or
  ``copytree`` without ``symlinks=True``: the default
  copies the target's contents/metadata through the link
  instead of preserving the link itself.
- ``write_open_without_nofollow``  ``os.open`` with
  provable write/create/truncate/append flags and neither
  ``O_NOFOLLOW`` nor ``O_CREAT|O_EXCL``: a planted link at
  the final component redirects the write. Read-only,
  ``O_NOFOLLOW`` and ``O_CREAT|O_EXCL`` opens are safe.
- ``symlink_guard_toctou``  an ``islink``/``is_symlink``
  check on a path, then an open-like call on the same
  path expression in the guarded branch, after the check
  in the same block, or under a short-circuit/ternary
  guard: the check and the open are not atomic, so the
  path can be swapped for a link in between. The atomic
  counterpart, ``os.open`` with ``O_NOFOLLOW``, is safe.
- ``invalid_call_shape``  a follow keyword on a recognised
  call that does not accept it (``open(...,
  follow_symlinks=True)``, ``os.listdir(...,
  follow_symlinks=True)``, the wrong spelling for the
  call), or a positional argument where the follow
  parameter is keyword-only: the call can only raise.

Recognised sites (the denominator, named as such): every
call carrying a ``follow_symlinks``/``followlinks``/
``recurse_symlinks`` keyword, every recognised os/shutil/
glob follow-sensitive call, every ``os.open``, and every
symlink guard in a test position. An unrecognised call
carrying a follow keyword, a splat on a recognised site,
a shadowed or rebound recognised name, an unprovable
``Path`` receiver, a guard on an unprovable path
expression, and parse errors are counted unknown, never
guessed. A dynamic follow value or dynamic ``os.open``
flags are counted ``dynamic_skipped``, never safe; a scan
whose sites are all dynamic is ``unknown``, not clean.
Unknowns block a clean verdict; no sites is ``no_sites``,
never clean. Identity is stable across line moves and
carries kind and a call/flag token only, never a raw path.
Ratchet is tighten-only; a falling total with a new site
is a regression; an unknown scan cannot pass.

Residuals named: implicit following by ordinary
``open``/``Path.write_text``/os metadata calls without a
follow keyword is not judged (only the copy family,
whose default moves data through a link, and write
``os.open`` are); a guard stored in a variable and tested
later is a dataflow residual; parent-directory links are
not judged, only the final component shapes above;
``shutil.move`` cross-device copying is not judged;
deliberate following is baselined by identity, not
blessed; deferred bodies (lambda, nested function) under
a guard are not judged; the glob ``follow_symlinks`` and
Path ``recurse_symlinks`` keywords are version-dependent
and judged as spelled where they appear.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "explicit_follow_symlinks",
    "copy_follows_symlink",
    "write_open_without_nofollow",
    "symlink_guard_toctou",
    "invalid_call_shape",
)

_FOLLOW_KWS = ("follow_symlinks", "followlinks",
               "recurse_symlinks")
# module -> {func: (follow_kw, max_positional)}
_OS_KW = {"chmod": 2, "chown": 3, "stat": 1, "utime": 2,
          "access": 2}
_SHUTIL_COPY = {"copy": 2, "copy2": 2, "copyfile": 2,
                "copymode": 2, "copystat": 2}
_NO_FOLLOW_KW = {
    "os": {"listdir", "remove", "unlink", "rename", "replace",
           "mkdir", "rmdir", "symlink", "link", "readlink",
           "lstat", "truncate", "open", "makedirs",
           "removedirs"},
    "shutil": {"rmtree", "move", "make_archive", "unpack_archive"},
    "glob": {"escape"},
}
_WRITE_FLAGS = ("O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC",
                "O_APPEND")
_OPEN_LIKE_METHODS = {"open", "read_text", "read_bytes",
                      "write_text", "write_bytes"}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _root_name(token):
    return token.split(".")[0].split("[")[0] if token else None


class _Guard:
    __slots__ = ("token", "breached")

    def __init__(self, token):
        self.token = token
        self.breached = False


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "dynamic_skipped": 0}
        self.seen = {}
        self.module_alias = {}   # local name -> module
        self.from_import = {}    # local name -> (module, orig)
        self.shadowed = set()    # locally defined names
        self.rebound = set()     # imported/recognised rebound

    # -- setup ---------------------------------------------------
    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if alias.asname:
                        self.module_alias[alias.asname] = \
                            alias.name
                    else:
                        self.module_alias[top] = top
            elif isinstance(node, ast.ImportFrom):
                if not node.module:
                    continue
                for alias in node.names:
                    local = alias.asname or alias.name
                    if node.module == "os" and \
                            alias.name == "path":
                        self.module_alias[local] = "os.path"
                    else:
                        self.from_import[local] = \
                            (node.module, alias.name)
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                self.shadowed.add(node.name)
        # Rebound: a store to an imported alias name anywhere
        # makes later uses of that name unprovable.
        imported = set(self.module_alias) | set(self.from_import)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store) and \
                    node.id in imported:
                self.rebound.add(node.id)
        self._block(tree.body, "", {}, set(), [])
        return self

    # -- proofs --------------------------------------------------
    def _truthiness(self, node, env):
        """True/False provable, else None."""
        if isinstance(node, ast.Constant):
            return bool(node.value)
        if isinstance(node, ast.UnaryOp) and \
                isinstance(node.op, ast.Not):
            inner = self._truthiness(node.operand, env)
            return None if inner is None else not inner
        if isinstance(node, ast.Name):
            return env.get(node.id)
        return None

    def _flags(self, node, env):
        """Provable os.O_* flag-name set, else None."""
        if isinstance(node, ast.BinOp) and \
                isinstance(node.op, ast.BitOr):
            left = self._flags(node.left, env)
            right = self._flags(node.right, env)
            if left is None or right is None:
                return None
            return left | right
        if isinstance(node, ast.Attribute) and \
                isinstance(node.value, ast.Name) and \
                self.module_alias.get(node.value.id) == "os" and \
                node.value.id not in self.rebound and \
                node.attr.startswith("O_"):
            return {node.attr}
        if isinstance(node, ast.Name):
            if self.from_import.get(node.id, (None,))[0] == "os" \
                    and node.id not in self.rebound:
                orig = self.from_import[node.id][1]
                if orig.startswith("O_"):
                    return {orig}
            entry = env.get("flags:" + node.id)
            return set(entry) if entry is not None else None
        if isinstance(node, ast.Constant) and \
                isinstance(node.value, int) and \
                not isinstance(node.value, bool):
            return None  # platform numbers, never guessed
        return None

    def _path_token(self, node):
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            base = self._path_token(node.value)
            return f"{base}.{node.attr}" if base else None
        if isinstance(node, ast.Subscript) and \
                isinstance(node.slice, ast.Constant):
            base = self._path_token(node.value)
            return f"{base}[{node.slice.value!r}]" \
                if base else None
        return None

    def _is_path_receiver(self, node, path_vars):
        if isinstance(node, ast.Name):
            return node.id in path_vars
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                return self.from_import.get(func.id) == \
                    ("pathlib", "Path") and \
                    func.id not in self.rebound
            if isinstance(func, ast.Attribute) and \
                    isinstance(func.value, ast.Name):
                return self.module_alias.get(
                    func.value.id) == "pathlib" and \
                    func.attr == "Path"
        if isinstance(node, ast.BinOp) and \
                isinstance(node.op, ast.Div):
            return self._is_path_receiver(node.left, path_vars)
        return False

    # -- call resolution -----------------------------------------
    def _resolve(self, node):
        """(module, func, local_name) or None. module is
        'builtins' for bare open."""
        func = node.func
        if isinstance(func, ast.Attribute):
            value = func.value
            if isinstance(value, ast.Name):
                module = self.module_alias.get(value.id)
                if module:
                    return module, func.attr, value.id
            if isinstance(value, ast.Attribute) and \
                    isinstance(value.value, ast.Name):
                base = self.module_alias.get(value.value.id)
                if base:
                    return f"{base}.{value.attr}", func.attr, \
                        value.value.id
            return None
        if isinstance(func, ast.Name):
            if func.id in self.from_import:
                module, orig = self.from_import[func.id]
                return module, orig, func.id
            if func.id == "open":
                return "builtins", "open", "open"
        return None

    def _guard_token(self, node):
        """Path token if node is an islink/is_symlink call,
        else None; '' when guard-shaped but unprovable."""
        if not isinstance(node, ast.Call):
            return None
        resolved = self._resolve(node)
        if resolved and resolved[0] == "os.path" and \
                resolved[1] == "islink":
            if resolved[2] in self.rebound or \
                    len(node.args) != 1 or node.keywords:
                return ""
            return self._path_token(node.args[0]) or ""
        func = node.func
        if isinstance(func, ast.Attribute) and \
                func.attr == "is_symlink" and \
                not node.args and not node.keywords:
            return self._path_token(func.value) or ""
        return None

    def _open_like(self, node, env):
        """(token, form, follows) for open-like calls.
        follows False only for provable O_NOFOLLOW os.open."""
        resolved = self._resolve(node)
        if resolved == ("builtins", "open", "open"):
            if "open" in self.shadowed or not node.args:
                return None
            return self._path_token(node.args[0]), "open", True
        if resolved and resolved[0] == "os" and \
                resolved[1] == "open" and node.args:
            flags = self._flags(node.args[1], env) \
                if len(node.args) > 1 else None
            follows = not (flags and "O_NOFOLLOW" in flags)
            return self._path_token(node.args[0]), \
                "os.open", follows
        func = node.func
        if isinstance(func, ast.Attribute) and \
                func.attr in _OPEN_LIKE_METHODS:
            return self._path_token(func.value), \
                f"path.{func.attr}", True
        return None

    # -- judging ---------------------------------------------------
    def _add(self, kind, qual, node, detail):
        base = f"{self.path}|{qual}|{kind}|{detail}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        self.findings.append({
            "identity": _digest(base + f"|{ordinal}"),
            "kind": kind, "path": self.path,
            "qualname": qual.rstrip(".") or "<module>",
            "line": node.lineno, "detail": detail})

    def _follow_kw(self, node):
        for kw in node.keywords:
            if kw.arg in _FOLLOW_KWS:
                return kw
        return None

    def _judge_follow_value(self, qual, node, detail, value,
                            env):
        truth = self._truthiness(value, env)
        if truth is None:
            self.counts["dynamic_skipped"] += 1
        elif truth:
            self._add("explicit_follow_symlinks", qual, node,
                      detail)
        else:
            self.counts["safe"] += 1

    def _judge_call(self, node, qual, env, path_vars, guards):
        """Judge one call; return True if it was a site."""
        follow_kw = self._follow_kw(node)
        splat = any(kw.arg is None for kw in node.keywords)
        resolved = self._resolve(node)
        # TOCTOU: open-like under an active guard.
        open_like = self._open_like(node, env)
        if open_like and guards:
            token, form, follows = open_like
            matched = [g for g in guards
                       if token and g.token == token]
            if matched and follows:
                for guard in matched:
                    if not guard.breached:
                        guard.breached = True
                        self.counts["safe"] -= 1
                self._add("symlink_guard_toctou", qual, node,
                          form)
        if resolved is None:
            # Path.glob/rglob recurse_symlinks.
            func = node.func
            if isinstance(func, ast.Attribute) and \
                    func.attr in ("glob", "rglob") and \
                    follow_kw is not None:
                self.counts["sites"] += 1
                if follow_kw.arg != "recurse_symlinks":
                    self._add("invalid_call_shape", qual, node,
                              f"path.{func.attr}:"
                              f"{follow_kw.arg}")
                elif not self._is_path_receiver(func.value,
                                                path_vars):
                    self.counts["unknown"] += 1
                elif splat:
                    self.counts["unknown"] += 1
                else:
                    self._judge_follow_value(
                        qual, node,
                        f"path.{func.attr}:recurse_symlinks",
                        follow_kw.value, env)
                return True
            if follow_kw is not None:
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
                return True
            return False
        module, func, local = resolved
        if local in self.rebound or \
                (module == "builtins" and
                 "open" in self.shadowed):
            if follow_kw is not None or module != "builtins":
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
                return True
            return False
        detail = f"{module}.{func}"
        # os.open flags.
        if module == "os" and func == "open":
            self.counts["sites"] += 1
            if follow_kw is not None:
                self._add("invalid_call_shape", qual, node,
                          f"{detail}:{follow_kw.arg}")
            elif splat or len(node.args) < 2 or \
                    len(node.args) > 3:
                if len(node.args) < 2 or len(node.args) > 3:
                    self._add("invalid_call_shape", qual, node,
                              f"{detail}:arity")
                else:
                    self.counts["unknown"] += 1
            else:
                flags = self._flags(node.args[1], env)
                if flags is None:
                    self.counts["dynamic_skipped"] += 1
                elif "O_NOFOLLOW" in flags or \
                        {"O_CREAT", "O_EXCL"} <= flags or \
                        not flags.intersection(_WRITE_FLAGS):
                    self.counts["safe"] += 1
                else:
                    present = "+".join(
                        f for f in _WRITE_FLAGS if f in flags)
                    self._add("write_open_without_nofollow",
                              qual, node,
                              f"{detail}:{present}")
            return True
        # Recognised follow-kw families.
        family = None  # (expected_kw, max_pos, absent)
        if module == "os" and func in _OS_KW:
            family = ("follow_symlinks", _OS_KW[func], "skip")
        elif module == "shutil" and func in _SHUTIL_COPY:
            family = ("follow_symlinks", _SHUTIL_COPY[func],
                      "copy")
        elif module == "os" and func == "walk":
            family = ("followlinks", 4, "safe")
        elif module == "glob" and func in ("glob", "iglob"):
            family = ("follow_symlinks", 1, "safe")
        if family is not None:
            expected, max_pos, absent = family
            if follow_kw is None and absent == "skip" and \
                    not splat:
                return False  # implicit metadata follow: residual
            self.counts["sites"] += 1
            # Positional follow value: walk only.
            positional = None
            if module == "os" and func == "walk" and \
                    len(node.args) == 4:
                positional = node.args[3]
            if follow_kw is not None and \
                    follow_kw.arg != expected:
                self._add("invalid_call_shape", qual, node,
                          f"{detail}:{follow_kw.arg}")
            elif len(node.args) > max_pos:
                self._add("invalid_call_shape", qual, node,
                          f"{detail}:arity")
            elif splat:
                self.counts["unknown"] += 1
            elif follow_kw is not None:
                self._judge_follow_value(
                    qual, node, f"{detail}:{expected}",
                    follow_kw.value, env)
            elif positional is not None:
                self._judge_follow_value(
                    qual, node, f"{detail}:{expected}",
                    positional, env)
            elif absent == "copy":
                self._add("copy_follows_symlink", qual, node,
                          f"{detail}:default")
            elif absent == "safe":
                self.counts["safe"] += 1
            else:
                self.counts["unknown"] += 1
            return True
        # shutil.copytree symlinks=.
        if module == "shutil" and func == "copytree":
            self.counts["sites"] += 1
            sym_kw = next((kw for kw in node.keywords
                           if kw.arg == "symlinks"), None)
            if follow_kw is not None:
                self._add("invalid_call_shape", qual, node,
                          f"{detail}:{follow_kw.arg}")
            elif splat:
                self.counts["unknown"] += 1
            else:
                value = sym_kw.value if sym_kw else \
                    (node.args[2] if len(node.args) > 2
                     else None)
                if value is None:
                    self._add("copy_follows_symlink", qual,
                              node, f"{detail}:default")
                else:
                    truth = self._truthiness(value, env)
                    if truth is None:
                        self.counts["dynamic_skipped"] += 1
                    elif truth:
                        self.counts["safe"] += 1
                    else:
                        self._add("copy_follows_symlink", qual,
                                  node,
                                  f"{detail}:symlinks_false")
            return True
        # Recognised call that takes no follow keyword.
        if follow_kw is not None and (
                func in _NO_FOLLOW_KW.get(module, ()) or
                module == "builtins"):
            self.counts["sites"] += 1
            self._add("invalid_call_shape", qual, node,
                      f"{detail}:{follow_kw.arg}")
            return True
        if follow_kw is not None:
            self.counts["sites"] += 1
            self.counts["unknown"] += 1
            return True
        return False

    # -- walking ---------------------------------------------------
    def _scan_expr(self, node, qual, env, path_vars, guards,
                   in_test=False):
        if node is None:
            return
        if isinstance(node, ast.IfExp):
            test_guards = self._scan_test(
                node.test, qual, env, path_vars, guards)
            self._scan_expr(node.body, qual, env, path_vars,
                            guards + test_guards)
            self._scan_expr(node.orelse, qual, env, path_vars,
                            guards + test_guards)
            return
        if isinstance(node, ast.BoolOp):
            active = list(guards)
            for value in node.values:
                active += self._scan_test(
                    value, qual, env, path_vars, active) \
                    if in_test else []
                if not in_test:
                    # Short-circuit guard outside a test still
                    # guards later operands.
                    token = self._guard_token(value) \
                        if isinstance(value, ast.Call) else None
                    if token is None and isinstance(
                            value, ast.UnaryOp):
                        token = self._guard_token(value.operand)
                    if token:
                        guard = _Guard(token)
                        self.counts["sites"] += 1
                        self.counts["safe"] += 1
                        active.append(guard)
                        continue
                    self._scan_expr(value, qual, env, path_vars,
                                    active)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp,
                             ast.DictComp, ast.GeneratorExp)):
            active = list(guards)
            for gen in node.generators:
                self._scan_expr(gen.iter, qual, env, path_vars,
                                active)
                for cond in gen.ifs:
                    active += self._scan_test(
                        cond, qual, env, path_vars, active)
            if isinstance(node, ast.DictComp):
                self._scan_expr(node.key, qual, env, path_vars,
                                active)
                self._scan_expr(node.value, qual, env,
                                path_vars, active)
            else:
                self._scan_expr(node.elt, qual, env, path_vars,
                                active)
            return
        if isinstance(node, ast.Call):
            token = self._guard_token(node)
            if token is not None and in_test:
                self.counts["sites"] += 1
                if token:
                    self.counts["safe"] += 1
                else:
                    self.counts["unknown"] += 1
                return
            self._judge_call(node, qual, env, path_vars, guards)
            self._scan_expr(node.func, qual, env, path_vars,
                            guards)
            for arg in node.args:
                self._scan_expr(arg, qual, env, path_vars,
                                guards)
            for kw in node.keywords:
                self._scan_expr(kw.value, qual, env, path_vars,
                                guards)
            return
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef,
                             ast.ClassDef)):
            return  # handled at statement level
        if isinstance(node, ast.Lambda):
            return  # deferred body: residual
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._scan_expr(child, qual, env, path_vars,
                                guards, in_test=in_test)
            elif isinstance(child, ast.keyword):
                self._scan_expr(child.value, qual, env,
                                path_vars, guards,
                                in_test=in_test)
            elif isinstance(child, ast.comprehension):
                self._scan_expr(child.iter, qual, env,
                                path_vars, guards)
                for cond in child.ifs:
                    self._scan_expr(cond, qual, env, path_vars,
                                    guards, in_test=True)

    def _scan_test(self, node, qual, env, path_vars, guards):
        """Scan a test expression; return guard objects for
        symlink checks in it."""
        found = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                token = self._guard_token(sub)
                if token is not None:
                    found.append(_Guard(token) if token
                                 else None)
        self._scan_expr(node, qual, env, path_vars, guards,
                        in_test=True)
        return [g for g in found if g is not None]

    def _store_names(self, stmt):
        names = set()
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store):
                names.add(node.id)
        return names

    def _block(self, stmts, qual, env, path_vars, guards):
        active = list(guards)
        for stmt in stmts:
            sequential = self._stmt(stmt, qual, env, path_vars,
                                    active) or []
            # A guard check earlier in this block makes later
            # opens in the block check-then-open. The same
            # guard objects are reused so the safe count for
            # the guard site is decremented at most once.
            active += sequential
            stored = self._store_names(stmt)
            if stored:
                active = [g for g in active
                          if _root_name(g.token) not in stored]
                for name in stored:
                    if not isinstance(stmt, ast.Assign):
                        env.pop(name, None)
                        env.pop("flags:" + name, None)
                        path_vars.discard(name)

    def _stmt(self, stmt, qual, env, path_vars, guards):
        if isinstance(stmt, (ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            for dec in stmt.decorator_list:
                self._scan_expr(dec, qual, env, path_vars,
                                guards)
            inner_env = {}
            inner_paths = set()
            self._block(stmt.body, qual + stmt.name + ".",
                        inner_env, inner_paths, [])
            return
        if isinstance(stmt, ast.ClassDef):
            for dec in stmt.decorator_list:
                self._scan_expr(dec, qual, env, path_vars,
                                guards)
            self._block(stmt.body, qual + stmt.name + ".",
                        dict(env), set(path_vars), guards)
            return
        if isinstance(stmt, ast.If):
            test_guards = self._scan_test(
                stmt.test, qual, env, path_vars, guards)
            self._block(stmt.body, qual, dict(env),
                        set(path_vars), guards + test_guards)
            self._block(stmt.orelse, qual, dict(env),
                        set(path_vars), guards + test_guards)
            return test_guards
        if isinstance(stmt, ast.While):
            test_guards = self._scan_test(
                stmt.test, qual, env, path_vars, guards)
            self._block(stmt.body, qual, dict(env),
                        set(path_vars), guards + test_guards)
            self._block(stmt.orelse, qual, dict(env),
                        set(path_vars), guards + test_guards)
            return test_guards
        if isinstance(stmt, ast.Assert):
            test_guards = self._scan_test(
                stmt.test, qual, env, path_vars, guards)
            if stmt.msg:
                self._scan_expr(stmt.msg, qual, env, path_vars,
                                guards)
            return test_guards
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            self._scan_expr(stmt.iter, qual, env, path_vars,
                            guards)
            self._block(stmt.body, qual, dict(env),
                        set(path_vars), guards)
            self._block(stmt.orelse, qual, dict(env),
                        set(path_vars), guards)
            return
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                self._scan_expr(item.context_expr, qual, env,
                                path_vars, guards)
            self._block(stmt.body, qual, dict(env),
                        set(path_vars), guards)
            return
        if isinstance(stmt, ast.Try) or \
                (hasattr(ast, "TryStar") and
                 isinstance(stmt, ast.TryStar)):
            self._block(stmt.body, qual, dict(env),
                        set(path_vars), guards)
            for handler in stmt.handlers:
                self._block(handler.body, qual, dict(env),
                            set(path_vars), guards)
            self._block(stmt.orelse, qual, dict(env),
                        set(path_vars), guards)
            self._block(stmt.finalbody, qual, dict(env),
                        set(path_vars), guards)
            return
        # Simple statement: scan expressions, then update env.
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.expr):
                self._scan_expr(child, qual, env, path_vars,
                                guards)
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    truth = self._truthiness(stmt.value, env)
                    if truth is None:
                        env.pop(target.id, None)
                    else:
                        env[target.id] = truth
                    flags = self._flags(stmt.value, env)
                    if flags is None:
                        env.pop("flags:" + target.id, None)
                    else:
                        env["flags:" + target.id] = flags
                    if self._is_path_receiver(stmt.value,
                                              path_vars):
                        path_vars.add(target.id)
                    else:
                        path_vars.discard(target.id)


def scan(sources, exempt_tests=False, exclusions=()):
    """Scan {path: text}. Returns a verdict dict; never
    bare-empty."""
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
    elif counts["unknown"] or (
            counts["dynamic_skipped"] and not counts["safe"]):
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "findings": findings,
            "by_kind": by_kind, "counts": counts,
            "unused_exclusions": sorted(excluded -
                                        used_exclusions)}


def ratchet(result, baseline):
    """Tighten-only: any identity outside baseline is a
    regression, even when the total falls. Unknown scans
    cannot pass."""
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
    return {"status": "regression" if new else "ok",
            "new": new, "stale": stale, "live": len(live),
            "baseline": len(base)}
