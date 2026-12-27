"""Graph declarations census: declared / derived / unknown, per tool.

The composition graph can only chain what it can see. For every
registered tool and every graph dimension — ``inputs``, ``outputs``,
``cost``, ``latency``, ``idempotency``, ``surfaces`` — this module
answers one question honestly: did the author DECLARE it, can it be
DERIVED from the ToolSpec by a named rule, or is it UNKNOWN?

Three states, never blurred (the lease_needs / needs_brain tri-state
precedent):

* ``declared`` — the author said so: ``metadata["graph"][dimension]``
  at registration, or an explicit ToolSpec field that is itself the
  declaration (``output_schema`` for outputs, an explicit
  ``idempotent`` annotation for idempotency).
* ``derived`` — a labelled rule read it off the spec (the parameter
  schema, the kind-annotation table, the capability, a declared
  needs-brain flag). The rule name rides the result, so a planner
  weighting a derived edge knows exactly how much to trust it.
* ``unknown`` — nobody said and no rule can tell. Unknown is a
  measured gap with a ratchet ceiling in ``tests/registry_census.py``
  that only shrinks; it is never defaulted into a guess. A new tool
  that arrives unknown on a dimension pushes that dimension's
  unknown count up and fails the measurement gate until the author
  declares the dimension or a derivation rule is argued in.

Derivation is deliberately conservative: a rule fires only where the
spec field it reads actually determines the dimension. ``kind="io"``
(the degenerate default most tools carry) determines nothing about
idempotency, so io tools stay unknown there instead of inheriting
the conservative annotation default as if it were knowledge.
"""

from __future__ import annotations

import inspect
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

__all__ = [
    "GRAPH_DIMENSIONS",
    "GraphDeclaration",
    "graph_declaration_census",
    "graph_declarations_for",
    "validate_tool_metadata",
]

#: The graph dimensions every tool is censused on, in report order.
GRAPH_DIMENSIONS = (
    "inputs",
    "outputs",
    "cost",
    "latency",
    "idempotency",
    "surfaces",
)

DECLARED = "declared"
DERIVED = "derived"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class GraphDeclaration:
    """One dimension of one tool: status, value, and the rule."""

    dimension: str
    status: str  # DECLARED | DERIVED | UNKNOWN
    value: tuple[str, ...] = ()
    rule: str = ""


def validate_tool_metadata(name: str, metadata: Any) -> dict[str, Any]:
    """Validate author ``metadata`` at registration time.

    Returns a shallow copy safe to store on the spec. ``metadata``
    must be a dict (or None) with string keys; a ``graph`` entry is
    validated by the same rules the census applies, so a typo'd
    dimension or malformed value is refused where the author wrote
    it instead of surfacing only when the census runs. Other keys
    are author data and pass through untouched.
    """
    if metadata is None:
        return {}
    if not isinstance(metadata, dict):
        raise ValueError(
            f"tool {name!r}: metadata must be a dict, got "
            f"{type(metadata).__name__}")
    for key in metadata:
        if not isinstance(key, str) or not key.strip():
            raise ValueError(
                f"tool {name!r}: metadata keys must be non-blank "
                f"strings, got {key!r}")
    if "graph" in metadata:
        probe = type("_MetadataProbe", (), {
            "name": name, "metadata": metadata})()
        _declared_graph(probe)
    return dict(metadata)


