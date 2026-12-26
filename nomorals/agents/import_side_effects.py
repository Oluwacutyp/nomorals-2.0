"""Import-time side-effect ratchet: work done merely by importing.

Importing a module should define things. A top-level ``open(...)``,
``requests.get(...)``, ``print(...)``, ``sys.path.append(...)`` or bare
``register_everything()`` runs on every import -- in every test shard,
CLI boot and doctor probe -- before any caller asked for it. It slows
boot, freezes environment/home values at import time, writes or reads
files as a surprise of ``import``, and makes a module unimportable on
a box where the effect cannot run. The ``if __name__ == "__main__":``
guard exists precisely so entry-point work does not do this.

Nothing in the tree measures it. Ruff's selected families
(E/F/W/I/B/UP/SIM in pyproject) have no import-time-effect rule; the
lazy-constants guard pins PEP 562 constants staying lazy and the
boot-hang diagnosis covers registry derivation, neither scans
top-level effectful calls; layering checks import direction, not what
executes during import.

This module is the pure measurement slice. Over path -> text mappings
it walks only code that executes at import: module body, class bodies,
top-level ``if``/``try``/``for``/``while``/``with`` bodies, decorator
expressions and default-argument values. Function bodies are deferred
(counted, never scanned). The main guard's body is deferred; its
``else`` branch executes and is scanned.

Flagged, by named kind:

* ``effectful_call`` -- a known effectful call (``open``/``input``/
  ``print``/``exec``/``eval``/``breakpoint``, ``os.system`` and kin,
  ``subprocess.*``, ``requests``/``httpx`` verbs, ``socket`` connects,
  ``time.sleep``, ``shutil`` mutations, ``Path`` read/write/touch
  attribute names, ``sys.exit``) anywhere it executes at import,
  assigned or discarded;
* ``discarded_top_level_call`` -- a bare statement call whose result
  nobody holds (``register_everything()``): it exists only for its
  effect, and that effect fires at import;
* ``env_freeze`` -- ``os.getenv``/``os.environ.get``/``environ[...]``
  read at import, freezing the value for the process;
* ``path_mutation`` -- ``sys.path.append``/``insert``/``extend`` at
  import, silently reshaping every later import;
* ``environ_mutation`` -- assignment into ``os.environ`` at import.

Counted, never flagged: exempt constructors (``re.compile``,
``get_logger``/``logging.getLogger``, ``Path(...)`` itself,
``dataclass``-style bare names are unknown, see below), deferred
function/main-guard bodies. Unknown assigned calls
(``X = compute()``) are counted and named ``unknown_calls`` -- the
scan does not guess whether they effect anything, and a scan whose
only top-level calls are unknown is ``unknown``, never ``clean``.
A shadowed root (``open = ...`` then ``open()``) is skipped and
counted. The ratchet regresses on any new site even when the total
falls, refuses exclusion widening, and names stale/future baselines.
Baseline transitions are tighten-only: blessing a new site is refused.

Site identity is ``path:qualname:kind:detail#ordinal``, stable
across line moves. Pure stdlib, no I/O, no wiring. Slice 2 is the repo door, a baseline
file and the CI gate; effects hidden inside an assigned unknown call
and metaclass ``__init_subclass__`` bodies are named residuals.
"""

from __future__ import annotations

import ast
import fnmatch
from collections.abc import Mapping

__all__ = [
    "scan_import_side_effects",
    "check_ratchet",
    "validate_baseline_transition",
    "make_baseline",
]

_DEFAULT_MAX_AGE_S = 90 * 24 * 3600

_BARE_EFFECTFUL = ("open", "input", "print", "exec", "eval",
                   "breakpoint", "exit", "quit", "__import__")
