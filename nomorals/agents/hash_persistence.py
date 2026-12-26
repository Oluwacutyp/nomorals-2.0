"""Hash-persistence ratchet: unstable identity must be named.

Pure stdlib over path->text mappings. The house already hashes
durably where it matters -- ``storage/hashchain.py`` and
``core/idempotency_keys.py`` use ``hashlib.sha256`` -- and the
insecure-randomness / secret-comparison organs cover neighbouring
identity shapes. But nothing finds the builtin ``hash()`` (or
``id()``) used where its value must survive the process:
``hash()`` of str/bytes is salted per process (PYTHONHASHSEED), so
a fingerprint, cache key, shard bucket, or stored id computed with
it changes on every restart and silently misses everything written
before; ``id()`` is a memory address, different in every process
and reused after garbage collection. Both read like ordinary
plumbing at the call site.

Only resolved builtin calls are judged, and only in a named
durable context: a persistent/security/partitioning assignment
target, attribute, dict key, or keyword; a return from an
identity-named function; an argument to a persist-shaped call; or
a modulo bucket. In-memory uses (dict/set keys, ``__hash__``
bodies, neutral locals) are classified and counted in the
denominator, never flagged. A literal int argument hashes
stably and is counted safe. Shadowed ``hash``/``id`` names and
unknown receivers (``obj.hash()``) are counted, never guessed.
``hashlib``/``zlib.crc32`` style stable digests are counted as
the safe alternative when seen.
"""
from __future__ import annotations

import ast
import re
from datetime import date, datetime, timezone

_TEST_RE = re.compile(r"(^|/)(tests?|conftest\.py)(/|$)|(^|/)test_[^/]*\.py$|"
                      r"_test\.py$")

_SECURITY = ("token", "password", "passwd", "secret", "signature",
             "credential", "api_key", "apikey", "auth", "otp", "nonce",
             "session_key", "private_key")
_PERSISTENT = ("fingerprint", "digest", "checksum", "etag", "cache_key",
               "stable_id", "record_id", "entity_id", "object_id",
               "dedup", "idempotency", "content_hash", "stored",
               "persist", "key", "_id", "uid", "guid", "uuid")
_PARTITION = ("bucket", "shard", "partition", "slot", "worker_index",
              "node_index", "replica")
_PERSIST_CALLS = ("persist", "store", "save", "write", "dump", "insert",
                  "upsert", "setex", "execute", "put", "record")
_PATH_HINTS = ("storage", "persist", "cache", "database", "/db/", "queue",
               "journal", "ledger")
_STABLE_MODULES = {"hashlib", "zlib", "binascii"}
_STABLE_FUNCS = {"sha256", "sha1", "md5", "blake2b", "blake2s", "crc32",
                 "adler32", "shake_256", "sha512", "sha224", "sha384"}


def _bad(reason):
    return {"verdict": "bad_input", "reason": reason, "sites": [],
            "counts": {}, "unknowns": [],
            "denominator": {"sources_scanned": 0},
            "exclusions": [], "exclusions_unused": []}


def _parse_today(today):
    if today is None:
        return date.today(), None
    if isinstance(today, datetime):
        return today.date(), None
    if isinstance(today, date):
        return today, None
    if isinstance(today, str):
        try:
            return date.fromisoformat(today.strip()), None
        except ValueError:
            pass
    return None, "today must be a date or YYYY-MM-DD string"


def _contains(name, words):
    low = name.lower()
    return any(w in low for w in words)


def _target_names(node):
    names = []
    if isinstance(node, ast.Name):
        names.append(node.id)
    elif isinstance(node, ast.Attribute):
        names.append(node.attr)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for elt in node.elts:
            names.extend(_target_names(elt))
    elif isinstance(node, ast.Subscript):
        if isinstance(node.slice, ast.Constant) and \
                isinstance(node.slice.value, str):
            names.append(node.slice.value)
        names.extend(_target_names(node.value))
    return names