def _declared_graph(spec: Any) -> dict[str, tuple[str, ...]]:
    """Author declarations from ``metadata["graph"]``, validated.

    A malformed declaration is refused loudly, naming the tool: a
    typo'd dimension key silently censused as unknown would let an
    author believe they declared what the graph never saw.
    """
    metadata = getattr(spec, "metadata", None) or {}
    name = getattr(spec, "name", "<unnamed>")
    if not isinstance(metadata, dict):
        raise ValueError(
            f"tool {name!r}: metadata must be a dict, got "
            f"{type(metadata).__name__}")
    raw = metadata.get("graph")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(
            f"tool {name!r}: metadata['graph'] must be a dict of "
            f"dimension -> value, got {type(raw).__name__}")
    out: dict[str, tuple[str, ...]] = {}
    for dimension, value in raw.items():
        if dimension not in GRAPH_DIMENSIONS:
            raise ValueError(
                f"tool {name!r}: metadata['graph'] declares unknown "
                f"dimension {dimension!r}; dimensions are "
                f"{list(GRAPH_DIMENSIONS)}")
        # A declaration is a string token or a list/tuple of them
        # (idempotency also accepts a bool). Anything else — a dict
        # (whose keys would declare), bytes (whose ints would
        # declare), None, a number — is a typo, not knowledge, and
        # is refused instead of coerced into garbage values.
        if dimension == "idempotency" and isinstance(value, bool):
            values = (str(value).lower(),)
        elif isinstance(value, str):
            values = (value,)
        elif isinstance(value, (list, tuple)):
            values = tuple(value)
        else:
            raise ValueError(
                f"tool {name!r}: metadata['graph'][{dimension!r}] "
                f"must be a string or a list/tuple of strings"
                f"{' or a bool' if dimension == 'idempotency' else ''}"
                f", got {type(value).__name__}")
        cleaned: list[str] = []
        for item in values:
            if dimension == "idempotency" and isinstance(item, bool):
                item = str(item).lower()
            if not isinstance(item, str) or not item.strip():
                raise ValueError(
                    f"tool {name!r}: metadata['graph']"
                    f"[{dimension!r}] values must be non-blank "
                    f"strings, got {item!r}")
            token = item.strip()
            if dimension == "idempotency":
                token = token.lower()
                if token not in {"true", "false"}:
                    raise ValueError(
                        f"tool {name!r}: metadata['graph']"
                        f"['idempotency'] must declare 'true' or "
                        f"'false', got {item!r}")
            if token not in cleaned:
                cleaned.append(token)
        if not cleaned:
            raise ValueError(
                f"tool {name!r}: metadata['graph'][{dimension!r}] "
                f"is empty; declare a value or omit the dimension")
        if dimension == "idempotency" and len(cleaned) != 1:
            raise ValueError(
                f"tool {name!r}: metadata['graph']['idempotency'] "
                f"must declare exactly one of 'true'/'false', got "
                f"{cleaned}")
        out[dimension] = tuple(cleaned)
    return out


# Capability -> produced artifact, only where the capability itself
# determines the artifact family. Anything not listed stays unknown:
# a generic "capability:<cap>" output would census every tool as
# derived and tell the planner nothing it can chain on.
_OUTPUT_BY_CAPABILITY = {
    "media.gen": "media.artifact",
    "social.post": "social.post",
    "social.dm": "social.message",
    "mem.write": "memory.record",
    "mem.read": "memory.record",
    "fs.write": "file.artifact",
    "fs.read": "file.artifact",
    "db.write": "db.record",
    "db.read": "db.record",
    "finance": "finance.record",
    "sched.write": "schedule.record",
    "net.out": "net.response",
}

# Kind -> idempotent, mirroring registry.annotations_for_kind for the
# kinds that table actually decides. "io" and unknown kinds are
# absent on purpose: the annotation default for them is a
# conservative guess, not knowledge, so they census unknown. The
# gate test pins this table against annotations_for_kind so the two
# cannot drift apart silently.
_IDEMPOTENT_BY_KIND = {
    "query": True, "read": True, "search": True, "list": True,
    "exec": False, "write": False, "delete": False, "mutate": False,
    "net": True, "web": True, "external": True,
}

_NET_KINDS = {"net", "web", "external"}