# root -> attribute names that effect something when called
_ROOT_EFFECTFUL = {
    "os": ("system", "popen", "makedirs", "mkdir", "remove", "unlink",
           "rename", "renames", "rmdir", "removedirs", "chdir",
           "setenv", "putenv", "unsetenv", "kill", "fork", "execv",
           "execve", "execl", "spawnl", "spawnv", "truncate", "chmod",
           "chown", "symlink", "link", "mknod", "mkfifo"),
    "sys": ("exit",),
    "subprocess": ("run", "call", "check_call", "check_output",
                   "Popen", "getoutput", "getstatusoutput"),
    "requests": ("get", "post", "put", "patch", "delete", "head",
                 "options", "request", "Session"),
    "httpx": ("get", "post", "put", "patch", "delete", "head",
              "options", "request", "Client", "AsyncClient"),
    "socket": ("create_connection", "socket", "getaddrinfo",
               "gethostbyname"),
    "time": ("sleep",),
    "shutil": ("copy", "copy2", "copyfile", "copymode", "copystat",
               "copytree", "move", "rmtree", "chown"),
    "threading": ("Thread", "Timer"),
    "logging": ("basicConfig",),
    "urllib": ("request",),
}
# attribute names effectful on any receiver (Path-shaped)
_ATTR_EFFECTFUL = ("read_text", "write_text", "read_bytes",
                   "write_bytes", "touch", "mkdir", "unlink",
                   "rmdir", "rename", "replace", "symlink_to",
                   "hardlink_to", "connect", "bind", "listen",
                   "sendall", "urlopen")
_EXEMPT_DOTTED = ("re.compile", "logging.getLogger", "get_logger",
                  "Path", "pathlib.Path", "PurePath",
                  "pathlib.PurePath", "namedtuple",
                  "collections.namedtuple", "dataclass",
                  "dataclasses.dataclass", "field",
                  "dataclasses.field", "register_cap", "env_int",
                  "env_limit")
_ENV_READ_ROOTS = ("os",)


def _bad(field: str, detail: str) -> dict:
    return {"verdict": "bad_input", "field": field, "detail": detail,
            "sites": [], "counts": {}}


def _excluded(path: str, exclusions: tuple[str, ...]) -> str | None:
    for pat in exclusions:
        if pat.endswith("/") and path.startswith(pat):
            return pat
        if path == pat or fnmatch.fnmatch(path, pat):
            return pat
    return None


def _dotted(node: ast.AST) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


