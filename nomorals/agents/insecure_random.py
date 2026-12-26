"""Insecure-randomness ratchet (coding workshop 27).

Devon mints session tokens, OTPs, invite/reset codes and nonces in a
long-running, multi-audience process.  The ``random`` module is a
Mersenne Twister: observe enough outputs and every future output is
predictable, so a token or code drawn from it is forgeable.
``uuid.uuid1`` leaks the host MAC address and a timestamp, and a value
derived from the wall clock is guessable to the second.  The secure
organs already exist (``secrets``, ``random.SystemRandom``,
``uuid.uuid4``); nothing statically finds the insecure sites bypassing
them.  Ruff's select list (E/F/W/I/B/UP/SIM) has no S family (S311 is
the random rule) and the security audit patterns carry no random rule.

This pure slice scans path -> text mappings and flags, by identity:

- ``security_random``: a ``random`` call (module, from-import, or a
  ``random.Random`` instance) whose value lands in a security-named
  context -- assignment/attribute/dict-key/keyword target, or a
  security-named enclosing function -- or any ``random`` call in a
  security/auth/session/token/password path.
- ``global_seed_mutation``: ``random.seed(...)`` in production code,
  which makes every later draw predictable and perturbs the shared
  global generator for every other caller.
- ``uuid1_time_mac``: ``uuid.uuid1`` anywhere in production code.
- ``deterministic_uuid_security``: ``uuid3``/``uuid5`` (name hashes,
  not randomness) in a security-named context.
- ``time_derived_security``: a security-named value assigned from
  ``time.time()``/``time.time_ns()``/``datetime.now().timestamp()``.

Non-security ``random`` calls (games, sampling, jitter) are counted
and classified, never flagged: the denominator is named so "clean"
means "every draw was classified", not "nothing was looked at".
``secrets.*``, ``SystemRandom`` and ``uuid4`` are counted as secure.
Shadowed ``random`` roots are skipped and counted; unknown receivers
are never guessed.  Test files are exempt and counted (opt-in to
include).  Empty input is ``no_sources``, a scan with no randomness
sites at all is ``no_random_sites``, parse failure is ``unknown`` --
none of them is clean.  Garbage is ``bad_input`` naming the field.

Residuals, named: a security value minted through a neutrally named
helper (``make_id()`` returning ``random.choice``) is classified
non-security; ``hash()``-derived tokens are not followed; ordinal
identity shifts if a same-kind site is inserted above another in one
qualname.  Slice 2 is the repo door, baseline file and CI gate.
"""

from __future__ import annotations

import ast
import fnmatch
import re

__all__ = [
    "scan_insecure_random",
    "make_baseline",
    "check_ratchet",
    "validate_baseline_transition",
]

_RANDOM_METHODS = {
    "random", "randint", "randrange", "choice", "choices", "sample",
    "shuffle", "uniform", "getrandbits", "randbytes", "gauss",
    "normalvariate", "triangular", "betavariate", "expovariate",
    "gammavariate", "lognormvariate", "paretovariate", "vonmisesvariate",
    "weibullvariate",
}
_SECURITY_TOKENS = {
    "token", "secret", "password", "passwd", "otp", "session", "auth",
    "credential", "credentials", "nonce", "salt", "csrf", "apikey",
    "privatekey", "verification", "reset", "invite", "cookie",
    "signature", "hmac", "key",
}
_SECURITY_PHRASES = ("api_key", "private_key", "verification_code",
                     "reset_code", "invite_code", "session_id",
                     "auth_token", "access_token", "refresh_token")
_SECURITY_PATH = ("security", "auth", "session", "token", "password",
                  "credential", "otp")
_TEST_RE = re.compile(r"(^|/)(tests?|conftest\.py)(/|$)|(^|/)test_[^/]*\.py$|_test\.py$")
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _tokens(name: str) -> set[str]:
    parts = re.split(r"[^A-Za-z0-9]+", _CAMEL_RE.sub("_", name).lower())
    return {p for p in parts if p}


def _is_security_name(name: str) -> bool:
    low = name.lower()
    if any(p in low for p in _SECURITY_PHRASES):
        return True
    toks = _tokens(name)
    # bare "key" is too common (dict key); only with a security partner
    if toks & (_SECURITY_TOKENS - {"key"}):
        return True
    return "key" in toks and bool(toks & {"api", "private", "secret", "auth", "session"})


