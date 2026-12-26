"""Duplicate-enum ratchet: enum members that silently vanish.

Pure stdlib over path->text, parse only. Nothing in the tree
names the ``Enum`` definitions whose members never exist as
the author wrote them:

- ``alias_member``  a later member whose provable value equals
  an earlier member's (``X = 1`` then ``Y = 1``, including
  ``1``/``True``/``1.0`` equality, tuple/list values, and
  ``auto()`` values that collide with an explicit value).
  ``Y`` is not a member; it is an alias of ``X``, iteration
  skips it, and ``Y.name`` says ``"X"``.
- ``unique_duplicate_value``  the same duplicate under
  ``@unique``: not an alias but a ``ValueError`` while the
  class body is being created, so the module does not import.
- ``duplicate_member_name``  a name bound twice in an enum
  body (member/member, member/method, method/member), or a
  repeated name/key in the functional API. The enum dict
  raises ``TypeError`` (class body) or silently keeps the
  last spelling (functional dict), so one definition is lost.
- ``reserved_member_name``  an assignment to a sunder name
  (``_y_ = 2``) or to ``mro``: ``ValueError`` at class
  creation.
- ``extending_enum_with_members``  subclassing a same-source
  enum that already has members and adding members of its
  own: ``TypeError: cannot extend`` at class creation.
- ``invalid_enum_call``  a functional-API call shape that can
  only raise ``TypeError``: no arguments, more than two
  positional arguments, or an unknown keyword.

Recognised shapes (the denominator, named as such): classes
with a base that provably resolves to ``enum``'s ``Enum`` /
``IntEnum`` / ``StrEnum`` / ``Flag`` / ``IntFlag`` /
``ReprEnum`` (import aliases and ``enum.X`` spellings
tracked), a same-source subclass of a recognised enum, or
``metaclass=EnumType``/``EnumMeta``; plus functional calls
of those canonical classes. An unimported bare ``Enum`` is
not a site -- nothing proves what it names. Member values
are proven, never guessed: literals (with string/bytes
concatenation folded), same-source module constants, and
``auto()`` simulated per base kind (int sequence, flag
powers of two, ``StrEnum`` lower-cased name). A class
carrying a dynamic member value is counted
``dynamic_skipped``, never guessed and never safe, unless a
provable finding already names it. Unknown counted, never
guessed: rebound ``enum``/imported names, an unrecognised
decorator on a class with a provable duplicate (alias or
``@unique`` error cannot be told apart), ``__new__`` or
``_generate_next_value_`` definitions that could transform
values, conditional/loop class bodies, dynamic ``_ignore_``,
splats in bases, and parse errors. Unknowns block a clean
verdict; no sites is ``no_sites``, never clean. Identity is
stable across line moves and carries member names only,
never raw values. Ratchet is tighten-only; a falling total
with a new site is a regression; an unknown scan cannot
pass.

Residuals named: deliberate aliases are still findings --
the ratchet baselines them by identity, it does not bless
them; a ``Flag`` composite value (``W = 3`` beside ``1`` and
``2``) is a real member and is not judged; cross-module
enum bases and values are not tracked, so a base imported
from another module is not a site and a value imported from
one is dynamic; ``_missing_`` hooks and descriptor-valued
assignments (``property`` and friends) are not members and
are not judged.
"""
from __future__ import annotations

import ast
import hashlib
import re

__all__ = ["scan", "ratchet", "KINDS"]

KINDS = (
    "alias_member",
    "unique_duplicate_value",
    "duplicate_member_name",
    "reserved_member_name",
    "extending_enum_with_members",
    "invalid_enum_call",
)

_ENUM_CLASSES = ("Enum", "IntEnum", "StrEnum", "Flag",
                 "IntFlag", "ReprEnum")
_FLAG_KINDS = ("Flag", "IntFlag")
_SUNDER = re.compile(r"^_(?![_])[^_]*[^_]_$")
_SPECIAL = ("_ignore_", "_order_")
_DESCRIPTOR_CALLS = ("classmethod", "staticmethod", "property",
                     "cached_property")
