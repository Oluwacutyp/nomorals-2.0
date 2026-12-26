"""Percent-format contract ratchet (Workshop 82, pure slice).

Statically judges provable ``template % args`` sites whose template is a
str/bytes literal (or folded literal concatenation, or an unrebound
module-level literal constant): invalid conversion characters, dangling
``%``, unclosed mapping keys, positional argument-count mismatches
(including ``*`` width/precision consumption), mapping conversions
without a mapping or with missing literal keys, and conversion/type
mismatches against literal arguments.  These all raise at runtime, yet
style conversion (ruff UP031) does not judge the template/argument
contract, and logging-args / format-spec organs judge other surfaces.

Pure stdlib over a path -> text mapping, parse only, never executes the
scanned source and never formats with the scanned template.  A site is
only claimed when the template and the argument *shape* are provable;
dynamic shapes are counted ``dynamic_skipped``, never guessed safe, and
an all-dynamic scan is ``unknown``, never clean.  Numeric modulo is not
a site: the left operand must be a provable str/bytes template.
"""
from __future__ import annotations

import ast
import hashlib

__all__ = ["scan_sources", "check_ratchet", "KINDS"]

KINDS = ("invalid_conversion", "argument_count_mismatch",
         "mapping_key_missing", "mapping_required",
         "conversion_type_mismatch")

_STR_CONVERSIONS = set("diouxXeEfFgGcrsa")
_BYTES_CONVERSIONS = set("diouxXeEfFgGcrsab")
_FLAGS = set("#0- +")
_LENGTH = set("hlL")


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    return "tests" in parts or parts[-1].startswith("test_")


