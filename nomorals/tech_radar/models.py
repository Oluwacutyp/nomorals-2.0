"""Tech-radar data model: signals, evaluations, prototypes, gates,
proposals, assumptions and be-first missions.

Stephanie's directive (2026-12-23): technology advances daily; even if
something does not exist yet, Devon can be the first — absence of
precedent is not a limit.  So a signal may describe a capability nobody
ships, a benchmark may be empty (the status quo is the bar), and an
assumption is a dated, expiring claim — never a permanent cage.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Iterable


class SignalKind(str, Enum):
    API = "api"
    MODEL = "model"
    TOOL = "tool"
    PLATFORM = "platform"
    LIBRARY = "library"
    PROTOCOL_LAYER = "protocol_layer"   # e.g. a new Telegram MTProto layer
    PROVIDER = "provider"
    TECHNIQUE = "technique"             # a paper / method, no product yet
    INVENTION = "invention"             # Devon's own route; no precedent


class Maturity(str, Enum):
    EXPERIMENTAL = "experimental"
    BETA = "beta"
    STABLE = "stable"
    GA = "ga"
    DEPRECATED = "deprecated"

    @property
    def risk(self) -> float:
        return {"experimental": 0.85, "beta": 0.55, "stable": 0.25,
                "ga": 0.12, "deprecated": 0.95}[self.value]


class Verdict(str, Enum):
    IGNORE = "ignore"
    WATCH = "watch"
    PROTOTYPE = "prototype"
    ADOPT_CANDIDATE = "adopt_candidate"
    REJECTED_BY_GATE = "rejected_by_gate"
    ADOPTED = "adopted"


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def _tup(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(v) for v in value)


@dataclass(frozen=True)
class Signal:
    """One observed (or invented) capability in the outside world."""

    name: str
    kind: SignalKind = SignalKind.API
    source: str = "manual"
    external_id: str = ""
    version: str = ""
    url: str = ""
    summary: str = ""
    capabilities: tuple[str, ...] = ()
    departments: tuple[str, ...] = ()       # hinted departments
    evidence: tuple[str, ...] = ()          # urls / notes backing the claim
    maturity: Maturity = Maturity.BETA
    trust: float = 0.6                      # source trust 0..1
    breaking: bool = False
    cost: float = 0.0                       # relative adoption cost 0..1
    published_at: float = 0.0
    discovered_at: float = field(default_factory=time.time)
    raw: tuple[tuple[str, str], ...] = ()

    @property
    def dedupe_key(self) -> str:
        if self.external_id:
            basis = f"{self.source}|{self.external_id}"
        else:
            basis = "|".join((_norm(self.name), _norm(self.version),
                              _norm(self.source)))
        return hashlib.sha256(basis.encode()).hexdigest()[:20]

    @property
    def id(self) -> str:
        return f"sig-{self.dedupe_key}"

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, source: str = "",
                  now: float | None = None) -> "Signal":
        # Strict types: "false" is never truthy, garbage numbers and
        # bare containers are named, never laundered (wave 266).
        if not isinstance(data, dict):
            raise TypeError("signal data must be a dict")
        for key in ("trust", "cost", "published_at",
                    "discovered_at"):
            value = data.get(key)
            if value is not None and (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))):
                raise TypeError(f"{key} must be a number")
        if data.get("breaking") is not None and not isinstance(
                data["breaking"], bool):
            raise TypeError("breaking must be a boolean")
        for key in ("capabilities", "departments", "evidence"):
            value = data.get(key)
            if value is not None and not isinstance(
                    value, (str, list, tuple)):
                raise TypeError(f"{key} must be a list of strings")
        kind = data.get("kind", SignalKind.API)
        maturity = data.get("maturity", Maturity.BETA)
        return cls(
            name=str(data.get("name") or data.get("title") or "unnamed"),
            kind=kind if isinstance(kind, SignalKind)
            else SignalKind(str(kind).lower()),
            source=str(data.get("source") or source or "manual"),
            external_id=str(data.get("external_id") or data.get("id") or ""),
            version=str(data.get("version") or ""),
            url=str(data.get("url") or ""),
            summary=str(data.get("summary") or data.get("description") or ""),
            capabilities=_tup(data.get("capabilities")),
            departments=_tup(data.get("departments")),
            evidence=_tup(data.get("evidence")),
            maturity=maturity if isinstance(maturity, Maturity)
            else Maturity(str(maturity).lower()),
            trust=float(data.get("trust", 0.6)),
            breaking=bool(data.get("breaking", False)),
            cost=float(data.get("cost", 0.0)),
            published_at=float(data.get("published_at", 0.0) or 0.0),
            discovered_at=float(data.get("discovered_at")
                                or (now if now is not None else time.time())),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["kind"] = self.kind.value
        d["maturity"] = self.maturity.value
        d["id"] = self.id
        d["dedupe_key"] = self.dedupe_key
        return d


@dataclass(frozen=True)
class DepartmentProfile:
    """What a department needs, so a signal can be scored against it."""

    name: str
    wants: tuple[str, ...] = ()        # capabilities it wishes existed
    keywords: tuple[str, ...] = ()
    current_stack: tuple[str, ...] = ()
    pain_points: tuple[str, ...] = ()
    weight: float = 1.0


@dataclass
class Evaluation:
    signal_id: str
    department_scores: dict[str, float] = field(default_factory=dict)
    relevance: float = 0.0
    novelty: float = 0.0
    risk: float = 0.0
    opportunity: float = 0.0
    verdict: Verdict = Verdict.WATCH
    reasons: tuple[str, ...] = ()
    best_department: str = ""
    evaluated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["verdict"] = self.verdict.value
        return d


@dataclass
class GateResult:
    """One eval gate.  ``phase`` is ``before`` (baseline, recorded before
    the prototype runs) or ``after`` (observed with the prototype)."""

    name: str
    phase: str
    metric: str
    baseline: float
    threshold: float
    observed: float | None = None
    higher_is_better: bool = True
    passed: bool | None = None
    detail: str = ""

    def judge(self, observed: float) -> "GateResult":
        self.observed = float(observed)
        if self.higher_is_better:
            self.passed = self.observed >= self.threshold
        else:
            self.passed = self.observed <= self.threshold
        self.detail = (f"{self.metric}={self.observed:g} vs threshold "
                       f"{self.threshold:g} (baseline {self.baseline:g})")
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Prototype:
    id: str
    signal_id: str
    route: str                       # adopt | invent | adapt
    hypothesis: str
    department: str = ""
    status: str = "planned"          # planned|running|passed|failed|error
    sandbox_result: dict[str, Any] = field(default_factory=dict)
    gates: list[GateResult] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)

    @property
    def gates_passed(self) -> bool:
        after = [g for g in self.gates if g.phase == "after"]
        return bool(after) and all(g.passed for g in after)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["gates"] = [g.to_dict() for g in self.gates]
        d["gates_passed"] = self.gates_passed
        return d


@dataclass
class Proposal:
    """A self-provisioning upgrade proposal.  Applying goes through an
    injected applier seam; the owner can always override or veto —
    sovereignty, never a cage."""

    id: str
    signal_id: str
    department: str
    action: str                      # adopt|upgrade|invent|replace|retire_workaround
    summary: str
    prototype_id: str = ""
    risk: float = 0.0
    opportunity: float = 0.0
    rollback: str = ""
    status: str = "proposed"         # proposed|applied|rejected|vetoed|owner_override_applied
    receipt: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Assumption:
    """A dated design assumption built on an old limit.  It carries its
    evidence and an expiry; when it expires or a signal falsifies it,
    every design built on it is flagged for re-examination."""

    id: str
    statement: str
    domain: str = ""
    evidence: tuple[str, ...] = ()
    recorded_at: float = field(default_factory=time.time)
    ttl_days: float = 90.0
    designs_built_on: tuple[str, ...] = ()
    workaround: str = ""
    superseding_route: str = ""      # the route that replaces the limit
    falsified_by: tuple[str, ...] = ()   # capability keywords that kill it
    status: str = "active"           # active|stale|contradicted|retired
    flagged_at: float = 0.0
    flag_reason: str = ""

    @property
    def expires_at(self) -> float:
        return self.recorded_at + self.ttl_days * 86400.0

    def is_expired(self, now: float) -> bool:
        return now >= self.expires_at

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["expires_at"] = self.expires_at
        return d


@dataclass(frozen=True)
class Benchmark:
    """The best existing thing to beat.  May be absent — then the bar is
    the status quo and Devon invents the route anyway (be first)."""

    name: str
    metric: str
    value: float
    evidence: tuple[str, ...] = ()
    higher_is_better: bool = True


@dataclass
class BeFirstMission:
    id: str
    goal: str
    department: str = ""
    benchmark: Benchmark | None = None
    gap: str = ""
    invented_route: str = ""
    margin: float = 0.05             # surpass by at least this fraction
    status: str = "scouting"         # scouting|prototyping|surpassed|not_yet
    held_out: tuple[Any, ...] = ()
    held_out_score: float | None = None
    surpass_target: float | None = None
    attempts: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)

    def target(self) -> float:
        if self.benchmark is None:
            return 0.0
        v = self.benchmark.value
        if self.benchmark.higher_is_better:
            return v + abs(v) * self.margin if v else self.margin
        return v - abs(v) * self.margin if v else -self.margin

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["held_out"] = [repr(h) for h in self.held_out]
        return d


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def token_set(*texts: Iterable[str] | str) -> set[str]:
    out: set[str] = set()
    for text in texts:
        items = (text,) if isinstance(text, str) else text
        for item in items:
            out.update(t for t in re.split(r"[^a-z0-9]+",
                                           str(item).lower()) if len(t) > 2)
    return out
