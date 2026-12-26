"""Unified agent directory + capability graph (Workshop 2, slice 1).

One queryable answer to "who can do X?" across internal roles, specialist
classes, A2A peers, MCP servers, mesh nodes, skills and human seats --
instead of four parallel rosters that cannot see each other.

Pure stdlib, deterministic, no I/O, no wall clock (callers pass ``now_s``),
no wiring: nothing imports this yet.  Later slices add read-only adapters
that build descriptors from the existing rosters; this slice is the
substrate they will feed.

House rules honoured here:

* Garbage is a typed refusal (:class:`DirectoryError` with a stable
  ``code``), never an empty success.
* An empty query result explains itself: every considered candidate that
  was excluded is named with its reasons.  Never a bare ``[]``.
* Unobserved is not zero and not perfect: reliability scoring shrinks
  toward a neutral prior by sample size, and the component says so.
* Merges never silently overwrite: fresher presence wins, verified
  identity is never downgraded, authority never escalates on merge, and
  every conflict is named in the result.
* Capability implication is declared data, not string guessing: an agent
  declaring ``review_python`` matches ``review_code`` only via a declared
  ``review_python -> review_code`` edge, and the match reason names the
  exact path used.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping, Optional, Sequence

__all__ = [
    "AgentDescriptor",
    "AgentDirectory",
    "AgentKind",
    "Authority",
    "Conflict",
    "DirectoryError",
    "Exclusion",
    "Match",
    "MergeReport",
    "ObservedStats",
    "Presence",
    "QueryResult",
    "RegisterResult",
    "ScoreComponent",
    "expand_capabilities",
]


class DirectoryError(ValueError):
    """Typed refusal.  ``code`` is stable for callers/tests to match on."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class AgentKind(str, Enum):
    INTERNAL = "internal"
    SPECIALIST = "specialist"
    A2A_PEER = "a2a_peer"
    MCP_SERVER = "mcp_server"
    MESH_NODE = "mesh_node"
    SKILL = "skill"
    HUMAN = "human"


class Authority(str, Enum):
    READ_ONLY = "read_only"
    WORKSPACE_WRITE = "workspace_write"
    OPERATE = "operate"
    OWNER = "owner"

    @property
    def rank(self) -> int:
        return _AUTHORITY_RANK[self]


_AUTHORITY_RANK = {
    Authority.READ_ONLY: 0,
    Authority.WORKSPACE_WRITE: 1,
    Authority.OPERATE: 2,
    Authority.OWNER: 3,
}


class Presence(str, Enum):
    READY = "ready"
    SUSPECT = "suspect"
    GONE = "gone"
    UNKNOWN = "unknown"


# When two equally-fresh records disagree on presence, keep the more
# conservative reading: a possibly-dead agent must not be routed to on the
# strength of an equally old "ready".
_PRESENCE_CONSERVATISM = {
    Presence.READY: 0,
    Presence.UNKNOWN: 1,
    Presence.SUSPECT: 2,
    Presence.GONE: 3,
}


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------

def _bad(message: str) -> DirectoryError:
    return DirectoryError("bad_input", message)


def _clean_name(value: object, what: str) -> str:
    if not isinstance(value, str):
        raise _bad(f"{what} must be a string, got {type(value).__name__}")
    cleaned = value.strip()
    if not cleaned:
        raise _bad(f"{what} must not be empty")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise _bad(f"{what} must not contain whitespace/control chars: {value!r}")
    return cleaned


def _clean_name_set(value: object, what: str) -> frozenset:
    if value is None:
        return frozenset()
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise _bad(f"{what} must be an iterable of strings, not {type(value).__name__}")
    return frozenset(_clean_name(item, f"{what} entry") for item in value)