_FUNCTIONAL_KWARGS = ("names", "module", "qualname", "type",
                      "start")


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _is_test_path(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return "tests" in parts or name.startswith("test_") \
        or name.endswith("_test.py")


class _Scanner:
    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.findings = []
        self.counts = {"sites": 0, "safe": 0, "unknown": 0,
                       "dynamic_skipped": 0}
        self.seen = {}
        self.module_alias = set()      # local names for `enum`
        self.from_import = {}          # local -> canonical enum name
        self.shadowed = set()
        self.local_classes = {}        # name -> ClassDef (unique)
        self.class_dupes = set()
        self.module_consts = {}        # name -> literal value
        self._enum_cache = {}

    def run(self):
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            self.counts["unknown"] += 1
            return self
        self._collect(tree)
        self.module_alias -= self.shadowed
        for local in list(self.from_import):
            if local in self.shadowed:
                del self.from_import[local]
        self._walk(tree, "")
        return self

    # -- name collection -------------------------------------------
    def _collect(self, tree):
        bound = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "enum":
                        self.module_alias.add(alias.asname or "enum")
                        continue
                    bound[alias.asname or
                          alias.name.split(".")[0]] = node
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    local = alias.asname or alias.name
                    if node.module == "enum" and node.level == 0:
                        self.from_import[local] = alias.name
                        continue
                    bound[local] = node
            elif isinstance(node, (ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                bound[node.name] = node
                for arg in ast.walk(node.args):
                    if isinstance(arg, ast.arg):
                        bound[arg.arg] = node
            elif isinstance(node, ast.ClassDef):
                bound[node.name] = node
                if node.name in self.local_classes:
                    self.class_dupes.add(node.name)
                else:
                    self.local_classes[node.name] = node
            elif isinstance(node, ast.Name) and \
                    isinstance(node.ctx, ast.Store):
                bound[node.id] = node
            elif isinstance(node, ast.arg):
                bound[node.arg] = node
        # A name is shadowed when it is bound by anything other
        # than the enum import that introduced it. The import
        # itself is not in `bound`, so any later binding lands
        # here; a same-name def/class/assignment counts even if
        # it textually precedes the import (order is not proof).
        watched = set(self.module_alias) | set(self.from_import)
        self.shadowed = watched & set(bound)
        # Module-level literal constants, only when unrebound.
        stores = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and \
                    len(node.targets) == 1 and \
                    isinstance(node.targets[0], ast.Name):
                stores.setdefault(node.targets[0].id, []).append(node)
        for name, nodes in stores.items():
            if len(nodes) != 1 or name in self.shadowed:
                continue
            value = self._literal(nodes[0].value, consts=False)
            if value is not _DYNAMIC:
                self.module_consts[name] = value

    # -- literal values ---------------------------------------------
    def _literal(self, node, consts=True):
        if isinstance(node, ast.Constant):
            if isinstance(node.value,
                          (str, bytes, int, float, bool,
                           type(None))):
                return node.value
            return _DYNAMIC
        if isinstance(node, ast.UnaryOp) and \
                isinstance(node.op, (ast.USub, ast.UAdd)):
            inner = self._literal(node.operand, consts)
            if isinstance(inner, (int, float)) and \
                    not isinstance(inner, bool):
                return -inner if isinstance(node.op, ast.USub) \
                    else inner
            return _DYNAMIC
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            items = [self._literal(elt, consts)
                     for elt in node.elts]
            if any(item is _DYNAMIC for item in items):
                return _DYNAMIC
            if isinstance(node, ast.Tuple):
                return tuple(items)
            if isinstance(node, ast.List):
                return list(items)
            try:
                return frozenset(items)
            except TypeError:
                return _DYNAMIC
        if isinstance(node, ast.BinOp) and \
                isinstance(node.op, ast.Add):
            left = self._literal(node.left, consts)
            right = self._literal(node.right, consts)
            if isinstance(left, (str, bytes)) and \
                    type(left) is type(right):
                return left + right
            return _DYNAMIC
        if consts and isinstance(node, ast.Name) and \
                node.id in self.module_consts:
            return self.module_consts[node.id]
        return _DYNAMIC

    def _is_auto(self, node):
        if not isinstance(node, ast.Call) or node.args or \
                node.keywords:
            return False
        return self._canonical(node.func) == "auto"

    def _canonical(self, node):
        """Canonical enum-module name a node provably names."""
        if isinstance(node, ast.Name):
            return self.from_import.get(node.id)
        if isinstance(node, ast.Attribute) and \
                isinstance(node.value, ast.Name) and \
                node.value.id in self.module_alias:
            return node.attr
        return None

    # -- enum class recognition --------------------------------------
    def _class_kind(self, node, stack=()):
        """(canonical kind, parent node or None) or None.

        A same-source subclass inherits its parent's kind; the
        parent node is returned so extending a membered enum
        can be named. Cycles and duplicates are not proof.
        """
        if id(node) in self._enum_cache:
            return self._enum_cache[id(node)]
        result = None
        for base in node.bases:
            canonical = self._canonical(base)
            if canonical in _ENUM_CLASSES:
                result = (canonical, None)
                break
            if isinstance(base, ast.Name) and \
                    base.id in self.local_classes and \
                    base.id not in self.class_dupes and \
                    base.id not in stack:
                parent = self.local_classes[base.id]
                if parent is node:
                    continue
                inherited = self._class_kind(
                    parent, stack + (base.id,))
                if inherited is not None:
                    result = (inherited[0], parent)
                    break
        if result is None:
            for keyword in node.keywords:
                if keyword.arg == "metaclass" and \
                        self._canonical(keyword.value) in (
                            "EnumType", "EnumMeta"):
                    result = ("Enum", None)
        self._enum_cache[id(node)] = result
        return result

    def _member_assignments(self, node):
        """Top-level (name, value node) member candidates."""
        members = []
        for stmt in node.body:
            name = value = None
            if isinstance(stmt, ast.Assign) and \
                    len(stmt.targets) == 1 and \
                    isinstance(stmt.targets[0], ast.Name):
                name, value = stmt.targets[0].id, stmt.value
            elif isinstance(stmt, ast.AnnAssign) and \
                    isinstance(stmt.target, ast.Name) and \
                    stmt.value is not None:
                name, value = stmt.target.id, stmt.value
            if name is None or name.startswith("__"):
                continue
            if name in _SPECIAL:
                continue
            if isinstance(value, ast.Call) and \
                    isinstance(value.func, ast.Name) and \
                    value.func.id in _DESCRIPTOR_CALLS:
                continue
            members.append((name, value, stmt))
        return members

    # -- walking ------------------------------------------------------
    def _walk(self, node, qual):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                self._check_class(child, qual + child.name)
                self._walk(child, qual + child.name + ".")
            elif isinstance(child, (ast.FunctionDef,
                                    ast.AsyncFunctionDef)):
                self._walk(child, qual + child.name + ".")
            elif isinstance(child, ast.Call):
                self._check_call(child, qual)
                self._walk(child, qual)
            else:
                self._walk(child, qual)

    def _check_class(self, node, qual):
        recognised = self._class_kind(node)
        if recognised is None:
            # A base naming a shadowed enum import might be an
            # enum; that is unknown, not a site and not safe.
            for base in node.bases:
                if isinstance(base, ast.Name) and \
                        base.id in self.shadowed:
                    self.counts["unknown"] += 1
                    return
            return
        kind, parent = recognised
        self.counts["sites"] += 1
        found = False
        unknown = False
        dynamic = False

        if any(isinstance(base, ast.Starred)
               for base in node.bases):
            unknown = True
        for keyword in node.keywords:
            if keyword.arg not in (None, "metaclass"):
                unknown = True

        # Decorators: @unique changes duplicate semantics; any
        # other unrecognised decorator makes that call unknown.
        unique = False
        other_decorator = False
        for decorator in node.decorator_list:
            if self._canonical(decorator) == "unique":
                unique = True
            else:
                other_decorator = True

        # Body shape: conditional/loop bodies can define
        # members this scan cannot enumerate.
        bound_names = {}
        duplicates = []
        reserved = []
        ignore_names = set()
        transforms = False
        for stmt in node.body:
            if isinstance(stmt, (ast.If, ast.Try, ast.For,
                                 ast.While, ast.With)):
                unknown = True
                continue
            name = None
            if isinstance(stmt, ast.Assign) and \
                    len(stmt.targets) == 1 and \
                    isinstance(stmt.targets[0], ast.Name):
                name = stmt.targets[0].id
                if name == "_ignore_":
                    literal = self._literal(stmt.value)
                    if isinstance(literal, str):
                        ignore_names = set(literal.split())
                    elif isinstance(literal, (list, tuple)) and \
                            all(isinstance(x, str)
                                for x in literal):
                        ignore_names = set(literal)
                    else:
                        unknown = True
                elif name == "_order_":
                    unknown = True
                elif _SUNDER.match(name) or name == "mro":
                    reserved.append(name)
            elif isinstance(stmt, ast.AnnAssign) and \
                    isinstance(stmt.target, ast.Name) and \
                    stmt.value is not None:
                # Annotation-only names bind nothing in the
                # enum dict; ``X: int`` then ``X = 1`` is legal.
                name = stmt.target.id
                if _SUNDER.match(name) or name == "mro":
                    reserved.append(name)
            elif isinstance(stmt, (ast.Assign, ast.AugAssign)):
                # Tuple/multiple/augmented targets can define
                # members this scan cannot enumerate.
                unknown = True
            elif isinstance(stmt, (ast.FunctionDef,
                                   ast.AsyncFunctionDef,
                                   ast.ClassDef)):
                name = stmt.name
                if name in ("__new__",
                            "_generate_next_value_"):
                    transforms = True
            if name is not None:
                if name in bound_names and \
                        name not in duplicates:
                    duplicates.append(name)
                bound_names[name] = stmt
        if duplicates:
            self._add("duplicate_member_name", qual, node,
                      "name bound twice: " +
                      ",".join(sorted(duplicates)))
            found = True
        if reserved:
            self._add("reserved_member_name", qual, node,
                      "reserved name: " +
                      ",".join(sorted(set(reserved))))
            found = True

        members = [(name, value, stmt) for name, value, stmt
                   in self._member_assignments(node)
                   if name not in ignore_names
                   and not _SUNDER.match(name) and name != "mro"]

        if parent is not None and members and \
                self._member_assignments(parent):
            self._add("extending_enum_with_members", qual, node,
                      f"extends membered enum {parent.name}")
            found = True

        # Resolve values, simulating auto() per base kind.
        resolved = []      # (name, value)
        seen_values = []   # (value, first name)
        aliases = []
        for name, value_node, stmt in members:
            if self._is_auto(value_node):
                if transforms:
                    dynamic = True
                    continue
                value = self._auto_value(kind, name, resolved)
                if value is _DYNAMIC:
                    dynamic = True
                    continue
            else:
                value = self._literal(value_node)
                if value is _DYNAMIC:
                    dynamic = True
                    continue
            resolved.append((name, value))
            for earlier_value, earlier_name in seen_values:
                if earlier_name == name:
                    continue
                try:
                    equal = bool(earlier_value == value)
                except Exception:
                    equal = False
                if equal:
                    aliases.append(f"{name}->{earlier_name}")
                    break
            else:
                seen_values.append((value, name))
        if aliases:
            if transforms or other_decorator:
                # __new__ could transform the value, or an
                # unrecognised decorator could be @unique:
                # alias versus error cannot be told apart.
                unknown = True
            elif unique:
                self._add("unique_duplicate_value", qual, node,
                          "duplicate value: " +
                          ",".join(sorted(aliases)))
                found = True
            else:
                self._add("alias_member", qual, node,
                          "alias: " + ",".join(sorted(aliases)))
                found = True
        if found:
            if unknown:
                self.counts["unknown"] += 1
            return
        if unknown:
            self.counts["unknown"] += 1
        elif dynamic:
            self.counts["dynamic_skipped"] += 1
        else:
            self.counts["safe"] += 1

    def _auto_value(self, kind, name, resolved):
        if kind == "StrEnum":
            return name.lower()
        ints = [value for _, value in resolved
                if isinstance(value, int)
                and not isinstance(value, bool)]
        if kind in _FLAG_KINDS:
            highest = max(ints) if ints else 0
            if highest < 0:
                return _DYNAMIC
            return 1 << highest.bit_length() if highest else 1
        return (max(ints) if ints else 0) + 1

    def _check_call(self, node, qual):
        canonical = self._canonical(node.func)
        if canonical not in _ENUM_CLASSES:
            return
        self.counts["sites"] += 1
        bad_shape = len(node.args) > 2 or not node.args or \
            any(keyword.arg not in _FUNCTIONAL_KWARGS
                for keyword in node.keywords)
        if bad_shape:
            self._add("invalid_enum_call", qual, node,
                      f"{canonical} functional call shape")
            return
        names_node = node.args[1] if len(node.args) == 2 else None
        for keyword in node.keywords:
            if keyword.arg == "names":
                names_node = keyword.value
        if names_node is None:
            self.counts["dynamic_skipped"] += 1
            return
        pairs = self._functional_pairs(names_node)
        if pairs is None:
            self.counts["dynamic_skipped"] += 1
            return
        found = False
        seen_names = []
        duplicate_names = []
        seen_values = []
        aliases = []
        for name, value in pairs:
            if name in seen_names and \
                    name not in duplicate_names:
                duplicate_names.append(name)
            seen_names.append(name)
            if value is _DYNAMIC:
                continue
            for earlier_value, earlier_name in seen_values:
                if earlier_name != name and \
                        bool(earlier_value == value):
                    aliases.append(f"{name}->{earlier_name}")
                    break
            else:
                seen_values.append((value, name))
        if duplicate_names:
            self._add("duplicate_member_name", qual, node,
                      "name bound twice: " +
                      ",".join(sorted(duplicate_names)))
            found = True
        if aliases:
            self._add("alias_member", qual, node,
                      "alias: " + ",".join(sorted(aliases)))
            found = True
        if not found:
            if any(value is _DYNAMIC for _, value in pairs):
                self.counts["dynamic_skipped"] += 1
            else:
                self.counts["safe"] += 1

    def _functional_pairs(self, node):
        """[(name, value-or-dynamic)] or None when unprovable."""
        literal = self._literal(node)
        if isinstance(literal, str):
            return [(name, index + 1) for index, name
                    in enumerate(literal.replace(",", " ").split())]
        if isinstance(node, ast.Dict):
            pairs = []
            for key, value_node in zip(node.keys, node.values):
                if key is None:
                    return None
                key_value = self._literal(key)
                if not isinstance(key_value, str):
                    return None
                pairs.append((key_value,
                              self._literal(value_node)))
            return pairs
        if isinstance(node, (ast.List, ast.Tuple)):
            pairs = []
            for index, elt in enumerate(node.elts):
                name_value = self._literal(elt)
                if isinstance(name_value, str):
                    pairs.append((name_value, index + 1))
                    continue
                if isinstance(elt, (ast.Tuple, ast.List)) and \
                        len(elt.elts) == 2:
                    name_value = self._literal(elt.elts[0])
                    if not isinstance(name_value, str):
                        return None
                    pairs.append(
                        (name_value,
                         self._literal(elt.elts[1])))
                    continue
                return None
            return pairs
        return None

    def _add(self, kind, qual, node, detail):
        base = f"{self.path}|{qual}|{kind}|{detail}"
        ordinal = self.seen.get(base, 0)
        self.seen[base] = ordinal + 1
        identity = _digest(base + f"|{ordinal}")
        self.findings.append({
            "identity": identity, "kind": kind, "path": self.path,
            "qualname": qual.rstrip(".") or "<module>",
            "line": node.lineno, "detail": detail})


class _Dynamic:
    pass


_DYNAMIC = _Dynamic()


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