# Capability families that determine a dimension by themselves.
# ``capability`` is the tool's MAXIMUM rung (action_capabilities
# only narrow below it), so a read maximum bounds every action the
# tool can take under its grant: no action mutates, and the work
# is served from a local store. A send/spawn maximum is the
# opposite shape: repeating the call posts/sends/spawns again.
# Write capabilities (fs.write, db.write, ...) are deliberately
# absent from the idempotency table: a write may be an upsert
# (idempotent) or an append (not), and the capability alone does
# not say which, so those tools stay unknown there while still
# deriving local cost/latency from the store they write to.
_READ_CAPABILITIES = {
    "fs.read", "mem.read", "db.read", "social.read", "sched.read",
    "anime.lookup", "stream.read",
}
_LOCAL_CAPABILITIES = _READ_CAPABILITIES | {
    "fs.write", "fs.delete", "mem.write", "db.write", "db.admin",
    "sched.write", "sys.config", "sys.shutdown",
}
_SEND_CAPABILITIES = {
    "social.post", "social.dm", "social.bulk",
    "agent.spawn", "agent.subagents", "mission.start",
}


def _derive(spec: Any, dimension: str) -> GraphDeclaration:
    kind = str(getattr(spec, "kind", "") or "").strip().lower()
    # Capabilities are a lowercase vocabulary; normalize the same
    # way kind is normalized so " NET.OUT " derives like "net.out"
    # instead of silently censusing unknown.
    capability = str(
        getattr(spec, "capability", "") or "").strip().lower()
    annotations = getattr(spec, "annotations", None) or {}
    if not isinstance(annotations, dict):
        raise ValueError(
            f"tool {getattr(spec, 'name', '<unnamed>')!r}: "
            f"annotations must be a dict, got "
            f"{type(annotations).__name__}")

    if dimension == "inputs":
        parameters = getattr(spec, "parameters", None) or {}
        if parameters:
            value = tuple(sorted(
                f"{pname}:"
                f"{pspec.get('type', 'any') if isinstance(pspec, dict) else 'any'}"
                for pname, pspec in parameters.items()))
            return GraphDeclaration(
                dimension, DERIVED, value, "derived:parameters-schema")
        # No parameter schema: the handler signature itself may
        # still determine the input contract. A variadic-only
        # handler (the shape _infer_parameters used to advertise
        # as required "args"/"kwargs" params, removed by the
        # schema-handler guard) takes open variadic input; a
        # positional-only handler takes named positional input
        # keyword dispatch cannot pass; a no-parameter handler
        # takes none. Each is labelled derived, never dressed as
        # a typed schema a planner could chain on. A handler
        # WITH keyword parameters but no schema stays unknown:
        # the schema hides a contract nobody declared.
        fn = getattr(spec, "fn", None)
        if fn is not None:
            try:
                params = [
                    param for pname, param in
                    inspect.signature(fn).parameters.items()
                    if pname not in {"self", "cls"}]
            except (TypeError, ValueError):
                params = None
            if params is not None:
                kinds = {param.kind for param in params}
                variadic = []
                if inspect.Parameter.VAR_POSITIONAL in kinds:
                    variadic.append("open:positional-variadic")
                if inspect.Parameter.VAR_KEYWORD in kinds:
                    variadic.append("open:keyword-variadic")
                keyword_capable = kinds & {
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    inspect.Parameter.KEYWORD_ONLY}
                if variadic and not keyword_capable:
                    return GraphDeclaration(
                        dimension, DERIVED, tuple(variadic),
                        "derived:variadic-handler")
                if params and kinds == {
                        inspect.Parameter.POSITIONAL_ONLY}:
                    return GraphDeclaration(
                        dimension, DERIVED,
                        tuple(f"positional-only:{param.name}"
                              for param in params),
                        "derived:positional-only-handler")
                if not params:
                    return GraphDeclaration(
                        dimension, DERIVED, ("none",),
                        "derived:no-parameter-handler")
        # No parameters declared and no signature verdict:
        # indistinguishable from an undeclared input contract,
        # so unknown — not "no inputs".
        return GraphDeclaration(dimension, UNKNOWN)

    if dimension == "outputs":
        if getattr(spec, "output_schema", None):
            return GraphDeclaration(
                dimension, DECLARED, ("schema:output",),
                "declared:output-schema")
        protocol = str(
            getattr(spec, "result_protocol", "") or "").strip().lower()
        if protocol in {"dict_ok", "raw"}:
            return GraphDeclaration(
                dimension, DERIVED, (f"result:{protocol}",),
                "derived:result-protocol")
        artifact = _OUTPUT_BY_CAPABILITY.get(capability)
        if artifact:
            return GraphDeclaration(
                dimension, DERIVED, (artifact,),
                "derived:capability-artifact")
        return GraphDeclaration(dimension, UNKNOWN)

    if dimension == "cost":
        # Precedence, strongest signal first: a declared model
        # consult outranks a read maximum (the read still pays
        # for the model), money outranks the store it moves
        # through, and generation/training compute outranks the
        # local file the artifact lands in.
        if getattr(spec, "needs_brain", None) is True:
            return GraphDeclaration(
                dimension, DERIVED, ("model",),
                "derived:declared-needs-brain")
        if capability == "finance":
            return GraphDeclaration(
                dimension, DERIVED, ("money",),
                "derived:capability-finance")
        if capability == "model.call":
            return GraphDeclaration(
                dimension, DERIVED, ("model",),
                "derived:capability-model")
        if capability == "media.gen":
            return GraphDeclaration(
                dimension, DERIVED, ("generation",),
                "derived:capability-media-gen")
        if capability.startswith("train."):
            return GraphDeclaration(
                dimension, DERIVED, ("compute",),
                "derived:capability-train")
        if kind in _NET_KINDS or capability.startswith("net.") \
                or capability == "model.download":
            return GraphDeclaration(
                dimension, DERIVED, ("external",),
                "derived:open-world")
        if capability in _LOCAL_CAPABILITIES:
            return GraphDeclaration(
                dimension, DERIVED, ("local",),
                "derived:capability-local")
        if annotations.get("read_only") is True:
            return GraphDeclaration(
                dimension, DERIVED, ("local",),
                "derived:read-only-annotation")
        if annotations.get("open_world") is False:
            # Explicitly closed-world: nothing external is paid
            # for. (Strict ``is False`` — a truthy string or 0
            # is not a declaration and derives nothing.)
            return GraphDeclaration(
                dimension, DERIVED, ("local",),
                "derived:closed-world-annotation")
        return GraphDeclaration(dimension, UNKNOWN)

    if dimension == "latency":
        if capability == "media.gen":
            return GraphDeclaration(
                dimension, DERIVED, ("generation",),
                "derived:capability-media-gen")
        if getattr(spec, "needs_brain", None) is True \
                or capability == "model.call":
            return GraphDeclaration(
                dimension, DERIVED, ("model",),
                "derived:declared-needs-brain"
                if getattr(spec, "needs_brain", None) is True
                else "derived:capability-model")
        if capability.startswith("train."):
            return GraphDeclaration(
                dimension, DERIVED, ("training",),
                "derived:capability-train")
        if kind in _NET_KINDS or capability.startswith("net.") \
                or capability == "model.download":
            return GraphDeclaration(
                dimension, DERIVED, ("network",),
                "derived:open-world")
        if capability in _LOCAL_CAPABILITIES:
            return GraphDeclaration(
                dimension, DERIVED, ("local",),
                "derived:capability-local")
        if kind in {"query", "read", "search", "list"}:
            return GraphDeclaration(
                dimension, DERIVED, ("local",), "derived:kind-local")
        if annotations.get("read_only") is True \
                and annotations.get("open_world") is False:
            return GraphDeclaration(
                dimension, DERIVED, ("local",),
                "derived:closed-world-annotation")
        return GraphDeclaration(dimension, UNKNOWN)

    if dimension == "idempotency":
        if "idempotent" in annotations:
            declared = annotations["idempotent"]
            if not isinstance(declared, bool):
                # Presence is the declaration, so the value must be
                # a real bool: "false" must not declare true and
                # None/"" must not declare false by truthiness.
                raise ValueError(
                    f"tool {getattr(spec, 'name', '<unnamed>')!r}: "
                    f"annotations['idempotent'] must be a bool, got "
                    f"{declared!r}")
            return GraphDeclaration(
                dimension, DECLARED,
                (str(declared).lower(),),
                "declared:annotation")
        if kind in _IDEMPOTENT_BY_KIND:
            return GraphDeclaration(
                dimension, DERIVED,
                (str(_IDEMPOTENT_BY_KIND[kind]).lower(),),
                "derived:kind-annotations")
        # A send/spawn maximum outranks a read-shaped annotation:
        # the two contradict, and the planner-safe reading of a
        # tool that can post/send/spawn is that repeating it
        # posts/sends/spawns again.
        if capability in _SEND_CAPABILITIES:
            return GraphDeclaration(
                dimension, DERIVED, ("false",),
                "derived:capability-send")
        if annotations.get("read_only") is True:
            # No state changes, so a repeat adds no effect.
            return GraphDeclaration(
                dimension, DERIVED, ("true",),
                "derived:read-only-annotation")
        if capability in _READ_CAPABILITIES:
            return GraphDeclaration(
                dimension, DERIVED, ("true",),
                "derived:capability-read")
        name = str(getattr(spec, "name", "") or "")
        if name.startswith("__") and name.endswith("__"):
            # An internal heartbeat tick advances the world it
            # ticks; firing it twice is two advances, not one.
            return GraphDeclaration(
                dimension, DERIVED, ("false",),
                "derived:internal-tick-name")
        return GraphDeclaration(dimension, UNKNOWN)

    if dimension == "surfaces":
        name = str(getattr(spec, "name", "") or "")
        if name.startswith("__") and name.endswith("__"):
            return GraphDeclaration(
                dimension, DERIVED, ("internal",),
                "derived:internal-tick-name")
        # Registry membership is itself the brain surface: every
        # registered non-internal tool is brain-invocable. Wider
        # surfaces (api, telegram, whatsapp) are author-declared
        # only — deriving them would claim parity nobody proved.
        return GraphDeclaration(
            dimension, DERIVED, ("brain",),
            "derived:registry-membership")

    raise ValueError(f"unknown graph dimension {dimension!r}")