class _Scanner:
    def __init__(self, path: str) -> None:
        self.path = path
        self.sites: list[dict] = []
        self.ordinals: dict[tuple[str, str, str], int] = {}
        self.aliases: dict[str, str] = {}   # local root -> real root
        self.from_imports: dict[str, str] = {}  # local name -> dotted
        self.shadowed: set[str] = set()
        self.counts = {
            "top_level_calls": 0, "effectful": 0, "discarded": 0,
            "env_freeze": 0, "path_mutation": 0, "environ_mutation": 0,
            "unknown_calls": 0, "exempt_calls": 0, "deferred_bodies": 0,
            "main_guard_bodies": 0, "shadowed_skipped": 0,
            "class_bodies": 0,
        }
        self.unknown_names: list[str] = []

    # -- imports / shadowing -------------------------------------
    def collect_imports(self, tree: ast.Module) -> None:
        for node in tree.body:
            if isinstance(node, ast.Import):
                for a in node.names:
                    root = a.name.split(".")[0]
                    self.aliases[a.asname or root] = root
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    for a in node.names:
                        self.from_imports[a.asname or a.name] = (
                            f"{node.module}.{a.name}")
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = (node.targets if isinstance(node, ast.Assign)
                           else [node.target])
                for t in targets:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name) and isinstance(
                                n.ctx, ast.Store):
                            if n.id in _BARE_EFFECTFUL or n.id in (
                                    "os", "sys", "subprocess",
                                    "requests", "httpx", "socket",
                                    "time", "shutil", "threading"):
                                self.shadowed.add(n.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                if node.name in _BARE_EFFECTFUL:
                    self.shadowed.add(node.name)

    def resolve(self, dotted: str) -> str:
        root, _, rest = dotted.partition(".")
        if root in self.from_imports and not rest:
            return self.from_imports[root]
        real = self.aliases.get(root, root)
        return real + ("." + rest if rest else "")

    def add_site(self, qualname: str, kind: str, detail: str,
                 line: int) -> None:
        slug = "".join(c if c.isalnum() else "_" for c in detail)
        key = (qualname, kind, slug)
        ordinal = self.ordinals.get(key, 0)
        self.ordinals[key] = ordinal + 1
        self.sites.append({
            "id": f"{self.path}:{qualname}:{kind}:{slug}#{ordinal}",
            "path": self.path, "qualname": qualname, "kind": kind,
            "detail": detail, "line": line,
        })

    # -- call classification --------------------------------------
    def classify_call(self, call: ast.Call, qualname: str,
                      discarded: bool) -> None:
        self.counts["top_level_calls"] += 1
        dotted = _dotted(call.func)
        if dotted is None:
            # receiver is itself a call/subscript: Path(x).write_text()
            if isinstance(call.func, ast.Attribute) and (
                    call.func.attr in _ATTR_EFFECTFUL):
                self.counts["effectful"] += 1
                self.add_site(qualname, "effectful_call",
                              f".{call.func.attr}(...)", call.lineno)
            elif discarded:
                self.counts["discarded"] += 1
                self.add_site(qualname, "discarded_top_level_call",
                              "<computed>(...)", call.lineno)
            else:
                self.counts["unknown_calls"] += 1
                self.unknown_names.append("<computed>")
            return
        root = dotted.split(".")[0]
        if root in self.shadowed:
            self.counts["shadowed_skipped"] += 1
            return
        resolved = self.resolve(dotted)
        rroot, _, rattr = resolved.partition(".")
        if resolved in _EXEMPT_DOTTED or dotted in _EXEMPT_DOTTED:
            self.counts["exempt_calls"] += 1
            return
        if resolved in ("os.getenv", "os.environ.get") or (
                rroot in _ENV_READ_ROOTS and rattr == "getenv"):
            self.counts["env_freeze"] += 1
            self.add_site(qualname, "env_freeze", resolved, call.lineno)
            return
        if resolved in ("sys.path.append", "sys.path.insert",
                        "sys.path.extend"):
            self.counts["path_mutation"] += 1
            self.add_site(qualname, "path_mutation", resolved,
                          call.lineno)
            return
        effectful = (
            ("." not in resolved and resolved in _BARE_EFFECTFUL)
            or (rroot in _ROOT_EFFECTFUL
                and rattr.split(".")[0] in _ROOT_EFFECTFUL[rroot])
            or ("." in resolved
                and resolved.rsplit(".", 1)[1] in _ATTR_EFFECTFUL
                and rroot not in ("re", "logging")))
        if effectful:
            self.counts["effectful"] += 1
            self.add_site(qualname, "effectful_call", resolved,
                          call.lineno)
            return
        if discarded:
            self.counts["discarded"] += 1
            self.add_site(qualname, "discarded_top_level_call",
                          resolved, call.lineno)
            return
        self.counts["unknown_calls"] += 1
        self.unknown_names.append(resolved)

    def scan_expr(self, node: ast.AST, qualname: str,
                  discarded: bool = False) -> None:
        """Scan an import-executed expression for calls / env reads."""
        if isinstance(node, ast.Call):
            self.classify_call(node, qualname, discarded)
            for arg in list(node.args) + [k.value for k in node.keywords]:
                self.scan_expr(arg, qualname)
            if isinstance(node.func, ast.Attribute):
                self.scan_expr(node.func.value, qualname)
            return
        if isinstance(node, ast.Subscript):
            dotted = _dotted(node.value)
            if dotted and self.resolve(dotted) == "os.environ":
                self.counts["env_freeze"] += 1
                self.add_site(qualname, "env_freeze", "os.environ[...]",
                              node.lineno)
                return
        if isinstance(node, (ast.Lambda,)):
            self.counts["deferred_bodies"] += 1
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.scan_expr(child, qualname)
            elif isinstance(child, ast.comprehension):
                self.scan_expr(child.iter, qualname)
                for cond in child.ifs:
                    self.scan_expr(cond, qualname)

    # -- statement walk (import-executed only) --------------------
    def is_main_guard(self, node: ast.If) -> bool:
        test = node.test
        if not (isinstance(test, ast.Compare) and len(test.ops) == 1
                and isinstance(test.ops[0], ast.Eq)):
            return False
        sides = [test.left, test.comparators[0]]
        names = [s.id for s in sides if isinstance(s, ast.Name)]
        consts = [s.value for s in sides
                  if isinstance(s, ast.Constant)]
        return "__name__" in names and "__main__" in consts

    def scan_body(self, body: list[ast.stmt], qualname: str) -> None:
        for node in body:
            self.scan_stmt(node, qualname)

    def scan_stmt(self, node: ast.stmt, qualname: str) -> None:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                self.scan_expr(dec, qualname, discarded=True)
            for default in (list(node.args.defaults)
                            + [d for d in node.args.kw_defaults if d]):
                self.scan_expr(default, qualname)
            self.counts["deferred_bodies"] += 1
            return
        if isinstance(node, ast.ClassDef):
            for dec in node.decorator_list:
                self.scan_expr(dec, qualname, discarded=True)
            for base in node.bases:
                self.scan_expr(base, qualname)
            for kw in node.keywords:
                self.scan_expr(kw.value, qualname)
            self.counts["class_bodies"] += 1
            inner = (node.name if qualname == "<module>"
                     else f"{qualname}.{node.name}")
            self.scan_body(node.body, inner)
            return
        if isinstance(node, ast.If):
            self.scan_expr(node.test, qualname)
            if self.is_main_guard(node):
                self.counts["main_guard_bodies"] += 1
                self.scan_body(node.orelse, qualname)
            else:
                self.scan_body(node.body, qualname)
                self.scan_body(node.orelse, qualname)
            return
        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            self.scan_expr(node.iter if isinstance(
                node, (ast.For, ast.AsyncFor)) else node.test, qualname)
            self.scan_body(node.body, qualname)
            self.scan_body(node.orelse, qualname)
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                self.scan_expr(item.context_expr, qualname)
            self.scan_body(node.body, qualname)
            return
        if isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
            self.scan_body(node.body, qualname)
            for handler in node.handlers:
                self.scan_body(handler.body, qualname)
            self.scan_body(node.orelse, qualname)
            self.scan_body(node.finalbody, qualname)
            return
        if isinstance(node, ast.Expr):
            if isinstance(node.value, ast.Constant):
                return  # docstring / bare literal
            self.scan_expr(node.value, qualname, discarded=True)
            return
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = (node.targets if isinstance(node, ast.Assign)
                       else [node.target])
            for t in targets:
                if isinstance(t, ast.Subscript):
                    dotted = _dotted(t.value)
                    if dotted and self.resolve(dotted) == "os.environ":
                        self.counts["environ_mutation"] += 1
                        self.add_site(qualname, "environ_mutation",
                                      "os.environ[...] =", node.lineno)
            if node.value is not None:
                self.scan_expr(node.value, qualname)
            return
        if isinstance(node, ast.Return):
            if node.value is not None:
                self.scan_expr(node.value, qualname)
            return
        # anything else at import: scan its expressions honestly
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.scan_expr(child, qualname)
            elif isinstance(child, ast.stmt):
                self.scan_stmt(child, qualname)


def scan_import_side_effects(sources, exclusions=()) -> dict:
    """Scan path -> text sources for import-time side effects."""
    if not isinstance(sources, Mapping):
        return _bad("sources", "sources must be a path->text mapping")
    if isinstance(exclusions, str) or not all(
            isinstance(e, str) for e in exclusions):
        return _bad("exclusions", "exclusions must be a list of strings")
    exclusions = tuple(exclusions)
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "excluded": [], "unused_exclusions": list(exclusions),
                "parse_errors": [], "unknown_calls": [],
                "denominator": "0 files"}
    sites: list[dict] = []
    excluded: list[str] = []
    used: set[str] = set()
    parse_errors: list[str] = []
    unknown_names: list[str] = []
    totals = {"files_scanned": 0, "files_excluded": 0,
              "top_level_calls": 0, "effectful": 0, "discarded": 0,
              "env_freeze": 0, "path_mutation": 0,
              "environ_mutation": 0, "unknown_calls": 0,
              "exempt_calls": 0, "deferred_bodies": 0,
              "main_guard_bodies": 0, "shadowed_skipped": 0,
              "class_bodies": 0}
    for path in sorted(sources):
        text = sources[path]
        if not isinstance(path, str) or not isinstance(text, str):
            return _bad("sources", "paths and texts must be strings")
        pat = _excluded(path, exclusions)
        if pat is not None:
            excluded.append(path)
            used.add(pat)
            totals["files_excluded"] += 1
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            parse_errors.append(f"{path}: {exc.msg}")
            continue
        scanner = _Scanner(path)
        scanner.collect_imports(tree)
        scanner.scan_body(tree.body, "<module>")
        totals["files_scanned"] += 1
        for key in totals:
            if key in scanner.counts:
                totals[key] += scanner.counts[key]
        sites.extend(scanner.sites)
        unknown_names.extend(scanner.unknown_names)
    unused = [p for p in exclusions if p not in used]
    if parse_errors:
        verdict = "unknown"
    elif totals["files_scanned"] == 0:
        verdict = "unknown"  # everything excluded: nothing measured
    elif sites:
        verdict = "side_effects_found"
    elif totals["unknown_calls"]:
        verdict = "unknown"  # unguessed calls: not proven clean
    elif totals["top_level_calls"] == 0:
        verdict = "no_top_level_calls"
    else:
        verdict = "clean"
    return {
        "verdict": verdict,
        "sites": sites,
        "counts": totals,
        "excluded": excluded,
        "unused_exclusions": unused,
        "parse_errors": parse_errors,
        "unknown_calls": sorted(set(unknown_names)),
        "denominator": (
            f"{totals['top_level_calls']} top-level calls in "
            f"{totals['files_scanned']} files "
            f"({totals['files_excluded']} excluded)"),
    }