def _clean_number(value: object, what: str, *, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(f"{what} must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        raise _bad(f"{what} must be finite, got {value!r}")
    if number < minimum:
        raise _bad(f"{what} must be >= {minimum}, got {value!r}")
    return number


def _clean_count(value: object, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _bad(f"{what} must be an integer, got {type(value).__name__}")
    if value < 0:
        raise _bad(f"{what} must be >= 0, got {value!r}")
    return value


def _coerce_enum(enum_cls, value: object, what: str):
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, str):
        try:
            return enum_cls(value.strip())
        except ValueError:
            pass
    allowed = ", ".join(member.value for member in enum_cls)
    raise _bad(f"{what} must be one of {{{allowed}}}, got {value!r}")


# --------------------------------------------------------------------------
# Descriptors
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class ObservedStats:
    """What has actually been observed.  ``None`` = never observed.

    Never guessed: an agent with no history carries ``None`` fields and is
    scored neutrally, not as 0% or 100%.
    """

    runs: Optional[int] = None
    successes: Optional[int] = None
    mean_cost: Optional[float] = None
    mean_latency: Optional[float] = None  # seconds

    def __post_init__(self) -> None:
        if self.runs is not None:
            object.__setattr__(self, "runs", _clean_count(self.runs, "observed.runs"))
        if self.successes is not None:
            object.__setattr__(
                self, "successes", _clean_count(self.successes, "observed.successes")
            )
            if self.runs is None:
                raise _bad("observed.successes requires observed.runs")
            if self.successes > self.runs:
                raise _bad(
                    f"observed.successes ({self.successes}) exceeds "
                    f"observed.runs ({self.runs})"
                )
        if self.mean_cost is not None:
            object.__setattr__(
                self, "mean_cost", _clean_number(self.mean_cost, "observed.mean_cost")
            )
        if self.mean_latency is not None:
            object.__setattr__(
                self,
                "mean_latency",
                _clean_number(self.mean_latency, "observed.mean_latency"),
            )

    @property
    def has_reliability(self) -> bool:
        return bool(self.runs) and self.successes is not None

    def to_dict(self) -> dict:
        return {
            "runs": self.runs,
            "successes": self.successes,
            "mean_cost": self.mean_cost,
            "mean_latency": self.mean_latency,
        }


@dataclass(frozen=True)
class AgentDescriptor:
    """One discoverable worker, whatever roster it came from."""

    agent_id: str
    kind: AgentKind
    capabilities: frozenset = frozenset()
    requires: frozenset = frozenset()
    transports: frozenset = frozenset()
    authority: Authority = Authority.READ_ONLY
    presence: Presence = Presence.UNKNOWN
    last_seen_s: Optional[float] = None
    observed: Optional[ObservedStats] = None
    identity_verified: bool = False
    source: str = "unspecified"
    # (capability, source) pairs, sorted; filled from capabilities+source
    # when not supplied.  A capability may carry several sources after a
    # merge -- provenance is kept, not overwritten.
    capability_sources: tuple = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "agent_id", _clean_name(self.agent_id, "agent_id"))
        object.__setattr__(self, "kind", _coerce_enum(AgentKind, self.kind, "kind"))
        object.__setattr__(
            self, "capabilities", _clean_name_set(self.capabilities, "capabilities")
        )
        object.__setattr__(self, "requires", _clean_name_set(self.requires, "requires"))
        object.__setattr__(
            self, "transports", _clean_name_set(self.transports, "transports")
        )
        object.__setattr__(
            self, "authority", _coerce_enum(Authority, self.authority, "authority")
        )
        object.__setattr__(
            self, "presence", _coerce_enum(Presence, self.presence, "presence")
        )
        if self.last_seen_s is not None:
            object.__setattr__(
                self, "last_seen_s", _clean_number(self.last_seen_s, "last_seen_s")
            )
        if self.observed is not None and not isinstance(self.observed, ObservedStats):
            raise _bad(
                f"observed must be ObservedStats or None, "
                f"got {type(self.observed).__name__}"
            )
        if not isinstance(self.identity_verified, bool):
            raise _bad(
                f"identity_verified must be a bool, "
                f"got {type(self.identity_verified).__name__}"
            )
        object.__setattr__(self, "source", _clean_name(self.source, "source"))
        object.__setattr__(
            self, "capability_sources", self._clean_capability_sources()
        )

    def _clean_capability_sources(self) -> tuple:
        pairs = set()
        raw = self.capability_sources
        if raw:
            if isinstance(raw, (str, bytes)) or not isinstance(raw, Iterable):
                raise _bad("capability_sources must be an iterable of (capability, source)")
            for entry in raw:
                if (
                    isinstance(entry, (str, bytes))
                    or not isinstance(entry, Sequence)
                    or len(entry) != 2
                ):
                    raise _bad(
                        f"capability_sources entry must be a (capability, source) "
                        f"pair, got {entry!r}"
                    )
                capability = _clean_name(entry[0], "capability_sources capability")
                source = _clean_name(entry[1], "capability_sources source")
                if capability not in self.capabilities:
                    raise _bad(
                        f"capability_sources names undeclared capability "
                        f"{capability!r}"
                    )
                pairs.add((capability, source))
        covered = {capability for capability, _ in pairs}
        for capability in self.capabilities - covered:
            pairs.add((capability, self.source))
        return tuple(sorted(pairs))

    @classmethod
    def from_mapping(cls, mapping: Mapping) -> "AgentDescriptor":
        """Build from a plain mapping (adapter-shaped); unknown keys refuse."""
        if not isinstance(mapping, Mapping):
            raise _bad(f"descriptor mapping must be a mapping, got {type(mapping).__name__}")
        allowed = {
            "agent_id", "kind", "capabilities", "requires", "transports",
            "authority", "presence", "last_seen_s", "observed",
            "identity_verified", "source", "capability_sources",
        }
        unknown = sorted(set(mapping) - allowed)
        if unknown:
            raise _bad(f"unknown descriptor field(s): {', '.join(map(str, unknown))}")
        kwargs = dict(mapping)
        observed = kwargs.get("observed")
        if isinstance(observed, Mapping):
            obs_allowed = {"runs", "successes", "mean_cost", "mean_latency"}
            obs_unknown = sorted(set(observed) - obs_allowed)
            if obs_unknown:
                raise _bad(
                    f"unknown observed field(s): {', '.join(map(str, obs_unknown))}"
                )
            kwargs["observed"] = ObservedStats(**dict(observed))
        missing = [name for name in ("agent_id", "kind") if name not in kwargs]
        if missing:
            raise _bad(f"descriptor mapping missing required field(s): {', '.join(missing)}")
        return cls(**kwargs)

    def to_dict(self) -> dict:
        return {
            "agent_id": self.agent_id,
            "kind": self.kind.value,
            "capabilities": sorted(self.capabilities),
            "requires": sorted(self.requires),
            "transports": sorted(self.transports),
            "authority": self.authority.value,
            "presence": self.presence.value,
            "last_seen_s": self.last_seen_s,
            "observed": self.observed.to_dict() if self.observed else None,
            "identity_verified": self.identity_verified,
            "source": self.source,
            "capability_sources": [list(pair) for pair in self.capability_sources],
        }


# --------------------------------------------------------------------------
# Capability implication graph
# --------------------------------------------------------------------------

def _clean_implications(implications: object) -> dict:
    """Normalize ``{capability: iterable_of_implied}``; edges are data."""
    if implications is None:
        return {}
    if not isinstance(implications, Mapping):
        raise _bad(
            f"implications must be a mapping of capability -> implied "
            f"capabilities, got {type(implications).__name__}"
        )
    cleaned = {}
    for capability, implied in implications.items():
        key = _clean_name(capability, "implication capability")
        targets = _clean_name_set(implied, f"implications[{key}]") - {key}
        if targets:
            cleaned[key] = cleaned.get(key, frozenset()) | targets
    return cleaned


def expand_capabilities(capabilities: Iterable, implications: Mapping) -> frozenset:
    """Closure of ``capabilities`` under implication edges; cycle-safe."""
    edges = _clean_implications(implications)
    seen = set(_clean_name_set(capabilities, "capabilities"))
    queue = deque(sorted(seen))
    while queue:
        current = queue.popleft()
        for target in sorted(edges.get(current, ())):
            if target not in seen:
                seen.add(target)
                queue.append(target)
    return frozenset(seen)


def _implication_path(declared: frozenset, wanted: str, edges: Mapping) -> Optional[tuple]:
    """Shortest declared path from any declared capability to ``wanted``.

    Returns ``(wanted,)`` for an exact declaration, ``(declared, ..., wanted)``
    for an implied match, or ``None``.  Deterministic: BFS over sorted names.
    """
    if wanted in declared:
        return (wanted,)
    parents = {name: None for name in declared}
    queue = deque(sorted(declared))
    while queue:
        current = queue.popleft()
        for target in sorted(edges.get(current, ())):
            if target in parents:
                continue
            parents[target] = current
            if target == wanted:
                path = [target]
                while parents[path[-1]] is not None:
                    path.append(parents[path[-1]])
                return tuple(reversed(path))
            queue.append(target)
    return None


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Conflict:
    field: str
    kept: str
    discarded: str
    reason: str


@dataclass(frozen=True)
class RegisterResult:
    status: str  # "created" | "merged" | "idempotent"
    descriptor: AgentDescriptor
    conflicts: tuple = ()
    notes: tuple = ()


@dataclass(frozen=True)
class MergeReport:
    added: tuple = ()
    merged: tuple = ()
    idempotent: tuple = ()
    conflicts: tuple = ()  # (agent_id, Conflict) pairs


@dataclass(frozen=True)
class ScoreComponent:
    name: str
    points: float
    reason: str


@dataclass(frozen=True)
class Match:
    descriptor: AgentDescriptor
    score: float
    components: tuple
    match_reason: str
    capability_path: tuple


@dataclass(frozen=True)
class Exclusion:
    agent_id: str
    reasons: tuple


@dataclass(frozen=True)
class QueryResult:
    capability: str
    matches: tuple
    exclusions: tuple
    explanation: str
    total_considered: int
    truncated_agent_ids: tuple = ()


# --------------------------------------------------------------------------
# Directory
# --------------------------------------------------------------------------

class AgentDirectory:
    """Registered descriptors plus declared capability implications."""

    def __init__(self, implications: Optional[Mapping] = None) -> None:
        self._implications = _clean_implications(implications)
        self._agents: dict = {}

    # -- introspection ----------------------------------------------------

    def __len__(self) -> int:
        return len(self._agents)

    def __contains__(self, agent_id: object) -> bool:
        return agent_id in self._agents

    def get(self, agent_id: str) -> Optional[AgentDescriptor]:
        return self._agents.get(_clean_name(agent_id, "agent_id"))

    def descriptors(self) -> tuple:
        return tuple(self._agents[key] for key in sorted(self._agents))

    @property
    def implications(self) -> dict:
        return {key: tuple(sorted(val)) for key, val in sorted(self._implications.items())}

    def expand(self, capabilities: Iterable) -> frozenset:
        return expand_capabilities(capabilities, self._implications)

    # -- registration / merge ----------------------------------------------

    def register(self, descriptor: AgentDescriptor) -> RegisterResult:
        if not isinstance(descriptor, AgentDescriptor):
            raise _bad(
                f"register expects AgentDescriptor, got {type(descriptor).__name__}"
            )
        existing = self._agents.get(descriptor.agent_id)
        if existing is None:
            self._agents[descriptor.agent_id] = descriptor
            return RegisterResult(
                status="created",
                descriptor=descriptor,
                notes=(f"registered from source {descriptor.source!r}",),
            )
        if existing == descriptor:
            return RegisterResult(
                status="idempotent",
                descriptor=existing,
                notes=("identical record already registered; no change",),
            )
        merged, conflicts, notes = _merge_descriptors(existing, descriptor)
        self._agents[descriptor.agent_id] = merged
        return RegisterResult(
            status="merged", descriptor=merged, conflicts=conflicts, notes=notes
        )

    def merge(self, other: "AgentDirectory") -> MergeReport:
        """Fold another directory in; implication edges union, ids merge."""
        if not isinstance(other, AgentDirectory):
            raise _bad(f"merge expects AgentDirectory, got {type(other).__name__}")
        for capability, targets in other._implications.items():
            self._implications[capability] = (
                self._implications.get(capability, frozenset()) | targets
            )
        added, merged_ids, idempotent, conflicts = [], [], [], []
        for descriptor in other.descriptors():
            result = self.register(descriptor)
            bucket = {
                "created": added,
                "merged": merged_ids,
                "idempotent": idempotent,
            }[result.status]
            bucket.append(descriptor.agent_id)
            conflicts.extend(
                (descriptor.agent_id, conflict) for conflict in result.conflicts
            )
        return MergeReport(
            added=tuple(added),
            merged=tuple(merged_ids),
            idempotent=tuple(idempotent),
            conflicts=tuple(conflicts),
        )

    # -- query --------------------------------------------------------------

    def query(
        self,
        capability: str,
        *,
        now_s: float,
        authority_max: Authority = Authority.OWNER,
        require_presence: Iterable = (Presence.READY,),
        stale_after_s: Optional[float] = 300.0,
        limit: Optional[int] = None,
        kinds: Optional[Iterable] = None,
        require_verified: bool = False,
        available_capabilities: Optional[Iterable] = None,
    ) -> QueryResult:
        """Ranked, explainable matches; exclusions named, never bare [].

        ``now_s`` is caller-passed (no wall clock inside).  Requirements
        (``descriptor.requires``) must be met by the agent's own expanded
        capabilities plus ``available_capabilities`` when supplied.
        ``require_presence=()`` accepts any presence.  ``stale_after_s=None``
        disables the staleness exclusion.
        """
        wanted = _clean_name(capability, "capability")
        now = _clean_number(now_s, "now_s")
        ceiling = _coerce_enum(Authority, authority_max, "authority_max")
        if require_presence is None:
            raise _bad("require_presence must be an iterable of presences (use () for any)")
        allowed_presence = frozenset(
            _coerce_enum(Presence, item, "require_presence entry")
            for item in _iterable_or_refuse(require_presence, "require_presence")
        )
        if stale_after_s is not None:
            stale_after_s = _clean_number(stale_after_s, "stale_after_s")
            if stale_after_s <= 0:
                raise _bad(f"stale_after_s must be > 0 or None, got {stale_after_s!r}")
        if limit is not None:
            limit = _clean_count(limit, "limit")
            if limit == 0:
                raise _bad("limit must be >= 1 or None")
        allowed_kinds = None
        if kinds is not None:
            allowed_kinds = frozenset(
                _coerce_enum(AgentKind, item, "kinds entry")
                for item in _iterable_or_refuse(kinds, "kinds")
            )
            if not allowed_kinds:
                raise _bad("kinds must not be empty (use None for all kinds)")
        if not isinstance(require_verified, bool):
            raise _bad("require_verified must be a bool")
        available = (
            expand_capabilities(available_capabilities, self._implications)
            if available_capabilities is not None
            else frozenset()
        )

        matches, exclusions = [], []
        for descriptor in self.descriptors():
            reasons = []
            path = _implication_path(descriptor.capabilities, wanted, self._implications)
            if path is None:
                reasons.append(f"no_capability:{wanted}")
            if allowed_kinds is not None and descriptor.kind not in allowed_kinds:
                reasons.append(f"kind_not_requested:{descriptor.kind.value}")
            if descriptor.authority.rank > ceiling.rank:
                reasons.append(
                    f"authority_too_high:{descriptor.authority.value}"
                    f">{ceiling.value}"
                )
            if allowed_presence and descriptor.presence not in allowed_presence:
                reasons.append(f"presence_not_allowed:{descriptor.presence.value}")
            if descriptor.last_seen_s is not None and descriptor.last_seen_s > now:
                reasons.append(
                    f"last_seen_in_future:{descriptor.last_seen_s:g}>{now:g}"
                )
            elif (
                stale_after_s is not None
                and descriptor.last_seen_s is not None
                and now - descriptor.last_seen_s > stale_after_s
            ):
                reasons.append(
                    f"stale:age_s={now - descriptor.last_seen_s:g}"
                    f">stale_after_s={stale_after_s:g}"
                )
            if require_verified and not descriptor.identity_verified:
                reasons.append("identity_unverified")
            if descriptor.requires:
                have = self.expand(descriptor.capabilities) | available
                missing = sorted(descriptor.requires - have)
                if missing:
                    reasons.append("missing_requirement:" + ",".join(missing))
            if reasons:
                exclusions.append(Exclusion(descriptor.agent_id, tuple(reasons)))
            else:
                matches.append(
                    self._score(descriptor, path, now=now, stale_after_s=stale_after_s)
                )

        matches.sort(key=lambda match: (-match.score, match.descriptor.agent_id))
        truncated = ()
        if limit is not None and len(matches) > limit:
            truncated = tuple(m.descriptor.agent_id for m in matches[limit:])
            matches = matches[:limit]

        explanation = self._explain(
            wanted, matches, exclusions, truncated, ceiling, allowed_presence
        )
        return QueryResult(
            capability=wanted,
            matches=tuple(matches),
            exclusions=tuple(exclusions),
            explanation=explanation,
            total_considered=len(self._agents),
            truncated_agent_ids=truncated,
        )

    def _explain(self, wanted, matches, exclusions, truncated, ceiling, allowed_presence) -> str:
        if not self._agents:
            return (
                f"no match for {wanted!r}: directory is empty "
                f"(0 agents registered); nothing was considered"
            )
        parts = [
            f"{len(matches)} match(es) for {wanted!r} out of "
            f"{len(self._agents)} registered agent(s); "
            f"authority ceiling {ceiling.value}; "
            f"presence required: "
            f"{','.join(sorted(p.value for p in allowed_presence)) or 'any'}"
        ]
        if exclusions:
            named = "; ".join(
                f"{ex.agent_id} [{', '.join(ex.reasons)}]" for ex in exclusions
            )
            parts.append(f"excluded: {named}")
        if truncated:
            parts.append(
                f"matched but beyond limit (not excluded): {', '.join(truncated)}"
            )
        return ". ".join(parts)

    def _score(self, descriptor, path, *, now, stale_after_s) -> Match:
        components = []

        if len(path) == 1:
            components.append(
                ScoreComponent("capability", 50.0, f"exact capability {path[0]!r}")
            )
            match_reason = f"exact capability {path[0]!r}"
        else:
            points = max(30.0, 44.0 - 2.0 * (len(path) - 1))
            chain = " -> ".join(path)
            components.append(
                ScoreComponent(
                    "capability", points, f"implied via declared edge(s): {chain}"
                )
            )
            match_reason = f"implied capability via {chain}"

        if descriptor.last_seen_s is None:
            components.append(
                ScoreComponent("freshness", 0.0, "last_seen unknown; no freshness credit")
            )
        elif stale_after_s is None:
            components.append(
                ScoreComponent(
                    "freshness", 10.0, "seen, but no staleness bound supplied"
                )
            )
        else:
            age = now - descriptor.last_seen_s
            points = 20.0 * max(0.0, 1.0 - age / stale_after_s)
            components.append(
                ScoreComponent(
                    "freshness", points, f"age_s={age:g} within stale_after_s={stale_after_s:g}"
                )
            )

        observed = descriptor.observed
        if observed is not None and observed.has_reliability:
            # Shrink toward a neutral 50% prior (strength 10 runs): 1/1 is
            # not 100%, 0/1 is not 0%, and the sample size is named.
            shrunk = (observed.successes + 5.0) / (observed.runs + 10.0)
            components.append(
                ScoreComponent(
                    "reliability",
                    20.0 * shrunk,
                    f"observed {observed.successes}/{observed.runs} successes, "
                    f"shrunk toward neutral prior by sample size",
                )
            )
        else:
            components.append(
                ScoreComponent(
                    "reliability",
                    10.0,
                    "unobserved; neutral prior (not scored as 0% or 100%)",
                )
            )

        if observed is not None and observed.mean_cost is not None:
            components.append(
                ScoreComponent(
                    "cost",
                    10.0 / (1.0 + observed.mean_cost),
                    f"observed mean_cost={observed.mean_cost:g}",
                )
            )
        else:
            components.append(
                ScoreComponent("cost", 5.0, "mean_cost unobserved; neutral")
            )

        components.append(
            ScoreComponent(
                "identity",
                5.0 if descriptor.identity_verified else 0.0,
                "identity verified" if descriptor.identity_verified
                else "identity not verified",
            )
        )

        return Match(
            descriptor=descriptor,
            score=sum(component.points for component in components),
            components=tuple(components),
            match_reason=match_reason,
            capability_path=path,
        )


def _iterable_or_refuse(value: object, what: str) -> Iterable:
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise _bad(f"{what} must be an iterable, not {type(value).__name__}")
    return value


def _merge_descriptors(existing: AgentDescriptor, incoming: AgentDescriptor):
    """Field-wise merge of two records for the same agent_id.

    Fresher ``last_seen_s`` wins presence/observed; verified identity is
    never downgraded; authority keeps the lower value (merge must not
    escalate); capabilities/requires/transports union with provenance;
    every disagreement that loses information is a named conflict.
    """
    conflicts, notes = [], []

    if existing.kind != incoming.kind:
        conflicts.append(
            Conflict(
                "kind",
                existing.kind.value,
                incoming.kind.value,
                "kind is identity, not state; kept first-registered kind",
            )
        )

    # Presence / freshness.
    ex_seen, in_seen = existing.last_seen_s, incoming.last_seen_s
    if in_seen is not None and (ex_seen is None or in_seen > ex_seen):
        presence, last_seen, fresher = incoming.presence, in_seen, incoming
        if existing.presence != incoming.presence:
            notes.append(
                f"presence from fresher record ({incoming.source!r}): "
                f"{incoming.presence.value}"
            )
    elif ex_seen is not None and (in_seen is None or ex_seen > in_seen):
        presence, last_seen, fresher = existing.presence, ex_seen, existing
        if existing.presence != incoming.presence:
            notes.append(
                f"presence kept from fresher record ({existing.source!r}): "
                f"{existing.presence.value}; stale record said "
                f"{incoming.presence.value}"
            )
    else:  # equal freshness (including both unknown)
        last_seen, fresher = ex_seen, None
        if existing.presence == incoming.presence:
            presence = existing.presence
        else:
            if (
                _PRESENCE_CONSERVATISM[existing.presence]
                >= _PRESENCE_CONSERVATISM[incoming.presence]
            ):
                presence, discarded = existing.presence, incoming.presence
            else:
                presence, discarded = incoming.presence, existing.presence
            conflicts.append(
                Conflict(
                    "presence",
                    presence.value,
                    discarded.value,
                    "equally fresh records disagree; kept more conservative presence",
                )
            )

    # Observed stats: fresher record's, never summed (sources may overlap).
    if fresher is not None and fresher.observed is not None:
        observed = fresher.observed
        other = incoming if fresher is existing else existing
        if other.observed is not None and other.observed != observed:
            notes.append("observed stats from fresher record; older stats superseded")
    elif existing.observed is not None and incoming.observed is not None:
        observed = existing.observed
        if existing.observed != incoming.observed:
            conflicts.append(
                Conflict(
                    "observed",
                    repr(existing.observed.to_dict()),
                    repr(incoming.observed.to_dict()),
                    "equally fresh records disagree; kept first-registered stats",
                )
            )
    else:
        observed = existing.observed if existing.observed is not None else incoming.observed

    # Authority: merge never escalates.
    if existing.authority != incoming.authority:
        kept = min((existing.authority, incoming.authority), key=lambda a: a.rank)
        discarded = max((existing.authority, incoming.authority), key=lambda a: a.rank)
        conflicts.append(
            Conflict(
                "authority",
                kept.value,
                discarded.value,
                "records disagree; merge never escalates authority",
            )
        )
        authority = kept
    else:
        authority = existing.authority

    # Verified identity is never downgraded.
    identity_verified = existing.identity_verified or incoming.identity_verified
    if existing.identity_verified != incoming.identity_verified:
        if existing.identity_verified:
            conflicts.append(
                Conflict(
                    "identity_verified",
                    "true",
                    "false",
                    "unverified record must not downgrade verified identity",
                )
            )
        else:
            notes.append("identity upgraded to verified by incoming record")

    capabilities = existing.capabilities | incoming.capabilities
    if capabilities != existing.capabilities:
        notes.append(
            "capabilities unioned; added: "
            + ", ".join(sorted(capabilities - existing.capabilities))
        )
    requires = existing.requires | incoming.requires
    if requires != existing.requires or requires != incoming.requires:
        notes.append("requires unioned (conservative: no requirement dropped on merge)")
    transports = existing.transports | incoming.transports
    capability_sources = tuple(
        sorted(set(existing.capability_sources) | set(incoming.capability_sources))
    )
    source = "+".join(sorted(set(existing.source.split("+")) | set(incoming.source.split("+"))))

    merged = AgentDescriptor(
        agent_id=existing.agent_id,
        kind=existing.kind,
        capabilities=capabilities,
        requires=requires,
        transports=transports,
        authority=authority,
        presence=presence,
        last_seen_s=last_seen,
        observed=observed,
        identity_verified=identity_verified,
        source=source,
        capability_sources=capability_sources,
    )
    return merged, tuple(conflicts), tuple(notes)
