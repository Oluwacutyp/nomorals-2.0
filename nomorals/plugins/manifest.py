"""Plugin manifests: name, version, entry points, permissions, and more.

A plugin is a directory containing a ``plugin.json`` manifest plus Python
modules. The manifest declares everything the loader needs::

    {
      "name": "my_plugin",
      "version": "1.0.0",
      "display_name": "My Plugin",
      "description": "Does useful things.",
      "author": "owner",
      "license": "MIT",
      "homepage": "https://example.com/my_plugin",
      "tags": ["tools", "web"],
      "requires_devon": ">=0.1.0",
      "dependencies": ["helper-lib>=1.2"],
      "requirements": ["requests>=2.0"],
      "entry_points": {"main": "my_plugin:run", "hooks": "my_plugin:hooks"},
      "lifecycle": {"on_install": "my_plugin:setup"},
      "hooks": {"on_message": {"entry": "my_plugin:on_msg", "priority": 10}},
      "contributes": {
        "commands": [{"name": "shout", "title": "Shout",
                      "description": "...", "entry": "my_plugin:shout_cmd",
                      "aliases": ["yell"], "usage": "/shout <text>",
                      "min_args": 1, "max_args": null, "public": true}],
        "tools": [{"name": "shout", "description": "...",
                   "schema": {"type": "object", "properties": {...}},
                   "entry": "my_plugin:shout_tool",
                   "capability": "net.out", "kind": "net",
                   "confirm": false}]
      },
      "config_schema": {"type": "object",
                        "properties": {"loud": {"type": "boolean"}},
                        "required": ["loud"]},
      "default_config": {"loud": true},
      "permissions": ["artifacts.write", "network.fetch", "notify.send"],
      "limits": {"entry_timeout_s": 30, "fetch_calls": 20, "chat_calls": 10},
      "purge_data_on_remove": false
    }

Permission names are dotted capability strings. The loader grants exactly
the permissions listed at install time; anything else the plugin tries
to use raises :exc:`PermissionDenied`. Known permissions:

* ``artifacts.read`` / ``artifacts.write`` — read/write Devon's artifacts
* ``network.fetch`` — outbound HTTP(S) fetches
* ``storage.kv`` — a private key-value table for the plugin
* ``llm.chat`` — call the model broker for chat completions
* ``notify.send`` — send a message back to the owner (via the host bus)

Unknown permission strings are rejected at install — fail fast, no
silent grants. Unknown *top-level* manifest keys are kept in
:attr:`PluginManifest.extra` (forward-compat; the future may define
them) rather than rejected.

Contributed commands/tools are parsed into :class:`ContributedCommand`
/ :class:`ContributedTool` dataclasses (``manifest.commands`` /
``manifest.tools``); the raw ``contributes`` dict is kept in sync for
back-compat. A command or tool without an ``entry`` is legacy-legal
but *uncallable*: it is named in ``manifest.warnings`` and surfaced
honestly in status/health instead of silently dropped. Names must
match ``[a-z][a-z0-9_-]{0,63}`` and be unique within their kind
(command aliases included); tool schemas are structurally validated
as JSON-schema objects.

Limits: ``0`` means *unlimited* everywhere (``entry_timeout_s``,
``fetch_bytes``, ``fetch_calls``, ``chat_calls``). Owner env overrides
win over manifest values at runtime (see :func:`effective_limits`):
``NM_PLUGIN_ENTRY_TIMEOUT_S``, ``NM_PLUGIN_FETCH_BYTES``,
``NM_PLUGIN_FETCH_CALLS``, ``NM_PLUGIN_CHAT_CALLS`` (``0`` = unlimited).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import ManifestError

__all__ = [
    "KNOWN_PERMISSIONS",
    "MANIFEST_FILENAME",
    "LIFECYCLE_HOOKS",
    "DEFAULT_LIMITS",
    "LIMIT_ENV_VARS",
    "PluginManifest",
    "PluginDependency",
    "PluginHook",
    "ContributedCommand",
    "ContributedTool",
    "effective_limits",
    "env_limit",
    "load_manifest",
    "load_manifest_file",
    "parse_version_spec",
    "satisfies_version",
    "validate_against_schema",
    "validate_tool_schema",
    "version_key",
]

MANIFEST_FILENAME = "plugin.json"

KNOWN_PERMISSIONS = frozenset({
    "artifacts.read",
    "artifacts.write",
    "network.fetch",
    "storage.kv",
    "llm.chat",
    "notify.send",
})

#: Lifecycle entry-point names. May appear under ``lifecycle`` or as
#: plain ``entry_points`` keys (the latter wins — explicit beats nested).
LIFECYCLE_HOOKS = (
    "on_install",
    "on_upgrade",
    "on_enable",
    "on_disable",
    "on_uninstall",
)

#: Defaults applied to a manifest's ``limits`` block. Budgets are per
#: capabilities instance (i.e. per run), not global. ``0`` = unlimited.
DEFAULT_LIMITS: dict[str, float] = {
    "entry_timeout_s": 60.0,
    "fetch_bytes": 10 * 1024 * 1024,
    "fetch_calls": 100,
    "chat_calls": 50,
}

#: Owner env override per limit key. Set (incl. ``0`` = unlimited) wins
#: over both the default and the manifest's declared value at runtime.
LIMIT_ENV_VARS: dict[str, str] = {
    "entry_timeout_s": "NM_PLUGIN_ENTRY_TIMEOUT_S",
    "fetch_bytes": "NM_PLUGIN_FETCH_BYTES",
    "fetch_calls": "NM_PLUGIN_FETCH_CALLS",
    "chat_calls": "NM_PLUGIN_CHAT_CALLS",
}


def env_limit(env_name: str, default: float) -> float:
    """Read a numeric env cap; ``0`` = unlimited, garbage/negative → default.

    Shared by every plugin cap (sizes, timeouts, budgets) so the
    ``0 = unlimited`` spelling is uniform. Never raises — a typo in
    ``.env`` must not sink boot or an install.
    """
    raw = os.environ.get(env_name)
    if raw is None or str(raw).strip() == "":
        return float(default)
    try:
        val = float(str(raw).strip())
    except (TypeError, ValueError):
        return float(default)
    return val if val >= 0 else float(default)


def effective_limits(manifest: "PluginManifest | None" = None,
                     declared: dict[str, float] | None = None
                     ) -> dict[str, float]:
    """Runtime limits: defaults ← manifest ← owner env (env wins).

    Installed manifests persist their merged limits, so without the env
    layer an owner could never raise/lower a cap after install. Env
    presence (even ``0``) therefore overrides; unset env leaves the
    manifest value standing.
    """
    out = dict(DEFAULT_LIMITS)
    src = declared
    if src is None and manifest is not None:
        src = manifest.limits
    if src:
        for key, val in src.items():
            if key in out:
                out[key] = float(val)
    for key, env_name in LIMIT_ENV_VARS.items():
        if os.environ.get(env_name) not in (None, ""):
            out[key] = env_limit(env_name, out[key])
    return out


_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
#: Contributed command/tool names (and command aliases).
_CONTRIB_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
#: Declared tool capability: dotted lowercase (``net.out``, ``plugin.x``).
_CAPABILITY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_KIND_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_VERSION_RE = re.compile(
    r"^\d+\.\d+\.\d+(([ab]\d+)|([-+][0-9A-Za-z.-]+))?$")
_SPEC_OP_RE = re.compile(r"^(>=|<=|==|~=|!=|>|<)\s*(.+)$")
# Spec versions may be partial ("1", "1.2") — unlike manifest versions,
# which must be full semver.
_SPEC_VERSION_RE = re.compile(
    r"^\d+(\.\d+){0,2}(([ab]\d+)|([-+][0-9A-Za-z.-]+))?$")
_HOOK_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


# ── version ordering + spec satisfaction ────────────────────────────

def version_key(version: str) -> tuple:
    """Semver ordering key: 1.10.0 > 1.9.0, 1.0.0 > 1.0.0-beta.2,
    beta.10 > beta.2 (numeric prerelease ids compare numerically),
    1.0 == 1.0.0 (core padded), and build metadata (+build) is
    ignored for precedence, per semver §10-11. The legacy compact
    prerelease spellings the version regex allows (``1.0.0a1`` /
    ``1.0.0b2``) parse as prereleases too.
    """
    text = str(version).strip()
    core_text, _, _build = text.partition("+")  # build: no precedence
    core_text, dash, pre_text = core_text.partition("-")
    compact = re.match(r"^(\d+(?:\.\d+){0,2})([ab])(\d+)$", core_text)
    if compact and not dash:
        core_text = compact.group(1)
        pre_text = f"{compact.group(2)}.{compact.group(3)}"
        dash = "-"
    nums = [int(p) for p in core_text.split(".") if p.isdigit()]
    while len(nums) < 3:
        nums.append(0)
    if not dash or not pre_text:
        return (tuple(nums), (1,))
    # Semver prerelease: numeric ids compare numerically and sort
    # below alphanumeric ids; a shorter list sorts below a longer
    # one when it is a prefix (tuple comparison gives that).
    pre = tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in pre_text.split(".") if part != "")
    return (tuple(nums), (0, pre))


def parse_version_spec(spec: str) -> list[tuple[str, str]]:
    """Parse ``">=1.2, <2.0"`` into ``[(">=", "1.2"), ("<", "2.0")]``.

    Raises :exc:`ManifestError` on anything unparsable. An empty spec
    means "any version" and parses to ``[]``.
    """
    spec = str(spec or "").strip()
    if not spec:
        return []
    clauses: list[tuple[str, str]] = []
    for raw in spec.split(","):
        raw = raw.strip()
        m = _SPEC_OP_RE.match(raw)
        if not m:
            raise ManifestError(
                f"bad version spec clause {raw!r} in {spec!r}: want "
                f"op+version, e.g. '>=1.2' (ops: >=, <=, ==, ~=, !=, >, <)")
        op, ver = m.group(1), m.group(2).strip()
        if not _SPEC_VERSION_RE.match(ver):
            raise ManifestError(
                f"bad version {ver!r} in spec {spec!r}: want like 1, 1.2, "
                f"or 1.2.3")
        clauses.append((op, ver))
    return clauses


def satisfies_version(version: str, spec: str) -> bool:
    """True when ``version`` satisfies every clause of ``spec``.

    A garbage version is refused, never silently padded to
    0.0.0 (``"false"``/``"garbage"`` used to satisfy an empty
    spec). Partial versions (``1``, ``1.2``) stay legal.
    """
    if not isinstance(version, str) or not _SPEC_VERSION_RE.match(
            version.strip()):
        raise ManifestError(
            "bad version: want semver like 1.2.0 "
            "(garbage is never padded to 0.0.0)")
    if not isinstance(spec, str):
        raise ManifestError("version spec must be a string")
    key = version_key(version)
    for op, ver in parse_version_spec(spec):
        other = version_key(ver)
        if op == "==":
            ok = key == other
        elif op == "!=":
            ok = key != other
        elif op == ">=":
            ok = key >= other
        elif op == "<=":
            ok = key <= other
        elif op == ">":
            ok = key > other
        elif op == "<":
            ok = key < other
        elif op == "~=":  # compatible release: >= ver, == ver.* (drop last)
            nums = other[0]
            prefix = nums[:-1] if len(nums) > 1 else nums
            ok = key >= other and key[0][:len(prefix)] == prefix
        else:  # pragma: no cover - parse_version_spec guards this
            raise ManifestError(f"unknown version op {op!r}")
        if not ok:
            return False
    return True


# ── small dependency-free JSON-schema subset validator ──────────────

_SCHEMA_TYPES = {
    "string": str, "integer": int, "number": (int, float),
    "boolean": bool, "array": list, "object": dict, "null": type(None),
}


def _schema_error(where: str, msg: str) -> ManifestError:
    return ManifestError(f"config schema error at {where}: {msg}")


def validate_against_schema(value: Any, schema: dict[str, Any],
                            where: str = "value") -> None:
    """Validate ``value`` against a small JSON-schema subset.

    Supports ``type``, ``enum``, ``required``, ``properties``,
    ``additionalProperties`` (bool), ``items``, ``minimum``/``maximum``
    (and exclusives), ``minLength``/``maxLength``, ``pattern``.
    Raises :exc:`ManifestError` describing the first problem found.
    Dependency-free on purpose — no ``jsonschema`` needed.
    """
    if not isinstance(schema, dict):
        raise _schema_error(where, "schema must be an object")
    want = schema.get("type")
    if want is not None:
        py = _SCHEMA_TYPES.get(want)
        if py is None:
            raise _schema_error(where, f"unknown type {want!r}")
        # bool is a subclass of int — "integer" must not accept True.
        if want == "integer" and isinstance(value, bool):
            raise _schema_error(where, "want integer, got boolean")
        if not isinstance(value, py) or (
                want == "number" and isinstance(value, bool)):
            raise _schema_error(
                where, f"want {want}, got {type(value).__name__}")
    if "enum" in schema:
        # bool/int are distinct JSON values: True must not match 1.
        if not any(value == option
                   and isinstance(value, bool) == isinstance(option, bool)
                   for option in schema["enum"]):
            raise _schema_error(
                where, f"{value!r} not in enum {schema['enum']!r}")
    if isinstance(value, str) and (want == "string" or want is None):
        if "minLength" in schema and len(value) < schema["minLength"]:
            raise _schema_error(where, "string too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise _schema_error(where, "string too long")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            raise _schema_error(
                where, f"does not match pattern {schema['pattern']!r}")
    if (want in ("integer", "number") or want is None) and \
            isinstance(value, (int, float)) \
            and not isinstance(value, bool):
        for bound, op in (("minimum", lambda v, b: v >= b),
                          ("maximum", lambda v, b: v <= b),
                          ("exclusiveMinimum", lambda v, b: v > b),
                          ("exclusiveMaximum", lambda v, b: v < b)):
            if bound in schema and not op(value, schema[bound]):
                raise _schema_error(
                    where, f"{value!r} violates {bound}={schema[bound]!r}")
    if (want == "array" or want is None) and isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise _schema_error(where, "array too short")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise _schema_error(where, "array too long")
        items = schema.get("items")
        if isinstance(items, dict):
            for i, item in enumerate(value):
                validate_against_schema(item, items, f"{where}[{i}]")
    if (want == "object" or want is None) and isinstance(value, dict):
        required = schema.get("required", [])
        for req in required:
            if req not in value:
                raise _schema_error(where, f"missing required key {req!r}")
        props = schema.get("properties", {})
        for key, sub in props.items():
            if key in value and isinstance(sub, dict):
                validate_against_schema(value[key], sub, f"{where}.{key}")
        additional = schema.get("additionalProperties")
        if additional is False:
            unknown = [k for k in value if k not in props]
            if unknown:
                raise _schema_error(
                    where, f"additional properties not allowed: {unknown}")
        elif isinstance(additional, dict):
            for key, item in value.items():
                if key not in props:
                    validate_against_schema(
                        item, additional, f"{where}.{key}")


def apply_schema_defaults(value: Any, schema: dict[str, Any]) -> Any:
    """Return ``value`` with schema ``default``\\ s filled in (recursive)."""
    if not isinstance(schema, dict):
        return value
    if schema.get("type") == "object" and isinstance(value, dict):
        out = dict(value)
        for key, sub in schema.get("properties", {}).items():
            if key in out:
                out[key] = apply_schema_defaults(out[key], sub)
            elif isinstance(sub, dict) and "default" in sub:
                out[key] = sub["default"]
        return out
    if schema.get("type") == "array" and isinstance(value, list) \
            and isinstance(schema.get("items"), dict):
        return [apply_schema_defaults(v, schema["items"]) for v in value]
    return value


def validate_tool_schema(schema: Any, where: str = "schema") -> None:
    """Structurally validate a contributed tool's JSON input schema.

    The schema itself must be a well-formed JSON-schema *object*
    (``type: object`` or typeless): known ``type`` values, ``properties``
    mapping names to sub-schemas, ``required`` a list of strings,
    ``items``/``additionalProperties`` sub-schemas, compilable
    ``pattern``, numeric bounds. Raises :exc:`ManifestError` naming the
    exact path — a malformed schema must fail at install, not when the
    model first calls the tool.
    """
    if not isinstance(schema, dict):
        raise ManifestError(f"{where} must be an object")
    top_type = schema.get("type")
    if top_type is not None and top_type != "object":
        raise ManifestError(
            f"{where}.type must be 'object' for a tool input schema, "
            f"got {top_type!r}")
    _validate_schema_node(schema, where)


def _validate_schema_node(node: Any, where: str) -> None:
    if not isinstance(node, dict):
        raise ManifestError(f"{where} must be a schema object")
    want = node.get("type")
    if want is not None and want not in _SCHEMA_TYPES:
        raise ManifestError(
            f"{where}.type {want!r} unknown; want one of "
            f"{sorted(_SCHEMA_TYPES)}")
    if "enum" in node and not isinstance(node["enum"], list):
        raise ManifestError(f"{where}.enum must be a list")
    if "pattern" in node:
        if not isinstance(node["pattern"], str):
            raise ManifestError(f"{where}.pattern must be a string")
        try:
            re.compile(node["pattern"])
        except re.error as exc:
            raise ManifestError(
                f"{where}.pattern does not compile: {exc}") from exc
    for bound in ("minimum", "maximum", "exclusiveMinimum",
                  "exclusiveMaximum"):
        if bound in node and (isinstance(node[bound], bool)
                              or not isinstance(node[bound], (int, float))):
            raise ManifestError(f"{where}.{bound} must be a number")
    for bound in ("minLength", "maxLength", "minItems", "maxItems"):
        if bound in node and (isinstance(node[bound], bool)
                              or not isinstance(node[bound], int)
                              or node[bound] < 0):
            raise ManifestError(
                f"{where}.{bound} must be a non-negative integer")
    required = node.get("required")
    if required is not None:
        if not isinstance(required, list) or not all(
                isinstance(r, str) for r in required):
            raise ManifestError(
                f"{where}.required must be a list of strings")
    props = node.get("properties")
    if props is not None:
        if not isinstance(props, dict):
            raise ManifestError(f"{where}.properties must be an object")
        for key, sub in props.items():
            if not isinstance(key, str) or not key:
                raise ManifestError(
                    f"{where}.properties keys must be non-empty strings")
            _validate_schema_node(sub, f"{where}.properties.{key}")
    items = node.get("items")
    if items is not None:
        _validate_schema_node(items, f"{where}.items")
    additional = node.get("additionalProperties")
    if additional is not None and not isinstance(additional, bool):
        _validate_schema_node(additional, f"{where}.additionalProperties")


# ── manifest dataclasses ────────────────────────────────────────────

@dataclass
class PluginDependency:
    """One ``dependencies`` entry: another plugin + version spec."""
    name: str
    spec: str = ""

    def satisfied_by(self, version: str) -> bool:
        return satisfies_version(version, self.spec)


@dataclass
class PluginHook:
    """One ``hooks`` entry: hook name → entry point + call priority."""
    name: str
    entry: str
    priority: int = 0


@dataclass
class ContributedCommand:
    """A chat command the plugin contributes.

    ``entry`` is ``"module:attr"``; the bridge calls it as
    ``fn(caps, arg, tail, message)`` (shorter signatures accepted).
    An empty ``entry`` is legacy-legal but *uncallable* — surfaced in
    ``manifest.warnings`` / status, never silently dropped.
    ``min_args``/``max_args`` count whitespace tokens in arg+tail
    (``max_args=None`` = unbounded); ``public`` marks commands safe
    for non-owner chat users (surfaces decide, the bridge reports).
    """
    name: str
    title: str = ""
    description: str = ""
    entry: str = ""
    aliases: list[str] = field(default_factory=list)
    usage: str = ""
    min_args: int = 0
    max_args: int | None = None
    public: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def callable(self) -> bool:  # noqa: A003 - domain term
        return bool(self.entry)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "entry": self.entry,
            "aliases": list(self.aliases),
            "usage": self.usage,
            "min_args": self.min_args,
            "max_args": self.max_args,
            "public": self.public,
        }
        out.update(self.extra)
        return out


@dataclass
class ContributedTool:
    """An agent tool the plugin contributes, with a JSON input schema.

    ``entry`` is ``"module:attr"``; the bridge registers a wrapper the
    tool registry calls as ``fn(**kwargs)``, forwarded to the entry as
    ``entry(caps, **kwargs)`` (``entry(caps)`` / ``entry(kwargs)`` /
    ``entry()`` signatures also accepted). ``capability`` is the
    policy capability the tool needs (dotted, e.g. ``net.out`` or a
    ``plugin.<name>`` extension); empty means the bridge derives one
    from the plugin's permissions. ``kind``/``confirm`` map straight
    onto the tool registry spec.
    """
    name: str
    description: str = ""
    schema: dict[str, Any] = field(default_factory=dict)
    entry: str = ""
    capability: str = ""
    kind: str = "io"
    confirm: bool | str = False
    title: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def callable(self) -> bool:  # noqa: A003 - domain term
        return bool(self.entry)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "schema": dict(self.schema),
            "entry": self.entry,
            "capability": self.capability,
            "kind": self.kind,
            "confirm": self.confirm,
            "title": self.title,
        }
        out.update(self.extra)
        return out


@dataclass
class PluginManifest:
    name: str
    version: str
    description: str = ""
    author: str = ""
    entry_points: dict[str, str] = field(default_factory=dict)
    permissions: list[str] = field(default_factory=list)
    # ── extended metadata ──
    display_name: str = ""
    license: str = ""
    homepage: str = ""
    icon: str = ""
    tags: list[str] = field(default_factory=list)
    requires_devon: str = ""
    dependencies: list[PluginDependency] = field(default_factory=list)
    #: Plugins this one cannot coexist with (name + optional spec):
    #: install/activation refuses when a conflicting plugin is
    #: installed at a matching version. Same spelling as dependencies.
    conflicts: list[PluginDependency] = field(default_factory=list)
    requirements: list[str] = field(default_factory=list)
    config_schema: dict[str, Any] = field(default_factory=dict)
    default_config: dict[str, Any] = field(default_factory=dict)
    contributes: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: Parsed contributions (source of truth; ``contributes`` dict is
    #: kept in sync from these for back-compat consumers).
    commands: list[ContributedCommand] = field(default_factory=list)
    tools: list[ContributedTool] = field(default_factory=list)
    #: Non-fatal manifest problems (e.g. uncallable contributions).
    warnings: list[str] = field(default_factory=list)
    hooks: list[PluginHook] = field(default_factory=list)
    lifecycle: dict[str, str] = field(default_factory=dict)
    limits: dict[str, float] = field(default_factory=dict)
    purge_data_on_remove: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.display_name:
            self.display_name = self.name
        merged = dict(DEFAULT_LIMITS)
        merged.update(self.limits)
        self.limits = merged
        # Contributions: dataclasses are the source of truth. Direct
        # construction with only the raw dict (legacy callers/tests)
        # parses it; construction with dataclasses rebuilds the dict.
        if not self.commands and not self.tools and self.contributes:
            parsed_cmds, parsed_tools = _parse_contributes(self.contributes)
            self.commands, self.tools = parsed_cmds, parsed_tools
        self.contributes = {}
        if self.commands:
            self.contributes["commands"] = [c.to_dict()
                                            for c in self.commands]
        if self.tools:
            self.contributes["tools"] = [t.to_dict() for t in self.tools]
        warnings = list(self.warnings)
        for cmd in self.commands:
            note = (f"command {cmd.name!r} has no entry — uncallable "
                    f"(declared only)")
            if not cmd.entry and note not in warnings:
                warnings.append(note)
        for tool in self.tools:
            note = (f"tool {tool.name!r} has no entry — uncallable "
                    f"(declared only)")
            if not tool.entry and note not in warnings:
                warnings.append(note)
        self.warnings = warnings

    def to_dict(self) -> dict[str, Any]:
        out = {
            "name": self.name,
            "version": self.version,
            "display_name": self.display_name,
            "description": self.description,
            "author": self.author,
            "license": self.license,
            "homepage": self.homepage,
            "icon": self.icon,
            "tags": list(self.tags),
            "requires_devon": self.requires_devon,
            "dependencies": [
                {"name": d.name, "spec": d.spec} for d in self.dependencies
            ],
            "conflicts": [
                {"name": d.name, "spec": d.spec} for d in self.conflicts
            ],
            "requirements": list(self.requirements),
            "entry_points": dict(self.entry_points),
            "lifecycle": dict(self.lifecycle),
            "hooks": [
                {"name": h.name, "entry": h.entry, "priority": h.priority}
                for h in self.hooks
            ],
            "contributes": {
                **({"commands": [c.to_dict() for c in self.commands]}
                   if self.commands else {}),
                **({"tools": [t.to_dict() for t in self.tools]}
                   if self.tools else {}),
            },
            "warnings": list(self.warnings),
            "config_schema": dict(self.config_schema),
            "default_config": dict(self.default_config),
            "permissions": list(self.permissions),
            "limits": dict(self.limits),
            "purge_data_on_remove": self.purge_data_on_remove,
        }
        # Unknown keys round-trip at top level (forward-compat), so a
        # manifest survives to_dict() → load_manifest() unchanged.
        out.update(self.extra)
        return out

    def contribution_summary(self) -> dict[str, list[str]]:
        """What this plugin adds, without loading any code."""
        return {
            "commands": [c.name for c in self.commands],
            "tools": [t.name for t in self.tools],
            "hooks": [h.name for h in self.hooks],
        }

    def contribution_detail(self) -> dict[str, Any]:
        """Full contribution records incl. callability (status/health)."""
        return {
            "commands": [{**c.to_dict(), "callable": c.callable}
                         for c in self.commands],
            "tools": [{**t.to_dict(), "callable": t.callable}
                      for t in self.tools],
            "hooks": [{"name": h.name, "entry": h.entry,
                       "priority": h.priority} for h in self.hooks],
            "warnings": list(self.warnings),
        }


# ── parsing helpers ─────────────────────────────────────────────────

def _req_str(data: dict[str, Any], key: str, default: str = "") -> str:
    val = data.get(key, default)
    if not isinstance(val, str):
        raise ManifestError(f"manifest field {key!r} must be a string")
    return val


def _opt_str_list(data: dict[str, Any], key: str) -> list[str]:
    val = data.get(key, [])
    if not isinstance(val, list) or not all(isinstance(v, str) for v in val):
        raise ManifestError(f"manifest field {key!r} must be a list of strings")
    return list(val)


def _entry_target(target: Any, where: str) -> str:
    if not isinstance(target, str) or ":" not in target:
        raise ManifestError(
            f"{where} must look like 'module:attr', got {target!r}")
    module, _, attr = target.partition(":")
    module, attr = module.strip(), attr.strip()
    if not module or not attr:
        raise ManifestError(f"{where} has an empty module or attr: {target!r}")
    if not all(part.isidentifier() for part in module.split(".")):
        raise ManifestError(
            f"{where} module {module!r} must be a dotted identifier path")
    if not all(part.isidentifier() for part in attr.split(".")):
        raise ManifestError(
            f"{where} attr {attr!r} must be a dotted identifier path")
    return f"{module}:{attr}"


def _parse_dependencies(raw: Any) -> list[PluginDependency]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ManifestError("dependencies must be a list")
    out: list[PluginDependency] = []
    for item in raw:
        if isinstance(item, str):
            m = re.match(r"^([a-z0-9][a-z0-9_-]{1,63})(.*)$", item.strip())
            if not m:
                raise ManifestError(
                    f"bad dependency {item!r}: want 'name' or "
                    f"'name>=1.2' (lowercase alnum/-/_ )")
            name, spec = m.group(1), m.group(2).strip()
            parse_version_spec(spec)  # fail fast on garbage specs
            out.append(PluginDependency(name=name, spec=spec))
        elif isinstance(item, dict):
            name = item.get("name", "")
            if not isinstance(name, str) or not _NAME_RE.match(name):
                raise ManifestError(
                    f"bad dependency name {name!r} in {item!r}")
            # "version" is the manifest spelling; "spec" is the to_dict()
            # round-trip spelling.
            spec = str(item.get("version", "") or item.get("spec", "") or "")
            parse_version_spec(spec)
            out.append(PluginDependency(name=name, spec=spec))
        else:
            raise ManifestError(
                f"bad dependency {item!r}: want 'name>=1.2' or "
                f"{{name, version}}")
    return out


def _parse_hooks(raw: Any) -> list[PluginHook]:
    if raw is None:
        return []
    # Accept the to_dict() list form too, so manifests round-trip.
    if isinstance(raw, list):
        items: list[tuple[str, Any]] = []
        for i, h in enumerate(raw):
            if not isinstance(h, dict) or "name" not in h:
                raise ManifestError(
                    f"hooks[{i}] must be a {{name, entry, priority?}} object")
            items.append((h["name"],
                          {"entry": h.get("entry", ""),
                           "priority": h.get("priority", 0)}))
    elif isinstance(raw, dict):
        items = list(raw.items())
    else:
        raise ManifestError("hooks must be a map of hook name to entry point")
    out: list[PluginHook] = []
    for name, target in items:
        if not isinstance(name, str) or not _HOOK_NAME_RE.match(name):
            raise ManifestError(
                f"bad hook name {name!r}: lowercase alnum/_ starting "
                f"with a letter")
        priority = 0
        if isinstance(target, dict):
            priority = target.get("priority", 0)
            if isinstance(priority, bool) or not isinstance(priority, int):
                raise ManifestError(
                    f"hook {name!r}: priority must be an integer")
            target = target.get("entry", "")
        entry = _entry_target(target, f"hook {name!r}")
        if any(h.name == name for h in out):
            raise ManifestError(f"duplicate hook {name!r} in one plugin")
        out.append(PluginHook(name=name, entry=entry, priority=priority))
    return out


def _parse_lifecycle(raw: Any,
                     entry_points: dict[str, str]) -> dict[str, str]:
    lifecycle: dict[str, str] = {}
    if raw is not None:
        if not isinstance(raw, dict):
            raise ManifestError("lifecycle must be a map")
        for key, target in raw.items():
            if key not in LIFECYCLE_HOOKS:
                raise ManifestError(
                    f"unknown lifecycle hook {key!r}; want one of "
                    f"{list(LIFECYCLE_HOOKS)}")
            lifecycle[key] = _entry_target(target, f"lifecycle {key!r}")
    # Plain entry_points keys act as lifecycle hooks too (back-compat);
    # explicit lifecycle entries are overridden by nothing — entry_points
    # wins because it's the older, more visible spelling.
    for key in LIFECYCLE_HOOKS:
        if key in entry_points:
            lifecycle[key] = _entry_target(
                entry_points[key], f"entry point {key!r}")
    return lifecycle


def _contrib_name(value: Any, where: str) -> str:
    if not isinstance(value, str) or not _CONTRIB_NAME_RE.match(value):
        raise ManifestError(
            f"{where} name {value!r} invalid: want "
            f"[a-z][a-z0-9_-]{{0,63}} (lowercase, starts with a letter)")
    return value


def _contrib_str(item: dict[str, Any], key: str, where: str) -> str:
    val = item.get(key, "")
    if val is None:
        return ""
    if not isinstance(val, str):
        raise ManifestError(f"{where}.{key} must be a string")
    return val


def _parse_contributes(
        raw: Any) -> tuple[list[ContributedCommand], list[ContributedTool]]:
    """Parse ``contributes`` into dataclasses, validating everything.

    Unknown contribution kinds and unknown per-item keys are preserved
    (forward-compat): kinds ride in each item's ``extra`` only for
    known kinds; an unknown top kind is rejected so a typo
    (``command`` for ``commands``) fails fast instead of vanishing.
    """
    if raw is None:
        return [], []
    if not isinstance(raw, dict):
        raise ManifestError("contributes must be a map")
    unknown_kinds = [k for k in raw if k not in ("commands", "tools")]
    if unknown_kinds:
        raise ManifestError(
            f"unknown contributes kinds {unknown_kinds}; "
            f"known: ['commands', 'tools']")
    commands_raw = raw.get("commands", [])
    if not isinstance(commands_raw, list):
        raise ManifestError("contributes.commands must be a list")
    commands: list[ContributedCommand] = []
    seen_cmd: dict[str, str] = {}
    for i, cmd in enumerate(commands_raw):
        where = f"contributes.commands[{i}]"
        if not isinstance(cmd, dict) or not cmd.get("name"):
            raise ManifestError(f"{where} needs at least a name: {cmd!r}")
        name = _contrib_name(cmd["name"], where)
        aliases_raw = cmd.get("aliases", [])
        if not isinstance(aliases_raw, list) or not all(
                isinstance(a, str) for a in aliases_raw):
            raise ManifestError(f"{where}.aliases must be a list of strings")
        aliases = [_contrib_name(a, f"{where}.aliases") for a in aliases_raw]
        for token in [name, *aliases]:
            if token in seen_cmd:
                raise ManifestError(
                    f"duplicate command name/alias {token!r} in one "
                    f"plugin ({seen_cmd[token]} and {where})")
            seen_cmd[token] = where
        entry = _contrib_str(cmd, "entry", where)
        if entry:
            _entry_target(entry, f"{where}.entry")
        # args spelling: min_args/max_args, or args:{min,max}.
        args_block = cmd.get("args", {})
        if args_block is None:
            args_block = {}
        if not isinstance(args_block, dict):
            raise ManifestError(f"{where}.args must be an object")
        min_args = cmd.get("min_args", args_block.get("min", 0))
        max_args = cmd.get("max_args", args_block.get("max"))
        if isinstance(min_args, bool) or not isinstance(min_args, int) \
                or min_args < 0:
            raise ManifestError(
                f"{where}.min_args must be a non-negative integer")
        if max_args is not None and (
                isinstance(max_args, bool)
                or not isinstance(max_args, int) or max_args < min_args):
            raise ManifestError(
                f"{where}.max_args must be null or an integer >= min_args")
        public = cmd.get("public", False)
        if not isinstance(public, bool):
            raise ManifestError(f"{where}.public must be a boolean")
        known = {"name", "title", "description", "entry", "aliases",
                 "usage", "min_args", "max_args", "args", "public"}
        commands.append(ContributedCommand(
            name=name,
            title=_contrib_str(cmd, "title", where),
            description=_contrib_str(cmd, "description", where),
            entry=entry, aliases=aliases,
            usage=_contrib_str(cmd, "usage", where),
            min_args=min_args, max_args=max_args, public=public,
            extra={k: v for k, v in cmd.items() if k not in known},
        ))
    tools_raw = raw.get("tools", [])
    if not isinstance(tools_raw, list):
        raise ManifestError("contributes.tools must be a list")
    tools: list[ContributedTool] = []
    seen_tool: set[str] = set()
    for i, tool in enumerate(tools_raw):
        where = f"contributes.tools[{i}]"
        if not isinstance(tool, dict) or not tool.get("name"):
            raise ManifestError(f"{where} needs at least a name: {tool!r}")
        name = _contrib_name(tool["name"], where)
        if name in seen_tool:
            raise ManifestError(
                f"duplicate tool name {name!r} in one plugin")
        seen_tool.add(name)
        schema = tool.get("schema", tool.get("parameters", {}))
        if schema is None:
            schema = {}
        validate_tool_schema(schema, f"{where}.schema")
        entry = _contrib_str(tool, "entry", where)
        if entry:
            _entry_target(entry, f"{where}.entry")
        capability = _contrib_str(tool, "capability", where).strip()
        if capability and capability != "none" \
                and not _CAPABILITY_RE.match(capability):
            raise ManifestError(
                f"{where}.capability {capability!r} invalid: want a "
                f"dotted lowercase capability like 'net.out' or "
                f"'plugin.<name>'")
        kind = _contrib_str(tool, "kind", where) or "io"
        if not _KIND_RE.match(kind):
            raise ManifestError(
                f"{where}.kind {kind!r} invalid: lowercase token")
        confirm = tool.get("confirm", False)
        if not isinstance(confirm, bool) and confirm not in (
                "text", "biometric", ""):
            raise ManifestError(
                f"{where}.confirm must be a boolean, 'text', or "
                f"'biometric', got {confirm!r}")
        known = {"name", "description", "schema", "parameters", "entry",
                 "capability", "kind", "confirm", "title"}
        tools.append(ContributedTool(
            name=name,
            description=_contrib_str(tool, "description", where),
            schema=dict(schema), entry=entry, capability=capability,
            kind=kind, confirm=confirm,
            title=_contrib_str(tool, "title", where),
            extra={k: v for k, v in tool.items() if k not in known},
        ))
    return commands, tools


def _parse_limits(raw: Any) -> dict[str, float]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ManifestError("limits must be a map")
    out: dict[str, float] = {}
    for key, val in raw.items():
        if key not in DEFAULT_LIMITS:
            raise ManifestError(
                f"unknown limit {key!r}; known: {sorted(DEFAULT_LIMITS)}")
        if isinstance(val, bool) or not isinstance(val, (int, float)) \
                or val < 0:
            raise ManifestError(
                f"limit {key!r} must be a non-negative number "
                f"(0 = unlimited), got {val!r}")
        out[key] = float(val)
    return out


_KNOWN_TOP_LEVEL = {
    "name", "version", "display_name", "description", "author", "license",
    "homepage", "icon", "tags", "requires_devon", "dependencies",
    "conflicts",
    "requirements", "entry_points", "lifecycle", "hooks", "contributes",
    "config_schema", "default_config", "permissions", "limits",
    "purge_data_on_remove", "warnings",
}


def load_manifest(data: dict[str, Any]) -> PluginManifest:
    """Validate a manifest dict. Raises :exc:`ManifestError` on any problem."""
    if not isinstance(data, dict):
        raise ManifestError("manifest must be a JSON object")
    name = data.get("name", "")
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ManifestError(
            f"bad plugin name {name!r}: 2-64 chars, lowercase alnum/-/_")
    version = data.get("version", "")
    if not isinstance(version, str) or not _VERSION_RE.match(version):
        raise ManifestError(
            f"bad version {version!r}: expected semver like 1.0.0 "
            f"(prerelease/build suffixes like 1.0.0-beta or 1.0.0+build "
            f"are allowed)")
    entry_points = data.get("entry_points", {})
    if not isinstance(entry_points, dict) or not entry_points:
        raise ManifestError("manifest needs a non-empty entry_points map")
    for key, target in entry_points.items():
        _entry_target(target, f"entry point {key!r}")
    permissions = data.get("permissions", [])
    if not isinstance(permissions, list):
        raise ManifestError("permissions must be a list")
    unknown = [p for p in permissions if p not in KNOWN_PERMISSIONS]
    if unknown:
        raise ManifestError(
            f"unknown permissions {unknown}; known: {sorted(KNOWN_PERMISSIONS)}")
    # Dedupe, order preserved — a repeated permission is one grant.
    permissions = list(dict.fromkeys(str(p) for p in permissions))
    requires_devon = _req_str(data, "requires_devon")
    if requires_devon:
        parse_version_spec(requires_devon)  # fail fast on garbage
    config_schema = data.get("config_schema", {})
    if not isinstance(config_schema, dict):
        raise ManifestError("config_schema must be an object")
    default_config = data.get("default_config", {})
    if not isinstance(default_config, dict):
        raise ManifestError("default_config must be an object")
    if config_schema:
        try:
            validate_against_schema(default_config, config_schema,
                                    "default_config")
        except ManifestError as exc:
            raise ManifestError(f"default_config invalid: {exc}") from exc
        default_config = apply_schema_defaults(default_config, config_schema)
    purge = data.get("purge_data_on_remove", False)
    if not isinstance(purge, bool):
        raise ManifestError("purge_data_on_remove must be a boolean")
    extra = {k: v for k, v in data.items() if k not in _KNOWN_TOP_LEVEL}
    dependencies = _parse_dependencies(data.get("dependencies"))
    conflicts = _parse_dependencies(data.get("conflicts"))
    for label, entries in (("dependency", dependencies),
                           ("conflict", conflicts)):
        seen: dict[str, str] = {}
        for entry in entries:
            if entry.name == name:
                raise ManifestError(
                    f"plugin {name!r} cannot declare itself as a {label}")
            if entry.name in seen and seen[entry.name] != entry.spec:
                raise ManifestError(
                    f"duplicate {label} {entry.name!r} with conflicting "
                    f"specs {seen[entry.name]!r} and {entry.spec!r}")
            seen[entry.name] = entry.spec
    both = {d.name for d in dependencies} & {c.name for c in conflicts}
    if both:
        raise ManifestError(
            f"plugin {name!r} both depends on and conflicts with "
            f"{sorted(both)}")
    # Exact duplicates collapse to one entry.
    dependencies = list({(d.name, d.spec): d
                         for d in dependencies}.values())
    conflicts = list({(c.name, c.spec): c for c in conflicts}.values())
    commands, tools = _parse_contributes(data.get("contributes"))
    return PluginManifest(
        name=name,
        version=str(version),
        display_name=_req_str(data, "display_name", name),
        description=_req_str(data, "description"),
        author=_req_str(data, "author"),
        license=_req_str(data, "license"),
        homepage=_req_str(data, "homepage"),
        icon=_req_str(data, "icon"),
        tags=_opt_str_list(data, "tags"),
        requires_devon=requires_devon,
        dependencies=dependencies,
        conflicts=conflicts,
        requirements=_opt_str_list(data, "requirements"),
        entry_points={str(k): str(v) for k, v in entry_points.items()},
        lifecycle=_parse_lifecycle(data.get("lifecycle"), entry_points),
        hooks=_parse_hooks(data.get("hooks")),
        commands=commands,
        tools=tools,
        config_schema=config_schema,
        default_config=default_config,
        permissions=permissions,
        limits=_parse_limits(data.get("limits")),
        purge_data_on_remove=purge,
        extra=extra,
    )


def load_manifest_file(path: str | Path) -> PluginManifest:
    """Read and validate ``plugin.json`` from a plugin directory."""
    p = Path(path)
    if p.is_dir():
        p = p / MANIFEST_FILENAME
    if not p.is_file():
        raise ManifestError(f"no manifest at {p} (expected plugin.json)")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManifestError(f"could not read manifest {p}: {exc}") from exc
    return load_manifest(data)