def _is_test_path(path: str) -> bool:
    return bool(_TEST_RE.search(path.replace("\\", "/")))


def _bad(field: str, detail: str) -> dict:
    return {"verdict": "bad_input", "field": field, "detail": detail, "sites": []}


class _Scanner(ast.NodeVisitor):
    def __init__(self, path: str, security_path: bool) -> None:
        self.path = path
        self.security_path = security_path
        self.qualname: list[str] = []
        self.random_roots: set[str] = set()      # module aliases for random
        self.uuid_roots: set[str] = set()
        self.time_roots: set[str] = set()
        self.datetime_roots: set[str] = set()
        self.secrets_roots: set[str] = set()
        self.from_random: dict[str, str] = {}    # local name -> method
        self.from_uuid: dict[str, str] = {}
        self.from_time: dict[str, str] = {}
        self.from_secrets: set[str] = set()
        self.rng_instances: set[str] = set()     # names bound to Random(...)
        self.secure_rng_instances: set[str] = set()
        self.shadowed: set[str] = set()          # bound names shadowing roots
        self.sites: list[dict] = []
        self.counts = {
            "random_calls": 0, "non_security_classified": 0,
            "secure_calls": 0, "shadowed_skipped": 0,
            "unknown_receiver": 0,
        }
        self._ordinals: dict[tuple, int] = {}
        self._context: list[str] = []            # security context names

    # -- identity -----------------------------------------------------
    def _add_site(self, kind: str, detail: str, context: str, line: int) -> None:
        qual = ".".join(self.qualname) or "<module>"
        key = (qual, kind, detail, context)
        ordinal = self._ordinals.get(key, 0)
        self._ordinals[key] = ordinal + 1
        self.sites.append({
            "id": f"{self.path}:{qual}:{kind}:{detail}:{context}#{ordinal}",
            "path": self.path, "qualname": qual, "kind": kind,
            "detail": detail, "context": context, "line": line,
        })

    # -- imports ------------------------------------------------------
    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            local = alias.asname or alias.name.split(".")[0]
            if alias.name == "random":
                self.random_roots.add(local)
            elif alias.name == "uuid":
                self.uuid_roots.add(local)
            elif alias.name == "time":
                self.time_roots.add(local)
            elif alias.name == "secrets":
                self.secrets_roots.add(local)
            elif alias.name in ("datetime",):
                self.datetime_roots.add(local)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            local = alias.asname or alias.name
            if node.module == "random":
                if alias.name in _RANDOM_METHODS or alias.name in ("seed", "Random", "SystemRandom"):
                    self.from_random[local] = alias.name
            elif node.module == "uuid":
                self.from_uuid[local] = alias.name
            elif node.module == "time":
                self.from_time[local] = alias.name
            elif node.module == "secrets":
                self.from_secrets.add(local)
            elif node.module == "datetime" and alias.name == "datetime":
                self.datetime_roots.add(local)

    # -- scopes -------------------------------------------------------
    def _bound_names(self, node) -> set[str]:
        names = set()
        args = node.args
        for a in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
            names.add(a.arg)
        if args.vararg:
            names.add(args.vararg.arg)
        if args.kwarg:
            names.add(args.kwarg.arg)
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                names.add(sub.id)
        return names

    def _visit_function(self, node) -> None:
        bound = self._bound_names(node)
        roots = (self.random_roots | self.uuid_roots | self.time_roots
                 | set(self.from_random) | set(self.from_uuid))
        newly = (bound & roots) - self.shadowed
        # a name bound in this scope that is also an import root shadows it,
        # unless the binding is the rng instance tracking below
        self.shadowed |= newly
        self.qualname.append(node.name)
        if _is_security_name(node.name):
            self._context.append(node.name)
            for child in node.body:
                self.visit(child)
            self._context.pop()
        else:
            for child in node.body:
                self.visit(child)
        self.qualname.pop()
        self.shadowed -= newly

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.qualname.append(node.name)
        for child in node.body:
            self.visit(child)
        self.qualname.pop()

    # -- context-carrying assignments ---------------------------------
    def _target_names(self, target) -> list[str]:
        names = []
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, ast.Attribute):
            names.append(target.attr)
        elif isinstance(target, ast.Subscript):
            sl = target.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                names.append(sl.value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                names.extend(self._target_names(elt))
        return names

    def _visit_with_context(self, names: list[str], value) -> None:
        sec = [n for n in names if _is_security_name(n)]
        # track rng instances: x = random.Random(...) / SystemRandom(...)
        if isinstance(value, ast.Call) and names:
            kind = self._rng_constructor(value)
            if kind == "random":
                self.rng_instances.update(names)
            elif kind == "secure":
                self.secure_rng_instances.update(names)
        if sec:
            self._context.append(sec[0])
            self.visit(value)
            self._context.pop()
        else:
            self.visit(value)

    def visit_Assign(self, node: ast.Assign) -> None:
        names: list[str] = []
        for t in node.targets:
            names.extend(self._target_names(t))
        self._visit_with_context(names, node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self._visit_with_context(self._target_names(node.target), node.value)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self._visit_with_context(self._target_names(node.target), node.value)

    def visit_Dict(self, node: ast.Dict) -> None:
        for key, value in zip(node.keys, node.values):
            if isinstance(key, ast.Constant) and isinstance(key.value, str) \
                    and _is_security_name(key.value):
                self._context.append(key.value)
                self.visit(value)
                self._context.pop()
            else:
                self.visit(value)

    def visit_keyword(self, node: ast.keyword) -> None:
        if node.arg and _is_security_name(node.arg):
            self._context.append(node.arg)
            self.visit(node.value)
            self._context.pop()
        else:
            self.visit(node.value)

    # -- call classification ------------------------------------------
    def _rng_constructor(self, node: ast.Call) -> str | None:
        func = node.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            root, attr = func.value.id, func.attr
            if root in self.random_roots and root not in self.shadowed:
                if attr == "Random":
                    return "random"
                if attr == "SystemRandom":
                    return "secure"
        if isinstance(func, ast.Name) and func.id in self.from_random \
                and func.id not in self.shadowed:
            if self.from_random[func.id] == "Random":
                return "random"
            if self.from_random[func.id] == "SystemRandom":
                return "secure"
        return None

    def _security_context(self) -> str | None:
        if self._context:
            return self._context[-1]
        if self.security_path:
            return f"security_path:{self.path}"
        return None

    def _flag_random(self, detail: str, node: ast.Call,
                     arg_security: str | None = None) -> None:
        self.counts["random_calls"] += 1
        ctx = self._security_context() or arg_security
        if ctx:
            self._add_site("security_random", detail, ctx, node.lineno)
        else:
            self.counts["non_security_classified"] += 1

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        # rng constructor itself: counted when visited as value; still
        # walk args (a seed argument may itself draw)
        if self._rng_constructor(node):
            for child in list(node.args) + [k.value for k in node.keywords]:
                self.visit(child)
            return
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            root, attr = func.value.id, func.attr
            if root in self.shadowed and root in (
                    self.random_roots | self.uuid_roots | self.time_roots
                    | self.secrets_roots):
                self.counts["shadowed_skipped"] += 1
                self.generic_visit(node)
                return
            if root in self.random_roots:
                if attr == "seed":
                    self.counts["random_calls"] += 1
                    self._add_site("global_seed_mutation", "random.seed",
                                   self._security_context() or "global",
                                   node.lineno)
                elif attr in _RANDOM_METHODS:
                    arg_sec = None
                    if attr in ("shuffle", "sample", "choice", "choices") and node.args:
                        for n in self._target_names(node.args[0]) if isinstance(
                                node.args[0], (ast.Name, ast.Attribute)) else []:
                            if _is_security_name(n):
                                arg_sec = n
                    self._flag_random(f"random.{attr}", node, arg_sec)
                self.generic_visit(node)
                return
            if root in self.rng_instances:
                if attr in _RANDOM_METHODS:
                    self._flag_random(f"Random.{attr}", node)
                elif attr == "seed":
                    self.counts["random_calls"] += 1
                    ctx = self._security_context()
                    if ctx:
                        self._add_site("security_random", "Random.seed", ctx,
                                       node.lineno)
                    else:
                        self.counts["non_security_classified"] += 1
                self.generic_visit(node)
                return
            if root in self.secure_rng_instances or root in self.secrets_roots:
                self.counts["secure_calls"] += 1
                self.generic_visit(node)
                return
            if root in self.uuid_roots:
                self._uuid_call(attr, node)
                self.generic_visit(node)
                return
            if root in self.time_roots and attr in ("time", "time_ns"):
                ctx = self._security_context()
                if ctx:
                    self._add_site("time_derived_security", f"time.{attr}",
                                   ctx, node.lineno)
                self.generic_visit(node)
                return
            if attr in _RANDOM_METHODS and ("rng" in root or "random" in root):
                self.counts["unknown_receiver"] += 1
            self.generic_visit(node)
            return
        if isinstance(func, ast.Name):
            name = func.id
            if name in self.shadowed and name in (
                    set(self.from_random) | set(self.from_uuid)
                    | set(self.from_time) | self.from_secrets):
                self.counts["shadowed_skipped"] += 1
                self.generic_visit(node)
                return
            if name in self.from_random:
                method = self.from_random[name]
                if method == "seed":
                    self.counts["random_calls"] += 1
                    self._add_site("global_seed_mutation", "random.seed",
                                   self._security_context() or "global",
                                   node.lineno)
                elif method in _RANDOM_METHODS:
                    self._flag_random(f"random.{method}", node)
                self.generic_visit(node)
                return
            if name in self.from_uuid:
                self._uuid_call(self.from_uuid[name], node)
                self.generic_visit(node)
                return
            if name in self.from_time and self.from_time[name] in ("time", "time_ns"):
                ctx = self._security_context()
                if ctx:
                    self._add_site("time_derived_security",
                                   f"time.{self.from_time[name]}", ctx,
                                   node.lineno)
                self.generic_visit(node)
                return
            if name in self.from_secrets:
                self.counts["secure_calls"] += 1
                self.generic_visit(node)
                return
        # datetime.now().timestamp() in a security context
        if isinstance(func, ast.Attribute) and func.attr == "timestamp" \
                and isinstance(func.value, ast.Call) \
                and isinstance(func.value.func, ast.Attribute) \
                and func.value.func.attr in ("now", "utcnow") \
                and isinstance(func.value.func.value, ast.Name) \
                and func.value.func.value.id in self.datetime_roots:
            ctx = self._security_context()
            if ctx:
                self._add_site("time_derived_security",
                               "datetime.now().timestamp", ctx, node.lineno)
        self.generic_visit(node)

    def _uuid_call(self, attr: str, node: ast.Call) -> None:
        if attr == "uuid1":
            self._add_site("uuid1_time_mac", "uuid.uuid1",
                           self._security_context() or "any", node.lineno)
        elif attr in ("uuid3", "uuid5"):
            ctx = self._security_context()
            if ctx:
                self._add_site("deterministic_uuid_security", f"uuid.{attr}",
                               ctx, node.lineno)
            else:
                self.counts["non_security_classified"] += 1
        elif attr == "uuid4":
            self.counts["secure_calls"] += 1


def scan_insecure_random(sources, exclusions=(), include_test_files=False) -> dict:
    """Scan path -> text sources for insecure-randomness sites."""
    if not isinstance(sources, dict):
        return _bad("sources", "expected dict of path -> text")
    if not isinstance(exclusions, (tuple, list)) or \
            not all(isinstance(e, str) for e in exclusions):
        return _bad("exclusions", "expected tuple/list of glob strings")
    if not isinstance(include_test_files, bool):
        return _bad("include_test_files", "expected bool")
    for path, text in sources.items():
        if not isinstance(path, str) or not isinstance(text, str):
            return _bad("sources", f"path and text must be str, got {path!r}")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "excluded": [], "unused_exclusions": list(exclusions)}

    excluded, used = [], set()
    sites: list[dict] = []
    counts = {"files_scanned": 0, "files_exempt_test": 0,
              "random_calls": 0, "non_security_classified": 0,
              "secure_calls": 0, "shadowed_skipped": 0,
              "unknown_receiver": 0}
    parse_errors = []
    for path in sorted(sources):
        matched = [e for e in exclusions if fnmatch.fnmatch(path, e)]
        if matched:
            excluded.append(path)
            used.update(matched)
            continue
        if _is_test_path(path) and not include_test_files:
            counts["files_exempt_test"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError as exc:
            parse_errors.append({"path": path, "error": str(exc)})
            continue
        counts["files_scanned"] += 1
        low = path.lower()
        scanner = _Scanner(path, any(t in low for t in _SECURITY_PATH))
        scanner.visit(tree)
        sites.extend(scanner.sites)
        for k, v in scanner.counts.items():
            counts[k] += v

    unused = [e for e in exclusions if e not in used]
    result = {
        "sites": sites, "counts": counts, "excluded": excluded,
        "unused_exclusions": unused, "exclusions": list(exclusions),
        "parse_errors": parse_errors,
        "denominator": counts["random_calls"] + counts["secure_calls"],
    }
    if parse_errors:
        result["verdict"] = "unknown"
    elif counts["files_scanned"] == 0:
        result["verdict"] = "unknown"
        result["detail"] = "nothing scanned (all excluded or test-exempt)"
    elif sites:
        result["verdict"] = "flagged_found"
    elif result["denominator"] == 0 and counts["unknown_receiver"] == 0:
        result["verdict"] = "no_random_sites"
    else:
        result["verdict"] = "clean"
    return result


def make_baseline(scan: dict, recorded_at: float) -> dict:
    if not isinstance(scan, dict) or "sites" not in scan:
        return _bad("scan", "expected a scan result")
    if not isinstance(recorded_at, (int, float)) or isinstance(recorded_at, bool):
        return _bad("recorded_at", "expected epoch seconds")
    return {
        "sites": sorted(s["id"] for s in scan["sites"]),
        "exclusions": list(scan.get("exclusions", [])),
        "recorded_at": float(recorded_at),
    }


def _validate_baseline(baseline, field="baseline"):
    if not isinstance(baseline, dict):
        return _bad(field, "expected dict")
    if not isinstance(baseline.get("sites"), list) or \
            not all(isinstance(s, str) for s in baseline["sites"]):
        return _bad(field, "sites must be a list of site ids")
    if not isinstance(baseline.get("exclusions", []), list):
        return _bad(field, "exclusions must be a list")
    rec = baseline.get("recorded_at")
    if not isinstance(rec, (int, float)) or isinstance(rec, bool):
        return _bad(field, "recorded_at must be epoch seconds")
    return None


def check_ratchet(scan: dict, baseline: dict, now_s: float,
                  max_age_s: float = 90 * 24 * 3600) -> dict:
    """New flagged site regresses even when the total falls."""
    if not isinstance(scan, dict) or "verdict" not in scan:
        return _bad("scan", "expected a scan result")
    err = _validate_baseline(baseline)
    if err:
        return err
    if not isinstance(now_s, (int, float)) or isinstance(now_s, bool):
        return _bad("now_s", "expected epoch seconds")
    if scan["verdict"] in ("unknown", "no_sources", "bad_input"):
        return {"verdict": "unknown_scan",
                "detail": f"scan verdict {scan['verdict']} cannot ratchet"}
    recorded = float(baseline["recorded_at"])
    if recorded > now_s:
        return {"verdict": "stale_baseline", "detail": "baseline from the future"}
    if now_s - recorded > max_age_s:
        return {"verdict": "stale_baseline",
                "detail": f"baseline age {now_s - recorded:.0f}s exceeds {max_age_s:.0f}s"}
    widened = sorted(set(scan.get("exclusions", []))
                     - set(baseline.get("exclusions", [])))
    if widened:
        return {"verdict": "regression", "reason": "exclusion_widening",
                "widened_exclusions": widened}
    current = sorted(s["id"] for s in scan["sites"])
    new_sites = sorted(set(current) - set(baseline["sites"]))
    removed = sorted(set(baseline["sites"]) - set(current))
    if new_sites:
        return {"verdict": "regression", "reason": "new_sites",
                "new_sites": new_sites, "removed_sites": removed,
                "total_before": len(baseline["sites"]),
                "total_after": len(current)}
    return {"verdict": "pass", "removed_sites": removed,
            "total_before": len(baseline["sites"]),
            "total_after": len(current)}


def validate_baseline_transition(old: dict, new: dict) -> dict:
    """Tighten-only: no blessing new sites, no wider exclusions."""
    for field, base in (("old", old), ("new", new)):
        err = _validate_baseline(base, field)
        if err:
            return err
    blessed = sorted(set(new["sites"]) - set(old["sites"]))
    if blessed:
        return {"verdict": "regression", "reason": "blessed_new_sites",
                "blessed": blessed}
    widened = sorted(set(new.get("exclusions", []))
                     - set(old.get("exclusions", [])))
    if widened:
        return {"verdict": "regression", "reason": "exclusion_widening",
                "widened_exclusions": widened}
    if float(new["recorded_at"]) < float(old["recorded_at"]):
        return {"verdict": "regression", "reason": "recorded_at_backwards"}
    return {"verdict": "pass",
            "removed_sites": sorted(set(old["sites"]) - set(new["sites"]))}