def _literal_template(node, constants):
    """Provable str/bytes template text, or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _literal_template(node.left, constants)
        right = _literal_template(node.right, constants)
        if left is not None and right is not None and type(left) is type(right):
            return left + right
        return None
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    return None


def _module_constants(tree):
    """Module-level Name = literal template, never stored anywhere else."""
    stores = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            stores[node.id] = stores.get(node.id, 0) + 1
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                name = (alias.asname or alias.name).split(".")[0]
                stores[name] = stores.get(name, 0) + 1
    constants = {}
    for node in tree.body:
        target = value = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        if isinstance(target, ast.Name) and stores.get(target.id) == 1:
            template = _literal_template(value, {})
            if template is not None:
                constants[target.id] = template
    return constants


def _parse_template(template):
    """(conversions, invalid_detail).

    Each conversion: dict(key=None|str|bytes, stars=int, char=str).
    Bare ``%%`` consumes nothing and is not a conversion; a ``%``
    conversion carrying a key/flags/width/precision is invalid, as are
    dangling ``%`` and unclosed mapping keys.
    """
    is_bytes = isinstance(template, bytes)
    text = template.decode("latin-1") if is_bytes else template
    valid = _BYTES_CONVERSIONS if is_bytes else _STR_CONVERSIONS
    conversions = []
    i, n = 0, len(text)
    while i < n:
        if text[i] != "%":
            i += 1
            continue
        start = i
        i += 1
        if i >= n:
            return conversions, "dangling_percent"
        if text[i] == "%":
            i += 1
            continue
        key = None
        if text[i] == "(":
            close = text.find(")", i + 1)
            if close == -1:
                return conversions, "unclosed_mapping_key"
            raw_key = text[i + 1:close]
            key = raw_key.encode("latin-1") if is_bytes else raw_key
            i = close + 1
        while i < n and text[i] in _FLAGS:
            i += 1
        stars = 0
        if i < n and text[i] == "*":
            stars += 1
            i += 1
        else:
            while i < n and text[i].isdigit():
                i += 1
        if i < n and text[i] == ".":
            i += 1
            if i < n and text[i] == "*":
                stars += 1
                i += 1
            else:
                while i < n and text[i].isdigit():
                    i += 1
        while i < n and text[i] in _LENGTH:
            i += 1
        if i >= n:
            return conversions, "dangling_percent"
        char = text[i]
        i += 1
        if char not in valid:
            return conversions, "conversion=" + char
        conversions.append({"key": key, "stars": stars, "char": char,
                            "pos": start})
    return conversions, None


def _literal_type(node):
    """(typename, value) for provable literal arguments, else (None, None)."""
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool):
            return "bool", value
        if isinstance(value, int):
            return "int", value
        if isinstance(value, float):
            return "float", value
        if isinstance(value, str):
            return "str", value
        if isinstance(value, bytes):
            return "bytes", value
        if value is None:
            return "NoneType", value
        return None, None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        typename, value = _literal_type(node.operand)
        if typename in ("int", "float"):
            return typename, -value if isinstance(node.op, ast.USub) else value
        return None, None
    if isinstance(node, ast.List):
        return "list", None
    if isinstance(node, ast.Set):
        return "set", None
    if isinstance(node, ast.Dict):
        return "dict", None
    if isinstance(node, ast.Tuple):
        return "tuple", None
    return None, None


def _type_mismatch(char, typename, value, is_bytes):
    """True only when a literal argument provably cannot convert."""
    if typename is None:
        return False
    if char in "diu":
        return typename not in ("int", "bool", "float")
    if char in "oxX":
        return typename not in ("int", "bool")
    if char in "eEfFgG":
        return typename not in ("int", "bool", "float")
    if char == "c":
        if typename in ("int", "bool"):
            return not (0 <= int(value) <= 0x10FFFF)
        if is_bytes:
            return not (typename == "bytes" and len(value) == 1)
        return not (typename == "str" and len(value) == 1)
    if char == "b":
        return typename != "bytes"
    if char == "s" and is_bytes:
        return typename != "bytes"
    return False  # s/r/a on str templates accept anything


def _rhs_shape(node):
    """Provable argument shape.

    ("tuple", [element nodes]) / ("dict", {key: value node}) /
    ("single", node) / ("dynamic", reason) / ("unknown", reason).
    """
    if isinstance(node, ast.Tuple):
        if any(isinstance(elt, ast.Starred) for elt in node.elts):
            return "unknown", "starred_tuple"
        return "tuple", list(node.elts)
    if isinstance(node, ast.Dict):
        mapping = {}
        for key_node, value_node in zip(node.keys, node.values):
            if key_node is None:
                return "unknown", "dict_unpack"
            if not isinstance(key_node, ast.Constant) or \
                    not isinstance(key_node.value, (str, bytes)):
                return "unknown", "non_literal_key"
            mapping[key_node.value] = value_node
        return "dict", mapping
    typename, _ = _literal_type(node)
    if typename is not None:
        return "single", node
    return "dynamic", "dynamic_rhs"


def _judge(template, rhs):
    """(kind, detail) finding, ("safe", None), ("dynamic", reason),
    or ("unknown", reason)."""
    is_bytes = isinstance(template, bytes)
    conversions, invalid = _parse_template(template)
    if invalid is not None:
        return "invalid_conversion", invalid
    shape, payload = _rhs_shape(rhs)
    if shape == "unknown":
        return "unknown", payload
    mapping = [c for c in conversions if c["key"] is not None]
    positional = [c for c in conversions if c["key"] is None]
    star_need = sum(c["stars"] for c in conversions)

    if mapping:
        if shape == "dynamic":
            return "dynamic", payload
        if shape != "dict":
            return "mapping_required", "shape=" + shape
        missing = [c for c in mapping if c["key"] not in payload]
        if missing:
            return "mapping_key_missing", "missing_keys=%d" % len(
                {c["key"] for c in missing})
        # A dict RHS is itself one positional argument, consumed only by
        # a leading positional conversion; stars and any further
        # positional conversion have nothing left to consume.
        extra_need = star_need + len(positional)
        leading = bool(conversions) and conversions[0]["key"] is None \
            and conversions[0]["stars"] == 0
        allowed = 1 if leading else 0
        if extra_need > allowed:
            return "argument_count_mismatch", \
                "needed=%d given=%d" % (extra_need, allowed)
        for conv in mapping:
            typename, value = _literal_type(payload[conv["key"]])
            if _type_mismatch(conv["char"], typename, value, is_bytes):
                return "conversion_type_mismatch", \
                    "conversion=%s arg=%s" % (conv["char"], typename)
        if leading:
            conv = conversions[0]
            if _type_mismatch(conv["char"], "dict", None, is_bytes):
                return "conversion_type_mismatch", \
                    "conversion=%s arg=dict" % conv["char"]
        return "safe", None

    need = star_need + len(positional)
    if shape == "dynamic":
        return "dynamic", payload
    if shape == "tuple":
        args = payload
        if len(args) != need:
            return "argument_count_mismatch", \
                "needed=%d given=%d" % (need, len(args))
    elif shape == "dict":
        if need == 0:
            return "safe", None
        if need > 1:
            return "argument_count_mismatch", "needed=%d given=1" % need
        args = [rhs]
    else:  # single
        if need == 0:
            # CPython quirk: a conversion-free template tolerates a
            # list/bytes (or dict, above) RHS but not a scalar/tuple.
            typename, _ = _literal_type(payload)
            if typename in ("list", "bytes"):
                return "safe", None
            return "argument_count_mismatch", "needed=0 given=1"
        if need != 1:
            return "argument_count_mismatch", "needed=%d given=1" % need
        args = [payload]
    index = 0
    for conv in positional:
        for _ in range(conv["stars"]):
            typename, _value = _literal_type(args[index])
            index += 1
            if typename is not None and typename not in ("int", "bool"):
                return "conversion_type_mismatch", \
                    "conversion=* arg=%s" % typename
        typename, value = _literal_type(args[index])
        index += 1
        if _type_mismatch(conv["char"], typename, value, is_bytes):
            return "conversion_type_mismatch", \
                "conversion=%s arg=%s" % (conv["char"], typename)
    return "safe", None


def _collect_sites(tree, constants):
    """(qualname, BinOp node, template) for provable-template % sites."""
    sites = []

    def visit(node, qual):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            qual = qual + "." + node.name if qual else node.name
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            template = _literal_template(node.left, constants)
            if template is not None:
                sites.append((qual or "<module>", node, template))
        for child in ast.iter_child_nodes(node):
            visit(child, qual)

    visit(tree, "")
    sites.sort(key=lambda s: (s[1].lineno, s[1].col_offset))
    return sites


def scan_sources(sources, *, exempt_tests=False, exclusions=()):
    if not isinstance(sources, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in sources.items()):
        return {"verdict": "bad_input", "detail": "sources must be path->text"}
    if not sources:
        return {"verdict": "no_sources", "findings": [], "unknown": [],
                "counts": {}, "denominator": 0}
    exclusions = tuple(exclusions or ())
    findings, unknown = [], []
    counts = {"sites": 0, "judged": 0, "safe": 0, "dynamic_skipped": 0,
              "test_exempt": 0, "excluded": 0}
    used_exclusions = set()

    for path in sorted(sources):
        if path in exclusions:
            counts["excluded"] += 1
            used_exclusions.add(path)
            continue
        if exempt_tests and _is_test_path(path):
            counts["test_exempt"] += 1
            continue
        try:
            tree = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            unknown.append({"path": path, "qualname": None,
                            "reason": "parse_error"})
            continue
        constants = _module_constants(tree)
        seen = {}
        for qual, node, template in _collect_sites(tree, constants):
            counts["sites"] += 1
            kind, detail = _judge(template, node.right)
            if kind == "dynamic":
                counts["dynamic_skipped"] += 1
                continue
            if kind == "unknown":
                unknown.append({"path": path, "qualname": qual,
                                "reason": detail})
                continue
            counts["judged"] += 1
            if kind == "safe":
                counts["safe"] += 1
                continue
            occurrence = seen.get((qual, kind), 0)
            seen[(qual, kind)] = occurrence + 1
            identity = hashlib.sha256(
                f"{path}|{qual}|{kind}|{occurrence}".encode()
            ).hexdigest()[:16]
            findings.append({"kind": kind, "path": path, "qualname": qual,
                             "detail": detail, "identity": identity,
                             "bytes_template": isinstance(template, bytes)})

    unused = [e for e in exclusions if e not in used_exclusions]
    if unknown:
        verdict = "unknown"
    elif findings:
        verdict = "findings"
    elif counts["sites"] == 0:
        verdict = "no_sites"
    elif counts["judged"] == 0:
        verdict = "unknown"  # all-dynamic: never clean
    else:
        verdict = "clean"
    return {"verdict": verdict, "findings": findings, "unknown": unknown,
            "counts": counts, "denominator": counts["judged"],
            "unused_exclusions": unused}


def check_ratchet(scan, baseline_identities):
    """Tighten-only: any identity outside the baseline is a regression,
    even when the total falls.  An unknown scan can never pass."""
    if not isinstance(scan, dict) or "findings" not in scan \
            or not isinstance(baseline_identities, (list, tuple, set, frozenset)):
        return {"verdict": "bad_input"}
    if scan.get("verdict") in ("unknown", "bad_input", "no_sources", "no_sites"):
        return {"verdict": "unknown", "detail": scan.get("verdict")}
    baseline = set(baseline_identities)
    current = {f["identity"] for f in scan["findings"]}
    new = sorted(current - baseline)
    if new:
        return {"verdict": "regression", "new_identities": new,
                "current": len(current), "baseline": len(baseline)}
    return {"verdict": "ok", "current": len(current),
            "baseline": len(baseline),
            "removed": len(baseline - current)}
