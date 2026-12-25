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

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

__all__ = [
    "GRAPH_DIMENSIONS",
    "GraphDeclaration",
    "graph_declaration_census",
    "graph_declarations_for",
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


def _declared_graph(spec: Any) -> dict[str, tuple[str, ...]]:
    """Author declarations from ``metadata["graph"]``, validated.

    A malformed declaration is refused loudly, naming the tool: a
    typo'd dimension key silently censused as unknown would let an
    author believe they declared what the graph never saw.
    """
    raw = (getattr(spec, "metadata", None) or {}).get("graph")
    if raw is None:
        return {}
    name = getattr(spec, "name", "<unnamed>")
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
        if isinstance(value, str):
            values = (value,)
        elif isinstance(value, Iterable):
            values = tuple(str(v) for v in value)
        else:
            values = (str(value),)
        values = tuple(v.strip() for v in values if str(v).strip())
        if not values:
            raise ValueError(
                f"tool {name!r}: metadata['graph'][{dimension!r}] "
                f"is empty; declare a value or omit the dimension")
        out[dimension] = values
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


def _derive(spec: Any, dimension: str) -> GraphDeclaration:
    kind = str(getattr(spec, "kind", "") or "").lower()
    capability = str(getattr(spec, "capability", "") or "").strip()
    annotations = getattr(spec, "annotations", None) or {}

    if dimension == "inputs":
        parameters = getattr(spec, "parameters", None) or {}
        if parameters:
            value = tuple(sorted(
                f"{pname}:"
                f"{pspec.get('type', 'any') if isinstance(pspec, dict) else 'any'}"
                for pname, pspec in parameters.items()))
            return GraphDeclaration(
                dimension, DERIVED, value, "derived:parameters-schema")
        # No parameters declared: indistinguishable from an
        # undeclared input contract, so unknown — not "no inputs".
        return GraphDeclaration(dimension, UNKNOWN)

    if dimension == "outputs":
        if getattr(spec, "output_schema", None):
            return GraphDeclaration(
                dimension, DECLARED, ("schema:output",),
                "declared:output-schema")
        protocol = str(getattr(spec, "result_protocol", "") or "")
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
        if getattr(spec, "needs_brain", None) is True:
            return GraphDeclaration(
                dimension, DERIVED, ("model",),
                "derived:declared-needs-brain")
        if capability == "finance":
            return GraphDeclaration(
                dimension, DERIVED, ("money",),
                "derived:capability-finance")
        if kind in _NET_KINDS or capability.startswith("net."):
            return GraphDeclaration(
                dimension, DERIVED, ("external",),
                "derived:open-world")
        if annotations.get("read_only") is True:
            return GraphDeclaration(
                dimension, DERIVED, ("local",),
                "derived:read-only-annotation")
        return GraphDeclaration(dimension, UNKNOWN)

    if dimension == "latency":
        if capability == "media.gen":
            return GraphDeclaration(
                dimension, DERIVED, ("generation",),
                "derived:capability-media-gen")
        if getattr(spec, "needs_brain", None) is True:
            return GraphDeclaration(
                dimension, DERIVED, ("model",),
                "derived:declared-needs-brain")
        if kind in _NET_KINDS or capability.startswith("net."):
            return GraphDeclaration(
                dimension, DERIVED, ("network",),
                "derived:open-world")
        if kind in {"query", "read", "search", "list"}:
            return GraphDeclaration(
                dimension, DERIVED, ("local",), "derived:kind-local")
        return GraphDeclaration(dimension, UNKNOWN)

    if dimension == "idempotency":
        if "idempotent" in annotations:
            return GraphDeclaration(
                dimension, DECLARED,
                (str(bool(annotations["idempotent"])).lower(),),
                "declared:annotation")
        if kind in _IDEMPOTENT_BY_KIND:
            return GraphDeclaration(
                dimension, DERIVED,
                (str(_IDEMPOTENT_BY_KIND[kind]).lower(),),
                "derived:kind-annotations")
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