def graph_declarations_for(spec: Any) -> dict[str, GraphDeclaration]:
    """All six dimensions for one tool spec, declared winning."""
    declared = _declared_graph(spec)
    out: dict[str, GraphDeclaration] = {}
    for dimension in GRAPH_DIMENSIONS:
        if dimension in declared:
            out[dimension] = GraphDeclaration(
                dimension, DECLARED, declared[dimension],
                "declared:metadata-graph")
        else:
            out[dimension] = _derive(spec, dimension)
    return out


def graph_declaration_census(specs: Iterable[Any]) -> dict[str, Any]:
    """Declared/derived/unknown counts per dimension over ``specs``.

    Also carries the rule histogram (which derivation rules are
    carrying the graph, and how much) and the declared-artifact
    orphan / dead-end counts: declared inputs no tool declares as
    an output, and declared outputs no tool declares as an input.
    Those two are the composition graph's broken edges, measured
    only over author-declared artifacts so derived vocabulary
    mismatch cannot manufacture orphans.
    """
    counts: dict[str, Counter] = {
        dimension: Counter() for dimension in GRAPH_DIMENSIONS}
    rules: Counter = Counter()
    declared_inputs: set[str] = set()
    declared_outputs: set[str] = set()
    tools = 0
    for spec in specs:
        tools += 1
        for dimension, declaration in graph_declarations_for(
                spec).items():
            counts[dimension][declaration.status] += 1
            if declaration.rule:
                rules[declaration.rule] += 1
            if declaration.status == DECLARED:
                if dimension == "inputs":
                    declared_inputs.update(declaration.value)
                elif dimension == "outputs":
                    declared_outputs.update(declaration.value)
    return {
        "tools": tools,
        "dimensions": {
            dimension: {
                status: counts[dimension][status]
                for status in (DECLARED, DERIVED, UNKNOWN)
            }
            for dimension in GRAPH_DIMENSIONS
        },
        "rules": dict(sorted(rules.items())),
        "declared_orphan_inputs": sorted(
            declared_inputs - declared_outputs),
        "declared_dead_end_outputs": sorted(
            declared_outputs - declared_inputs),
    }
