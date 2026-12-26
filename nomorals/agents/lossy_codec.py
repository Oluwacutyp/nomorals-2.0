"""Lossy-codec ratchet: silent data loss at encode/decode sites.

Pure stdlib over path->text, parse only. Nothing in the tree
names the codec calls that quietly throw data away instead of
raising:

- ``lossy_ignore``  ``errors="ignore"`` -- undecodable bytes /
  unencodable characters are dropped with no trace; the result
  looks like clean text and downstream cannot tell anything
  was lost.
- ``lossy_replace``  ``errors="replace"`` -- loss is substituted
  (U+FFFD / ``?``); visible, but the original bytes are gone
  and a later strict consumer cannot recover them.
- ``unknown_error_handler``  a literal handler name that is
  not a stdlib handler and is not registered in the same
  source (``errors="ignroe"``, ``errors="IGNORE"`` -- handler
  names are case-sensitive). It raises ``LookupError`` only
  when the first bad byte arrives, so it passes every clean
  test and breaks on the first dirty input. A non-string
  literal handler is the same latent shape.

Recognised call shapes (the denominator, named as such):
``.encode``/``.decode`` methods, ``open``/``io.open``/
``os.fdopen``/``codecs.open``, ``codecs.encode``/``decode``,
``Path.read_text``/``write_text`` spellings, ``str(bytes,
encoding, errors)`` / ``bytes(str, encoding, errors)``
constructors, and ``subprocess.run``/``Popen``/``check_output``
text decoding. Import aliases for ``io``/``os``/``codecs``/
``subprocess`` and ``from codecs import encode`` spellings are
tracked. A site is a recognised call that carries an errors
argument, keyword or positional; calls without one default to
``strict`` and are counted separately, never as sites.

Counted safe: ``strict`` (raises), ``surrogateescape``
(round-trips), ``backslashreplace`` / ``xmlcharrefreplace`` /
``namereplace`` (escape, information-preserving),
``surrogatepass``, a handler registered by a literal
``codecs.register_error`` in the same source, and a provably
lossless literal receiver (pure-ASCII literal under
ascii/utf-8, surrogate-free literal str under utf-8). Unknown
counted, never guessed: a dynamic errors value, a ``**kwargs``
splat that could carry ``errors``, a shadowed ``open``/``str``/
``bytes`` name, a dynamic ``register_error`` name that could
register the handler in question, and parse errors. Unknowns
block a clean verdict; no sites is ``no_sites``, never clean.
Identity is stable across line moves and carries no raw
receiver text. Ratchet is tighten-only; a falling total with a
new site is a regression; an unknown scan cannot pass.

Residuals named: deliberate ``replace`` at a display boundary
is still a finding -- the ratchet baselines it by identity,
it does not bless it; handlers registered in another module
are unknown here, not safe; ``errors=`` on unrecognised APIs
(pandas and friends) is out of scope, not counted either way.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "lossy_ignore",
    "lossy_replace",
    "unknown_error_handler",
)

_SAFE_HANDLERS = frozenset({
    "strict", "surrogateescape", "surrogatepass",
    "backslashreplace", "xmlcharrefreplace", "namereplace",
})
_LOSSY = {"ignore": "lossy_ignore", "replace": "lossy_replace"}

# Positional index of the errors argument per call shape.
_POSITIONAL = {
    "method": 1,          # x.encode(enc, errors)
    "open": 4,            # open(file, mode, buffering, enc, errors)
    "codecs_open": 3,     # codecs.open(file, mode, enc, errors)
    "codecs_codec": 2,    # codecs.encode(obj, enc, errors)
    "read_text": 1,       # p.read_text(enc, errors)
    "write_text": 2,      # p.write_text(data, enc, errors)
    "constructor": 2,     # str(b, enc, errors) / bytes(s, enc, errors)
    "subprocess": None,   # keyword only
}
# Positional index of the encoding argument, for lossless proof.
_ENCODING_INDEX = {
    "method": 0, "open": 3, "codecs_open": 2, "codecs_codec": 1,
    "read_text": 0, "write_text": 1, "constructor": 1,
    "subprocess": None,
}


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "default_strict": 0}
        self.seen = {}
        self.module_alias = {}    # local name -> io/os/codecs/subprocess
        self.func_alias = {}      # local name -> (module, attr)
        self.shadowed = set()     # open/str/bytes rebound locally
        self.registered = set()   # literal register_error names
        self.dynamic_register = False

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
                    root = alias.name.split(".")[0]
                    if root in ("io", "os", "codecs", "subprocess"):
                        self.module_alias[alias.asname or root] = root
            elif isinstance(node, ast.ImportFrom):
                if node.module in ("io", "os", "codecs",
                                   "subprocess"):
                    for alias in node.names:
                        self.func_alias[alias.asname or alias.name] \
                            = (node.module, alias.name)
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                if node.name in ("open", "str", "bytes"):
                    self.shadowed.add(node.name)
            elif isinstance(node, ast.Name) \
                    and isinstance(node.ctx, ast.Store) \
                    and node.id in ("open", "str", "bytes"):
                self.shadowed.add(node.id)
            elif isinstance(node, ast.Call):
                shape = self._shape(node, collect=True)
                if shape == "register_error":
                    if node.args and isinstance(
                            node.args[0], ast.Constant) and \
                            isinstance(node.args[0].value, str):
                        self.registered.add(node.args[0].value)
                    else:
                        self.dynamic_register = True

    def _shape(self, node, collect=False):
        """Recognised call shape name, or None."""
        func = node.func
        if isinstance(func, ast.Attribute):
            attr = func.attr
            dotted = _dotted(func)
            if dotted:
                root, _, rest = dotted.partition(".")
                module = self.module_alias.get(root)
                if module == "codecs" and rest in (
                        "encode", "decode"):
                    return "codecs_codec"
                if module == "codecs" and rest == "open":
                    return "codecs_open"
                if module == "codecs" and rest == "register_error":
                    return "register_error"
                if module in ("io", "os") and rest in (
                        "open", "fdopen"):
                    return "open"
                if module == "subprocess" and rest in (
                        "run", "Popen", "check_output",
                        "check_call", "call"):
                    return "subprocess"
            if attr in ("encode", "decode"):
                return "method"
            if attr == "read_text":
                return "read_text"
            if attr == "write_text":
                return "write_text"
            return None
        if isinstance(func, ast.Name):
            name = func.id
            if name in self.func_alias:
                module, attr = self.func_alias[name]
                if module == "codecs" and attr in (
                        "encode", "decode"):
                    return "codecs_codec"
                if module == "codecs" and attr == "open":
                    return "codecs_open"
                if module == "codecs" and attr == "register_error":
                    return "register_error"
                if module in ("io", "os") and attr in (
                        "open", "fdopen"):
                    return "open"
                if module == "subprocess" and attr in (
                        "run", "Popen", "check_output",
                        "check_call", "call"):
                    return "subprocess"
                return None
            if name == "open":
                return "open"
            if name in ("str", "bytes"):
                # Only the codec constructor spelling is a site:
                # str(b, enc, errors) / bytes(s, enc, errors), or
                # an errors keyword. Plain str(x) is not a site.
                if len(node.args) >= 2 or any(
                        kw.arg == "errors" for kw in node.keywords):
                    return "constructor"
            return None
        return None

    def _walk(self, node, qual):
        for child in ast.iter_child_nodes(node):
            child_qual = qual
            if isinstance(child, (ast.FunctionDef,
                                  ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                child_qual = qual + child.name + "."
            if isinstance(child, ast.Call):
                self._check(child, qual)
            self._walk(child, child_qual)

    def _errors_arg(self, node, shape):
        """(node_or_None, splat_present) for the errors argument."""
        splat = any(kw.arg is None for kw in node.keywords)
        for kw in node.keywords:
            if kw.arg == "errors":
                return kw.value, splat
        index = _POSITIONAL[shape]
        if index is not None and len(node.args) > index:
            return node.args[index], splat
        return None, splat

    def _encoding_literal(self, node, shape):
        for kw in node.keywords:
            if kw.arg == "encoding" and isinstance(
                    kw.value, ast.Constant) and isinstance(
                    kw.value.value, str):
                return kw.value.value.lower().replace("_", "-")
        index = _ENCODING_INDEX[shape]
        if index is not None and len(node.args) > index:
            arg = node.args[index]
            if isinstance(arg, ast.Constant) and isinstance(
                    arg.value, str):
                return arg.value.lower().replace("_", "-")
        return None

    def _provably_lossless(self, node, shape):
        """Literal receiver that cannot hit a codec error."""
        if shape != "method":
            return False
        receiver = node.func.value
        if not isinstance(receiver, ast.Constant):
            return False
        encoding = self._encoding_literal(node, shape)
        if encoding not in ("ascii", "us-ascii", "utf-8", "utf8"):
            return False
        value = receiver.value
        if node.func.attr == "encode" and isinstance(value, str):
            if encoding in ("ascii", "us-ascii"):
                return all(ord(ch) < 128 for ch in value)
            return not any(0xD800 <= ord(ch) <= 0xDFFF
                           for ch in value)
        if node.func.attr == "decode" and isinstance(
                value, (bytes, bytearray)):
            return all(byte < 128 for byte in value)
        return False

    def _check(self, node, qual):
        shape = self._shape(node)
        if shape is None or shape == "register_error":
            return
        errors, splat = self._errors_arg(node, shape)
        if errors is None:
            if splat:
                self.counts["sites"] += 1
                self.counts["unknown"] += 1
            else:
                self.counts["default_strict"] += 1
            return
        self.counts["sites"] += 1
        func = node.func
        if isinstance(func, ast.Name) and func.id in self.shadowed:
            self.counts["unknown"] += 1
            return
        if not isinstance(errors, ast.Constant):
            self.counts["unknown"] += 1
            return
        handler = errors.value
        if not isinstance(handler, str):
            self._add("unknown_error_handler", qual, node, shape,
                      f"{shape} errors={handler!r} is not a "
                      "handler name")
            return
        if handler in _LOSSY:
            if self._provably_lossless(node, shape):
                self.counts["safe"] += 1
                return
            self._add(_LOSSY[handler], qual, node, shape,
                      f"{shape} errors={handler!r}")
            return
        if handler in _SAFE_HANDLERS or handler in self.registered:
            self.counts["safe"] += 1
            return
        if self.dynamic_register:
            self.counts["unknown"] += 1
            return
        self._add("unknown_error_handler", qual, node, shape,
                  f"{shape} errors={handler!r} is not a known "
                  "handler")

    def _add(self, kind, qual, node, shape, detail):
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
              "default_strict": 0, "exempt_tests": 0,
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