def make_baseline(scan: dict, recorded_at: float) -> dict:
    if isinstance(recorded_at, bool) or not isinstance(
            recorded_at, (int, float)):
        return _bad("recorded_at", "recorded_at must be epoch seconds")
    return {
        "sites": sorted(s["id"] for s in scan.get("sites", [])),
        "exclusions": sorted(scan.get("excluded", [])),
        "recorded_at": recorded_at,
    }


def _baseline_sites(baseline) -> list[str] | None:
    if not isinstance(baseline, Mapping):
        return None
    sites = baseline.get("sites")
    if not isinstance(sites, list) or not all(
            isinstance(s, str) for s in sites):
        return None
    return sites


def check_ratchet(scan: dict, baseline, now_s: float,
                  max_age_s: float = _DEFAULT_MAX_AGE_S) -> dict:
    """New import-time sites regress even when the total falls."""
    if isinstance(now_s, bool) or not isinstance(now_s, (int, float)):
        return _bad("now_s", "now_s must be epoch seconds")
    sites = _baseline_sites(baseline)
    if sites is None:
        return _bad("baseline", "baseline needs a sites list")
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown_scan",
                "detail": "an unmeasured scan cannot ratchet",
                "new_sites": []}
    recorded = baseline.get("recorded_at")
    if isinstance(recorded, bool) or not isinstance(
            recorded, (int, float)):
        return _bad("baseline.recorded_at", "recorded_at must be epoch")
    if recorded > now_s:
        return {"verdict": "stale_baseline", "detail": "future baseline",
                "new_sites": []}
    if now_s - recorded > max_age_s:
        return {"verdict": "stale_baseline",
                "detail": "baseline too old", "new_sites": []}
    base_excl = baseline.get("exclusions", [])
    scan_excl = scan.get("excluded", [])
    widened = sorted(set(scan_excl) - set(base_excl))
    if widened:
        return {"verdict": "regression",
                "detail": "exclusion widening refused",
                "widened_exclusions": widened, "new_sites": []}
    current = sorted(s["id"] for s in scan.get("sites", []))
    new_sites = sorted(set(current) - set(sites))
    if new_sites:
        return {"verdict": "regression", "new_sites": new_sites,
                "detail": "new import-time site(s) despite total "
                          f"{len(sites)} -> {len(current)}"}
    return {"verdict": "ok", "new_sites": [],
            "detail": f"sites {len(sites)} -> {len(current)}"}


def validate_baseline_transition(old, new) -> dict:
    """Tighten-only: blessing a new site or exclusion is refused."""
    old_sites = _baseline_sites(old)
    new_sites = _baseline_sites(new)
    if old_sites is None or new_sites is None:
        return _bad("baseline", "both baselines need sites lists")
    blessed = sorted(set(new_sites) - set(old_sites))
    if blessed:
        return {"verdict": "refused", "blessed_sites": blessed,
                "detail": "baseline transition may not bless new sites"}
    old_excl = old.get("exclusions", [])
    new_excl = new.get("exclusions", [])
    added = sorted(set(new_excl) - set(old_excl))
    if added:
        return {"verdict": "refused", "added_exclusions": added,
                "detail": "baseline transition may not add exclusions"}
    return {"verdict": "ok",
            "detail": f"sites {len(old_sites)} -> {len(new_sites)}"}