class _Scanner:
    def __init__(self, path):
        self.path = path
        self.sites = []          # (qual, line, kind, detail)
        self.resolved = 0        # builtin hash/id calls judged
        self.in_memory = 0
        self.stable_literal = 0
        self.stable_digest = 0
        self.shadowed = 0
        self.unknown_receivers = 0
        self.builtins_modules = set()   # local names for builtins module
        self.builtin_funcs = {}         # local name -> hash/id

    # -- binding collection (scope-accurate enough for shadowing) --
    def _bound_names(self, stmts):
        bound = set()
        stack = list(stmts)
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                bound.add(node.name)
                continue
            if isinstance(node, ast.Lambda):
                continue
            if isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store):
                bound.add(node.id)
            if isinstance(node, ast.ExceptHandler) and node.name:
                bound.add(node.name)
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if alias.name != "*":
                        bound.add(alias.asname or
                                  alias.name.split(".")[0])
                continue
            stack.extend(ast.iter_child_nodes(node))
        return bound

    def _imports(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "builtins":
                        self.builtins_modules.add(alias.asname or "builtins")
            elif isinstance(node, ast.ImportFrom) and \
                    node.module == "builtins" and node.level == 0:
                for alias in node.names:
                    if alias.name in ("hash", "id"):
                        self.builtin_funcs[alias.asname or alias.name] = \
                            alias.name

    def walk(self, tree):
        self._imports(tree)
        module_bound = self._bound_names(tree.body)
        # imported builtin names are resolved, not shadowed
        module_bound -= set(self.builtin_funcs)
        module_bound -= self.builtins_modules
        self._walk(tree, "<module>", [module_bound], [])

    def _walk(self, node, qual, scopes, ancestors):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bound = self._bound_names(node.body)
            args = node.args
            for a in list(args.posonlyargs) + list(args.args) + \
                    list(args.kwonlyargs):
                bound.add(a.arg)
            if args.vararg:
                bound.add(args.vararg.arg)
            if args.kwarg:
                bound.add(args.kwarg.arg)
            bound -= set(self.builtin_funcs)
            new_qual = node.name if qual == "<module>" else \
                f"{qual}.{node.name}"
            for child in node.body:
                self._walk(child, new_qual, scopes + [bound],
                           ancestors + [node])
            return
        if isinstance(node, ast.ClassDef):
            bound = self._bound_names(node.body)
            new_qual = node.name if qual == "<module>" else \
                f"{qual}.{node.name}"
            for child in node.body:
                self._walk(child, new_qual, scopes + [bound],
                           ancestors + [node])
            return
        if isinstance(node, ast.Call):
            self._call(node, qual, scopes, ancestors)
        for child in ast.iter_child_nodes(node):
            self._walk(child, qual, scopes, ancestors + [node])

    def _is_shadowed(self, name, scopes):
        return any(name in s for s in scopes)

    def _call(self, node, qual, scopes, ancestors):
        func = node.func
        builtin = None
        if isinstance(func, ast.Name):
            if func.id in self.builtin_funcs and \
                    not self._is_shadowed(func.id, scopes):
                builtin = self.builtin_funcs[func.id]
            elif func.id in ("hash", "id"):
                if self._is_shadowed(func.id, scopes):
                    self.shadowed += 1
                    return
                builtin = func.id
        elif isinstance(func, ast.Attribute):
            recv = func.value
            if isinstance(recv, ast.Name) and \
                    recv.id in self.builtins_modules and \
                    func.attr in ("hash", "id") and \
                    not self._is_shadowed(recv.id, scopes):
                builtin = func.attr
            elif isinstance(recv, ast.Name) and \
                    recv.id in _STABLE_MODULES and \
                    func.attr in _STABLE_FUNCS:
                self.stable_digest += 1
                return
            elif func.attr in ("hash", "id"):
                self.unknown_receivers += 1
                return
        if builtin is None:
            return
        self.resolved += 1
        # literal int / tuple-of-ints hashes stably across processes
        if builtin == "hash" and node.args and self._stable_arg(node.args[0]):
            self.stable_literal += 1
            return
        if qual.rsplit(".", 1)[-1] == "__hash__":
            self.in_memory += 1
            return
        kind, detail = self._classify(builtin, qual, ancestors)
        if kind is None:
            self.in_memory += 1
            return
        self.sites.append((qual, node.lineno, kind, detail))

    def _stable_arg(self, node):
        if isinstance(node, ast.Constant) and \
                isinstance(node.value, int) and \
                not isinstance(node.value, bool):
            return True
        if isinstance(node, ast.Tuple):
            return all(self._stable_arg(e) for e in node.elts)
        if isinstance(node, ast.UnaryOp) and \
                isinstance(node.op, (ast.USub, ast.UAdd)):
            return self._stable_arg(node.operand)
        return False

    def _classify(self, builtin, qual, ancestors):
        """(kind, detail) for a durable context, else (None, '')."""
        names = []          # context names nearest-first
        modulo = False
        returned = False
        persist_call = None
        func_name = ""
        for anc in reversed(ancestors):
            if isinstance(anc, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = anc.targets if isinstance(anc, ast.Assign) \
                    else [anc.target]
                for t in targets:
                    names.extend(_target_names(t))
            elif isinstance(anc, ast.Dict):
                for k in anc.keys:
                    if isinstance(k, ast.Constant) and \
                            isinstance(k.value, str):
                        names.append(k.value)
            elif isinstance(anc, ast.keyword) and anc.arg:
                names.append(anc.arg)
            elif isinstance(anc, ast.BinOp) and \
                    isinstance(anc.op, ast.Mod):
                modulo = True
            elif isinstance(anc, ast.Return):
                returned = True
            elif isinstance(anc, ast.Call):
                f = anc.func
                cname = f.attr if isinstance(f, ast.Attribute) else \
                    f.id if isinstance(f, ast.Name) else ""
                if _contains(cname, _PERSIST_CALLS):
                    persist_call = cname
                names.append(cname)
            elif isinstance(anc, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_name = anc.name
                break
        joined = " ".join(names)
        prefix = "hash" if builtin == "hash" else "id"
        if _contains(joined, _SECURITY):
            return f"{prefix}_security_context", \
                f"{builtin}() in security-named context"
        if modulo and (_contains(joined, _PARTITION) or
                       _contains(joined, _PERSISTENT)):
            return f"{prefix}_partitioning", \
                f"{builtin}() % n chooses a durable bucket/shard"
        if _contains(joined, _PARTITION):
            return f"{prefix}_partitioning", \
                f"{builtin}() in partition-named context"
        if _contains(joined, _PERSISTENT):
            return f"{prefix}_persistent_identity", \
                f"{builtin}() in persistent-identity context"
        if persist_call:
            return f"{prefix}_persistent_identity", \
                f"{builtin}() passed to {persist_call}()"
        if returned and _contains(func_name, _PERSISTENT + _SECURITY):
            return f"{prefix}_returned_identity", \
                f"{builtin}() returned from identity-named function"
        if _contains(func_name, _PERSISTENT + _SECURITY):
            return f"{prefix}_persistent_identity", \
                f"{builtin}() inside identity-named function"
        if modulo and any(h in self.path.lower() for h in _PATH_HINTS):
            return f"{prefix}_partitioning", \
                f"{builtin}() % n in a durable-path module"
        return None, ""


def scan_hash_persistence(sources, *, exclusions=(), include_tests=False):
    """Scan {path: text} for unstable hash()/id() in durable contexts.

    Verdicts: unstable_identity_found / clean / no_hash_sites /
    unknown / no_sources / bad_input. Empty, all-excluded, or a
    parse failure is never clean.
    """
    if not isinstance(sources, dict):
        return _bad("sources must be a dict of path->text")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "unknowns": [],
                "denominator": {"sources_scanned": 0, "sources_excluded": 0,
                                "test_files_exempt": 0, "hash_sites": 0,
                                "in_memory_sites": 0,
                                "stable_literal_sites": 0,
                                "stable_digest_sites": 0,
                                "unknown_receivers": 0,
                                "shadowed_sites": 0},
                "exclusions": list(exclusions or ()),
                "exclusions_unused": list(exclusions or ())}
    if not all(isinstance(k, str) and isinstance(v, str)
               for k, v in sources.items()):
        return _bad("sources keys and values must be strings")
    if exclusions is None or isinstance(exclusions, str) or \
            not all(isinstance(e, str) for e in exclusions):
        return _bad("exclusions must be an iterable of path strings")
    if not isinstance(include_tests, bool):
        return _bad("include_tests must be a bool")
    excl = tuple(exclusions)
    used_excl = set()
    sites, counts = [], {}
    scanned = excluded = test_exempt = 0
    resolved = in_memory = stable_lit = stable_dig = 0
    unknown_recv = shadowed = 0
    parse_failures = []
    seen = {}
    for path in sorted(sources):
        hit = next((e for e in excl
                    if path == e or path.startswith(e.rstrip("/") + "/")),
                   None)
        if hit is not None:
            used_excl.add(hit)
            excluded += 1
            continue
        if not include_tests and _TEST_RE.search(path):
            test_exempt += 1
            continue
        scanned += 1
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(sources[path])
        except SyntaxError:
            parse_failures.append(path)
            continue
        scanner = _Scanner(path)
        scanner.walk(tree)
        resolved += scanner.resolved
        in_memory += scanner.in_memory
        stable_lit += scanner.stable_literal
        stable_dig += scanner.stable_digest
        unknown_recv += scanner.unknown_receivers
        shadowed += scanner.shadowed
        for qual, line, kind, detail in scanner.sites:
            base_id = f"{path}:{qual}:{kind}"
            seen[base_id] = seen.get(base_id, 0) + 1
            sites.append({"id": f"{base_id}#{seen[base_id]}",
                          "path": path, "line": line, "kind": kind,
                          "qualname": qual, "detail": detail})
            counts[kind] = counts.get(kind, 0) + 1
    denominator = {"sources_scanned": scanned, "sources_excluded": excluded,
                   "test_files_exempt": test_exempt,
                   "hash_sites": resolved, "in_memory_sites": in_memory,
                   "stable_literal_sites": stable_lit,
                   "stable_digest_sites": stable_dig,
                   "unknown_receivers": unknown_recv,
                   "shadowed_sites": shadowed,
                   "parse_failures": parse_failures}
    if parse_failures or scanned == 0:
        verdict = "unknown"
    elif sites:
        verdict = "unstable_identity_found"
    elif resolved or stable_dig:
        verdict = "clean"
    else:
        verdict = "no_hash_sites"
    return {"verdict": verdict, "sites": sites, "counts": counts,
            "unknowns": [], "denominator": denominator,
            "exclusions": list(excl),
            "exclusions_unused": [e for e in excl if e not in used_excl]}


def make_baseline(scan, *, recorded_at=None, exclusions=None):
    if not isinstance(scan, dict) or "sites" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_hash_persistence result"}
    when = recorded_at or datetime.now(timezone.utc).isoformat()
    if exclusions is None:
        exclusions = scan.get("exclusions") or ()
    return {"sites": sorted(s["id"] for s in scan["sites"]),
            "exclusions": sorted(exclusions), "recorded_at": when}


def _baseline_ids(baseline):
    if not isinstance(baseline, dict) or \
            not isinstance(baseline.get("sites"), list) or \
            not all(isinstance(s, str) for s in baseline["sites"]):
        return None
    return set(baseline["sites"])


def check_ratchet(scan, baseline, *, now=None, max_age_days=90):
    """New unstable-identity site regresses even when total falls."""
    if not isinstance(scan, dict) or "sites" not in scan or \
            "verdict" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_hash_persistence result"}
    base_ids = _baseline_ids(baseline)
    if base_ids is None:
        return {"verdict": "bad_input",
                "reason": "baseline must carry a sites list of ids"}
    if scan["verdict"] in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown",
                "reason": f"scan verdict {scan['verdict']} cannot ratchet",
                "new_sites": [], "removed_sites": []}
    widened = sorted(set(scan.get("exclusions") or ()) -
                     set(baseline.get("exclusions") or ()))
    if widened:
        return {"verdict": "exclusion_widening",
                "widened_exclusions": widened,
                "new_sites": [], "removed_sites": []}
    now_d, err = _parse_today(now)
    if err:
        return {"verdict": "bad_input", "reason": err}
    recorded = baseline.get("recorded_at")
    stale = None
    if recorded:
        try:
            rec_d = datetime.fromisoformat(
                str(recorded).replace("Z", "+00:00")).date()
        except ValueError:
            return {"verdict": "bad_input",
                    "reason": "baseline recorded_at is not ISO-8601"}
        age = (now_d - rec_d).days
        if age < 0:
            stale = "future_baseline"
        elif age > max_age_days:
            stale = "stale_baseline"
    current = {s["id"] for s in scan["sites"]}
    new_sites = sorted(current - base_ids)
    removed = sorted(base_ids - current)
    if stale:
        verdict = stale
    elif new_sites:
        verdict = "regression"
    else:
        verdict = "ok"
    return {"verdict": verdict, "new_sites": new_sites,
            "removed_sites": removed,
            "total": len(current), "baseline_total": len(base_ids)}


def validate_baseline_transition(old, new):
    """Tighten-only: blessing new sites or widening exclusions refused."""
    old_ids, new_ids = _baseline_ids(old), _baseline_ids(new)
    if old_ids is None or new_ids is None:
        return {"verdict": "bad_input",
                "reason": "both baselines must carry sites lists"}
    blessed = sorted(new_ids - old_ids)
    old_excl = set(old.get("exclusions") or ())
    new_excl = set(new.get("exclusions") or ())
    widened = sorted(new_excl - old_excl)
    if blessed or widened:
        return {"verdict": "regression", "blessed_sites": blessed,
                "widened_exclusions": widened}
    return {"verdict": "ok", "removed_sites": sorted(old_ids - new_ids),
            "removed_exclusions": sorted(old_excl - new_excl)}
